import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

for tag, path in (("HEAD", "tools/.old283.py"), ("worktree", "tools/check_line_refs.py")):
    m = load(path, "clr_" + tag)
    b, behind = m.base_scan()
    r = m.scan()
    kb = [(x[0], x[1], x[4], x[5], x[6]) for x in b["no_anchor"]]
    kn = [(x[0], x[1], x[4], x[5], x[6]) for x in r["no_anchor"]]
    print(tag, "base", len(kb), "now", len(kn))
    if tag == "HEAD":
        hkb, hkn = kb, kn
    else:
        sb, sn = set(hkb), set(hkn)
        print("  base-only:", len(sb - sn), "now-only:", len(sn - sb))
        print("  sample base-only:", sorted(sb - sn)[:4])
        print("  sample now-only :", sorted(sn - sb)[:4])
