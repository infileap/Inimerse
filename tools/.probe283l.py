import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

new = load("tools/check_line_refs.py", "clr_new")
old = load("tools/.old283.py", "clr_old")
rn = new.scan()
ro = old.scan()
kn = {(x[0], x[1], x[4], x[5]) for x in rn["no_anchor"]}
ko = {(x[0], x[1], x[4], x[5]) for x in ro["no_anchor"]}
print("new na", len(rn["no_anchor"]), "old na", len(ro["no_anchor"]))
print("only in new:", sorted(kn - ko)[:10])
print("only in old:", sorted(ko - kn)[:10])
