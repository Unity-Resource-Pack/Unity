"""Moves the pack forward one or more vanilla versions, in place.

    python tools/migrate.py --hops 1.18.2:1.21 1.21:26.4
    python tools/migrate.py --root addons/dark --hops 1.20.1:1.21 1.21:26.4

Run on a clean checkout of the branch being ported, then review with git diff. Each hop needs
tools/data/recipes-<old>-<new>.json from recipes.py. Writes tools/data/migrate-<last>.json with
what it did and what it couldn't, which audit.py folds into its report.
"""
import argparse
import json
import shutil
from pathlib import Path

import numpy as np
from PIL import Image

import common
from recipes import TRANSFORMS, load, map_coords

ASSETS = common.ROOT / "assets"
TEX = ASSETS / "minecraft" / "textures"
DATA = Path(__file__).resolve().parent / "data"


def tex_id(path):
    return path[:-4] if path.endswith(".png") else path


def build_cut(recipe, pack, vanilla_old, vanilla_new, target):
    w, h = recipe["size"]
    scale = None
    for part in recipe["parts"]:
        if part["src"] in pack:
            with Image.open(pack[part["src"]]) as a, Image.open(vanilla_old / part["src"]) as b:
                sx, sy = a.size[0] / b.size[0], a.size[1] / b.size[1]
            if sx != sy or sx < 1 or sx != int(sx):
                return None, f"{part['src']} isn't a whole multiple of vanilla's size"
            if scale not in (None, sx):
                return None, "sources disagree on resolution"
            scale = sx
    s = int(scale)
    out = np.zeros((h * s, w * s, 4), dtype=np.uint8)
    done = np.zeros((h * s, w * s), dtype=bool)
    ys, xs = np.mgrid[0:h * s, 0:w * s]
    fallback = 0
    for part in recipe["parts"]:
        mask = np.zeros((h, w), dtype=bool)
        for x1, y1, x2, y2 in part["rects"]:
            mask[y1:y2, x1:x2] = True
        mask = np.kron(mask, np.ones((s, s), dtype=bool)) & ~done
        if part["src"] in pack:
            src, ps = load(pack[part["src"]]), s
        else:
            # The pack never had this sheet, so vanilla's pixels fill the gap
            src, ps = load(vanilla_old / part["src"]), 1
            fallback += int(mask.sum())
        bx, by = part["b"]
        ox, oy = map_coords(TRANSFORMS[part["t"]], (bx * s, by * s), xs, ys)
        ox, oy = (ox * ps) // s, (oy * ps) // s
        ok = mask & (ox >= 0) & (oy >= 0) & (ox < src.shape[1]) & (oy < src.shape[0])
        out[ok] = src[oy[ok], ox[ok]]
        done |= ok
    vnew = load(vanilla_new / target)
    vnew = np.kron(vnew, np.ones((s, s, 1), dtype=np.uint8))
    gap = ~done & (vnew[..., 3] > 0)
    out[gap] = vnew[gap]
    fallback += int(gap.sum())
    total = int((vnew[..., 3] > 0).sum()) or 1
    return Image.fromarray(out, "RGBA"), round(fallback / total, 3)


DRAFTS = common.ROOT / "_drafts"


