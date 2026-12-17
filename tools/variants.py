"""Random block variants. The blockstate is the only file you edit.

    python tools/variants.py              share of each variant per block
    python tools/variants.py dirt gravel  just those blocks
    python tools/variants.py --sync       make missing variant models
    python tools/variants.py --add dirt_alt8 --weight 5

To add a variant: drop the texture in assets/unity/textures/block (dirt_alt8.png, or
basalt_side_alt5.png + basalt_top_alt5.png for multi-texture blocks) and run --add.
It copies every entry of the base model in every group of the blockstate (each log
axis, each mushroom face, each rotation) with the new model and weight, then makes the
model: a copy of the base block's model with every texture that has a matching _alt8
version swapped in. Tune the weights by hand after.
"""
import argparse
import json
import re
from collections import defaultdict

import common
from common import ROOT, read_json, split_id

ASSETS = ROOT / "assets"
SUFFIX = re.compile(r"(.+?)(_alt\d*|\d+)$")


def find(kind, ref, van):
    ns, p = split_id(ref)
    for root in (ASSETS, van):
        f = root / ns / kind / (p + (".json" if kind == "models" else ".png"))
        if f.exists():
            return f


def weighted_lists(state):
    if "variants" in state:
        for key, v in state["variants"].items():
            if isinstance(v, list) and len(v) > 1:
                yield key or "(all)", v
    for i, part in enumerate(state.get("multipart", [])):
        if isinstance(part["apply"], list) and len(part["apply"]) > 1:
            yield f"part {i + 1}", part["apply"]


def report(names):
    for f in sorted((ASSETS / "minecraft" / "blockstates").glob("*.json")):
        if names and f.stem not in names:
            continue
        groups = list(weighted_lists(read_json(f)))
        if not groups:
            continue
        # Every property key repeats the same mix, so the first one tells the story
        key, entries = groups[0]
        share = defaultdict(int)
        for e in entries:
            share[split_id(e["model"])[1].rsplit("/", 1)[-1]] += e.get("weight", 1)
        total = sum(share.values())
        rotated = sum(1 for e in entries if any(e.get(a) for a in "xyz"))
        print(f"{f.stem}  ({len(groups)} groups, {len(entries)} entries, {rotated} rotated)")
        for m, w in share.items():
            print(f"  {100 * w / total:5.1f}%  {m}")


def derive(name, van):
    m = SUFFIX.match(name)
    if not m:
        return None
    base, suffix = m.groups()
    src = find("models", f"minecraft:block/{base}", van)
    if not src:
        return None
    model = read_json(src)
    textures = {}
    for slot, ref in (model.get("textures") or {}).items():
        if isinstance(ref, str) and not ref.startswith("#"):
            alt = "unity:" + split_id(ref)[1] + suffix
            ref = alt if find("textures", alt, van) else ref
        textures[slot] = ref
    if textures == model.get("textures"):
        return None
    return {"parent": model.get("parent", f"minecraft:block/{base}"), "textures": textures}


def sync():
    van = common.vanilla(common.CURRENT)
    made, stuck = [], []
    for f in sorted((ASSETS / "minecraft" / "blockstates").glob("*.json")):
        refs = set()
        for _, entries in weighted_lists(read_json(f)):
            refs.update(e["model"] for e in entries)
        for ref in sorted(refs):
            ns, p = split_id(ref)
            if ns != "unity" or find("models", ref, van):
                continue
            model = derive(p.rsplit("/", 1)[-1], van)
            if model is None:
                stuck.append(ref)
                continue
            out = ASSETS / "unity" / "models" / (p + ".json")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(model, indent=4) + "\n", encoding="utf-8")
            made.append(ref)
    for ref in made:
        print(f"made {ref}")
    for ref in stuck:
        print(f"can't make {ref}: no texture with that suffix, or no base model to copy. Make this one by hand")
    if not made and not stuck:
        print("every variant has its model")


def add(name, weight):
    m = SUFFIX.match(name)
    if not m:
        raise SystemExit(f"{name} needs a suffix like _alt8 or 2")
    base = m.group(1)
    f = ASSETS / "minecraft" / "blockstates" / f"{base}.json"
    if not f.exists():
        raise SystemExit(f"no blockstate for {base} in the pack yet")
    lines = f.read_text(encoding="utf-8-sig").splitlines()
    new_ref = f"unity:block/{name}"
    if new_ref in "\n".join(lines):
        raise SystemExit(f"{base} already has {name}")
    added = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        try:
            entry = json.loads(line.strip().rstrip(","))
        except ValueError:
            i += 1
            continue
        if not isinstance(entry, dict) or "model" not in entry:
            i += 1
            continue
        # Find the end of this one-line-per-entry list, copying the base model's entries
        j, copies = i, []
        while j < len(lines):
            try:
                e = json.loads(lines[j].strip().rstrip(","))
            except ValueError:
                break
            if not isinstance(e, dict) or "model" not in e:
                break
            if split_id(e["model"])[1] == f"block/{base}":
                indent = lines[j][: len(lines[j]) - len(lines[j].lstrip())]
                e = {**e, "model": new_ref, "weight": weight}
                copies.append(indent + json.dumps(e).replace("{", "{ ", 1)[:-1] + " }")
            j += 1
        if copies:
            lines[j - 1] = lines[j - 1].rstrip().rstrip(",") + ","
            lines[j:j] = [c + "," for c in copies[:-1]] + [copies[-1]]
            added += len(copies)
            j += len(copies)
        i = j
    if not added:
        raise SystemExit(f"{base}'s blockstate has no one-line {base} entries to copy. Add {name} by hand, then --sync")
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"added {added} entries to {f.name}")
    sync()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("blocks", nargs="*")
    ap.add_argument("--sync", action="store_true")
    ap.add_argument("--add", metavar="MODEL")
    ap.add_argument("--weight", type=int, default=1)
    args = ap.parse_args()
    if args.add:
        add(args.add, args.weight)
    elif args.sync:
        sync()
    else:
        report(set(args.blocks))


if __name__ == "__main__":
    main()
