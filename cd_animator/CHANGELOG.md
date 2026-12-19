# CD Animator 0.45.1

- Fixed animation import failing with `F-Curve ... already exists in this
  channelbag` when a game clip stores a duplicate bone track block (seen in the
  Alpine Ibex/horse damage clip `cd_rd_prh_basic_00_00_abn_dam_05_00`). Each
  rotation, position and scale channel is now created once from the first block
  that carries it; duplicate blocks stay in template metadata.

## 0.45.0

- Creature Browser Import character opens the familiar character options without
  Character search, Clip list or Facial clip list: Detail level (LOD), Textures,
  Own proportions, Gear, Cloth, Hair sway and Voice are still selectable. The
  checked animations (or first listed when none are checked) are used directly.
- Added Select All Direct, Select All Inherited and Invert Selection alongside
  Select all / Deselect all. Bulk selections apply to the current filtered list
  and clear hidden checks so each action is exact.

## 0.44.1

- Creature Browser search updates are debounced and do not auto-run rig validation
  for every keystroke. Track compatibility scans read only lead/block headers
  (fox resolution ~0.8 s) instead of decoding all keyframes.
- Browser import uses checked animations directly (falling back to the first
  listed animation) for both Import character and importing onto an existing
  armature; no single-clip chooser opens from the browser.

## 0.44.0

- Creature Browser animation references now validate keyed bone track hashes
  against the resolved rig and reject existing declared mismatched skeletons.
  The fox record drops from 5,622 raw references to 335 compatible clips while
  retaining parent `dog` macrotype and fox-specific animations.
- Explicit lists show direct and inherited clips with excluded-reference counts.
  Folder candidates remain separate and unverified.
- Batch Import is integrated into Creature Browser with row checkboxes and
  Select all / Deselect all for the filtered list. The separate Batch Import
  button, dialog and File > Import entry were removed.

## 0.43.0

- Added **From the game → Creature Browser** with name and numeric-key search,
  Base/DLC record provenance, and appearance, skeleton and action-package details.
- Followed chart includes and motion blends to show explicit animation references
  separately from unverified motion-folder candidates. Added reference diagnostics.
- Connected the browser to the existing character and Batch Import dialogs.
- Added support for named StaticInfo headers and the newer PAAC layout while
  preserving the previously supported layouts, including PAAC serialization.
- DLC CharacterInfo rows are visible; asset resolution still uses the base pack
  index. Shared chart references can include clips for other rigs.

## 0.42.1

- Local fork baseline on top of upstream `shin2344234/cd-animator` v0.42.0
  (`d3c6652f9ed07deb45c387df3c7d2623fc94610d`).
- Added the original Batch Import browser for existing armatures, standalone
  Action creation (`anim.import_clip(..., activate=False)`), duplicate skip by
  full source path and rig fingerprint, and the `CD Animator Batch Report`.
- The Batch Import dialog was later folded into the Creature Browser (0.44.0);
  the original character/animation import operators remain available.

## Upstream baseline

This fork preserves the upstream history and MIT-licensed code from
[shin2344234/cd-animator](https://github.com/shin2344234/cd-animator)
through `v0.42.0`. The versions above `0.42.0` are local fork versions, not
upstream releases.
