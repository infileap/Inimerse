import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

old = load("tools/.old283.py", "clr_old")
new = load("tools/check_line_refs.py", "clr_new")
for tag, m in (("old", old), ("new", new)):
    b, behind = m.base_scan()
    r = m.scan()
    print(tag, "base na", len(b["no_anchor"]), "now na", len(r["no_anchor"]))
    kb = {(x[0], x[1], x[4], x[5]) for x in b["no_anchor"]}
    kn = {(x[0], x[1], x[4], x[5]) for x in r["no_anchor"]}
    print("  only base:", len(kb-kn), "only now:", len(kn-kb))
