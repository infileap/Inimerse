#!/bin/bash
# build the three frozen refs, sequentially, logs in my own worktree
# Portable for the same reason as sv_ctest.sh: the references are looked for
# beside the tree this script ships in, not under one machine's home.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
for d in sv-ref-prev sv-ref-be sv-ref-count; do
  wd="$ROOT/.worktrees/$d"
  log="$ROOT/.worktrees/surgery-verify/build_$d.log"
  if [ ! -d "$wd" ]; then
    echo "===== $d MISSING ($wd) -- this reference is not in the repository"
    continue
  fi
  RAN=$(( ${RAN:-0} + 1 ))
  mkdir -p "$(dirname "$log")"
  echo "===== $d @ $(git -C "$wd" rev-parse --short HEAD)"
  cmake -S "$wd" -B "$wd/build" -DCMAKE_BUILD_TYPE=Release > "$log" 2>&1
  echo "  configure_exit=$?"
  cmake --build "$wd/build" -j"$(nproc)" >> "$log" 2>&1
  echo "  build_exit=$?"
  if [ -x "$wd/build/inimerse" ]; then
    echo "  BIN_OK $(sha256sum "$wd/build/inimerse" | cut -c1-16)"
  else
    echo "  BIN_MISSING"; tail -20 "$log"
  fi
done
if [ "${RAN:-0}" -eq 0 ]; then
  echo "ALLDONE measured=0 declared=3 -- every declared reference is MISSING; this is not a pass"
  exit 2
fi
echo "ALLDONE measured=$RAN declared=3"
