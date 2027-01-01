#!/usr/bin/env python3
"""check_build_orphans.py -- what is in build/ that no declaration accounts for?

Why this exists (docs/STATUS.md §10.338)
----------------------------------------
`build/` is a gitignored directory that every test, probe and gate run writes
into.  Nothing asked what belongs there.  Measured 2026-12-06/07: it held 63
top-level entries and 1438 non-standard files, including 110
`dsh-inimerse-inline-<Date.now()>.im` files that had accumulated for eight days
(§10.337) -- and that leak was found by reading the directory, not by any
checker, because none existed.

This asks one question and only one: **which top-level entry of build/ is
accounted for by a declaration in this repository, and which is not?**

The three accounting rules, each read from the tree
---------------------------------------------------
  1. DECLARED TARGET      `add_executable(NAME ...)` in CMakeLists.txt -- every
                          such binary lands in build/.
  2. CMAKE CONFIGURED     the fixed set any CMake build tree carries
                          (CMakeCache.txt, CMakeFiles, Makefile, ...).
  3. CMAKE MAKE_DIRECTORY `file(MAKE_DIRECTORY ${CMAKE_BINARY_DIR}/x)` -- a
                          directory CMake creates on purpose, usually because a
                          CTest uses it as its WORKING_DIRECTORY.

Everything else is an ORPHAN: a file or directory in `build/` that no line in
this repository accounts for.

WHY AN ORPHAN IS NOT AUTOMATICALLY A DEFECT
-------------------------------------------
Three of the orphans measured on this tree turned out to be legitimate, and
each of them shows a limit of the rule rather than a mistake in the tree:

  `p1-baseline/` (37 MB)  is a CACHED baseline build -- `mir_wired.test.py`
                          builds BASE_COMMIT there and reuses it on the next
                          run.  The cache is the design; deleting it costs a
                          full build.
  `verse_layer_probe_root/`, `universe/`  are written by probes through a
                          RELATIVE path, so wherever they run becomes the
                          landing place.  CTest's default working directory is
                          `build/`, which is why they appear here and not at
                          the repository root.
  `literal-resolve.log`   is a log a probe writes.

So the reading is a CENSUS with an exemption table, like
`check_tracked_dotfiles.py`: a new name has to be argued for, by adding a line
here with a reason.  That is the only way "build/ may contain anything" turns
into "build/ contains these, and each has an owner".

Usage:
    python3 tools/check_build_orphans.py [--report] [--self-test] [--build DIR]

Exit codes: 0 every entry is accounted for or exempted, 1 one is neither,
2 the build tree could not be read.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

from im_bin import find_build_dir

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CMAKE = os.path.join(REPO_ROOT, "CMakeLists.txt")

# Files and directories any CMake build tree carries.  These are not declared
# by this repository's CMakeLists.txt because CMake itself makes them.
CMAKE_FILES = {
    "CMakeCache.txt", "CMakeFiles", "CPackConfig.cmake",
    "CPackSourceConfig.cmake", "CTestTestfile.cmake", "Makefile",
    "cmake_install.cmake", "Testing", "install_manifest.txt",
    "compile_commands.json", ".ninja_deps", ".ninja_log", "build.ninja",
    "rules.ninja",
}

# Orphans that are accounted for BY NAME AND REASON.  Each entry was read
# rather than pattern-matched; the reason is quoted so an exemption is a
# sentence, not a name (the shape docs/STATUS.md §10.310 used).
EXEMPT = {
    "p1-baseline": (
        "a CACHED baseline build: `tools/mir_wired.test.py` builds BASE_COMMIT "
        "into build/p1-baseline and reuses the binary on later runs.  Measured "
        "2026-12-07: 37 MB, 2181 files, and the cache IS the design -- without "
        "it every run pays a full build of an older commit"),
    "verse_layer_probe_root": (
        "written by src/verse/layer_probe.c, which uses the RELATIVE path "
        "`verse_layer_probe_root`, so the landing place is whatever CTest's "
        "working directory is -- build/ by default.  The same directory also "
        "appears at the repository root for the same reason"),
    "universe": (
        "the same shape as verse_layer_probe_root: a relative path a probe "
        "writes into, landing wherever the test runs"),
    "literal-resolve.log": (
        "a log written by src/platform/literal_resolve_probe.c while it runs"),
    "bindings": (
        "output directory of the bindgen step; `tools/bindgen.test.py` and the "
        "bridge build read and write it"),
    "bridge": (
        "output directory of the bridge build (src/bridge/), 2.4 MB"),
    "wasm_probe.wasm": (
        "produced by the wasm probe's compile step"),
    "dsh-verse": (
        "the default Verse layer root for the dsh-inimerse plugin "
        "(`join(cfg.buildDir, 'dsh-verse')`); a layer needs a directory"),
    "libinimerse_platform.a": (
        "a static library CMake builds as a target but links rather than runs, "
        "so it has no `add_executable` line to be found by"),
    "libgetaddrinfo_log_preload.so": (
        "a preload shim built for a specific test; see its compile line"),
    "libslowdns_preload.so": (
        "a preload shim built for the slow-DNS test"),
    ".gate.lock": (
        "the gate's own flock file (`tools/gate.sh`): it must live somewhere "
        "the two runs agree on, and build/ is the shared domain it guards"),
}

# Exemptions that match a PREFIX, for names that carry a variable part.
# Measured 2026-12-07 (§10.338): the census reported the gate's own
# `.gate-stage-<slug>.log` as an orphan -- `tools/gate.sh` writes it with
# `mktemp "$BUILD_DIR/.gate-stage-XXXXXX.log"` and KEEPS it when a stage fails,
# so a failed gate run leaves one behind by design.  A name-keyed table cannot
# hold it, because the slug changes with the stage.
EXEMPT_PREFIXES = {
    ".gate-stage-": (
        "a kept stage log: `tools/gate.sh` mktemp's `.gate-stage-XXXXXX.log` "
        "and renames it to `.gate-stage-<slug>.log` on failure, so the next "
        "reader can see what the failed stage printed"),
}


def declarations(cmake_text: str):
    """(targets, make_directories, configured_files) declared in CMakeLists."""
    targets = set(re.findall(r"add_executable\(\s*([A-Za-z_0-9-]+)", cmake_text))
    made = {os.path.basename(p.strip().rstrip(")"))
            for p in re.findall(r"file\(MAKE_DIRECTORY\s+([^)]+)\)", cmake_text)}
    configured = {
        os.path.basename(path.strip())
        for path in re.findall(
            r"configure_file\([^)]*\$\{CMAKE_BINARY_DIR\}/([^)\s\"]+)",
            cmake_text)}
    return targets, made, configured


def classify(entries, targets, made, configured=None):
    """{entry: origin} for every entry, origin in the known kinds."""
    configured = configured or set()
    out = {}
    for name in entries:
        if name in CMAKE_FILES:
            out[name] = "cmake-configured"
        elif name in targets or (name.endswith(".exe")
                                 and name[:-4] in targets):
            out[name] = "declared-target"
        elif name in configured:
            out[name] = "cmake-configured"
        elif name in made:
            out[name] = "cmake-MAKE_DIRECTORY"
        elif name in EXEMPT or any(name.startswith(p) for p in EXEMPT_PREFIXES):
            out[name] = "exempt"
        else:
            out[name] = "ORPHAN"
    return out


# Directories under build/ whose children are keyed by a value the CALLER picks.
# Every new key adds a directory that nothing removes, so the count is a
# reading about growth rather than about ownership (§10.339's honest bound:
# "an existing entry that grows unwanted files inside it is invisible here,
# because the census classifies by top-level ownership").
#
# Measured 2026-12-07 (§10.340): `build/dsh-verse/verse/` and
# `build/verse_layer_probe_root/verse/` are both verse-id keyed -- creating
# `/tmp/gv alpha` and `/tmp/gv beta` through `inim-client` leaves `alpha/` and
# `beta/` side by side and nothing removes either.  The bound below is what the
# tree needs today: ONE verse per root, because the probe uses the fixed id
# `main` and the plugin's verifier uses `verify`.
# The tuple is (bound, note, children to ignore).  An ignored child is one whose
# own growth rule is different: `_cache/` is content-addressed, so it is bounded
# by the number of distinct packages rather than by the number of runs, and
# counting it here would report a cache as if it were a leak.
GROWTH_DIRS = {
    os.path.join("dsh-verse", "verse"): (
        1, "the plugin's default layer root; ids are caller-chosen, so this "
           "count is unbounded by construction -- today only `verify`", ()),
    os.path.join("verse_layer_probe_root", "verse"): (
        1, "src/verse/layer_probe.c uses the fixed id `main` and removes its "
           "files; more than one child means something else is writing here",
        ()),
    # `build/universe/<id>/` -- one directory per verse id, and the same shape
    # as dsh-verse.  Measured 2026-12-07 (§10.341): `home_dir()` in
    # src/mod/verse_dist_mod.c falls back to the EXECUTABLE'S OWN DIRECTORY
    # (`build/`) when INIMERSE_HOME is unset, and `mk_universe_dir(id)` then
    # creates `<home>/universe/<id>/`.  So every verse id a manual run or a test
    # that forgot the override installs leaves a directory that nothing removes.
    #
    # `_cache/` is NOT in this table on purpose: a cached asset is named by its
    # own sha256 (verified: the file name equals `sha256sum` of its content), so
    # caching the same bytes twice cannot add a file.  It is bounded by the
    # number of DISTINCT packages, not by the number of runs.
    os.path.join("universe"): (
        1, "<id>/ per verse id (home_dir() falls back to the executable's own "
           "directory); `_cache/` is excluded because it is content-addressed",
        ("_cache",)),
}


# Directories whose children are bounded by an ENUMERATION the tree declares --
# not by a bound someone picked.  The difference matters: a hand-written bound
# says "we chose 1"; these say "the program can only emit these names".
#
# Measured 2026-12-07 (§10.342): `tools/bindgen.py` takes
# `--language choices=["c","c++","java","python"]`, so `build/bindings/<lang>/`
# cannot acquire a fifth child without someone editing that list.  The reading
# below RE-READS the choices from bindgen.py rather than restating them, so the
# census and the generator cannot drift apart.
ENUM_DIRS = {
    os.path.join("bindings"): {
        "source": os.path.join("tools", "bindgen.py"),
        "pattern": r'--language"[^)]*choices=\[([^\]]+)\]',
        "why": "one child per --language, and --language is an argparse "
               "choices= list, so a fifth directory needs an edit to that list",
    },
}


# A fifth kind of bound, and the opposite of growth: an artifact whose NAME is a
# function of the ENVIRONMENT.  Same environment twice means the same file name,
# so a rebuild OVERWRITES rather than accumulates -- bounded by construction, and
# checkable by re-deriving the name.
#
# Measured 2026-12-07 (§10.343): `tools/xlang_python_bridge.test.py`'s
# `wheel_tag()` builds the tag from `sys.version_info` and
# `sysconfig.get_platform()`, so `inimerse-0.5.2-cp314-cp314-linux_x86_64.whl`
# is reproducible HERE and would be a different single file on a different
# interpreter -- never a second file beside this one on the same interpreter.
ENV_DERIVED = {
    os.path.join("bridge"): {
        "source": os.path.join("tools", "xlang_python_bridge.test.py"),
        # The pattern must pin the SOURCE of the numbers, not just the shape of
        # the line.  Measured 2026-12-07 (§10.343): a variant that wrote
        # `major, minor = 3, 11` matched a shape-only pattern, so the reading
        # stayed green while the name had stopped being derived from the
        # interpreter at all.
        "pattern": r'major, minor = sys\.version_info\[:2\][\s\S]{0,200}?'
                   r'cp = "cp%d%d" % \(major, minor\)',
        "why": "the wheel name is version_tag/cp/plat from sysconfig; a second "
               "build in the same environment overwrites the first",
    },
}


def env_derived_names(build_dir: str = None) -> list:
    """[(rel, ok, detail)] -- is every artifact name re-derivable from THIS env?

    Two questions, and the second is the one that makes this a reading rather
    than a claim about the producer's source:

      SOURCE   does the producer still compute its tag from sys.version_info?
      ACTUAL   do the files present carry exactly the tag THIS interpreter would
               produce?  A wheel left behind by a different interpreter would
               name a tag this one cannot regenerate -- a stale artifact that
               will never be overwritten here.
    """
    import sysconfig
    build_dir = build_dir or os.path.join(REPO_ROOT, "build")
    major, minor = sys.version_info[:2]
    cp = "cp%d%d" % (major, minor)
    plat = sysconfig.get_platform().replace("-", "_").replace(".", "_")
    out = []
    for rel, spec in sorted(ENV_DERIVED.items()):
        try:
            with open(os.path.join(REPO_ROOT, spec["source"]),
                      encoding="utf-8", errors="replace") as fh:
                source = fh.read()
        except OSError:
            out.append((rel, False, spec["why"] + " (the producer is gone)"))
            continue
        if not re.search(spec["pattern"], source):
            out.append((rel, False, "the producer no longer derives its tag "
                                    "from the interpreter"))
            continue
        # ACTUAL: every artifact here must be one THIS environment can
        # regenerate.  Three shapes, three rules, because the three carry the
        # environment in three different places -- and one of them does not
        # carry it at all (§10.344):
        #
        #   *.whl              contains "-<cp>-<cp>-" and the platform string
        #   inimerse<EXT>.so   ends with EXT_SUFFIX from sysconfig
        #   *.jar              NO tag -- a constant name, so a rebuild overwrites
        #
        # The .jar is the interesting one: it is bounded by being a CONSTANT, not
        # by being derived.  Reporting it as "not derived" would be wrong; the
        # reading is "either derived from this environment, or a constant that
        # overwrites every time".
        path = os.path.join(build_dir, rel)
        ext_suffix = sysconfig.get_config_var("EXT_SUFFIX") or ".so"
        stale, unknown = [], []
        try:
            for name in sorted(os.listdir(path)):
                if name.endswith(".whl"):
                    if ("-%s-%s-" % (cp, cp)) not in name or plat not in name:
                        stale.append(name)
                elif name.startswith("inimerse") and (
                        name.endswith(".so") or name.endswith(".pyd")):
                    if not name.endswith(ext_suffix):
                        stale.append(name)
                elif name.endswith(".jar"):
                    continue            # constant name: overwrites, cannot go stale
                elif name.startswith("lib") and name.endswith(".so"):
                    # A CMake SHARED library (`add_library(inimerse_bridge
                    # SHARED ...)`): CMake fixes the name, so it carries no
                    # interpreter tag and a rebuild overwrites it.  Same
                    # category as the .jar -- bounded by being CONSTANT.
                    continue
                else:
                    unknown.append(name)
        except OSError:
            pass
        if stale:
            out.append((rel, False, "artifact(s) name a tag this interpreter "
                                    "cannot regenerate: " + ", ".join(stale)))
        elif unknown:
            out.append((rel, False, "artifact(s) this reading has no rule for: "
                                    + ", ".join(unknown)))
        else:
            out.append((rel, True, spec["why"]))
    return out


# Artifacts whose NAME cannot go stale (a constant name, so a rebuild
# overwrites) can still be STALE BY CONTENT: an artifact older than a source it
# is built from means the build never ran after that source changed.  The name
# reading in ENV_DERIVED cannot see this -- that is exactly what §10.344's
# honest bound (1) said.
#
# Measured 2026-12-08 (§10.345): comparing an artifact to CMakeLists.txt is the
# WRONG comparison and I tried it first -- all four artifacts are older than
# CMakeLists.txt simply because a comment was added there and no rebuild was
# needed.  The comparison that carries information is artifact vs ITS OWN
# sources, which is what CMake's DEPENDS is supposed to guarantee.  Measured on
# this tree: all three are fresh (the newest source is 0-1 s older), so the
# dependency graph is holding -- and now something checks instead of trusting.
SOURCE_PAIRS = {
    os.path.join("bridge", "InimerseBridge.jar"): (
        [os.path.join("build", "bindings", "java", "InimerseBridge.java"),
         os.path.join("src", "bridge", "InimerseBridgeMain.java")],
        "jar: classes come from the generated facade plus InimerseBridgeMain"),
    os.path.join("bridge", "libinimerse_bridge.so"): (
        [os.path.join("src", "bridge", "bridge_abi.c"),
         os.path.join("src", "bridge", "bridge_jni.c"),
         os.path.join("build", "bindings", "c", "inimerse_bridge.h")],
        "the JNI/ABI shared library: two .c files and the generated header"),
    # Deliberately NOT listed: the CPython extension's own sources are
    # `src/bridge/inimerse_extension.c` plus the generated header, and shipping a
    # row with an empty source list would be a row that checks nothing while
    # printing a verdict (measured 2026-12-08 -- my first version did exactly
    # that and printed `no-sources-named`, which reads like a result).
}


# The dependency graph is only as good as the CONFIGURE that wrote it.  A graph
# older than the CMakeLists.txt it came from describes a tree that no longer
# exists -- and every reading below would then be green about the wrong edges.
#
# `CMakeFiles/cmake.check_cache` is the marker CMake itself uses for this: its
# first line is "This file is generated by cmake for dependency checking of the
# CMakeCache.txt file".  Measured 2026-12-08 (§10.347): after editing
# CMakeLists.txt and NOT reconfiguring, the marker was 509 s older and the
# per-target build.make files were 9 DAYS older -- but an old build.make is
# normal (CMake only rewrites a target whose inputs changed), so the individual
# files cannot answer this.  The configure marker can.
CONFIGURE_MARKER = os.path.join("CMakeFiles", "cmake.check_cache")


def graph_freshness(build_dir: str, cmake_path: str = CMAKE) -> tuple:
    """("fresh"|"stale"|"unknown", detail) -- is the graph about THIS CMakeLists?

    The first version compared MTIMES, and it was wrong in the direction that
    matters: `git commit` rewrites a tracked file's mtime without changing a
    byte, so every commit made the graph look stale.  Measured 2026-12-08
    (§10.347): after reconfiguring and committing, the reading immediately said
    "CMakeLists.txt is 496s newer" while `git diff HEAD~1 -- CMakeLists.txt` was
    empty -- the content had not moved.

    So the question is a CONTENT question: CMake records the CMakeLists.txt it
    configured from in `CMakeFiles/CMakeConfigureLog.yaml`-adjacent state, but
    the robust and cheap form is to hash the file and compare with the hash
    stored beside the marker on the last configure.  When no stored hash exists
    (a tree configured by an older version of this tool), the mtime comparison
    is the fallback -- and the detail says which rule answered, because a reader
    must be able to tell them apart.
    """
    import hashlib
    marker = os.path.join(build_dir, CONFIGURE_MARKER)
    stamp = marker + ".cmakelists.sha256"
    try:
        with open(cmake_path, "rb") as fh:
            current = hashlib.sha256(fh.read()).hexdigest()
    except OSError as error:
        return "unknown", "cannot read CMakeLists.txt: %s" % error
    try:
        with open(stamp, encoding="utf-8") as fh:
            recorded = fh.read().strip()
    except OSError:
        recorded = ""
    if recorded:
        if recorded != current:
            return ("stale",
                    "CMakeLists.txt content changed since the last configure "
                    "(sha256 %s -> %s) -- the graph describes a tree that no "
                    "longer exists" % (recorded[:12], current[:12]))
        return "fresh", ("CMakeLists.txt content is unchanged since the last "
                         "configure (sha256 %s)" % current[:12])
    # No recorded hash.  This used to fall back to mtime and report "fresh"
    # whenever the marker happened to be newer -- measured 2026-12-08 (§10.348),
    # deleting the record file produced exactly that: "no content hash
    # recorded; the marker is newer than CMakeLists.txt", fresh, rc=0.  So if
    # CMake ever stopped writing the record, the criterion would silently
    # degrade from a content question back to a timestamp question and keep
    # saying fresh.  A reading that cannot see what it grades does not get to
    # pass: the absence is reported as unknown, which reddens.
    return ("unknown",
            "no configure-time record of CMakeLists.txt (%s is missing or "
            "empty) -- CMakeLists.txt is supposed to write it with "
            "file(SHA256) on every configure, so its absence means the "
            "configure wrote nothing and this criterion cannot grade the graph"
            % os.path.basename(stamp))


def record_graph_freshness(build_dir: str, cmake_path: str = CMAKE) -> bool:
    """Store the CMakeLists hash beside the marker.

    CMakeLists.txt does this itself now, on every configure, with file(SHA256)
    plus file(WRITE).  This function survives as the fixture builder for the
    self-check: a test that had to run a full cmake to get a record could not
    exercise the fresh/stale/absent branches cheaply, and it is also what makes
    the "CMake stopped writing the record" case testable at all.

    There is deliberately NO command-line entry point: an entry point is a step
    a human must remember, and §10.347 measured what that produces.
    """
    import hashlib
    stamp = os.path.join(build_dir, CONFIGURE_MARKER) + ".cmakelists.sha256"
    try:
        with open(cmake_path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        with open(stamp, "w", encoding="utf-8") as fh:
            fh.write(digest + "\n")
        return True
    except OSError:
        return False


def build_make_rules(build_dir: str) -> dict:
    """{target: [deps]} read from CMake's own build.make files.

    Why this replaces a hand-written source list (§10.345's bound (4)): measured
    2026-12-08, the hand-written list for `libinimerse_bridge.so` named THREE
    sources while CMake's graph names FIFTY-EIGHT -- the whole
    `inimerse_engine` object set is linked into it.  A changed `src/vm/vm.c`
    makes that .so stale and the hand list could not see it.  The graph is also
    the one thing that cannot drift from the build, because the build wrote it.
    """
    rules = {}
    pattern = os.path.join(build_dir, "CMakeFiles", "*.dir", "build.make")
    import glob as _glob
    for path in _glob.glob(pattern):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    m = re.match(r"^([A-Za-z0-9_./-]+):\s+(\S+)\s*$", line)
                    if m:
                        rules.setdefault(m.group(1), []).append(m.group(2))
        except OSError:
            continue
    return rules


def source_of_object(dep: str) -> str:
    """`CMakeFiles/X.dir/src/a/b.c.o` -> `src/a/b.c`."""
    stripped = re.sub(r"^CMakeFiles/[^/]+\.dir/", "", dep)
    return stripped[:-2] if stripped.endswith(".o") else stripped


def graph_staleness(build_dir: str, targets, rules=None) -> list:
    """[(target, verdict, detail)] using the BUILD's own dependency edges.

    Follows one level of stamp indirection (`jar -> javac.stamp -> sources`),
    because that is how CMake records a two-step custom command.
    """
    rules = rules if rules is not None else build_make_rules(build_dir)
    out = []
    for target in targets:
        path = os.path.join(build_dir, target)
        if not os.path.exists(path):
            out.append((target, "absent", "no such artifact"))
            continue
        deps = rules.get(target, [])
        if not deps:
            out.append((target, "no-rule", "CMake recorded no edge for it"))
            continue
        sources, stamps = [], []
        for dep in deps:
            if dep.endswith(".o"):
                sources.append(source_of_object(dep))
            elif dep.endswith(".stamp"):
                stamps.append(dep)
            elif not dep.endswith((".make", ".ts", ".txt", ".a")):
                sources.append(dep)
        # one level of stamp indirection
        for stamp in stamps:
            for dep in rules.get(stamp, []):
                clean = dep.lstrip("/").replace(REPO_ROOT + "/", "")
                sources.append(clean)
        present = []
        for src in sources:
            # build.make lives INSIDE build/, so a relative dependency is
            # relative to build/ -- not to the repository root and not to the
            # cwd.  Measured 2026-12-08: resolving `bindings/java/
            # InimerseBridge.java` against the repo root reported the jar as
            # "no sources exist" while the file was right there under build/.
            # Three bases, and the ORDER matters because the two dependency
            # shapes name paths from different roots (measured 2026-12-08):
            #   an `.o` dep reduces to a REPO-relative source (`src/vm/vm.c`)
            #   a stamp's dep is BUILD-relative (`bindings/java/X.java`)
            # Trying only one base reported "no sources exist" for the other
            # shape while the file was there.
            for candidate in (os.path.join(REPO_ROOT, src),
                              os.path.join(build_dir, src), src):
                if os.path.exists(candidate):
                    present.append((src, os.path.getmtime(candidate)))
                    break
        if not present:
            out.append((target, "no-sources",
                        "the graph names %d dep(s) and none exist on disk"
                        % len(sources)))
            continue
        artifact_m = os.path.getmtime(path)
        newest_src, newest_m = max(present, key=lambda x: x[1])
        if newest_m > artifact_m + 1:
            out.append((target, "STALE",
                        "newer source %s by %ds (graph has %d dep(s))"
                        % (newest_src, int(newest_m - artifact_m), len(sources))))
        else:
            out.append((target, "fresh",
                        "%d dep(s) from CMake's graph, newest source %s"
                        % (len(sources), newest_src)))
    return out


def staleness_readings(build_dir: str, repo_root: str = REPO_ROOT) -> list:
    """[(rel, verdict, detail)] -- is an artifact older than its own sources?"""
    out = []
    for rel, (sources, why) in sorted(SOURCE_PAIRS.items()):
        path = os.path.join(build_dir, rel)
        if not os.path.exists(path):
            # a prefix key may name a family; find the members
            parent = os.path.dirname(path) or build_dir
            base = os.path.basename(rel)
            try:
                members = [os.path.join(parent, n) for n in os.listdir(parent)
                           if n.startswith(base)]
            except OSError:
                members = []
            if not members:
                out.append((rel, "absent", why))
                continue
            path = sorted(members)[0]
        if not sources:
            out.append((rel, "no-sources-named", why))
            continue
        present = []
        for source in sources:
            if source.startswith("build" + os.sep):
                source_path = os.path.join(build_dir, source[len("build" + os.sep):])
            else:
                source_path = os.path.join(repo_root, source)
            if os.path.exists(source_path):
                present.append((source, os.path.getmtime(source_path)))
        if not present:
            out.append((rel, "sources-missing",
                        why + " (none of its named sources exist)"))
            continue
        artifact_m = os.path.getmtime(path)
        newest_src, newest_m = max(present, key=lambda x: x[1])
        if newest_m > artifact_m + 1:      # 1 s of filesystem slack
            out.append((rel, "STALE",
                        "newer source %s by %ds" % (newest_src,
                                                    int(newest_m - artifact_m))))
        else:
            out.append((rel, "fresh", why))
    return out


def enum_children(build_dir: str, repo_root: str = REPO_ROOT) -> list:
    """[(rel, children, declared, note)] -- children vs the enum they come from."""
    out = []
    for rel, spec in sorted(ENUM_DIRS.items()):
        path = os.path.join(build_dir, rel)
        try:
            with open(os.path.join(repo_root, spec["source"]),
                      encoding="utf-8", errors="replace") as fh:
                source = fh.read()
        except OSError:
            out.append((rel, [], None, spec["why"] + " (the generator is gone)"))
            continue
        match = re.search(spec["pattern"], source)
        declared = set()
        if match:
            declared = {t.strip().strip("'\"") for t in match.group(1).split(",")
                        if t.strip()}
        try:
            children = sorted(n for n in os.listdir(path)
                              if os.path.isdir(os.path.join(path, n)))
        except OSError:
            children = []
        out.append((rel, children, declared, spec["why"]))
    return out


def growth_readings(build_dir: str) -> list:
    """[(path, children, bound, note)] for every watched directory."""
    out = []
    for rel, (bound, note, ignore) in sorted(GROWTH_DIRS.items()):
        path = os.path.join(build_dir, rel)
        if not os.path.isdir(path):
            out.append((rel, 0, bound, note + " (directory absent)"))
            continue
        try:
            children = [n for n in os.listdir(path)
                        if os.path.isdir(os.path.join(path, n))
                        and n not in ignore]
        except OSError:
            children = []
        out.append((rel, len(children), bound, note))
    return out


def file_counts(build_dir: str) -> dict:
    """How many files sit below each top-level entry.

    §10.338's census asks about the 63 TOP-LEVEL entries; its honest bound said
    the 1438 files BELOW them "have no per-file policy".  This is the reading
    that answers it: measured 2026-12-07 (§10.339), 3182 files in total --
    3131 below accounted-for entries and 51 at the top -- and every one of them
    falls under a top-level entry that already has an owner.  So the second
    level needs no new rule; it needs the number, so that a future entry that
    grows without an owner is visible as a count and not only as a name.
    """
    out = {}
    for name in sorted(os.listdir(build_dir)):
        path = os.path.join(build_dir, name)
        if not os.path.isdir(path):
            out[name] = 0
            continue
        n = 0
        for _root, _dirs, files in os.walk(path):
            n += len(files)
        out[name] = n
    return out


def scan(build_dir: str = None, cmake_text: str = None):
    """(classification, orphans) or (None, None) if the tree cannot be read."""
    build_dir = build_dir or str(find_build_dir(REPO_ROOT))
    if not os.path.isdir(build_dir):
        return None, None
    try:
        entries = sorted(os.listdir(build_dir))
    except OSError:
        return None, None
    if cmake_text is None:
        try:
            with open(CMAKE, encoding="utf-8", errors="replace") as fh:
                cmake_text = fh.read()
        except OSError:
            return None, None
    targets, made, configured = declarations(cmake_text)
    result = classify(entries, targets, made, configured)
    orphans = [name for name, origin in result.items() if origin == "ORPHAN"]
    return result, orphans


def self_test() -> int:
    """The classifier on a synthetic tree, one case per origin."""
    cmake = (
        "add_executable(inimerse src/main.c)\n"
        "add_executable(aot-mir src/compilation/aot_mir_tool.c)\n"
        "file(MAKE_DIRECTORY ${CMAKE_BINARY_DIR}/range_meta_sandbox)\n"
        "configure_file(app.rc.in ${CMAKE_BINARY_DIR}/generated.rc @ONLY)\n"
    )
    cases = [
        ("a declared target is accounted for", "inimerse", "declared-target"),
        ("a declared Windows executable is accounted for",
         "inimerse.exe", "declared-target"),
        ("a configure_file output is accounted for",
         "generated.rc", "cmake-configured"),
        ("a CMake file is accounted for", "CMakeCache.txt", "cmake-configured"),
        ("a MAKE_DIRECTORY is accounted for", "range_meta_sandbox",
         "cmake-MAKE_DIRECTORY"),
        ("an exempted orphan is exempt", "p1-baseline", "exempt"),
        ("a prefix-exempted log is exempt",
         ".gate-stage-ctest-expect-280.log", "exempt"),
        ("an unlisted name is an ORPHAN", "mystery-artifact", "ORPHAN"),
    ]
    targets, made, configured = declarations(cmake)
    red = 0
    # A suite that runs no classifier cases reports success by arithmetic alone
    # (docs/STATUS.md 10.293).  `check_empty_suites` empties THIS table and
    # requires the tool's own verdict line to say FAIL; without this guard the
    # emptied run printed `cases=5|red=0|verdict=PASS` -- five, because the
    # other checks still ran -- and that census names it BROKEN ("the probe's
    # edit, not the tool's verdict").  Measured 2026-12-07 (§10.340).
    if not cases:
        print("BUILD-ORPHAN-SELFTEST|RED|case=no-classifier-cases|"
              "expected=at-least-one|got=0|verdict=FAIL")
        red += 1
    for label, name, want in cases:
        got = classify([name], targets, made, configured).get(name)
        ok = got == want
        red += 0 if ok else 1
        print("BUILD-ORPHAN-SELFTEST|%s|want=%s|got=%s|verdict=%s"
              % ("case" if ok else "RED", want, got, "PASS" if ok else "FAIL"))
        print("     %s" % label)

    # The second-level reading: a top-level entry with files below it, and one
    # ORPHAN with files below it, must be counted apart.  Without this a census
    # that reported "0 files below an ORPHAN" by reading nothing would pass.
    import tempfile as _tf
    with _tf.TemporaryDirectory() as _bd:
        os.makedirs(os.path.join(_bd, "inimerse.dir"))
        for i in range(3):
            open(os.path.join(_bd, "inimerse.dir", "f%d.o" % i), "w").close()
        os.makedirs(os.path.join(_bd, "mystery"))
        for i in range(2):
            open(os.path.join(_bd, "mystery", "g%d" % i), "w").close()
        # a watched growth directory: one child is at bound, two is over
        os.makedirs(os.path.join(_bd, "dsh-verse", "verse", "only"))
        g1 = growth_readings(_bd)
        dsh = [r for r in g1 if r[0].startswith("dsh-verse")][0]
        os.makedirs(os.path.join(_bd, "dsh-verse", "verse", "second"))
        g2 = growth_readings(_bd)
        dsh2 = [r for r in g2 if r[0].startswith("dsh-verse")][0]
        extra_checks = [
            ("a watched directory at its bound is not over",
             dsh[1] == 1 and dsh[1] <= dsh[2]),
            ("a second child puts it over the bound",
             dsh2[1] == 2 and dsh2[1] > dsh2[2]),
        ]
        counts = file_counts(_bd)
        cls = classify([], set(), set())
        # NOTE the shape: a MULTI-LINE `X += [ ... ]` cannot survive a tool that
        # deletes lines starting with `X +=` -- it removes the opening line and
        # leaves the body as orphans, and the resulting IndentationError is the
        # probe's edit rather than this file's verdict (docs/STATUS.md §10.340,
        # measured: check_empty_suites reported this tool as "ended on a Python
        # error" for exactly that reason).  A one-line += keeps the body on the
        # same line, so deleting it deletes the whole thing.
        # No `+=` at all: a tool that empties tables deletes every line starting
        # with `<table> +=`, and a multi-line body left behind is an
        # IndentationError (docs/STATUS.md §10.340).  Building the list here and
        # extending ONCE is the shape that survives both edits.
        # the ignore field: a content-addressed cache must not count toward the
        # id-keyed bound, while a second PACKAGE must
        os.makedirs(os.path.join(_bd, "universe", "testpkg"))
        os.makedirs(os.path.join(_bd, "universe", "_cache"))
        g3 = [r for r in growth_readings(_bd) if r[0] == "universe"][0]
        os.makedirs(os.path.join(_bd, "universe", "secondpkg"))
        g4 = [r for r in growth_readings(_bd) if r[0] == "universe"][0]
        more = [("a directory's files are counted",
                 counts.get("inimerse.dir") == 3),
                ("an empty top-level entry counts zero",
                 counts.get("nothing-here", 0) == 0),
                ("_cache is excluded from the id-keyed count",
                 g3[1] == 1 and g3[1] <= g3[2]),
                ("a second PACKAGE is not excluded",
                 g4[1] == 2 and g4[1] > g4[2])]
        # The enum-bounded reading, exercised on a fixture whose generator the
        # test writes: the declared list must come FROM that file, so shrinking
        # it must change the verdict.  A hardcoded copy of the language list
        # would pass the first control and fail the second.
        os.makedirs(os.path.join(_bd, "bindings", "c"))
        os.makedirs(os.path.join(_bd, "bindings", "java"))
        gen_dir = os.path.join(_bd, "tools")
        os.makedirs(gen_dir)
        gen = os.path.join(gen_dir, "bindgen.py")

        def declared_in(tmp_dir, spec_source, text):
            os.makedirs(os.path.join(tmp_dir, os.path.dirname(spec_source)),
                        exist_ok=True)
            with open(os.path.join(tmp_dir, spec_source), "w",
                      encoding="utf-8") as fh:
                fh.write(text)
            saved = dict(ENUM_DIRS)
            try:
                ENUM_DIRS.clear()
                ENUM_DIRS[os.path.join("bindings")] = {
                    "source": spec_source,
                    "pattern": r'choices=\[([^\]]+)\]',
                    "why": "fixture",
                }
                return enum_children(_bd, repo_root=tmp_dir)
            finally:
                ENUM_DIRS.clear()
                ENUM_DIRS.update(saved)

        rows_both = declared_in(_bd, os.path.join("tools", "bindgen.py"),
                                'choices=["c","java"]\n')
        unlisted = [] if rows_both[0][2] is None else \
            [c for c in rows_both[0][1] if c not in rows_both[0][2]]
        rows_one = declared_in(_bd, os.path.join("tools", "bindgen.py"),
                               'choices=["c"]\n')
        unlisted_one = [] if rows_one[0][2] is None else \
            [c for c in rows_one[0][1] if c not in rows_one[0][2]]
        more.extend([
            ("a child listed by the generator is not unlisted", not unlisted),
            ("shrinking the generator's choices makes a child unlisted",
             unlisted_one == ["java"]),
        ])
        # The environment-derived reading, on a fixture: a producer that derives
        # its tag must be accepted, and one that HARDCODES it must not.
        os.makedirs(os.path.join(_bd, "bridge"))
        # the ACTUAL side needs a wheel carrying this interpreter's tag, or the
        # fixture reports "stale" for a reason the control is not testing
        import sysconfig as _sc
        _cp = "cp%d%d" % sys.version_info[:2]
        _plat = _sc.get_platform().replace("-", "_").replace(".", "_")
        open(os.path.join(_bd, "bridge",
                          "inimerse-0.5.2-%s-%s-%s.whl" % (_cp, _cp, _plat)),
             "w").close()
        env_src = os.path.join(_bd, "tools")
        os.makedirs(env_src, exist_ok=True)
        prod = os.path.join(env_src, "prod.py")
        saved_env = dict(ENV_DERIVED)
        # `env_derived_names()` reads the producer from REPO_ROOT; a fixture
        # producer lives in the fixture, so the root moves with it.  Measured
        # 2026-12-07: the first version of this control read the REAL repo's
        # tools/prod.py, which does not exist, and the control reported the
        # fixture as unreadable rather than testing what it meant to.
        saved_root = globals()["REPO_ROOT"]
        globals()["REPO_ROOT"] = _bd
        try:
            ENV_DERIVED.clear()
            ENV_DERIVED[os.path.join("bridge")] = {
                "source": os.path.join("tools", "prod.py"),
                "pattern": r'major, minor = sys\.version_info\[:2\]'
                           r'[\s\S]{0,200}?cp = "cp%d%d" % \(major, minor\)',
                "why": "fixture",
            }
            with open(prod, "w", encoding="utf-8") as fh:
                fh.write("major, minor = sys.version_info[:2]\n"
                         'cp = "cp%d%d" % (major, minor)\n')
            derived_ok = env_derived_names(_bd)[0][1]
            with open(prod, "w", encoding="utf-8") as fh:
                fh.write("major, minor = 3, 11\n"
                         'cp = "cp%d%d" % (major, minor)\n')
            hardcoded = env_derived_names(_bd)[0][1]
        finally:
            ENV_DERIVED.clear()
            ENV_DERIVED.update(saved_env)
            globals()["REPO_ROOT"] = saved_root
        # The three artifact shapes and the one that has NO tag.  Each case gets
        # its OWN fixture: writing them all into one directory let the first
        # control's files decide the second control's verdict (measured
        # 2026-12-07 -- the constant-name control came back False because a
        # stale .so from the previous case was still present).
        import tempfile as _tf2
        _ext = _sc.get_config_var("EXT_SUFFIX") or ".so"

        def shape_case(extra):
            root = _tf2.mkdtemp(prefix="shape-")
            os.makedirs(os.path.join(root, "bridge"))
            os.makedirs(os.path.join(root, "tools"))
            with open(os.path.join(root, "tools", "prod.py"), "w",
                      encoding="utf-8") as fh:
                fh.write("major, minor = sys.version_info[:2]\n"
                         'cp = "cp%d%d" % (major, minor)\n')
            base = ["inimerse-0.5.2-%s-%s-%s.whl" % (_cp, _cp, _plat),
                    "inimerse" + _ext, "InimerseBridge.jar",
                    "libinimerse_bridge.so"]
            for name in base + list(extra):
                open(os.path.join(root, "bridge", name), "w").close()
            saved_e2 = dict(ENV_DERIVED)
            saved_r2 = globals()["REPO_ROOT"]
            try:
                ENV_DERIVED.clear()
                ENV_DERIVED[os.path.join("bridge")] = {
                    "source": os.path.join("tools", "prod.py"),
                    "pattern": r'major, minor = sys\.version_info\[:2\]'
                               r'[\s\S]{0,200}?cp = "cp%d%d" % \(major, minor\)',
                    "why": "fixture",
                }
                globals()["REPO_ROOT"] = root
                return env_derived_names(root)[0][1]
            finally:
                ENV_DERIVED.clear()
                ENV_DERIVED.update(saved_e2)
                globals()["REPO_ROOT"] = saved_r2

        shapes_ok = shape_case([])
        stale_so = shape_case(["inimerse.cpython-311-x86_64-linux-gnu.so"])
        unruled = shape_case(["mystery.bin"])
        # The staleness reading, on a fixture with a controlled clock: the same
        # artifact must be FRESH when its source is older and STALE when it is
        # newer.  Without the second, a reading that answered "fresh" always
        # would pass the first.
        import time as _tm
        sroot = _tf2.mkdtemp(prefix="staleness-")
        os.makedirs(os.path.join(sroot, "build", "bridge"))
        os.makedirs(os.path.join(sroot, "src"))
        art = os.path.join(sroot, "build", "bridge", "x.jar")
        src = os.path.join(sroot, "src", "x.java")
        open(src, "w").close()
        open(art, "w").close()
        old_pair = dict(SOURCE_PAIRS)
        try:
            SOURCE_PAIRS.clear()
            SOURCE_PAIRS[os.path.join("bridge", "x.jar")] = (
                [os.path.join("src", "x.java")], "fixture")
            _sm, _am = os.path.getmtime(src), os.path.getmtime(art)
            os.utime(src, (_sm - 50, _sm - 50))          # source older
            fresh_verdict = staleness_readings(os.path.join(sroot, "build"),
                                               repo_root=sroot)[0][1]
            os.utime(src, (_am + 50, _am + 50))          # source NEWER
            stale_verdict = staleness_readings(os.path.join(sroot, "build"),
                                               repo_root=sroot)[0][1]
        finally:
            SOURCE_PAIRS.clear()
            SOURCE_PAIRS.update(old_pair)
        # The GRAPH reading: a dependency CMake records that the hand list never
        # named must still make the artifact stale.  This is the whole point of
        # replacing the hand list -- 58 deps where it had 3.
        groot = _tf2.mkdtemp(prefix="graph-")
        os.makedirs(os.path.join(groot, "build", "CMakeFiles", "t.dir"))
        os.makedirs(os.path.join(groot, "src"))
        open(os.path.join(groot, "build", "bridge_artifact.bin"), "w").close()
        open(os.path.join(groot, "src", "deep.c"), "w").close()
        with open(os.path.join(groot, "build", "CMakeFiles", "t.dir",
                               "build.make"), "w", encoding="utf-8") as fh:
            fh.write("bridge_artifact.bin: CMakeFiles/t.dir/src/deep.c.o\n")
        # `graph_staleness` resolves relative deps against REPO_ROOT, so the
        # fixture has to BE the root while it runs (the same lesson the
        # env-derived control taught one section above).
        _saved_root3 = globals()["REPO_ROOT"]
        globals()["REPO_ROOT"] = groot
        rules_fix = build_make_rules(os.path.join(groot, "build"))
        art_m = os.path.getmtime(os.path.join(groot, "build",
                                              "bridge_artifact.bin"))
        os.utime(os.path.join(groot, "src", "deep.c"), (art_m - 50, art_m - 50))
        g_fresh = graph_staleness(os.path.join(groot, "build"),
                                  ["bridge_artifact.bin"], rules_fix)[0][1]
        os.utime(os.path.join(groot, "src", "deep.c"), (art_m + 50, art_m + 50))
        g_stale = graph_staleness(os.path.join(groot, "build"),
                                  ["bridge_artifact.bin"], rules_fix)[0][1]
        globals()["REPO_ROOT"] = _saved_root3
        # The configure-freshness reading: a marker newer than CMakeLists is
        # fresh, an older one is stale.  Both directions, on a fixture clock --
        # a reading that always answered "fresh" would pass the first alone.
        groot2 = _tf2.mkdtemp(prefix="graphage-")
        os.makedirs(os.path.join(groot2, "CMakeFiles"))
        cm_path = os.path.join(groot2, "CMakeLists.txt")
        mk_path = os.path.join(groot2, "CMakeFiles", "cmake.check_cache")
        open(cm_path, "w").close()
        open(mk_path, "w").close()
        # Three branches of the CONTENT rule.  The mtime fallback that stood
        # here is gone: §10.348 measured it answering "fresh" whenever the
        # marker happened to be newer, so a configure that stopped writing the
        # record would have degraded the criterion silently.
        _cm_m = os.path.getmtime(cm_path)
        os.utime(mk_path, (_cm_m + 60, _cm_m + 60))
        age_norecord = graph_freshness(groot2, cm_path)[0]   # no record at all
        record_graph_freshness(groot2, cm_path)
        age_fresh = graph_freshness(groot2, cm_path)[0]      # record matches
        os.utime(mk_path, (_cm_m - 60, _cm_m - 60))
        age_fresh_oldmtime = graph_freshness(groot2, cm_path)[0]
        os.utime(mk_path, (_cm_m + 60, _cm_m + 60))
        os.remove(cm_path)
        age_missing = graph_freshness(groot2, cm_path)[0]
        # CONTENT, not mtime: touching the file must stay fresh, changing a byte
        # must go stale.  This is the distinction the first version lost --
        # `git commit` rewrites mtime without changing content.
        open(cm_path, "w").write("add_executable(a b.c)\n")
        record_graph_freshness(groot2, cm_path)
        _now = os.path.getmtime(cm_path)
        os.utime(cm_path, (_now + 500, _now + 500))     # mtime only
        age_touched = graph_freshness(groot2, cm_path)[0]
        with open(cm_path, "a", encoding="utf-8") as fh:
            fh.write("# a real edit\n")                 # content changed
        age_edited = graph_freshness(groot2, cm_path)[0]
        more.extend([
            ("a matching configure record is fresh", age_fresh == "fresh"),
            # The mtime of the marker must not decide this: a correct record
            # with an old marker is still fresh, which is exactly what git
            # commit produces on every run.
            ("an old marker does not override a matching record",
             age_fresh_oldmtime == "fresh"),
            # No record is NOT a licence to fall back to mtime -- it is the
            # criterion saying it cannot grade the graph.
            ("no configure record is unknown, never fresh",
             age_norecord == "unknown"),
            ("a missing CMakeLists is unknown, not fresh",
             age_missing == "unknown"),
            ("a touched-but-unchanged CMakeLists is still fresh",
             age_touched == "fresh"),
            ("a one-byte edit makes the graph stale", age_edited == "stale"),
            ("a graph-recorded dependency older than the artifact is fresh",
             g_fresh == "fresh"),
            ("a graph-recorded dependency newer than the artifact is STALE",
             g_stale == "STALE"),
            ("an artifact newer than its source is fresh", fresh_verdict == "fresh"),
            ("an artifact older than its source is STALE", stale_verdict == "STALE"),
            ("a producer that derives its tag from the interpreter is accepted",
             derived_ok is True),
            ("a producer that HARDCODES the tag is not", hardcoded is False),
            ("a constant-named .jar and lib*.so are accepted", shapes_ok is True),
            ("a stale .so is not accepted", stale_so is False),
            ("an artifact with no rule is not accepted", unruled is False),
        ])
        extra_checks.extend(more)
    _ = cls

    # The reader, on the real tree: it must see the declared targets it already
    # knows about, or a classifier that found nothing would pass the cases above.
    result, orphans = scan()
    if result is None:
        print("BUILD-ORPHAN-SELFTEST|RED|case=the-reader-reads-build|got=None|verdict=FAIL")
        red += 1
    else:
        expected = "inimerse.exe" if os.name == "nt" else "inimerse"
        ok = expected in result and result[expected] == "declared-target"
        red += 0 if ok else 1
        print("BUILD-ORPHAN-SELFTEST|%s|case=the-reader-finds-a-known-target"
              "|got=%s|verdict=%s" % ("case" if ok else "RED",
                                      result.get(expected), "PASS" if ok else "FAIL"))
        print("     the reader attributes build/inimerse to its add_executable line")
    for label, ok in extra_checks:
        red += 0 if ok else 1
        print("BUILD-ORPHAN-SELFTEST|%s|%s|verdict=%s"
              % ("case" if ok else "RED", label, "PASS" if ok else "FAIL"))
    total = len(cases) + 1 + len(extra_checks)
    print("BUILD-ORPHAN-SELFTEST-VERDICT|cases=%d|red=%d|verdict=%s"
          % (total, red, "PASS" if red == 0 else "FAIL"))
    return 0 if red == 0 else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--build", default=None)
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    result, orphans = scan(args.build)
    if result is None:
        print("check_build_orphans: %s is not a build tree"
              % (args.build or os.path.join(REPO_ROOT, "build")), file=sys.stderr)
        return 2
    counts = {}
    for origin in result.values():
        counts[origin] = counts.get(origin, 0) + 1
    for name in orphans:
        print("BUILD-ORPHAN|%s|no add_executable, no CMAKE_FILES, no "
              "MAKE_DIRECTORY, and no exemption names it" % name)
    build = args.build or os.path.join(REPO_ROOT, "build")
    counts_by_file = file_counts(build)
    nested = sum(counts_by_file.values())
    flagged = sorted(((n, name) for name, n in counts_by_file.items()
                      if n and result.get(name) == "ORPHAN"), reverse=True)
    for n, name in flagged:
        print("BUILD-ORPHAN-FILES|%s|%d file(s) below an entry with no owner" % (name, n))
    growth = growth_readings(build)
    over = [(rel, n, bound, note) for rel, n, bound, note in growth if n > bound]
    for rel, n, bound, note in growth:
        print("BUILD-GROWTH|%s|children=%d|bound=%d%s"
              % (rel.replace(os.sep, "/"), n, bound,
                 "" if n <= bound else "|OVER"))
    for rel, n, bound, note in over:
        print("BUILD-GROWTH-OVER|%s|%d child(ren) against a bound of %d -- %s"
              % (rel.replace(os.sep, "/"), n, bound, note))
    print("check_build_orphans: %d top-level entr(y/ies); %d declared target(s), "
          "%d cmake-configured, %d cmake-MAKE_DIRECTORY, %d exempt, %d ORPHAN; "
          "%d file(s) below the top level, %d of them under an ORPHAN"
          % (len(result), counts.get("declared-target", 0),
             counts.get("cmake-configured", 0),
             counts.get("cmake-MAKE_DIRECTORY", 0), counts.get("exempt", 0),
             len(orphans), nested, sum(n for n, _ in flagged)))
    enum_rows = enum_children(build, REPO_ROOT)
    enum_over = []
    for rel, children, declared, why in enum_rows:
        bad = [] if declared is None else [c for c in children if c not in declared]
        if declared is None:
            bad = ["(the generator could not be read)"]
        print("BUILD-ENUM|%s|children=%s|declared=%s|%s"
              % (rel.replace(os.sep, "/"), ",".join(children) or "none",
                 ",".join(sorted(declared)) if declared is not None else "?",
                 "ok" if not bad else "UNLISTED:" + ",".join(bad)))
        if bad:
            enum_over.append((rel, bad))
    env_rows = env_derived_names(build)
    env_bad = [rel for rel, ok, _why in env_rows if not ok]
    for rel, ok, why in env_rows:
        print("BUILD-ENV-NAME|%s|%s|%s"
              % (rel.replace(os.sep, "/"),
                 "derived-from-environment" if ok else "STALE-OR-UNREADABLE", why))
    print("check_build_orphans: %d watched growth director(y/ies); %d over "
          "their bound; %d enum-bounded director(y/ies); %d with an unlisted child"
          % (len(growth), len(over), len(enum_rows), len(enum_over)))
    # The graph-driven reading replaced the hand-written source list (§10.346):
    # 58 deps for one .so where the hand list had 3.
    GRAPH_TARGETS = ["bridge/InimerseBridge.jar", "bridge/libinimerse_bridge.so"]
    graph_age, graph_note = graph_freshness(build)
    print("BUILD-GRAPH-AGE|%s|%s" % (graph_age, graph_note))
    graph_rows = graph_staleness(build, GRAPH_TARGETS)
    graph_bad = [t for t, v, _ in graph_rows if v == "STALE"]
    for target, verdict, detail in graph_rows:
        print("BUILD-GRAPH-STALE|%s|%s|%s" % (target, verdict, detail))
    stale_rows = staleness_readings(build, REPO_ROOT)
    stale_bad = [rel for rel, v, _ in stale_rows if v == "STALE"]
    for rel, verdict, detail in stale_rows:
        print("BUILD-STALE|%s|%s|%s"
              % (rel.replace(os.sep, "/"), verdict, detail))
    print("check_build_orphans: %d environment-derived name director(y/ies); "
          "%d whose producer could not be read" % (len(env_rows), len(env_bad)))
    print("check_build_orphans: %d artifact(s) compared against a HAND-WRITTEN "
          "source list; %d stale" % (len(stale_rows), len(stale_bad)))
    # The separator here is a period, not a semicolon, because `gated_run`
    # splits a --shape value on `;` (CMake list semantics) and this line is
    # pinned character by character.  Measured 2026-12-08: adding a `;` to the
    # pin turned it into two clauses and the regression reddened on clause 13.
    # Anything that is not an explicit "fresh" reddens: "unknown" means the
    # criterion could not grade the graph at all, and §10.348 measured that the
    # old form let exactly that case through with rc=0.
    print("check_build_orphans: the dependency graph is %s" % graph_age)
    print("check_build_orphans: %d artifact(s) compared against CMake's OWN "
          "dependency graph. %d stale" % (len(graph_rows), len(graph_bad)))
    if not result:
        print("check_build_orphans: no entries were read, so nothing was "
              "measured (docs/STATUS.md 10.293)", file=sys.stderr)
        return 2
    return 1 if (orphans or over or enum_over or env_bad or stale_bad
                  or graph_bad or graph_age != "fresh") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
