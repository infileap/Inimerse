import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

old = load("tools/.old283.py", "clr_old")
new = load("tools/check_line_refs.py", "clr_new")

def graded(m):
    """Every graded reference row: (doc, lineno, number, owner)."""
    rows = []
    for rel in m.docs_markdown():
        text = m.TREE.text(rel)
        for first, last, lines in m.paragraphs(text):
            for offset, line in enumerate(lines):
                mentions = m.file_mentions(line)
                for _s, _e, token in m.link_mentions(line, rel):
                    if token not in {t for _a, _b, t in mentions}:
                        mentions = mentions + [(_s, _e, token)]
                mentions.sort()
                if not mentions:
                    continue
                if not any(tok in m.TARGETS for _s, _e, tok in mentions):
                    continue
                for mm in m.NUMBER.finditer(line):
                    number = int(mm.group(1))
                    if number < 1:
                        continue
                    owner = None
                    for _st, end, token in mentions:
                        if end <= mm.start() + 1:
                            owner = token
                    rows.append((rel, first + offset, number, owner))
    return rows

ro, rn = graded(old), graded(new)
print("old", len(ro), "new", len(rn))
so, sn = set(ro), set(rn)
print("only old:", sorted(so - sn)[:10])
print("only new:", sorted(sn - so)[:10])
