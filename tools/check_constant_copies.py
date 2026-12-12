#!/usr/bin/env python3
"""check_constant_copies.py -- a number that has a home has copies, and every
copy has to keep up.

WHY THIS EXISTS
---------------
A ceiling in this repository lives in ONE place -- a module-level integer
constant under `tools/` -- and the tree copies it into documents and into
assertions.  The copy is not the reader of the number: the number's reader
is the code.  A copy is a CLAIM, and a claim about a number that has moved
is false.

Measured 2026-12-08 (docs/STATUS.md 10.349): `tools/` holds 35 module-level
integer constants, and `docs/` spells 18 of them out in the assignment shape.
Seven of those eighteen sit inside code blocks, where they are snippets of a
source or of a run's output rather than claims about this tree.  One is an
environment override inside a command line, which sets the value for that one
run.  Two carry an observation marker naming the tree they were read on, and
they are checked against THAT tree -- a number read on a fixed tree does not
move when the tree moves.  The remaining eight are prose, and prose that
reads like a live claim has to agree with the home.

The count is not the point.  The point is WHERE the failure goes.  On the
night of 2026-12-08 a ceiling was moved from 14 to 15, and the self-check
that asserted the old value was not moved with it.  That one stale copy
reached three unrelated gates as three unrelated red tests, and NONE of the
three said "a number moved and a copy of it did not" -- each said something
about its own subsystem.  A census of where a number lives is what turns
that into one sentence.

THE RULE
--------

    A home is a module-level integer constant under `tools/`.
    A copy is a place that spells that name and a number.
    A copy must agree with its home -- unless it names the tree it was read
    on (a RECORD), or it is not a claim (a SNIPPET or an OVERRIDE).

Five shapes of copy, each with a reason:

  PROSE     the copy is a sentence about this tree.  It must agree with the
            home, or it must name the tree it was read on.

  RECORD    the line carries an observation marker naming a tree.  The copy
            is checked against THAT tree, not against HEAD: a number read
            on a fixed tree does not move when the tree moves.  This is the
            same discipline `tools/check_obs_markers.py` applies to line
            references, and it is the only shape in which a document may
            quote an older value without being wrong.

  SNIPPET   the copy sits inside a fenced block or an indented code block.
            It is a snippet of a source or of a run's output, not a claim
            about this tree.  The census PRINTS how many copies live here,
            so the exemption is visible rather than silent.

  OVERRIDE  the copy is an environment assignment inside a command line --
            the tree spells it `VAR=214 bash tools/gate.sh`.  It sets the
            value for that one run; it says nothing about the default.

  CONTROL   the copy is an assertion in the code: a call whose
            second-to-last argument is the home's NAME and whose last
            argument is an integer literal.  That is the shape a promise
            takes ("the promise is checked here as a promise"), and the
            tree has exactly four of them.

WHAT IT CANNOT SEE
------------------

  * Constants that live outside `tools/*.py` -- the gate's own `EXP_CTEST`,
    for instance -- have no home in this file's reading, so a copy of one of
    those is not seen here.  The scope is stated rather than widened.
  * A copy in `tools/` written in any other shape than CONTROL.  The tree
    has one call whose LAST argument is a home's name, and the two numbers
    in it are different quantities; a file that cannot tell them apart must
    not claim to.
  * Whether a copy is TRUE.  This file compares a copy with its home.  It
    does not check that the home is right.

Usage:
    python3 tools/check_constant_copies.py [--report] [--self-test]

Exit codes: 0 every copy agrees with its home, 1 one does not, 2 the census
measured nothing (no homes, or no copies) and therefore asserted nothing.
"""
from __future__ import annotations

import argparse
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPO_ROOT, "tools")
# The tree a marker names is always THIS repository, even when the files
# being read come from a fixture.  A fixture is not a git repository, so a
# marker inside one would resolve to nothing -- and a marker that resolves
# to nothing is not a record, it is prose, which is exactly the confusion
# this file exists to avoid.
GIT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# A home's name: the tree spells them in caps, and the census is about those.
NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
HEX_RE = re.compile(r"^[0-9a-f]{7,40}$")

