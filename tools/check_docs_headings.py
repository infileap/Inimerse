#!/usr/bin/env python3
"""Count the level-2 headings under docs/, against a pinned baseline.

Why this exists: tools/check_line_refs.py measures whether references grew
past a ceiling, and a ceiling only ever stops growth.  A section that is
deleted is below every ceiling there is, so deleting one -- and with it every
reference it carried -- is invisible there.  The two directions need two
shapes: growth is bounded by a ceiling, removal has to be measured against a
record of what was there.  This is the record.

The baseline is pinned in tools/docs_headings.pin.json, together with the tree
it was taken on.  A number without a tree is a claim about nothing in
particular, so the pin is only meaningful next to that sha, and updating it is
a deliberate act (--write-pin) rather than a quiet side effect.

  removed > 0  ->  red.  A section vanished; a later reader will not know it
                   was ever there, and no ceiling will ever say so.
  added   > 0  ->  printed, not red.  Growth is what the ceilings are for, and
                   growth is also what the stale line below counts.

The stale line answers a different question: how many sections exist now that
the pin has never seen (HEADINGS|stale|...).  It is a reading, not a gate.  The
verdict comes from removed alone, because a baseline that is merely old is not
a defect -- and letting it redden means every lane pays a re-pin plus a full
gate whenever another lane adds a section, which teaches everyone that a red
here means "re-pin" rather than "look".  A measurement whose input moves with
other people's commits is not a measurement of this tree.  Re-pinning stays a
deliberate act; the stale line is how a reader sees it is due.

The warning is a word, not a number: warned is one of {none, stale}, and nothing
else.  Absence has a name; a sentinel such as -1 would make a reader guess
whether it means "no warning" or "miscounted", and that ambiguity already cost
one round of review.

The identity field is likewise a name, and the reading line lists both kinds
that exist -- per-file-count and per-heading-identity -- so a reader sees what
comparison was used and what the alternative is without opening this file.  Pin
format v1 stores counts, so the applied value is per-file-count today; the
heading-identity format is a later change, named here and not yet in use.

The stale line has no red bound, and never will.  A number that is both printed
and, past some threshold, a verdict makes every reader guess which one they are
looking at: a net change of 7 is not a defect, a missing section is, and that is
what removed measures -- on its own, without asking how old the pin is.  When
anything drifted, a second line says so in words (HEADINGS|stale-warn|...); it
carries a note, not an exit code.

Two questions have two names, because one number cannot answer both.  added is
the sum of per-file positive differences -- "how many sections appeared" --
and removed is the sum of negative ones; net is now - base -- "how far the
total moved".  One file losing a section while another gains one gives
added=1, removed=1, net=0, and it was exactly there that an earlier revision
printed behind=added and claimed one section the pin never saw (found in review:
the stale line was the added variable under a second name).  So the stale line
prints net and the drift line prints all three.

One limit, stated rather than hidden: the comparison is by count per file, so
while the pin is behind, a deletion and an addition of equal size in the same
file cancel out and removed reads 0.  That window exists only between a commit
that adds sections and the re-pin that follows it -- the pin is written by the
lane that merges, on the tree the merge produced -- and the stale line is what
says the window is open.  Measuring a deletion by identity instead of by count
would close it; that is a change to the pin format, not to this verdict.
"""
from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "tools" / "docs_headings.pin.json"


def refuse(why: str, code: int) -> "NoReturn":
    print(f"check_docs_headings: {why}", file=sys.stderr)
    sys.exit(code)


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8")


def docs_files() -> list[str]:
    proc = git("ls-files", "-z", "docs")
    if proc.returncode != 0:
        refuse("not a git repository at " + str(ROOT) + "; there is no file list to sweep.", 2)
    out = [p for p in proc.stdout.split("\0") if p.endswith(".md")]
    return sorted(out)


