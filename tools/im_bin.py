#!/usr/bin/env python3
"""Resolve the Inimerse engine binary across platforms (one mechanism, one place).

Why this exists
---------------
Several ``tools/*.py`` checkers and MIR-route tests used to open with a POSIX
literal such as ``REPO_ROOT / "build" / "inimerse"`` or
``os.path.join(repo_root, "build", "inimerse")``.  That is wrong in two ways,
and both bite a clean Windows checkout:

* the build directory is not necessarily ``build`` (a Windows cross build is
  ``build-windows-gcc`` / ``build-windows-zig``), and
* the executable is not necessarily ``inimerse`` (on Windows it is
  ``inimerse.exe``).

A clean Windows tree therefore could not run ``check_say_at_sugar``,
``check_bind_conservation``, ``check_doc_examples``, ``check_typeset_consumer``,
``check_mir_vtest_parity``, ``mir_roundtrip``, ``mir_wired``, ``aot_cover``,
``aot_mir_cover``, ``aot_mir``, ``aot_mir_fuzz``, ``op_hot``,
``ir_table_same``, ``check_inimbc_writer_half`` and the others, even though
the engine had built successfully.  The old duplicated loop that a number of
scripts already carried (``INIMERSE_BIN`` -> ``build`` / ``build-local`` /
``build-windows-gcc`` / ``build-py``, then ``inimerse`` / ``inimerse.exe``) is
correct but was not used by the checkers, so this module makes it the shared
contract instead of each script re-inventing it.

Interface
---------
``resolve_engine(root=None, explicit=None)``
    Return the engine path to use.  Resolution order:

    1. ``explicit`` (a CMake ``--bin`` / ``--build``-style path, or an
       ``argv``/CTest-supplied path) -- used as given, never guessed over.
    2. the ``INIMERSE_BIN`` environment variable -- used as given, so a caller
       can point a test at a specific binary.
    3. a platform-aware search of the conventional build directories, looking
       for the platform's executable name first, then the other one.
    4. the preferred conventional path, even when it does not exist, so a
       caller's "is it built?" check (``.is_file()`` / ``os.path.isfile``)
       reports the missing file rather than crashing on ``None``.

``engine_name()``
    The executable name for the current platform: ``inimerse.exe`` on
    ``os.name == "nt"``, ``inimerse`` elsewhere.  Scripts that are handed an
    explicit build directory (the MIR-route tests take ``--build``) use
    ``engine_in_build`` so a CMake-supplied directory is joined with the right
    name instead of a POSIX literal.

``engine_in_build(build_dir)``
    ``Path(build_dir) / engine_name()`` -- the replacement for the
    ``build / "inimerse"`` literals.

``resolve_tool(name, root=None, explicit=None)``
    The same contract for the auxiliary executables (``aot-mir``,
    ``aot-native``), which have the identical Windows problem: the platform
    suffix and the build directory both vary.  ``aot-mir.exe`` is looked for
    before a stray ``aot-mir``; the search covers the same build directories.

``engine_missing(path, hint="")``
    Return a one-line refusal string naming the path; callers keep their own
    exit codes and streams.

No function here executes anything or exits: the callers own their verdicts.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

# Directories this project actually builds into.  `build` is the POSIX default;
# the Windows cross-build directory is part of this repository's documented
# workflow, and `build-local`/`build-py` are the historical aliases several
# existing resolvers already probed.
BUILD_DIR_NAMES = (
    "build",
    "build-windows-gcc",
    "build-windows-zig",
    "build-local",
    "build-py",
    "build-release",
)

# Searching the platform name first means a Windows checkout runs `inimerse.exe`
# even when a stray Linux `inimerse` happens to be beside it, and vice versa.
ENGINE_NAMES = ("inimerse", "inimerse.exe")


def engine_name() -> str:
    """Executable name for the current platform."""
    return "inimerse.exe" if os.name == "nt" else "inimerse"


def exe_name(name: str) -> str:
    """Append the platform executable suffix to an arbitrary tool name.

    ``aot-mir`` and ``aot-native`` have the same Windows problem as the engine:
    CMake produces ``aot-mir.exe``, so a ``build / "aot-mir"`` literal is wrong
    there too.  ``exe_name("aot-mir")`` is the platform-aware replacement.
    """
    return name + (".exe" if os.name == "nt" else "")


def engine_names() -> tuple[str, ...]:
    """Search order: the platform's name first, the other name second."""
    preferred = engine_name()
    other = "inimerse.exe" if preferred == "inimerse" else "inimerse"
    return (preferred, other)


def engine_in_build(build_dir: str | os.PathLike[str]) -> Path:
    """Engine path inside an explicit build directory (e.g. a ``--build`` value)."""
    return Path(build_dir) / engine_name()