# A copy: a home's name, an equals sign, a number.  The spaces are optional
# because the tree writes both `NAME = 6` and `NAME=6`.
COPY_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9_]*)\s*=\s*(\d+)(?![0-9])")

# The OVERRIDE shape, which is narrower than a copy: no space around the
# equals sign, then whitespace, then a command word.  A prose sentence that
# mentions a name and a number does not look like this.
OVERRIDE_RE = re.compile(
    r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9_]*)=(\d+)[ \t]+"
    r"(?:bash|sh|zsh|env|make|cmake|ninja|ctest|python3?|node)\b"
)

# The observation marker, and the token grammar inside it: the first token
# this repository can resolve to a commit is the tree the number was read on.
MARKER_RE = re.compile(r"\[obs:\s*([^\]]*)\]")
REV_TOKEN_RE = re.compile(r"[A-Za-z0-9_^~.@/-]{4,}")

# A marker inside a code span is a mention of the marker, not a marker.  The
# same rule `tools/check_obs_markers.py` applies, for the same reason.
CODE_SPAN_RE = re.compile(r"`[^`\n]*`")

FENCE_RE = re.compile(r"^\s*(```|~~~)")
INDENTED_RE = re.compile(r"^(?:\t| {4,})\S")

# The kinds a copy can be.  A copy has exactly one.
PROSE = "prose"
RECORD = "record"
SNIPPET = "snippet"
OVERRIDE = "override"
CONTROL = "control"


# ── the homes ──────────────────────────────────────────────────────────────

