import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

old = load("tools/.old283.py", "clr_old")
new = load("tools/check_line_refs.py", "clr_new")

def na(m):
    r = m.scan()
    return {(x[0], x[1], x[4], x[5]) for x in r["no_anchor"]}

ko, kn = na(old), na(new)
print("old", len(ko), "new", len(kn))
print("only old:", sorted(ko - kn))
print("only new:", sorted(kn - ko))
