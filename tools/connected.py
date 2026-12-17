"""Builds addons/extras: the hand-made extras in src/extras plus connected textures for every mod.

    python tools/connected.py
    python tools/connected.py --derive glass black_stained_glass

src/ctm/optifine is the one connected textures source, in OptiFine's CTM format (folders of
tiles plus a .properties). From it:

    Continuity, OptiFine   everything, copied as is
    Athena                 ctm_compact on full blocks and panes, through blockstate keys
    Fusion                 ctm_compact and horizontal (glass, iron, bookshelf...)

Each mod reads its own files and ignores the others', so it's all one pack. Fusion swaps the
block texture itself for a strip, so those go in fusion-overrides/, which only Fusion loads.
Athena has nothing for overlays, pillars or sugar cane, those stay Continuity only.

--derive rebuilds a ctm_compact set from the block's current texture, for anything with a
plain 1px border like glass. Use it after repainting the block.
"""
import argparse
import json
import re
import shutil

from PIL import Image

import common
from common import ROOT

OUT = ROOT / "addons" / "extras"
SRC = ROOT / "src" / "ctm" / "optifine"
EXTRAS = ROOT / "src" / "extras"
FUSION = "fusion-overrides"
# OptiFine tile order -> Fusion's. Compact is the same 5 pieces in the same order
FUSION_HORIZONTAL = [3, 0, 1, 2]
ATHENA_KEYS = ["particle", "empty", "vertical", "horizontal", "center"]


def read_props(path):
    props = {}
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()
    return props


def tile_list(spec):
    out = []
    for part in spec.split():
        m = re.fullmatch(r"(\d+)-(\d+)", part)
        out += [str(i) for i in range(int(m[1]), int(m[2]) + 1)] if m else [part.removesuffix(".png")]
    return out


def sets():
    for props_path in sorted(SRC.rglob("*.properties")):
        props = read_props(props_path)
        tiles = [props_path.parent / f"{t}.png" for t in tile_list(props.get("tiles", ""))]
        blocks = [b.removeprefix("minecraft:") for b in props.get("matchBlocks", "").split()]
        yield props_path, props, tiles, blocks


def texture_for(block, van):
    rel = f"minecraft/textures/block/{block}.png"
    for root in (ROOT / "assets", van):
        if (root / rel).exists():
            return root / rel
    return None


