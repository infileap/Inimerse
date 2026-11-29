import importlib.util, sys, re
from pathlib import Path
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)

NUMBER = m.NUMBER
skipped_lines = 0
skipped_refs = 0
by_doc = {}
targets = {t for t in m.TARGETS}
# classify skipped references: does the named file exist? does the line exist?
oor_by_file = {}
oor_rows = []
no_target_but_named = 0
for rel in m.docs_markdown():
    text = m.TREE.text(rel)
    if text is None: continue
    for first, last, lines in m.paragraphs(text):
        for offset, line in enumerate(lines):
            lineno = first + offset
            mentions = m.file_mentions(line)
            for _s, _e, token in m.link_mentions(line, rel):
                if token not in {t for _a, _b, t in mentions}:
                    mentions = mentions + [(_s, _e, token)]
            mentions.sort()
            if not mentions: continue
            if any(tok in targets for _s, _e, tok in mentions):
                continue
            skipped_lines += 1
            nums = [int(mm.group(1)) for mm in NUMBER.finditer(line)]
            if not nums: continue
            skipped_refs += len(nums)
            by_doc[rel] = by_doc.get(rel, 0) + len(nums)
            # owner rule
            for mm in NUMBER.finditer(line):
                number = int(mm.group(1))
                owner = None
                for _st, end, token in mentions:
                    if end <= mm.start() + 1:
                        owner = token
                if owner is None: continue
                tl = m.lines_of(owner)
                if tl is None: continue
                if number > len(tl):
                    oor_by_file[owner] = oor_by_file.get(owner, 0) + 1
                    oor_rows.append((rel, lineno, number, owner, len(tl)))
print("skipped lines (name a tracked file, no TARGET):", skipped_lines)
print("skipped references (`:N` on those lines):", skipped_refs)
print("out-of-range among them:", len(oor_rows))
print("distinct files:", len(oor_by_file))
for k, v in sorted(oor_by_file.items(), key=lambda x: -x[1])[:15]:
    print("  ", k, v)
print("sample rows:")
for r in oor_rows[:12]:
    print("  ", r)
