import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

old = load("tools/.old283.py", "clr_old")
r1 = old.scan()
print("old scan1:", len(r1["no_anchor"]))
b, behind = old.base_scan()
r2 = old.scan()
print("old scan2:", len(r2["no_anchor"]))
# compare the rows
k1 = {(x[0], x[1], x[4], x[5]) for x in r1["no_anchor"]}
k2 = {(x[0], x[1], x[4], x[5]) for x in r2["no_anchor"]}
print("only in scan1:", sorted(k1 - k2)[:6])
print("only in scan2:", sorted(k2 - k1)[:6])
