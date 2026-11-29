import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

old = load("tools/.old283.py", "clr_old")
new = load("tools/check_line_refs.py", "clr_new")
ro = old.scan(); rn = new.scan()
for tag, r in (("old", ro), ("new", rn)):
    oor = {(x[0], x[1], x[2], x[3]) for x in r["out_of_range"]}
    na = {(x[0], x[1], x[4], x[5]) for x in r["no_anchor"]}
    held = {(x[0], x[1], x[2]) for x in r["held_rows"]}
    print(tag, "oor", len(oor), "na", len(na), "held", len(held))
    if tag == "old":
        o_old, n_old, h_old = oor, na, held
    else:
        print("  oor only old:", sorted(o_old - oor)[:6])
        print("  oor only new:", sorted(oor - o_old)[:6])
        print("  na only old:", len(n_old - na), "na only new:", len(na - n_old))
        print("  held only old:", len(h_old - held), "held only new:", len(held - h_old))
