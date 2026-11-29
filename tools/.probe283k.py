import importlib.util, sys
spec = importlib.util.spec_from_file_location("clr", "tools/check_line_refs.py")
m = importlib.util.module_from_spec(spec); sys.modules["clr"] = m; spec.loader.exec_module(m)
r = m.scan()
print("now: unanchored", len(r["no_anchor"]), "held", r["held"])
saved = m.TREE
m.TREE = m.Tree("1c6b3381f3db8b77ca90c53ae5737dfa3698624f")
b = m.scan()
print("base: unanchored", len(b["no_anchor"]), "held", b["held"])
m.TREE = saved
