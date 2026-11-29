import importlib.util, sys
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)

def census(tag):
    named_lines = 0
    numbered_lines = 0
    numbers = 0
    targets_lines = 0
    targets_numbers = 0
    guarded_lines = 0
    guarded_numbers = 0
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
                named_lines += 1
                nums = [int(mm.group(1)) for mm in m.NUMBER.finditer(line)]
                nums = [n for n in nums if n >= 1]
                names_target = any(tok in m.TARGETS for _s, _e, tok in mentions)
                if names_target:
                    targets_lines += 1
                    targets_numbers += len(nums)
                if nums:
                    numbered_lines += 1
                    numbers += len(nums)
                if names_target and nums:
                    guarded_lines += 1
                    guarded_numbers += len(nums)
    print(f"{tag}: named_lines={named_lines} target_lines={targets_lines} "
          f"target_numbers={targets_numbers} numbered_lines={numbered_lines} "
          f"numbers={numbers} guarded_lines={guarded_lines} "
          f"guarded_numbers={guarded_numbers}")

census("worktree")
saved = m.TREE
for base in ("fca60a25f60cad572be1b2181f2c56a933c3abb8", "1c6b3381f3db8b77ca90c53ae5737dfa3698624f"):
    m.TREE = m.Tree(base)
    census("base " + base[:8])
m.TREE = saved
