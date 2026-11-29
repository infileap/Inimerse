import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

old = load("tools/.old283.py", "clr_old")
b, behind = old.base_scan()
r = old.scan()
print("old base_scan-then-scan:", len(r["no_anchor"]))
old2 = load("tools/.old283.py", "clr_old2")
r2 = old2.scan()
print("old scan-only:", len(r2["no_anchor"]))
old3 = load("tools/.old283.py", "clr_old3")
old3.base_scan()
r3 = old3.scan()
print("old base_scan-then-scan (fresh load):", len(r3["no_anchor"]))