def texture_hop(old, new, log, max_fill):
    recipes = json.loads((DATA / f"recipes-{old}-{new}.json").read_text())["recipes"]
    vold = common.vanilla(old) / "minecraft" / "textures"
    vnew = common.vanilla(new) / "minecraft" / "textures"
    old_files = set(common.walk(vold))
    new_files = set(common.walk(vnew))
    pack = {k: p for k, p in common.walk(TEX).items() if k.endswith(".png")}
    staged = {}
    renames = {}
    used = set()

    for target, r in sorted(recipes.items()):
        if "copy" in r:
            src = r["copy"]
            if src == target or src not in pack:
                continue
            used.add(src)
            renames.setdefault(tex_id(src), tex_id(target))
            if target in pack:
                continue  # the pack already drew the new one
            staged[target] = ("copy", pack[src])
            continue
        srcs = [p["src"] for p in r["parts"] if p["src"] in pack]
        if not srcs:
            continue
        if target in pack and target not in srcs:
            continue
        used.update(srcs)
        img, info = build_cut(r, pack, vold, vnew, target)
        if img is None:
            log["cut_failed"].append({"target": target, "why": info})
            continue
        entry = {"target": target, "from": sorted(set(srcs)), "vanilla_fill": info}
        if info > max_fill:
            # Mostly vanilla pixels: ship vanilla for now, keep the half-done one to paint over
            draft = DRAFTS / new / target
            draft.parent.mkdir(parents=True, exist_ok=True)
            img.save(draft)
            log["needs_art"].append(entry)
            continue
        staged[target] = ("image", img)
        log["cut"].append(entry)

    for target, (kind, val) in staged.items():
        dst = TEX / target
        dst.parent.mkdir(parents=True, exist_ok=True)
        if kind == "copy":
            shutil.copyfile(val, dst)
            meta = Path(str(val) + ".mcmeta")
            if meta.exists():
                shutil.copyfile(meta, str(dst) + ".mcmeta")
        else:
            val.save(dst)

    # Old vanilla names the new version dropped. Their art lives on in whatever was built from them.
    for k, p in pack.items():
        if k in old_files and k not in new_files:
            if k not in used:
                log["retired_unused"].append(f"{new}: {k}")
            p.unlink()
            meta = Path(str(p) + ".mcmeta")
            if meta.exists():
                meta.unlink()
    log["texture_renames"].update(renames)
    return renames


def json_files():
    for ns_dir in ASSETS.iterdir():
        for kind in ("models", "blockstates", "items", "particles"):
            d = ns_dir / kind
            if d.is_dir():
                for p in d.rglob("*.json"):
                    yield ns_dir.name, kind, p


def remap_textures(textures, tex_map):
    changed = False
    for key, val in list(textures.items()):
        ref = val["sprite"] if isinstance(val, dict) else val
        if ref.startswith("#"):
            continue
        ns, path = common.split_id(ref)
        if ns == "minecraft" and path in tex_map:
            new = ref.replace(path, tex_map[path])
            if isinstance(val, dict):
                val["sprite"] = new
            else:
                textures[key] = new
            changed = True
    return changed


def remap_models(node, model_map):
    changed = False
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("model", "parent") and isinstance(v, str):
                ns, path = common.split_id(v)
                if ns == "minecraft" and path in model_map:
                    node[k] = v.replace(path, model_map[path])
                    changed = True
            else:
                changed |= remap_models(v, model_map)
    elif isinstance(node, list):
        for v in node:
            changed |= remap_models(v, model_map)
    return changed


