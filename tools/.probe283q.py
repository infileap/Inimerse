import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

old = load("tools/.old283.py", "clr_old")
r1 = old.scan()
print("scan() alone          ->", len(r1["no_anchor"]))
old.base_scan()
r2 = old.scan()
print("scan() after base_scan->", len(r2["no_anchor"]))
old.base_scan()
r3 = old.scan()
print("scan() again          ->", len(r3["no_anchor"]))
