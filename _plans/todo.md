## 26.4 port (branch 26.4)
- [x] code: Extract vanilla 26.4, 1.21 and 1.18.2 assets for comparison
- [x] code: Audit tool, Unity vs vanilla 26.4 (_plans/26.4-audit.md)
- [x] code: Recipe tool that slices old sheets into new layouts (beds, signs, armor, GUI, moon, map icons)
- [x] code: Migration tool (renames, pack.mcmeta, blockstates, three-way model merge)
- [x] code: Every rotation/alt variant blockstate resolves in 26.4 (62 checked)
- [x] code: Fix the four warped_wart_block_alt models (extra brace, never loaded)
- [x] code: Fusion add-on from the CTM sheets (addons/connected)
- [x] code: CI on upload-artifact v4, add-on zipped as its own artifact
- [x] decide: What to do with "TO BE RETEXTURED" and the camelCase villager/zombie files
- [x] decide: Drop the old CTM sheets and ctm mcmeta from the base pack
- [x] test: Load Unity + add-on in 26.4, check beds, signs, doors, variants, inventory blocks
- [x] code: tools/build.py, test copy in the 26.4 Prism instance
- [x] code: Fix the reload crash (kelp_plant and netherite_ingot single-frame animations) and the beacon using an item sprite
- [x] code: Commit 26.4 pack files (tools and plans stay local)

## Art
- [ ] code: 24 textures in _drafts/26.4 need painting (cat, panda, llama, baby armor, happy ghast babies, bed_head_north)
- [ ] code: Rabbits were redrawn by vanilla, Unity's 8 rabbit textures can't carry over
- [ ] code: Bed sides and signs have a strip of vanilla wood the old layout didn't have
- [x] code: Pre-existing broken refs: carrots_stage0-2 models, prismarine_bricks_alt5-7, ladder particle, crimson_boat oar
- [x] code: Jigsaw textures are 64x128 strips with no .mcmeta
- [x] code: Bat and vex refitted to the current models, ghasts and spectral arrow repaired
- [x] code: Broken copies of vanilla dropped (happy ghast, nautilus GUI, toasts, bee stinger, wolf collar, magma cube and more)
- [x] code: Particle textures for rails, chest, heads and banners
- [x] test: 60+ mobs with Unity on 26.3, no errors in the log
- [x] code: enderman_eyes.png is 16-bit, re-save as 8-bit

## Later
- [ ] idea: audit.py spots sheets still drawn for an old model (same size, wrong layout)
- [ ] idea: Bring back the oak log alt CTM sheets from the 1.18 branch through ctm_to_fusion
- [ ] idea: Delete orphan models and unused textures listed in the audit
- [ ] idea: Cover the 1,000+ textures added since 1.21 (copper, pale oak, shelves, baby mobs)

## Cleanup
- [x] decide: Which repo cleanups to do (vanilla copies, src folder, forge/realms, variants table)
- [x] code: tools/prune.py, pack cleanup committed (d8959ede)
- [x] code: tools/variants.py (report, --add, --sync)
- [x] decide: Commit the zip workflow fix (upload-artifact v3 is retired)
- [x] decide: Push 26.4 and make it the default branch
- [x] code: tools/connected.py builds Fusion, Continuity and Athena add-ons from src/ctm
- [x] code: Pack and add-ons declare 26.3.1 to 26.4 (no overlay needed, audit clean on 26.3)
- [x] code: Unity-Extras CTM moved into src/ctm/optifine, connected.py builds all three add-ons from it
- [x] decide: Commit the add-ons and the 26.3 range (48356126, pushed)
- [ ] decide: Point Unity-Extras' README here and archive it
- [ ] idea: Fusion overlays and plank seams (overlay layout plus match_block)
- [x] code: Continuity + Athena merged into addons/connected, panes keep the real model
- [x] code: addons/extras: glow overlays on light_emission, OptiFine skies, lightmaps, colors, Better Grass
- [x] code: README for 26.x and the add-ons
- [x] test: Unity + Connected on 26.3 NeoForge with Athena (panes especially)
- [x] code: Connected, Fusion and Extras merged into one Extras pack (Fusion strips in fusion-overrides/)
- [ ] test: Extras with Athena, then with Fusion (fusion-overrides picks up the strip mcmeta)
- [ ] test: Extras with Continuity once a NeoForge build is installed
- [x] test: Extras: redstone ore and observer glow in the dark
- [x] code: Dark as addons/dark: tools/darken.py ports Dark's art and generates the rest from the .atn recipe
- [x] decide: Dark GUI review page, all 272 approved
- [x] decide: Commit addons/dark (35319481)
- [x] test: Dark in game, labels readable
- [ ] decide: Dark's mod GUIs in src/dark (only mods with 26.x builds)
- [x] code: audit.py flags textures missing vanilla's .mcmeta, 45 restored (8 GUI nine-slice, 37 block mipmap hints)
- [x] decide: Commit the restored .mcmeta files (2f852d61)
- [ ] idea: One release command (connected, darken --port, audit, build)
- [ ] idea: Dark's blank splashes and loading screen colors
- [ ] decide: Modded, only mods that still have 26.x builds
- [ ] code: PBR regenerated (reuse maps where the base texture is unchanged)
