# CD Animator

A Blender add-on and a game plugin for making Crimson Desert animations. The add-on imports skeletons, clips, meshes and whole characters straight from the game's packs, lets you pose and retime clips or retarget motion capture onto them, and exports them back to the game's format. The plugin, the CD Animator Loader, hands your clips to the game in place of its own, so you see an edit in play without packing anything. Broomy's hover idle and level takeoff were made with it.

The [guide](docs/README.md) covers every part of both, with a page per task.

> **Fork note.** This repository is the **Losco-Nosciuto fork** of
> [`shin2344234/cd-animator`](https://github.com/shin2344234/cd-animator). The
> original add-on, loader, credits and MIT licence are preserved; the fork adds
> Creature Browser, parser compatibility updates and integrated batch animation
> import through the **0.46.0-rc.3** validation build (frozen M0–M6
> implementation, Blender manifest version `0.46.0`). See
> [Fork additions](#creature-browser-and-batch-animation-import-0460-rc1),
> [CHANGELOG.md](cd_animator/CHANGELOG.md), [HANDOFF.md](HANDOFF.md) and the
> [0.46.0-rc.3 validation build](docs/RELEASE_0.46.0-rc.3.md).

## What you need

- Blender 4.4 or newer. Every check passes on 4.4.3, 4.5.14 LTS and 5.2.2.
- Crimson Desert installed on the same computer, at exe 1.0.0.3479. The add-on reads the game's packs directly.
- For the loader, Ultimate ASI Loader in the game's `bin64` folder, the same one every ASI mod uses.

## Install

The [releases page](https://github.com/shin2344234/cd-animator/releases) has three separate downloads, and none of them is inside another:

- `CDAnimator-Blender-<version>.zip` is the Blender add-on.
- `CDAnimator-Loader-<version>-DMM.zip` is the game plugin, for Definitive Mod Manager.
- `CDAnimator-Loader-<version>-Manual.zip` is the same game plugin for copying in by hand, not for DMM, with this README, the licence and MinHook's notice.

You need the Blender zip and one of the two Loader zips.

1. In Blender open Edit > Preferences > Get Extensions, open the menu at the top right, choose Install from Disk, and pick `CDAnimator-Blender-<version>.zip`. Leave it zipped.
2. With the game closed, import `CDAnimator-Loader-<version>-DMM.zip` in Definitive Mod Manager. Without DMM, copy `CDAnimator.asi` out of `CDAnimator-Loader-<version>-Manual.zip` into the game's `bin64` folder instead.
3. Make a folder named `CDAnimator` in `bin64`. DMM does not make it for you.
4. Start the game once. The loader writes `CDAnimator.ini` with every setting at its default.

The game reads the `CDAnimator` folder only when it starts, so a clip you send from Blender shows from the game's next start. [Installing](docs/install.md) has the rest, including where the add-on finds the game and its cache.

## Your first clip

1. In Blender, hover over the 3D viewport, press N and open the CD Animator tab.
2. Press Import character. Leave Character on `1_pc/1_phm/cd_phm_macduff/cd_phm_macduff_00000`, which is Kliff ([Reading the game's names](docs/concepts.md#reading-the-games-names) explains why), type `nor std idle` in Clip, press Return, click `cd_phm_basic_00_00_nor_std_idle_00` at the top of the list under it, and press OK.
3. Change the pose. [Posing with IK controls](docs/ik-controls.md) is the quickest way to move a hand or a foot.
4. Press Send to game, under In the game.
5. Start the game, load a save and let Kliff stand still. He plays your edit.

## Creature Browser and batch animation import (0.46.0-rc.3)

The fork extends the sidebar under **CD Animator → From the game** with
**Creature Browser**. It resolves the game's `CharacterInfo` records and
presents the verified asset and animation associations.

1. Hover in the 3D Viewport, press `N`, open **CD Animator**, then choose
   **Creature Browser** under **From the game**.
2. Search a record by partial name or exact numeric key. Examples:
   `animal_owl_wild_30060`, `30050`, `Animal_Fox_Wild_30050`. The list shows
   `Base` or `DLC (dlc_01)` provenance for the record. Some DLC builds are
   listed as records, but asset resolution currently uses the base pack index.
3. Select a record row. The compact summary shows the resolved appearance,
   skeleton and action package. The **Referenced** view lists clip files
   whose keyed bone tracks match the resolved rig and that are referenced by
   the action package, directly or through included charts or motion blends,
   and whose skeleton ownership is verified against the resolved rig. Clips
   inherited from an `additiveset` container are opt-in **Additive
   candidates**; clips whose owner cannot be established are opt-in
   **Unverified**; direct root-chart references are always kept. Owned clips
   with a few animated bones absent from the skeleton remain compatible with a
   skipped-bone warning, matching import/export. Each row shows its reference kinds (**Direct**, **Included Chart**, **Motion
   Blend**) and package slots (for example **DefaultUpperMain** and
   **RideOnHorse**); a single clip can keep several contexts and is
   deduplicated by full path. **Folder candidates** lists other clips in the
   skeleton's motion folder and is explicitly unverified. **Show provenance
   contexts** lists every retained context with direct nodes, include chains,
   blend slots/examples and compatibility; **Show source clip analysis**
   decodes only the selected clip on demand and labels measured facts,
   structural hypotheses and undecoded information separately, including the
   raw source-unit root-channel motion snapshot.
4. Use **Find animation** and the combinable **Package slot** / **Direct** /
   **Included chart** / **Motion blend** / **Additive candidates** /
   **Unverified** / **Folder candidates** filters to narrow the current list. Selection buttons: **Select all**, **Deselect
   all**, **Select All Direct**, **Select All Inherited**, **Invert
   Selection**. Check rows individually or drag across checkboxes. Bulk
   buttons apply to the current filtered list and clear hidden checks.
5. **Import character** builds the selected record's character and directly
   uses the checked animations (or the first animation in the filtered list
   when nothing is checked). It opens the original import options without the
   character search and animation lists: **Detail level (LOD)**, **Textures**,
   **Own proportions**, **Gear**, **Cloth**, **Hair sway**, **Voice**.
   Alternatively, select an already-built armature with the matching
   skeleton, then press **Import N selected** / **Import first animation** to
   import only the checked/first clip files onto it. Actions already imported
   for the same rig are skipped by full source path; imported Actions use
   Fake User and the last imported action is previewed through the normal
   CD Animator setup when applicable. A **CD Animator Batch Report** text
   block records OK / SKIP / FAILED per clip.
6. Counts and reference diagnostics are shown above the animation list.
   Missing/changed references or excluded rig-incompatible tracks are
   reported without hiding the direct/inherited provenance.

The active Action's info button opens **Inspect animation metadata and
motion**: in addition to the import snapshot, live Action measurement and
provenance contexts, it reports raw source/armature/world spaces with object
scale kept separate, root vs skeletal displacement, path length, velocities,
effective yaw and full 3D rotation, loop seam continuity, raw `cd_meta`
events/phases with unknown semantics, heuristic foot-contact/gait alignment,
and measured Right/Forward/TurningSpeed comparisons marked as deduced rather
than runtime proof. No units are converted to metres implicitly and no game
controller/foot-locking engine is implemented.

Parser additions in this fork support the named-header StaticInfo table
layout seen in newer/DLC `CharacterInfo` tables, the newer compact PAAC node
layout, and duplicate bone-track blocks by writing each channel once from the
first block. The feature is tested with Blender 5.3.0 headless; upstream's
4.4/4.5/5.2 support is preserved in code but was not re-tested for this fork.

## Building and checks

The add-on zip comes from `blender --command extension build --source-dir cd_animator --output-dir dist`, and the loader from `loader\build.bat`, which needs the Visual Studio 2022 Build Tools. Releases go through the release kit's scripts in `scripts\`. [Installing](docs/install.md) has both builds in full.

The checks in `tests\` run Blender headless against the installed game; [Checks](docs/checks.md) lists them and what each requires. `NOTES.md` holds the research behind the file formats and the game's behaviour.

For the fork additions specifically:

```bash
TMPDIR=/tmp/opencode PYTHONDONTWRITEBYTECODE=1 blender -b --factory-startup \
  --python-exit-code 1 --python tests/validate_creature_browser.py
```

This headless check covers the parser formats, seven creature records, the Fox
30051 compatibility filter, duplicate track blocks and the Creature Browser
import/selection helpers. See [HANDOFF.md](HANDOFF.md) for the M0 baseline and
the M1–M6 plan.

Validation and handoff documents for the fork: [0.46.0-rc.3 validation build](docs/RELEASE_0.46.0-rc.3.md),
[M0–M6 report](docs/M0-M6_REPORT.md), [M6 validation](docs/M6_VALIDATION.md),
[manual validation protocol](docs/MANUAL_VALIDATION.md),
[coordinates, units and tolerances](docs/COORDINATES_UNITS.md) and
[baseline technical debt](docs/TECH_DEBT_BASELINE.md).

## Credits

`formats/paac.py`, the action chart reader, and `formats/motionblend.py`, the blend reader and writer, are the ones Broomy's research wrote from the game's own loaders. The mesh vertex layout follows CrimsonForge (github.com/hzeemr/crimsonforge, MIT). `formats/wwise.py` ports the part of ww2ogg (github.com/hcs64/ww2ogg) that the game's voice files need, and `formats/packed_codebooks_aoTuV_603.bin` is ww2ogg's codebook table; both are under ww2ogg's BSD 3-clause licence, Copyright (c) 2002 Xiph.org Foundation and (c) 2009-2016 Adam Gashlin, which `formats/wwise.py` reproduces in full. `cmu-mocap-index-text.txt` is the motion list of B. Hahne's BVH release of the CMU Graphics Lab Motion Capture Database. The data used for Motion capture from CMU and the examples' motions was obtained from mocap.cs.cmu.edu. The database was created with funding from NSF EIA-0196217. The loader uses the instruction length decoder of MinHook (github.com/TsudaKageyu/minhook), Copyright (C) 2009-2017 Tsuda Kageyu, with portions Copyright (c) 2008-2009 Vyacheslav Patkov, under the BSD 2-clause licence that `loader/MinHook-LICENSE.txt` reproduces in full. Ship that file with `CDAnimator.asi`.

Fork-specific additions (Creature Browser, CharacterInfo/action-package
resolution, parser compatibility updates, duplicate track handling, integrated
batch import, documentation and tests) are maintained by
[Losco-Nosciuto](https://github.com/Losco-Nosciuto) on top of the original
project by Seth; the original copyright, credits and MIT licence remain in
force.

## Licence

MIT, in `LICENSE`.
