"""Copies what players get into a folder: the base pack, and the add-ons beside it.

    python tools/build.py --out "<resourcepacks folder>" --version 26.4
"""
import argparse
import json
import re
import shutil
from pathlib import Path

import common

VALID_PATH = re.compile(r"^[a-z0-9_.\-/]+$")
ADDONS = {"extras": "Extras", "dark": "Dark"}
SHIPPED = (".png", ".json", ".mcmeta", ".txt", ".ogg", ".fsh", ".vsh", ".glsl", ".ttf", ".otf")


def ctm_only(meta):
    try:
        data = common.read_json(meta)
    except json.JSONDecodeError:
        return False
    return set(data) == {"ctm"}


def ships(rel, src, namespaces):
    ns = rel.split("/")[0]
    if ns not in namespaces or not VALID_PATH.match(rel) or not rel.endswith(SHIPPED):
        return False
    # The old CTM mod's sheets live on in the Fusion add-on
    if rel.endswith("_ctm.png") or (rel.endswith(".png.mcmeta") and ctm_only(src)):
        return False
    return True


def copy_tree(files, dst):
    if dst.exists():
        shutil.rmtree(dst)
    for rel, src in files:
        out = dst / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--version", default="26.4")
    ap.add_argument("--name", default="Unity")
    args = ap.parse_args()
    out = Path(args.out)

    namespaces = {p.name for p in common.vanilla(args.version).iterdir() if p.is_dir()} | {"unity"}
    assets = common.ROOT / "assets"
    files, left = [], []
    for rel, src in common.walk(assets).items():
        (files if ships(rel, src, namespaces) else left).append((rel, src))
    files = [("assets/" + r, s) for r, s in files]
    files += [(n, common.ROOT / n) for n in ("pack.mcmeta", "pack.png", "LICENSE.md") if (common.ROOT / n).exists()]
    copy_tree(files, out / f"{args.name} {args.version}")
    print(f"{args.name} {args.version}: {len(files)} files, {len(left)} left out")

    for addon in sorted((common.ROOT / "addons").glob("*/pack.mcmeta")):
        name = f"{args.name} {args.version} {ADDONS.get(addon.parent.name, addon.parent.name.title())}"
        copy_tree(list(common.walk(addon.parent).items()), out / name)
        print(f"{name}: goes above the base pack")


if __name__ == "__main__":
    main()
