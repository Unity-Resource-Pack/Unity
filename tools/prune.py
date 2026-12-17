"""Keeps assets/ down to what the game actually loads.

    python tools/prune.py            dry run, prints what it would do
    python tools/prune.py --apply

Vanilla copies and dead extras go. Art is never deleted: unused textures and
models move to src/unused, TO BE RETEXTURED to src/retexture, CTM sheets to
src/ctm. Extras still sitting in the minecraft namespace move to unity.
"""
import argparse
import json
import re
import shutil
from pathlib import Path

from PIL import Image

import common
from common import ROOT, read_json, split_id, walk

ASSETS = ROOT / "assets"
SRC = ROOT / "src"
VALID_PATH = re.compile(r"^[a-z0-9_.\-/]+$")
ATLAS_DIRS = ("block/", "item/")


def same_png(a, b):
    try:
        x, y = Image.open(a), Image.open(b)
        return x.size == y.size and x.convert("RGBA").tobytes() == y.convert("RGBA").tobytes()
    except OSError:
        return False


def same_json(a, b):
    try:
        return read_json(a) == read_json(b)
    except (ValueError, OSError):
        return False


def same_file(a, b):
    if a.suffix == ".png":
        return same_png(a, b)
    if a.suffix in (".json", ".mcmeta"):
        return same_json(a, b)
    return a.read_bytes() == b.read_bytes()


def model_refs(node, out):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("model", "base") and isinstance(v, str):
                out.add(v)
            else:
                model_refs(v, out)
    elif isinstance(node, list):
        for v in node:
            model_refs(v, out)


def texture_ids(model):
    for v in (model.get("textures") or {}).values():
        if isinstance(v, dict):
            v = v.get("sprite", "")
        if isinstance(v, str) and v and not v.startswith("#"):
            yield v


def ids(files, kind):
    """{ns:path} -> file for one asset kind (models, blockstates, items, textures)."""
    out = {}
    for rel, p in files.items():
        ns, _, rest = rel.partition("/")
        if rest.startswith(kind + "/"):
            out[f"{ns}:{rest[len(kind) + 1:]}"] = p
    return out


def full(ref):
    return "%s:%s" % split_id(ref)


class Plan:
    def __init__(self):
        self.moves = {}
        self.deletes = {}
        self.renames = {}

    def move(self, rel, where, why):
        self.moves[rel] = (where, why)

    def delete(self, rel, why):
        self.deletes[rel] = why


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    van_root = common.vanilla(common.CURRENT)
    van = walk(van_root)
    mine = walk(ASSETS)
    plan = Plan()
    vanilla_ns = {rel.split("/", 1)[0] for rel in van}

    for rel, p in mine.items():
        ns = rel.split("/", 1)[0]
        if ns not in vanilla_ns and ns != "unity":
            plan.delete(rel, f"{ns} namespace isn't loaded")
        elif not rel.endswith((".png", ".json", ".mcmeta", ".txt")):
            plan.delete(rel, "stray file")
        elif "TO BE RETEXTURED/" in rel:
            plan.move(rel, "retexture", "waiting on a retexture")
        elif rel.endswith("_ctm.png") or (rel.endswith(".mcmeta") and "ctm" in p.read_text(errors="ignore").lower()):
            plan.move(rel, "ctm", "CTM source for the connected add-ons")
        elif not VALID_PATH.match(rel):
            plan.move(rel, "unused", "name the game refuses")
    gone = lambda rel: rel in plan.moves or rel in plan.deletes

    # Vanilla copies. A PNG only counts when its mcmeta matches too, or the copy is there to switch off an animation
    for rel, p in mine.items():
        if gone(rel) or rel not in van or rel.endswith(".mcmeta"):
            continue
        if not same_file(p, van[rel]):
            continue
        if rel.endswith(".png"):
            m, vm = mine.get(rel + ".mcmeta"), van.get(rel + ".mcmeta")
            if bool(m) != bool(vm) or (m and not same_json(m, vm)):
                continue
            if m:
                plan.delete(rel + ".mcmeta", "same as vanilla")
        plan.delete(rel, "same as vanilla")

    live = {rel: p for rel, p in mine.items() if not gone(rel)}

    # What the game reaches: every blockstate and item definition, then model parents
    models = {**ids(van, "models"), **ids(live, "models")}
    roots = set()
    for kind in ("blockstates", "items"):
        defs = {**ids(van, kind), **ids(live, kind)}
        known = ids(van, kind)
        for key, p in defs.items():
            if key not in known:
                rel = next(r for r, q in live.items() if q == p)
                plan.move(rel, "unused", f"no {kind[:-1]} called {key} in {common.CURRENT}")
                continue
            model_refs(read_json(p), roots)
    reached, textures, todo = set(), set(), [full(r) for r in roots]
    while todo:
        key = todo.pop()
        if key in reached or key + ".json" not in models:
            continue
        reached.add(key)
        data = read_json(models[key + ".json"])
        if data.get("parent"):
            todo.append(full(data["parent"]))
        textures.update(full(t) for t in texture_ids(data))

    for rel in list(live):
        if gone(rel):
            continue
        ns, _, rest = rel.partition("/")
        if rest.startswith("models/") and rel.endswith(".json"):
            if f"{ns}:{rest[7:-5]}" not in reached:
                plan.move(rel, "unused", "no blockstate or item uses it")
        elif rest.startswith("textures/") and rel.endswith(".png"):
            tid = rest[9:-4]
            if rel in van or f"{ns}:{tid}" in textures:
                continue
            plan.move(rel, "unused", "nothing uses it")
            if rel + ".mcmeta" in live:
                plan.move(rel + ".mcmeta", "unused", "nothing uses it")

    # Extras still squatting in the minecraft namespace
    for rel in live:
        if gone(rel) or rel in van or not rel.startswith("minecraft/"):
            continue
        rest = rel.split("/", 1)[1]
        if rel.endswith(".mcmeta"):
            continue
        if rest.startswith(("textures/", "models/")) and not rest.startswith(("textures/entity", "textures/gui")):
            plan.renames[rel] = "unity/" + rest
            if rel + ".mcmeta" in live:
                plan.renames[rel + ".mcmeta"] = "unity/" + rest + ".mcmeta"
    renamed_ids = {}
    for old, new in plan.renames.items():
        kind = old.split("/")[1]
        if old.endswith(".mcmeta"):
            continue
        cut = len(kind) + 1
        o, n = old.split("/", 1)[1][cut:].rsplit(".", 1)[0], new.split("/", 1)[1][cut:].rsplit(".", 1)[0]
        renamed_ids.setdefault(kind, {})[f"minecraft:{o}"] = f"unity:{n}"

    report(plan, args.verbose)
    if args.apply:
        apply(plan, live, renamed_ids)


