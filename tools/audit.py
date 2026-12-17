"""Checks the pack against a vanilla version and writes a markdown report.

    python tools/audit.py --version 26.4 --out _plans/26.4-audit.md

Covers broken references, blockstates that don't fit the version's block states, the
random/rotation variants, textures the pack is missing, files nothing uses, and paths the
game refuses to load.
"""
import argparse
import itertools
import json
import re
from collections import defaultdict
from pathlib import Path

from PIL import Image

import common

ASSETS = common.ROOT / "assets"
VALID_PATH = re.compile(r"^[a-z0-9_.\-/]+$")


class Pack:

    def __init__(self, version):
        self.vanilla = common.vanilla(version)
        self.files = {}
        for root, layer in ((self.vanilla, "vanilla"), (ASSETS, "pack")):
            for ns_dir in Path(root).iterdir():
                if ns_dir.is_dir():
                    for rel, p in common.walk(ns_dir).items():
                        self.files[(ns_dir.name, rel)] = (layer, p)

    def get(self, ns, rel):
        return self.files.get((ns, rel))

    def pack_files(self, kind, ns=None):
        for (n, rel), (layer, p) in self.files.items():
            if layer == "pack" and rel.startswith(kind + "/") and (ns is None or n == ns):
                yield n, rel[len(kind) + 1:], p

    def vanilla_files(self, kind):
        for (n, rel), (layer, p) in self.files.items():
            if n == "minecraft" and rel.startswith(kind + "/") and (ASSETS / n / rel).exists() is False:
                yield rel[len(kind) + 1:], p


def model_entries(state):
    if "variants" in state:
        for key, v in state["variants"].items():
            for m in v if isinstance(v, list) else [v]:
                yield key, m
    for part in state.get("multipart", []):
        apply = part.get("apply", {})
        for m in apply if isinstance(apply, list) else [apply]:
            yield None, m


def parse_key(key):
    if not key:
        return {}
    return dict(kv.split("=", 1) for kv in key.split(","))


