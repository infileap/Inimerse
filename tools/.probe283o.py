import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

new = load("tools/check_line_refs.py", "clr_new")
old = load("tools/.old283.py", "clr_old")
for tag, m in (("new", new), ("old", old)):
    saved = m.TREE
    m.TREE = m.Tree("1c6b3381f3db8b77ca90c53ae5737dfa3698624f")
    b = m.scan()
    m.TREE = saved
    r = m.scan()
    print(tag, "base na", len(b["no_anchor"]), "now na", len(r["no_anchor"]))
    kb = {(x[0], x[1], x[4], x[5]) for x in b["no_anchor"]}
    kn = {(x[0], x[1], x[4], x[5]) for x in r["no_anchor"]}
    print("   only base:", sorted(kb - kn)[:5])
    print("   only now :", sorted(kn - kb)[:5])
