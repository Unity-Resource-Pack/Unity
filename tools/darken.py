"""Fills in Unity Dark's GUI for every vanilla GUI texture Dark's own art doesn't cover.

    python tools/darken.py --port       # rebuild addons/dark from src/dark, then fill in
    python tools/darken.py              # fill in only, over what's in addons/dark
    python tools/darken.py --report     # which files it would touch, writes nothing

--port copies Dark's 1.20.1 art from src/dark (vanilla namespace only, mod GUIs stay there) and
runs migrate.py on it, so Dark's hand edits carry over wherever a 26.x texture came from them.

Replays the Photoshop action Dark was made with (Unity Dark Mode.atn): neutral grays through a
curve, then monochrome Gaussian noise at 0.5%. Only pixels that are still exactly vanilla and
exactly gray change, so Dark's own art and anything coloured stays as it is. Files that are
mostly icons are skipped outright, see CHROME.

Also patches each supported version's text shader so the dark gray GUI labels ("Inventory",
"Furnace") come out light. Shaders change between versions, so each gets its own overlay.
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image

import common
from common import ROOT

PACK = ROOT / "addons" / "dark"
DARK = PACK / "assets" / "minecraft" / "textures" / "gui"
UNITY = ROOT / "assets" / "minecraft" / "textures" / "gui"
SOURCE = ROOT / "src" / "dark" / "assets" / "minecraft"
DARK_FROM = "1.20.1"

# Measured off Dark's shipped files, not the curve saved in the action. They drifted a little
GRAYS = {0: 0, 55: 20, 85: 33, 139: 52, 198: 65, 255: 101}
# Recessed wells (beacon, player preview) went to a flat dark gray instead of following the curve
WELLS = {33: 30}
CURVE_IN, CURVE_OUT = zip(*sorted(GRAYS.items()))
SIGMA = 0.715
# Unity art darker than this on average was drawn dark already, darkening it again flattens it
DARK_ALREADY = 90
# Share of a file's opaque pixels that have to be panel grays before it counts as GUI chrome
CHROME = 0.5
LABEL, LABEL_DARK = "0.25098", "vec3(0.6392)"
ANCHOR = "vec4 color = texColor * vertexColor * ColorModulator;"
# HUD sits over the world and Dark left it alone. Icons keep their own greys
SKIP = ("title/", "advancements/backgrounds/", "signs/", "hanging_signs/", "realms/", "sprites/hud/", "sprites/icon/",
        "sprites/toast/mouse", "sprites/toast/right_click", "sprites/toast/movement_keys")


def load(path):
    with Image.open(path) as img:
        return np.asarray(img.convert("RGBA"), dtype=np.int16).copy()


def gray_mask(a):
    return (a[..., 0] == a[..., 1]) & (a[..., 1] == a[..., 2]) & (a[..., 3] > 0)


def chrome_share(van):
    opaque = van[..., 3] > 0
    if not opaque.any():
        return 0.0
    panel = gray_mask(van) & np.isin(van[..., 0], list(GRAYS) + list(WELLS))
    return panel.sum() / opaque.sum()


def transplanted(ported, van):
    """Pixels where a sheet cut for this sprite brought art from another screen onto flat panel."""
    if ported.shape != van.shape:
        return 0
    g = van[..., 0]
    flat = gray_mask(van) & np.isin(g, list(GRAYS))
    # Interior only, edges are where Dark's own bevels and outlines live
    for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
        flat &= np.roll(van, (dy, dx), (0, 1)).__eq__(van).all(-1)
    flat[0, :] = flat[-1, :] = flat[:, 0] = flat[:, -1] = False
    bad = 0
    # Dark retoned some panels as a whole, which is fine, so it's spread around each tone that counts
    for k in np.unique(g[flat]):
        m = flat & (g == k)
        px = ported[m][:, :3]
        bad += int((np.abs(px - np.median(px, 0)).max(-1) > 12).sum())
    return bad


def drop_bad_cuts(van_root):
    # Flat gray matches anywhere, so a cut can grab a slot well or another screen's icon
    log = common.ROOT / "tools" / "data" / f"migrate-{common.CURRENT}-dark.json"
    if not log.exists():
        return []
    dropped = []
    for cut in json.loads(log.read_text())["cut"]:
        rel = cut["target"].removeprefix("gui/")
        dst, vp = DARK / rel, van_root / rel
        if dst.exists() and vp.exists():
            van = load(vp)
            bad = transplanted(load(dst), van)
            if bad > max(4, 0.01 * (van[..., 3] > 0).sum()):
                dst.unlink()
                dropped.append((rel, bad, cut["from"]))
    # Unity's own art sets the shape, Dark only recolours it
    for rel, dst in common.walk(DARK).items():
        if rel.endswith(".png") and (UNITY / rel).exists():
            mine, theirs = load(dst), load(UNITY / rel)
            if mine.shape != theirs.shape or ((mine[..., 3] > 0) != (theirs[..., 3] > 0)).any():
                dst.unlink()
                dropped.append((rel, "shape", []))
    return dropped


def inside_art(base, panel):
    """Panel-grey pixels that really belong to an icon or gradient, like a flame's white core."""
    art = (base[..., 3] > 0) & ~panel
    h, w = panel.shape
    # Panel tones are far apart, so a grey neighbour within 2 means a gradient passing through
    g = np.pad(np.where(gray_mask(base) & ~panel, base[..., 0], -99), 1, constant_values=-99)
    keep = panel & np.any([np.abs(g[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] - base[..., 0]) <= 2
                           for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx], axis=0)
    # Whites inside icons need fewer art neighbours, they sit right on the icon's edge
    need = np.where(base[..., 0] == 255, 4, 6)
    for _ in range(6):
        pad = np.pad(art | keep, 1)
        near = sum(pad[1 + dy:1 + dy + h, 1 + dx:1 + dx + w].astype(int) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx)
        grown = keep | (panel & (near >= need))
        if (grown == keep).all():
            break
        keep = grown
    return keep