def vanilla_states(state):
    if "variants" in state:
        props = defaultdict(set)
        for key in state["variants"]:
            for k, v in parse_key(key).items():
                props[k].add(v)
        names = sorted(props)
        return names, props, [dict(zip(names, c)) for c in itertools.product(*(sorted(props[n]) for n in names))]
    props = defaultdict(set)

    def scan(cond):
        if isinstance(cond, dict):
            for k, v in cond.items():
                if k in ("OR", "AND"):
                    for c in v:
                        scan(c)
                else:
                    for x in str(v).split("|"):
                        props[k].add(x.lstrip("!"))
    for part in state.get("multipart", []):
        scan(part.get("when", {}))
    return sorted(props), props, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="26.4")
    ap.add_argument("--previous", default="1.21", help="the version the pack was last made for")
    ap.add_argument("--out", default="_plans/26.4-audit.md")
    args = ap.parse_args()
    pack = Pack(args.version)
    report = defaultdict(list)

    def texture_exists(ref, owner):
        ns, path = common.split_id(ref, "minecraft")
        if pack.get(ns, f"textures/{path}.png"):
            return True
        report["missing_texture"].append(f"`{owner}` wants `{ns}:{path}`")
        return False

    def model_exists(ref, owner):
        ns, path = common.split_id(ref, "minecraft")
        if pack.get(ns, f"models/{path}.json"):
            return True
        report["missing_model"].append(f"`{owner}` wants `{ns}:{path}`")
        return False

    used_models = set()
    used_textures = set()

    def walk_model(ns, path, seen=()):
        if (ns, path) in used_models or (ns, path) in seen:
            return
        used_models.add((ns, path))
        hit = pack.get(ns, f"models/{path}.json")
        if not hit:
            return
        try:
            data = common.read_json(hit[1])
        except json.JSONDecodeError as e:
            report["bad_json"].append(f"`{hit[1].relative_to(common.ROOT).as_posix()}`: {e}")
            return
        owner = f"{ns}:{path}"
        for val in (data.get("textures") or {}).values():
            ref = val.get("sprite") if isinstance(val, dict) else val
            if isinstance(ref, str) and not ref.startswith("#"):
                tns, tpath = common.split_id(ref)
                used_textures.add((tns, tpath))
                if hit[0] == "pack":
                    texture_exists(ref, owner)
        if "parent" in data:
            pns, ppath = common.split_id(data["parent"])
            if ppath.startswith("builtin/"):
                return
            if hit[0] == "pack":
                model_exists(data["parent"], owner)
            walk_model(pns, ppath, seen + ((ns, path),))

    # Blockstates
    variants = []
    for ns, rel, p in pack.pack_files("blockstates"):
        name = rel[:-5] if rel.endswith(".json") else rel
        if not rel.endswith(".json"):
            report["stray_files"].append(p.relative_to(common.ROOT).as_posix())
            continue
        try:
            state = common.read_json(p)
        except json.JSONDecodeError as e:
            report["bad_json"].append(f"`{p.relative_to(common.ROOT).as_posix()}`: {e}")
            continue
        van = common.vanilla(args.version) / "minecraft" / "blockstates" / rel
        if ns == "minecraft" and not van.exists():
            report["unknown_block"].append(f"`{name}`: no such block in {args.version}, the file does nothing")
        weighted = 0
        rotated = 0
        for key, m in model_entries(state):
            ref = m.get("model", "")
            if model_exists(ref, f"blockstates/{name}"):
                walk_model(*common.split_id(ref))
            if isinstance(state.get("variants", {}).get(key), list):
                weighted += 1
            if m.get("x") or m.get("y") or m.get("z"):
                rotated += 1
        if ns == "minecraft" and van.exists():
            vstate = common.read_json(van)
            names, props, combos = vanilla_states(vstate)
            if "variants" in state:
                for key in state["variants"]:
                    for k, v in parse_key(key).items():
                        if k not in props:
                            report["bad_state"].append(f"`{name}`: `{k}` isn't a property any more ({', '.join(names) or 'none'})")
                        elif v not in props[k]:
                            report["bad_state"].append(f"`{name}`: `{k}={v}` isn't a valid value")
                if combos:
                    keys = [parse_key(k) for k in state["variants"]]
                    missed = [c for c in combos if not any(all(c.get(a) == b for a, b in k.items()) for k in keys)]
                    if missed:
                        sample = ",".join(f"{a}={b}" for a, b in missed[0].items())
                        report["bad_state"].append(f"`{name}`: {len(missed)} of {len(combos)} states have no model, e.g. `{sample}`")
            elif "multipart" in state and "multipart" not in vstate:
                report["bad_state"].append(f"`{name}`: pack uses multipart, vanilla uses variants. Check it by hand")
        if weighted:
            variants.append((name, weighted, rotated))

    # Item definitions and models
    for rel, p in pack.vanilla_files("items"):
        data = common.read_json(p)
        for ref in re.findall(r'"(?:model|base)":\s*"([^"]+)"', json.dumps(data)):
            walk_model(*common.split_id(ref))
    for ns, rel, p in pack.pack_files("items"):
        data = common.read_json(p)
        for ref in re.findall(r'"(?:model|base)":\s*"([^"]+)"', json.dumps(data)):
            if model_exists(ref, f"items/{rel}"):
                walk_model(*common.split_id(ref))
    for rel, p in pack.vanilla_files("blockstates"):
        for _, m in model_entries(common.read_json(p)):
            walk_model(*common.split_id(m["model"]))

    for ns, rel, p in pack.pack_files("models"):
        if not rel.endswith(".json"):
            report["stray_files"].append(p.relative_to(common.ROOT).as_posix())
            continue
        if (ns, rel[:-5]) not in used_models:
            walk_model(ns, rel[:-5])  # still check what it points at
            used_models.discard((ns, rel[:-5]))
            report["orphan_model"].append(f"`{ns}:{rel[:-5]}`")
            try:
                if "overrides" in common.read_json(p):
                    report["item_overrides"].append(f"`{ns}:{rel[:-5]}`")
            except json.JSONDecodeError:
                pass
        else:
            try:
                if "overrides" in common.read_json(p):
                    report["item_overrides"].append(f"`{ns}:{rel[:-5]}`")
            except json.JSONDecodeError:
                pass

    # Textures
    vt = common.vanilla(args.version) / "minecraft" / "textures"
    prev = common.vanilla(args.previous) / "minecraft" / "textures"
    vanilla_tex = {k for k in common.walk(vt) if k.endswith(".png")}
    prev_tex = set(common.walk(prev))
    for ns, rel, p in pack.pack_files("textures"):
        rp = p.relative_to(ASSETS).as_posix()
        if not VALID_PATH.match(rp):
            report["invalid_path"].append(f"`{rp}`")
        if not rel.endswith(".png"):
            if not rel.endswith(".mcmeta"):
                report["stray_files"].append(rp)
            continue
        tid = rel[:-4]
        if ns != "minecraft":
            if (ns, tid) not in used_textures:
                report["unused_texture"].append(f"`{ns}:{tid}`")
            continue
        try:
            Image.open(p).close()
        except Exception:
            report["odd_png"].append(f"`{rp}`")
            continue
        if rel in vanilla_tex:
            # Metadata only counts from the pack that has the png, so vanilla's nine-slice is lost
            if (vt / (rel + ".mcmeta")).exists() and not Path(str(p) + ".mcmeta").exists():
                report["lost_mcmeta"].append(f"`{rel}`")
            with Image.open(p) as a, Image.open(vt / rel) as b:
                if a.size[0] * b.size[1] != a.size[1] * b.size[0] and not (vt / (rel + ".mcmeta")).exists() and not Path(str(p) + ".mcmeta").exists():
                    report["shape"].append(f"`{rel}` is {a.size[0]}x{a.size[1]}, vanilla is {b.size[0]}x{b.size[1]}")
        elif (ns, tid) not in used_textures and not tid.endswith("_ctm"):
            report["unused_texture"].append(f"`minecraft:{tid}`")

    have = {rel for _, rel, _ in pack.pack_files("textures", "minecraft")}
    missing = defaultdict(lambda: [0, 0])
    missing_new = defaultdict(list)
    for rel in sorted(vanilla_tex):
        if rel in have or rel.startswith("font/"):
            continue
        group = "/".join(rel.split("/")[:2]) if rel.startswith(("entity/", "gui/sprites")) else rel.split("/")[0]
        if rel.startswith("gui/sprites/"):
            group = "/".join(rel.split("/")[:3])
        if rel in prev_tex:
            missing[group][0] += 1
        else:
            missing[group][1] += 1
            missing_new[group].append(rel[:-4].split("/")[-1])

    migrate_log = Path(__file__).resolve().parent / "data" / f"migrate-{args.version}.json"
    mlog = json.loads(migrate_log.read_text()) if migrate_log.exists() else {}

    write(args, report, variants, missing, missing_new, mlog, len(vanilla_tex), len(have & vanilla_tex))


