import importlib.util, sys
from collections import Counter
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)

targets = set(m.TARGETS)
lines_named = 0        # lines that name ANY tracked file
lines_target = 0       # lines that name a TARGET
lines_other = 0        # lines that name a tracked file but no TARGET
refs_target = 0
refs_other = 0
oor_other = 0
oor_other_rows = []
other_files = Counter()
for rel in m.docs_markdown():
    text = m.TREE.text(rel)
    if text is None: continue
    for first, last, ls in m.paragraphs(text):
        for offset, line in enumerate(ls):
            lineno = first + offset
            mentions = m.file_mentions(line)
            for _s, _e, token in m.link_mentions(line, rel):
                if token not in {t for _a, _b, t in mentions}:
                    mentions = mentions + [(_s, _e, token)]
            mentions.sort()
            if not mentions: continue
            is_target = any(tok in targets for _s, _e, tok in mentions)
            nums = [int(mm.group(1)) for mm in m.NUMBER.finditer(line)]
            lines_named += 1
            if is_target:
                lines_target += 1
                refs_target += len(nums)
            else:
                lines_other += 1
                refs_other += len(nums)
                for mm in m.NUMBER.finditer(line):
                    number = int(mm.group(1))
                    owner = None
                    for _st, end, token in mentions:
                        if end <= mm.start() + 1:
                            owner = token
                    if owner is None: continue
                    tl = m.lines_of(owner)
                    if tl is None: continue
                    other_files[owner] += 1
                    if number > len(tl):
                        oor_other += 1
                        oor_other_rows.append((rel, lineno, number, owner, len(tl)))
print("lines naming a tracked file:", lines_named)
print("  of those naming a TARGET:", lines_target, " refs:", refs_target)
print("  of those naming only other files:", lines_other, " refs:", refs_other)
print("out-of-range inside the skipped set:", oor_other)
print("distinct cited files in the skipped set:", len(other_files))
for k, v in other_files.most_common(12):
    print("   ", k, v)