def normalised(data):
    def fix(v):
        if isinstance(v, dict):
            return {k: fix(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fix(x) for x in v]
        if isinstance(v, str) and "/" in v and ":" not in v and not v.startswith("#"):
            return "minecraft:" + v
        return v
    return json.dumps(fix(data), sort_keys=True)


def renamed_json(kind, old, new, tex_map, model_map):
    vo = common.walk(common.vanilla(old) / "minecraft" / kind)
    vn = common.walk(common.vanilla(new) / "minecraft" / kind)
    by_body = {}
    for k, p in vn.items():
        if k not in vo:
            by_body.setdefault(normalised(common.read_json(p)), []).append(k)
    out = {}
    for k, p in vo.items():
        if k in vn or not k.endswith(".json"):
            continue
        data = common.read_json(p)
        if kind == "models" and "textures" in data:
            remap_textures(data["textures"], tex_map)
        remap_models(data, model_map)
        hit = by_body.get(normalised(data))
        if hit and len(hit) == 1:
            out[k[:-5]] = hit[0][:-5]
    return out


def json_hop(old, new, tex_map, log):
    model_map = {}
    # Twice, so a parent renamed in the same hop is seen by its children
    for _ in range(2):
        model_map.update(renamed_json("models", old, new, tex_map, model_map))
    state_map = renamed_json("blockstates", old, new, tex_map, model_map)
    log["model_renames"].update(model_map)
    log["blockstate_renames"].update(state_map)

    vold = common.vanilla(old) / "minecraft"
    vnew = common.vanilla(new) / "minecraft"
    for ns, kind, p in list(json_files()):
        rel = p.relative_to(ASSETS / ns / kind).as_posix()
        data = common.read_json(p)
        style = p.read_bytes()
        changed = False
        if kind == "models" and isinstance(data.get("textures"), dict):
            changed |= remap_textures(data["textures"], tex_map)
        if kind == "particles":
            mapped = []
            for t in data.get("textures", []):
                tns, tpath = common.split_id(t)
                full = "particle/" + tpath
                mapped.append(f"{tns}:{tex_map[full][len('particle/'):]}" if tns == "minecraft" and full in tex_map and tex_map[full].startswith("particle/") else t)
            if mapped != data.get("textures", []):
                data["textures"] = mapped
                changed = True
        changed |= remap_models(data, model_map)

        if ns == "minecraft" and kind in ("models", "blockstates"):
            stem = rel[:-5]
            renames = model_map if kind == "models" else state_map
            if stem in renames and not (ASSETS / ns / kind / (renames[stem] + ".json")).exists():
                dst = ASSETS / ns / kind / (renames[stem] + ".json")
                dst.parent.mkdir(parents=True, exist_ok=True)
                p.unlink()
                p = dst
                rel = renames[stem] + ".json"
                log["json_moved"].append(f"{kind}/{stem} -> {renames[stem]}")
                changed = True
            # Untouched copies of old vanilla would pin the old look and dodge new fixes
            ov = vold / kind / rel
            nv = vnew / kind / rel
            if ov.exists() and normalised(common.read_json(ov)) == normalised(data):
                p.unlink()
                log["dropped_vanilla_copies"].append(f"{kind}/{rel}")
                continue
            if kind == "models" and ov.exists() and nv.exists():
                merged, took = three_way(data, common.read_json(ov), common.read_json(nv))
                if took:
                    data = merged
                    changed = True
                    log["followed_vanilla"].append(f"{rel}: {', '.join(took)}")
            if kind == "models" and nv.exists() and isinstance(data.get("textures"), dict):
                changed |= carry_texture_flags(data["textures"], common.read_json(nv).get("textures", {}), log, rel)
        if changed:
            tmp = p.with_suffix(".style")
            tmp.write_bytes(style)
            common.write_json(p, data, like=tmp)
            tmp.unlink()


def three_way(mine, old, new):
    def same(a, b):
        return normalised(a) == normalised(b)

    out = dict(mine)
    took = []
    for key in sorted((set(old) | set(new)) - {"credit"}):
        if key == "display" and isinstance(mine.get(key), dict):
            disp = dict(mine[key])
            o, n = old.get(key) or {}, new.get(key) or {}
            for ctx in sorted(set(o) | set(n)):
                if same(disp.get(ctx), o.get(ctx)) and not same(o.get(ctx), n.get(ctx)):
                    if ctx in n:
                        disp[ctx] = n[ctx]
                    else:
                        disp.pop(ctx, None)
                    took.append(f"display.{ctx}")
            out[key] = disp
        elif same(mine.get(key), old.get(key)) and not same(old.get(key), new.get(key)):
            if key in new:
                out[key] = new[key]
            else:
                out.pop(key, None)
            took.append(key)
    return out, took


def carry_texture_flags(mine, theirs, log, rel):
    changed = False
    for key, val in theirs.items():
        if isinstance(val, dict) and key in mine:
            flags = {k: v for k, v in val.items() if k != "sprite"}
            cur = mine[key]
            sprite = cur["sprite"] if isinstance(cur, dict) else cur
            merged = {**flags, **(cur if isinstance(cur, dict) else {}), "sprite": sprite}
            if merged != cur:
                mine[key] = merged
                log["flags_carried"].append(f"{rel}#{key}: {sorted(flags)}")
                changed = True
    return changed


def write_pack_meta(version):
    for meta_path in [common.ROOT / "pack.mcmeta", *(common.ROOT / "addons").glob("*/pack.mcmeta")]:
        meta = common.read_json(meta_path)
        pack = meta.setdefault("pack", {})
        pack.pop("pack_format", None)
        pack.pop("supported_formats", None)
        pack["min_format"], pack["max_format"] = common.format_range()
        common.write_json(meta_path, meta, like=meta_path)


def fix_animations(log):
    for ns_dir in ASSETS.iterdir():
        for rel, meta in common.walk(ns_dir / "textures").items():
            if not rel.endswith(".png.mcmeta"):
                continue
            png = meta.with_suffix("")
            if not png.exists():
                meta.unlink()
                log["animation_fixes"].append(f"{ns_dir.name}:{rel} had no texture")
                continue
            data = common.read_json(meta)
            anim = data.get("animation")
            frames = anim.get("frames") if isinstance(anim, dict) else None
            if frames is None or len(frames) > 1:
                continue
            # 26.4 reads one listed frame (or none) as a still image but keeps the whole strip,
            # and the oversized upload takes the entire pack down with it
            first = frames[0] if frames else 0
            index = first["index"] if isinstance(first, dict) else first
            with Image.open(png) as img:
                w, h = img.size
                fw, fh = anim.get("width", min(w, h)), anim.get("height", min(w, h))
                per_row = w // fw
                x, y = (index % per_row) * fw, (index // per_row) * fh
                img.crop((x, y, x + fw, y + fh)).save(png)
            del data["animation"]
            if data:
                common.write_json(meta, data, like=meta)
            else:
                meta.unlink()
            log["animation_fixes"].append(f"{ns_dir.name}:{rel[:-7]} kept frame {index} as a still")


def fix_mixed_atlases(log):
    # Block models can't use item sprites any more. A copy under unity:block/item/ keeps the look.
    for ns, kind, p in list(json_files()):
        if kind != "models" or not p.relative_to(ASSETS / ns / kind).as_posix().startswith("block/"):
            continue
        data = common.read_json(p)
        textures = data.get("textures")
        if not isinstance(textures, dict):
            continue
        changed = False
        for key, val in textures.items():
            ref = val["sprite"] if isinstance(val, dict) else val
            tns, path = common.split_id(ref)
            if ref.startswith("#") or not path.startswith("item/"):
                continue
            src = ASSETS / tns / "textures" / (path + ".png")
            if not src.exists():
                src = common.vanilla(common.CURRENT) / tns / "textures" / (path + ".png")
            dst = ASSETS / "unity" / "textures" / "block" / (path + ".png")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            if Path(str(src) + ".mcmeta").exists():
                shutil.copyfile(str(src) + ".mcmeta", str(dst) + ".mcmeta")
            new_ref = f"unity:block/{path}"
            if isinstance(val, dict):
                val["sprite"] = new_ref
            else:
                textures[key] = new_ref
            changed = True
            log["atlas_fixes"].append(f"{ns}:{p.relative_to(ASSETS / ns / kind).as_posix()[:-5]} now uses {new_ref}")
        if changed:
            style = p.read_bytes()
            tmp = p.with_suffix(".style")
            tmp.write_bytes(style)
            common.write_json(p, data, like=tmp)
            tmp.unlink()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hops", nargs="+", default=["1.18.2:1.21", "1.21:26.4"])
    ap.add_argument("--root", type=Path, default=common.ROOT, help="pack folder to port, for add-ons")
    ap.add_argument("--max-fill", type=float, default=0.25,
                    help="share of vanilla pixels above which a rebuilt texture goes to _drafts instead")
    args = ap.parse_args()
    global ASSETS, TEX, DRAFTS
    root = args.root.resolve()
    ASSETS, TEX = root / "assets", root / "assets" / "minecraft" / "textures"
    if root != common.ROOT:
        DRAFTS = common.ROOT / "_drafts" / root.name
    log = {k: [] for k in ("cut", "cut_failed", "needs_art", "followed_vanilla", "retired_unused", "json_moved", "dropped_vanilla_copies", "flags_carried", "animation_fixes", "atlas_fixes")}
    log.update({k: {} for k in ("texture_renames", "model_renames", "blockstate_renames")})
    tex_map = {}
    for hop in args.hops:
        old, new = hop.split(":")
        print(f"{old} -> {new}")
        renames = texture_hop(old, new, log, args.max_fill)
        tex_map = {k: renames.get(v, v) for k, v in tex_map.items()}
        tex_map.update({k: v for k, v in renames.items() if k not in tex_map})
        json_hop(old, new, tex_map, log)
    last = args.hops[-1].split(":")[1]
    common.CURRENT = last
    fix_animations(log)
    fix_mixed_atlases(log)
    write_pack_meta(last)
    out = DATA / (f"migrate-{last}.json" if root == common.ROOT else f"migrate-{last}-{root.name}.json")
    out.write_text(json.dumps(log, indent=1, sort_keys=True), encoding="utf-8")
    for k, v in log.items():
        print(f"  {k}: {len(v)}")
    print(f"log: {out}")


if __name__ == "__main__":
    main()
