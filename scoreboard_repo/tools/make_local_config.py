"""
One-time migration helper. Reads an OLD all-in-one config.py and the NEW
default config.py, and writes a config_local.py holding only what the old
file changed.   usage: make_local_config.py OLD_CONFIG NEW_DEFAULTS > config_local.py
"""
import ast
import importlib.util
import os
import sys

old_path, new_path = sys.argv[1], sys.argv[2]


def load(path, name):
    os.environ["SCOREBOARD_CONFIG_LOCAL"] = "/nonexistent"   # defaults only
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {k: v for k, v in vars(mod).items() if k.isupper() or k.startswith("YAHOO") or k.startswith("ESPN")}


old, new = load(old_path, "old_cfg"), load(new_path, "new_cfg")
SKIP = {"DISPLAY_WIDTH", "DISPLAY_HEIGHT"}
LEAGUE_LISTS = {"LIVE_TICKER_LEAGUES", "RANKINGS_LEAGUES", "RACING_LEAGUES"}
out, notes, skipped = [], [], []


def literal(v):
    try:
        return ast.literal_eval(repr(v)) == v
    except Exception:  # noqa: BLE001
        return False


for name in sorted(old):
    if name in SKIP or name.startswith("_"):
        continue
    ov, nv = old[name], new.get(name)
    if name in new and ov == nv:
        continue
    if not literal(ov):
        skipped.append(name)
        continue
    if name in LEAGUE_LISTS and isinstance(ov, list) and name in new and all(e in nv for e in ov):
        notes.append(f"# {name}: yours was an older/shorter list - using the new defaults (they include everything you had).")
        continue
    if isinstance(ov, dict) and isinstance(nv, dict):
        diff = {k: v for k, v in ov.items() if k not in nv or nv[k] != v}
        if diff:
            out.append(f"{name}.update({diff!r})")
        continue
    out.append(f"{name} = {ov!r}")

print("# Your settings, carried over from your old config.py by the updater migration.")
print("# Edit freely - updates never touch this file. See config_local.py.example.")
for n in notes:
    print(n)
print()
for line in out:
    print(line)
if skipped:
    print()
    print("# Not carried over automatically (not plain values) - check these by hand:", ", ".join(skipped))
    sys.stderr.write("NOTE: could not carry over: " + ", ".join(skipped) + "\n")
