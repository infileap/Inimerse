import importlib.util, sys, time
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)

def survey(tag):
    t0 = time.time()
    unguarded_lines = 0
    unguarded_numbers = 0
    oor = 0
    owners = set()
    docs = set()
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
                names_target = any(tok in m.TARGETS for _s, _e, tok in mentions)
                if names_target:
                    continue
                for mm in m.NUMBER.finditer(line):
                    number = int(mm.group(1))
                    if number < 1:
                        continue
                    unguarded_numbers += 1
                    owner = None
                    for _st, end, token in mentions:
                        if end <= mm.start() + 1:
                            owner = token
                    if owner is None:
                        continue
                    owners.add(owner)
                    docs.add(rel)
                    ol = m.TREE.lines(owner)
                    if ol and number > len(ol):
                        oor += 1
    print(f"{tag}: unguarded_numbers={unguarded_numbers} oor={oor} "
          f"owners_read={len(owners)} docs_with_unguarded={len(docs)} "
          f"elapsed={time.time()-t0:.1f}s")

survey("worktree")
