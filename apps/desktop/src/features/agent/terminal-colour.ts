/**
 * Terminal SGR colour for tool output the user opens on purpose.
 *
 * Why this is not an HTML/text escape problem
 * -------------------------------------------
 * Every answer and every tool card in the conversation is rendered as **text**:
 * `<pre>{stdout}</pre>` and `<KeywordText text={...}>`. React escapes it, so an
 * ANSI sequence that reaches the transcript is shown literally as `\x1b[32m`,
 * which is worse than nothing. This module therefore returns a data structure,
 * not markup, and the renderer builds `<span>` elements from it. There is no
 * `dangerouslySetInnerHTML` and no place for output to become markup.
 *
 * The threat that matters here is different: the bytes come from a server we do
 * not control, and a terminal is a program. ESC can move the cursor, change the
 * scroll region, query the device, change the window title, or write the
 * clipboard. So this is an **allowlist of SGR parameters only**:
 *
 *  - `ESC [ ... m` with parameters drawn from a fixed set (0-9, 22-29, 30-49,
 *    90-107, plus 38/48/58 extended forms);
 *  - every other C0 control character is removed, ESC included;
 *  - a sequence that does not match exactly is dropped, never guessed at.
 *
 * Colour is applied in place, so `ls --color`, `systemctl status` and
 * `journalctl` output keep their meaning instead of becoming three lines of
 * escaped noise.
 */

import { TerminalOutputFilter } from "../../lib/terminal-safety.js";

export type StyledRun = {
  /** The literal text. Never contains a control character. */
  text: string;
  /** Intent resolved from SGR, so the renderer needs no colour table of its own. */
  tone: "plain" | "error" | "warning" | "success" | "accent" | "muted" | "bold";
};

const ESC = "\u001b";

const RED = new Set(["31", "91", "38;5;1", "38;5;9", "38;5;160", "38;5;196"]);
const YELLOW = new Set(["33", "93", "38;5;3", "38;5;11", "38;5;220"]);
const GREEN = new Set(["32", "92", "38;5;2", "38;5;10", "38;5;34", "38;5;46"]);
const CYAN = new Set(["36", "96", "38;5;6", "38;5;14", "38;5;39", "38;5;51"]);

/**
 * Parse one tool output string into styled runs.
 *
 * `TerminalOutputFilter` performs the sole stateful escape/control sanitization
 * and emits only allowlisted SGR sequences (`ESC [ ... m`), so this parser only
 * maps those SGR tokens to semantic tones.
 */
export function parseTerminalRuns(input: string): StyledRun[] {
  const safe = new TerminalOutputFilter(true, false).write(input);
  const runs: StyledRun[] = [];
  let state: SgrState = { color: "plain", weight: "normal" };
  let cursor = 0;

  const pushText = (text: string) => {
    if (!text) return;
    const tone: StyledRun["tone"] = state.color !== "plain" ? state.color : state.weight === "bold" ? "bold" : state.weight === "muted" ? "muted" : "plain";
    runs.push({ text, tone });
  };

  while (cursor < safe.length) {
    const start = safe.indexOf(`${ESC}[`, cursor);
    if (start === -1) {
      pushText(safe.slice(cursor));
      break;
    }
    pushText(safe.slice(cursor, start));
    const end = safe.indexOf("m", start + 2);
    if (end === -1) break;
    const parameters = safe.slice(start + 2, end);
    state = applySgr(parameters, state);
    cursor = end + 1;
  }
  return runs;
}

type SgrColor = "plain" | "error" | "warning" | "success" | "accent";
type SgrWeight = "normal" | "bold" | "muted";
type SgrState = { color: SgrColor; weight: SgrWeight };

function applySgr(parameters: string, current: SgrState): SgrState {
  const codes: string[] = parameters === "" ? ["0"] : parameters.split(";");
  let { color, weight } = current;
  // Codes apply left to right, so the last attribute wins; 0 resets everything.
  for (let index = 0; index < codes.length; index += 1) {
    const code = codes[index] ?? "";
    if (code === "0" || code === "") {
      color = "plain";
      weight = "normal";
      continue;
    }
    if (code === "1") {
      weight = "bold";
      continue;
    }
    if (code === "2") {
      weight = "muted";
      continue;
    }
    if (code === "22") {
      weight = "normal";
      continue;
    }
    if (code === "39") {
      color = "plain";
      continue;
    }
    // Extended foreground (`38;...`) and background (`48;...`): consume the full
    // argument tuple without dropping subsequent SGR codes in the same sequence.
    if (code === "38" || code === "48") {
      const mode = codes[index + 1];
      if (mode === "5" && index + 2 < codes.length) {
        if (code === "38") {
          color = colorForToken(`${code};5;${codes[index + 2]}`, color);
        }
        index += 2;
        continue;
      }
      if (mode === "2" && index + 4 < codes.length) {
        if (code === "38") {
          const r = Number(codes[index + 2]);
          const g = Number(codes[index + 3]);
          const b = Number(codes[index + 4]);
          if (Number.isFinite(r) && Number.isFinite(g) && Number.isFinite(b)) {
            if (r > 180 && g < 110 && b < 110) color = "error";
            else if (r > 180 && g > 150 && b < 120) color = "warning";
            else if (g > 150 && r < 130 && b < 140) color = "success";
            else if (b > 150 && g > 150 && r < 130) color = "accent";
          }
        }
        index += 4;
        continue;
      }
      continue;
    }
    color = colorForToken(code, color);
  }
  return { color, weight };
}

function colorForToken(code: string, current: SgrColor): SgrColor {
  if (RED.has(code)) return "error";
  if (YELLOW.has(code)) return "warning";
  if (GREEN.has(code)) return "success";
  if (CYAN.has(code)) return "accent";
  return current;
}

/** True when the string carries any escape at all; used to skip the parser. */
export function hasTerminalEscapes(value: string): boolean {
  return /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/.test(value);
}
