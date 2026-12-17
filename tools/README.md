# Unity tools

Python 3 with Pillow and numpy. Vanilla jars download from Mojang into `tools/.cache` on first use.

Adding a random variant (texture in `assets/unity/textures/block`, then):

```
python tools/variants.py --add dirt_alt8 --weight 5
python tools/variants.py dirt
```

- `variants.py` treats the blockstate as the only source. `--add` copies the base block's entries in every group (log axes, mushroom faces, rotations) for the new model and makes the model from the base block's, swapping in each texture that has the same suffix. Run bare to see each variant's share. `--sync` makes any model a blockstate names but that doesn't exist yet. Odd shapes still get a hand-made model.

Porting to a new Minecraft version, from a clean checkout of a new branch:

```
python tools/recipes.py --old 1.21 --new 26.4
python tools/migrate.py --hops 1.21:26.4
python tools/prune.py --apply
python tools/audit.py --version 26.4 --out _plans/26.4-audit.md
python tools/connected.py
```

- `recipes.py` works out how every texture in the new version was built from the old one: same file, renamed file, or pieces cut from an old sheet with a rotation or flip (beds, signs, armor, GUI). Saved to `tools/data/`, so it only needs a rerun for a new version pair.
- `migrate.py` replays those recipes on Unity's own art, renames textures, models and blockstates in every JSON, drops files that were untouched vanilla copies, lets untouched fields of overridden models follow the new vanilla, and updates `pack.mcmeta`. Anything that came out mostly vanilla goes to `_drafts/` to paint over instead of shipping.
- `prune.py` keeps `assets/` to what the game loads. Vanilla copies and unloaded namespaces go, Unity extras in the `minecraft` namespace move to `unity`, and art nothing uses moves to `src/unused` (WIP to `src/retexture`, CTM sheets to `src/ctm`). Run it bare for a dry run.
- `audit.py` writes the report: broken references, blockstates that don't fit the block, the variant list, textures Unity doesn't cover yet, and unused files.
- `connected.py` builds `addons/extras`: the hand-made extras from `src/extras` (glow overlays on vanilla `light_emission`, OptiFine-format skies, lightmaps, colors, Better Grass) plus connected textures from `src/ctm/optifine` (OptiFine format, the single source) for Continuity, OptiFine, Athena and Fusion. Fusion swaps the block texture itself, so its strips go in `fusion-overrides/`, which only Fusion loads. `--derive glass` rebuilds a bordered set from the block's current texture after a repaint.

`darken.py --port` rebuilds `addons/dark` from Dark's 1.20.1 art in `src/dark`: migrate carries Dark's own textures over, then every GUI texture Dark never had gets the Dark Mode Photoshop action replayed on it (exact neutral greys through the curve, monochrome Gaussian noise, sigma 0.715). Only pixels that are still vanilla and grey change, HUD and icon folders are left alone, and a sprite cut from another screen's sheet gets regenerated if it brought foreign art onto flat panel. It also writes per-version text shader overlays that lighten the dark grey GUI labels. Run it after a version bump.

`build.py` copies every `addons/*` with a `pack.mcmeta`, and `migrate.py` bumps all of their format ranges.

`common.py` holds `CURRENT` (the version the pack is built for) and `OLDEST` (the oldest it still claims to support). The pack and add-ons declare that whole range, so the in-game menu shows no warning on any of them. Raise `OLDEST` when a port breaks the older version, or the audit with `--version <oldest>` shows problems.

Several hops chain, e.g. `--hops 1.18.2:1.21 1.21:26.4` with a recipe file per hop.
