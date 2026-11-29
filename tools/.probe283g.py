import importlib.util, sys
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)

def census(tag):
    rows_named = 0        # lines that name a tracked file
    lines_with_number = 0 # of those, lines that carry a :N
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
                nums = [int(mm.group(1)) for mm in m.NUMBER.finditer(line)]
                nums = [n for n in nums if n >= 1]
                names_target = any(tok in m.TARGETS for _s, _e, tok in mentions)
                if names_target:
                    targets_lines += 1
                    targets_numbers += len(nums)
                if nums:
                    lines_with_number += 1
                    numbers += len(nums)
                if names_target and nums:
                    guarded_lines += 1
                    guarded_numbers += len(nums)
    print(f"{tag}: named={rows_named} ...")
    print(f"  target_lines={targets_lines} target_numbers={targets_numbers}")
    print(f"  numbered_lines={lines_with_number} numbered_numbers={numbers}")
    print(f"  guarded_lines={guarded_lines} guarded_numbers={guarded_numbers}")

census("worktree")
