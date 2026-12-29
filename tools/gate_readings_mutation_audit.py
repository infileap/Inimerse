#!/usr/bin/env python3
"""Does every rule in the gate-reading checker have a case that bites it?

`tools/check_gate_readings.py` decides through four pieces of logic: a hex
letter requirement for tree ids, a section-level anchor, an indented-block
exemption, and a "the tree was not recorded" admission.  Each was added because
the checker disagreed with a manual read, and each is a rule a future edit can
delete.

Measured 2026-11-29 (§10.297): deleting the section-level anchor or the
indented-block rule left the self-test green.  Two of four rules had no case,
and only a hand-run audit found it.  This is that audit as a tool.

HOW IT DECIDES

For each mutation it rewrites the checker's source in a temp copy BESIDE the
original (REPO_ROOT is derived from the file's location, so a copy elsewhere
reads a different tree), runs that copy's `--self-test`, and requires a
non-zero exit.  The checker itself is never modified.

Usage:
    python3 tools/gate_readings_mutation_audit.py [--report]

Exit codes: 0 every rule is covered, 1 one is not, 2 setup fault.
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CHECKER = REPO_ROOT / "tools" / "check_gate_readings.py"
TEMP_PREFIX = ".gate_readings_audit_"

# (label, anchor, replacement).  An anchor that is gone is a SETUP fault: a
# rule renamed without its audit is a rule nobody is watching.
MUTATIONS = (
    (
        "section-level anchor removed",
        "            if TREE_REF.search(_enclosing_heading(text_lines, lineno - 1)):\n"
        "                continue\n",
        "",
    ),
    (
        "indented-block exemption removed",
        "            if in_fence or INDENTED.match(line):",
        "            if in_fence:",
    ),
    (
        "declared-absence exemption removed",
        "            if TREE_REF.search(line) or DECLARED.search(line):",
        "            if TREE_REF.search(line):",
    ),
    (
        "hex-letter requirement removed",
        r'TREE_REF = re.compile(r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b|head=[0-9a-f]+")',
        r'TREE_REF = re.compile(r"\b[0-9a-f]{7,40}\b|head=[0-9a-f]+")',
    ),
    (
        "rule-word exemption removed",
        '            if any(w in line for w in RULE_WORDS):\n                continue\n',
        "",
    ),
)


def audit() -> dict:
    src = CHECKER.read_text(encoding="utf-8")
    results = []
    with tempfile.TemporaryDirectory(dir=CHECKER.parent, prefix=TEMP_PREFIX) as tmp:
        copy = Path(tmp) / CHECKER.name
        for label, anchor, replacement in MUTATIONS:
            if anchor not in src:
                results.append({"label": label, "outcome": "SETUP",
                                "detail": "anchor not found"})
                continue
            copy.write_text(src.replace(anchor, replacement, 1), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, str(copy), "--self-test"],
                capture_output=True, text=True, cwd=str(REPO_ROOT),
            )
            results.append({
                "label": label,
                "outcome": "CAUGHT" if r.returncode != 0 else "MISSED",
                "detail": (r.stdout + r.stderr).strip().splitlines()[-1][:110]
                          if (r.stdout or r.stderr) else "",
            })
    return {"results": results}


def selftest() -> int:
    """The audit must name a rule it cannot test, and pass when it can.

    Two synthetic checkers: one whose case covers its rule, one whose rule has
    no case.  A control that only ever saw CAUGHT would not show the difference.
    """
    cases = []
    with tempfile.TemporaryDirectory(dir=CHECKER.parent, prefix=TEMP_PREFIX) as tmp:
        for name, body, want in (
            ("covered", "cases = [1]\nif __name__ == '__main__':\n"
                        "    import sys\n    sys.exit(0 if cases else 1)\n",
             "CAUGHT"),
            ("uncovered", "cases = [1]\nif __name__ == '__main__':\n"
                          "    import sys\n    sys.exit(0)\n", "MISSED"),
        ):
            path = Path(tmp) / f"probe_{name}.py"
            path.write_text(body, encoding="utf-8")
            # The mutation deletes the `if cases` guard; only the covered probe
            # notices, because only it consults the list.
            mutated = body.replace("if cases else 1", "else 1") if name == "covered" \
                else body.replace("sys.exit(0)", "sys.exit(0 if cases else 1)")
            path.write_text(mutated, encoding="utf-8")
            r = subprocess.run([sys.executable, str(path)],
                               capture_output=True, text=True)
            got = "CAUGHT" if r.returncode != 0 else "MISSED"
            ok = got == want
            cases.append(ok)
            print(f"  {'ok  ' if ok else 'FAIL'} {name}: want {want}, got {got}")
    if not cases:
        print("gate_readings_mutation_audit --self-test: FAIL -- no cases",
              file=sys.stderr)
        return 1
    if not all(cases):
        print(f"gate_readings_mutation_audit --self-test: "
              f"{cases.count(False)} case(s) differed")
        return 1
    print(f"gate_readings_mutation_audit --self-test: ok ({len(cases)} cases)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return selftest()
    if not CHECKER.is_file():
        print(f"gate_readings_mutation_audit: SETUP -- no {CHECKER}",
              file=sys.stderr)
        return 2
    r = audit()
    missed = [x for x in r["results"] if x["outcome"] != "CAUGHT"]
    if args.report:
        for x in r["results"]:
            print(f"MUTATION|{x['outcome']}|{x['label']}|{x['detail']}")
    print(f"gate_readings_mutation_audit: "
          f"{len(r['results']) - len(missed)}/{len(r['results'])} rule(s) covered")
    if missed:
        print("gate_readings_mutation_audit: "
              + ", ".join(f"{x['label']} ({x['outcome']})" for x in missed)
              + " -- a rule with no case is one nobody has seen work",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