def components(mask):
    """8-connected regions of a mask, as lists of (y, x)."""
    seen = np.zeros_like(mask)
    h, w = mask.shape
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        seen[y0, x0] = True
        stack, part = [(y0, x0)], []
        while stack:
            y, x = stack.pop()
            part.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        yield part


def bevels(base, panel):
    """Off-palette greys drawn as thin lines, like the crafter's slot edges. Those are chrome too."""
    odd = gray_mask(base) & ~panel
    colour = (base[..., 3] > 0) & ~gray_mask(base)
    out = np.zeros_like(odd)
    for part in components(odd | colour):
        ys, xs = zip(*part)
        if colour[ys, xs].any():
            continue
        # An icon is a filled blob, a bevel is a line round something
        box = (max(ys) - min(ys) + 1) * (max(xs) - min(xs) + 1)
        if len(part) / box < 0.4 or min(max(ys) - min(ys), max(xs) - min(xs)) < 2:
            out[ys, xs] = True
    return out


def darken(base, van, rel, ported):
    # Panel greys, plus off-palette ones drawn as bevels. Grey icons (the filter buttons' furnace) stay
    panel = gray_mask(base) & np.isin(base[..., 0], list(GRAYS) + list(WELLS))
    panel |= bevels(base, panel)
    mask = panel & ~inside_art(base, panel)
    if ported:
        mask &= (base == van).all(-1)
    if not mask.any():
        return None
    v = base[..., 0][mask].astype(float)
    tone = np.interp(v, CURVE_IN, CURVE_OUT)
    for k, t in WELLS.items():
        tone[v == k] = t
    seed = int(hashlib.md5(rel.encode()).hexdigest()[:8], 16)
    noise = np.random.default_rng(seed).normal(0, SIGMA, tone.shape)
    out = base.copy()
    out[mask, :3] = np.clip(np.rint(np.rint(tone) + noise), 0, 255)[:, None]
    return out


def label_shaders():
    versions = sorted({common.OLDEST, common.CURRENT}, key=common.pack_version)
    entries = []
    for i, ver in enumerate(versions):
        src = (common.vanilla(ver) / "minecraft" / "shaders" / "core" / "text.fsh").read_text(encoding="utf-8")
        # 26.3 flags GUI text with IS_GUI, 26.4 dropped it and GUI text is just the one without fog
        gui = "#ifdef IS_GUI" if "IS_GUI" in src else "#ifndef AFFECTED_BY_FOG_AND_LIGHT"
        patch = (f"{ANCHOR}\n    {gui}\n    if (all(lessThan(abs(vertexColor.rgb - {LABEL}), vec3(0.002)))) {{\n"
                 f"        color.rgb = {LABEL_DARK};\n    }}\n    #endif")
        assert src.count(ANCHOR) == 1, f"text.fsh changed in {ver}, redo the label patch"
        name = "v" + ver.replace(".", "_")
        out = PACK / name / "assets" / "minecraft" / "shaders" / "core" / "text.fsh"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(src.replace(ANCHOR, patch), encoding="utf-8")
        lo = common.pack_version(ver)
        hi = common.pack_version(versions[i + 1])[0] - 1 if i + 1 < len(versions) else lo[0]
        entries.append({"directory": name, "min_format": list(lo) if lo[1] else lo[0], "max_format": hi})
    return entries