def save(img, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def continuity():
    shutil.copytree(SRC, OUT / "assets" / "minecraft" / "optifine" / "ctm")


def fusion(block, layout, tiles):
    imgs = [Image.open(t).convert("RGBA") for t in tiles]
    s = imgs[0].size[0]
    strip = Image.new("RGBA", (len(imgs) * s, s))
    for i, img in enumerate(imgs):
        strip.paste(img, (i * s, 0))
    out = OUT / FUSION / "assets" / "minecraft" / "textures" / "block" / f"{block}.png"
    save(strip, out)
    # Panes share the glass texture but differ in state, so same block is the test, not same state
    meta = {"fusion": {"type": "connecting", "layout": layout, "connections": {"type": "is_same_block"}}}
    (out.parent / (out.name + ".mcmeta")).write_text(json.dumps(meta, indent=4) + "\n", encoding="utf-8")


def athena(block, tiles, van):
    textures = {}
    for key, tile in zip(ATHENA_KEYS, tiles):
        rel = f"block/ctm/{block}/{key}"
        save(Image.open(tile).convert("RGBA"), OUT / "assets" / "unity" / "textures" / f"{rel}.png")
        textures[key] = f"unity:{rel}"
    src = next(p for p in (ROOT / "assets" / "minecraft" / "blockstates" / f"{block}.json",
                           van / "minecraft" / "blockstates" / f"{block}.json") if p.exists())
    # Real model stays for Continuity and vanilla. Athena's docs put air under panes instead
    loader = "athena:pane_ctm" if block.endswith("_pane") else "athena:ctm"
    state = {**common.read_json(src), "athena:loader": loader, "ctm_textures": textures}
    common.write_json(OUT / "assets" / "minecraft" / "blockstates" / f"{block}.json", state)


def bordered(base):
    """The 5 ctm_compact tiles for a texture with a 1px border: plain, all joined, up/down, left/right, inner corners."""
    s = base.size[0]
    px = base.load()

    def strip_edges(top, bottom, left, right):
        img = base.copy()
        out = img.load()
        for i in range(s):
            if top:
                out[i, 0] = px[i, 1]
            if bottom:
                out[i, s - 1] = px[i, s - 2]
            if left:
                out[0, i] = px[1, i]
            if right:
                out[s - 1, i] = px[s - 2, i]
        # A kept border runs straight through where the cut one met it
        if top and not left:
            out[0, 0] = px[0, 1]
        if top and not right:
            out[s - 1, 0] = px[s - 1, 1]
        if bottom and not left:
            out[0, s - 1] = px[0, s - 2]
        if bottom and not right:
            out[s - 1, s - 1] = px[s - 1, s - 2]
        if left and not top:
            out[0, 0] = px[1, 0]
        if left and not bottom:
            out[0, s - 1] = px[1, s - 1]
        if right and not top:
            out[s - 1, 0] = px[s - 2, 0]
        if right and not bottom:
            out[s - 1, s - 1] = px[s - 2, s - 1]
        for cut, (x, y), inner in ((top and left, (0, 0), (1, 1)), (top and right, (s - 1, 0), (s - 2, 1)),
                                   (bottom and left, (0, s - 1), (1, s - 2)), (bottom and right, (s - 1, s - 1), (s - 2, s - 2))):
            if cut:
                out[x, y] = px[inner]
        return img

    joined = strip_edges(True, True, True, True)
    corners = joined.copy()
    c = corners.load()
    for x, y in ((0, 0), (s - 1, 0), (0, s - 1), (s - 1, s - 1)):
        c[x, y] = px[x, y]
    return [base, joined, strip_edges(True, True, False, False), strip_edges(False, False, True, True), corners]


def derive(blocks, van):
    for props_path, props, tiles, matched in sets():
        hit = [b for b in matched if b in blocks]
        if not hit or props.get("method") != "ctm_compact":
            continue
        base = Image.open(texture_for(hit[0], van)).convert("RGBA")
        for tile, img in zip(tiles, bordered(base)):
            img.save(tile)
        print(f"rebuilt {props_path.parent.relative_to(SRC).as_posix()} from {hit[0]}.png")


def pack_meta(args):
    lo, hi = common.format_range()
    meta = {
        "pack": {"description": "Unity: extras\n§7Connected textures, glow, skies. Above Unity", "min_format": lo, "max_format": hi},
        "fusion": {"minimum_version": args.fusion, "overrides_folder": FUSION},
    }
    common.write_json(OUT / "pack.mcmeta", meta)
    if (ROOT / "pack.png").exists():
        shutil.copyfile(ROOT / "pack.png", OUT / "pack.png")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fusion", default="1.3.17", help="oldest Fusion the add-on accepts")
    ap.add_argument("--derive", nargs="+", metavar="BLOCK")
    args = ap.parse_args()
    van = common.vanilla(common.CURRENT)
    if args.derive:
        derive(set(args.derive), van)

    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(EXTRAS, OUT)
    continuity()
    done = {"continuity": [], "athena": [], "fusion": []}
    done["continuity"] = sorted({b for _, _, _, blocks in sets() for b in blocks})
    for props_path, props, tiles, blocks in sets():
        method = props.get("method")
        plain = [b for b in blocks if ":" not in b]
        if method == "ctm_compact" and len(tiles) == 5:
            for b in plain:
                if not b.endswith("_pane") and texture_for(b, van):
                    fusion(b, "pieced", tiles)
                    done["fusion"].append(b)
                athena(b, tiles, van)
                done["athena"].append(b)
        elif method == "horizontal" and len(tiles) == 4:
            for b in plain:
                if texture_for(b, van):
                    fusion(b, "horizontal", [tiles[i] for i in FUSION_HORIZONTAL])
                    done["fusion"].append(b)

    pack_meta(args)
    for mod, blocks in done.items():
        print(f"{mod}: {len(blocks)} blocks")


if __name__ == "__main__":
    main()
