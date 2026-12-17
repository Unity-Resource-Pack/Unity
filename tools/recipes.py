"""Works out how each texture in a new vanilla version was built from older vanilla textures.

    python tools/recipes.py --old 1.21 --new 26.4

Writes tools/data/recipes-<old>-<new>.json. Each entry says where a new texture's pixels come from:
a straight copy (same path or renamed file), or a set of regions cut from old sheets with a
rotation/flip. migrate.py replays these on the pack's own art.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

import common

K = 4

# Pixel transforms as 2x2 integer matrices acting on (x, y)
TRANSFORMS = [
    ((1, 0), (0, 1)), ((0, -1), (1, 0)), ((-1, 0), (0, -1)), ((0, 1), (-1, 0)),
    ((-1, 0), (0, 1)), ((1, 0), (0, -1)), ((0, 1), (1, 0)), ((0, -1), (-1, 0)),
]


def load(path):
    img = Image.open(path)
    a = np.asarray(img.convert("RGBA"), dtype=np.uint8).copy()
    a[a[..., 3] == 0] = 0  # colour under full transparency is noise
    return a


def textures(assets):
    root = Path(assets) / "minecraft" / "textures"
    return {k: p for k, p in common.walk(root).items() if k.endswith(".png") and not k.startswith("font/")}


def patch_key(p):
    return hash(p.tobytes())


def usable(p):
    # Thin details (arrows, outlines) never fill a whole patch, so half-empty patches still count
    if (p[..., 3] > 0).sum() < K * K // 2:
        return False
    flat = p.reshape(-1, 4)
    return len(np.unique(flat, axis=0)) > 2  # flat or two-tone patches match everywhere


def build_index(old_imgs):
    index = defaultdict(list)
    for oid, a in old_imgs.items():
        h, w = a.shape[:2]
        if h < K or w < K:
            continue
        for y in range(h - K + 1):
            for x in range(w - K + 1):
                p = a[y:y + K, x:x + K]
                if not usable(p):
                    continue
                bucket = index[patch_key(p)]
                if len(bucket) < 32:
                    bucket.append((oid, x, y))
    return index


def _patch_perm(t):
    (a, b), (c, d) = t
    k = K - 1
    perm = np.empty(K * K, dtype=int)
    for y in range(K):
        for x in range(K):
            cx, cy = x - k / 2, y - k / 2
            sx, sy = a * cx + b * cy + k / 2, c * cx + d * cy + k / 2
            perm[int(round(sy)) * K + int(round(sx))] = y * K + x
    return perm


PERMS = [_patch_perm(t) for t in TRANSFORMS]


def transform_patch(p, ti):
    return p.reshape(-1, 4)[PERMS[ti]].reshape(K, K, 4)


def map_coords(t, b, xs, ys):
    (a, bb), (c, d) = t
    cx, cy = xs + 0.5, ys + 0.5
    ox = a * cx + bb * cy + b[0]
    oy = c * cx + d * cy + b[1]
    return np.floor(ox).astype(int), np.floor(oy).astype(int)


def components(mask):
    seen = np.zeros_like(mask)
    boxes = []
    h, w = mask.shape
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]
        seen[y0, x0] = True
        x1 = x2 = x0
        y1 = y2 = y0
        while stack:
            y, x = stack.pop()
            x1, x2, y1, y2 = min(x1, x), max(x2, x), min(y1, y), max(y2, y)
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        boxes.append([int(x1), int(y1), int(x2) + 1, int(y2) + 1])
    return boxes


GENERIC = {"block", "entity", "item", "gui", "sprites", "textures", "misc", "container", "hud", "png"}


def _norm(path):
    return {t[:-1] if t.endswith("s") and len(t) > 3 else t for t in common.tokens(path)} - GENERIC


def affinity(a, b):
    return len(_norm(a) & _norm(b))


def solve(new_id, new_a, index, old_imgs, min_votes=2):
    h, w = new_a.shape[:2]
    opaque = new_a[..., 3] > 0
    votes = defaultdict(int)
    for y in range(h - K + 1):
        for x in range(w - K + 1):
            p = new_a[y:y + K, x:x + K]
            if not usable(p):
                continue
            for ti, t in enumerate(TRANSFORMS):
                for oid, ox, oy in index.get(patch_key(transform_patch(p, ti)), ()):
                    # Offset that sends this patch's centre onto the old patch's centre
                    (a, b), (c, d) = t
                    ncx, ncy = x + K / 2, y + K / 2
                    bx = ox + K / 2 - (a * ncx + b * ncy)
                    by = oy + K / 2 - (c * ncx + d * ncy)
                    votes[(oid, ti, bx, by)] += 1
    covered = np.zeros((h, w), dtype=bool)
    parts = []
    ys, xs = np.mgrid[0:h, 0:w]
    # Vanilla siblings share pixels (every bed has the same legs), so on a near tie the
    # sheet with the closer name wins. The pack's red bed legs may not match its black ones.
    shared = {oid: affinity(new_id, oid) for oid, _, _, _ in votes}
    ranked = sorted(votes.items(), key=lambda kv: -kv[1] * (1 + 0.25 * shared[kv[0][0]]))
    for key, n in ranked:
        if n < min_votes:
            continue
        oid, ti, bx, by = key
        src = old_imgs[oid]
        sh, sw = src.shape[:2]
        ox, oy = map_coords(TRANSFORMS[ti], (bx, by), xs, ys)
        inside = (ox >= 0) & (ox < sw) & (oy >= 0) & (oy < sh)
        same = np.zeros((h, w), dtype=bool)
        same[inside] = (src[oy[inside], ox[inside]] == new_a[inside]).all(axis=-1)
        hit = same & opaque & ~covered
        if hit.sum() < 6:
            continue
        # Only the first, biggest cut may come from an unrelated sheet (icons.png and friends).
        # Later ones must share a name or a source with it, or wood grain matches wood grain.
        if parts and oid not in {q["src"] for q in parts} and not affinity(new_id, oid):
            continue
        if not parts and hit.sum() < opaque.sum() * 0.3 and not affinity(new_id, oid):
            continue
        boxes = components(hit)
        region = np.zeros((h, w), dtype=bool)
        for x1, y1, x2, y2 in boxes:
            region[y1:y2, x1:x2] = True
        # A box can't reach outside the source, so trim to pixels that land on it
        region &= inside & opaque & ~covered
        # Patch buckets are capped, so a closer-named sibling with the same pixels can miss the vote
        best = shared.get(oid, 0)
        for other, img in old_imgs.items():
            if img.shape != src.shape or other == oid:
                continue
            score = affinity(new_id, other)
            if score > best and (img[oy[region], ox[region]] == src[oy[region], ox[region]]).all():
                oid, best = other, score
        covered |= region
        parts.append({"src": oid, "t": ti, "b": [bx, by], "rects": components(region)})
        if covered[opaque].all():
            break
    total = int(opaque.sum())
    return parts, (float(covered[opaque].sum()) / total if total else 1.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", default="1.21")
    ap.add_argument("--new", default="26.4")
    ap.add_argument("--min-coverage", type=float, default=0.25)
    args = ap.parse_args()

    new = textures(common.vanilla(args.new))
    old = {k: (args.old, p) for k, p in textures(common.vanilla(args.old)).items()}

    def size(p):
        with Image.open(p) as i:
            return i.size

    def phash(p):
        with Image.open(p) as i:
            return common.pixel_hash(i)

    print(f"{len(new)} new textures, {len(old)} old")
    old_hash = defaultdict(list)
    for k, (v, p) in old.items():
        if k not in new:
            old_hash[phash(p)].append(k)

    recipes = {}
    todo = []
    for k, p in sorted(new.items()):
        if k in old and size(old[k][1]) == size(p):
            recipes[k] = {"copy": k}
            continue
        src = old_hash.get(phash(p))
        if src:
            recipes[k] = {"copy": sorted(src)[0], "also": sorted(src)[1:]} if len(src) > 1 else {"copy": src[0]}
            continue
        todo.append(k)

    # Only sheets the new version dropped or resized can be the source of a cut
    sources = {k: load(p) for k, (v, p) in old.items()
               if k not in new or size(p) != size(new[k])}
    print(f"indexing {len(sources)} retired or resized textures, solving {len(todo)}")
    index = build_index(sources)
    for i, k in enumerate(todo):
        parts, cov = solve(k, load(new[k]), index, sources)
        if parts and cov >= args.min_coverage:
            recipes[k] = {"size": list(size(new[k])), "coverage": round(cov, 3), "parts": parts}
        if i % 200 == 0:
            print(f"  {i}/{len(todo)}")

    out = Path(__file__).resolve().parent / "data" / f"recipes-{args.old}-{args.new}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"new": args.new, "old": args.old, "recipes": recipes}, indent=1), encoding="utf-8")
    cut = sum(1 for r in recipes.values() if "parts" in r)
    print(f"wrote {out}: {len(recipes)} sourced ({cut} cut from old sheets), {len(new) - len(recipes)} brand new")


if __name__ == "__main__":
    main()
