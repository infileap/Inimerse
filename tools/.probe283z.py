import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

old = load("tools/.old283.py", "clr_old")
ro = old.scan()
print("OLD probe: held", ro["held"], "na", len(ro["no_anchor"]), "oor", len(ro["out_of_range"]),
      "citations", len(ro["citations"]), "input_set_n", ro["input_set_n"])
new = load("tools/check_line_refs.py", "clr_new")
rn = new.scan()
print("NEW probe: held", rn["held"], "na", len(rn["no_anchor"]))
