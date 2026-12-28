"""Turn tabular and JSON dataset exports into corpus documents.

The indexer only reads Markdown files with TOML front matter. Enterprise
exports usually arrive as CSV, JSONL or a JSON dump, with inconsistent text
fields, HTML fragments, control characters and duplicated rows. This module
normalizes one level before indexing: read the export, clean every record, and
write corpus documents that ``index`` accepts unchanged.

Cleaning is deliberately conservative. It removes what cannot be indexed safely
(control and zero-width characters, ANSI escapes, HTML markup) and normalizes
whitespace, but it never rewrites wording and never drops a record without
counting it in the report.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import unicodedata
from dataclasses import dataclass, field
from html import unescape as html_unescape
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from .store import MAX_DOCUMENT_BYTES, TEXT_SUFFIXES, KnowledgeInputError, load_document
from .text_safety import clean_text

DATASET_SUFFIXES = (".csv", ".tsv", ".jsonl", ".ndjson", ".json", ".md", ".markdown", ".txt")
MANIFEST_NAME = ".yukinal-import.json"
MAX_FIELD_CHARS = 2_000_000
TITLE_LIMIT = 200
SOURCE_LIMIT = 200
TAG_LIMIT = 120
TAG_COUNT_LIMIT = 32
DOCUMENT_BYTE_BUDGET = MAX_DOCUMENT_BYTES - 8 * 1024

TITLE_FIELDS = ("title", "name", "subject", "question", "heading", "summary")
TEXT_FIELDS = (
    "text", "content", "body", "markdown", "answer", "description",
    "detail", "details", "document", "chunk", "passage", "article",
)
ID_FIELDS = ("id", "doc_id", "document_id", "slug", "key", "uid")
TAG_FIELDS = ("tags", "tag", "labels", "topics", "keywords", "category")
UPDATED_FIELDS = ("updated_at", "updated", "date", "modified", "published_at")

_SCRIPT = re.compile(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)\s*>", re.IGNORECASE | re.DOTALL)
_BREAK = re.compile(r"<\s*(?:br|/p|/div|/li|/tr|/h[1-6])\s*/?\s*>", re.IGNORECASE)
# Only markup from a known vocabulary is removed. Technical text legitimately
# contains angle brackets (`journalctl -u <unit>`), so a blanket `<[^>]*>` strip
# would delete placeholders that matter.
_HTML_TAG = re.compile(
    r"</?(?:p|br|div|span|b|i|em|strong|code|pre|ul|ol|li|dl|dt|dd|table|thead|tbody|tfoot"
    r"|tr|td|th|a|img|figure|figcaption|blockquote|hr|sub|sup|font|section|article|header"
    r"|footer|nav|main|aside|script|style|iframe|link|meta|body|html)\b[^<>]{0,300}>",
    re.IGNORECASE,
)
_BLANK_RUN = re.compile(r"\n{3,}")
_SPACE_RUN = re.compile(r"[ \t\f\v\u00a0\u2007\u202f]{2,}")
_SAFE_KEY = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_HEADING = re.compile(r"^#{1,6}[ \t]+\S")
_FRONT_MATTER = re.compile(r"\A(?:\ufeff)?(\+\+\+|---)\r?\n.*?\r?\n\1[ \t]*\r?\n", re.DOTALL)
_FULLWIDTH = str.maketrans(
    {**{code: code - 0xFEE0 for code in range(0xFF10, 0xFF1A)},
     **{code: code - 0xFEE0 for code in range(0xFF21, 0xFF3B)},
     **{code: code - 0xFEE0 for code in range(0xFF41, 0xFF5B)},
     0x3000: " "}
)


@dataclass(frozen=True)
class ImportOptions:
    """Field mapping and cleaning bounds for one dataset."""

    title_fields: tuple[str, ...] = ()
    text_fields: tuple[str, ...] = ()
    id_fields: tuple[str, ...] = ()
    tag_fields: tuple[str, ...] = ()
    updated_fields: tuple[str, ...] = ()
    source_label: str = ""
    input_format: str = ""
    environment: tuple[str, ...] = ("imported",)
    acl: tuple[str, ...] = ("internal",)
    server_tags: tuple[str, ...] = ()
    updated_at: str = ""
    min_chars: int = 40
    max_chars: int = 60_000
    strip_html: bool = True
    normalize_unicode: bool = True
    deduplicate: bool = True
    require_title: bool = True
    prune: bool = True
    limit: int = 0


@dataclass
class ImportReport:
    dataset: str = ""
    format: str = ""
    out: str = ""
    limit: int = field(default=0, repr=False)
    scanned: int = 0
    written: int = 0
    removed: int = 0
    duplicates: int = 0
    too_short: int = 0
    truncated: int = 0
    rejected: int = 0
    stripped_html: int = 0
    cleaned_characters: int = 0
    collapsed_whitespace: int = 0
    bytes: int = 0
    documents: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "format": self.format,
            "out": self.out,
            "scanned": self.scanned,
            "written": self.written,
            "removed": self.removed,
            "duplicates": self.duplicates,
            "tooShort": self.too_short,
            "truncated": self.truncated,
            "rejected": self.rejected,
            "strippedHtml": self.stripped_html,
            "cleanedCharacters": self.cleaned_characters,
            "collapsedWhitespace": self.collapsed_whitespace,
            "bytes": self.bytes,
            "documents": list(self.documents),
            "errors": list(self.errors),
        }


@dataclass(frozen=True)
class _Record:
    origin: str
    fields: dict[str, Any]


def _collapse(value: str) -> tuple[str, int]:
    collapsed = _SPACE_RUN.sub(" ", value)
    return collapsed, len(value) - len(collapsed)


def _clean(
    value: str, options: ImportOptions, report: ImportReport | None = None, *, count: bool = False,
) -> str:
    text = clean_text(value)
    if count and report is not None and len(text) != len(value):
        report.cleaned_characters += len(value) - len(text)
    if options.strip_html and _HTML_TAG.search(text):
        previous = text
        text = _SCRIPT.sub("\n", text)
        text = _BREAK.sub("\n", text)
        text = _HTML_TAG.sub("", text)
        text = html_unescape(text)
        if count and report is not None and text != previous:
            report.stripped_html += 1
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text, collapsed = _collapse(text)
    if count and report is not None:
        report.collapsed_whitespace += collapsed
    text = _BLANK_RUN.sub("\n\n", text).strip()
    if options.normalize_unicode:
        # Full-width ASCII letters and digits become half-width; punctuation is
        # left alone so Chinese sentence marks survive.
        text = text.translate(_FULLWIDTH)
        text = unicodedata.normalize("NFC", text)
    return text[:MAX_FIELD_CHARS]


def _as_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    return ""


def _lookup(fields: Mapping[str, Any], names: Sequence[str]) -> Any:
    lowered = {str(key).casefold().strip(): value for key, value in fields.items()}
    for name in names:
        if name.casefold() in lowered:
            value = lowered[name.casefold()]
            if _as_text(value).strip():
                return value
    return None


def _pick(fields: Mapping[str, Any], names: Sequence[str]) -> str:
    return _as_text(_lookup(fields, names)).strip()


def _join(fields: Mapping[str, Any], names: Sequence[str], separator: str = "\n\n") -> str:
    parts: list[str] = []
    for name in names:
        value = _lookup(fields, (name,))
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            parts.extend(_as_text(item).strip() for item in value if _as_text(item).strip())
        else:
            text = _as_text(value).strip()
            if text:
                parts.append(text)
    return separator.join(parts)


def _iter_csv(path: Path, report: ImportReport) -> Iterator[_Record]:
    raw = path.read_bytes()
    text = ""
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise KnowledgeInputError(f"{path.name} is not valid UTF-8 or GB18030")
    if path.suffix.casefold() == ".tsv":
        delimiter = "\t"
    else:
        try:
            delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = ","
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    if not reader.fieldnames:
        raise KnowledgeInputError(f"{path.name} has no header row")
    for number, row in enumerate(reader, 2):
        if report.limit and report.scanned >= report.limit:
            return
        report.scanned += 1
        if None in row:
            report.rejected += 1
            report.errors.append(f"{path.name}:{number}: row has more values than columns")
            continue
        fields = {str(key): value for key, value in row.items() if key is not None}
        if not any(_as_text(value).strip() for value in fields.values()):
            report.too_short += 1
            continue
        yield _Record(f"{path.name}:{number}", fields)


def _iter_jsonl(path: Path, report: ImportReport) -> Iterator[_Record]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as error:
        raise KnowledgeInputError(f"{path.name} is not valid UTF-8") from error
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if report.limit and report.scanned >= report.limit:
            return
        report.scanned += 1
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            report.rejected += 1
            report.errors.append(f"{path.name}:{number}: invalid JSON")
            continue
        if not isinstance(payload, Mapping):
            report.rejected += 1
            report.errors.append(f"{path.name}:{number}: record is not an object")
            continue
        yield _Record(f"{path.name}:{number}", {str(key): value for key, value in payload.items()})


def _iter_json(path: Path, report: ImportReport) -> Iterator[_Record]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError as error:
        raise KnowledgeInputError(f"{path.name} is not valid UTF-8") from error
    except json.JSONDecodeError as error:
        raise KnowledgeInputError(f"{path.name} is not valid JSON: {error.msg}") from error
    if isinstance(payload, Mapping):
        for key in ("records", "documents", "items", "data", "rows"):
            nested = payload.get(key)
            if isinstance(nested, list):
                payload = nested
                break
        else:
            payload = [payload]
    if not isinstance(payload, list):
        raise KnowledgeInputError(f"{path.name} must contain an array of records")
    for index, item in enumerate(payload):
        if report.limit and report.scanned >= report.limit:
            return
        report.scanned += 1
        if not isinstance(item, Mapping):
            report.rejected += 1
            report.errors.append(f"{path.name}[{index}]: record is not an object")
            continue
        yield _Record(f"{path.name}[{index}]", {str(key): value for key, value in item.items()})


def _iter_text(path: Path, report: ImportReport) -> Iterator[_Record]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as error:
        raise KnowledgeInputError(f"{path.name} is not valid UTF-8") from error
    if report.limit and report.scanned >= report.limit:
        return
    report.scanned += 1
    body = _FRONT_MATTER.sub("", text, count=1)
    yield _Record(path.name, {"text": body, "title": path.stem})


def _dataset_files(root: Path) -> list[Path]:
    return [
        path
        for path in sorted(root.rglob("*"))
        if path.is_file()
        and not path.is_symlink()
        and path.suffix.casefold() in DATASET_SUFFIXES
        and not any(part.startswith(".") for part in path.relative_to(root).parts)
    ]


def _iter_dataset(root: Path, report: ImportReport) -> Iterator[_Record]:
    files = _dataset_files(root)
    if not files:
        raise KnowledgeInputError("dataset directory contains no CSV, JSON, JSONL or text files")
    for path in files:
        suffix = path.suffix.casefold()
        if suffix in (".csv", ".tsv"):
            yield from _iter_csv(path, report)
        elif suffix in (".jsonl", ".ndjson"):
            yield from _iter_jsonl(path, report)
        elif suffix == ".json":
            yield from _iter_json(path, report)
        else:
            yield from _iter_text(path, report)


def detect_format(root: Path) -> str:
    if root.is_dir():
        return "directory"
    suffix = root.suffix.casefold()
    if suffix in (".csv", ".tsv"):
        return "csv"
    if suffix in (".jsonl", ".ndjson"):
        return "jsonl"
    if suffix == ".json":
        return "json"
    if suffix in TEXT_SUFFIXES:
        return "text"
    raise KnowledgeInputError(
        "dataset must be a .csv, .tsv, .json, .jsonl, .md/.markdown, .txt file or a directory"
    )


def _records(root: Path, fmt: str, report: ImportReport) -> Iterator[_Record]:
    if fmt == "directory":
        yield from _iter_dataset(root, report)
    elif fmt == "csv":
        yield from _iter_csv(root, report)
    elif fmt == "jsonl":
        yield from _iter_jsonl(root, report)
    elif fmt == "json":
        yield from _iter_json(root, report)
    else:
        yield from _iter_text(root, report)


def _slug(value: str, fallback: str) -> str:
    parts: list[str] = []
    current: list[str] = []
    for character in value.strip().casefold():
        if character.isalnum():
            current.append(character)
        elif current:
            parts.append("".join(current))
            current = []
    if current:
        parts.append("".join(current))
    return "-".join(parts)[:64].strip("-") or fallback


def _toml_string(value: str) -> str:
    # JSON string escaping is a subset of TOML basic-string escaping.
    return json.dumps(value, ensure_ascii=False)


def _render_document(metadata: Mapping[str, Any], body: str) -> str:
    lines = ["+++"]
    for key, value in metadata.items():
        if isinstance(value, list):
            lines.append(f"{key} = [" + ", ".join(_toml_string(str(item)) for item in value) + "]")
        else:
            lines.append(f"{key} = {_toml_string(str(value))}")
    lines.append("+++")
    return "\n".join(lines) + "\n\n" + body.strip() + "\n"


def _has_heading(body: str) -> bool:
    fenced = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if not fenced and _HEADING.match(stripped):
            return True
    return False


def _fit_bytes(body: str, budget: int) -> tuple[str, bool]:
    encoded = body.encode("utf-8")
    if len(encoded) <= budget:
        return body, False
    cut = encoded[:budget].decode("utf-8", errors="ignore")
    newline = cut.rfind("\n")
    if newline > budget // 2:
        cut = cut[:newline]
    return cut.rstrip() + "\n", True


def _document(
    record: _Record, options: ImportOptions, report: ImportReport, seen: set[str],
) -> tuple[str, dict[str, Any], str] | None:
    fields = record.fields
    title = _clean(
        _pick(fields, options.title_fields or TITLE_FIELDS), options, report, count=True,
    )[:TITLE_LIMIT]
    body = _join(fields, options.text_fields or TEXT_FIELDS)
    if not body.strip():
        excluded = {
            *(name.casefold() for name in TITLE_FIELDS),
            *(name.casefold() for name in ID_FIELDS),
            *(name.casefold() for name in TAG_FIELDS),
        }
        body = _join(fields, [key for key in fields if key.casefold() not in excluded])
    body = _clean(body, options, report, count=True)

    if not title:
        if options.require_title:
            report.rejected += 1
            report.errors.append(f"{record.origin}: no usable title field")
            return None
        title = record.origin[:TITLE_LIMIT]
    if len(body) < options.min_chars:
        report.too_short += 1
        return None
    if len(body) > options.max_chars:
        body = body[: options.max_chars].rstrip()
        report.truncated += 1
    if not _has_heading(body):
        body = f"# {title}\n\n{body}"

    digest = hashlib.sha256(f"{title}\0{body}".encode("utf-8")).hexdigest()
    if options.deduplicate:
        if digest in seen:
            report.duplicates += 1
            return None
        seen.add(digest)

    identifier = _clean(_pick(fields, options.id_fields or ID_FIELDS), options, report)
    filename = f"{_slug(identifier, digest[:8])}.md"

    tags: list[str] = []
    for key in options.tag_fields or TAG_FIELDS:
        raw = _lookup(fields, (key,))
        if raw is None:
            continue
        items = list(raw) if isinstance(raw, (list, tuple)) else re.split(r"[,;|]", _as_text(raw))
        for item in items:
            cleaned = _clean(_as_text(item), options, report).strip()[:TAG_LIMIT]
            if cleaned and cleaned not in tags:
                tags.append(cleaned)
    for tag in options.server_tags:
        if tag not in tags:
            tags.append(tag[:TAG_LIMIT])

    metadata: dict[str, Any] = {
        "title": title,
        "source": (_clean(options.source_label, options) or record.origin)[:SOURCE_LIMIT],
        "updated_at": (
            options.updated_at or _pick(fields, options.updated_fields or UPDATED_FIELDS) or "1970-01-01"
        )[:64],
        "environment": [value[:40] for value in options.environment][:8] or ["imported"],
        "server_tags": tags[:TAG_COUNT_LIMIT],
        "acl": [value[:40] for value in options.acl][:8] or ["internal"],
    }
    if identifier:
        metadata["dataset_id"] = identifier[:200]
    consumed = {
        name.casefold()
        for name in (
            *(options.title_fields or TITLE_FIELDS),
            *(options.text_fields or TEXT_FIELDS),
            *(options.id_fields or ID_FIELDS),
            *(options.tag_fields or TAG_FIELDS),
            *(options.updated_fields or UPDATED_FIELDS),
        )
    }
    extra_keys = 0
    for key, value in fields.items():
        if extra_keys >= 12 or not _SAFE_KEY.match(key) or key.casefold() in consumed:
            continue
        if key in metadata:
            continue
        text = _clean(_as_text(value), options, report)[:400]
        if text and text not in body:
            metadata[f"field_{key}"] = text
            extra_keys += 1

    body, clipped = _fit_bytes(body, DOCUMENT_BYTE_BUDGET)
    if clipped:
        report.truncated += 1
    return filename, metadata, body


def _read_manifest(destination: Path) -> list[str]:
    """Names written by the previous run, so a re-import can drop stale files."""
    path = destination / MANIFEST_NAME
    if path.is_symlink() or not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    documents = payload.get("documents") if isinstance(payload, Mapping) else None
    if not isinstance(documents, list):
        return []
    return [name for name in documents if isinstance(name, str) and Path(name).name == name]


def _write_manifest(destination: Path, dataset: str, documents: Sequence[str]) -> None:
    import tempfile
    payload = {"dataset": dataset, "documents": sorted(documents)}
    path = destination / MANIFEST_NAME
    if path.is_symlink():
        raise KnowledgeInputError("manifest path must not be a symbolic link")
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f"{MANIFEST_NAME}.", suffix=".tmp", dir=destination)
    try:
        offset = 0
        while offset < len(encoded):
            offset += os.write(fd, encoded[offset:])
        os.close(fd)
        fd = -1
        os.replace(tmp_name, path)
    except Exception:
        if fd >= 0:
            os.close(fd)
        Path(tmp_name).unlink(missing_ok=True)
        raise


def import_dataset(
    dataset: str | Path, out: str | Path, options: ImportOptions | None = None,
) -> ImportReport:
    """Read ``dataset``, clean every record, and write corpus documents under ``out``."""
    options = options or ImportOptions()
    root = Path(dataset).expanduser()
    if root.is_symlink():
        raise KnowledgeInputError("dataset must not be a symbolic link")
    try:
        root = root.resolve(strict=True)
    except OSError as error:
        raise KnowledgeInputError("dataset path does not exist") from error
    destination = Path(out).expanduser().resolve(strict=False)
    if destination == root or root in destination.parents:
        raise KnowledgeInputError("output directory must be outside the dataset")
    if destination.exists() and not destination.is_dir():
        raise KnowledgeInputError("output path must be a directory")
    if options.min_chars < 0 or options.max_chars < options.min_chars:
        raise KnowledgeInputError("character bounds are invalid")
    if options.limit < 0:
        raise KnowledgeInputError("limit must not be negative")

    fmt = options.input_format or detect_format(root)
    if fmt not in {"directory", "csv", "jsonl", "json", "text"}:
        raise KnowledgeInputError("input format must be directory, csv, jsonl, json or text")
    if fmt == "directory" and not root.is_dir():
        raise KnowledgeInputError("input format directory requires a directory dataset")
    if fmt != "directory" and root.is_dir():
        raise KnowledgeInputError(f"input format {fmt} requires a single-file dataset")
    report = ImportReport(dataset=str(root), format=fmt, out=str(destination), limit=options.limit)
    destination.mkdir(parents=True, exist_ok=True)

    planned: list[tuple[Path, dict[str, Any], str]] = []
    used: set[str] = set()
    dedupe: set[str] = set()
    for record in _records(root, fmt, report):
        document = _document(record, options, report, dedupe)
        if document is None:
            continue
        filename, metadata, body = document
        candidate, counter = filename, 2
        while candidate in used:
            candidate = f"{Path(filename).stem}-{counter}.md"
            counter += 1
        used.add(candidate)
        planned.append((destination / candidate, metadata, body))

    for target, metadata, body in planned:
        payload = _render_document(metadata, body)
        try:
            if target.is_symlink():
                raise KnowledgeInputError("refusing to overwrite symbolic link in output directory")
            encoded = payload.encode("utf-8")
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(target, flags, 0o600)
            try:
                offset = 0
                while offset < len(encoded):
                    offset += os.write(fd, encoded[offset:])
            finally:
                os.close(fd)
            load_document(target, destination)
        except (OSError, KnowledgeInputError) as error:
            target.unlink(missing_ok=True)
            report.rejected += 1
            report.errors.append(f"{target.name}: {error}")
            continue
        report.written += 1
        report.bytes += len(payload.encode("utf-8"))
        if len(report.documents) < 500:
            report.documents.append(target.name)

    if not report.written and not report.errors:
        report.errors.append("dataset produced no indexable document")

    written_names = {target.name for target, _, _ in planned}
    if options.prune:
        for name in _read_manifest(destination):
            if name in written_names:
                continue
            stale = destination / name
            if stale.is_symlink() or not stale.is_file():
                continue
            try:
                stale.unlink()
            except OSError as error:
                report.errors.append(f"{name}: cannot remove stale document ({error.__class__.__name__})")
                continue
            report.removed += 1
    if report.written:
        try:
            _write_manifest(destination, report.dataset, sorted(written_names))
        except OSError as error:
            report.errors.append(f"cannot write import manifest: {error.__class__.__name__}")
    return report


def preview_import(dataset: str | Path, options: ImportOptions | None = None) -> ImportReport:
    """Run the full pipeline against a scratch directory and remove the output."""
    scratch = Path(tempfile.mkdtemp(prefix="yukinal-import-"))
    try:
        report = import_dataset(dataset, scratch, options)
        report.out = ""
        return report
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
