#!/bin/bash
# `$HERE` is this script's directory, so the worktrees are looked for beside the
# TREE the script ships in rather than under one machine's home.  Measured
# 2026-12-06: both scripts hardcoded /home/sakiko/inimerse and every one of the
# four worktrees they name was gone, so the script printed a fatal for each ref,
# measured nothing, and still ended with CTESTALLDONE (docs/AUDIT.md records the
# zero-reference finding; docs/STATUS.md §10.325 records this).
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
for d in sv-ref-prev sv-ref-be sv-ref-count; do
  wd="$ROOT/.worktrees/$d"
  log="$ROOT/.worktrees/surgery-verify/ctest_$d.log"
  if [ ! -d "$wd" ]; then
    echo "===== $d MISSING ($wd) -- this reference is not in the repository"
    continue
  fi
  echo "===== $d @ $(git -C "$wd" rev-parse --short HEAD)"
  RAN=$(( ${RAN:-0} + 1 ))
  mkdir -p "$(dirname "$log")"
  ctest --test-dir "$wd/build" -j"$(nproc)" > "$log" 2>&1
  echo "  ctest_exit=$?"
  grep -E 'tests passed|tests failed|Total Test time' "$log" | tail -4
done
# A run that measured nothing must not print the same word as a run that did.
# Measured 2026-12-06 (§10.325): with all four worktrees gone this script ended
# with CTESTALLDONE while every ref had printed MISSING, so "done" and "did
# nothing" were the same output.  docs/AUDIT.md's taxonomy names the family:
# wherever zero is read as a pass, the reading has to say when it would be
# non-zero.
if [ "${RAN:-0}" -eq 0 ]; then
  echo "CTESTALLDONE measured=0 declared=3 -- every declared reference is MISSING; this is not a pass"
  exit 2
fi
echo "CTESTALLDONE measured=$RAN declared=3"
