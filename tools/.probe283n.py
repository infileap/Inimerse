import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

new = load("tools/check_line_refs.py", "clr_new")
old = load("tools/.old283.py", "clr_old")

for tag, m in (("new", new), ("old", old)):
    r = m.scan()
    print(tag, "na", len(r["no_anchor"]), "held", r["held"])
    # count rows whose cited field is out of range
    oor_na = [x for x in r["no_anchor"] if x[6] == "<out of range>"]
    print("   na rows with cited == <out of range>:", len(oor_na))
