import importlib.util, sys
from collections import Counter
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)

def census(tag):
    cited_lines = 0; cited_numbers = 0
    watched_lines = 0; watched_numbers = 0
    un_lines = 0; un_numbers = 0
    un_oor = 0; un_oor_files = Counter()
    owners = Counter()
    for rel in m.docs_markdown():
        text = m.TREE.text(rel)
        for first, last, lines in m.paragraphs(text):
            for off, line in enumerate(lines):
                mentions = m.file_mentions(line)
                for _s, _e, tok in m.link_mentions(line, rel):
                    if tok not in {t for _a, _b, t in mentions}:
                        mentions = mentions + [(_s, _e, tok)]
                mentions.sort()
                if not mentions:
                    continue
                nums = [mm for mm in m.NUMBER.finditer(line) if int(mm.group(1)) >= 1]
                if not nums:
                    continue
                cited_lines += 1; cited_numbers += len(nums)
                names_a_target = any(tok in m.TARGETS for _s, _e, tok in mentions)
                if names_a_target:
                    watched_lines += 1; watched_numbers += len(nums)
                    for mm in nums:
                        owner = None
                        for _st, end, tok in mentions:
                            if end <= mm.start() + 1:
                                owner = tok
                        owners[owner if owner in m.TARGETS else ("<other>" if owner else "<none>")] += 1
                else:
                    un_lines += 1; un_numbers += len(nums)
                    for mm in nums:
                        owner = None
                        for _st, end, tok in mentions:
                            if end <= mm.start() + 1:
                                owner = tok
                        if owner:
                            tl = m.TREE.lines(owner)
                            if tl is not None and int(mm.group(1)) > len(tl):
                                un_oor += 1; un_oor_files[owner] += 1
    print(f"--- {tag} ---")
    print(f"cited lines={cited_lines} numbers={cited_numbers}")
    print(f"watched lines={watched_lines} numbers={watched_numbers}")
    print(f"unwatched lines={un_lines} numbers={un_numbers} unwatched_out_of_range={un_oor}")
    print(f"watched owner classes: {dict(owners)}")
    if un_oor_files:
        print(f"unwatched oor by file (top 8): {un_oor_files.most_common(8)}")
    return cited_lines, cited_numbers, watched_lines, watched_numbers, un_lines, un_numbers, un_oor

saved = m.TREE
now = census("worktree")
for base in ("fca60a25f60cad572be1b2181f2c56a933c3abb8", "1c6b3381f3db8b77ca90c53ae5737dfa3698624f"):
    m.TREE = m.Tree(base)
    b = census("base " + base[:8])
    print(f"   deltas vs worktree: cited_lines {now[0]-b[0]}, cited_numbers {now[1]-b[1]}, watched_lines {now[2]-b[2]}, unwatched_lines {now[4]-b[4]}, unwatched_oor {now[6]-b[6]}")
m.TREE = saved