def int_value(node):
    """The integer a module-level assignment holds, or None.

    Two shapes count, and only two: a plain integer literal, and an
    `int(...)` call whose arguments contain exactly one string that reads as
    an integer -- the shape the tree uses for a value an environment
    variable can override.  Anything else is not a home, because a home
    whose value this file cannot read is a home it cannot check a copy
    against.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        if isinstance(node.value, bool):
            return None
        return node.value
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "int"):
        found = []
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                try:
                    found.append(int(sub.value))
                except ValueError:
                    pass
        if len(found) == 1:
            return found[0]
    return None


def constants_in(src):
    """Every module-level integer constant in a Python source."""
    out = {}
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return out
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        value = int_value(node.value)
        if value is None:
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and NAME_RE.match(target.id):
                out.setdefault(target.id, []).append((value, node.lineno))
    return out


def find_homes(tool_files):
    """name -> {value, file, line, conflict} for every home found.

    A name with two homes of DIFFERENT values is a conflict: a copy of that
    name says nothing about which one it copies, so it is reported rather
    than judged against a coin flip.
    """
    homes = {}
    for rel in tool_files:
        try:
            with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
                src = fh.read()
        except OSError:
            continue
        for name, entries in constants_in(src).items():
            value, line = entries[0]
            row = homes.get(name)
            if row is None:
                homes[name] = {
                    "value": value, "file": rel, "line": line, "conflict": None,
                }
                continue
            if row["value"] != value and row["conflict"] is None:
                row["conflict"] = (value, rel, line)
            for other_value, other_line in entries[1:]:
                if other_value != row["value"] and row["conflict"] is None:
                    row["conflict"] = (other_value, rel, other_line)
    return homes


# ── the trees ──────────────────────────────────────────────────────────────

def resolves(token):
    """Can this repository resolve this token to a commit?"""
    try:
        proc = subprocess.run(
            ["git", "-C", GIT_ROOT, "rev-parse", "--verify", "--quiet",
             token + "^{commit}"],
            capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def marker_tree(line):
    """The tree the observation marker on this line names, if any.

    The FIRST resolvable token in the marker is the tree, for the same
    reason `tools/check_obs_markers.py` says it is: in `[obs: A -> B]` the
    arrow means the number was read at A.
    """
    spans = [(m.start(), m.end()) for m in CODE_SPAN_RE.finditer(line)]
    for match in MARKER_RE.finditer(line):
        if any(a <= match.start() < b for a, b in spans):
            continue
        tokens = REV_TOKEN_RE.findall(match.group(1))
        for token in tokens:
            if resolves(token):
                return token
    return None


def value_at(tree, rel, name):
    """The value a home had on a tree, or None when it had none there."""
    try:
        proc = subprocess.run(
            ["git", "-C", GIT_ROOT, "show", "%s:%s" % (tree, rel)],
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    entries = constants_in(proc.stdout).get(name)
    return entries[0][0] if entries else None


def homes_at(tree):
    """Every home a tree had, by NAME.

    The lookup for a record cannot be "the file the home lives in today",
    because a home can MOVE.  A tool that was `tools/a.py` when the record
    was written can be `tools/b.py` now, and then the record -- which is
    perfectly honest -- would be reported as "the home did not exist on
    that tree".  That is a false accusation: the home existed, under a
    different name for its file.

    So the tree is asked for the NAME, and every tracked tool of that tree
    is asked whether it held that name.  The file is not part of the
    question.
    """
    try:
        proc = subprocess.run(
            ["git", "-C", GIT_ROOT, "ls-tree", "-r", "--name-only", tree],
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if proc.returncode != 0:
        return {}
    out = {}
    for rel in proc.stdout.splitlines():
        if not rel.endswith(".py"):
            continue
        try:
            blob = subprocess.run(
                ["git", "-C", GIT_ROOT, "show", "%s:%s" % (tree, rel)],
                capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if blob.returncode != 0:
            continue
        for name, entries in constants_in(blob.stdout).items():
            out.setdefault(name, entries[0][0])
    return out


# ── the copies ─────────────────────────────────────────────────────────────

def block_flags(lines):
    """For each line: is it inside a code block?

    Two shapes of code block, because markdown has two: a FENCED block, and
    an INDENTED one.  The indented shape needs the blank line before it --
    without that, every continuation line of a list item reads as code, and
    a prose sentence indented under a bullet would be mistaken for a
    snippet, which is the exemption this file hands out most easily.
    """
    in_fence = False
    in_indented = False
    prev_blank = True
    out = []
    for line in lines:
        if FENCE_RE.match(line):
            in_fence = not in_fence
            in_indented = False
            out.append(in_fence)
            prev_blank = False
            continue
        if not line.strip():
            out.append(in_fence or in_indented)
            prev_blank = True
            continue
        indented = bool(INDENTED_RE.match(line))
        if not in_indented and prev_blank and indented:
            in_indented = True
        elif in_indented and not indented:
            in_indented = False
        out.append(in_fence or in_indented)
        prev_blank = False
    return out


def doc_rows(doc_files, homes):
    """Every copy a document spells, with the shape it is written in."""
    rows = []
    for rel in doc_files:
        try:
            with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        flags = block_flags(lines)
        for number, line in enumerate(lines, 1):
            override = OVERRIDE_RE.search(line)
            tree = marker_tree(line)
            for match in COPY_RE.finditer(line):
                name = match.group(1)
                if name not in homes:
                    continue
                value = int(match.group(2))
                if flags[number - 1]:
                    kind = SNIPPET
                elif override is not None and override.group(1) == name:
                    kind = OVERRIDE
                elif tree:
                    kind = RECORD
                else:
                    kind = PROSE
                rows.append({
                    "kind": kind,
                    "name": name,
                    "value": value,
                    "file": rel,
                    "line": number,
                    "tree": tree if kind == RECORD else None,
                    "text": line.strip()[:110],
                })
    return rows


def code_rows(tool_files, homes):
    """Every copy spelled in `tools/` in the shape an assertion takes."""
    rows = []
    for rel in tool_files:
        try:
            with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
                src = fh.read()
        except OSError:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or len(node.args) < 2:
                continue
            before, after = node.args[-2], node.args[-1]
            if not isinstance(before, ast.Name) or before.id not in homes:
                continue
            if not isinstance(after, ast.Constant):
                continue
            if not isinstance(after.value, int) or isinstance(after.value, bool):
                continue
            rows.append({
                "kind": CONTROL,
                "name": before.id,
                "value": after.value,
                "file": rel,
                "line": node.lineno,
                "tree": None,
                "text": " ".join((ast.get_source_segment(src, node) or "")
                                 .split())[:110],
            })
    return rows


# ── the reading ────────────────────────────────────────────────────────────

def judge(rows, homes, at_tree, tree_homes=None):
    """Every row that disagrees with its home, with the reason it did."""
    if tree_homes is None:
        tree_homes = homes_at
    problems = []
    for row in rows:
        home = homes[row["name"]]
        if row["kind"] in (SNIPPET, OVERRIDE):
            continue
        if row["kind"] == RECORD:
            found = at_tree(row["tree"], home["file"], row["name"])
            if found is None:
                # The home may have MOVED since the record was written.
                # Ask the tree for the NAME, not for today's file.
                elsewhere = tree_homes(row["tree"])
                if row["name"] in elsewhere:
                    found = elsewhere[row["name"]]
            if found is None:
                problems.append({
                    "row": row, "home": None,
                    "why": "the record names tree %s, where the home did not "
                           "exist" % row["tree"],
                })
            elif found != row["value"]:
                problems.append({
                    "row": row, "home": found,
                    "why": "the record names tree %s, where the home was %d"
                           % (row["tree"], found),
                })
            continue
        if home.get("conflict"):
            problems.append({
                "row": row, "home": home["value"],
                "why": "the name has two homes with different values (%d in %s "
                       "and %d in %s)"
                       % (home["value"], home["file"], home["conflict"][0],
                          home["conflict"][1]),
            })
            continue
        if row["value"] != home["value"]:
            problems.append({
                "row": row, "home": home["value"],
                "why": "the home is %d" % home["value"],
            })
    return problems


def string_homes(tool_files):
    """name -> {value, file, line} for every STRING constant at module level.

    The census above is about NUMBERS, because a number is a reading that
    ages: the code says 17, a document says 17, and the day the code says
    18 the document is wrong.  A string is not that.  Most strings in this
    tree are paths, messages and regexes -- a path quoted four hundred times
    is not a copy of anything, it is a name.

    So the string homes are COUNTED, and the ones that are shaped like a
    TREE are counted separately.  This is a report about the blind spot of
    the census, not a second census: a string copy cannot be judged, because
    "is this document's string the same as the code's string" has no
    answer that is true in general.
    """
    out = {}
    for rel in tool_files:
        try:
            with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
                src = fh.read()
        except OSError:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in tree.body:
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            target = node.targets[0]
            if not isinstance(target, ast.Name) or not NAME_RE.match(target.id):
                continue
            value = node.value
            if not (isinstance(value, ast.Constant)
                    and isinstance(value.value, str)
                    and not isinstance(value.value, bool)):
                continue
            out.setdefault(target.id, {
                "value": value.value, "file": rel, "line": node.lineno,
            })
    return out


def hex_homes(string_home_map):
    """The string homes whose value is shaped like a tree or a digest."""
    out = {}
    for name, row in string_home_map.items():
        if HEX_RE.match(row["value"]):
            out[name] = row
    return out


def tree_mention_kind(value):
    """What a hex-shaped string is: a tree, a digest, or neither.

    A hex string of seven to forty characters is either the name of a
    commit or the fingerprint of something else -- a digest of a generated
    script, say.  The two LOOK the same and MEAN different things, and the
    difference is exactly what a reader cannot see: only the repository
    can say whether that hex names a commit.

    So the question is asked of the repository, not of the shape.  A value
    that resolves is a tree; a value that does not is a digest of
    something else, or a tree that is gone.
    """
    return "tree" if resolves(value) else "digest"


def census(doc_files=None, tool_files=None, at_tree=None, tree_homes=None):
    """The whole reading: the homes, the copies, and what disagrees."""
    if tool_files is None:
        tool_files = tracked_files(os.path.join("tools"))
    if doc_files is None:
        doc_files = tracked_files(os.path.join("docs"))
    if at_tree is None:
        at_tree = value_at
    if tree_homes is None:
        tree_homes = homes_at
    homes = find_homes(tool_files)
    rows = doc_rows(doc_files, homes) + code_rows(tool_files, homes)
    problems = judge(rows, homes, at_tree, tree_homes)
    kinds = {}
    for row in rows:
        kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
    strings = string_homes(tool_files)
    hexes = hex_homes(strings)
    hex_kinds = {}
    for name, row in hexes.items():
        kind = tree_mention_kind(row["value"])
        hex_kinds[kind] = hex_kinds.get(kind, 0) + 1
    return {
        "homes": len(homes),
        "home_conflicts": sum(1 for row in homes.values()
                               if row.get("conflict")),
        "copies": len(rows),
        "prose": kinds.get(PROSE, 0),
        "records": kinds.get(RECORD, 0),
        "snippets": kinds.get(SNIPPET, 0),
        "overrides": kinds.get(OVERRIDE, 0),
        "controls": kinds.get(CONTROL, 0),
        "stale": len(problems),
        "string_homes": len(strings),
        "hex_homes": len(hexes),
        "hex_trees": hex_kinds.get("tree", 0),
        "hex_digests": hex_kinds.get("digest", 0),
        "rows": rows,
        "problems": problems,
    }


def tracked_files(prefix):
    """The tracked files under a directory, as paths relative to the root."""
    try:
        proc = subprocess.run(
            ["git", "-C", REPO_ROOT, "ls-files", "-z", "--", prefix],
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    return [p for p in proc.stdout.split("\0")
            if p and p.endswith(".py" if prefix == "tools" else ".md")]


# ── the self-test ──────────────────────────────────────────────────────────

def self_test():
    """One control per way this file can be wrong.

    Each case gets its OWN fixture directory: a case that shares a fixture
    with another one inherits its state, and the verdict then belongs to the
    order the cases ran in rather than to the rule under test.
    """
    cases = []

    def house(value=4):
        return "CEILING = %d\nOTHER = 2\n" % value

    def reading(directory, doc_body, tool_body=None, at_tree=None):
        """A census over one fixture: one document, one house."""
        os.makedirs(os.path.join(directory, "tools"), exist_ok=True)
        os.makedirs(os.path.join(directory, "docs"), exist_ok=True)
        tool_rel = "tools/house.py"
        doc_rel = "docs/a.md"
        with open(os.path.join(directory, tool_rel), "w", encoding="utf-8") as fh:
            fh.write(house() if tool_body is None else tool_body)
        with open(os.path.join(directory, doc_rel), "w", encoding="utf-8") as fh:
            fh.write(doc_body)
        saved = globals()["REPO_ROOT"]
        try:
            globals()["REPO_ROOT"] = directory
            return census(doc_files=[doc_rel], tool_files=[tool_rel],
                          at_tree=at_tree or (lambda *a: None))
        finally:
            globals()["REPO_ROOT"] = saved

    def one(label, want, run):
        directory = tempfile.mkdtemp(prefix="constant-copies-selftest-")
        try:
            got = run(directory)
        finally:
            shutil.rmtree(directory, ignore_errors=True)
        ok = len(got) == want
        cases.append((label, ok, len(got)))

    one("a copy that agrees with its home is not reported", 0,
        lambda d: reading(d, "the ceiling is `CEILING = 4` today\n")["problems"])

    def disagrees(d):
        found = reading(d, "the ceiling is `CEILING = 6` today\n")["problems"]
        if len(found) == 1 and "the home is 4" not in found[0]["why"]:
            return []
        return found
    one("a prose copy that disagrees is reported", 1, disagrees)

    one("a copy inside a fenced block is a snippet", 0,
        lambda d: reading(d, "the old value was:\n\n```\nCEILING = 6\n```\n"
                            )["problems"])

    one("a copy inside an indented code block is a snippet", 0,
        lambda d: reading(d, "the old value was:\n\n    CEILING = 6\n"
                            )["problems"])

    one("an environment assignment in a command is an override", 0,
        lambda d: reading(d, "the run was `CEILING=6 bash tools/gate.sh`\n"
                            )["problems"])

    one("a record that agrees with its own tree is not reported", 0,
        lambda d: reading(d, "it was `CEILING = 6` then [obs: HEAD]\n",
                          at_tree=lambda *a: 6)["problems"])

    def record_wrong(d):
        found = reading(d, "it was `CEILING = 6` then [obs: HEAD]\n",
                        at_tree=lambda *a: 9)["problems"]
        if len(found) == 1 and "where the home was 9" not in found[0]["why"]:
            return []
        return found
    one("a record that disagrees with its own tree is reported", 1,
        record_wrong)

    one("a record whose home did not exist on its tree is reported", 1,
        lambda d: reading(d, "it was `CEILING = 6` then [obs: HEAD]\n",
                          at_tree=lambda *a: None)["problems"])

    one("a copy in code that agrees is not reported", 0,
        lambda d: reading(d, "", tool_body="CEILING = 4\ndef check():\n"
                                           "    expect('x', CEILING, 4)\n"
                        )["problems"])

    one("a copy in code that disagrees is reported", 1,
        lambda d: reading(d, "", tool_body="CEILING = 4\ndef check():\n"
                                           "    expect('x', CEILING, 6)\n"
                        )["problems"])

    def conflict(d):
        os.makedirs(os.path.join(d, "tools"), exist_ok=True)
        os.makedirs(os.path.join(d, "docs"), exist_ok=True)
        with open(os.path.join(d, "tools/house.py"), "w", encoding="utf-8") as fh:
            fh.write("CEILING = 4\n")
        with open(os.path.join(d, "tools/other.py"), "w", encoding="utf-8") as fh:
            fh.write("CEILING = 7\n")
        with open(os.path.join(d, "docs/a.md"), "w", encoding="utf-8") as fh:
            fh.write("the ceiling is `CEILING = 4`\n")
        saved = globals()["REPO_ROOT"]
        try:
            globals()["REPO_ROOT"] = d
            return census(doc_files=["docs/a.md"],
                          tool_files=["tools/house.py", "tools/other.py"],
                          at_tree=lambda *a: None)["problems"]
        finally:
            globals()["REPO_ROOT"] = saved
    one("a name with two homes of different values is a conflict", 1, conflict)

    def empty(d):
        saved = globals()["REPO_ROOT"]
        try:
            globals()["REPO_ROOT"] = d
            return census(doc_files=[], tool_files=[],
                          at_tree=lambda *a: None)
        finally:
            globals()["REPO_ROOT"] = saved
    directory = tempfile.mkdtemp(prefix="constant-copies-empty-")
    try:
        result = empty(directory)
        ok = result["homes"] == 0 and result["copies"] == 0
        cases.append(("a census with no homes and no copies measured nothing",
                      ok, 0))
    finally:
        shutil.rmtree(directory, ignore_errors=True)

    # 13. A HOME THAT MOVED.  A record is honest about the VALUE it read,
    #     but it does not say which file the home lived in.  A tool that
    #     moved from one file to another makes the file-based lookup miss,
    #     and the miss reads as "the home did not exist on that tree" --
    #     a false accusation against an honest record.
    #
    #     So the record is judged by NAME on its tree.  The home is not in
    #     today's file on that tree; it is in another one; the record is
    #     still right, and must not be reported.
    def moved_home(d):
        os.makedirs(os.path.join(d, "tools"), exist_ok=True)
        os.makedirs(os.path.join(d, "docs"), exist_ok=True)
        with open(os.path.join(d, "tools/house.py"), "w", encoding="utf-8") as fh:
            fh.write("CEILING = 4\n")
        with open(os.path.join(d, "docs/a.md"), "w", encoding="utf-8") as fh:
            fh.write("it was `CEILING = 6` then [obs: HEAD]\n")
        saved = globals()["REPO_ROOT"]
        try:
            globals()["REPO_ROOT"] = d
            return census(doc_files=["docs/a.md"],
                          tool_files=["tools/house.py"],
                          at_tree=lambda *a: None,
                          tree_homes=lambda *a: {"CEILING": 6})["problems"]
        finally:
            globals()["REPO_ROOT"] = saved
    one("a record whose home had moved is judged by name", 0, moved_home)

    # 14. THE REAL TREE, END TO END.  The controls above inject the tree's
    #     answer; this one asks git for it.  A census whose production path
    #     cannot read a real tree would pass all twelve and be useless.
    #
    #     The expectation is NOT a literal.  A literal here is exactly the
    #     defect this tool exists to report: a number that lives in the code,
    #     copied into an assertion, ageing quietly until the copy and the
    #     home disagree -- and the disagreement shows up as three unrelated
    #     red tests in three unrelated subsystems.  So this case asks the
    #     tree what the number IS, and requires only that the tree ANSWER
    #     with an integer.  If the home moves, this case still passes.
    def real(d):
        found = value_at("HEAD", "tools/check_reader_exercise.py",
                         "EXPECTED_POPULATION")
        if isinstance(found, int) and not isinstance(found, bool):
            return []
        return [{"why": "the real tree said %r" % found}]
    one("the production path reads a real tree", 0, real)

    # 15. A STRING HOME IS COUNTED, NOT JUDGED.  The census above is about
    #     numbers, because a number is a reading that ages.  A string is
    #     not that: most strings here are paths and messages, and a path
    #     quoted four hundred times is a NAME, not a copy.  So the string
    #     homes are counted, and the count is reported as a blind spot
    #     rather than silently omitted -- a census that only says what it
    #     can see reads as a census of everything.
    #
    #     This case does not check a number.  It checks that the blind spot
    #     is REPORTED: a fixture with one string home and one integer home
    #     must say so.
    def blind(d):
        os.makedirs(os.path.join(d, "tools"), exist_ok=True)
        os.makedirs(os.path.join(d, "docs"), exist_ok=True)
        with open(os.path.join(d, "tools/house.py"), "w", encoding="utf-8") as fh:
            fh.write("CEILING = 4\nPATH = 'tools/gate.sh'\n")
        with open(os.path.join(d, "docs/a.md"), "w", encoding="utf-8") as fh:
            fh.write("nothing to copy\n")
        saved = globals()["REPO_ROOT"]
        try:
            globals()["REPO_ROOT"] = d
            got = census(doc_files=["docs/a.md"], tool_files=["tools/house.py"],
                         at_tree=lambda *a: None)
            if (got["homes"] == 1 and got["string_homes"] == 1
                    and got["hex_homes"] == 0):
                return []
            return [{"why": "the blind-spot reading said %r"
                             % ((got["homes"], got["string_homes"],
                                 got["hex_homes"]),)}]
        finally:
            globals()["REPO_ROOT"] = saved
    one("the blind spot of the census is reported, not omitted", 0, blind)

    # 16. A HEX THAT NAMES A TREE IS A TREE; A HEX THAT DOES NOT IS A
    #     DIGEST.  The two look identical and mean different things, and
    #     the difference is exactly what a reader cannot see by looking.
    #     So the repository is asked, not the shape.  A value that resolves
    #     as a commit is a tree; one that does not is a fingerprint of
    #     something else -- and calling that a dead tree would be a false
    #     accusation.
    def hex_kind(d):
        os.makedirs(os.path.join(d, "tools"), exist_ok=True)
        os.makedirs(os.path.join(d, "docs"), exist_ok=True)
        with open(os.path.join(d, "tools/house.py"), "w", encoding="utf-8") as fh:
            fh.write("TREE = '319fd35'\nDIGEST = 'dda5ff4a5fc75eb5'\n")
        with open(os.path.join(d, "docs/a.md"), "w", encoding="utf-8") as fh:
            fh.write("nothing to copy\n")
        saved = globals()["REPO_ROOT"]
        try:
            globals()["REPO_ROOT"] = d
            got = census(doc_files=["docs/a.md"], tool_files=["tools/house.py"],
                         at_tree=lambda *a: None)
            if got["hex_homes"] == 2 and got["hex_trees"] == 1 \
                    and got["hex_digests"] == 1:
                return []
            return [{"why": "the hex reading said %r"
                             % ((got["hex_homes"], got["hex_trees"],
                                 got["hex_digests"]),)}]
        finally:
            globals()["REPO_ROOT"] = saved
    one("a hex is a tree or a digest, and the repository says which", 0,
        hex_kind)

    red = 0
    for label, ok, got in cases:
        red += 0 if ok else 1
        print("CONST-COPIES-SELFTEST|%s|%s|problems=%d|verdict=%s"
              % ("case" if ok else "RED", label, got,
                 "PASS" if ok else "FAIL"))
    if not cases:
        print("CONST-COPIES-SELFTEST: no cases ran (docs/STATUS.md 10.293)")
        red += 1
    print("CONST-COPIES-SELFTEST-VERDICT|cases=%d|red=%d|verdict=%s"
          % (len(cases), red, "PASS" if red == 0 else "FAIL"))
    return 0 if red == 0 else 1


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    reading = census()
    if args.report:
        for row in reading["rows"]:
            print("CONST-COPY|%s|%s:%d|%s|copy=%d|tree=%s|%s"
                  % (row["kind"], row["file"], row["line"], row["name"],
                     row["value"], row["tree"] or "-", row["text"]))
    for problem in reading["problems"]:
        row = problem["row"]
        print("CONST-COPY-STALE|%s:%d|%s|copy=%d|home=%s|%s"
              % (row["file"], row["line"], row["name"], row["value"],
                 "-" if problem["home"] is None else problem["home"],
                 problem["why"]), file=sys.stderr)
    print("CONST-COPIES|homes=%d|home-conflicts=%d|copies=%d|prose=%d|"
          "records=%d|snippets=%d|overrides=%d|controls=%d"
          % (reading["homes"], reading["home_conflicts"], reading["copies"],
             reading["prose"], reading["records"], reading["snippets"],
             reading["overrides"], reading["controls"]))
    # The blind spot, stated as a number rather than as a silence.  A census
    # that only says what it CAN see reads as a census of everything, and a
    # string home is invisible to it.
    print("CONST-COPIES-BLIND|int-homes=%d|string-homes=%d|hex-homes=%d|"
          "hex-trees=%d|hex-digests=%d"
          % (reading["homes"], reading["string_homes"], reading["hex_homes"],
             reading["hex_trees"], reading["hex_digests"]))
    if not reading["homes"] or not reading["copies"]:
        print("CONST-COPIES: no homes or no copies were read, so the census "
              "asserted nothing (docs/STATUS.md 10.293)", file=sys.stderr)
        return 2
    print("CONST-COPIES-VERDICT|stale=%d|verdict=%s"
          % (reading["stale"], "PASS" if reading["stale"] == 0 else "FAIL"))
    return 1 if reading["stale"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
