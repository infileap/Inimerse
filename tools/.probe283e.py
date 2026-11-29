import importlib.util, sys
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)
r = m.scan()
for row in r["held_rows"]:
    if row[0] == "docs/BOARD.md" and row[1] == 64 and row[2] == 421:
        print("HELD:", row)
for c in r["coincident"]:
    if c[0] == "docs/BOARD.md" and c[1] == 64:
        print("COINCIDENT:", c)
