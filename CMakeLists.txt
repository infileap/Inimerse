cmake_minimum_required(VERSION 3.20)
project(inimerse LANGUAGES C)
enable_testing()

set(CPACK_PACKAGE_NAME "inimerse")
set(CPACK_PACKAGE_VENDOR "Infileap")
set(CPACK_PACKAGE_DESCRIPTION_SUMMARY "Portable Inimerse VM")
set(INIMERSE_PACKAGE_VERSION "0.7.0") # v0.7: compiled runtime platform CACHE STRING "Package/release version")
set(CPACK_PACKAGE_VERSION "${INIMERSE_PACKAGE_VERSION}")
set(CPACK_PACKAGE_FILE_NAME "inimerse-${CPACK_PACKAGE_VERSION}-${CMAKE_SYSTEM_NAME}-${CMAKE_SYSTEM_PROCESSOR}")
set(CPACK_GENERATOR "TGZ;ZIP;DEB")
set(CPACK_RESOURCE_FILE_LICENSE "${CMAKE_SOURCE_DIR}/LICENSE")
set(CPACK_RESOURCE_FILE_README "${CMAKE_SOURCE_DIR}/README.md")
set(CPACK_DEBIAN_PACKAGE_DEPENDS "python3, python3-cryptography")
set(CPACK_DEBIAN_PACKAGE_MAINTAINER "Infileap")
set(CPACK_DEBIAN_PACKAGE_SECTION "devel")
include(CPack)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
# The VM now has a functional POSIX backend; build the portable engine by
# default on every supported host. Platform-specific modules remain gated.
option(INIMERSE_BUILD_ENGINE "Build the full VM engine" ON)

add_library(inimerse_platform STATIC src/platform/platform.c src/platform/thread.c src/platform/fiber.c src/platform/process.c src/platform/socket.c src/platform/dir.c src/platform/vfs.c)
target_include_directories(inimerse_platform PUBLIC src)
if(NOT WIN32)
  find_package(Threads REQUIRED)
  target_link_libraries(inimerse_platform PUBLIC Threads::Threads)
endif()

add_executable(platform_probe src/platform/platform_probe.c)
target_link_libraries(platform_probe PRIVATE inimerse_platform)
add_executable(vfs_probe src/platform/vfs_probe.c)
target_link_libraries(vfs_probe PRIVATE inimerse_platform)
add_executable(jit_mode_probe src/vm/jit_mode_probe.c src/vm/jit_mode.c)
target_include_directories(jit_mode_probe PRIVATE src/vm)
add_test(NAME jit_mode_probe COMMAND jit_mode_probe)
# P1 increment 1: Layer event log / commit contract (canonical JSON, state_hash,
# durable-flush barrier, RECOVERY_REQUIRED, idempotency).
add_executable(verse_eventlog_probe
  src/verse/eventlog_probe.c src/verse/eventlog.c src/common/sha256.c)
target_include_directories(verse_eventlog_probe PRIVATE src/verse src/common)
add_test(NAME verse_eventlog_probe COMMAND verse_eventlog_probe)
# P1 increment 2: authoritative Layer (verse_id + manifest, commit, idempotency,
# undo, snapshot, deterministic replay).
add_executable(verse_layer_probe
  src/verse/layer_probe.c src/verse/layer.c src/verse/eventlog.c
  src/verse/json_min.c src/common/sha256.c)
target_include_directories(verse_layer_probe PRIVATE src/verse src/common)
add_test(NAME verse_layer_probe COMMAND verse_layer_probe)
# P1 increment 3: Layer session protocol (hello/version+capability negotiation,
# client-authority refusal, drain barrier) and the inim-server process boundary.
set(VL_CORE_SOURCES
  src/verse/eventlog.c src/verse/json_min.c src/verse/layer.c
  src/verse/protocol.c src/common/sha256.c)
add_executable(verse_protocol_probe src/verse/protocol_probe.c ${VL_CORE_SOURCES})
target_include_directories(verse_protocol_probe PRIVATE src/verse src/common)
add_test(NAME verse_protocol_probe COMMAND verse_protocol_probe)
add_executable(inim-server src/verse/server.c src/verse/upp.c ${VL_CORE_SOURCES})
target_include_directories(inim-server PRIVATE src/verse src/common)
add_executable(inim-client src/verse/client.c src/verse/upp.c src/verse/json_min.c)
# Locate the test interpreter before the first add_test that needs it.  The
# interpreter is not called python3 everywhere: on Windows it is python.exe, and
# a hardcoded `python3` makes the test die with "no such file or directory".
find_program(INIMERSE_PYTHON NAMES python3 python)
if(INIMERSE_PYTHON)
  set(INIMERSE_TEST_PYTHON "${INIMERSE_PYTHON}")
else()
  set(INIMERSE_TEST_PYTHON "python3")
