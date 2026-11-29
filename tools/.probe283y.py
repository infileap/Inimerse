import importlib.util, sys

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
    return m

m = load("tools/check_line_refs.py", "clr")
r = m.scan()
print("probe: held", r["held"], "na", len(r["no_anchor"]), "oor", len(r["out_of_range"]),
      "citations", len(r["citations"]), "mention_lines", r["mention_lines"],
      "inline_lines", r["inline_lines"], "input_set_n", r["input_set_n"])
