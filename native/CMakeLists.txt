cmake_minimum_required(VERSION 3.24)
project(yukinal_native VERSION 0.1.0 LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# One checked-in read-only probe catalog is shared with the Python runtime.
set(YUKINAL_TOOLKIT_CATALOG "${CMAKE_CURRENT_SOURCE_DIR}/../agent/src/yukinal_ssh/toolkit_catalog.json")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${YUKINAL_TOOLKIT_CATALOG}")
file(READ "${YUKINAL_TOOLKIT_CATALOG}" YUKINAL_SNAPSHOT_TOOLKIT_CATALOG)
configure_file(cmake/snapshot_toolkit_data.hpp.in generated/yukinal/snapshot_toolkit_data.hpp @ONLY)

if(MSVC)
  # The desktop installer must run on machines without a separately installed
  # Visual C++ Redistributable; keep the standalone service self-contained.
  set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>" CACHE STRING "" FORCE)
endif()

option(YUKINAL_BUILD_TESTS "Build the SSH service tests" ON)
option(YUKINAL_FETCH_DEPS "Fetch pinned third-party source dependencies" ON)
option(YUKINAL_BUNDLE_WINDOWS_OPENSSL "Build a static OpenSSL crypto backend for Windows libssh2" ON)
option(YUKINAL_ENABLE_SSH_MOCK_TEST "Register the Paramiko SSH mock test when Paramiko is installed" ON)
option(YUKINAL_ENABLE_SSH_CONTAINER_TEST "Register the real OpenSSH container integration test" OFF)
option(YUKINAL_ENABLE_AGENT_TESTS "Register Python Agent Runtime tests when dependencies are installed" ON)
option(YUKINAL_BUILD_SSH_SERVICE "Build the standalone C++ SSH service" ON)
option(YUKINAL_BUILD_DESKTOP_HOST "Build the C++ desktop host that embeds the React UI" ON)

if(YUKINAL_FETCH_DEPS)
  include(FetchContent)

  if(YUKINAL_BUILD_SSH_SERVICE AND WIN32 AND YUKINAL_BUNDLE_WINDOWS_OPENSSL)
    include(ExternalProject)
    find_program(YUKINAL_PERL_EXECUTABLE NAMES perl perl.exe REQUIRED)
    find_program(YUKINAL_NMAKE_EXECUTABLE NAMES nmake nmake.exe REQUIRED)
    execute_process(
      COMMAND "${YUKINAL_PERL_EXECUTABLE}" -MIPC::Cmd -MLocale::Maketext::Simple -e "1"
      RESULT_VARIABLE YUKINAL_PERL_MODULES_RESULT
      OUTPUT_QUIET
      ERROR_QUIET
    )
    if(NOT YUKINAL_PERL_MODULES_RESULT EQUAL 0)
      message(FATAL_ERROR
        "The Windows OpenSSL build needs a full Perl distribution (for example Strawberry Perl); "
        "the selected Perl is missing IPC::Cmd or Locale::Maketext::Simple. "
        "Set YUKINAL_PERL_EXECUTABLE to the full Perl executable.")
    endif()

    set(YUKINAL_OPENSSL_INSTALL_DIR "${CMAKE_BINARY_DIR}/_deps/openssl-install")
    set(YUKINAL_OPENSSL_CRYPTO_LIBRARY "${YUKINAL_OPENSSL_INSTALL_DIR}/lib/libcrypto.lib")
    set(YUKINAL_OPENSSL_SSL_LIBRARY "${YUKINAL_OPENSSL_INSTALL_DIR}/lib/libssl.lib")
    set(YUKINAL_OPENSSL_INCLUDE_DIR "${YUKINAL_OPENSSL_INSTALL_DIR}/include")
    file(MAKE_DIRECTORY "${YUKINAL_OPENSSL_INCLUDE_DIR}")
    set(YUKINAL_USE_BUNDLED_OPENSSL TRUE)
    set(OPENSSL_USE_STATIC_LIBS TRUE)
    set(OPENSSL_INCLUDE_DIR "${YUKINAL_OPENSSL_INCLUDE_DIR}")
    set(OPENSSL_CRYPTO_LIBRARY "${YUKINAL_OPENSSL_CRYPTO_LIBRARY}")
    set(OPENSSL_CRYPTO_LIBRARIES "${YUKINAL_OPENSSL_CRYPTO_LIBRARY}")
    set(OPENSSL_SSL_LIBRARY "${YUKINAL_OPENSSL_SSL_LIBRARY}")
    set(OPENSSL_SSL_LIBRARIES "${YUKINAL_OPENSSL_SSL_LIBRARY};${YUKINAL_OPENSSL_CRYPTO_LIBRARY}")
    set(OPENSSL_VERSION "3.5.9")
    set(OpenSSL_VERSION "3.5.9")
    list(PREPEND CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}/cmake")

    if(CMAKE_SIZEOF_VOID_P EQUAL 4)
      set(YUKINAL_OPENSSL_TARGET VC-WIN32)
    elseif(CMAKE_GENERATOR_PLATFORM MATCHES "ARM64" OR
           CMAKE_SYSTEM_PROCESSOR MATCHES "ARM64|aarch64" OR
           "$ENV{VSCMD_ARG_TGT_ARCH}" STREQUAL "arm64")
      set(YUKINAL_OPENSSL_TARGET VC-WIN64-ARM)
    else()
      set(YUKINAL_OPENSSL_TARGET VC-WIN64A)
    endif()

    ExternalProject_Add(yukinal_openssl
      URL "https://github.com/openssl/openssl/releases/download/openssl-3.5.9/openssl-3.5.9.tar.gz"
      URL_HASH SHA256=603f5602e2eef00d77fbd429d34dcd5822bb301757a1bc9cdb24c670f1eb859a
      DOWNLOAD_EXTRACT_TIMESTAMP TRUE
      BUILD_IN_SOURCE TRUE
      CONFIGURE_COMMAND
        "${YUKINAL_PERL_EXECUTABLE}" <SOURCE_DIR>/Configure ${YUKINAL_OPENSSL_TARGET}
        no-shared no-tests no-apps no-docs no-makedepend no-asm
        --prefix=${YUKINAL_OPENSSL_INSTALL_DIR}
        --openssldir=${YUKINAL_OPENSSL_INSTALL_DIR}/ssl
      BUILD_COMMAND "${YUKINAL_NMAKE_EXECUTABLE}"
      INSTALL_COMMAND "${YUKINAL_NMAKE_EXECUTABLE}" install_sw
      USES_TERMINAL_CONFIGURE TRUE
      USES_TERMINAL_BUILD TRUE
      USES_TERMINAL_INSTALL TRUE
    )
  endif()

  set(JSON_BuildTests OFF CACHE INTERNAL "")
  FetchContent_Declare(
    nlohmann_json
    GIT_REPOSITORY https://github.com/nlohmann/json.git
    GIT_TAG v3.11.3
    GIT_SHALLOW TRUE
  )
  FetchContent_MakeAvailable(nlohmann_json)

  if(YUKINAL_BUILD_SSH_SERVICE)
    set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
    set(BUILD_STATIC_LIBS ON CACHE BOOL "" FORCE)
    set(BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
    set(BUILD_TESTING OFF CACHE BOOL "" FORCE)
    set(LIBSSH2_BUILD_DOCS OFF CACHE BOOL "" FORCE)
    set(ENABLE_ZLIB_COMPRESSION OFF CACHE BOOL "" FORCE)
    if(WIN32 AND YUKINAL_BUNDLE_WINDOWS_OPENSSL)
      set(CRYPTO_BACKEND OpenSSL CACHE STRING "" FORCE)
      # Skip libssh2's optional BoringSSL probe: the bundled OpenSSL headers are
      # generated by the external build and do not exist during CMake configure.
      set(HAVE_BORINGSSL FALSE)
    elseif(WIN32)
      # The host already requires OpenSSL for certificate validation and TLS.
      # Use that same verified dependency for libssh2: WinCNG omits modern
      # Curve25519/Ed25519/AES-GCM methods and can fail before host-key probing.
      set(CRYPTO_BACKEND OpenSSL CACHE STRING "" FORCE)
    else()
      # The service is shipped as a standalone desktop resource. Prefer static OpenSSL
      # archives so the installed service does not depend on a developer's OpenSSL path.
      set(OPENSSL_USE_STATIC_LIBS TRUE)
      set(CRYPTO_BACKEND OpenSSL CACHE STRING "" FORCE)
    endif()
    FetchContent_Declare(
      libssh2
      GIT_REPOSITORY https://github.com/libssh2/libssh2.git
      # Includes the WinCNG fixed-width mpint normalization fix for intermittent KEX failures.
      GIT_TAG f216bbe3aa5ec02033de53ed0809a2461fc062c7
      GIT_SHALLOW FALSE
    )
    FetchContent_MakeAvailable(libssh2)
    if(WIN32 AND YUKINAL_BUNDLE_WINDOWS_OPENSSL AND TARGET libssh2_static)
      add_dependencies(libssh2_static yukinal_openssl)
    endif()
  endif()

  if(YUKINAL_BUILD_SSH_SERVICE OR YUKINAL_BUILD_DESKTOP_HOST)
    FetchContent_Declare(
      cpp_httplib
      GIT_REPOSITORY https://github.com/yhirose/cpp-httplib.git
      GIT_TAG v0.18.3
      GIT_SHALLOW TRUE
    )
    set(HTTPLIB_COMPILE OFF CACHE BOOL "" FORCE)
    set(HTTPLIB_INSTALL OFF CACHE BOOL "" FORCE)
    set(HTTPLIB_TEST OFF CACHE BOOL "" FORCE)
    set(HTTPLIB_USE_OPENSSL_IF_AVAILABLE OFF CACHE BOOL "" FORCE)
    set(HTTPLIB_USE_WOLFSSL_IF_AVAILABLE OFF CACHE BOOL "" FORCE)
    set(HTTPLIB_USE_MBEDTLS_IF_AVAILABLE OFF CACHE BOOL "" FORCE)
    set(HTTPLIB_USE_ZLIB_IF_AVAILABLE OFF CACHE BOOL "" FORCE)
    set(HTTPLIB_USE_BROTLI_IF_AVAILABLE OFF CACHE BOOL "" FORCE)
    set(HTTPLIB_USE_ZSTD_IF_AVAILABLE OFF CACHE BOOL "" FORCE)
    FetchContent_MakeAvailable(cpp_httplib)
  endif()
else()
  find_package(nlohmann_json 3.11 CONFIG REQUIRED)
  if(YUKINAL_BUILD_SSH_SERVICE)
    find_package(libssh2 CONFIG REQUIRED)
  endif()
  if(YUKINAL_BUILD_SSH_SERVICE OR YUKINAL_BUILD_DESKTOP_HOST)
    find_path(HTTPLIB_INCLUDE_DIR httplib.h REQUIRED)
  endif()
endif()

find_package(Threads REQUIRED)
if(YUKINAL_BUILD_TESTS)
  enable_testing()
endif()
if(YUKINAL_BUILD_SSH_SERVICE)
  # Keep libssh2 on the crypto major version validated by the SSH integration
  # tests; OpenSSL 4 currently changes the macOS Ed25519 handshake behavior.
  find_package(OpenSSL 3.0...<4.0 REQUIRED COMPONENTS Crypto SSL)
endif()

if(YUKINAL_BUILD_SSH_SERVICE)
add_library(yukinal_ssh_core
  src/config.cpp
  src/host_certificate.cpp
  src/host_key.cpp
  src/policy.cpp
  src/ssh.cpp
  src/ssh_credentials.cpp
  src/http_service.cpp
)
target_include_directories(yukinal_ssh_core PUBLIC include "${CMAKE_CURRENT_BINARY_DIR}/generated")
if(YUKINAL_FETCH_DEPS)
  target_include_directories(yukinal_ssh_core PRIVATE ${cpp_httplib_SOURCE_DIR})
else()
  target_include_directories(yukinal_ssh_core PRIVATE ${HTTPLIB_INCLUDE_DIR})
endif()
target_link_libraries(yukinal_ssh_core
  PUBLIC nlohmann_json::nlohmann_json
  PRIVATE libssh2::libssh2 Threads::Threads OpenSSL::SSL OpenSSL::Crypto
)
target_compile_definitions(yukinal_ssh_core PRIVATE CPPHTTPLIB_OPENSSL_SUPPORT)
if(MSVC)
  # SSH diagnostics and tests include UTF-8 Chinese user-facing text. Do not let
  # the active Windows console code page change how those source files compile.
  target_compile_options(yukinal_ssh_core PUBLIC /utf-8)
endif()
if(WIN32 AND YUKINAL_FETCH_DEPS AND YUKINAL_BUNDLE_WINDOWS_OPENSSL)
  add_dependencies(yukinal_ssh_core yukinal_openssl)
endif()
if(WIN32)
  target_compile_definitions(yukinal_ssh_core PRIVATE NOMINMAX WIN32_LEAN_AND_MEAN)
  target_link_libraries(yukinal_ssh_core PRIVATE ws2_32 bcrypt)
endif()

add_executable(yukinal-ssh-service src/main.cpp)
target_link_libraries(yukinal-ssh-service PRIVATE yukinal_ssh_core)

if(YUKINAL_BUILD_TESTS)
  enable_testing()
  add_executable(yukinal_ssh_tests
    tests/test_main.cpp
    tests/test_config.cpp
    tests/test_host_key.cpp
    tests/test_policy.cpp
    tests/test_snapshot_toolkit.cpp
    tests/test_network.cpp
    tests/test_credentials.cpp
  )
  target_include_directories(yukinal_ssh_tests PRIVATE tests src)
  if(YUKINAL_FETCH_DEPS)
    target_include_directories(yukinal_ssh_tests PRIVATE ${cpp_httplib_SOURCE_DIR})
  else()
    target_include_directories(yukinal_ssh_tests PRIVATE ${HTTPLIB_INCLUDE_DIR})
  endif()
  target_compile_definitions(yukinal_ssh_tests PRIVATE CPPHTTPLIB_OPENSSL_SUPPORT)
  target_link_libraries(yukinal_ssh_tests PRIVATE yukinal_ssh_core libssh2::libssh2 OpenSSL::SSL OpenSSL::Crypto)
  if(YUKINAL_FETCH_DEPS AND CRYPTO_BACKEND STREQUAL "OpenSSL")
    target_compile_definitions(yukinal_ssh_tests PRIVATE YUKINAL_EXPECT_OPENSSL_BACKEND)
  endif()
  add_test(NAME yukinal_ssh_tests COMMAND yukinal_ssh_tests)

  find_package(Python3 3.11 COMPONENTS Interpreter REQUIRED)
  # Every `agent/tests/test_*.py` module is covered by the single `python_agent_tests`
  # target below (it used to be a `test_agent_*.py` glob plus one-off registrations of
  # `test_client.py` / `test_service_integration.py`). Registering modules in two places
  # double-counted them and left `test_network_snapshot.py`, `test_provider_store.py`,
  # `test_reasoning_effort.py` and `test_system_snapshot.py` out of every gate.
  add_test(
    NAME ssh_container_harness_tests
    COMMAND ${Python3_EXECUTABLE} -m unittest discover -s ${CMAKE_CURRENT_SOURCE_DIR}/../scripts -p test_ssh_container.py -v
  )

  if(YUKINAL_ENABLE_AGENT_TESTS)
    execute_process(
      COMMAND ${Python3_EXECUTABLE} -c "import jsonschema, langgraph, mcp; import langgraph.checkpoint.sqlite.aio"
      RESULT_VARIABLE YUKINAL_AGENT_IMPORT_RESULT
      OUTPUT_QUIET
      ERROR_QUIET
    )
    if(YUKINAL_AGENT_IMPORT_RESULT EQUAL 0)
      add_test(
        NAME python_agent_tests
        COMMAND ${Python3_EXECUTABLE} -m unittest discover -s ${CMAKE_CURRENT_SOURCE_DIR}/../agent/tests -p test_*.py -v
      )
      set(YUKINAL_AGENT_TEST_TIMEOUT 300)
      if(WIN32 OR APPLE)
        # Hosted Windows and Intel macOS runners execute the full async Agent
        # suite substantially slower than Linux, especially the long
        # durable-context and sustained-goal workflows.
        set(YUKINAL_AGENT_TEST_TIMEOUT 600)
      endif()
      set_tests_properties(python_agent_tests PROPERTIES
        ENVIRONMENT "PYTHONPATH=${CMAKE_CURRENT_SOURCE_DIR}/../agent/src;YUKINAL_SSH_SERVICE_BINARY=$<TARGET_FILE:yukinal-ssh-service>"
        TIMEOUT ${YUKINAL_AGENT_TEST_TIMEOUT}
      )
    else()
      message(STATUS "Agent dependencies are not installed; python_agent_tests is not registered (install agent[agent])")
    endif()
  endif()

  if(YUKINAL_ENABLE_SSH_MOCK_TEST)
    execute_process(
      COMMAND ${Python3_EXECUTABLE} -c "import paramiko"
      RESULT_VARIABLE YUKINAL_PARAMIKO_IMPORT_RESULT
      OUTPUT_QUIET
      ERROR_QUIET
    )
    if(YUKINAL_PARAMIKO_IMPORT_RESULT EQUAL 0)
      add_test(
        NAME ssh_mock_integration
        COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/../scripts/test_ssh_mock.py
                --service-binary $<TARGET_FILE:yukinal-ssh-service>
      )
      set_tests_properties(ssh_mock_integration PROPERTIES
        ENVIRONMENT_MODIFICATION "PYTHONPATH=path_list_prepend:${CMAKE_CURRENT_SOURCE_DIR}/../agent/src"
        TIMEOUT 60
      )

      execute_process(
        COMMAND ${Python3_EXECUTABLE} -c "import jsonschema, langgraph, mcp; import langgraph.checkpoint.sqlite.aio"
        RESULT_VARIABLE YUKINAL_AGENT_MOCK_IMPORT_RESULT
        OUTPUT_QUIET
        ERROR_QUIET
      )
      if(YUKINAL_AGENT_MOCK_IMPORT_RESULT EQUAL 0)
        add_test(
          NAME agent_ssh_mock_integration
          COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/../scripts/test_ssh_mock.py
                  --service-binary $<TARGET_FILE:yukinal-ssh-service> --agent-runtime-only
        )
        set_tests_properties(agent_ssh_mock_integration PROPERTIES
          ENVIRONMENT_MODIFICATION "PYTHONPATH=path_list_prepend:${CMAKE_CURRENT_SOURCE_DIR}/../agent/src"
          TIMEOUT 60
        )
      else()
        message(STATUS "Agent dependencies are not installed; agent_ssh_mock_integration is not registered")
      endif()
    else()
      message(STATUS "Paramiko is not installed; ssh_mock_integration is not registered (install agent[test])")
    endif()
  endif()

  if(YUKINAL_ENABLE_SSH_CONTAINER_TEST)
    add_test(
      NAME openssh_container_integration
      COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/../scripts/test_ssh_container.py
              --service-binary $<TARGET_FILE:yukinal-ssh-service>
    )
    set_tests_properties(openssh_container_integration PROPERTIES
      ENVIRONMENT "PYTHONPATH=${CMAKE_CURRENT_SOURCE_DIR}/../agent/src"
      TIMEOUT 180
    )
  endif()
endif()
endif()

if(YUKINAL_BUILD_DESKTOP_HOST)
  if(YUKINAL_FETCH_DEPS)
    FetchContent_Declare(
      yukinal_sqlite
      URL https://www.sqlite.org/2026/sqlite-amalgamation-3540000.zip
      URL_HASH SHA3_256=7b670a62fdfbd672b75fef004cb703c8a3e87d3a5cc7d675b4a08337004a2d93
      DOWNLOAD_EXTRACT_TIMESTAMP TRUE
    )
    FetchContent_GetProperties(yukinal_sqlite)
    if(NOT yukinal_sqlite_POPULATED)
      if(POLICY CMP0169)
        cmake_policy(PUSH)
        cmake_policy(SET CMP0169 OLD)
      endif()
      FetchContent_Populate(yukinal_sqlite)
      if(POLICY CMP0169)
        cmake_policy(POP)
      endif()
    endif()
    add_library(yukinal_sqlite STATIC
      "${yukinal_sqlite_SOURCE_DIR}/sqlite3.c"
    )
    target_include_directories(yukinal_sqlite PUBLIC
      "${yukinal_sqlite_SOURCE_DIR}"
    )
    target_compile_definitions(yukinal_sqlite PRIVATE
      SQLITE_THREADSAFE=1
      SQLITE_DQS=0
      SQLITE_OMIT_LOAD_EXTENSION
    )
    add_library(SQLite::SQLite3 ALIAS yukinal_sqlite)
  else()
    find_package(SQLite3 REQUIRED)
  endif()

  if(YUKINAL_FETCH_DEPS)
    set(WEBVIEW_BUILD ON CACHE BOOL "" FORCE)
    set(WEBVIEW_BUILD_TESTS OFF CACHE BOOL "" FORCE)
    set(WEBVIEW_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
    set(WEBVIEW_BUILD_DOCS OFF CACHE BOOL "" FORCE)
    set(WEBVIEW_ENABLE_PACKAGING OFF CACHE BOOL "" FORCE)
    # Settings9 provides native CSS app-region drag/no-drag support.
    set(WEBVIEW_MSWEBVIEW2_VERSION "1.0.2903.40" CACHE STRING "MS WebView2 version" FORCE)
    FetchContent_Declare(
      webview
      GIT_REPOSITORY https://github.com/webview/webview.git
      GIT_TAG 3ab4b5d722438fc8a13e6ca830c5e2372d19a01d
      GIT_SHALLOW FALSE
    )
    FetchContent_MakeAvailable(webview)
  else()
    find_package(webview 0.12 CONFIG REQUIRED)
  endif()

  file(READ "${CMAKE_CURRENT_SOURCE_DIR}/../package.json" YUKINAL_ROOT_PACKAGE_JSON)
  string(REGEX MATCH "\"version\"[ \t]*:[ \t]*\"([^\"]+)\"" YUKINAL_VERSION_MATCH
    "${YUKINAL_ROOT_PACKAGE_JSON}")
  if(NOT YUKINAL_VERSION_MATCH)
    message(FATAL_ERROR "Could not read the desktop version from the root package.json")
  endif()
  set(YUKINAL_DESKTOP_VERSION "${CMAKE_MATCH_1}")

  add_library(yukinal_desktop_host_core
    desktop_host/src/content_hash.cpp
    desktop_host/src/credential_store.cpp
    desktop_host/src/database.cpp
    desktop_host/src/desktop_approval.cpp
    desktop_host/src/desktop_mcp.cpp
    desktop_host/src/desktop_oauth.cpp
    desktop_host/src/desktop_ssh.cpp
    desktop_host/src/desktop_target.cpp
    desktop_host/src/desktop_terminal.cpp
    desktop_host/src/host_trust.cpp
    desktop_host/src/ipc_router.cpp
    desktop_host/src/ipc_dispatcher.cpp
    desktop_host/src/watch_scheduler.cpp
    desktop_host/src/local_paths.cpp
    desktop_host/src/network_proxy.cpp
    desktop_host/src/remote_drag.cpp
    desktop_host/src/sftp_transfer_backend.cpp
    desktop_host/src/sidecar.cpp
    desktop_host/src/transfer_history.cpp
    desktop_host/src/transfer_local.cpp
    desktop_host/src/transfer_manager.cpp
    desktop_host/src/transfer_types.cpp
  )
  target_include_directories(yukinal_desktop_host_core PUBLIC desktop_host/include)
  # The Streamable HTTP MCP transport uses the same httplib as the in-process SSH
  # core. CPPHTTPLIB_OPENSSL_SUPPORT changes the header-only library's layout, so
  # both libraries in one binary must agree; gate it on the same option that
  # enables (and finds OpenSSL for) the SSH core.
  if(YUKINAL_FETCH_DEPS)
    target_include_directories(yukinal_desktop_host_core PRIVATE ${cpp_httplib_SOURCE_DIR})
  else()
    target_include_directories(yukinal_desktop_host_core PRIVATE ${HTTPLIB_INCLUDE_DIR})
  endif()
  if(YUKINAL_BUILD_SSH_SERVICE)
    target_compile_definitions(yukinal_desktop_host_core PRIVATE CPPHTTPLIB_OPENSSL_SUPPORT)
    target_link_libraries(yukinal_desktop_host_core PRIVATE OpenSSL::SSL OpenSSL::Crypto)
  endif()
  if(MSVC)
    # The host surfaces user-facing reasons (network proxy, credentials) in UTF-8
    # Chinese; MSVC otherwise reads them in the active code page and derails.
    target_compile_options(yukinal_desktop_host_core PUBLIC /utf-8)
  endif()
  target_link_libraries(yukinal_desktop_host_core
    PUBLIC nlohmann_json::nlohmann_json SQLite::SQLite3
  )
  target_link_libraries(yukinal_desktop_host_core PRIVATE Threads::Threads)
  if(YUKINAL_BUILD_SSH_SERVICE)
    target_include_directories(yukinal_desktop_host_core PRIVATE src)
    target_link_libraries(yukinal_desktop_host_core PRIVATE yukinal_ssh_core)
    target_compile_definitions(yukinal_desktop_host_core PRIVATE
      YUKINAL_DESKTOP_HOST_WITH_SSH_CORE
    )
  endif()
  target_compile_definitions(yukinal_desktop_host_core PUBLIC
    YUKINAL_DESKTOP_VERSION="${YUKINAL_DESKTOP_VERSION}"
  )
  if(WIN32)
    target_compile_definitions(yukinal_desktop_host_core PRIVATE NOMINMAX WIN32_LEAN_AND_MEAN)
    target_link_libraries(yukinal_desktop_host_core PRIVATE advapi32 bcrypt shell32 comdlg32 ole32 ws2_32)
    target_sources(yukinal_desktop_host_core PRIVATE desktop_host/src/window_context.cpp)
    add_executable(yukinal-desktop-host WIN32 desktop_host/src/main.cpp desktop_host/src/windows_window_frame.cpp)
    set(YUKINAL_DESKTOP_HOST_ICON "${CMAKE_CURRENT_SOURCE_DIR}/../apps/desktop/design/yukinal.ico")
    file(TO_CMAKE_PATH "${YUKINAL_DESKTOP_HOST_ICON}" YUKINAL_DESKTOP_HOST_ICON)
    configure_file(
      desktop_host/windows/yukinal.rc.in
      "${CMAKE_CURRENT_BINARY_DIR}/yukinal-desktop-host.rc"
      @ONLY
    )
    target_sources(yukinal-desktop-host PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/yukinal-desktop-host.rc")
    if(MINGW)
      target_link_options(yukinal-desktop-host PRIVATE -municode)
    endif()
    target_compile_definitions(yukinal-desktop-host PRIVATE NOMINMAX WIN32_LEAN_AND_MEAN)
  elseif(APPLE)
    find_library(SECURITY_FRAMEWORK Security REQUIRED)
    find_library(SYSTEM_CONFIGURATION_FRAMEWORK SystemConfiguration REQUIRED)
    # Security and SystemConfiguration do not re-export CoreFoundation for the
    # static host core on arm64, so link it explicitly for the CF* symbols used by
    # the credential store and the platform proxy.
    find_library(COREFOUNDATION_FRAMEWORK CoreFoundation REQUIRED)
    target_link_libraries(yukinal_desktop_host_core PRIVATE
      ${SECURITY_FRAMEWORK} ${SYSTEM_CONFIGURATION_FRAMEWORK} ${COREFOUNDATION_FRAMEWORK}
    )
    add_executable(yukinal-desktop-host desktop_host/src/main.cpp)
  else()
    find_package(PkgConfig REQUIRED)
    pkg_check_modules(LIBSECRET REQUIRED IMPORTED_TARGET libsecret-1)
    target_link_libraries(yukinal_desktop_host_core PRIVATE PkgConfig::LIBSECRET)
    add_executable(yukinal-desktop-host desktop_host/src/main.cpp)
  endif()
  target_link_libraries(yukinal-desktop-host PRIVATE yukinal_desktop_host_core webview::core)
  if(WIN32)
    target_link_libraries(yukinal-desktop-host PRIVATE dwmapi)
  endif()
  if(YUKINAL_FETCH_DEPS)
    target_link_libraries(yukinal-desktop-host PRIVATE httplib::httplib)
  else()
    target_include_directories(yukinal-desktop-host PRIVATE ${HTTPLIB_INCLUDE_DIR})
  endif()

  if(YUKINAL_BUILD_TESTS)
    if(WIN32)
      add_executable(yukinal_window_context_tests desktop_host/tests/test_window_context.cpp)
      target_link_libraries(yukinal_window_context_tests PRIVATE yukinal_desktop_host_core)
      add_test(NAME window_context_tests COMMAND yukinal_window_context_tests)
    endif()
    add_executable(yukinal_caption_hit_test_tests desktop_host/tests/test_caption_hit_test.cpp)
    target_include_directories(yukinal_caption_hit_test_tests PRIVATE desktop_host/include)
    add_test(NAME caption_hit_test_tests COMMAND yukinal_caption_hit_test_tests)
    add_executable(yukinal_desktop_host_tests
      desktop_host/tests/test_ipc_router.cpp
    )
    target_link_libraries(yukinal_desktop_host_tests PRIVATE yukinal_desktop_host_core)
    add_test(NAME desktop_host_tests COMMAND yukinal_desktop_host_tests)

    add_executable(yukinal_ipc_dispatcher_tests desktop_host/tests/test_ipc_dispatcher.cpp)
    target_link_libraries(yukinal_ipc_dispatcher_tests PRIVATE yukinal_desktop_host_core)
    add_test(NAME ipc_dispatcher_tests COMMAND yukinal_ipc_dispatcher_tests)
    add_executable(yukinal_watch_scheduler_tests desktop_host/tests/test_watch_scheduler.cpp)
    target_link_libraries(yukinal_watch_scheduler_tests PRIVATE yukinal_desktop_host_core)
    add_test(NAME watch_scheduler_tests COMMAND yukinal_watch_scheduler_tests)
    set_tests_properties(ipc_dispatcher_tests PROPERTIES TIMEOUT 20)

    add_executable(yukinal_desktop_host_transfer_tests
      desktop_host/tests/test_transfer.cpp
    )
    target_link_libraries(yukinal_desktop_host_transfer_tests PRIVATE yukinal_desktop_host_core)
    add_test(NAME transfer_tests COMMAND yukinal_desktop_host_transfer_tests)

    add_executable(yukinal_desktop_host_transfer_manager_tests
      desktop_host/tests/test_transfer_manager.cpp
    )
    target_link_libraries(yukinal_desktop_host_transfer_manager_tests PRIVATE yukinal_desktop_host_core)
    add_test(NAME transfer_manager_tests COMMAND yukinal_desktop_host_transfer_manager_tests)

    add_executable(yukinal_desktop_host_database_tests
      desktop_host/tests/test_database.cpp
    )
    target_include_directories(yukinal_desktop_host_database_tests PRIVATE desktop_host/src)
    # The MCP HTTP transport test runs an httplib loopback server in-process, so
    # this target needs the same httplib include and macro as the host core.
    if(YUKINAL_FETCH_DEPS)
      target_include_directories(yukinal_desktop_host_database_tests PRIVATE ${cpp_httplib_SOURCE_DIR})
    else()
      target_include_directories(yukinal_desktop_host_database_tests PRIVATE ${HTTPLIB_INCLUDE_DIR})
    endif()
    if(YUKINAL_BUILD_SSH_SERVICE)
      target_compile_definitions(yukinal_desktop_host_database_tests PRIVATE CPPHTTPLIB_OPENSSL_SUPPORT)
      target_link_libraries(yukinal_desktop_host_database_tests PRIVATE OpenSSL::SSL OpenSSL::Crypto)
    endif()
    if(WIN32)
      target_link_libraries(yukinal_desktop_host_database_tests PRIVATE ws2_32)
    endif()
    target_link_libraries(yukinal_desktop_host_database_tests PRIVATE yukinal_desktop_host_core)
    add_test(NAME desktop_host_database_tests COMMAND yukinal_desktop_host_database_tests)

    add_executable(yukinal_mcp_lifecycle_tests desktop_host/tests/test_mcp_lifecycle.cpp)
    target_link_libraries(yukinal_mcp_lifecycle_tests PRIVATE yukinal_desktop_host_core)
    add_test(NAME mcp_lifecycle_tests COMMAND yukinal_mcp_lifecycle_tests)
    set_tests_properties(mcp_lifecycle_tests PROPERTIES TIMEOUT 30)

    add_test(NAME desktop_host_self_check COMMAND yukinal-desktop-host --self-check)

    add_executable(yukinal_desktop_host_sidecar_tests
      desktop_host/tests/test_sidecar.cpp
    )
    target_link_libraries(yukinal_desktop_host_sidecar_tests PRIVATE yukinal_desktop_host_core)
    add_executable(yukinal_investigation_lifecycle_tests
      desktop_host/tests/test_investigation_lifecycle.cpp)
    target_link_libraries(yukinal_investigation_lifecycle_tests PRIVATE yukinal_desktop_host_core)
    # This fixture only needs Python's standard library, not Agent packages.
    find_package(Python3 3.11 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
      add_test(NAME investigation_lifecycle_tests
        COMMAND yukinal_investigation_lifecycle_tests ${Python3_EXECUTABLE})
      set_tests_properties(investigation_lifecycle_tests PROPERTIES TIMEOUT 30)
    endif()
    if(YUKINAL_ENABLE_AGENT_TESTS)
      find_package(Python3 3.11 COMPONENTS Interpreter)
      if(Python3_Interpreter_FOUND)
        execute_process(
          COMMAND ${CMAKE_COMMAND} -E env "PYTHONPATH=${CMAKE_CURRENT_SOURCE_DIR}/../agent/src"
                  ${Python3_EXECUTABLE} -c "import yukinal_agent.sidecar, jsonschema, langgraph, mcp"
          RESULT_VARIABLE YUKINAL_SIDECAR_IMPORT_RESULT
          OUTPUT_QUIET
          ERROR_QUIET
        )
        if(YUKINAL_SIDECAR_IMPORT_RESULT EQUAL 0)
          add_test(
            NAME desktop_host_sidecar_tests
            COMMAND yukinal_desktop_host_sidecar_tests
                    ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/../agent/src
          )
          set_tests_properties(desktop_host_sidecar_tests PROPERTIES TIMEOUT 120)
        else()
          message(STATUS "Agent dependencies are not installed; desktop_host_sidecar_tests is not registered")
        endif()
      else()
        message(STATUS "Python 3.11+ is not available; desktop_host_sidecar_tests is not registered")
      endif()
    endif()
  endif()
endif()