def _as_root(root: str | os.PathLike[str] | None) -> Path:
    return Path(root) if root is not None else Path(__file__).resolve().parent.parent


def find_build_dir(root: str | os.PathLike[str] | None = None) -> Path:
    """The first conventional build directory that exists and was configured.

    A directory left behind by an interrupted or empty run is not a build tree:
    prefer one carrying CMakeCache.txt, then one carrying CTestTestfile.cmake,
    and only then the first existing conventional directory.  This is what
    lets CI use ``build-windows-gcc`` while a stale empty ``build/`` sits beside
    it.  Falls back to ``<root>/build`` so callers always get a path to join
    with; the caller's existence check stays the authority on whether it was
    built.
    """
    root = _as_root(root)
    for marker in ("CMakeCache.txt", "CTestTestfile.cmake"):
        for dir_name in BUILD_DIR_NAMES:
            candidate = root / dir_name
            if (candidate / marker).is_file():
                return candidate
    for dir_name in BUILD_DIR_NAMES:
        candidate = root / dir_name
        if candidate.is_dir():
            return candidate
    return root / "build"


def resolve_tool(name: str, root: str | os.PathLike[str] | None = None,
                 explicit: str | os.PathLike[str] | None = None) -> Path:
    """Resolve an auxiliary tool (``aot-mir``, ``aot-native``) across platforms.

    Same contract as ``resolve_engine``: ``explicit`` first, then a
    platform-aware search of the conventional build directories (platform
    suffix first), then the preferred conventional path even if absent.
    """
    if explicit:
        return Path(explicit)
    root = _as_root(root)
    for name_variant in (exe_name(name), name):
        for dir_name in BUILD_DIR_NAMES:
            candidate = root / dir_name / name_variant
            if candidate.is_file():
                return candidate
    return find_build_dir(root) / exe_name(name)


def _preferred_default(root: Path) -> Path:
    return root / "build" / engine_name()


def resolve_engine(root: str | os.PathLike[str] | None = None,
                   explicit: str | os.PathLike[str] | None = None) -> Path:
    """Resolve the engine executable, per the order described in the module doc.

    Never returns ``None``: the last fallback is the conventional path, which
    may not exist yet, so a caller's existence check remains the authority on
    whether the engine was built.
    """
    if explicit:
        return Path(explicit)

    env = os.environ.get("INIMERSE_BIN", "").strip()
    if env:
        return Path(env)

    root = Path(root) if root is not None else Path(__file__).resolve().parent.parent
    for name in engine_names():
        for dir_name in BUILD_DIR_NAMES:
            candidate = root / dir_name / name
            if candidate.is_file():
                return candidate
    return _preferred_default(root)


def engine_missing(path: str | os.PathLike[str], hint: str = "") -> str:
    """A refusal string naming the missing engine path and, optionally, a hint."""
    text = f"no engine binary at {path}"
    if hint:
        text += f" ({hint})"
    return text


def _is_wsl_stub(path: str) -> bool:
    """True when ``path`` is the Windows system WSL launcher, not Git Bash."""
    if os.name != "nt":
        return False
    try:
        resolved = Path(path).resolve()
    except OSError:
        resolved = Path(path)
    parts = [part.lower() for part in resolved.parts]
    return any(part in ("system32", "syswow64", "windowsapps")
               for part in parts[:-1])


def resolve_bash() -> str:
    """Resolve a real bash on Windows instead of the System32 WSL stub.

    ``subprocess.run(["bash", ...])`` searches the Windows PATH first and lands
    on ``C:\\Windows\\System32\\bash.exe``, the WSL launcher.  On a machine
    without a WSL distribution it exits with a UTF-16 "no installed
    distributions" message, so every test that shells out to ``tools/gate.sh``
    fails before the gate runs.  Git Bash is the bash these scripts are written
    for, so prefer Git for Windows' own ``bash.exe`` and reject the WSL stub.

    ``INIMERSE_BASH`` is used as given, mirroring ``INIMERSE_BIN``.  On POSIX
    this is simply ``shutil.which("bash")`` with the usual fallback.
    """
    explicit = os.environ.get("INIMERSE_BASH", "").strip()
    if explicit:
        return explicit
    found = shutil.which("bash")
    if os.name != "nt":
        return found or "bash"
    if found and not _is_wsl_stub(found):
        return found

    roots = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        base = os.environ.get(variable, "").strip()
        if base:
            roots.append(Path(base) / "Git")
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        roots.append(Path(local) / "Programs" / "Git")
    roots.extend((Path("C:/msys64"), Path("C:/msys64/usr")))
    for root in roots:
        for relative in (Path("bin") / "bash.exe",
                         Path("usr") / "bin" / "bash.exe"):
            candidate = root / relative
            if candidate.is_file() and not _is_wsl_stub(str(candidate)):
                return str(candidate)
    return found or "bash"
