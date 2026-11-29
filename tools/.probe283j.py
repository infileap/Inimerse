import importlib.util, sys
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)

all_numbers = 0
on_named = 0
on_unnamed = 0
unnamed_lines = 0
for rel in m.docs_markdown():
    text = m.TREE.text(rel)
    for first, last, lines in m.paragraphs(text):
        for offset, line in enumerate(lines):
            nums = [int(mm.group(1)) for mm in m.NUMBER.finditer(line)]
            nums = [n for n in nums if n >= 1]
            if not nums:
                continue
            all_numbers += len(nums)
            mentions = m.file_mentions(line)
            for _s, _e, token in m.link_mentions(line, rel):
                if token not in {t for _a, _b, t in mentions}:
                    mentions = mentions + [(_s, _e, token)]
            mentions.sort()
            if mentions:
                on_named += len(nums)
            else:
                on_unnamed += len(nums)
                unnamed_lines += 1
print(f"all_numbers={all_numbers} on_lines_naming_a_tracked_file={on_named} "
      f"on_lines_naming_nothing={on_unnamed} (such lines: {unnamed_lines})")
