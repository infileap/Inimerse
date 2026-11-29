import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

for tag, path in (("HEAD", "tools/.old283.py"), ("worktree", "tools/check_line_refs.py")):
    m = load(path, "clr_" + tag)
    b, behind = m.base_scan()
    r = m.scan()
    print(tag, "base na", len(b["no_anchor"]), "now na", len(r["no_anchor"]),
          "delta", len(r["no_anchor"]) - len(b["no_anchor"]))