def write(args, report, variants, missing, missing_new, mlog, n_vanilla, n_have):
    out = []
    w = out.append
    w(f"# Unity on {args.version}: audit\n")
    w(f"Made by `tools/audit.py`. Covers {n_have} of {n_vanilla} vanilla {args.version} textures.\n")

    sections = [
        ("bad_json", "Files the game can't parse"),
        ("invalid_path", "Paths the game refuses (uppercase or spaces)"),
        ("odd_png", "PNGs that standard tools can't read (16-bit and the like), worth re-saving as 8-bit"),
        ("missing_model", "Models that point at nothing"),
        ("missing_texture", "Textures that point at nothing"),
        ("unknown_block", "Blockstates for blocks that don't exist"),
        ("bad_state", "Blockstates that don't fit the block any more"),
        ("shape", "Textures with a different shape from vanilla"),
        ("lost_mcmeta", "Textures missing the .mcmeta vanilla has (nine-slice, animation)"),
        ("item_overrides", "Item models still using `overrides` (ignored since 1.21.4)"),
        ("stray_files", "Stray files"),
    ]
    for key, title in sections:
        items = sorted(set(report.get(key, [])))
        w(f"## {title} ({len(items)})\n")
        w("\n".join(f"- {i}" for i in items) + "\n" if items else "None.\n")

    w(f"## Random and rotated variants ({len(variants)} blockstates)\n")
    broken = {i.split("`")[1] for k in ("missing_model", "bad_state", "unknown_block") for i in report.get(k, []) if i.startswith("`blockstates/") or i.startswith("`")}
    w("| Blockstate | Weighted entries | Rotated entries | Status |\n|---|---|---|---|")
    for name, weighted, rotated in sorted(variants):
        bad = any(f"blockstates/{name}" == b or name == b for b in broken)
        w(f"| {name} | {weighted} | {rotated} | {'check' if bad else 'ok'} |")
    w("")

    if mlog:
        w("## What the migration did\n")
        w(f"- {len(mlog.get('texture_renames', {}))} textures moved to their new names")
        w(f"- {len(mlog.get('cut', []))} textures cut from old sheets into the new layouts (beds, signs, armor, GUI and so on)")
        w(f"- {len(mlog.get('json_moved', []))} models or blockstates renamed: " + ", ".join(f"`{x}`" for x in mlog.get("json_moved", [])))
        w(f"- {len(mlog.get('dropped_vanilla_copies', []))} files dropped because they were untouched copies of old vanilla")
        w(f"- {len(mlog.get('flags_carried', []))} texture flags copied from vanilla models")
        w("")
        mixed = [c for c in mlog.get("cut", []) if c["vanilla_fill"] > 0]
        if mixed:
            w(f"### Rebuilt with some vanilla pixels ({len(mixed)})\n")
            w("The new layout has parts the old one didn't. Those parts are vanilla for now.\n")
            w("| Texture | From | Vanilla share |\n|---|---|---|")
            for c in sorted(mixed, key=lambda c: -c["vanilla_fill"]):
                w(f"| `{c['target']}` | {', '.join(f'`{x}`' for x in c['from'])} | {c['vanilla_fill']:.0%} |")
            w("")
        needs = mlog.get("needs_art", [])
        if needs:
            w(f"### Needs art ({len(needs)})\n")
            w(f"Mostly vanilla after the cut, so vanilla ships for now. Drafts are in `_drafts/{args.version}/`.\n")
            w("| Texture | Vanilla share |\n|---|---|")
            for c in needs:
                w(f"| `{c['target']}` | {c['vanilla_fill']:.0%} |")
            w("")
        lost = mlog.get("retired_unused", [])
        if lost:
            w(f"### Unity art with nowhere to go ({len(lost)})\n")
            w("Vanilla dropped or redrew these, so the old art couldn't be carried over.\n")
            w("\n".join(f"- `{x}`" for x in lost) + "\n")

    w("## Vanilla textures Unity doesn't cover\n")
    w("| Folder | Existed in " + args.previous + " | New since |\n|---|---|---|")
    for group in sorted(missing, key=lambda g: -sum(missing[g])):
        old, new = missing[group]
        w(f"| {group} | {old} | {new} |")
    w("")
    w("### New since " + args.previous + "\n")
    for group in sorted(missing_new):
        names = missing_new[group]
        w(f"- **{group}** ({len(names)}): " + ", ".join(names))
    w("")

    for key, title in (("orphan_model", "Models nothing uses"), ("unused_texture", "Textures nothing uses")):
        items = sorted(set(report.get(key, [])))
        w(f"## {title} ({len(items)})\n")
        w("Unity's own extras, or files left behind by renames. Safe to delete once checked.\n")
        w(", ".join(items) + "\n" if items else "None.\n")

    path = common.ROOT / args.out
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {path}")
    for key in ("bad_json", "invalid_path", "missing_model", "missing_texture", "unknown_block", "bad_state", "shape", "orphan_model", "unused_texture"):
        print(f"  {key}: {len(set(report.get(key, [])))}")


if __name__ == "__main__":
    main()