def report(plan, verbose):
    from collections import Counter
    for title, table in (("delete", plan.deletes), ("move to src", {k: f"{w}: {y}" for k, (w, y) in plan.moves.items()})):
        c = Counter(table.values())
        print(f"{title}: {len(table)}")
        for why, n in c.most_common():
            print(f"  {n:5}  {why}")
    print(f"minecraft extras to unity: {len(plan.renames)}")
    if verbose:
        for k, (w, y) in sorted(plan.moves.items()):
            print(f"    {w}: {k}  ({y})")
        for k, v in sorted(plan.renames.items()):
            print(f"    {k} -> {v}")


def rewrite(node, mapping, key=None, in_textures=False):
    if isinstance(node, dict):
        return {k: rewrite(v, mapping, k, in_textures or k == "textures") for k, v in node.items()}
    if isinstance(node, list):
        return [rewrite(v, mapping, key, in_textures) for v in node]
    if not isinstance(node, str) or key in ("type", "credit") or node.startswith("#"):
        return node
    is_model = not in_textures and key in ("model", "parent", "base")
    return mapping.get("models" if is_model else "textures", {}).get(full(node), node)


def changed_strings(a, b, out):
    if isinstance(a, dict):
        for k in a:
            changed_strings(a[k], b[k], out)
    elif isinstance(a, list):
        for x, y in zip(a, b):
            changed_strings(x, y, out)
    elif a != b:
        out[a] = b
    return out


def swap_refs(text, old, new):
    """Edits only the changed strings so the file keeps its hand formatting."""
    for a, b in changed_strings(old, new, {}).items():
        text = re.sub(r'(:\s*)"%s"' % re.escape(a), lambda m: m.group(1) + json.dumps(b), text)
    return text


def apply(plan, live, renamed_ids):
    for rel in plan.deletes:
        (ASSETS / rel).unlink()
    for rel, (where, _) in plan.moves.items():
        dst = SRC / where / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(ASSETS / rel, dst)
    for old, new in plan.renames.items():
        dst = ASSETS / new
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(ASSETS / old, dst)
    if renamed_ids:
        for p in ASSETS.rglob("*.json"):
            rel = p.relative_to(ASSETS).as_posix()
            if "/models/" not in rel and "/blockstates/" not in rel and "/items/" not in rel:
                continue
            data = read_json(p)
            new = rewrite(data, renamed_ids)
            if new != data:
                p.write_bytes(swap_refs(p.read_bytes().decode("utf-8-sig"), data, new).encode("utf-8"))
    for d in sorted((p for p in ASSETS.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        if not any(d.iterdir()):
            d.rmdir()


if __name__ == "__main__":
    main()