def heading_counts(files: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for rel in files:
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except FileNotFoundError:
            # A tracked document that is gone from the working tree is a
            # deletion, not an unreadable file: it contributes zero headings,
            # and the comparison against the pin is what reddens.  Every other
            # read failure is the environment, and says so with rc 4.
            counts[rel] = 0
            continue
        except (OSError, UnicodeError) as exc:
            refuse(f"cannot read {rel!r}: {exc.__class__.__name__}: {exc}", 4)
        counts[rel] = sum(1 for line in text.splitlines() if line.startswith("## "))
    return counts


def counts_at(tree: str, files: list[str]) -> dict[str, int]:
    """Count level-2 headings as committed at `tree`.

    This is the only reading that can falsify the pin's `tree` field: the pin
    claims its numbers were taken on that tree, and a claim about a tree is
    checked by going back to that tree, not by trusting the field.
    """
    proc = git("rev-parse", "--verify", f"{tree}^{{commit}}")
    if proc.returncode != 0:
        refuse(f"the pin names tree {tree!r} and this repository cannot resolve it; the pin's numbers are then a claim about nothing readable. Either the pin is wrong or the history was rewritten.", 4)
    # One git invocation for the whole docs tree, not one `git show` per file:
    # on Windows the latter is a process spawn per document and turned a
    # control that should take seconds into a twenty-minute timeout.
    shown = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", tree, "docs"],
                           capture_output=True)
    if shown.returncode != 0:
        refuse(f"cannot read docs at tree {tree!r}: git archive failed", 4)
    out: dict[str, int] = {rel: 0 for rel in files}
    with tarfile.open(fileobj=io.BytesIO(shown.stdout), mode="r:") as tar:
        for member in tar:
            if not member.isfile() or not member.name.endswith(".md"):
                continue
            raw = tar.extractfile(member)
            if raw is None:
                continue
            out[member.name] = sum(
                1 for line in raw.read().decode("utf-8").splitlines()
                if line.startswith("## "))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write-pin", action="store_true", help="record the current counts as the baseline")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="let --write-pin record counts from uncommitted docs (the pin's tree then never had them)")
    args = ap.parse_args()

    files = docs_files()
    now = heading_counts(files)
    now_total = sum(now.values())

    if args.write_pin:
        tree = git("rev-parse", "--short=7", "HEAD").stdout.strip() or "<no tree>"
        # ★ A pin written from a dirty docs tree records counts that tree never
        # had: --write-pin reads the counts from the working copy but names HEAD,
        # and the check below then compares the pin against itself instead of
        # against the tree.  Measured in review: a pin said tree=7075477 while
        # carrying 1373 headings that only existed uncommitted, and nothing went
        # red because nothing ever went back to that tree.
        dirty = [ln for ln in git("status", "--porcelain", "--", "docs").stdout.splitlines() if ln.strip()]
        if dirty and not args.allow_dirty:
            refuse(f"--write-pin would record counts from {len(dirty)} uncommitted docs path(s), and then name tree {tree!r}, which never had them. Commit the docs first; if the uncommitted state is deliberate, pass --allow-dirty and say in the commit why the pin's tree cannot be read.", 3)
        PIN.write_text(
            json.dumps({"tree": tree, "docs": len(files), "headings": now_total, "per_file": now},
                       ensure_ascii=False, indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        # The flag has to be measured, not declared: island ran this with one
        # uncommitted docs line and got `headings=1374 ... dirty=no` -- the only
        # entry allowed to pin a dirty tree was the one printing "clean".  A
        # receipt that cannot say "yes" is not a receipt.
        print(f"HEADINGS|pin|tree={tree}|docs={len(files)}|headings={now_total}"
              f"|dirty={'yes' if dirty else 'no'}"
              f"|counts={'working-copy' if dirty else 'tree'}")
        return 0

    if not PIN.exists():
        refuse("no baseline pin at tools/docs_headings.pin.json; run with --write-pin once, deliberately.", 2)
    try:
        pin = json.loads(PIN.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        refuse(f"cannot read the baseline pin: {exc.__class__.__name__}: {exc}", 4)
    base_counts: dict[str, int] = pin["per_file"]
    base_total = int(pin["headings"])

    # ★ The pin names a tree, so go back to that tree and count.  A green here
    # says the pin's numbers are the numbers that tree has; it says nothing about
    # whether HEAD still matches (removed/added below answer that).  Without this
    # line the pin's `tree` field was decoration: it was printed, never read.
    pin_tree = pin.get("tree", "<unpinned>")
    at_tree = counts_at(pin_tree, sorted(set(base_counts) | set(files)))
    wrong = sorted((rel, int(base_counts.get(rel, 0)), at_tree.get(rel, 0))
                   for rel in set(base_counts) | set(files)
                   if int(base_counts.get(rel, 0)) != at_tree.get(rel, 0))
    print(f"HEADINGS|pin-tree|tree={pin_tree}|counted={len(at_tree)}|mismatch={len(wrong)}")
    for rel, pinned, actual in wrong:
        print(f"HEADINGS|pin-tree-mismatch|{rel}|pin={pinned}|tree={actual}")
    if wrong:
        # ★ Before the head-drift block, not after it.  island measured the old
        # order: drift printed `added=0|removed=0|net=0` and *then* rc=1, so a
        # reader who greps drift sees a clean 0/0 above a red exit, and the two
        # claims are about different halves of the pin.  A mismatch means the
        # pin's own numbers are unusable, so nothing below is computed from them.
        print(
            f"check_docs_headings: {len(wrong)} file(s) where the pin's numbers are not what the pin's own "
            f"tree {pin_tree!r} counts. The pin is then two claims that cannot both be true, and nothing "
            "below was computed, because it would be computed against the half that was never checked. "
            "Re-pin on a clean tree: `python3 tools/check_docs_headings.py --write-pin` "
            "(it refuses a dirty docs tree for this reason).",
            file=sys.stderr,
        )
        return 1

    # ★ A total that is used as a baseline but never recomputed from its own
    # parts is a number that is printed and judged and unchecked.  orchid measured
    # it: bump `headings` by one, leave `per_file` alone, and the pin-tree
    # mismatch stays 0 while `base=` and `drift|net=` both move by one -- so the
    # drift line then reports a difference that the per-file rows do not have.
    base_sum = sum(int(v) for v in base_counts.values())
    # ★ `mismatch=False` here means the pin agrees with itself, and nothing more.
    # orchid measured why that matters: a pin written with --allow-dirty has
    # matching total and rows (every internal check green) and differs from its
    # tree only in the one place this line does not look -- so the token is
    # spelled out, or the next reader takes an internal-consistency reading for
    # a verdict on the pin.
    print(f"HEADINGS|pin-total|headings={base_total}|sum-per-file={base_sum}"
          f"|mismatch={base_total != base_sum}|basis=internal-consistency-only|attested-by=pin-tree")
    if base_total != base_sum:
        print(
            f"check_docs_headings: the pin's total is {base_total} but its per-file rows sum to {base_sum}. "
            "The total is the baseline that drift and net are computed against, so one of the two is a claim "
            "about a count this pin cannot support. Re-pin on a clean tree: "
            "`python3 tools/check_docs_headings.py --write-pin`.",
            file=sys.stderr,
        )
        return 1

    rows = []
    removed = 0
    added = 0
    for rel in sorted(set(base_counts) | set(now)):
        b = int(base_counts.get(rel, 0))
        n = int(now.get(rel, 0))
        if n < b:
            removed += b - n
            rows.append((rel, b, n, "removed"))
        elif n > b:
            added += n - b
            rows.append((rel, b, n, "added"))

    # One line, one subject.  The reading line names the tree it was measured on;
    # the pin line reports only the pin's own counts.  The earlier shape paired
    # tree= with files= taken from the working copy, so a reader comparing
    # docs=<pinned> with swept=<now> was comparing two different trees without
    # being told (measured in review: HEADINGS|pin|tree=6e41869|docs=106|files=107).
    tree_now = git("rev-parse", "--short=7", "HEAD").stdout.strip() or "<no tree>"
    print(f"HEADINGS|tree={tree_now}|base={base_total}|now={now_total}|removed={removed}|added={added}")
    print(f"HEADINGS|pin|tree={pin.get('tree', '<unpinned>')}|docs={pin.get('docs', '?')}|files={len(base_counts)}")
    # Net change in section count.  NOT added: added is the sum of per-file
    # positive differences, so one file losing a section and another gaining one
    # gives added=1, removed=1 and net=0 -- a "behind=1" there would claim one
    # section the pin never saw while the pin's total and this tree's total are
    # equal (found in review, tools/check_docs_headings.py around this print:
    # behind was the added variable under a second name).
    net = now_total - base_total
    # One line, one subject: how far the pin's tree is from HEAD in net section
    # count, and which comparison produced it.  Printed always, so a fresh pin
    # reads net=0 and a reader can tell "nothing changed" from "nothing
    # measured"; it never touches the exit code, and there is deliberately no
    # threshold at which it would.
    print(f"HEADINGS|stale|pin-tree={pin.get('tree', '<unpinned>')}|head={tree_now}|net={net}"
          "|pin-format=v1|identity=per-file-count"
          "|identity-domain=per-file-count,per-heading-identity")
    # Two questions, two names.  "did anything change" is added or removed;
    # "how much did the total move" is net.  A reader who sums one and reads the
    # other is the failure this line exists to prevent.
    print(f"HEADINGS|drift|added={added}|removed={removed}|net={net}")
    if added or removed:
        # Words instead of a threshold.  A reader who wants to know that the
        # baseline is old should be told so, not handed a verdict that cannot
        # separate "old baseline" from "missing section".
        print(f"HEADINGS|stale-warn|net={net}|note=this reading is old; the criterion does not depend on it")
    for rel, b, n, kind in rows:
        print(f"HEADINGS|{kind}|{rel}|base={b}|now={n}")
    if len(rows) > 40:
        print(f"HEADINGS|note|{len(rows) - 40} more file(s) with a change not shown")

    if wrong:
        print(
            f"check_docs_headings: {len(wrong)} file(s) where the pin's numbers are not what the pin's own "
            f"tree {pin_tree!r} counts. The pin is then two claims that cannot both be true, and net/drift "
            "above are computed against the half that was never checked. Re-pin on a clean tree: "
            "`python3 tools/check_docs_headings.py --write-pin` (it refuses a dirty docs tree for this reason).",
            file=sys.stderr,
        )
        return 1
    if removed:
        print(
            f"check_docs_headings: {removed} level-2 heading(s) that the pin records are gone. "
            "A ceiling cannot see a deletion -- it only bounds growth -- so this is measured "
            "against the pinned counts instead. If the removal was meant, re-pin deliberately "
            "with --write-pin and say so in the commit; if it was not, restore the section.",
            file=sys.stderr,
        )
        return 1
    print("check_docs_headings: no pinned section is missing. A green here says nothing about whether the text under a surviving heading still says the same thing.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
