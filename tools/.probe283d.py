import importlib.util, sys
from collections import Counter
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)

def census(tag):
    cand = 0; cand_refs = 0; named = 0; with_num = 0
    per_doc = Counter(); per_file = Counter()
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
                named += 1
                nums = [int(mm.group(1)) for mm in m.NUMBER.finditer(line) if int(mm.group(1)) >= 1]
                if not nums:
                    continue
                with_num += 1
                cand += 1
                cand_refs += len(nums)
                per_doc[rel] += 1
                for tok in {t for _a, _b, t in mentions}:
                    per_file[tok] += 1
    print(f"{tag}: lines naming a tracked file={named}; of those carrying a number={cand} ({cand_refs} numbers)")
    print(f"{tag}: top citing docs: {per_doc.most_common(6)}")
    return cand

saved = m.TREE
c_now = census("worktree")
for base in ("1c6b3381f3db8b77ca90c53ae5737dfa3698624f", "fca60a25f60cad572be1b2181f2c56a933c3abb8"):
    m.TREE = m.Tree(base)
    c = census("base " + base[:8])
    print(f"   -> excluded now = {c_now} - {c} = {c_now - c}")
m.TREE = saved