endif()
add_test(NAME verse_closed_loop
  COMMAND ${CMAKE_COMMAND} -E env INIM_SERVER_BIN=$<TARGET_FILE:inim-server>
          ${INIMERSE_TEST_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/tools/verse_closed_loop.test.py
          $<TARGET_FILE:inim-client>)
# P1 increment 4: engine-side UPP -- universal plugin protocol framing (JSONL,
# 1 MiB frame cap, hello/welcome negotiation) and the session state machine.
# src/verse/upp_probe.c asserts the boundary cases offline; the
# verse_upp_crosscheck test registered below replays one corpus through both
# this engine implementation and the JS reference and diffs the transcripts.
add_executable(verse_upp_probe
  src/verse/upp_probe.c src/verse/upp.c src/verse/json_min.c)
target_include_directories(verse_upp_probe PRIVATE src/verse src/common)
add_test(NAME verse_upp_probe COMMAND verse_upp_probe)
set_tests_properties(verse_upp_probe PROPERTIES TIMEOUT 30 LABELS "protocol;upp")
# json_min's `\u` decoder: surrogate pairs must combine into one 4-byte UTF-8
# sequence, lone surrogates must become U+FFFD, and \u0000 must be refused
# rather than truncated at a raw NUL in a length-less char *.  It links upp.c
# so the round-trip half uses the shipped writer, not a copy of it.  See
# docs/streams/json-min-nul-escape.md.
add_executable(verse_json_min_probe
  src/verse/json_min_probe.c src/verse/json_min.c src/verse/upp.c)
target_include_directories(verse_json_min_probe PRIVATE src/verse src/common)
add_test(NAME verse_json_min_probe COMMAND verse_json_min_probe)
set_tests_properties(verse_json_min_probe PROPERTIES TIMEOUT 30 LABELS "protocol;json")
# P1 increment 5: engine-side CRP -- the FIND / PORTAL / SIGNAL wire frames, the
# base64url + HMAC-SHA256 capability token, and the FIND registry / PORTAL
# issuance that until now only existed in tools/crp_reference.js and
# tools/crp_relay.js.  src/verse/crp_probe.c asserts the boundary cases offline.
# crp-hub and crp-peer are two real processes: the hub owns the registry and
# listens on a socket, the peer walks the relay scenarios over it, and
# tools/crp_closed_loop.test.py drives both.  The verse_crp_crosscheck test
# registered below replays one corpus through this engine implementation and the
# JS reference and diffs the two transcripts.
add_executable(verse_crp_probe
  src/verse/crp_probe.c src/verse/crp.c src/verse/upp.c src/verse/json_min.c
  src/platform/crp_session.c src/common/sha256.c)
target_include_directories(verse_crp_probe PRIVATE src/verse src/common src/platform)
add_test(NAME verse_crp_probe COMMAND verse_crp_probe)
set_tests_properties(verse_crp_probe PROPERTIES TIMEOUT 60 LABELS "protocol;crp")
if(NOT WIN32)
  add_executable(crp-hub
    src/verse/crp_hub.c src/verse/crp.c src/verse/upp.c src/verse/json_min.c
    src/platform/crp_session.c src/common/sha256.c)
  target_include_directories(crp-hub PRIVATE src/verse src/common src/platform)
  add_executable(crp-peer
    src/verse/crp_peer.c src/verse/crp.c src/verse/upp.c src/verse/json_min.c
    src/platform/crp_session.c src/common/sha256.c)
  target_include_directories(crp-peer PRIVATE src/verse src/common src/platform)
  add_test(NAME verse_crp_closed_loop
    COMMAND ${CMAKE_COMMAND} -E env INIM_CRP_HUB_BIN=$<TARGET_FILE:crp-hub>
            ${INIMERSE_TEST_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/tools/crp_closed_loop.test.py
            $<TARGET_FILE:crp-peer>)
  set_tests_properties(verse_crp_closed_loop PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
    TIMEOUT 60 LABELS "protocol;crp")
endif()
# Ed25519 sign/verify round-trip probe.  Existing suites only sign a handful of
# times each, so the 1/32 carry-propagation defect in ed25519_sign (fixed in
# src/common/ed25519.c) went unnoticed; this signs 2000 deterministic messages.
add_executable(ed25519_probe src/common/ed25519_probe.c src/common/ed25519.c)
target_include_directories(ed25519_probe PRIVATE src/common)
add_test(NAME ed25519_probe COMMAND ed25519_probe)
# Engine-side `.vverse` packer (src/common/vverse_pack.c + src/common/gzip.c).
# The format is owned by the read-only JS reference tools/vverse_pack.js, so
# this probe locks what the reference cannot check for us: byte-level
# determinism (same tree -> same sha256, mtime pinned to 0), purity (packing
# must not write into the source tree), the ed25519 path over a >8 KiB payload,
# tamper detection in both directions of the digest table, path-escape refusal,
# and gzip known answers produced by zlib itself (dynamic Huffman + FNAME).
add_executable(vverse_pack_probe
  src/common/vverse_pack_probe.c src/common/vverse_pack.c src/common/gzip.c
  src/common/sha256.c src/common/ed25519.c src/verse/json_min.c)
target_include_directories(vverse_pack_probe PRIVATE src/verse src/common src/platform)
target_link_libraries(vverse_pack_probe PRIVATE inimerse_platform)
add_test(NAME vverse_pack_probe COMMAND vverse_pack_probe)
add_executable(bytecode_capture_probe src/compiler/bytecode.c src/compilation/deps.c src/compiler/bytecode_capture_probe.c)
target_include_directories(bytecode_capture_probe PRIVATE src src/compiler src/common)
target_link_libraries(bytecode_capture_probe PRIVATE inimerse_platform)
add_test(NAME bytecode_capture_probe COMMAND bytecode_capture_probe)
add_executable(closure_probe src/vm/closure.c src/vm/closure_probe.c src/platform/thread.c)
target_include_directories(closure_probe PRIVATE src/vm src src/compiler src/common)
if(NOT WIN32)
  target_link_libraries(closure_probe PRIVATE Threads::Threads)
endif()
add_test(NAME closure_probe COMMAND closure_probe)

add_executable(typeset_probe src/types/typeset.c src/types/metaformat.c src/types/typeset_probe.c)
target_include_directories(typeset_probe PRIVATE src/types)
add_test(NAME typeset_probe COMMAND typeset_probe)
add_executable(enum_probe src/types/typeset.c src/types/enum.c src/types/enum_probe.c)
target_include_directories(enum_probe PRIVATE src/types)
add_test(NAME enum_probe COMMAND enum_probe)
add_executable(error_types_probe src/types/typeset.c src/types/enum.c src/types/error_types.c src/types/error_types_probe.c)
target_include_directories(error_types_probe PRIVATE src/types)
add_test(NAME error_types_probe COMMAND error_types_probe)
add_executable(type_registry_probe src/types/typeset.c src/types/enum.c src/types/registry.c src/types/registry_probe.c)
target_include_directories(type_registry_probe PRIVATE src/types)
add_test(NAME type_registry_probe COMMAND type_registry_probe)

# Every probe target gets -UNDEBUG -- assert() is a no-op under -DNDEBUG, and
# CMAKE_C_FLAGS_RELEASE carries -O3 -DNDEBUG, so a probe compiled as-is exits
# 0 no matter what the engine does and CTest reports a green test that checks
# nothing.  The list of probes is DISCOVERED, not written out: a hand-kept
# list is a list that can be out of date, and when it is, the failure is
# silent -- the probe's assert() is compiled out, it exits 0, and CTest
# reports it as passed.  The rule is applied at the foot of this file, after
# every target exists; see the block there, and docs/STATUS.md 10.239.
#
# The line count of this region is unchanged on purpose: docs/ cites line
# numbers in this file, and a shift here moves every one of them.

add_executable(fiber_probe src/platform/fiber.c src/platform/fiber_probe.c)
if(NOT WIN32)
  target_link_libraries(fiber_probe PRIVATE Threads::Threads)
endif()
add_executable(process_probe src/platform/process.c src/platform/process_probe.c)
if(NOT WIN32)
  add_executable(crp_session_probe src/platform/crp_session.c src/common/sha256.c src/platform/crp_session_probe.c)
  add_test(NAME crp_session_probe COMMAND crp_session_probe)
endif()
add_executable(socket_probe src/platform/socket.c src/platform/thread.c src/platform/socket_probe.c)
if(WIN32)
  target_link_libraries(socket_probe PRIVATE ws2_32)
else()
  target_link_libraries(socket_probe PRIVATE Threads::Threads)
endif()
add_executable(thread_probe src/platform/thread.c src/platform/thread_probe.c)
if(NOT WIN32)
  target_link_libraries(thread_probe PRIVATE Threads::Threads)
endif()
add_test(NAME platform_probe COMMAND platform_probe)
add_test(NAME fiber_probe COMMAND fiber_probe)
add_test(NAME process_probe COMMAND process_probe)
add_test(NAME socket_probe COMMAND socket_probe)
add_test(NAME thread_probe COMMAND thread_probe)
add_executable(dir_probe src/platform/dir.c src/platform/dir_probe.c)
add_test(NAME dir_probe COMMAND dir_probe)
if(NOT WIN32)
  add_executable(headless_probe src/headless_server_posix.c src/headless_server_probe.c src/platform/socket.c src/platform/platform.c src/platform/thread.c)
  target_link_libraries(headless_probe PRIVATE Threads::Threads)
  add_test(NAME headless_probe COMMAND headless_probe)
endif()
if(NOT WIN32)
  add_executable(http_probe src/platform/socket.c src/platform/thread.c src/platform/dir.c src/platform/websocket.c src/platform/crp_session.c src/common/sha256.c src/platform/http_posix.c src/verse/json_min.c src/verse/crp.c src/verse/upp.c src/common/ed25519.c src/platform/http_client.c src/platform/http_probe.c)
  target_link_libraries(http_probe PRIVATE Threads::Threads)
  target_include_directories(http_probe PRIVATE src/verse src/common src/platform)
  add_test(NAME http_probe COMMAND bash ${CMAKE_SOURCE_DIR}/tools/http_probe_retry.sh $<TARGET_FILE:http_probe>)
  add_executable(hub_probe src/platform/socket.c src/platform/thread.c src/platform/dir.c src/platform/websocket.c src/platform/crp_session.c src/common/sha256.c src/platform/http_posix.c src/verse/json_min.c src/verse/crp.c src/verse/upp.c src/common/ed25519.c src/platform/http_client.c src/platform/hub_probe.c)
  target_link_libraries(hub_probe PRIVATE Threads::Threads)
  target_include_directories(hub_probe PRIVATE src/verse src/common src/platform)
  add_test(NAME hub_probe COMMAND hub_probe)
  add_executable(websocket_probe src/platform/socket.c src/platform/thread.c src/platform/dir.c src/platform/websocket.c src/platform/crp_session.c src/common/sha256.c src/platform/http_posix.c src/verse/json_min.c src/verse/crp.c src/verse/upp.c src/common/ed25519.c src/platform/http_client.c src/platform/websocket_probe.c)
  target_link_libraries(websocket_probe PRIVATE Threads::Threads)
  target_include_directories(websocket_probe PRIVATE src/verse src/common src/platform)
endif()
set_tests_properties(platform_probe fiber_probe process_probe socket_probe thread_probe dir_probe
  PROPERTIES TIMEOUT 10 LABELS "platform;smoke" WORKING_DIRECTORY ${CMAKE_SOURCE_DIR})
if(NOT WIN32)
  set_tests_properties(headless_probe PROPERTIES TIMEOUT 10 LABELS "platform;smoke;headless")
  set_tests_properties(http_probe hub_probe PROPERTIES TIMEOUT 30 LABELS "platform;smoke;http" WORKING_DIRECTORY ${CMAKE_SOURCE_DIR})
  set_tests_properties(crp_session_probe PROPERTIES TIMEOUT 10 LABELS "platform;smoke;crp")
endif()
find_program(INIMERSE_NODE node)
# INIMERSE_PYTHON is located above, before the first add_test that needs it.
if(INIMERSE_PYTHON)
  add_test(NAME inim_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/inim.test.py)
  set_tests_properties(inim_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 900 LABELS "package;regression" RUN_SERIAL TRUE)
  add_test(NAME cli_incremental_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/cli_incremental.test.py)
  set_tests_properties(cli_incremental_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "compiler;regression")
  add_test(NAME selfhost_benchmark COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/selfhost_bench.py --runs 1)
  set_tests_properties(selfhost_benchmark PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "benchmark;regression")
  # Guard against the self-host toolchain rotting unnoticed.  Nothing in the suite used to touch
  # selfhost/*.im (`grep -rn "compiler\.im" tools/ CMakeLists.txt` was empty), which is how
  # selfhost/compiler.im stayed unparseable from 2026-09-06 until 2026-10-02 while the gate
  # stayed green.  compiler.im chdirs to its own directory, so the target path is relative to
  # selfhost/ even though WORKING_DIRECTORY is the source root.
  # This asserts only that compiler.im PARSES and reaches code emission (the `main:` listing).
  # It deliberately does NOT assert that the emitted bytecode is correct: compile_program()
  # currently emits a bare OP_HALT for every program (see the open BOARD row).
  add_test(NAME selfhost_toolchain_parses COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "main:" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/selfhost/compiler.im --dump tests/_mini.im)
  set_tests_properties(selfhost_toolchain_parses PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "compiler;selfhost;regression")
  # C path vs self-host path: the same source must produce the same *behaviour*.
  # This is the regression for BOARD row `selfhost-codegen-empty`, and it cannot
  # be an exit-code assertion -- both paths exit 0 even when the self-host path
  # prints nothing at all, which is exactly what happened: `vm_exec` was
  # registered as an unsupported stub on POSIX, and selfhost/compiler.im never
  # emitted the implicit OP_RETURN that src/compiler/compiler.c:379 emits at the
  # end of every function body.  The two compilers disagree on register
  # allocation, so bytecode hashes are only *recorded*; what is asserted is that
  # both paths print the same bytes.
  add_test(NAME selfhost_codegen_parity
           COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/selfhost_compare.py --check --engine $<TARGET_FILE:inimerse>)
  set_tests_properties(selfhost_codegen_parity PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "compiler;selfhost;regression")
  # The parity run spawns the engine once per target, and a process spawn on
  # Windows costs an order of magnitude more than on Linux: the same 33 targets
  # take 7 s here on Linux and 200 s on Windows, and the Windows CI runner is
  # slower again.  300 s was already tight before the non-hermetic targets
  # stopped making live network calls, and it is not enough on the runner.
  if(WIN32)
    set_tests_properties(selfhost_codegen_parity PROPERTIES TIMEOUT 900)
  endif()
  add_test(NAME bindgen_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/bindgen.test.py)
  set_tests_properties(bindgen_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "compiler;regression")
  add_test(NAME wasm_backend_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/wasm_backend.test.py)
  set_tests_properties(wasm_backend_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "compiler;regression;wasm")
  # The route-A native backend, end to end: for every in-subset program,
  # `aot-native translate` plus a host `cc -O2` must reproduce the interpreter's
  # stdout byte for byte; out-of-subset programs must be REFUSED rather than
  # mistranslated.  The two pinned divergences assert both sides exactly, so
  # fixing one (or letting the gap widen) fails here and demands a decision.
  # It needs a working `cc`, already required.  No PASS_REGULAR_EXPRESSION here -- see the note above ir_spec_regression.
  add_test(NAME aot_native_regression
           COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "aot_native\\.test: 104 cases" --
                   ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_native.test.py --build ${CMAKE_BINARY_DIR} --cc ${CMAKE_C_COMPILER})
  set_tests_properties(aot_native_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 3600 LABELS "compiler;aot;regression")
  add_test(NAME scan_tools_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/scan_tools.test.py)
  set_tests_properties(scan_tools_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "compiler;regression")
  add_test(NAME replay_closure_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/replay.test.py)
  set_tests_properties(replay_closure_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "runtime;regression")
  # The L_CALL_FUNC guard must fire for every out-of-range function index, not
  # only for functions whose name begins with 'h' (docs/AUDIT.md §1.3).  Before
  # the fix this probe segfaulted, so the test asserts on a signal as well.
  add_test(NAME vm_bad_fidx_regression
           COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/vm_bad_fidx.test.py $<TARGET_FILE:inimerse>)
  set_tests_properties(vm_bad_fidx_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "runtime;regression")
  set_tests_properties(cli_incremental_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "compiler;regression")
  add_test(NAME release_verify_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/release_verify.test.py)
  set_tests_properties(release_verify_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "release;regression")
  # Oversized HTTP file bodies must be refused (413), never truncated, and
  # `--port 0` / `--http-port 0` must be reported by the engine.  Needs only
  # Python and the engine binary, so it belongs to the Python-gated block.
  add_test(NAME http_large_package_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/http_large_package.test.py)
  set_tests_properties(http_large_package_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 180 LABELS "protocol;regression")
  if(WIN32)
    # The complete hub -- /package, /package/fork, /content/, /economy/*,
    # /node/*, /session/* -- is src/platform/http_posix.c, which the source
    # lists below compile into the POSIX engine only.  The Windows engine links
    # src/mod/verse_dist_mod.c instead: a reduced hub that answers /ping,
    # /v/<id>, /hub and /api/forge, and hands every other path the 436-byte
    # "Wrong port!" page.  This regression drives the POSIX hub's body limit,
    # so on Windows it is disabled rather than failed (docs/STATUS.md §2.5-2.9).
    set_tests_properties(http_large_package_regression PROPERTIES DISABLED TRUE)
  endif()
endif()
if(INIMERSE_NODE)
  add_test(NAME crp_session_flow_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/crp_session.test.py)
  set_tests_properties(crp_session_flow_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "protocol;regression")
  add_test(NAME hub_dist_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/hub_dist.test.py)
  set_tests_properties(hub_dist_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "protocol;regression")
  add_test(NAME verse_pack_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/verse_pack.test.py)
  set_tests_properties(verse_pack_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "protocol;regression")
  # Two-way `.vverse` interoperability: the engine packer is judged by the
  # read-only JS reference (and the other way round), so both writers have to
  # be built before this can run.
  add_test(NAME vverse_cross_regression
    COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/vverse_cross.test.py $<TARGET_FILE:vverse_pack_probe>)
  set_tests_properties(vverse_cross_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 180 LABELS "protocol;regression")
  add_test(NAME node_discovery_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/node_discovery.test.py)
  set_tests_properties(node_discovery_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 180 LABELS "protocol;regression")
  add_test(NAME lease_handoff_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/lease_handoff.test.py)
  set_tests_properties(lease_handoff_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 180 LABELS "protocol;regression")
  add_test(NAME reconnect_generation_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/reconnect_generation.test.py)
  set_tests_properties(reconnect_generation_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 180 LABELS "protocol;regression")
  add_test(NAME economy_domain_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/economy_domain.test.py)
  set_tests_properties(economy_domain_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 180 LABELS "protocol;regression")
  add_test(NAME economy_migration_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/economy_migration.test.py)
  set_tests_properties(economy_migration_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 180 LABELS "protocol;regression")
  add_test(NAME protocol_regression COMMAND ${INIMERSE_NODE} tools/regression.js)
  set_tests_properties(protocol_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
    TIMEOUT 30 LABELS "protocol;regression")
  add_test(NAME verse_upp_crosscheck
    COMMAND ${INIMERSE_NODE} ${CMAKE_SOURCE_DIR}/tools/upp_engine_crosscheck.js
            $<TARGET_FILE:verse_upp_probe>)
  set_tests_properties(verse_upp_crosscheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
    TIMEOUT 60 LABELS "protocol;upp")
  add_test(NAME verse_crp_crosscheck
    COMMAND ${INIMERSE_NODE} ${CMAKE_SOURCE_DIR}/tools/crp_engine_crosscheck.js
            $<TARGET_FILE:verse_crp_probe>)
  set_tests_properties(verse_crp_crosscheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
    TIMEOUT 120 LABELS "protocol;crp")
  if(WIN32)
    # These eight drive the POSIX hub's routes -- /package, /content/, /v/<id>
    # over the WebSocket portal, /economy/*, /node/*, /session/* -- which only
    # src/platform/http_posix.c serves.  The Windows engine's reduced hub
    # (src/mod/verse_dist_mod.c) cannot answer them, so they are disabled
    # rather than failed; the same reasoning as http_large_package_regression
    # above.  `verse_pack_regression` is deliberately NOT in this list: the VDP
    # is engine-side and must pass on Windows.
    set_tests_properties(crp_session_flow_regression hub_dist_regression
                         vverse_cross_regression node_discovery_regression
                         lease_handoff_regression reconnect_generation_regression
                         economy_domain_regression economy_migration_regression
                         PROPERTIES DISABLED TRUE)
  endif()
endif()

find_program(INIMERSE_CLANG clang)
if(INIMERSE_CLANG AND NOT WIN32)
  add_custom_command(OUTPUT ${CMAKE_BINARY_DIR}/wasm_probe.wasm
    COMMAND ${INIMERSE_CLANG} --target=wasm32-wasi -nostdlib -Wl,--no-entry
      -Wl,--export=inimerse_probe -Wl,--export=inimerse_abi_version
      -Wl,--export=inimerse_capabilities ${CMAKE_SOURCE_DIR}/tools/wasm_probe.c
      -o ${CMAKE_BINARY_DIR}/wasm_probe.wasm
    DEPENDS ${CMAKE_SOURCE_DIR}/tools/wasm_probe.c)
  # Build the artifact as part of the default build so a plain
  # `cmake --build && ctest` cannot register a test for a missing file.
  add_custom_target(wasm_probe ALL DEPENDS ${CMAKE_BINARY_DIR}/wasm_probe.wasm)
  install(FILES ${CMAKE_BINARY_DIR}/wasm_probe.wasm
    DESTINATION share/inimerse OPTIONAL)
  if(INIMERSE_NODE)
    add_test(NAME wasm_probe COMMAND ${INIMERSE_NODE} ${CMAKE_SOURCE_DIR}/tools/wasm_probe_check.js ${CMAKE_BINARY_DIR}/wasm_probe.wasm)
    add_test(NAME wasm_host COMMAND ${INIMERSE_NODE} ${CMAKE_SOURCE_DIR}/tools/wasm_host.test.js ${CMAKE_BINARY_DIR}/wasm_probe.wasm)
    # `%` and `/` must mean the same thing on all three backends, including
    # which cases are refused (docs/AUDIT.md §1.6).  It needs node because the
    # wasm backend is the third opinion.
    add_test(NAME mod_semantics_regression
             COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "mod semantics: ok \\(28 boundary cases" -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/mod_semantics.test.py
                     $<TARGET_FILE:inimerse> $<TARGET_FILE:aot-native>
                     --node ${INIMERSE_NODE})
    set_tests_properties(mod_semantics_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "runtime;compiler;wasm;regression" PASS_REGULAR_EXPRESSION "mod semantics: ok \\(28 boundary cases")
    # `and`/`or`/`not` must mean the same thing on all three backends: a
    # truth-value, short-circuit preserved, in value position and in condition
    # position (docs/AUDIT.md §1.0, §5 O0).  It found an inverted `not` in the
    # wasm backend the day it was written.  The same file also pins a `+` chain
    # of three or more terms -- one OP_CONCAT, which used to wrap where the
    # two-term OP_ADD promoted (docs/AUDIT.md §1.7) -- and printed floats, which
    # each backend used to format differently.  It needs node because wasm is
    # the third opinion.
    add_test(NAME logic_semantics_regression
             COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "logic semantics: ok \\(64 cases" -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/logic_semantics.test.py
                     $<TARGET_FILE:inimerse> $<TARGET_FILE:aot-native>
                     --node ${INIMERSE_NODE})
    set_tests_properties(logic_semantics_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "language;compiler;wasm;regression" PASS_REGULAR_EXPRESSION "logic semantics: ok \\(64 cases")
  endif()
  set_tests_properties(wasm_probe wasm_host PROPERTIES TIMEOUT 10 LABELS "wasm;smoke")
endif()

# The full engine is intentionally enabled only after the VM's thread/fiber
# backend is ported.  Keeping this gate explicit prevents a misleading build
# that silently omits platform modules on POSIX systems.
if(INIMERSE_BUILD_ENGINE)
  set(INIMERSE_ENGINE_SOURCES
    src/platform/platform.c src/platform/thread.c src/platform/fiber.c
    src/platform/dir.c
    src/common/common.c src/common/sha256.c src/common/ed25519.c
    src/common/gzip.c src/common/vverse_pack.c
    src/types/typeset.c src/types/typeset_eval.c src/types/metaformat.c src/types/enum.c src/types/error_types.c src/types/registry.c
    src/vm/closure.c
    src/lexer/lexer.c src/parser/parser.c
    src/compiler/bytecode.c src/compiler/compiler.c src/compiler/class_shape.c src/compiler/mir.c src/compiler/optimize.c src/compiler/frontend.c
    src/compilation/checksum.c src/compilation/deps.c src/compilation/profiler.c src/compilation/debug_info.c src/compilation/wasm_backend.c
    src/vm/vm.c src/vm/params_v2.c src/vm/jit_mode.c
    # `vm_exec` is registered by BOTH runtimes (runtime.c on WIN32,
    # runtime_posix.c elsewhere), so its implementation must build on both.
    src/runtime/vm_exec_builtin.c src/types/error_cli.c)
  if(WIN32)
    list(APPEND INIMERSE_ENGINE_SOURCES
      src/platform/process.c src/platform/socket.c
      src/runtime/runtime.c src/child_proc.c src/headless_server.c
      src/isolate_mod.c src/desugar_mod.c src/lint_mod.c src/marker_mod.c src/mod/mod.c
      src/mod/gui_mod.c src/mod/io_mod.c src/mod/net_mod.c src/mod/json_mod.c
      src/mod/record_mod.c src/mod/replay_mod.c src/mod/infiverse_mod.c src/mod/verse_dist_mod.c
      src/mod/server_mod.c src/mod/identity_mod.c src/mod/social_mod.c
      src/mod/ai_mod.c src/mod/result_mod.c mods/build/build_mod.c
      src/verse/json_min.c)
    list(APPEND INIMERSE_ENGINE_SOURCES src/mod/say_mod_windows.c src/mod/say_stream.c)
  else()
    list(APPEND INIMERSE_ENGINE_SOURCES src/runtime/runtime_posix.c
      src/mod/mod_posix.c src/mod/net_mod_posix.c src/mod/server_mod_posix.c src/mod/say_mod_posix.c src/mod/say_stream.c src/platform/socket.c
      src/platform/process.c src/isolate_mod.c
      src/platform/posix_stubs.c src/platform/http_posix.c src/verse/json_min.c src/verse/crp.c src/verse/upp.c src/platform/http_client.c src/platform/serial_posix.c src/platform/websocket.c src/platform/crp_session.c src/desugar_mod.c src/lint_mod.c src/marker_mod.c
      src/headless_server_posix.c src/mod/replay_mod.c src/mod/json_mod.c src/mod/result_mod.c
      src/mod/infiverse_mod.c src/mod/record_mod.c src/mod/verse_dist_mod.c)
  endif()
  # The engine body is an OBJECT library so the cross-language bridges
  # (Python C extension, JNI shared library) can be linked against exactly the
  # same objects the `inimerse` executable runs.  src/main.c stays out of it:
  # only the CLI provides main(), so both the executable and a shared library
  # can carry the engine.  Position-independent code costs a little in the
  # executable and is what makes the same objects loadable from a .so.
  add_library(inimerse_engine OBJECT ${INIMERSE_ENGINE_SOURCES})
  set_target_properties(inimerse_engine PROPERTIES POSITION_INDEPENDENT_CODE ON)
  target_include_directories(inimerse_engine PUBLIC src src/parser src/compiler src/vm
    src/runtime src/mod src/common src/lexer src/platform src/verse)
  target_link_libraries(inimerse_engine PUBLIC inimerse_platform)
  if(NOT WIN32)
    target_compile_definitions(inimerse_engine PUBLIC
      _GNU_SOURCE _stricmp=strcasecmp
      INIMERSE_VERSION_STRING="${INIMERSE_PACKAGE_VERSION}")
  else()
    target_compile_definitions(inimerse_engine PUBLIC
      INIMERSE_VERSION_STRING="${INIMERSE_PACKAGE_VERSION}")
  endif()

  add_executable(inimerse src/main.c)
  target_link_libraries(inimerse PRIVATE inimerse_engine)
  if(WIN32)
    set(INIMERSE_ICON_ICO "${CMAKE_SOURCE_DIR}/assets/icons/inimerse.ico")
    configure_file("${CMAKE_SOURCE_DIR}/assets/icons/inimerse.rc.in"
      "${CMAKE_BINARY_DIR}/inimerse.rc" @ONLY)
    target_sources(inimerse PRIVATE "${CMAKE_BINARY_DIR}/inimerse.rc")
    target_link_libraries(inimerse PRIVATE m winhttp crypt32 gdi32 winmm msimg32
      windowscodecs ole32 ws2_32 comdlg32 shell32 shlwapi iphlpapi)
  else()
    target_link_libraries(inimerse PRIVATE m Threads::Threads ${CMAKE_DL_LIBS})
  endif()
  install(TARGETS inimerse RUNTIME DESTINATION bin)
  if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    install(FILES
      "${CMAKE_SOURCE_DIR}/packaging/linux/inimerse.desktop"
      "${CMAKE_SOURCE_DIR}/packaging/linux/inimerse-build.desktop"
      DESTINATION share/applications)
    install(FILES "${CMAKE_SOURCE_DIR}/packaging/linux/inimerse-mime.xml"
      DESTINATION share/mime/packages)
    install(FILES "${CMAKE_SOURCE_DIR}/assets/icons/inimerse.svg"
      DESTINATION share/icons/hicolor/scalable/apps)
    foreach(_inimerse_size 16 24 32 48 64 128 256 512)
      install(FILES "${CMAKE_SOURCE_DIR}/assets/icons/png/inimerse-${_inimerse_size}.png"
        DESTINATION "share/icons/hicolor/${_inimerse_size}x${_inimerse_size}/apps"
        RENAME inimerse.png)
    endforeach()
    foreach(_inimerse_file_icon
        file-im file-inim file-imbuild file-vverse file-st
        file-imt file-params file-data file-generic)
      foreach(_inimerse_size 16 24 32 48 64 128 256)
        install(FILES
          "${CMAKE_SOURCE_DIR}/assets/icons/png/${_inimerse_file_icon}-${_inimerse_size}.png"
          DESTINATION "share/icons/hicolor/${_inimerse_size}x${_inimerse_size}/mimetypes"
          RENAME "${_inimerse_file_icon}.png")
      endforeach()
      install(FILES "${CMAKE_SOURCE_DIR}/assets/icons/${_inimerse_file_icon}.svg"
        DESTINATION share/icons/hicolor/scalable/mimetypes)
    endforeach()
  endif()

  # ------------------------------------------------------------------------
  # Route-A native backend: `aot-native translate prog.im prog.c`, then a host
  # `cc` compiles the generated C.  It links against exactly the engine objects
  # the interpreter links, minus src/main.c — the tool carries its own main().
  #
  # This target used to be produced by tools/aot_native_build.sh, which globbed
  # build/CMakeFiles/inimerse.dir/**/*.o behind CMake's back.  That stop-gap
  # required an already-configured build tree, went silently stale whenever the
  # engine gained a translation unit, and — because nothing in the gate ever
  # invoked it — left 636 lines of committed C that no test looked at.
  add_executable(aot-native
    src/compilation/aot_native.c
    src/compilation/aot_native_tool.c)
  target_link_libraries(aot-native PRIVATE inimerse_engine)
  if(WIN32)
    target_link_libraries(aot-native PRIVATE m winhttp crypt32 gdi32 winmm msimg32
      windowscodecs ole32 ws2_32 comdlg32 shell32 shlwapi iphlpapi)
  else()
    target_link_libraries(aot-native PRIVATE m Threads::Threads ${CMAKE_DL_LIBS})
  endif()

  # ------------------------------------------------------------------------
  # Cross-language bridges (v0.5 roadmap §2.1 / §3.2): one IDL, real artifacts.
  #
  # This host ships no python3-dev headers and no JDK, and the build user has
  # no sudo, so the toolchain is unpacked into a prefix outside the repository
  # (examples/BUILDING_BRIDGES.md records the exact commands).  Point
  # -DXLANG_TOOLCHAIN=/somewhere or $XLANG_TOOLCHAIN at it; the default below
  # is a per-user prefix, never a hard-coded absolute path in the tree.
  #
  # The two regressions are registered unconditionally further down; only the
  # artifacts are conditional.  A missing toolchain therefore shows up as a
  # CTest skip, never as a silently smaller test count.
  # ------------------------------------------------------------------------
  if(NOT INIMERSE_PYTHON)
    set(XLANG_TEST_PYTHON "python3")
  else()
    set(XLANG_TEST_PYTHON "${INIMERSE_PYTHON}")
  endif()
  if(DEFINED ENV{XLANG_TOOLCHAIN} AND NOT "$ENV{XLANG_TOOLCHAIN}" STREQUAL "")
    set(XLANG_TOOLCHAIN_DEFAULT "$ENV{XLANG_TOOLCHAIN}")
  else()
    set(XLANG_TOOLCHAIN_DEFAULT "$ENV{HOME}/.local/xlang-toolchain")
  endif()
  set(XLANG_TOOLCHAIN "${XLANG_TOOLCHAIN_DEFAULT}" CACHE PATH
    "Prefix holding python3.14 headers and a JDK (see examples/BUILDING_BRIDGES.md)")
  set(XLANG_PYTHON_INCLUDE "${XLANG_TOOLCHAIN}/usr/include/python3.14")
  set(XLANG_JAVA_HOME "${XLANG_TOOLCHAIN}/usr/lib/jvm/java-17-openjdk-amd64")
  set(XLANG_BRIDGE_DIR "${CMAKE_BINARY_DIR}/bridge")

  # Python.h pulls <multiarch>/python3.14/pyconfig.h, which libpython3.14-dev
  # installs one level up (usr/include/x86_64-linux-gnu/python3.14/pyconfig.h).
  execute_process(
    COMMAND "${XLANG_TEST_PYTHON}" -c
            "import sysconfig,sys;sys.stdout.write(sysconfig.get_config_var('MULTIARCH') or '')"
    OUTPUT_VARIABLE XLANG_PYTHON_MULTIARCH OUTPUT_STRIP_TRAILING_WHITESPACE)
  set(XLANG_PYTHON_ARCH_INCLUDE
    "${XLANG_TOOLCHAIN}/usr/include")

  set(XLANG_HAVE_TOOLCHAIN FALSE)
  if(EXISTS "${XLANG_PYTHON_INCLUDE}/Python.h"
     AND EXISTS "${XLANG_TOOLCHAIN}/usr/include/${XLANG_PYTHON_MULTIARCH}/python3.14/pyconfig.h"
     AND EXISTS "${XLANG_JAVA_HOME}/include/jni.h"
     AND EXISTS "${XLANG_JAVA_HOME}/bin/javac")
    set(XLANG_HAVE_TOOLCHAIN TRUE)
  endif()

  if(XLANG_HAVE_TOOLCHAIN)
    execute_process(
      COMMAND "${XLANG_TEST_PYTHON}" -c
              "import sysconfig,sys;sys.stdout.write(sysconfig.get_config_var('EXT_SUFFIX') or '.so')"
      OUTPUT_VARIABLE XLANG_EXT_SUFFIX OUTPUT_STRIP_TRAILING_WHITESPACE)

    # --- one IDL drives both artifacts ------------------------------------
    set(XLANG_ABI_HEADER "${CMAKE_BINARY_DIR}/bindings/c/inimerse_bridge.h")
    set(XLANG_JAVA_SRC "${CMAKE_BINARY_DIR}/bindings/java/InimerseBridge.java")
    set(XLANG_JAVA_CLASSES_DIR "${CMAKE_BINARY_DIR}/bindings/java/classes")
    set(XLANG_JAVA_STAMP "${XLANG_JAVA_CLASSES_DIR}/javac.stamp")
    set(XLANG_JAR "${XLANG_BRIDGE_DIR}/InimerseBridge.jar")
    set(XLANG_DEF "${CMAKE_SOURCE_DIR}/src/bridge/inimerse_bridge.def")

    add_custom_command(OUTPUT "${XLANG_ABI_HEADER}"
      COMMAND "${XLANG_TEST_PYTHON}" "${CMAKE_SOURCE_DIR}/tools/bindgen.py"
              "${XLANG_DEF}" --language c --out "${XLANG_ABI_HEADER}"
      DEPENDS "${XLANG_DEF}" "${CMAKE_SOURCE_DIR}/tools/bindgen.py"
      COMMENT "bindgen: C ABI header for inimerse_bridge" VERBATIM)

    add_custom_command(OUTPUT "${XLANG_JAVA_SRC}"
      COMMAND "${XLANG_TEST_PYTHON}" "${CMAKE_SOURCE_DIR}/tools/bindgen.py"
              "${XLANG_DEF}" --language java --out "${XLANG_JAVA_SRC}"
      DEPENDS "${XLANG_DEF}" "${CMAKE_SOURCE_DIR}/tools/bindgen.py"
      COMMENT "bindgen: InimerseBridge.java" VERBATIM)

    # The engine's translation units call inim_load_text() (see
    # src/parser/parser.c and src/compiler/compiler.c).  That definition lives in
    # src/common/common.c, which is part of the inimerse_engine object library,
    # so both bridge targets simply link the engine and neither compiles
    # src/main.c any more.  (They used to: the symbol used to be defined only in
    # src/main.c, which is deliberately not in the engine library, so each bridge
    # target compiled that whole file a second time with `main` renamed.  A
    # duplicate of the function also lived in aot_native_tool.c for the same
    # reason; both are gone.)
    # --- the native library the generated Java facade loads ---------------
    add_library(inimerse_bridge SHARED
      src/bridge/bridge_abi.c src/bridge/bridge_jni.c "${XLANG_ABI_HEADER}")
    set_target_properties(inimerse_bridge PROPERTIES
      LIBRARY_OUTPUT_DIRECTORY "${XLANG_BRIDGE_DIR}")
    target_include_directories(inimerse_bridge PRIVATE
      "${CMAKE_BINARY_DIR}/bindings/c"
      "${XLANG_JAVA_HOME}/include" "${XLANG_JAVA_HOME}/include/linux")
    target_link_libraries(inimerse_bridge PRIVATE inimerse_engine)

    # --- the CPython extension the wheel ships ----------------------------
    add_library(inimerse_python MODULE
      src/bridge/inimerse_extension.c src/bridge/bridge_abi.c "${XLANG_ABI_HEADER}")
    set_target_properties(inimerse_python PROPERTIES
      PREFIX "" OUTPUT_NAME "inimerse" SUFFIX "${XLANG_EXT_SUFFIX}"
      LIBRARY_OUTPUT_DIRECTORY "${XLANG_BRIDGE_DIR}")
    target_include_directories(inimerse_python PRIVATE
      "${CMAKE_BINARY_DIR}/bindings/c" "${XLANG_PYTHON_INCLUDE}"
      "${XLANG_PYTHON_ARCH_INCLUDE}")
    target_link_libraries(inimerse_python PRIVATE inimerse_engine)

    # --- compile + package the Java facade --------------------------------
    add_custom_command(OUTPUT "${XLANG_JAVA_STAMP}"
      COMMAND "${CMAKE_COMMAND}" -E make_directory "${XLANG_JAVA_CLASSES_DIR}"
      COMMAND "${XLANG_JAVA_HOME}/bin/javac" -encoding UTF-8 -d "${XLANG_JAVA_CLASSES_DIR}"
              "${XLANG_JAVA_SRC}" "${CMAKE_SOURCE_DIR}/src/bridge/InimerseBridgeMain.java"
      COMMAND "${CMAKE_COMMAND}" -E touch "${XLANG_JAVA_STAMP}"
      DEPENDS "${XLANG_JAVA_SRC}" "${CMAKE_SOURCE_DIR}/src/bridge/InimerseBridgeMain.java"
      COMMENT "javac: InimerseBridge + InimerseBridgeMain" VERBATIM)

    add_custom_command(OUTPUT "${XLANG_JAR}"
      COMMAND "${CMAKE_COMMAND}" -E make_directory "${XLANG_BRIDGE_DIR}"
      COMMAND "${XLANG_JAVA_HOME}/bin/jar" cf "${XLANG_JAR}"
              -C "${XLANG_JAVA_CLASSES_DIR}" .
      DEPENDS "${XLANG_JAVA_STAMP}"
      COMMENT "jar: InimerseBridge.jar" VERBATIM)

    add_custom_target(inimerse_bridge_jar ALL DEPENDS "${XLANG_JAR}")
    add_dependencies(inimerse_bridge_jar inimerse_bridge)
  else()
    message(WARNING
      "xlang bridges: no toolchain at ${XLANG_TOOLCHAIN} "
      "(need usr/include/python3.14/Python.h and usr/lib/jvm/java-17-openjdk-amd64). "
      "The bridge artifacts are not built and the two bridge regressions will skip. "
      "See examples/BUILDING_BRIDGES.md.")
  endif()

  # Registered unconditionally: if the toolchain is absent these exit 77 and
  # CTest reports them as skipped, so the suite never looks greener than it is.
  add_test(NAME xlang_python_bridge
    COMMAND "${XLANG_TEST_PYTHON}" "${CMAKE_SOURCE_DIR}/tools/xlang_python_bridge.test.py"
            "${CMAKE_BINARY_DIR}" "${XLANG_TOOLCHAIN}")
  set_tests_properties(xlang_python_bridge PROPERTIES
    WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}" TIMEOUT 300
    LABELS "bridge;python" SKIP_RETURN_CODE 77)

  add_test(NAME xlang_java_bridge
    COMMAND "${XLANG_TEST_PYTHON}" "${CMAKE_SOURCE_DIR}/tools/xlang_java_bridge.test.py"
            "${CMAKE_BINARY_DIR}" "${XLANG_TOOLCHAIN}")
  set_tests_properties(xlang_java_bridge PROPERTIES
    WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}" TIMEOUT 300
    LABELS "bridge;java" SKIP_RETURN_CODE 77)

  add_test(NAME version_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "inimerse ${INIMERSE_PACKAGE_VERSION}" -- $<TARGET_FILE:inimerse> --version)
  set_tests_properties(version_runtime PROPERTIES
    TIMEOUT 15 LABELS "release;metadata"
)
  add_test(NAME result_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "result is_ok=true.*result unwrap_or=42.*result is_ok_err=false.*result unwrap_or_err=99.*result unwrap=42" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/result_v04.im)
  set_tests_properties(result_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;result")
  add_test(NAME collection_comprehension_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/collection_comprehension_v04.im)
  set_tests_properties(collection_comprehension_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar" PASS_REGULAR_EXPRESSION "102")
  add_test(NAME collection_core_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/collection_core_v04.im)
  set_tests_properties(collection_core_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;collection" PASS_REGULAR_EXPRESSION "3\n3\n1,2")
  add_test(NAME type_collection_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "typecoll x=42" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/type_collection_v04.im)
  set_tests_properties(type_collection_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;types;collection")
  # `be` was removed as a declaration keyword (docs/TYPESET_V06.md §3.1,
  # docs/SYNTAX.md §6.3).  The word stays *reserved* on purpose.  These four
  # registrations pin the shape that must not come back: with `be` demoted to an
  # ordinary identifier, `be = 5` becomes an assignment to a variable named be and
  # `x be Byte: 42` splits into three statements that re-declare the global Byte --
  # both silent.  Before the removal the same line was swallowed as a label block
  # (x stayed nil, Byte was overwritten).  No WILL_FAIL: with a PASS regex set,
  # CTest ignores the exit code and judges by the regex alone, so WILL_FAIL would
  # invert a match into a failure.  The regex pins the reason, not just the abort.
  add_test(NAME be_removed_decl_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "Error at line 15.*declarations were removed.*name: set" --exit 1 -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/be_removed_decl_v04.im)
  set_tests_properties(be_removed_decl_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;types;collection;syntax" FAIL_REGULAR_EXPRESSION "must not be reached")
  add_test(NAME be_removed_assign_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "declarations were removed" --exit 1 -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/be_removed_assign_v04.im)
  set_tests_properties(be_removed_assign_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;types;collection;syntax" FAIL_REGULAR_EXPRESSION "must not be reached")
  add_test(NAME be_removed_bare_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "declarations were removed" --exit 1 -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/be_removed_bare_v04.im)
  set_tests_properties(be_removed_bare_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;types;collection;syntax" FAIL_REGULAR_EXPRESSION "must not be reached")
  add_test(NAME bind_init_overflow_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/bind_init_overflow_v04.im)
  set_tests_properties(bind_init_overflow_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;types;collection" PASS_REGULAR_EXPRESSION "initial value out of range" FAIL_REGULAR_EXPRESSION "must not be reached")
  file(MAKE_DIRECTORY ${CMAKE_BINARY_DIR}/range_meta_sandbox)
  add_test(NAME range_meta_runtime
    COMMAND ${CMAKE_COMMAND} -E chdir ${CMAKE_BINARY_DIR}/range_meta_sandbox
      $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/range_meta_v04.im)
  set_tests_properties(range_meta_runtime PROPERTIES TIMEOUT 15 LABELS "language;types;metadata" PASS_REGULAR_EXPRESSION "range-meta-pass")
  add_test(NAME posix_core_api_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "posix-core-api-ok" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/posix_core_api_v04.im)
  set_tests_properties(posix_core_api_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;collection;strings")
  add_test(NAME posix_runtime_parity COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "posix-runtime-parity-ok" --shape "${INIMERSE_PARITY_LOAD_MISSING}" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/posix_runtime_parity_v04.im)
  # Enabled on both platforms.  It used to be `DISABLED TRUE` on Windows, which left the
  # only test that compares the two runtimes unrun on the platform where they diverge --
  # and a disabled test reports as "passed" (docs/AUDIT.md §1.37, §1.43).  The one known
  # divergence is asserted per platform instead: `load_params` on a missing file answers
  # -1 on POSIX (posix_unsupported) and 0 on WIN32 (a real implementation), so each side's
  # CURRENT value is pinned and either side drifting turns this red.  Note that the old
  # `DISABLED TRUE` branch set no assertions at all, so deleting it alone would have
  # produced a green test that asserted nothing.
  if(WIN32)
    set(INIMERSE_PARITY_LOAD_MISSING "parity load_missing=0")
  else()
    set(INIMERSE_PARITY_LOAD_MISSING "parity load_missing=-1")
  endif()
  set_tests_properties(posix_runtime_parity PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;posix" FAIL_REGULAR_EXPRESSION "posix-runtime-parity-fail")
  add_test(NAME gc_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "gc-ran\n[{]runs: [0-9]+, freed: [0-9]+, enabled: 1," --shape "\ntrue\ngc-stats-ok" --shape "thread-result-alive\n3\n" --shape "closure-capture-alive\n3\n" --shape "root-alive\n3\ngc-done" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/gc_runtime_v04.im)
  set_tests_properties(gc_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;memory;gc")
  # The constrained global is itself a GC root: the bound set has no other
  # C-side holder (the global stores the value, not the set), so it lives or dies
  # by the global_bound[] root in the mark phase.  gc_runtime_v04.im covers the
  # thread result, the closure capture and a plain array root, not this one.
  add_test(NAME gc_bound_root COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "bound-root-after-gc=2.*bound-rewrite-ok" --exit 1 -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/gc_bound_root_v04.im)
  set_tests_properties(gc_bound_root PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 20 LABELS "language;memory;gc;types;collection" FAIL_REGULAR_EXPRESSION "must not be reached")
  add_test(NAME pipeline_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/pipeline_v04.im)
  set_tests_properties(pipeline_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar" PASS_REGULAR_EXPRESSION "pipe one=5\npipe two=4\npipe arg=5\npipe order=1")
  add_test(NAME result_question_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "resultq value=42.*resultq caught.*resultq reached=0" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/result_question_v04.im)
  # Assert on the marked VALUE line, not on the unreachable literal.  This was forced by a
  # compiler debug dump that wrote the first 16 string-pool entries to stderr on every
  # compile (`src/compiler/compiler.c:3116`, removed this round), which made
  # FAIL_REGULAR_EXPRESSION "resultq unreachable" match the echo even when the statement
  # never ran.  The dump is gone; asserting on values is still the rule (docs/SYNTAX.md
  # §7.2 M13: 66 of 101 CTest cases asserted only the exit code).
  set_tests_properties(result_question_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;result")
  add_test(NAME null_coalesce_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "coalesce nil=42.*coalesce some=7" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/null_coalesce_v04.im)
  set_tests_properties(null_coalesce_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;null-safety")
  add_test(NAME optional_member_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/optional_member_v04.im)
  # The old compiler string-pool dump echoed the dict literal's own "inimerse" even when
  # `?.` was broken (that dump is removed; see the note on result_question_runtime above)
  # -- assert on the OM-prefixed value lines. PASS catches the key being truncated
  # (bytecode_add_string got a non-NUL-terminated StringView); FAIL catches the
  # stale recycled register that made nil?.name return the previous result.
  set_tests_properties(optional_member_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;null-safety" PASS_REGULAR_EXPRESSION "OM present=inimerse" FAIL_REGULAR_EXPRESSION "OM missing=inimerse")
  add_test(NAME chained_comparison_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "chain inside-hit.*chain hits=1 end" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/chained_comparison_v04.im)
  set_tests_properties(chained_comparison_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;comparison")
  add_test(NAME postfix_condition_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "postfix if-true.*postfix say-if.*postfix unless-block.*postfix fired=0" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/postfix_condition_v04.im)
  set_tests_properties(postfix_condition_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;control-flow")
  # Regression for the cross-line postfix-if ambiguity: a next-line `if cond { ... }` used to be
  # swallowed as a postfix condition of the previous statement, and the orphaned block was then
  # parsed as a dict literal (`expected ':', but got '}'`).  The test must both run (exit 0 is the
  # primary assertion) and keep the same-line postfix working while unless still suppresses.
  add_test(NAME postfix_condition_multiline_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "postfix-ok.*multiline-if-ok" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/postfix_condition_multiline_v05.im)
  set_tests_properties(postfix_condition_multiline_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;control-flow" FAIL_REGULAR_EXPRESSION "not-printed")
  add_test(NAME result_propagation_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "resultprop unwrapped=7.*resultprop err_is_ok=false.*resultprop err=inner" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/result_propagation_v04.im)
  set_tests_properties(result_propagation_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;result")
  add_test(NAME result_finally_propagation_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "finally-ran\n1\n" --shape "\n13\n11111\n" --shape "cleanup\n111111\n" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/result_finally_propagation_probe_v04.im)
  set_tests_properties(result_finally_propagation_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;error-handling;result" FAIL_REGULAR_EXPRESSION "inner")
  add_test(NAME try_finally_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "finally normal=101.*finally nested=100.*finally nested err=rethrow-me.*finally caught=1110" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/try_finally_v04.im)
  set_tests_properties(try_finally_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;error-handling")
  add_test(NAME finally_return_override_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/finally_return_override_v04.im)
  set_tests_properties(finally_return_override_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;error-handling;control-flow" PASS_REGULAR_EXPRESSION "8\n1\n12\n111")
  add_test(NAME finally_break_diagnostic COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/finally_control_flow.test.py $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/finally_control_flow_probe_v04.im "break is not allowed in finally")
  set_tests_properties(finally_break_diagnostic PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;error-handling;control-flow")
  add_test(NAME finally_continue_diagnostic COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/finally_control_flow.test.py $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/finally_continue_control_flow_probe_v04.im "continue is not allowed in finally")
  set_tests_properties(finally_continue_diagnostic PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;error-handling;control-flow")
  add_test(NAME finally_goto_diagnostic COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/finally_control_flow.test.py $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/finally_goto_control_flow_probe_v04.im "goto is not allowed in finally")
  set_tests_properties(finally_goto_diagnostic PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;error-handling;control-flow")
  add_test(NAME case_try_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "deep-structural-hit code=404" --shape "nested-result-hit first=11 code=42" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/case_try_v04.im)
  # `.im` -> real `.vverse`: drive the engine builtin `verse_pack` (src/mod/
  # verse_dist_mod.c) through a script and judge the artifact with the read-only
  # reference (tools/vverse_pack.js, tools/vverse_validate.js) plus the engine's
  # own reader.  The test also proves packing leaves the source tree untouched
  # and is byte-deterministic.  Node is the judge, so gate it on INIMERSE_NODE.
  if(INIMERSE_NODE)
    add_test(NAME vverse_cli_regression
      COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/vverse_cli.test.py
              $<TARGET_FILE:inimerse> $<TARGET_FILE:vverse_pack_probe>)
    set_tests_properties(vverse_cli_regression PROPERTIES
      WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 180 LABELS "protocol;regression")
  endif()
  set_tests_properties(case_try_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;result;case")
  add_test(NAME lint_case_try_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "guarded err coverage" --exit 1 -- $<TARGET_FILE:inimerse> --lint ${CMAKE_SOURCE_DIR}/vtest/lint_case_try_v04.im)
  set_tests_properties(lint_case_try_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;lint;case;result" FAIL_REGULAR_EXPRESSION "line 11")
  add_test(NAME lint_case_enum_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "missing members: E, W" --exit 1 -- $<TARGET_FILE:inimerse> --lint ${CMAKE_SOURCE_DIR}/vtest/lint_case_enum_v04.im)
  set_tests_properties(lint_case_enum_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;lint;case;types" FAIL_REGULAR_EXPRESSION "line 11")
  add_test(NAME lint_case_membership_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "finite-set membership branch already covers" --exit 1 -- $<TARGET_FILE:inimerse> --lint ${CMAKE_SOURCE_DIR}/vtest/lint_case_membership_v04.im)
  set_tests_properties(lint_case_membership_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;lint;case;types" FAIL_REGULAR_EXPRESSION "line 4")
  add_test(NAME lint_case_try_members_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "is missing members: 0x11 permission_denied, 0x12 disk_full" --exit 1 -- $<TARGET_FILE:inimerse> --lint ${CMAKE_SOURCE_DIR}/vtest/lint_case_try_members_v04.im)
  set_tests_properties(lint_case_try_members_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;lint;case;result" FAIL_REGULAR_EXPRESSION "line 11")
  add_test(NAME lint_case_try_alias_runtime COMMAND inimerse --lint ${CMAKE_SOURCE_DIR}/vtest/lint_case_try_alias_v04.im)
  file(MAKE_DIRECTORY ${CMAKE_BINARY_DIR}/lint_alias_sandbox)
  set_tests_properties(lint_case_try_alias_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_BINARY_DIR}/lint_alias_sandbox TIMEOUT 15 LABELS "language;lint;case;result;types" FAIL_REGULAR_EXPRESSION "case try guarded err coverage|finite err type")
  # The five lint_case_* tests above assert their findings through CTest's
  # PASS_REGULAR_EXPRESSION, and that property takes precedence over the process
  # exit code -- so none of them can see whether --lint's own verdict is
  # readable by a shell, and none can notice an *extra* finding.  This driver
  # asserts the whole table at once: exit code (1 = findings, 2 = unreadable,
  # 0 = clean), exact finding count and required text, plus one pinned
  # limitation (a syntax error stays invisible to the line-based scanner).
  # See docs/SYNTAX.md M11.
  add_test(NAME lint_expected_regression
    COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/lint_expected.test.py $<TARGET_FILE:inimerse>)
  set_tests_properties(lint_expected_regression PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "language;lint;regression")
  add_test(NAME case_collection_patterns_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "coll positive-type=42.*coll range-hit=7.*coll wildcard-hit=999" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/case_collection_patterns_v04.im)
  # The `=NN` values come from `+ str(N)` in the script, so this regex can only
  # be satisfied by the program's own output -- never by the engine's echo line,
  # which lists every string literal of the program and would match a marker
  # built from literals alone.
  set_tests_properties(case_collection_patterns_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;case;collection;types")
  add_test(NAME case_structural_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "struct record-hit=1.*struct nested-hit=2.*struct deep-hit=3.*struct bind=not_found:1.*struct missing-safe=5" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/case_structural_v04.im)
  set_tests_properties(case_structural_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;case;structure")
  add_test(NAME case_alias_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "alias whole=42.*alias ranged=42.*alias guarded=42.*alias guarded2-miss" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/case_alias_v04.im)
  # The `alias ` prefixes make the assertion target the values the program
  # prints.  A bare `42` would also match the engine's echo of the string
  # literals, so it would pass even with the alias stuck at nil.
  set_tests_properties(case_alias_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;case;structure")
  add_test(NAME case_array_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/case_array_v04.im)
  set_tests_properties(case_array_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;case;structure" PASS_REGULAR_EXPRESSION "30\n20")
  add_test(NAME case_nested_patterns_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "53" --shape "nested-fallback-ok kind=ok code=42" --shape "nested-literal-ok a=1 b=2" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/case_nested_patterns_v04.im)
  set_tests_properties(case_nested_patterns_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;case;structure")
  add_test(NAME lambda_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "lambda double=42.*lambda sum2=5" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/lambda_v04.im)
  add_test(NAME composition_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/composition_v04.im)
  set_tests_properties(composition_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;functional" PASS_REGULAR_EXPRESSION "8\n8")
  add_test(NAME lambda_capture_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "lambda capture2=5.*lambda capture10=13.*lambda local=8" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/lambda_capture_v04.im)
  # Renamed from lambda_capture_rejected_v04.im: bd69935 implemented captured
  # lambdas and flipped the file's expectation to the working case without
  # renaming it, so the name claimed a contract that no longer existed.
  set_tests_properties(lambda_capture_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;functional")
  add_test(NAME lambda_nested_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/lambda_nested_v04.im)
  add_test(NAME function_value_lifetime_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "12.*7.*closure-throw-caught" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/function_value_lifetime_v04.im)
  set_tests_properties(function_value_lifetime_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;functional;memory")
  add_test(NAME function_thread_lifetime_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "9.*function-thread-lifetime-ok" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/function_thread_lifetime_v04.im)
  file(MAKE_DIRECTORY ${CMAKE_BINARY_DIR}/function_thread_sandbox)
  set_tests_properties(function_thread_lifetime_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_BINARY_DIR}/function_thread_sandbox TIMEOUT 15 LABELS "language;functional;memory;thread")
  file(MAKE_DIRECTORY ${CMAKE_BINARY_DIR}/thread_runtime_sandbox)
  add_test(NAME thread_result_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "worker-failed" --shape "release-plain\ntrue\n" --shape "released-result-is-err\nfalse\n" --shape "restarted-plain\n11\n" --shape "release-task\ntrue\n" --shape "restarted-task\n9\n" --shape "release-running\nfalse\n" --shape "release-finished\ntrue\n" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/thread_result_v04.im)
  set_tests_properties(thread_result_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_BINARY_DIR}/thread_runtime_sandbox TIMEOUT 15 LABELS "language;thread;result;error-handling")
  add_test(NAME thread_await_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "thread-await-ok" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/thread_await_v04.im)
  set_tests_properties(thread_await_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_BINARY_DIR}/thread_runtime_sandbox TIMEOUT 30 LABELS "language;thread;result;error-handling" FAIL_REGULAR_EXPRESSION "thread-await-fail!")
  add_test(NAME eidos_desugar_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/eidos_desugar.test.py)
  set_tests_properties(eidos_desugar_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;eidos")
  add_test(NAME eidos_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/eidos_runtime.test.py $<TARGET_FILE:inimerse>)
  set_tests_properties(eidos_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;eidos")
  set_tests_properties(lambda_nested_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;functional" PASS_REGULAR_EXPRESSION "lambda nested=9")
  set_tests_properties(lambda_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax-sugar;functional")
  add_test(NAME float_precision_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/float_precision_v04.im)
  set_tests_properties(float_precision_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;numeric" PASS_REGULAR_EXPRESSION "float value=1.2345678901234567")
  # Regression for BOARD row `engine-push-call-arg-miscompile`: a user-function call
  # nested inside another call's argument list corrupted the VM operand stack because
  # L_RETURN restored `t->sp` from frame_sp[frame_count] instead of [frame_count - 1].
  # Both forms exit 0 whether or not the defect is present, so these tests assert
  # NUMBERS, never exit codes.  The engine prints module-load preamble lines before the
  # program output, so the patterns are substrings, not whole-output anchors.
  # `alone` is the control (it produced the right answer even on main); `shared` is the
  # one that fails on main, and the pair is what pins "both forms must agree".
  add_test(NAME call_arg_clobber_alone_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "callarg-alone-ok n=2" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/call_arg_clobber_alone_v05.im)
  set_tests_properties(call_arg_clobber_alone_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;compiler;regression" FAIL_REGULAR_EXPRESSION "n=1|n=0")
  add_test(NAME call_arg_clobber_shared_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "callarg-shared-ok m1=1 m2=2 m3=2 m4=1 m5=1 dk=1 nest=1 rep=2,2,2" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/call_arg_clobber_shared_v05.im)
  set_tests_properties(call_arg_clobber_shared_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;compiler;regression" FAIL_REGULAR_EXPRESSION "m2=1|dk=0|nest=0|rep=1,1,1")
  # Regression for the `list`/`len` off-by-one on sets (docs/AUDIT.md §1.9):
  # vm_set_to_array() handed back an already-1-based array handle while all three of
  # its callers treat the result as a raw pool index, so `list(<set>)` answered the
  # NEXT pool slot -- an unrelated, usually empty array -- and `len(<set>)` measured
  # that same wrong array.  The defect changes VALUES, never the exit code, so this
  # asserts numbers.  The "a set in a variable is not enumerable at all" gap that
  # this line used to name as a separate defect is now fixed and pinned by
  # set_components_enumerable_runtime below.
  add_test(NAME list_set_off_by_one_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "listset-ok n=3 first=1 last=3 setlen=3" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/list_set_off_by_one_v05.im)
  set_tests_properties(list_set_off_by_one_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "n=0|first=nil|setlen=0")
  # A set literal is a union of i64, items and interval COMPONENTS; enumerating only
  # the first two made list()/len()/size() blind to any set written as `1, 2, Z[7~9]`
  # or `z = Z[1~3]`, and vm_set_add_comp dropped the i64 half of a nested literal.
  # Values only, never exit codes.  See docs/AUDIT.md §1.10.
  add_test(NAME set_components_enumerable_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "setcomp-ok union=5/1,9 two=6/5 overlap=3/3 single=3 nested=4/4 size=3 infinite=0,nil" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/set_components_enumerable_v05.im)
  set_tests_properties(set_components_enumerable_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "union=0|overlap=0|single=0|nested=1|size=nil")
  # A FloatN/floatN interval is a lattice, so it must be walked by index: adding the
  # step drifted above the last member and hid it from list()/len() while `in` kept
  # answering true.  See docs/AUDIT.md §1.10.
  add_test(NAME set_float_lattice_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "setlattice-ok n=4 last03=true in03=true upper=3 upper0=false half=6 int=6 big=100" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/set_float_lattice_v05.im)
  set_tests_properties(set_float_lattice_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "n=3|last03=false|in03=false|upper0=true")
  # L_CALL_BUILTIN used to fall through when the name was not registered, so the call
  # returned the last pushed operand instead of failing: str2int("42") handed back the
  # string "42" and the program kept going.  Both compilation backends already refuse
  # an unknown callee at compile time; this is the interpreter catching up.  The name
  # in the test exists in no build, so it does not depend on which modules are linked.
  # The regexes deliberately quote only text that is NOT a string literal in the test:
  # the engine dumps its string pool on stderr, and an unanchored FAIL regex that names
  # a literal in the source matches that dump and reports a false failure.
  # See docs/AUDIT.md §1.11.
  add_test(NAME unknown_builtin_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "unreg-ok state=1 control=true" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/unknown_builtin_v05.im)
  set_tests_properties(unknown_builtin_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "unreg-ok state=0|unreg-ok state=2|control=false")

  # contract_test.im is the repo-root API/SPI conformance suite.  It had been a manual,
  # dormant suite: the OP_CONCAT integer-overflow defect (§1.8) and the list(<set>)
  # handle defect (§1.10) were both first caught by it, yet it was registered nowhere --
  # and a suite that is not run is a suite that does not exist.  It is registered here.
  # io_mod/gui_mod register str2int/noise2d/gui_*, and the POSIX build stubs those
  # modules out, so calling them now throws "unknown builtin function" (§1.11).  The
  # suite probes for each module and skips the dependent sections instead of failing,
  # prints the probe values, and asserts a floor of 60 of its 73 checks so a mass skip
  # cannot pass silently.  There is deliberately no FAIL_REGULAR_EXPRESSION: the throw
  # text is a string literal in the suite, and CTest reads the engine's stderr string
  # pool dump, so naming it would match the dump on a green run.  A throw exits 1 and
  # fails the test on the exit code alone.
  add_test(NAME contract_suite_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "contract: [0-9]+ passed" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/contract_test.im)
  set_tests_properties(contract_suite_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "vm;language;regression;contract")

  # vm_set_to_array stops at two gates and returns -1 rather than enumerating: the
  # span gate (a lattice of ten million members or more) and the range gate
  # (|endpoint| > 9.0e18, or an integer lattice outside int32, since VAL_INT holds
  # 32 bits).  Refusing is the contract -- truncating to the first N members would
  # be cheap and wrong -- but nothing pinned either gate.  len() returns 0 for a
  # refused set AND for an empty one, so the test asserts list(), where a refusal
  # is nil and an empty interval is [].
  # See docs/AUDIT.md §1.10.
  add_test(NAME set_enumeration_refusal_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "setrefuse-ok bigspan=nil edge=nil i32=nil neg32=nil empty=0 ok10=10 ok3=3" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/set_enumeration_refusal_v05.im)
  set_tests_properties(set_enumeration_refusal_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "ok10=0|ok3=0|empty=nil")
  # sum() read a set straight out of its storage and only when it had no interval
  # COMPONENTS, so `1, 2, Z[7~9]` summed to 0 while len() was 5; and it accumulated
  # integers in a double, so anything above 2^53 was rounded before push_int saw it.
  # Both copies of the function (posix_core_sum, and builtin_sum on WIN32) are fixed.
  # A third defect lived only in POSIX: a non-numeric element was answered with nil
  # while WIN32 raised `sum: non-numeric element`, so the same program meant two
  # different things per platform -- and nil was unobservable as a failure, because
  # `sum([1, "a"]) + 1` was 1 (arithmetic absorbs nil).  Both now raise, with one
  # element rule (VAL_INT and VAL_FLOAT only).  Values only, never exit codes: the
  # raising branches are wrapped in try/catch and asserted on the message text.
  # See docs/AUDIT.md §1.15 and §1.25.
  add_test(NAME sum_components_int64_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "sum-ok comp=27 two=14 single=10 big=9007199254740993 big2=9007199254740994 plain=6 float=3.5 empty=0 inf=nil refuse-bool=sum: non-numeric element refuse-str=sum: non-numeric element refuse-nil=sum: non-numeric element" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/sum_components_int64_v06.im)
  set_tests_properties(sum_components_int64_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "comp=0|two=0|single=0|big=9007199254740992|refuse-bool=nil|refuse-str=nil|refuse-nil=nil")
  # str() summarised a set as set(iCount + count) -- the LITERAL part only -- so
  # `str(Z[1~4])` printed set(0) beside `len(Z[1~4]) == 4`.  It now enumerates
  # through vm_set_to_array whenever the set has a component, exactly as len(),
  # size(), list() and sum() do.  Values only, never exit codes.  See §1.17.
  add_test(NAME set_str_component_count_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "setstr-ok union=set\\(5\\)/5 single=set\\(4\\)/4 overlap=set\\(3\\)/3 two=set\\(6\\)/6 plain=set\\(3\\)/3 refused=set\\(0\\)/0 named=set\\(Z\\) interval=set\\(float1 interval\\)" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/set_str_component_count_v06.im)
  set_tests_properties(set_str_component_count_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "union=set\\(2\\)|single=set\\(0\\)|overlap=set\\(1\\)|two=set\\(0\\)|plain=set\\(0\\)")
  # Five places each decided truthiness for themselves and disagreed.  `if ""`,
  # `"" or f()`, `"" and f()`, `not ""` and `bool("")` did not share a rule: the
  # empty string was truthy for `if` but falsy for `or`/`not`/`bool`, and a dict or
  # a set did not short-circuit `or` while an array did.  They now all call one
  # helper, vm_truthy().  The pin observes the rule AND the short-circuit, because
  # the value alone does not discriminate -- `or` yields a boolean either way.  The
  # counter is an array slot on purpose: `n = n + 1` inside a function creates a
  # local that shadows the global, so the counter reads 0 no matter what ran.
  # Values only, never exit codes.  See docs/AUDIT.md §1.18.
  add_test(NAME truthiness_single_point_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/truthiness_single_point_v06.im)
  set_tests_properties(truthiness_single_point_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" PASS_REGULAR_EXPRESSION "truth estr:T:false:true:0:1 str:T:false:true:0:1 arr:T:false:true:0:1 dict:T:false:true:0:1 set:T:false:true:0:1 zero:F:true:false:1:0 one:T:false:true:0:1 fzero:F:true:false:1:0 nil:F:true:false:1:0" FAIL_REGULAR_EXPRESSION "estr:T:false:false:1:1|str:T:false:true:1:1|dict:T:false:true:1:1|set:T:false:true:1:1")

  # `X.type == VAL_INT ? X.ival : (int)X.fval` read the union's DOUBLE member for
  # a bool: sqrt(true) answered 2.22e-162, float(true) the bit pattern of 1, and
  # gc_auto(true) turned GC OFF.  The FAIL regex was checked both ways with
  # grep -E (matches pre-fix, not post-fix).  See docs/AUDIT.md §1.20.
  add_test(NAME union_member_tag_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "union-ok sqrt-true=1 sqrt-false=0 sqrt-int=2 float-true=1 float-false=0 float-nil=0 aadd=1 aset=1 gcauto-true=1 gcauto-false=0" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/union_member_tag_v06.im)
  set_tests_properties(union_member_tag_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "sqrt-true=2\\.22|float-true=4\\.94|aadd=0|aset=0|gcauto-true=0")

  # `+` concatenates when EITHER operand is a string, but L_ADD sent only the
  # right operand through value_to_string() and read the left one out of
  # `a->sval` -- which is the empty string for a freshly loaded integer, so the
  # left operand vanished (`5 + "7"` answered "7").  L_CONCAT had the identical
  # asymmetry for 3+-term chains.  The FAIL regex was checked both ways with
  # grep -E (matches pre-fix, not post-fix).  See docs/AUDIT.md §1.23.
  add_test(NAME concat_left_operand_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "concat-ok intstr=57 strlit=5a nil=nilx bool=truex float=5\\.5x chain3=578 chainix=575 rev=a5" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/concat_left_operand_v06.im)
  set_tests_properties(concat_left_operand_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "concat-ok intstr=7 |strlit=a |nil=x |bool=x |float=x |chain3=78 |chainix=75 ")
  # atomic_add/atomic_set narrowed through `int` on a 64-bit slot, so
  # atomic_set("k", 3000000000) answered -1294967296 -- silently, exit code 0.
  # The add is now a CAS loop that raises numeric_overflow instead of wrapping,
  # matching `+`.  The FAIL regex was checked both ways with grep -E (matches
  # pre-fix, not post-fix).  See docs/AUDIT.md §1.24.
  add_test(NAME atomic_int64_width_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "atomic-ok set=3000000000 add=3000000000 get=3000000000 add2p31=2147483648 get2=2147483648 small=7 getsmall=7 ovf1=numeric_overflow keep1=9223372036854775807 half=9223372036854775807 ovf2=numeric_overflow keep2=9223372036854775807" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/atomic_int64_width_v06.im)
  set_tests_properties(atomic_int64_width_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;runtime;regression" FAIL_REGULAR_EXPRESSION "set=-1294967296|add=-1294967296|get=-1294967296|add2p31=-2147483648|get2=-2147483648|ovf1=0 |half=-1 |ovf2=0 ")

  # val_cmp() fell through to val_as_double(), whose `default` is 0.0, so every
  # non-numeric value compared as the number 0: `"abc" < 1`, `[1, 2] < 1` and
  # `nil <= 0` were all true while `==` said those pairs were not equal, and
  # max() over a set holding nil answered 5.  Ordering is now defined only
  # between two strings or between two numbers; anything else raises
  # type_mismatch.  The FAIL regex was checked both ways with grep -E (matches
  # pre-fix, not post-fix).  See docs/AUDIT.md 1.26.
  add_test(NAME order_requires_orderable_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "order-ok strnum=type_mismatch arrnum=type_mismatch nille=type_mismatch zerole=type_mismatch nillt=type_mismatch streq=false strlt=true strgt=false numlt=true numle=true boollt=true biglt=true minset=nil maxset=nil minscalar=nil" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/order_requires_orderable_v06.im)
  set_tests_properties(order_requires_orderable_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "strnum=true|arrnum=true|nille=true|zerole=true|nillt=true|maxset=5 ")

  # Pins "vm_init leaves no field indeterminate" (docs/AUDIT.md §1.28): prefills
  # a VM with 0xAA, calls vm_init, and checks the fields the old field-by-field
  # list never mentioned. It links the engine objects directly, which is the only
  # way a C test can observe the C-side initialization contract at all.
  add_executable(vm_init_probe src/vm/vm_init_probe.c)
  target_link_libraries(vm_init_probe PRIVATE inimerse_engine)
  if(WIN32)
    target_link_libraries(vm_init_probe PRIVATE m winhttp crypt32 gdi32 winmm msimg32
      windowscodecs ole32 ws2_32 comdlg32 shell32 shlwapi iphlpapi)
  else()
    target_link_libraries(vm_init_probe PRIVATE m Threads::Threads ${CMAKE_DL_LIBS})
  endif()
  add_test(NAME vm_init_probe COMMAND vm_init_probe)

  # Pins "a predicate answers a bool, on every platform" (docs/AUDIT.md §1.34).
  # str() is where the divergence showed: the Windows runtime built
  # startswith/endswith with push_int, so str(startswith(s," ")) answered "1"
  # there and "true" on POSIX.  Registered last so no existing #N moves.
  add_test(NAME predicate_result_type_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "predbool true true false 14" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/predicate_result_type_v06.im)
  set_tests_properties(predicate_result_type_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;strings" FAIL_REGULAR_EXPRESSION "predbool 1|predbool true 1|predbool true true 1")

  install(PROGRAMS tools/inim.py DESTINATION bin RENAME inim)
  install(FILES README.md LICENSE DESTINATION share/doc/inimerse)
else()
  message(STATUS "Building portable platform probes only; platform-specific VM modules remain disabled")
endif()

# The Python harnesses print UTF-8 (selfhost_bench.py's suite labels are Chinese),
# while a Windows console defaults to the ANSI codepage -- cp1252 on the hosted
# runners -- where print() raises UnicodeEncodeError.  Pin the stream encoding for
# every registered test, in one place, instead of inside each harness.
get_property(INIMERSE_ALL_TESTS DIRECTORY PROPERTY TESTS)
if(INIMERSE_ALL_TESTS)
  set_tests_properties(${INIMERSE_ALL_TESTS} PROPERTIES ENVIRONMENT "PYTHONIOENCODING=utf-8")
endif()

# Pins "a connect timeout covers name resolution too" (docs/AUDIT.md §1.40).
# getaddrinfo() has no timeout in any standard, and it is the step that stalls
# when DNS is unreachable, so the pin injects the stall through LD_PRELOAD
# instead of needing a broken resolver (and it never needs the network).
# POSIX-only because the injection mechanism is the dynamic loader's.
#
# This block sits after the ENVIRONMENT loop above on purpose: that loop sets
# ENVIRONMENT on every registered test, which would overwrite the LD_PRELOAD
# this test needs.  It is registered here rather than earlier so that no existing
# #N moves; every block appended after it follows the same rule, so #123 stays
# resolve_timeout_runtime (the numbering rule is written down in docs/STATUS.md
# 10.67).  The blocks below register the pinned builtin contracts first
# (#124-#134) and then three evidence cases (#135-#137) on POSIX.
if(NOT WIN32 AND INIMERSE_BUILD_ENGINE)
  add_library(slowdns_preload MODULE src/platform/slowdns_preload.c)
  target_link_libraries(slowdns_preload PRIVATE ${CMAKE_DL_LIBS})
  add_executable(resolve_timeout_probe src/platform/socket.c src/platform/thread.c src/platform/resolve_timeout_probe.c)
  target_link_libraries(resolve_timeout_probe PRIVATE Threads::Threads)
  add_test(NAME resolve_timeout_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "resolve_bound: ok" -- $<TARGET_FILE:resolve_timeout_probe>)
  set_tests_properties(resolve_timeout_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "platform;smoke"
    ENVIRONMENT "LD_PRELOAD=$<TARGET_FILE:slowdns_preload>"
)
endif()

# Pins "a VFS path may never escape its mount prefix" (docs/AUDIT.md §1.43).
# im_vfs_normalize()'s ".." branch searched the caller's buffer with
# strchr(out, '/') before out[w] had been terminated, so it read uninitialized
# bytes and answered differently run to run -- on this tree
# "os:/../escape" normalized successfully, i.e. the escape was allowed.  The
# probe already asserted the opposite, but nothing registered it, so the gate
# never ran it and the failure was invisible.  It reads README.md through the
# "." mount, hence the source root as its working directory.
# Registered last so no existing #N moves.
add_test(NAME vfs_probe COMMAND vfs_probe)
set_tests_properties(vfs_probe PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "platform;smoke")

# A builtin name is one contract.  src/runtime/runtime.c (WIN32) and
# src/runtime/runtime_posix.c (POSIX) register the same names through different
# code, so a name with two implementations is a name with two answers -- and the
# only test that compared them used to be one-sided.  This paragraph read, until
# da79097 ("tests: enable posix_runtime_parity on Windows; int(\"0x10\") is ruled
# 16, not withdrawn"), verbatim:
#
#     the only test that compared them, posix_runtime_parity, is DISABLED on Windows (:662)
#
# That is no longer true.  da79097 deleted the `DISABLED TRUE` branch, so
# `posix_runtime_parity` is registered on BOTH platforms now, and each
# registration carries its own expected value -- `parity load_missing=-1` on
# POSIX, `0` on WIN32 -- so neither side's current answer can drift unnoticed.
# The old wording is still readable at 18b865b:CMakeLists.txt.  The `:662` in
# that quote is the number as it stood then, not a pointer to follow; the
# registration is CMakeLists.txt:676 @ 621a602, and it is read by content --
# `grep -n 'posix_runtime_parity' CMakeLists.txt` -- because it moved once.
# This pin runs on BOTH platforms and prints one line either way, so on
# Linux it judges the POSIX copy and on Windows the WIN32 one.  It pins
# int()'s width, chr()'s type check, and the name guard that atomic_get/atomic_set
# were missing (which crashed the Windows engine).  int("0x10") is asserted: it
# was an open divergence (0 on POSIX, 16 on WIN32) and a human ruled it to 16 on
# both platforms, so it is a resolved contract now, not a crowned side.  See
# docs/AUDIT.md 1.45.
# Registered last so no existing #N moves.
add_test(NAME divergent_builtin_contract_runtime
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "divergent-ok i1=9007199254740993 i2=9223372036854775807 i3=16 i4=16 c1=A c2empty=true a1=type_mismatch a2=type_mismatch a3=type_mismatch a4=0" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/divergent_builtin_contract_v06.im)
set_tests_properties(divergent_builtin_contract_runtime PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;types;regression"

  FAIL_REGULAR_EXPRESSION "a1=NO-THROW|a2=NO-THROW|a3=NO-THROW|a4=type_mismatch")

# ---------------------------------------------------------------------------
# round() with a non-number argument has two answers, and this pin asserts each
# platform's OWN answer instead of picking a winner: POSIX (posix_core_round,
# src/runtime/runtime_posix.c:104) returns nil, WIN32 (builtin_round,
# src/runtime/runtime.c:41) throws "round: expected number".
#
# REGISTERED, NOT RESOLVED.  Precedent: docs/AUDIT.md 1.25 -- sum() with a
# non-numeric element is nil on POSIX and a throw on WIN32, and that ruling kept
# both styles and recorded the divergence rather than unifying it.  Class:
# docs/SYNTAX.md 7.1 D5 -- a bad argument answered with nil is a silent wrong
# answer, the throw is loud; by 7's own classification the loud one is better,
# but "better" is not "decided".  See docs/AUDIT.md 1.45.
#
# Registered last so no existing #N moves.
add_test(NAME round_nonnumber_contract_runtime
         COMMAND inimerse --no-mods ${CMAKE_SOURCE_DIR}/vtest/round_nonnumber_contract_v06.im)
set_tests_properties(round_nonnumber_contract_runtime PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;types;regression")
if(WIN32)
  set_tests_properties(round_nonnumber_contract_runtime PROPERTIES
    PASS_REGULAR_EXPRESSION "round: expected number")
else()
  set_tests_properties(round_nonnumber_contract_runtime PROPERTIES
    PASS_REGULAR_EXPRESSION "round-nonnumber=nil")
endif()

# ---------------------------------------------------------------------------
# `.` and `?.` are two production points for one syntax, and the node carrying
# the difference is allocated by the parser.  `struct Expr`'s `member.safe`
# (src/parser/ast.h:63) was left uninitialised on the `.` path -- the parser
# allocated that node with malloc and wrote only type/object/member -- so `a.b`
# compiled as an index get whenever the allocator handed back a non-zero byte.
# A dotted global (for instance a parameter named `player.max_hp`) then silently
# read nil, and the symptom looked like a file-size threshold because the byte
# depended on the allocator's history.  Every AST node is allocated zeroed now,
# so `safe` is false by construction on `.` and explicitly true on `?.`.
#
# The probe poisons the small-object heap with 0x01 before each parse, so a node
# that is not zero-initialised is guaranteed to carry a non-zero `safe` instead
# of relying on luck: it reports 5 failures on the pre-fix parser and passes on
# the fixed one.  See docs/AUDIT.md 1.48.
#
# Registered last so no existing #N moves.
add_executable(parser_member_safe_probe
  src/parser/parser.c src/lexer/lexer.c src/common/common.c src/types/typeset.c src/types/metaformat.c
  src/parser/parser_member_safe_probe.c)
target_include_directories(parser_member_safe_probe PRIVATE src/parser src/lexer src/common)
if(NOT WIN32)
  target_compile_definitions(parser_member_safe_probe PRIVATE _GNU_SOURCE _stricmp=strcasecmp)
endif()
add_test(NAME parser_member_safe_probe COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "parser_member_safe_probe: ok" -- $<TARGET_FILE:parser_member_safe_probe>)
set_tests_properties(parser_member_safe_probe PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "parser;regression"
)

# ---------------------------------------------------------------------------
# Parameters and the working directory.  load_and_run() opens the parameter file
# AFTER chdir_to_script_dir() has moved the process into the script's directory,
# so a RELATIVE --params path was resolved against that directory instead of the
# caller's.  `inimerse --params vtest/p.params vtest/sub/s.im` therefore looked
# for `vtest/sub/vtest/p.params`, found nothing, and every parameter read as nil
# -- silently, with exit code 0.  The path is now pinned to an absolute one
# while the process is still in the caller's directory.
#
# The second pin is the sibling defect: a file the user NAMED with --params is
# not optional, so a miss is now an error instead of a silent nil.  The default
# `params.params` stays optional.
#
# The third pin is the precompiled path: vm_load_bytecode() rebinds globals by
# POSITION, so params loaded BEFORE the bytecode had their values attached to
# whichever name occupied that slot.  See docs/AUDIT.md 1.49.
#
# Registered last so no existing #N moves.
# NOTE: the --params arguments below are deliberately RELATIVE.  An absolute path
# would make the chdir invisible and the first test would pass against the bug.
add_test(NAME params_relative_path_runtime
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "params-relative speed=42" -- $<TARGET_FILE:inimerse> --no-mods --params vtest/params_relative_v06.params
                 vtest/params_sub/relative_script.im)
set_tests_properties(params_relative_path_runtime PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;params;regression"
)

add_test(NAME params_missing_explicit_runtime
         COMMAND inimerse --no-mods --params vtest/definitely_absent.params
                 vtest/params_sub/relative_script.im)
set_tests_properties(params_missing_explicit_runtime PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;params;regression"
  PASS_REGULAR_EXPRESSION "cannot read params"
  FAIL_REGULAR_EXPRESSION "params-relative speed=")

add_test(NAME params_precompiled_runtime
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "params-precompiled player=42" -- $<TARGET_FILE:inimerse> --no-mods --params vtest/params_precompiled_v06.params
                 vtest/params_precompiled_v06.inim)
set_tests_properties(params_precompiled_runtime PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;params;regression"
)

# spi_caps_contract_v06.im -- the capability string had two production points
# (posix_spi_meta's strstr chain and the Windows runtime's spi_parse_caps), and
# they answered "io net", "audio" and "ionet" differently.  Both now call the
# single vm_parse_caps.  Every string field is asserted once, because both
# platforms now agree on all of them; the caps argument's TYPE is still two
# production points (true -> 0 on POSIX, CAP_MASK on WIN32), so that ONE field
# is selected per platform here -- the divergence stays visible and
# change-detectable without anyone adjudicating it.  See docs/AUDIT.md 1.50.
#
# Registered last so no existing #N moves.
add_test(NAME spi_caps_contract_runtime
         COMMAND inimerse --no-mods ${CMAKE_SOURCE_DIR}/vtest/spi_caps_contract_v06.im)
set_tests_properties(spi_caps_contract_runtime PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;types;regression")
if(WIN32)
  set_tests_properties(spi_caps_contract_runtime PROPERTIES
    PASS_REGULAR_EXPRESSION "spi-caps-ok doc=768 space=0 audio=0 ionet=0 all=65280 int=256 bool=65280")
else()
  set_tests_properties(spi_caps_contract_runtime PROPERTIES
    PASS_REGULAR_EXPRESSION "spi-caps-ok doc=768 space=0 audio=0 ionet=0 all=65280 int=256 bool=0")
endif()

# docs/AUDIT.md 1.51 -- an atomic slot is an integer counter, and only that.
#
# atomic_get/atomic_add have two production points (src/runtime/runtime.c and
# src/runtime/runtime_posix.c) and neither consulted the slot's `type` tag
# before reading or writing the union.  atomic_get("y") on `y = 1.5` answered
# the IEEE754 bits of 1.5 on POSIX and 0 on Windows; atomic_add("h", 0) on
# `h = 2.5` destroyed the 2.5 on both, silently, exit code 0.
#
# The whole line is asserted because the defect exits 0 (docs/SYNTAX.md 7.2
# M13), and it is the SAME line on both platforms: both copies now consume one
# rule -- a slot that is not VAL_INT holds no integer counter, so the answer is
# 0 and the slot is left alone.  No per-platform branch, deliberately.
#
# Registered last so no existing #N moves.
add_test(NAME atomic_slot_type_contract_runtime
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "atomic-slot-ok g1=0 r1=0 y=1.5 r3=0 yz=1.5 g2=0 r2=0 s=abcdef g3=7 r4=12 n1=type_mismatch n2=type_mismatch n3=type_mismatch n4=0" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/atomic_slot_type_contract_v06.im)
set_tests_properties(atomic_slot_type_contract_runtime PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;types;regression"

  FAIL_REGULAR_EXPRESSION "n1=NO-THROW|n2=NO-THROW|n3=NO-THROW|n4=type_mismatch")

# docs/AUDIT.md 1.52 -- random(n) means an integer in [0, n), on both runtimes.
#
# `random` had two production points and only one of them was registered:
# src/runtime/runtime.c's builtin_random computed `rand() % max` but
# runtime_register_builtins never mentioned the name, while src/mod/io_mod.c
# registered its own copy that answered a bare `rand()` and ignored the
# argument.  On Windows that copy was the answer: random(10) returned 27606,
# random(0) returned the very same 27606, and the exit code was 0 both times.
#
# The io_mod copy is gone; the survivor is registered in
# runtime_register_builtins, which runs before register_core_modules
# (src/main.c:1096/1097).  There is now exactly one production point, so that
# ordering is no longer load-bearing.
#
# The whole line is asserted because the defect exits 0 (docs/SYNTAX.md 7.2
# M13).  Four of the five fields catch it and one does not, which is stated
# here rather than hidden: `big` is true on the pre-fix engine too, because a
# bare rand() is already smaller than 1000000.  Same line on both platforms, no
# per-platform branch: posix_random already had the bound and the `n > 0` gate,
# so the rule being consumed is not new, only newly shared.
#
# Registered last so no existing #N moves.
add_test(NAME random_bounded_contract_runtime
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "random-bounded-ok one=true zero=true neg=true ten=true big=true" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/random_bounded_contract_v06.im)
set_tests_properties(random_bounded_contract_runtime PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;types;regression"
)

# Pins "the array/dict pool refuses an index it does not own" (docs/AUDIT.md
# 1.54).  vm_pool_slot is the single door to the pool -- 71 call sites in src/
# go through it -- and eight of them test the answer for NULL.  The body had no
# bounds test at all, so it could never answer NULL: slot(-1) returned
# 0xffffffffffeefef0 on a fresh VM and a real heap address once arrays_big
# existed, slot(100000) returned 0x18e0a00, and only slot(4096) happened to be
# NULL (NULL + 0).  Every `if (!a)` downstream was dead code.
#
# A C probe rather than an .im script, and the reason is the point: a script
# cannot name a pool index, and the defect is in the C function, so this is the
# only level at which the contract is observable.  It links the engine objects
# directly, like vm_init_probe above.  It asserts the two ends of the inline
# pool still resolve as well, so a blanket `return NULL` cannot pass it, and it
# dereferences nothing -- the out-of-range answer is a pointer value, and on the
# pre-fix build that value is the evidence (probe prints `raw -1=...`).
#
# No PASS regex: the exit code is the verdict.
#
# Registered last so no existing #N moves.
add_executable(vm_pool_slot_probe src/vm/vm_pool_slot_probe.c)
target_link_libraries(vm_pool_slot_probe PRIVATE inimerse_engine)
if(WIN32)
  target_link_libraries(vm_pool_slot_probe PRIVATE m winhttp crypt32 gdi32 winmm msimg32
    windowscodecs ole32 ws2_32 comdlg32 shell32 shlwapi iphlpapi)
else()
  target_link_libraries(vm_pool_slot_probe PRIVATE m Threads::Threads ${CMAKE_DL_LIBS})
endif()
add_test(NAME vm_pool_slot_probe COMMAND vm_pool_slot_probe)

# Three cases that wire up evidence the docs already cited but that nothing ran.
#
# Registered after the contract pins above so that their documented #N -- cited in
# docs/AUDIT.md and docs/STATUS.md -- do not move.
#
# `docs/API.md` §2.1 had two `case`-coverage rows whose "证据（CTest）" column named
# vtest *files* -- vtest/lint_case_missing_default_v04.im and
# vtest/lint_case_exhaustive_v04.im -- and no CTest referenced either file, so the
# claim could only be checked by hand.  Both are registered here with the
# diagnostic each one is supposed to produce, and with a FAIL regex naming the
# *other* diagnostic: swapping them would be caught instead of silently accepted.
# The two fixtures are one line apart in what they exercise, so asserting only
# your own finding cannot tell "the diagnostic fired for the right reason" from
# "the diagnostic fired for every case".
#
# The names follow the fixture names, like the five hand-listed `lint_case_*`
# tests already registered: a fixture with no registration is a file whose output
# nothing compares, and nothing in the repository noticed the sixth and seventh
# were missing.  See docs/AUDIT.md §1.59.
#
# `tools/desugar_probe.sh` was the only executable evidence for the whole
# `--desugar` channel and the `say@target` rewrite, and nothing referenced it at
# all -- so it never ran.  It is now tools/desugar.test.py, which also runs on
# Windows where the shell probe could not.
if(INIMERSE_BUILD_ENGINE)
  # A `case` with no wildcard branch: the lint must say coverage cannot be proven.
  add_test(NAME lint_case_missing_default_runtime COMMAND inimerse --lint ${CMAKE_SOURCE_DIR}/vtest/lint_case_missing_default_v04.im)
  set_tests_properties(lint_case_missing_default_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;lint;case"
    PASS_REGULAR_EXPRESSION "case has no wildcard '_'/'else' branch"
    FAIL_REGULAR_EXPRESSION "case branch is unreachable")
  # A wildcard placed before another branch: the branch after it is unreachable.
  add_test(NAME lint_case_exhaustive_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "case branch is unreachable: wildcard '_'/'else' appears before this branch" --exit 1 -- $<TARGET_FILE:inimerse> --lint ${CMAKE_SOURCE_DIR}/vtest/lint_case_exhaustive_v04.im)
  set_tests_properties(lint_case_exhaustive_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;lint;case"

    FAIL_REGULAR_EXPRESSION "case has no wildcard")
  # `--desugar`: `say@target expr` -> `say_target("target", expr)`, plus the
  # negative control that the engine refuses the sugar without the desugarer.
  add_test(NAME desugar_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "desugar tests: ok" -- ${INIMERSE_TEST_PYTHON} ${CMAKE_SOURCE_DIR}/tools/desugar.test.py $<TARGET_FILE:inimerse> $<TARGET_FILE:frontend_probe>)
  set_tests_properties(desugar_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "language;desugar"
    ENVIRONMENT "PYTHONIOENCODING=utf-8"
)
  # `tools/migrate_report.py` is the fourth product that a doc row cited as
  # evidence while nothing ran it -- `docs/REQUIREMENTS_ANALYSIS.md` row 11 and
  # `docs/STATUS.md` §4 named it beside `bindgen_regression` /
  # `scan_tools_regression`, and neither of those touches the migration report.
  # The harness drives a real scan and asserts the header's counts against the
  # table body, so "0 adaptation points" printed over a full table is caught.
  add_test(NAME migrate_report_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "migrate_report tests: ok" -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/migrate_report.test.py)
  set_tests_properties(migrate_report_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "tools;migration"
    ENVIRONMENT "PYTHONIOENCODING=utf-8"
)

  # Every `vtest/*.im` fixture must be parseable.  Two of them were not:
  # `dir be Direction = "N"` is a parse error -- `be` takes `:` for its
  # initialiser (src/parser/parser.c:1383-1391) while `type X = ...` is a
  # different statement taking `=` (parse_type_stmt, src/parser/parser.c:1218-1227).
  # Nothing noticed, because both fixtures are consumed only by `--lint`, and the
  # lint path does not print the parse error at all: the CTest passed on the
  # warning text while the program the fixture describes had never been parsed.
  # The scan prints both numbers, so "0 of 0" cannot read as clean.
  # See docs/AUDIT.md §1.61.
  add_test(NAME fixture_parse_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "fixture_parse tests: ok" -- ${INIMERSE_TEST_PYTHON} ${CMAKE_SOURCE_DIR}/tools/fixture_parse.test.py $<TARGET_FILE:inimerse>)
  set_tests_properties(fixture_parse_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "tools;fixtures;parser"
    ENVIRONMENT "PYTHONIOENCODING=utf-8"
)

  # The `substr` clamp computed `start + len` in `int` (both runtimes).  With
  # `start` already clamped into [0, sl] and `len` near INT_MAX the sum overflowed
  # to a negative, the guard `start + len > sl` read false, and `len` stayed at
  # ~2^31: the engine malloc'd ~2 GB and memcpy'd that far past a string of length
  # `sl`.  A segmentation fault reachable from any script.
  #
  # The three lengths in the fixture straddle the exact boundary -- 5 + 2147483642
  # == INT_MAX and 5 + 2147483643 == INT_MAX + 1 -- so the assertion has teeth in
  # both directions: before the fix the process dies and the line is never printed;
  # a "fix" that clamps len to 0 instead prints `a= b= c=` and also fails.  The
  # one happy-path case that existed (start = 2, len = 5) could not tell the two
  # apart.  See docs/AUDIT.md §1.62.
  add_test(NAME substr_boundary_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "substr-boundary a=fghij b=fghij c=fghij" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/substr_boundary_v06.im)
  set_tests_properties(substr_boundary_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "language;strings;runtime"
)
  # count(A) is the canonical name for a collection's cardinality; size() is the
  # deprecated set-context spelling of it (2026-10 ruling, docs/TYPESET_V06.md
  # 7.8).  This pin separates the three distinct routes to nil -- a
  # non-collection (count(42)), a negative integer through size()'s own `if
  # (n < 0)` tail, and a collection the enumerator refuses (count(Z)) -- and
  # keeps the retained size() coercions (size(42) = 42, size(3.7) = 3) and the
  # arity trap where only the LAST argument of a builtin call is read
  # (size(5, 5, 5) is size(5)).  Values only, never exit codes.
  add_test(NAME count_builtin_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "count-ok bad=0 set=3,5,5,5 dict=2,2 str=5,5 arr=3,3 int=nil,42 float=nil,3 neg=nil,nil unenum=nil,nil arity=nil,5,9" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/count_builtin_v06.im)
  set_tests_properties(count_builtin_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;types;regression"

    FAIL_REGULAR_EXPRESSION "bad=[1-9]")
  # .range used to answer two different questions depending on how the object
  # was spelled: a bare identifier returned the set it was DECLARED with, any
  # other expression inferred a set from the value.  With `x: Byte = 42` and
  # `arr = [x]`, that made `x.range` say set(R interval) while `arr[0].range`
  # said set(Z interval) -- two answers about one value, chosen by the spelling.
  #
  # T2 makes .range syntax-independent (value inference only) and moves the
  # declaration question to a new member, .declared, which is nil when there is
  # no declaration.  The assertion here is that the two syntax paths AGREE; that
  # is the conclusion the change delivers and deliberately not its premise.  The
  # red control is therefore the tree, not the value: on the pre-T2 tree the
  # paths disagree and this test fails.  See docs/TYPESET_V06.md §3.8 (not
  # docs/SYNTAX.md: that section's line numbers are cited from other documents,
  # so the entry there is deliberately line-neutral and points here instead).
  add_test(NAME xrange_t2_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "xrange-ok bad=0" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/xrange_t2_v06.im)
  set_tests_properties(xrange_t2_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;types;regression"

    FAIL_REGULAR_EXPRESSION "bad=[1-9]")
  # A member access on something that is not a bare name had no lowering: the
  # EXPR_MEMBER case in src/compiler/compiler.c fell through to `return -1`, and
  # every caller used that -1 as a register number.  `say str(arr[0].b)` died
  # with SIGSEGV (RC=139) at the first *use* of the value, while a bare
  # `arr[0].b` was silently dropped.  The nil-safe form `a?.b` was implemented
  # all along, which is what makes this a missing lowering and not a design
  # question.  The fix reports it and exits 1, like the read-only property error.
  #
  # The assertion is the message, not a value: this file never runs.  The red
  # control is measured, not argued -- the same file on the pre-fix tree printed
  # nothing and exited 139, so the regex below could not match.  No WILL_FAIL:
  # with a PASS regex set CTest judges by the regex alone (see the `be` removal
  # block above).
  add_test(NAME member_on_nonname_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "'.bogus' on something that is not a name is not implemented" --exit 1 -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/member_on_nonname_v06.im)
  set_tests_properties(member_on_nonname_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "runtime;syntax;regression"

    FAIL_REGULAR_EXPRESSION "must not be reached")
endif()

# A host that is already an address literal must not reach the resolver.
#
# getaddrinfo() accepts "127.0.0.1" and returns it unchanged, but it gets there
# through the full resolver path, and that path is the slow one.  Measured on
# Windows (ucrt64): im_socket_init stayed at 1-4 ms while im_socket_listen took
# 0.9-3.7 s and a probe round (four resolutions) ranged from 151 ms to 8564 ms,
# which is how `socket_probe` started hitting the ctest 10 s ceiling.  Both
# resolve entry points -- resolve_addr (listen) and resolve_addr_timed (timed
# connect) -- now ask one helper first.
#
# The assertion counts getaddrinfo calls rather than milliseconds, because the
# two states return the same address and only differ in cost, and that cost is
# platform-specific: on Linux a literal resolves in microseconds either way, so
# a timing assertion would be blind on the platform that can run it and vacuous
# on the platform where the defect bites.  The count is exact on both.
#
# POSIX only, like the shim it uses: this pins the *mechanism*, and Windows
# still has no coverage for it.  See docs/AUDIT.md §1.63.
if(NOT WIN32 AND INIMERSE_BUILD_ENGINE)
  add_library(getaddrinfo_log_preload MODULE src/platform/getaddrinfo_log_preload.c)
  target_link_libraries(getaddrinfo_log_preload PRIVATE ${CMAKE_DL_LIBS})
  add_executable(literal_resolve_probe src/platform/socket.c src/platform/thread.c src/platform/literal_resolve_probe.c)
  target_link_libraries(literal_resolve_probe PRIVATE Threads::Threads)
  add_test(NAME literal_resolve_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "literal_resolve tests: ok" -- $<TARGET_FILE:literal_resolve_probe>)
  set_tests_properties(literal_resolve_runtime PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "platform;smoke"
    ENVIRONMENT "LD_PRELOAD=$<TARGET_FILE:getaddrinfo_log_preload>;GA_LOG=${CMAKE_BINARY_DIR}/literal-resolve.log"
)
endif()

# A `match` pattern longer than the translation buffer used to be silently cut,
# and the cut pattern is what ran: the tail carried the whole constraint, so
# `match` answered true for a pattern that cannot match -- an answer shaped
# exactly like the right one, with no diagnostic.
#
# Registered on BOTH platforms on purpose.  Only the POSIX copy had the fixed
# buffer (src/runtime/runtime_posix.c:131); src/runtime/runtime.c:986 never did,
# so the expression below is already correct on Windows.  A POSIX-only test
# would leave "Windows is the baseline" unpinned, and that is the whole reason
# this is a defect rather than a port.  Each length is paired: the impossible
# pattern must be false AND the possible one must be true, so that a non-fix
# which simply always answers false cannot pass.  Both halves are asserted --
# an expectation built by joining lines with "^" anchors to the end of the
# merged output and never matches, so they are separate list items instead.
# See docs/AUDIT.md 1.64.
add_test(NAME match_long_pattern_runtime
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "match-long 2030 impossible=false" -- $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/match_long_pattern_v06.im)
set_tests_properties(match_long_pattern_runtime PROPERTIES
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "language;strings;runtime"

  FAIL_REGULAR_EXPRESSION "match-long [0-9]+ possible=false")

# REGISTERED, NOT RESOLVED -- one root, two faces, one fix.
#
# Neither serializer detects a cycle, and narrowing the VM lock (4783ad8) is
# what made that visible.  `value_to_string` bounds its walk with `if (depth < 2)`
# (src/vm/vm.c:1249 for arrays, :1271 for dicts) -- a depth ceiling doing a cycle
# detector's job -- so `b = [[[1]]]` prints as `[[[]]]`.  `json_write`
# (src/mod/json_mod.c:100) has no such guard at all: its `depth` only decides who
# takes the lock, the recursion is unbounded, and so the same value through
# `json_serialize` prints in full while a cyclic one dies on the stack (rc=-11).
# The two faces are one root with two symptoms -- one serializer pretends to
# detect a cycle, the other does not pretend at all -- not two designs answering
# differently, and the fix is one thing: a "this same container is already on the
# stack" decision, not two.
#
# Both faces are live on the merged tree, and this reading is LATER than
# 4783ad8 / 823cf7c: their messages say nothing about any of it, because this
# reading is later than they are -- do not amend them with it (docs/AUDIT.md
# ### H4).  Measured against the engine built from 2239c16
# (.worktrees/unpatched-dl, the only copy of the "before" side): every case in
# the test hangs (rc=124, no output).  The truncation and the divergence are
# consequences of that change, not pre-existing differences.
#
# The test asserts *today's* behaviour on purpose: a registration that cannot go
# red is a comment.  When the cycle decision lands it must go red, and its header
# says why it was here and what the real fix is.  No PASS_REGULAR_EXPRESSION on
# purpose: the exit code is the judgement.
if(INIMERSE_PYTHON)
  add_test(NAME serializer_cycle_regression
           COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/serializer_cycle_regression.test.py
                   $<TARGET_FILE:inimerse>)
  set_tests_properties(serializer_cycle_regression PROPERTIES
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 180 LABELS "runtime;regression")
endif()

# v0.7 A1/A2/A4: the six bitwise builtins, callable on this platform.
add_test(NAME bitwise_builtins_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/bitwise_builtins_v07.im)
set_tests_properties(bitwise_builtins_runtime PROPERTIES
    PASS_REGULAR_EXPRESSION "bitwise-ok and=8 or=14 xor=6 not5=-6 notm5=4 not0=-1 shl=1024 shlmax=4611686018427387904 shr=-4 shrfar=-1 shlzero=0"
    LABELS "runtime;bitwise;v0.7")
# v0.7 A3's BOUNDARY.  Not A3 itself: A3 asks for 1001 decimal digits, and this
# engine cannot hold that number today (no arbitrary precision; docs/API.md:411,
# docs/HANDOFF_INFIVERSE.md section 2.8).  So the assertion is the boundary --
# `1 << 1000` must be REFUSED, with exit code 1 (a refusal, not a crash: a
# segfault is -11 and an abort is 134, and those are not this number).
# When the immediate+heap form lands this test goes RED, and that red is what
# says "now write A3 for real".
add_test(NAME bitwise_shift_boundary_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --exit 1 --shape "at ip=" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/bitwise_shift_boundary_v07.im)
set_tests_properties(bitwise_shift_boundary_runtime PROPERTIES LABELS "runtime;bitwise;v0.7")

# The error table's guard in the TREE (docs/ERROR_CODES_V06.md section 3.3):
# it sees "the table grew" -- somebody gave a domain a 17th member.  The other
# guard is a runtime one (im_enum_create), and it sees the opposite thing: a
# code built by hand on a path that runs.  Neither red condition covers the
# other, which is why both exist.  This one parses g_errors[] as source text,
# so a code assembled anywhere else in the engine is invisible to it -- stated
# here because it is the boundary of the reading, not because it is a defect.
if(INIMERSE_PYTHON)
  add_test(NAME error_domain_width_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_error_domains.py)
  set_tests_properties(error_domain_width_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "invariants")
endif()

# `inimerse errors` is the lookup route the user asked for ("另外需要速查整数码
# 的途径，或许 inimerse.exe 可以输出对应码、域"), docs/ERROR_CODES_V06.md
# section 4.  This pins that it stays a *view* of g_errors[] and does not
# become a second copy of it -- section 4.2 states that criterion as an
# assertion that can go red rather than as a promise, and the assertion here is
# two-sided on purpose: planting a table name in src/main.c makes question 1
# fail, and the reverse lookup is asked as its own question because it is a
# second code path over the same table and can be wrong while the listing is
# right.  What neither question can see is a copy assembled from the source at
# compile time; the derivation itself is proven by mutation (add a member to
# g_errors[], rebuild, and the output follows with no edit to main.c), which is
# a reading and not a gate -- stated because it is the boundary of the check.
if(INIMERSE_PYTHON)
  # The shape is a REGEX, so the script's own line cannot be quoted literally
  # here: `3 question(s) asked` as a pattern means `3 question` + a group + `s
  # asked`, which does not match the literal `(s)` the script prints.  This
  # clause is therefore chosen to carry no metacharacter at all.  (Measured:
  # with the literal form, the clause reported `0 of 1 matched` while the line
  # it was quoting sat in the output.)
  add_test(NAME errors_cli_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --exit 0 --shape "asked, 0 failed -- the CLI is a view of g_errors" -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_errors_cli.py $<TARGET_FILE:inimerse>)
  set_tests_properties(errors_cli_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "invariants")
endif()

# Unary minus on a bool.  `VAL_BOOL` answers 1 or 0 through the numeric
# readers, so -true is the INTEGER -1; L_NEG tested `v->type == VAL_INT` alone
# and fell to the double branch, which prints the same -1 and only separates
# above 2^53.  Both FAIL clauses are pre-fix values measured on a build with
# L_NEG reverted: `neg-add` is the double-path sum, and `-false=-0` is the same
# defect visible at magnitude zero (the `str()` form keeps negative zero while
# a bare `say -false` prints `0`).  The FAIL regex was checked both ways with
# grep -E (matches pre-fix, not post-fix).  See docs/AUDIT.md §1.83.
#
# This block sits at the end of the file on purpose.  `docs/` cites
# CMakeLists.txt by line and those numbers are anchored by the quoted text that
# must sit at the cited line, so inserting a registration anywhere above the
# highest cited line silently un-anchors every citation past it -- measured: a
# nine-line block next to `union_member_tag_runtime` took the unanchored
# reading from +11 to +21 against a ceiling of +12.  The highest line cited
# below that point is in another lane's document, so the honest move is to
# append here, after every citation, rather than to re-take those numbers.
if(INIMERSE_PYTHON)
add_test(NAME neg_bool_runtime COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "neg-ok -true=-1 -false=0 int-add=9007199254740994 neg-add=9007199254740992 bin-add=9007199254740992 -2.5=-2.5" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/neg_bool_v06.im)
set_tests_properties(neg_bool_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "vm;language;regression" FAIL_REGULAR_EXPRESSION "neg-add=9007199254740991|bin-add=9007199254740991|-false=-0")
endif()

# The second registration to sit here, for the reason the block above records.
# Measured for this one before choosing the placement: a single `add_test` line
# put beside the other probe registrations (after line 224) took the
# `check_line_refs` unanchored reading from +7 to +69 against a ceiling of +12
# -- 62 citations of CMakeLists.txt past that point lost the text that held
# them, and the line-refs stage went red.  Appending here moves no cited line.
# `websocket_probe` is POSIX-only, so this stays inside `if(NOT WIN32)`, and the
# label group is the one http_probe and hub_probe carry.
if(NOT WIN32)
add_test(NAME websocket_probe COMMAND websocket_probe)
set_tests_properties(websocket_probe PROPERTIES TIMEOUT 30 LABELS "platform;smoke;http" WORKING_DIRECTORY ${CMAKE_SOURCE_DIR})
endif()

# check_frozen_identity.py landed in dbb3428 with no CTest running its own test,
# so `orphan-fixtures` went red on main and stayed red -- "a harness that
# nothing invokes reports nothing, and cannot fail either".
#
# The harness is given no argument: it synthesises the product it needs, so no
# fixture is committed for it.  That is deliberate.  A committed fixture would
# be a hand-written constant standing in for the generator's output, and a hash
# stored beside the bytes it describes proves only that the two were written
# together.  The reading has to come from a product, not from a second copy of
# the answer.  Five cells: positive / forged / missing / delta / delta-slope,
# the last two re-deriving the byte-delta numbers quoted in the checker's
# docstring through tools/check_frozen_identity_delta.py.
#
# Appended at the end for the reason the block above records: a registration put
# beside the other python-test registrations (after line 272) added 10 lines in
# the middle of a file that docs/ cites 60+ times by number, and
# `check_line_refs` went from +12 to +62 unanchored against a ceiling of +12.
# A line appended here moves no cited line, so the pin keeps measuring the
# citations it was pinned against.
if(INIMERSE_PYTHON)
add_test(NAME frozen_identity_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_frozen_identity.test.py)
set_tests_properties(frozen_identity_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "tools;regression")
endif()

# check_frozen_identity.test.py asserts the pure input classifier in process, so
# it cannot fail when that classifier stops being CALLED -- a cell that calls the
# function is blind to a missing call, and the defect it was written for lived at
# the three call sites.  This second file drives the harness as a subprocess and
# reads its exit code and stdout, one level out.  Every case asserts its probe is
# on disk before running, because a probe set that vanishes reports the same
# thing as a probe set that passes.
if(INIMERSE_PYTHON)
add_test(NAME frozen_identity_cli_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_frozen_identity.cli.test.py)
set_tests_properties(frozen_identity_cli_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "tools;regression")
# check_release_tags' regression: the drift-that-is-not-drift cell (a record
# whose printed FORM grew while the pointer did not) plus the three NOs the
# checker must keep.  The cell is a THROWAWAY git repository, so it does not
# depend on this checkout's tags or object count -- which is the whole point,
# since the defect it pins only appears when this repository is big enough.
add_test(NAME release_tags_regression COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_release_tags.test.py)
set_tests_properties(release_tags_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;regression")
endif()

# --- the self-hosted interpreter, first rung -------------------------------
# Appended at the end of the file on purpose: docs/ cite CMakeLists.txt line
# numbers (the highest today is 1362), so a test added higher up renumbers every
# citation below it and the line-refs stage fills with unanchored numbers.
#
# selfhost/twofib15.im is the interpreter running fib(15).  Until 2026-10-25 it
# could not run at all, for two reasons found one after the other: selfhost/eval.im
# still called the pre-member-access `type(v)` (a keyword today, so the file did
# not parse), and once that was fixed the run died with SIGSEGV at ~1270 inner
# calls.  Cause: vm_array_new() realloc'd vm->arrays_big without rebasing the
# inline_buf self-pointers of the small arrays that live inside it -- a
# heap-use-after-free, found with an ASAN build.  fib(15) is 1973 inner calls, so
# this test is both the interpreter smoke test and the crash regression.
if(INIMERSE_PYTHON)
add_test(NAME selfhost_interpreter_runs COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "fib15=610" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/selfhost/twofib15.im)
set_tests_properties(selfhost_interpreter_runs PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "selfhost;regression")
# The same bug with the interpreter out of the way: 6000 small arrays push
# arrays_big through two growths, then the first 1024 slots -- now inside the
# moved block -- are read back.  Deliberately NOT labelled regression: measured
# against the pre-fix binary this printed the same `arrays=4950`, because glibc's
# release allocator had not reused or unmapped the freed block yet, so the stale
# read still returned the old bytes.  What fails without the fix is the
# interpreter test above; this one is a shape check that becomes a real detector
# under an ASAN build.
add_test(NAME vm_arrays_big_shape COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "arrays=4950" -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/selfhost/tests/_uaf_arrays.im)
set_tests_properties(vm_arrays_big_shape PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "vm;smoke")
# The self-hosted compiler against the C front-end, file by file.  Before the
# rebase fix below, five of these disagreed only in how far a relative path had
# been resolved: the C front-end changes into the script's directory, while a
# program compiled and run by compiler.im resolved against the compiler's
# directory, so `read_file("tests/prog1num.im")` read 15 bytes on one side and 0
# on the other.  30/33 agree today; the three skipped files are the two
# stage-DSL programs (no bytecode form to compare) and hw_test.im, which does a
# live HTTP GET and therefore differs between two runs of the *same* binary.
add_test(NAME selfhost_corpus_equivalent COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/dec_corpus_probe.py --bin $<TARGET_FILE:inimerse>)
set_tests_properties(selfhost_corpus_equivalent PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 600 LABELS "selfhost;regression")
# Stage 3's fixed point, in the form this tree can hold today: the compiler the
# engine runs and the compiler that compiler compiled must produce the same
# bytes (docs/streams/dec-p3-observe.md).  A compiled compiler running its own
# product twice is NOT in here, and the probe says why on its own output line
# instead of skipping: the product is dec-artifact v1 text and nothing in this
# tree loads that format, while the C artifact is INIMBC and the engine eats
# it.  Registered rather than left to a probe run by hand, for the reason the
# comment above selfhost_codegen_parity gives.
add_test(NAME selfhost_selfcompile_fixedpoint COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/dec_selfcompile_probe.py --bin $<TARGET_FILE:inimerse>)
set_tests_properties(selfhost_selfcompile_fixedpoint PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 900 LABELS "selfhost;regression")

# The other outlet: compiler.im writes INIMBC itself (--emit-inimbc) and the
# engine loads what it writes, so a second generation of the compiler exists as
# a program that runs rather than as text nothing can read.  The test is that
# the image reproduces itself: gen2 is produced by gen1, not by the source.
add_test(NAME selfhost_inimbc_outlet_fixedpoint COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/dec_inimbc_outlet_probe.py --bin $<TARGET_FILE:inimerse>)
set_tests_properties(selfhost_inimbc_outlet_fixedpoint PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 900 LABELS "selfhost;regression")

# The other half: artifacts can be identical while the programs they carry are
# not, because the bootstrap's image used to drop "stop all" and to keep string
# escapes undecoded.  This test runs each program three ways -- the engine on the
# source, the C image, the bootstrap image -- and compares rc, stdout bytes and
# stderr bytes.  Registered because a comparison that only a hand-run probe keeps
# alive is the fixture a later change quietly outgrows (see selfhost_codegen_parity).
add_test(NAME selfhost_mirror_behavior COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/dec_mirror_behavior_probe.py --bin $<TARGET_FILE:inimerse>)
set_tests_properties(selfhost_mirror_behavior PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 900 LABELS "selfhost;regression")
# The other half of the INIMBC cycle: what the writer emits is what the engine
# reads back.  The expectations are the prover's pinned reading (tree 319fd35,
# docs/streams/dec-formal-bounds-t4.md), not a number this file invents; on tree
# d288dec they still read written=317 consumed=317 delta=0 trailer=92 file=417
# fields_differing=0.  A missing engine or instrument is exit 2 with "not
# registered: nothing was checked", never a silent pass.
add_test(NAME selfhost_inimbc_writer_half COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_inimbc_writer_half.py --bin $<TARGET_FILE:inimerse>)
set_tests_properties(selfhost_inimbc_writer_half PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 900 LABELS "selfhost;regression")

# Two writes past the end of a thread's register window that a bytecode file
# alone can arrange, both of which the model in docs/streams/dec-formal-bounds.md
# names as independent: a call whose frame does not fit (the guard covered only
# the first 8 registers of a 1024-register frame, so a base one frame short of
# the window let the parameter loop run off the array) and a func_argc the
# artifact can set to any int32, which the parameter loop then trusts.
# The witnesses are built at run time -- the engine compiles a deep call chain,
# and the test patches exactly that call's argc field in the image -- so what is
# asserted is behaviour (the call must be refused; the process must survive),
# not the layout of a Value array.  No z3: the gate has none, and a test that
# skips where it cannot reach the solver would verify nothing.
add_test(NAME vm_frame_bounds COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/vm_frame_bounds.test.py --bin $<TARGET_FILE:inimerse>)
set_tests_properties(vm_frame_bounds PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "compiler;regression")

# Silent truncation, witnessed from the outside: every identifier the compiler
# copies passes through a 256-byte buffer, so a 256-byte name loses its last
# byte.  Two globals that differ only in that byte collapse into one, the engine
# answers rc=0, and the program prints a value it never assigned.  The case set
# pins the boundary (255 bytes allowed, 256 refused) and touches every copy
# site -- function name, thread name, global store, global load, identifier
# expression, assignment target -- because a test that only assigns would pass
# while five sites still truncated.
add_test(NAME identifier_length COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/identifier_truncation.test.py --bin $<TARGET_FILE:inimerse>)
set_tests_properties(identifier_length PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "compiler;regression")
# The prover's five pins, checked against the instrument itself instead of
# against a promise: gen_bounds_proof.py --self-check-pins runs five cases
# (clean / line-shift / char / truncate / unpinned), and each one asserts what
# the instrument reports about a script it has just modified.  A wrapper, not a
# direct registration, because python3 or git missing must say so and exit 2 --
# not registered: nothing was checked -- rather than let ctest read a skip as a
# pass.  The expected summary is written down with the tree it was read on.
add_test(NAME selfhost_z3bounds_pin_selfcheck COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/z3bounds_selfcheck_pins.py)
set_tests_properties(selfhost_z3bounds_pin_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "selfhost;regression")
# The extent of the reading, made a measurement instead of a sentence: a
# citation written outside docs/ must leave every number alone, and one written
# inside must move one, or swept= is decoration.  Both directions run in a
# throwaway worktree at HEAD, so the tree under test is never modified.  No
# engine needed -- this is about which files the checker reads.
add_test(NAME checker_scope COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/checker_scope.test.py)
set_tests_properties(checker_scope PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "selfhost;regression")
# The deletion blind spot: every ceiling in this repository bounds growth, so a
# section that is removed -- and every reference it carried -- sits below all of
# them and is invisible.  tools/check_docs_headings.py counts level-2 headings
# under docs/ against tools/docs_headings.pin.json (per file, pinned with the
# tree it was read on); removed > 0 is red, added > 0 is only printed.  The
# controls below run in a throwaway worktree at HEAD: section deleted -> red and
# named, whole document deleted -> removed equals that file pinned count, new
# section -> still green.
add_test(NAME docs_headings COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/docs_headings.test.py)
set_tests_properties(docs_headings PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 1200 LABELS "selfhost;regression")
# The second deletion blind spot: a citation written as a bare number can be
# removed without moving the pinned explicit delta (that pin holds the prefix
# form) and without raising a ceiling.  tools/check_line_refs.py counts every
# cited address against tools/citations.pin.json and reddens when one is gone,
# unless tools/citations.exempt.json names that citation and says why -- a
# receipt, not a blanket allowance.  The controls run in a throwaway worktree at
# HEAD: one explicit citation removed -> red, one bare number removed -> red and
# named, the same removal excused by a receipt -> green, allowed larger than the
# removals -> red.
add_test(NAME citations COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/citations.test.py)
set_tests_properties(citations PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "selfhost;regression")
# A hold is evidence only when the report can name what held the number.  The
# control builds a reference held only by free text on its line, moves that
# text three lines, and -- in the third case -- mutates the tool to attribute
# holds by the first span it sees, the implementation that would let the
# second case pass.
add_test(NAME holds COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/holds.test.py)
set_tests_properties(holds PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "selfhost;regression")
# The gate stamps the tree it measures, so a run cannot be attributed to the
# wrong commit.  It also stamps the moment, in UTC with a Z, so a reader holding
# an accident window can tell whether a reading came before or after it without
# leaving the log.  The moment decides nothing: start vs end is still the sha.
# Controls: both stamps carry a moment and it advances, a shifted local time zone
# does not reach the stamp, a regex written before at= existed still matches as a
# prefix, and stripping at= reddens the stamp cases while the compatibility case
# stays green.
add_test(NAME gate_attribution COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gate_attribution.test.py)
set_tests_properties(gate_attribution PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "selfhost;regression")

endif()

# Appended at the end of the file on purpose: docs/ cite CMakeLists.txt lines
# above this point, so adding registrations in the middle would move twenty
# cited line numbers and turn anchored references into unanchored ones (the
# same trap as editing a pinned C file; see the gate's unanchored ceiling).

# P0 of docs/IR_DESIGN.md: one table of register opcodes (tools/ir_spec.py),
# with every claim in it measured against this tree instead of remembered.  It
# needs no built artifact and no node -- it reads src/compiler/bytecode.h and
# src/vm/vm.c -- so it is registered outside the node block.  Today it asserts
# that all 68 opcodes (codes 0..68 with 29 retired) have an operand shape, that
# the interpreter still dispatches all 67, and that the disassembler names all
# 67 and each prints its own name; a gap may shrink but may not grow.
# PASS_REGULAR_EXPRESSION takes precedence over the process exit code
# (cmake --help-property PASS_REGULAR_EXPRESSION: "The process exit code is
# ignored"), so where a registration runs tools/gated_run.py -- which asks the
# exit code, the shape, and whether its own report can satisfy the shape -- a
# regex beside it cannot add a judgement; it can only replace gated_run's.  Two
# registrations did exactly that and are repaired in this commit:
# aot_native_regression and aot_cover_regression.  In both, the line the regex
# matches is printed unconditionally, before the failure branch returns 1, and
# gated_run echoes the child's output into its report, so the regex matched even
# when gated_run had just printed FAIL on the exit code.  Measured before the
# property came off: a pin bent on purpose (covered=31 against a list of 30) left
# aot_cover_regression reporting Passed while the tool exited 1, and a stub that
# printed "aot_native.test: 1 cases (0 equivalence, ...), 1 failures" and exited
# 1 left aot_native_regression reporting Passed.
#
# The three other registrations that carry both were checked and are left alone:
# tools/mod_semantics.test.py, tools/logic_semantics.test.py and
# tools/three_way_parity.test.py all raise SystemExit on failure, and
# tools/ir_spec.test.py (this one) returns 1 from every failure branch, so none
# of them prints its ok line on a failing run and the property is inert.  Their
# safety rests on the order of two statements, which is why the rule is written
# here once: the property may not sit next to gated_run, and a registration that
# moves its ok line above its failure branch would be the third instance.
add_test(NAME ir_spec_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "ir spec: ok \\(68 opcodes" -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/ir_spec.test.py)
set_tests_properties(ir_spec_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "compiler;regression" PASS_REGULAR_EXPRESSION "ir spec: ok \\(68 opcodes")
# Registered here, after every line docs/ cites by number, for the same reason as
# the line above: an insertion in the middle moves the citations that hold on this
# file and turns them into unanchored references.  The census itself lives at the
# end of src/vm/vm.c for the same reason.
add_test(NAME op_hot_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/op_hot.test.py)
set_tests_properties(op_hot_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "vm;regression" PASS_REGULAR_EXPRESSION "op_hot: cases=10 red=0")

# One program, three backends (tools/three_way_parity.test.py): the interpreter,
# the AOT backend and the wasm backend must agree on (exit status, last line of
# stdout), and a refusal counts as an outcome.  The AOT numeric subset and the
# wasm MVP subset refuse what the interpreter runs; those cases are a PIN in
# KNOWN_DIVERGENT, not an excuse -- a case that stops diverging turns red and
# asks for its entry to be deleted, so the refusal surface may only shrink.
# Registered at the end of this file for the same reason as the two tests above:
# an insertion in the middle moves the lines docs/ cites and turns anchored
# references into unanchored ones.  Guarded by INIMERSE_NODE because the wasm
# backend is the third opinion; outside the guard, set_tests_properties names a
# test that does not exist and the whole configure step fails.
if(INIMERSE_NODE)
  add_test(NAME three_way_parity_regression
           COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "three way parity: ok \\(35 cases" -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/three_way_parity.test.py
                   $<TARGET_FILE:inimerse> $<TARGET_FILE:aot-native>
                   --node ${INIMERSE_NODE} --jobs 4)
  set_tests_properties(three_way_parity_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "runtime;compiler;wasm;regression" PASS_REGULAR_EXPRESSION "three way parity: ok \\(35 cases")
endif()

# P1 relabel-only gate (tools/mir_roundtrip.test.py): take every compiled program's
# bytecode, turn it into an IrModule (src/compiler/mir.c) and turn it back, and
# require the bytes to match -- same order, same opcodes, same numbers.  "differ=0"
# is the whole claim of P1: the MIR layer may relabel, it may not decide anything.
# The three abuse controls (renumber an op, renumber a dst, swap two operands) each
# have to go red, and the corpus itself is a declared list: a program that vanishes
# names itself instead of shrinking the run.  Registered at the end of this file for
# the same reason as the tests above (an insertion in the middle moves the lines
# docs/ cites).  Not guarded by INIMERSE_NODE: the MIR path compiles the corpus with
# the interpreter only, and the harness is built with the host gcc from mir.c.
add_test(NAME mir_roundtrip_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/mir_roundtrip.test.py)
set_tests_properties(mir_roundtrip_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "compiler;regression" PASS_REGULAR_EXPRESSION "MIR-VERDICT\\|PASS")

# Registered at the end of the file on purpose: docs/ cite CMakeLists.txt:NNN by
# line number, and an insertion in the middle moves every one of them.
# The wiring harness builds its own baseline (commit fdb55bb) into
# build/p1-baseline on first run, so this needs no second checkout and no
# env var; a failed baseline build is a red cell that names the step.
add_test(NAME mir_wired_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/mir_wired.test.py $<TARGET_FILE:inimerse>)
set_tests_properties(mir_wired_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 1800 LABELS "compiler;regression" PASS_REGULAR_EXPRESSION "mir_wired: cases=4 red=0")

# The interpreter now answers every fetch twice: once through the switch that
# dispatched it and once through the opcode table.  This test measures the two
# against each other on the whole corpus, and asserts the cells that would make
# agreement meaningless (silent when not asked, zero means off, only what ran is
# counted, a broken input prints no rows).  It lives at the end of the file for
# the same reason as the registrations above it: docs/ cites CMakeLists.txt by
# line number, and an insertion in the middle would unanchor them.
add_test(NAME ir_table_same_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/ir_table_same.test.py)
set_tests_properties(ir_table_same_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 600 LABELS "vm;regression" PASS_REGULAR_EXPRESSION "ir_table_same: cases=10 red=0")

# Measured, not asserted: the native path is judged by running the programs the
# translator accepts and comparing stdout with the interpreter's.  The numbers
# are pinned to a tree and the pin is recomputed on demand, so a stale pin is a
# red cell rather than a quote someone has to remember was old.  --check-pin is
# what makes the pin a reading instead of a constant: the run has already paid
# for the measurement, so the comparison costs a file read, and gated_run's
# --exit 0 is what makes a bent pin red (see the note above ir_spec_regression
# for why no PASS_REGULAR_EXPRESSION may sit here -- with one, the tool exited 1
# on a bent pin and CTest still reported Passed).
add_test(NAME aot_cover_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "aot_cover: cases=86 accepted" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_cover.test.py --build ${CMAKE_BINARY_DIR} --check-pin)
set_tests_properties(aot_cover_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 3600 LABELS "aot;regression")

# The refusal histogram IR-AOT-COVER prints is decoded from the translator's own
# stderr, and a decoder is exactly the kind of code that keeps printing confident
# names after the header it reads has changed shape.  Its self-check replays the
# decoder over messages the translator really emits, over a kind number outside
# the header's range, over a line it has never seen, and over the completeness
# assertion with a bucket deliberately missing -- reading no build output and no
# corpus, so a bent decoder is red in the cheapest test in this file.  Registered
# the same way as aot_cover_regression above, and for the same reason: no
# PASS_REGULAR_EXPRESSION, because the report a matcher would be pointed at
# carries the program's own output.
add_test(NAME aot_cover_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "aot_cover self-check: ok \\(26 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_cover.test.py --self-check)
set_tests_properties(aot_cover_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "aot;regression")
# What the MIR can represent is a property of mir.h/mir.c, so it is measured
# rather than remembered: the field probe asks the compiler (offsetof either
# compiles or it does not) and the copy probe RUNS the regeneration with a
# planted value in each container table.  Four states fall out -- field, alias,
# dropped, absent -- and `dropped` is the one this file exists for: a table the
# container has, the IR does not, and the regeneration never copies, which the
# roundtrip cannot see because those tables are memory-only and never encoded.
# Registered like its neighbours: gated_run, no PASS_REGULAR_EXPRESSION.
# The copy-race classification.  §10.333 added a handler that tolerates a file
# vanishing during `copytree` (check_empty_suites writes a dot-prefixed copy in
# tools/ while mir_access_probe copies the tree), and its honest bound said the
# vanished files were only COUNTED -- if the one that vanished was a `.c` the
# sweep wanted, the copy is short a compile unit and the scan still goes green.
# Measured 2026-12-07 (§10.334): the classification is now a function with five
# controls, because the race itself is not schedulable.
# What is in build/ that no declaration accounts for?  build/ is gitignored and
# every test writes into it; §10.337's 110-file leak was found by reading the
# directory, because no checker asked.  Four rules read from the tree:
# add_executable, the fixed CMake file set, file(MAKE_DIRECTORY), and an
# exemption table where each name carries a reason.
add_test(NAME build_orphans_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_build_orphans: [0-9]+ top-level entr\\(y/ies\\); [0-9]+ declared target\\(s\\), [0-9]+ cmake-configured, [0-9]+ cmake-MAKE_DIRECTORY, [0-9]+ exempt, 0 ORPHAN; [0-9]+ file\\(s\\) below the top level, 0 of them under an ORPHAN; 3 watched growth director\\(y/ies\\); 0 over their bound; 1 enum-bounded director\\(y/ies\\); 0 with an unlisted child; 1 environment-derived name director\\(y/ies\\); 0 whose producer could not be read; 2 artifact\\(s\\) compared against CMake's OWN dependency graph. 0 stale; the dependency graph is fresh" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_build_orphans.py --build ${CMAKE_BINARY_DIR})
set_tests_properties(build_orphans_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;regression;hygiene")
add_test(NAME build_orphans_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "BUILD-ORPHAN-SELFTEST-VERDICT\\|cases=32\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_build_orphans.py --self-test)
set_tests_properties(build_orphans_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;regression;hygiene")
add_test(NAME mir_access_selftest
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "MIR-ACCESS-SELFTEST-VERDICT\\|cases=7\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/mir_access_probe.py --self-test)
set_tests_properties(mir_access_selftest PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "ir;regression")
add_test(NAME mir_express_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "mir_express self-check: ok \\(39 checks\\)" --shape "mir_express: items=[0-9]+ dropped=[0-9]+" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/mir_express.test.py --gate)
set_tests_properties(mir_express_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 5400 LABELS "ir;regression")
# The guard against shared temporary paths has a self-test, because a widened
# pattern is a pattern that may have widened into uselessness: on 2026-10-31
# the first widening of tools/check_shared_tmp.py reported "ok" on a fixture
# holding all four bad spellings, and the only way that was visible was that
# somebody measured it.  The self-test is the cheapest place to keep measuring
# it -- it runs the detector over fourteen one-line fixtures and prints, for
# each, how many findings it wanted and how many it got.  The scan itself is
# the gate's 18th stage (shared-tmp), which reads the tool's verdict WORD
# rather than its exit status; this test is the OTHER half -- the one that
# says the detector still detects.  Registered like its neighbours: gated_run,
# no PASS_REGULAR_EXPRESSION, because the report a matcher would be pointed at
# carries the program's own output.
add_test(NAME shared_tmp_selftest_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "SHARED-TMP-SELFTEST-VERDICT\\|cases=17\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_shared_tmp.py --self-test)
set_tests_properties(shared_tmp_selftest_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;regression")

# A dotfile under tools/ that git tracks is not a tool (docs/STATUS.md §10.322).
# On 2026-11-28 a commit swept 33 of them in and nothing noticed for eight days:
# the tree's own convention says a dot-prefixed name there is not content
# (check_empty_suites excludes them, run_copy depends on them being invisible to
# a *.py glob), so a rule said "not content" while git tracked them.  The shape
# is `e2d3539d`, and the self-check reads that commit as its known tree -- a
# classifier tested on hand-written paths could not tell a reader that stopped
# reading from a tree with nothing dotted in it.
add_test(NAME tracked_dotfiles_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_tracked_dotfiles: [0-9]+ tracked path\\(s\\) in the tree; 0 dotted without an exemption" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_tracked_dotfiles.py)
set_tests_properties(tracked_dotfiles_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;regression;hygiene")
# The near-duplicate census.  Two rounds measured this by hand with two
# different criteria and each had a flaw that hid exactly one pair (§10.327):
# a byte-size filter that could only miss, and a line gate applied to the
# DE-DUPLICATED line set so a 20-line file with 16 distinct lines fell out.
# The reading is reported, not failed on: the three classes in HYGIENE.md
# (mirrors, pre-removal snapshots, deliberate sibling benchmarks) are all
# legitimate, so this is a census, not a judgement.
# A path a reader cannot follow.  Measured 2026-12-06 (§10.330): 48 of 1216
# tracked files name `.worktrees/<name>` and every one of those directories is
# gone -- no checker read them, because check_doc_paths.py scans only backticked
# docs/… references and check_links.py only relative links.  The 48 split into
# records (a transcript or a stream work-order recording where work happened,
# which must keep its path) and anything else; after reading all ten remaining
# hits by hand, the "anything else" set was EMPTY.  So the reading is pinned at
# the number it actually measures, and the zero it reports is a zero with its
# population and its exemption table attached, not a bare green.
add_test(NAME dead_worktree_refs_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_dead_worktree_refs: [0-9]+ tracked file\\(s\\) that could cite a worktree; 0 cite one that is gone" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_dead_worktree_refs.py)
set_tests_properties(dead_worktree_refs_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression;hygiene")
add_test(NAME dead_worktree_refs_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "DEAD-WT-SELFTEST-VERDICT\\|cases=6\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_dead_worktree_refs.py --self-test)
set_tests_properties(dead_worktree_refs_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression;hygiene")
add_test(NAME near_duplicates_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_near_duplicates: [0-9]+ tracked source file\\(s\\); 17 pair\\(s\\) at or above 80% shared distinct lines with >= 20 total lines; 11 containment pair\\(s\\) the similarity reading cannot see; 11 record pair\\(s\\); 11 quote their source byte-for-byte" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_near_duplicates.py)
set_tests_properties(near_duplicates_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "tools;regression;hygiene")
add_test(NAME near_duplicates_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "NEAR-DUP-SELFTEST-VERDICT\\|cases=10\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_near_duplicates.py --self-test)
set_tests_properties(near_duplicates_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;regression;hygiene")
add_test(NAME tracked_dotfiles_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "TRACKED-DOTFILE-SELFTEST-VERDICT\\|cases=8\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_tracked_dotfiles.py --self-test)
set_tests_properties(tracked_dotfiles_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;regression;hygiene")


# The second front end: C generated from the MIR (src/compiler/mir.h) instead of
# from the AST.  Its corpus is aot_native's own equivalence list, so "accepted"
# means the first front end already took the program; every file the second one
# writes must carry a conserving equation (emitted + not-yet == insns), every byte
# difference between the two generated files must fall inside a closed reason set,
# and one operand is perturbed through mir_perturb() to prove the generated C reads
# its operands at all -- a generator that ignores them passes everything else.
add_test(NAME aot_mir_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir.test.py --build ${CMAKE_BINARY_DIR} --tool $<TARGET_FILE:aot-mir>)
set_tests_properties(aot_mir_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 14400 LABELS "compiler;aot;regression" PASS_REGULAR_EXPRESSION "IR-MIR-VERDICT\\|PASS")

# Coverage of the second front end, with the first front end's denominator: the
# corpus is aot_native's own equivalence list, the denominator is READ from
# tools/aot_cover.pin.json (never copied, and the two pins are never added), and
# the reading carries coverage-claim=none plus the lowering's emittable set, so it
# cannot be read as a claim about programs the corpus does not contain.  It also
# proves its own prelude exclusion: the same program is run in a cwd with and
# without params.params and the delta must be exactly the prelude's opcodes.
add_test(NAME aot_mir_cover_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir_cover.test.py --build ${CMAKE_BINARY_DIR} --check-pin)
set_tests_properties(aot_mir_cover_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 14400 LABELS "aot;compiler;regression" PASS_REGULAR_EXPRESSION "IR-AOT-MIR-VERDICT\\|PASS")
# The MIR->wasm coverage reading.  It was written, run by hand, quoted in commit
# messages, and never registered -- so "189/189 green" said nothing about it, and
# the peg that checks the reading's own wiring only ran under --self-check.  The
# census walks every .im in the tree through aot-mir in both include layouts, so
# it needs the build directory and a long timeout; the verdict it must print is
# the same PASS the hand runs showed.
add_test(NAME wasm_mir_cover_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/wasm_mir_cover.test.py --build ${CMAKE_BINARY_DIR})
set_tests_properties(wasm_mir_cover_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 900 LABELS "aot;wasm;regression" PASS_REGULAR_EXPRESSION "IR-WASM-MIR-VERDICT\\|PASS")
# Its self-check, including the cells that pin the reading's own call site.
add_test(NAME wasm_mir_cover_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "wasm_mir self-check: ok \\(86 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/wasm_mir_cover.test.py --self-check)
set_tests_properties(wasm_mir_cover_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "aot;regression")

# The ratchet's floor had a self-check only a human could run.  The gate's
# line-refs stage calls the checker WITHOUT --self-check (tools/gate.sh:599), so
# as long as the tree's delta stayed under the ceiling, raising the ceiling was
# invisible to "20/20 stages ran" -- measured: with
# EXP_LINE_REFS_UNANCHORED_DELTA_MAX forced back to 1, the plain run is rc=0 and
# this test is rc=1, failing on the cell "the unanchored ceiling is the ratchet's
# floor, 0: want 0 got 1".  The checker's own sentence ("raising the number
# silently now fails here first") was true of the file and false of the gate
# until this registration existed.
add_test(NAME line_refs_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_line_refs self-check: ok \\(6 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_line_refs.py --self-check)
set_tests_properties(line_refs_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# The rule docs/STATUS.md 10.289 adopted and did not enforce: a count that moves
# when the text describing it is edited must not be written down as a number.
# Two of check_line_refs.py's counts are like that, measured rather than chosen
# (append one line quoting an epoch and exactly those two move).  The self-check
# is registered beside the run because a checker that has only ever been
# observed green is one nobody has seen work -- the defect 10.287 recorded.
add_test(NAME self_referential_counts_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_self_referential_counts.py)
set_tests_properties(self_referential_counts_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")
add_test(NAME self_referential_counts_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_self_referential_counts --self-test: ok \\(19 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_self_referential_counts.py --self-test)
set_tests_properties(self_referential_counts_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")
# The exemptions in that checker are holes by design.  A mutation audit of the
# six sites found two with no case -- and deleting either changed nothing on the
# tree either, so they were exemptions with neither a case nor a user.  The
# audit is a tool so a future widening cannot be invisible, and it asserts the
# number of exemption sites, because an audit only knows the mutations it lists.
add_test(NAME self_ref_mutation_audit_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/self_ref_mutation_audit.py --report)
set_tests_properties(self_ref_mutation_audit_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# The audit itself had no self-test while its sibling did -- measured
# 2026-11-29 comparing the two.  An audit observed only as "all caught" cannot be
# told apart from one that never looks.
add_test(NAME self_ref_mutation_audit_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "self_ref_mutation_audit --self-test: ok \\(2 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/self_ref_mutation_audit.py --self-test)
set_tests_properties(self_ref_mutation_audit_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# The boundary `gated_run` states: a shape asks whether the process said the
# required words and exited as required, and NOT whether those words were
# earned.  This audit is the instrument that can ask the second question, over
# the five tools whose self-test count was computed in 10.289.
add_test(NAME self_test_verdict_audit_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/self_test_verdict_audit.py --report)
set_tests_properties(self_test_verdict_audit_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 600 LABELS "docs;regression")
add_test(NAME self_test_verdict_audit_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "self_test_verdict_audit --self-test: ok \\(7 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/self_test_verdict_audit.py --self-test)
set_tests_properties(self_test_verdict_audit_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# A shape that pins a count with a range pins nothing about how many there
# are.  Measured 2026-11-30: deleting one case from check_doc_examples (4 -> 3)
# left its test green.  Every count-pinning shape now names its number, or
# says why the number is a reading of a run rather than of the source.
add_test(NAME shape_counts_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_shape_counts.py --report)
set_tests_properties(shape_counts_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME shape_counts_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_shape_counts --self-test: ok \\(15 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_shape_counts.py --self-test)
set_tests_properties(shape_counts_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# Four tools carry a --self-test that no CTest runs.  Two are fixtures whose
# MEASUREMENT path is deliberately excluded (ref_substitute_guard is "on demand,
# not in the gate" by docs/README.md) -- but a self-test nobody runs is one
# nobody has seen work, whatever its subject's status.  The self-tests are
# registered; the measurement paths are not.
add_test(NAME md_fences_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "NEGCTL\\|case=[a-z-]+\\|expected=[0-9]/[0-9]/[0-9]\\|got=[0-9]/[0-9]/[0-9]\\|verdict=PASS" --shape "NEGCTL-DIRECTION\\|clean must read 0/0/0; each of the other four must move exactly one counter\\|cases=5" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_md_fences.py --self-test)
set_tests_properties(md_fences_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME ref_substitute_guard_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "all 4 red\\(s\\) over 3 declaring control\\(s\\) carry the reason their control declares" --shape "ref_substitute_guard: self-test ok \\(13 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/ref_substitute_guard.py --self-test)
set_tests_properties(ref_substitute_guard_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# Its MEASUREMENT path exits 1 on this tree (it reports every historical
# `ctest = N` that disagrees with the tree, and most of them are records of runs
# that were correct then).  Its self-test is the part that can be pinned, and it
# was registered nowhere.
add_test(NAME static_counts_census_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "static_counts_census: self-test ok \\(12 checks\\) -- the two agreeing sites are counted" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/static_counts_census.py --self-test)
set_tests_properties(static_counts_census_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# Its measurement path is red on this tree on purpose (docs/STATUS.md 10.249:
# the checker exists because the refusal cannot tell skipping from entering, and
# it has no green to attach).  The self-test inside it is a separate thing.
add_test(NAME try_region_enters_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_try_region_enters: self-test OK \\(4 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_try_region_enters.py --self-test)
set_tests_properties(try_region_enters_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# A self-test that runs no cases reports success by arithmetic.  Measured
# 2026-11-28: six checkers had that shape, two of them while already printing a
# case count -- so this looks at the exit code, not the output.
add_test(NAME empty_suites_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_empty_suites.py --report)
# 300 s measured at 2m30 s solo; this suite runs every other tool's self-check
# TWICE, so under ctest -j it competes with the whole rest (§10.327).  The
# timeout is the harness's patience, not the criterion: raising it changes no
# verdict, while a flake here trains readers to re-run the gate.
set_tests_properties(empty_suites_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 1200 LABELS "docs;regression")
add_test(NAME empty_suites_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_empty_suites --self-test: ok \\(11 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_empty_suites.py --self-test)
set_tests_properties(empty_suites_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# Three commit subjects in a row named a section that was never added, and one
# of those numbers reached the text, where a reader following it finds nothing.
# Headings are read from EVERY tracked markdown file: a `docs/`-only glob
# missed 42 of 43 supposedly dangling references because the headings live in
# docs/streams/.
add_test(NAME section_refs_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_section_refs.py --report)
set_tests_properties(section_refs_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME section_refs_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_section_refs --self-test: ok \\(6 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_section_refs.py --self-test)
set_tests_properties(section_refs_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# docs/STATUS.md §2 is headed 实测值 and gives a command beside most rows.
# Nothing read those values back.  Measured 2026-11-29: four of four checked
# rows were stale (114/51/48/98 against 118/53/49/218).  A command written next
# to a number is not a reader of it.
add_test(NAME baseline_counts_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_baseline_counts.py --report)
set_tests_properties(baseline_counts_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 600 LABELS "docs;regression")
add_test(NAME baseline_counts_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_baseline_counts --self-test: ok \\(5 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_baseline_counts.py --self-test)
set_tests_properties(baseline_counts_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# docs/BOARD.md §14 states that a gate reading must be reported with the
# GATE|start|head=<sha> line, because two `19/19 stages ran` lines cannot be
# told apart from behind.  Nothing read that rule: measured 2026-11-29, two
# delivery rows print ctest counts with no tree at all.
add_test(NAME gate_readings_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_gate_readings.py --report)
set_tests_properties(gate_readings_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME gate_readings_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_gate_readings --self-test: ok \\(8 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_gate_readings.py --self-test)
set_tests_properties(gate_readings_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# The checker has four rules, each added because it disagreed with a manual
# read.  A rule a future edit can delete is one whose case should be watchable:
# measured 2026-11-29, deleting the section-level anchor or the indented-block
# rule left the self-test green, and only a hand-run audit found it.
add_test(NAME gate_readings_mutation_audit_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gate_readings_mutation_audit.py --report)
set_tests_properties(gate_readings_mutation_audit_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME gate_readings_mutation_audit_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "gate_readings_mutation_audit --self-test: ok \\(2 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gate_readings_mutation_audit.py --self-test)
set_tests_properties(gate_readings_mutation_audit_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# A reading that says "measured on <sha>" must name a commit this repo has:
# measured 2026-11-29, 105 such references in tools/*.py and one named a tree no
# ref resolves (`3f5858c`), while its sibling sha in the same comment did
# resolve -- a wrong token, not a convention, and nothing noticed it.
add_test(NAME measured_refs_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_measured_refs.py --report)
set_tests_properties(measured_refs_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME measured_refs_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_measured_refs --self-test: ok \\(2 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_measured_refs.py --self-test)
set_tests_properties(measured_refs_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# The ledger arithmetic and the two parsers, on inputs whose answer is known --
# including the ones the ledger has to reject.  No build output, no corpus.
add_test(NAME aot_mir_cover_selfcheck_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "aot_mir_cover self-check: ok \\(38 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir_cover.test.py --self-check)
set_tests_properties(aot_mir_cover_selfcheck_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "aot;regression")

# ---------------------------------------------------------------------------
# aot-mir: the same lower-to-C, driven by the MIR instead of the AST.  Same
# engine library, own main(), and the same value-runtime text (shared verbatim
# through aot_native_preamble(), not copied).  The two routes must agree byte for
# byte on the programs both accept; that comparison is the point of the second
# front end, not a coincidence to hope for.
#
# Declared here, at the end, rather than beside aot-native: docs/ cite
# CMakeLists.txt by line number, and an insertion in the middle moves every one of
# them at once.  The line-refs stage counts that damage, and it did -- this block
# cost +37 unanchored references while it sat above aot-native.  Appending shifts
# nothing that is already written down.
add_executable(aot-mir
  src/compilation/aot_mir.c
  src/compilation/aot_mir_tool.c
  src/compilation/aot_native.c)
target_link_libraries(aot-mir PRIVATE inimerse_engine)
if(WIN32)
  target_link_libraries(aot-mir PRIVATE m winhttp crypt32 gdi32 winmm msimg32
    windowscodecs ole32 ws2_32 comdlg32 shell32 shlwapi iphlpapi)
else()
  target_link_libraries(aot-mir PRIVATE m Threads::Threads ${CMAKE_DL_LIBS})
endif()


# A pin names the tree its numbers were measured on, and "the object is in my
# database" is not "a reader can find it": after a rebase or a force-push the
# object still resolves locally while no ref holds it, so the pin's numbers go on
# recomputing and matching beside a tree that is absent from every other clone.
# More than one checker has to ask that question and two of them got it wrong in
# the same way, so it lives in tools/pin_tree.py and this test measures the
# module: the dangling case is built on purpose with git commit-tree inside a
# private temporary directory, instead of waited for.  Registered like its
# neighbours -- gated_run, no PASS_REGULAR_EXPRESSION, because the report a
# matcher would be pointed at carries the program's own output.
add_test(NAME pin_tree_selftest_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "PIN-TREE-SELFTEST-VERDICT\\|cases=18\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/pin_tree.py --self-test)
set_tests_properties(pin_tree_selftest_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;regression")

# The word-refs checker is the sibling of line-refs and obs-markers for the third
# way docs/ names a line: 第 N 行.  Neither of those two rulers sees that form, so
# the checker's own checks are registered here for the same reason pin_tree's are:
# a checker that has never been shown to go red is a checker nobody can quote.
add_test(NAME word_refs_selftest_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "WORD-REF-SELFTEST-VERDICT\\|cases=9\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_word_refs.py --self-test)
set_tests_properties(word_refs_selftest_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;regression")


target_include_directories(inim-client PRIVATE src/verse src/common)
# ---------------------------------------------------------------------------
# P1 increment 5, and these three lines live at the foot of the file for a
# measured reason.  docs/ name CMakeLists.txt by line number throughout, and a
# registration inserted in the middle moves every cited address below it out
# from under the quoted text that held it: measured, the unanchored delta went
# +11 to +87 against a ceiling of +12, and the checker named it.  Appending
# cannot move a line that already exists, so the numbers docs/ trust stay put
# -- the same discipline that makes a citation an address rather than a guess.
# ---------------------------------------------------------------------------
# The `--upp` transport half.  The test asserts an equality -- one scenario
# read through both transports produces the same lines -- and the refusals the
# envelope adds on top of upp.h; its own comparator gets a self-check because
# an equality between two empty transcripts would otherwise be green forever.
add_test(NAME verse_upp_transport
  COMMAND ${CMAKE_COMMAND} -E env INIM_SERVER_BIN=$<TARGET_FILE:inim-server>
          ${INIMERSE_TEST_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/tools/verse_upp_transport.test.py
          $<TARGET_FILE:inim-client>)
set_tests_properties(verse_upp_transport PROPERTIES TIMEOUT 90 LABELS "protocol;upp;verse")
add_test(NAME verse_upp_transport_selfcheck
  COMMAND ${INIMERSE_TEST_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/tools/gated_run.py
          --shape "verse_upp_transport self-check: 8 checks, 0 failures"
          --exit 0 -- ${INIMERSE_TEST_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/tools/verse_upp_transport.test.py
          --self-check)
set_tests_properties(verse_upp_transport_selfcheck PROPERTIES TIMEOUT 30 LABELS "protocol;upp;verse")
# The MIR route's BOUNDARY.  tools/aot_mir_cover.test.py reports how many of the
# encoded opcodes this route answers; it cannot say why the rest are absent, and
# one new opcode appended to bytecode.h joins that remainder silently.  This
# registration makes the remainder a closed set that has to be argued for: every
# unemitted opcode must be classified in tools/aot_mir_surface.py, and every
# classification must name an artifact the tree still contains.  The checker's
# own five controls are registered beside it, because a checker that has never
# been shown to go red is a checker nobody can quote.
add_test(NAME aot_mir_surface_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir_surface.py)
set_tests_properties(aot_mir_surface_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "tools;aot-mir;regression")
add_test(NAME aot_mir_surface_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "IR-AOT-MIR-SURFACE-SELFCHECK\\|checks=33\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir_surface.py --self-check)
set_tests_properties(aot_mir_surface_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "tools;aot-mir;regression")

# The MIR route's DIFFERENTIAL FUZZER.  Its corpus is hand-written -- 86 shared
# cases plus a MIR-only list -- and a hand-written corpus finds what its author
# already suspected.  Measured twice in one week: the set's 32-bit narrowing
# (10.142) and the unorderable-pair abort (10.146) were both found by generating
# programs and comparing two runtimes, after every written case was green.
# Registered with a small fixed count and a fixed seed so it is a REPRODUCIBLE
# reading rather than a lottery: the number in the gate is the number anybody
# else gets from the same seed.
# TWO SEEDS, because one seed is one program family: the generator picks a
# container kind, an index shape and a loop body from its own dice, so a single
# seed leaves whole branches of its own generator untouched.  The pair costs a
# few seconds and covers the arithmetic/ordering families (seed 7) and the
# indexing ones (seed 11); the count stays small so the stage is a reading, not
# a soak.
add_test(NAME aot_mir_fuzz_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir_fuzz.py --count 20 --seed 7 --engine $<TARGET_FILE:inimerse> --mir-tool $<TARGET_FILE:aot-mir>)
add_test(NAME aot_mir_fuzz_regression_seed11
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir_fuzz.py --count 20 --seed 11 --engine $<TARGET_FILE:inimerse> --mir-tool $<TARGET_FILE:aot-mir>)
set_tests_properties(aot_mir_fuzz_regression_seed11 PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "tools;aot-mir;regression")
set_tests_properties(aot_mir_fuzz_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "tools;aot-mir;regression")
# A THIRD SEED for the growth family: `gw[5] = v` on a two-element literal was a
# translate-time refusal until §10.151 retired it, so this family could only be
# written after the retirement -- and a family nobody registers is a family the
# next reader cannot re-run.
add_test(NAME aot_mir_fuzz_regression_seed13
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir_fuzz.py --count 20 --seed 13 --engine $<TARGET_FILE:inimerse> --mir-tool $<TARGET_FILE:aot-mir>)
set_tests_properties(aot_mir_fuzz_regression_seed13 PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "tools;aot-mir;regression")
add_test(NAME aot_mir_fuzz_regression_seed17
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir_fuzz.py --count 20 --seed 17 --engine $<TARGET_FILE:inimerse> --mir-tool $<TARGET_FILE:aot-mir>)
set_tests_properties(aot_mir_fuzz_regression_seed17 PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "tools;aot-mir;regression")
add_test(NAME aot_mir_fuzz_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "IR-AOT-MIR-FUZZ-SELFCHECK\\|checks=12\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir_fuzz.py --self-check)
set_tests_properties(aot_mir_fuzz_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "tools;aot-mir;regression")

# The handoff's citations are CONTENT ANCHORS, not line numbers: a backticked path
# followed by a quote that must appear verbatim in that file today.  A line number
# is a claim about a tree and it dies on the next edit above it -- docs/HANDOFF_INFIVERSE.md
# carried citations whose target had moved hundreds of lines, and two that had never
# pointed at the sentence they were attached to.  A quote does not drift: either it is
# in the file, or the sentence it backs has changed, and both are worth red.  Registered
# with its own controls for the same reason as every other checker here -- one that has
# never been shown to go red is a checker nobody can quote.
add_test(NAME handoff_anchor_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_handoff_anchors.py)
set_tests_properties(handoff_anchor_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "tools;docs;regression")
add_test(NAME handoff_anchor_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "HANDOFF-ANCHORS-SELFCHECK\\|checks=5\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_handoff_anchors.py --self-check)
set_tests_properties(handoff_anchor_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "tools;docs;regression")

# The --shape clauses of the gated_run.py tests.  A clause that pins only a
# marker word is satisfied by a program that printed the marker and computed
# nothing, so the clause asserts nothing about the program behind it.  This
# checker decides by mutation -- it destroys the computation and asks whether
# the clause still matches -- and its own three controls are registered beside
# it, because a checker that has never been shown to go red is a checker nobody
# can quote.  Appended at the foot of the file for the reason above.
add_test(NAME shape_assertions_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_shape_assertions.py)
set_tests_properties(shape_assertions_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "tools;tests;regression")
add_test(NAME shape_assertions_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "self-test ok: weak clauses are detected, a clause on a real computation is not \\(3 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_shape_assertions.py --self-test)
set_tests_properties(shape_assertions_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;tests;regression")

# Give every probe target -UNDEBUG, discovered rather than listed.
#
# assert() is a no-op under -DNDEBUG -- which is exactly what
# CMAKE_C_FLAGS_RELEASE carries (-O3 -DNDEBUG) -- so a probe compiled as-is
# exits 0 no matter what the engine does, and CTest reports a green test
# that checks nothing at all.  -UNDEBUG has to come after -DNDEBUG on the
# command line; target_compile_options appends there, whereas
# target_compile_definitions would not undo it.
#
# The block that used to sit above add_executable(fiber_probe ...) named six
# probes by hand.  A hand-kept list is a list that can be out of date, and
# when it is, the failure is silent: the probe's assert() is compiled out,
# it exits 0, and CTest reports it as passed.  That was demonstrated on
# src/types/inject_probe.c -- an assertion that could not fail, reported as
# a passing test.  The engine's own sources contain no assert() (verified by
# tools/check_probe_assertions.py), so this cannot turn an internal check
# into a runtime abort for the probes that compile engine code.
#
# Discovery removes the list.  The BUILDSYSTEM_TARGETS directory property
# names every target defined in this directory, and the filter below keeps
# the ones that are probes.  A probe added tomorrow is covered by construction.
# (The property is spelled BUILDSYSTEM_TARGETS, not TARGETS:
# the latter is a non-existent property and get_property() accepts it
# silently, returning an empty list -- a guard that guards nothing.)
#
# -UNDEBUG must come AFTER -DNDEBUG on the command line: gcc applies the
# last -D/-U for a macro.  target_compile_options appends to the end of the
# command line; target_compile_definitions would not undo the -DNDEBUG that
# CMAKE_C_FLAGS_RELEASE contributes.  tools/check_probe_assertions.py reads
# the flags of the built tree and reads that order, so the two agree; this
# block lives at the foot of the file because it can only see targets that
# already exist, and because a registration must not shift cited line numbers.
get_property(_all_inimerse_targets DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
             PROPERTY BUILDSYSTEM_TARGETS)
foreach(_probe_target ${_all_inimerse_targets})
  if(_probe_target MATCHES "_probe$")
    get_target_property(_probe_type ${_probe_target} TYPE)
    if(_probe_type STREQUAL "EXECUTABLE")
      target_compile_options(${_probe_target} PRIVATE -UNDEBUG)
    endif()
  endif()
endforeach()

# A probe whose assert() is compiled out (§10.239) exits 0 whatever the engine
# does, and a probe that cannot reach a non-zero exit (§10.240) reports its
# failure as success; CTest calls both green.  Each checker has controls.
# The regression test pins the checker's READING, not just its exit code: until
# 2026-12-05 it ran the tool bare, and the tool returns 0 both when the probes
# are fine and when the rule examined nothing at all -- three separate
# mutations of the discovery each reported the same clean green.  The shape
# pins a floor of one on `targets`, which is the same condition the checker
# itself now refuses, so an empty measurement cannot match it (docs/STATUS.md
# 10.312).
add_test(NAME probe_assertions_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "PROBE-ASSERT\\|targets=[1-9][0-9]*\\|ndebug=[0-9]+\\|compiled_out=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_probe_assertions.py --build-dir ${CMAKE_BINARY_DIR})
set_tests_properties(probe_assertions_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 900 LABELS "tools;tests;regression")
add_test(NAME probe_assertions_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "PROBE-ASSERT-SELFTEST-VERDICT\\|cases=8\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_probe_assertions.py --self-test)
set_tests_properties(probe_assertions_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;tests;regression")
add_test(NAME probe_failure_paths_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_probe_failure_paths.py)
set_tests_properties(probe_failure_paths_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "tools;tests;regression")
add_test(NAME probe_failure_paths_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "PROBE-FAILPATH-SELFTEST-VERDICT\\|cases=8\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_probe_failure_paths.py --self-test)
set_tests_properties(probe_failure_paths_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;tests;regression")

# A self-test that never touches the tree is a judgement, not a control
# (§10.317).  The instrument is a run-time trace: the tool's own self-check is
# run with open/glob/walk/listdir/subprocess instrumented, and a self-check
# that touches nothing while the tool's measurement DOES read the tree is the
# defect.  Both halves are needed -- a tool that measures no tree at all
# (tools/self_test_flags.py) is JUDGES-ITS-ARGUMENTS, not a finding.
#
# The shape pins the two numbers this round measured, so a census that stops
# reading cannot report "0 do not" over an empty population: the population
# itself is pinned at 55 and the exercising count at 39.
add_test(NAME reader_exercise_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_reader_exercise: 66 tool\\(s\\) with a self-check; 58 touch the tree when their self-check runs, 0 touch nothing, 0 could not be measured, 0 could not be read" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_reader_exercise.py)
set_tests_properties(reader_exercise_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 7200 LABELS "tools;tests;regression")
add_test(NAME reader_exercise_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "READER-EXERCISE-SELFTEST-VERDICT\\|cases=5\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_reader_exercise.py --self-test)
set_tests_properties(reader_exercise_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 600 LABELS "tools;tests;regression")

# A Python `assert` is deleted by the compiler under PYTHONOPTIMIZE / `-O`
# (§10.241), so a test whose only failure path is one reports success whatever
# it found.  The checker reads the driven scripts and the modules they reach
# with ast, which distinguishes the statement from the word.
add_test(NAME python_asserts_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_python_asserts.py)
set_tests_properties(python_asserts_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "tools;tests;regression")
add_test(NAME python_asserts_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "PROBE-PYASSERT-SELFTEST-VERDICT\\|cases=15\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_python_asserts.py --self-test)
set_tests_properties(python_asserts_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;tests;regression")

# The rewriter that produced the shape above (§10.241) is a tool, not a
# checker, but its claim is the one the shape rests on: the rewritten form
# behaves exactly like the assert, including under `-O`, where the assert
# does not exist at all.  Its own self-test is that claim, run in a
# subprocess with -O, so the claim is measured rather than argued.
add_test(NAME rewrite_asserts_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "REWRITE_ASSERTS-SELFTEST-VERDICT\\|cases=10\\|shapes=5\\|untouched=3\\|under_o=2\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/rewrite_asserts.py --self-test)
set_tests_properties(rewrite_asserts_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;tests;regression")

# §10.242: the gate's stage count is derived from STAGE_SPECS, and six documents
# wrote it down as 16 while the array said 24.  The checker compares each
# declared copy against the count derived by running the array itself, so
# adding a stage reddens the copies instead of quietly falsifying them.
add_test(NAME stage_count_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_stage_count.py)
set_tests_properties(stage_count_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "tools;tests;regression")
add_test(NAME stage_count_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_stage_count: self-test OK \\(4 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_stage_count.py --self-test)
set_tests_properties(stage_count_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "tools;tests;regression")

# §10.245: `tools/gate.sh --required-for` is the gate's own safety entry point
# and it runs five self-checks before it answers -- each written for a defect
# that had already happened, and none ever observed firing.  The checker
# breaks the tree in the way each one exists to catch, in a throwaway
# worktree, and requires a refusal.  One of the five cannot be injected on
# this tree and is reported as such rather than counted as a pass.
add_test(NAME required_for_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_required_for.py)
set_tests_properties(required_for_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 900 LABELS "tools;tests;regression")
add_test(NAME required_for_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_required_for: self-test OK \\(6 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_required_for.py --self-test)
set_tests_properties(required_for_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 600 LABELS "tools;tests;regression")

# §10.251: `aot_mir_cover` compares the MIR route against the interpreter byte
# for byte over two inline-string corpora. `vtest/` is a third corpus with no
# reader -- 41 of its 81 programs translate through that route and none of them
# is an inline case. §10.250's defect lived in exactly one of them.
add_test(NAME mir_vtest_parity_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_mir_vtest_parity.py --build ${CMAKE_BINARY_DIR})
set_tests_properties(mir_vtest_parity_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 2400 LABELS "aot;compiler;regression")
add_test(NAME mir_vtest_parity_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_mir_vtest_parity: self-test OK \\(6 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_mir_vtest_parity.py --self-test)
set_tests_properties(mir_vtest_parity_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "aot;compiler;regression")

# §10.254: the refusal message is the only evidence a reader has for what this
# route can lower, and nothing compared it with the emitters. §10.253 found the
# first half (`type` had an arm and no mention). Both directions are judged.
add_test(NAME builtin_allowlist_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_builtin_allowlist.py)
set_tests_properties(builtin_allowlist_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "aot;compiler;regression")
add_test(NAME builtin_allowlist_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_builtin_allowlist: self-test OK \\(5 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_builtin_allowlist.py --self-test)
set_tests_properties(builtin_allowlist_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "aot;compiler;regression")

# §10.255: three files hold the preset global list and one says in a comment they
# must match. They did not -- two spelled the last name in GBK bytes, the VM in
# UTF-8 -- so the MIR route refused a program the interpreter runs.
add_test(NAME preset_tables_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_preset_tables.py)
set_tests_properties(preset_tables_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "aot;compiler;regression")
add_test(NAME preset_tables_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_preset_tables: self-test OK \\(9 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_preset_tables.py --self-test)
set_tests_properties(preset_tables_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "aot;compiler;regression")

# §10.258: a name in the compiler's builtin table and in no registry anywhere --
# a program naming it compiles and dies at run time. Measured: `build`.
add_test(NAME builtin_registries_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_builtin_registries.py)
set_tests_properties(builtin_registries_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "compiler;regression")
add_test(NAME builtin_registries_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_builtin_registries: self-test OK \\(5 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_builtin_registries.py --self-test)
set_tests_properties(builtin_registries_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "compiler;regression")

# §10.258: U+FFFD is a legal character, so every instrument in this tree passes a
# file that carries it. 508 across 12 files, all in comments, irrecoverable since
# the first commit. This holds the per-file census and reddens on a new one.
add_test(NAME encoding_damage_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_encoding_damage.py)
set_tests_properties(encoding_damage_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME encoding_damage_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_encoding_damage: self-test OK \\(3 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_encoding_damage.py --self-test)
set_tests_properties(encoding_damage_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")

# §10.261: a fenced `<call> # <value>` in docs/SYNTAX.md is what a reader copies.
# Two of them said count(1, 2, 3) is 3 and count(1, 2, Z[7~9]) is 5; measured, the
# block was wrong on both lines while the prose below it was right.
add_test(NAME doc_examples_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_doc_examples.py)
set_tests_properties(doc_examples_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME doc_examples_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_doc_examples: self-test OK \\(4 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_doc_examples.py --self-test)
set_tests_properties(doc_examples_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")

# §10.270: each REQUIRED_SCOPES row carries a comment saying what it does, and one
# said `no stage` while `--required-for` answered 1 -- the .github files end .yml,
# which text-integrity covers. The comment is what a reader uses to decide whether
# a change is covered, and nothing was reading it.
add_test(NAME scope_claims_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_scope_claims.py)
set_tests_properties(scope_claims_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME scope_claims_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_scope_claims: self-test OK \\(10 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_scope_claims.py --self-test)
set_tests_properties(scope_claims_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")

# §10.271: the line-refs report has three fields a reader takes as one piece of
# evidence -- the grade (own / borrowed / picked up), the holder file, and the
# span that did the holding.  The grade was computed over the spans of EVERY
# holder while the report named the FIRST one, and the two can disagree: 27 of
# 640 held references reported a grade their own named holder did not support
# (one reported `own` while its holder carried `FAIL_`, where the owner's name
# is nowhere in `FAIL_`).  The test asserts the report agrees with itself, in
# both orders of the holders, on a synthetic tree that reads no checkout.
add_test(NAME line_refs_report_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_line_refs.test.py)
set_tests_properties(line_refs_report_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")

# §10.295: six tools in the tree have a self-check that NOTHING ran.  A tool
# whose negative control is never executed is a control that has never
# controlled anything: the self-check is the part that proves the checker
# can say no, and it is exactly the part a human runs once and forgets.
#
# The census that found them compares three sets -- the tools that HAVE a
# self-check, the tools whose self-check is REGISTERED as a CTest, and the
# tools whose measurement path happens to include it.  It is written down in
# tools/check_self_test_registration.py, so the next tool that adds a
# self-check has to say where it is run.
#
#   check_reconciliation.py --self-check    31 cells, and one of them was RED
#   aot_mir.test.py --self-check            19 checks
#   mod_semantics.test.py --self-check       1 case  (the count is new)
#   three_way_parity.test.py --self-check    9 cases (the count is new)
#   check_inimbc_writer_half.py --self-check-refusals  4 cases (the count is new)
#
# mir_express.test.py is NOT in this list: its --gate path runs the self-check
# itself (tools/mir_express.test.py:632), so the registered test already
# covers it.  The census knows that; a reader of this comment does not have
# to take it on faith.
add_test(NAME recon_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_reconciliation self-check: ok \\(31 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_reconciliation.py --self-check)
set_tests_properties(recon_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME aot_mir_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "IR-MIR-SELFCHECK\\|checks=19\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/aot_mir.test.py --self-check)
set_tests_properties(aot_mir_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "compiler;aot;regression")
add_test(NAME mod_semantics_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "MODCHECK-VERDICT\\|cases=1\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/mod_semantics.test.py --self-check)
set_tests_properties(mod_semantics_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "runtime;compiler;regression")
add_test(NAME three_way_parity_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "THREE-WAY-SELFCHECK-VERDICT\\|cases=9\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/three_way_parity.test.py --self-check)
set_tests_properties(three_way_parity_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "runtime;compiler;regression")
add_test(NAME inimbc_writer_half_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "NEGCTL-VERDICT\\|cases=4\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_inimbc_writer_half.py --self-check-refusals)
set_tests_properties(inimbc_writer_half_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "selfhost;regression")

# §10.295: the census that found the six unregistered self-checks is
# itself a tool, so it needs a registration too -- or the next tool that
# adds a self-check has nothing to answer to.
#
# The shape names the number it measures (49 self-checks today, 49 of
# them reached).  A shape that only said "0 not run" would keep passing
# when the census stopped seeing tools at all, which is the failure this
# whole line of work is about.
add_test(NAME self_test_registration_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_self_test_registration.py)
set_tests_properties(self_test_registration_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME self_test_registration_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_self_test_registration --self-test: ok \\(7 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_self_test_registration.py --self-test)
set_tests_properties(self_test_registration_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")

# tools/check_obs_ledger.py reads the ledger above the ceiling constant in
# tools/check_obs_markers.py and re-measures every reading it records, using the
# checker's own shapes rather than a copy of them.  The ledger is prose, and
# nothing read it before this: a wrong number, or a tree the entry never
# measured on, left every check green.  The shape names the count it
# re-measures (13 readings today), so a ledger that gains a reading without this
# shape moving fails here instead of passing quietly.
add_test(NAME obs_ledger_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "LEDGER\\|entries=16\\|checked=16\\|mismatched=0" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_obs_ledger.py)
set_tests_properties(obs_ledger_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 900 LABELS "docs;regression")
add_test(NAME obs_ledger_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_obs_ledger self-test: ok \\(18 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_obs_ledger.py --self-test)
set_tests_properties(obs_ledger_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")
# tools/check_obs_markers.py's docstring has promised a --selftest since the
# file was created, and nothing implemented it: the promise pointed at a
# mechanism that did not exist, and at an AUDIT section that does not record
# any such run.  The self-test appends one line per shape to a tracked
# document, runs the scan against the checkout, and requires the RED each shape
# owes -- a pointer, a record, and an ungrammatical marker.  The shape names the
# count it runs (10 controls today), so a control added without this shape
# moving fails here instead of passing quietly.
add_test(NAME obs_markers_selftest
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_obs_markers self-test: ok \\(10 checks\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_obs_markers.py --selftest)
set_tests_properties(obs_markers_selftest PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 900 LABELS "docs;regression")
# tools/gate_attr_readings.py has a self-check -- five controls on the
# attribution margin -- and NOTHING ran it: tools/gate.sh:1400 runs the tool
# without --selftest, and this file did not mention it at all.  The
# registration census called the tool REACHED, because the census could not
# tell an argparse dispatch (`if args.selftest: return selftest()`) from a
# measurement branch that calls the self-check; measured 2026-12-04
# (§10.308), the census reported "gate.sh:1400 reaches the self-check from
# the measurement path" and the reach had never happened.  The census is
# fixed to see the dispatch; this registration makes the reach true.
add_test(NAME gate_attr_readings_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "gate-attr-selftest: cases=5 red=0 green=5" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gate_attr_readings.py --selftest)
set_tests_properties(gate_attr_readings_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")
# tools/check_census_populations.py compares the three self-check censuses'
# populations and requires every difference between them to be accounted for
# with a reason.  It has no self-check of its own yet, so this registers the
# tool's own reading; the shape names the number of populations it compares
# (three today), so a fourth census added without this shape moving fails
# here instead of passing quietly.
add_test(NAME census_populations_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_census_populations: 3 census population" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_census_populations.py)
set_tests_properties(census_populations_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
# The population checker's own self-check.  It was never registered, so
# nothing in the tree ran it -- and the registration census reported its
# self-check as "runs the self-check flag from inside itself", which was
# false: the census read the tool's `add_argument("--self-test")` and the
# text of its failure message as a spawn.  The census now asks what the
# call is (a call to a runner this file defines), and it reports the tool
# NOT-RUN.  This registration makes the reach true.  Its self-check grew
# two more controls on 2026-12-05 (§10.311): the claim reader must refuse
# a claim it cannot parse, and an exclusion must be about a tool the
# shared vocabulary actually sees a self-check in.
add_test(NAME census_populations_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "check_census_populations --self-test: ok \\(10 cases\\)" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_census_populations.py --self-test)
set_tests_properties(census_populations_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")

# A ceiling in this repository lives in ONE place -- a module-level integer
# constant under tools/ -- and the tree copies it into documents and into
# assertions.  The copy is not the reader of the number: the number's reader
# is the code.  A copy is a CLAIM, and a claim about a number that has moved
# is false.
#
# The failure this registration exists for is not that a copy is wrong; it is
# that a wrong copy is INVISIBLE.  On the night of 2026-12-08 a ceiling moved
# from 14 to 15 and the self-check that asserted the old value was not moved
# with it.  That one stale copy reached three unrelated gates as three
# unrelated red tests, and none of the three said "a number moved and a copy
# of it did not".
#
# So the shape pins the POPULATION, not a verdict: a census that stops
# reading must fail here rather than report a clean tree.
add_test(NAME constant_copies_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "CONST-COPIES\\|homes=[0-9]+\\|home-conflicts=[0-9]+\\|copies=[0-9]+\\|prose=[0-9]+\\|records=[0-9]+\\|snippets=[0-9]+\\|overrides=[0-9]+\\|controls=[0-9]+" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_constant_copies.py)
add_test(NAME constant_copies_blindspot_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "CONST-COPIES-BLIND\\|int-homes=[0-9]+\\|string-homes=[0-9]+\\|hex-homes=[0-9]+\\|hex-trees=[0-9]+\\|hex-digests=[0-9]+" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_constant_copies.py)
set_tests_properties(constant_copies_blindspot_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
set_tests_properties(constant_copies_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME constant_copies_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "CONST-COPIES-SELFTEST-VERDICT\\|cases=16\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_constant_copies.py --self-test)
set_tests_properties(constant_copies_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")

# Record the CMakeLists.txt this configure read, so a later reading can tell
# whether the dependency graph it inspects came from THESE bytes.
#
# Why this is not a separate step a human must remember (§10.347's bound): the
# first version had people run check_build_orphans.py --record-graph after every
# cmake.  A convention nobody can enforce is not a criterion -- a configure that
# skipped it left a stale hash behind and the reading reported "stale" about a
# tree that was fine, which is noise that teaches people to ignore the reading.
# Having CMake write the record itself makes it impossible for a configure not
# to record one.
file(SHA256 "${CMAKE_SOURCE_DIR}/CMakeLists.txt" INIMERSE_CMAKE_SHA256)
file(WRITE "${CMAKE_BINARY_DIR}/CMakeFiles/cmake.check_cache.cmakelists.sha256"
     "${INIMERSE_CMAKE_SHA256}\n")

# A tree credit is a promise that a reader holding only that sha can re-run the
# lines.  docs/streams/dec-formal-bounds-t5.md §11 credited five control
# readings to `47b4d6d`, the parent of the commit that added the control mode;
# `git show 47b4d6d:tools/z3bounds/gen_bounds_proof.py` has neither
# `--self-check-pins` nor `SELF_CHECK_EXPECT_SHA256`, so that tree cannot print
# the lines.  The page said it twice -- in §11's prose and in the closing
# paragraph -- and nothing in the gate read either sentence.  See §10.352.
#
# The shape pins the zero, not a count: a new claim that contradicts its tree
# must fail here rather than be folded into a larger total.
add_test(NAME reading_provenance_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "PROVENANCE\\|summary\\|files=[0-9]+\\|claims=[0-9]+\\|judged=[0-9]+\\|reproducible=[0-9]+\\|not-reproducible=0" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_reading_provenance.py --report)
set_tests_properties(reading_provenance_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")

add_test(NAME reading_provenance_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "PROVENANCE-SELFTEST\\|cases=18\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_reading_provenance.py --self-test)
set_tests_properties(reading_provenance_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")

# A capability flag with no consumer is a declaration nobody reads.
# src/platform/pal_features.h declares IM_PLATFORM_* / IM_HAS_*, and measured
# 2026-12-15 it had ZERO consumers while seven files under src/mod/ each tested
# the raw _WIN32 macro -- the table existed and the modules kept their own copy
# of the answer.  The modules now ask by name (carried in through
# src/platform/sync.h, which vm.h includes); this pins the zero.
add_test(NAME platform_macros_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "PLATFORM-MACRO\\|summary\\|modules=[0-9]+\\|findings=0" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_platform_macros.py)
set_tests_properties(platform_macros_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")

add_test(NAME platform_macros_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "PLATFORM-MACROS-SELFTEST\\|cases=7\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_platform_macros.py --self-test)
set_tests_properties(platform_macros_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")

# The sugar the CLI rewrites must also be reachable from `run`.
# `say@chat "hi"` has been rewritable since desugar_mod.c was written, and
# measured 2026-12-16 it was a SYNTAX ERROR under `run`: the rewrite was
# reachable only through `--desugar`, so the engine could desugar a file and
# run a file and could not run what it had just desugared.  Same shape as
# 10.354's say.console -- a capability with no path to it.

add_test(NAME say_at_sugar_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "SAY-AT\\|summary\\|cases=4\\|agree=4\\|mismatch=0" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_say_at_sugar.py)
set_tests_properties(say_at_sugar_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")

add_test(NAME say_at_sugar_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "SAY-AT-SUGAR-SELFTEST\\|cases=4\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_say_at_sugar.py --self-test)
set_tests_properties(say_at_sugar_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")

# nil is the value every undeclared name answers, not a variable.
# Measured 2026-12-16: `nil = 42` succeeded and `1 == nil` then answered false,
# because nil was an ordinary global that merely started nil.  The refusal sits
# at the ASSIGNMENT site; making nil a keyword was measured to break
# `s = nil, 5` (a set literal whose first item is nil), and that spelling has
# its own test directly below so a future fix cannot quietly take it away.
# `.imt`, not `.im`, on purpose: three MIR censuses glob `vtest/*.im` and each
# treats a compile failure as a corpus gap -- correctly, because a fixture that
# cannot compile is no evidence for anything.  This one MUST not compile; it is
# the proof that `nil = ...` is refused.  A separate extension keeps it out of
# their population instead of making three tools learn an exception.
add_test(NAME nil_not_assignable_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/nil_not_assignable_v07.imt)
set_tests_properties(nil_not_assignable_runtime PROPERTIES
    PASS_REGULAR_EXPRESSION "'nil' cannot be assigned"
    LABELS "runtime;nil;v0.7")

add_test(NAME nil_in_set_literal_runtime COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/nil_in_set_literal_v07.im)
set_tests_properties(nil_in_set_literal_runtime PROPERTIES
    PASS_REGULAR_EXPRESSION "set\\(2\\)"
    LABELS "runtime;nil;v0.7")

# The MIR censuses sweep the same files, and two of them carried the same two
# lists word for word until 10.358 -- a disagreement waiting for the next edit,
# and one that actually happened (a ninth name went into one copy).  They now
# import from tools/mir_corpus.py; this pins that they keep doing so.  A tool
# that re-writes the list locally has forked the answer again, and nothing else
# in the tree would notice.
add_test(NAME mir_corpus_not_forked
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "MIR-CORPUS-CHECK\\|forked=0" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/mir_corpus.py --check)
set_tests_properties(mir_corpus_not_forked PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "docs;regression")

# src/types/typeset.c is 248 lines of set algebra with ZERO consumers until
# 10.360: the VM runs its own copy of "is this value in that set", so two
# implementations existed and nothing compared them.  This asks both.
add_test(NAME typeset_consumer_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "TYPESET-CONSUMER\\|summary\\|cases=4\\|agree=4\\|disagree=0" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_typeset_consumer.py)
set_tests_properties(typeset_consumer_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")

# The fixture the consumer check runs, registered so that orphan-fixtures can
# see it: a fixture nothing names cannot fail and cannot pass either.
add_test(NAME typeset_consumer_fixture COMMAND inimerse ${CMAKE_SOURCE_DIR}/vtest/typeset_consumer_v06.im)
set_tests_properties(typeset_consumer_fixture PROPERTIES
    PASS_REGULAR_EXPRESSION "in255=true"
    LABELS "runtime;types;v0.6")

add_test(NAME typeset_consumer_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "TYPESET-CONSUMER-SELFTEST\\|cases=5\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_typeset_consumer.py --self-test)
set_tests_properties(typeset_consumer_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")

# DECFY_DESIGN 9 item 17 obligation 1 asks what a compile-time veto would cost.
# 3.9 answered it for `be` (10 occurrences in 346 tracked .im), and `be` was
# removed in 2026-10 -- the construct carrying the same obligation today is
# `name: set = init`, which emits OP_BIND.  Nobody re-ran the census against
# the current spelling, so this does, and it asks the sharper question: how many
# of the candidates actually emit OP_BIND?  A declaration that parses as an
# annotation or a case pattern is not reachable by the veto, and counting it
# would inflate the price of a rule nobody has built.
add_test(NAME bind_blast_radius_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "BIND-RADIUS\\|summary\\|tracked=[0-9]+\\|shape-files=[0-9]+\\|bind-files=[0-9]+\\|bind-sites=[0-9]+" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_bind_blast_radius.py)
set_tests_properties(bind_blast_radius_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 600 LABELS "docs;regression")

# DECFY_DESIGN 3.8 names the shape and 6 names the falsification rule: a value
# the compiler annotated with a CompilerSet must have its runtime type inside
# the set, and deliberately narrowing a set so a real member falls outside must
# make the check red.  The value that survives across an instruction boundary in
# this tree is (甲) the globals[] SLOT, declared by `x: set = init` (STMT_BIND),
# and there are two implementations of "is this value in that set" -- the
# compile-time algebra (im_compile_time_set) and the runtime bound (OP_BIND
# + set_contains).  This asks both the same question and compares the answers;
# cases where the compile-time side is `unknown` (a scalar, or a compound set
# the evaluator does not implement) are reported as unjudged, not skipped.
add_test(NAME bind_conservation_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "BIND-CONSERVATION\\|summary\\|cases=11\\|judged=10\\|agree=10\\|disagree=0" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_bind_conservation.py)
set_tests_properties(bind_conservation_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")
add_test(NAME bind_conservation_selfcheck
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "BIND-CONSERVATION-SELFTEST\\|cases=6\\|red=0\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/check_bind_conservation.py --self-test)
set_tests_properties(bind_conservation_selfcheck PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 300 LABELS "docs;regression")

# 方案1：数组字面量 `[a, b]` 与声明集合分开；`OP_BIND` 遇到非集合结果必须拒绝。
add_test(NAME bind_rejects_non_set_runtime
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "ARRAY-REJECTED=type_mismatch.*NIL-REJECTED=type_mismatch" --exit 0 -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/bind_rejects_non_set_v06.im)
set_tests_properties(bind_rejects_non_set_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;types;collection")
add_test(NAME bind_rejects_non_set_rc_runtime
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "type_mismatch" --exit 1 -- $<TARGET_FILE:inimerse> ${CMAKE_SOURCE_DIR}/vtest/bind_rejects_non_set_rc_v06.im)
set_tests_properties(bind_rejects_non_set_rc_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;types;collection")

# `import "lib/math.im" as m` compiled its namespace binding and resolved
# `m.PI` / `m.square(5)`, then aborted on exit with `free(): invalid pointer`
# (rc=134): compiler_free walked ns_visible up to its capacity instead of its
# populated count, freeing uninitialised slots.  The fixture is under
# vtest/import_as_ns/ because the imported library must sit beside the main
# script.  The main script is `.imt`, not `.im`, for the same reason as
# `nil_not_assignable_v07.imt`: the MIR censuses glob `vtest/*.im`, and a
# fixture in that population would be reported as a baseline compile gap.
add_test(NAME import_as_namespace_runtime
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py
                 --shape "3.14159" --shape "25" --exit 0 --
                 $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/import_as_ns/main.imt)
set_tests_properties(import_as_namespace_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;modules")

# A nested vm_exec must isolate record_meta/record_names as well as globals:
# otherwise the nested target's record metadata leaks into the outer VM's
# exit save (the record-persistence construction-matrix gap).
add_test(NAME vm_record_persist_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/vm_record_persist.test.py $<TARGET_FILE:inimerse>)
set_tests_properties(vm_record_persist_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "runtime;regression")

# Source-span infrastructure regression: lexer token spans and parser AST spans
# (identifiers, binary expressions, calls, record/const statements).  Appended at
# the end so no existing test registration moves.
add_executable(parser_span_probe
  src/parser/parser.c src/lexer/lexer.c src/common/common.c src/types/typeset.c src/types/metaformat.c
  src/parser/parser_span_probe.c)
target_include_directories(parser_span_probe PRIVATE src/parser src/lexer src/common)
if(NOT WIN32)
  target_compile_definitions(parser_span_probe PRIVATE _GNU_SOURCE _stricmp=strcasecmp)
endif()
add_test(NAME parser_span_probe
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py
                 --shape "span tests: ok" --exit 0 --
                 ${INIMERSE_TEST_PYTHON} ${CMAKE_SOURCE_DIR}/tools/span_spans.test.py
                 $<TARGET_FILE:parser_span_probe>)
set_tests_properties(parser_span_probe PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "parser;regression")

# Comment-marker options regression (--show-markers / --lang): default off,
# comment-vs-string distinction, en/zh labels, option placement, compile output.
add_test(NAME markers_options_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py
                 --shape "markers options: ok" --exit 0 --
                 ${INIMERSE_TEST_PYTHON} ${CMAKE_SOURCE_DIR}/tools/markers_options.test.py
                 $<TARGET_FILE:inimerse>)
set_tests_properties(markers_options_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "language;regression")

# Bytecode optimization options regression (-O0/-O1/-O2, --opt): real instruction
# changes with identical behavior across functions/threads/try/labels and the
# wasm-target refusal.  Appended at the end so no existing test registration moves.
add_test(NAME compile_opt_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py
                 --shape "compile opt: ok" --exit 0 --
                 ${INIMERSE_TEST_PYTHON} ${CMAKE_SOURCE_DIR}/tools/compile_opt.test.py
                 $<TARGET_FILE:inimerse>)
set_tests_properties(compile_opt_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "compiler;regression")

# Prototype class/shape front end: declaration syntax, `&`/`|`/`-` precedence
# and membership, intersection conflicts and body restatement, rejected
# inheritance/mixins, and class-typed member annotations.  Appended at the end
# so no existing test registration moves.
add_test(NAME class_shape_prototype_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/class_shape.test.py $<TARGET_FILE:inimerse>)
set_tests_properties(class_shape_prototype_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "language;class;regression")

# The self-host front end must reject the same class declarations as the C
# compiler, with the same diagnostic (line-only; C adds a column the self-host
# lexer does not record).
add_test(NAME selfhost_class_shape_regression
         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/selfhost_class_shape.test.py $<TARGET_FILE:inimerse>)
set_tests_properties(selfhost_class_shape_regression PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 120 LABELS "language;class;selfhost;regression")

# Compiler front-end desugar stage probe: exercises compiler_frontend_load() and
# compiler_desugar_stage_apply(), including span mapping back to the original
# source when the stage runs.  Adds no CTest case (tools/desugar.test.py runs
# it with the probe path appended to desugar_runtime).
add_executable(frontend_probe
  src/compiler/frontend.c src/compiler/frontend_probe.c
  src/desugar_mod.c src/parser/parser.c src/lexer/lexer.c src/common/common.c src/types/typeset.c src/types/metaformat.c)
target_include_directories(frontend_probe PRIVATE src src/compiler src/parser src/lexer src/common src/vm)
if(NOT WIN32)
  target_compile_definitions(frontend_probe PRIVATE _GNU_SOURCE _stricmp=strcasecmp)
endif()

# Selfhost negative-zero parity regression.  Appended at the end so no existing
# test registration or cited CMakeLists.txt line number moves.
if(INIMERSE_PYTHON)
add_test(NAME selfhost_negative_zero_parity COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py --shape "NEGZERO\\|C=ok\\|SH=ok\\|verdict=PASS" --exit 0 -- ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/dec_paired_probe.py --negzero-selftest --interp $<TARGET_FILE:inimerse>)
set_tests_properties(selfhost_negative_zero_parity PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 60 LABELS "selfhost;regression")
endif()

# `let` lexical shadowing in the C front end: lower each binding to a unique
# identifier, restore the outer binding after the block, and refuse a duplicate
# in the same block.  Appended at the end so earlier CTest numbering is stable.
if(INIMERSE_BUILD_ENGINE)
  add_test(NAME let_scope_runtime
           COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py
                   --shape "scope1=1.*scope8=5" --exit 0 --
                   $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/let_scope_v07.imt)
  set_tests_properties(let_scope_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax;regression")
  add_test(NAME let_duplicate_runtime
           COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/gated_run.py
                   --shape "duplicate binding 'a' in the same block" --exit 1 --
                   $<TARGET_FILE:inimerse> --no-mods ${CMAKE_SOURCE_DIR}/vtest/let_duplicate_v07.imt)
  set_tests_properties(let_duplicate_runtime PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 15 LABELS "language;syntax;regression")
endif()

# Optional SDL3 GUI backend (SDL3 + SDL3_ttf + SDL3_image): the cross-platform
# C ABI prototype for POSIX.  Appended at the end so no existing cited
# CMakeLists.txt line number moves, and OFF by default so the default build,
# link and CTest set are unchanged.  Windows keeps its original GDI module.
option(INIMERSE_GUI_SDL3 "Build the optional SDL3 GUI backend (Linux/POSIX)" OFF)
if(INIMERSE_GUI_SDL3 AND NOT WIN32 AND INIMERSE_BUILD_ENGINE)
  find_package(SDL3 CONFIG QUIET)
  find_package(SDL3_ttf CONFIG QUIET)
  find_package(SDL3_image CONFIG QUIET)
  set(INIMERSE_GUI_SDL3_LIBS "")
  if(TARGET SDL3::SDL3 AND TARGET SDL3_ttf::SDL3_ttf AND TARGET SDL3_image::SDL3_image)
    list(APPEND INIMERSE_GUI_SDL3_LIBS SDL3::SDL3 SDL3_ttf::SDL3_ttf SDL3_image::SDL3_image)
  else()
    find_package(PkgConfig QUIET)
    if(PkgConfig_FOUND)
      pkg_check_modules(INIMERSE_SDL3 QUIET IMPORTED_TARGET sdl3)
      pkg_check_modules(INIMERSE_SDL3_TTF QUIET IMPORTED_TARGET sdl3-ttf)
      pkg_check_modules(INIMERSE_SDL3_IMAGE QUIET IMPORTED_TARGET sdl3-image)
      if(TARGET PkgConfig::INIMERSE_SDL3 AND TARGET PkgConfig::INIMERSE_SDL3_TTF AND TARGET PkgConfig::INIMERSE_SDL3_IMAGE)
        list(APPEND INIMERSE_GUI_SDL3_LIBS PkgConfig::INIMERSE_SDL3 PkgConfig::INIMERSE_SDL3_TTF PkgConfig::INIMERSE_SDL3_IMAGE)
      endif()
    endif()
  endif()
  if(NOT INIMERSE_GUI_SDL3_LIBS)
    message(FATAL_ERROR "INIMERSE_GUI_SDL3=ON but SDL3/SDL3_ttf/SDL3_image were not found. Set CMAKE_PREFIX_PATH to the toolchain prefix (for example $HOME/.local/gui-toolchain/usr) or PKG_CONFIG_PATH.")
  endif()
  target_sources(inimerse_engine PRIVATE
    src/gui/gui_sdl.c src/gui/gui_sdl_mod.c)
  target_compile_definitions(inimerse_engine PRIVATE INIMERSE_WITH_SDL3_GUI)
  target_link_libraries(inimerse_engine PUBLIC ${INIMERSE_GUI_SDL3_LIBS})
  message(STATUS "SDL3 GUI backend enabled: ${INIMERSE_GUI_SDL3_LIBS}")
endif()

# D1a metaformat surface syntax: C and selfhost accept the same declarations and
# reject malformed ones.  Appended at the end so existing line references stay
# stable.
if(INIMERSE_BUILD_ENGINE)
  add_test(NAME metaformat_syntax
           COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/metaformat_syntax.test.py $<TARGET_FILE:inimerse>)
  set_tests_properties(metaformat_syntax PROPERTIES WORKING_DIRECTORY ${CMAKE_SOURCE_DIR} TIMEOUT 90 LABELS "language;syntax;regression")
endif()
