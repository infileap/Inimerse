import importlib.util, sys
from collections import Counter
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)

# Which of the 89 out-of-range rows in the skipped set are REAL pointers
# (the sentence is telling a reader where to look) vs records (the number
# was measured on some other tree)?
rows = []
targets = set(m.TARGETS)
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
            if any(tok in targets for _s, _e, tok in mentions): continue
            for mm in m.NUMBER.finditer(line):
                number = int(mm.group(1))
                owner = None
                for _st, end, token in mentions:
                    if end <= mm.start() + 1:
                        owner = token
                if owner is None: continue
                tl = m.lines_of(owner)
                if tl is None: continue
                if number > len(tl):
                    rows.append((rel, lineno, number, owner, len(tl), line[:100]))
print("rows:", len(rows))
by_doc = Counter(r[0] for r in rows)
for k, v in by_doc.most_common():
    print(f"  {k}: {v}")
print()
for r in rows[:10]:
    print(r[0], r[1], "->", r[2], "in", r[3], f"({r[4]} lines)")
    print("    ", r[5])