def write_meta(overlays):
    lo, hi = common.format_range()
    meta = {"pack": {"description": "Unity: dark\n§7Dark GUI, goes above Unity", "min_format": lo, "max_format": hi},
            "overlays": {"entries": overlays}}
    common.write_json(PACK / "pack.mcmeta", meta)
    if (ROOT / "pack.png").exists() and not (PACK / "pack.png").exists():
        shutil.copyfile(ROOT / "pack.png", PACK / "pack.png")


def port():
    if PACK.exists():
        shutil.rmtree(PACK)
    for sub in ("textures", "optifine"):
        if (SOURCE / sub).exists():
            shutil.copytree(SOURCE / sub, PACK / "assets" / "minecraft" / sub)
    common.write_json(PACK / "pack.mcmeta", {"pack": {"min_format": 15, "max_format": 15, "description": ""}})
    hops = [f"{DARK_FROM}:1.21", f"1.21:{common.CURRENT}"]
    subprocess.run([sys.executable, str(ROOT / "tools" / "migrate.py"), "--root", str(PACK), "--hops", *hops,
                    "--max-fill", "1"], check=True, stdout=subprocess.DEVNULL)
    shutil.rmtree(ROOT / "_drafts" / PACK.name, ignore_errors=True)
    # Old sheets 26.x never loads, and mod tabs that lived in the vanilla namespace
    van = common.vanilla(common.CURRENT) / "minecraft" / "textures"
    tex = PACK / "assets" / "minecraft" / "textures"
    for rel, path in common.walk(tex).items():
        if not (van / rel.removesuffix(".mcmeta")).exists():
            path.unlink()
    for d in sorted(tex.rglob("*"), reverse=True):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--port", action="store_true")
    args = ap.parse_args()
    if args.port:
        port()
    van_root = common.vanilla(common.CURRENT) / "minecraft" / "textures" / "gui"

    dropped = [] if args.report else drop_bad_cuts(van_root)
    done, kept, skipped = [], [], []
    for rel, vpath in sorted(common.walk(van_root).items()):
        if not rel.endswith(".png") or rel.startswith(SKIP):
            continue
        van = load(vpath)
        share = chrome_share(van)
        if share < CHROME:
            skipped.append((rel, share))
            continue
        src = next((p for p in (DARK / rel, UNITY / rel) if p.exists()), vpath)
        base = load(src)
        if src == UNITY / rel and base[..., 0][base[..., 3] > 0].mean() < DARK_ALREADY:
            kept.append(rel)
            continue
        if base.shape != van.shape:
            kept.append(rel)
            continue
        out = darken(base, van, rel, src == DARK / rel)
        if out is None:
            kept.append(rel)
            continue
        done.append((rel, share, "dark" if src == DARK / rel else "unity" if src == UNITY / rel else "vanilla"))
        if args.report:
            continue
        dst = DARK / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(out.astype(np.uint8), "RGBA").save(dst)

    if not args.report:
        write_meta(label_shaders())
        # A sprite's .mcmeta (nine-slice, animation) only counts from the pack that has the png
        for rel, png in common.walk(DARK).items():
            meta = van_root / (rel + ".mcmeta")
            if rel.endswith(".png") and meta.exists() and not png.with_name(png.name + ".mcmeta").exists():
                shutil.copyfile(meta, png.with_name(png.name + ".mcmeta"))
    for rel, bad, frm in dropped:
        why = "outline differs from Unity's" if bad == "shape" else f"{bad} px came from {', '.join(frm)}"
        print(f"  regenerated {rel}: {why}")
    for rel, share, src in done:
        print(f"  {rel}  ({src}, {share:.0%} panel)")
    print(f"darkened {len(done)}, already dark {len(kept)}, skipped as icons {len(skipped)}")
    if args.report:
        for rel, share in skipped:
            if share > 0.2:
                print(f"  near miss: {rel} ({share:.0%})")


if __name__ == "__main__":
    main()
