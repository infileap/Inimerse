import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

for tag, path in (("HEAD", "tools/.old283.py"), ("worktree", "tools/check_line_refs.py")):
    m = load(path, "clr_" + tag)
    sys.argv = ["check_line_refs.py"]
    rc = m.main()
    print(tag, "main() rc", rc)
