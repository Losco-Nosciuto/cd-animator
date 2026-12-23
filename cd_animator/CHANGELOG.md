# CD Animator 0.46.0-rc.3

Validation candidate with the Animation Inspector UX additions. Blender
manifest `version` remains the numeric `0.46.0` (`bl_info` `(0, 46, 0)`);
`release_tag = "0.46.0-rc.3"` identifies this validation build. Analysis
engine and cinematic measurements are unchanged.

- Creature Browser now validates skeleton ownership, not only keyed track
  hashes: declared and path-inferred skeleton paths are canonicalized (case,
  separators, `.pab`, optional `cd_` prefixes), clips declaring another
  skeleton are rejected, and unresolved ownership becomes opt-in **Unverified**
  instead of compatible. Matching clips inherited from an `additiveset` chart
  become opt-in **Additive candidates**; direct root-chart references remain
  visible. For `Animal_Bear_Wild_30048` this reduces compatible clips from
  1,473 to 260 (plus 62 additive candidates and 4 unverified) and excludes
  human scene/imp clips such as
  `1_pc/13_pim/01_npc/cd_ss00054_24_impsmell2_1act_pim_ing_00`. Folder
  candidates and `packs.clips_for` now use the same canonical skeleton-folder
  matching (bear folder candidates: 42).
- Creature Browser no longer rejects a rig-owned clip solely because a small
  number of its animated tracks are unknown to the skeleton; ownership
  (declared skeleton or clip path) is resolved before the unknown-track
  count, and an owned clip stays **compatible** with a warning reason such as
  `1/19 tracks not in rig; 1 animated bone skipped on import`, matching the
  importer's skip-and-preserve behaviour for bones absent from the armature.
  For the DLC `Animal_Blacktail_Rattlesnake_Wild_32402` record (key `32402`),
  the seven directly referenced `cd_m0354_00_00_*` clips (including
  `move_turn_l_00` and `move_turn_r_00`) now appear as compatible, giving 18
  compatible clips (15 direct + 3 inherited), 7 folder candidates and 0
  rejected clips in the skeleton folder. The missing hash (`0x970886a8`) is
  absent from all 265 `.pab` skeletons in the index and is skipped by import
  as documented in `docs/importing.md`; real ownership mismatches (for example
  the directly referenced scorpion clip in the same cobra chart) remain
  rejected, and additive/unverified categories are unchanged. The Elephant
  package keeps its 66 additive candidates plus one previously hidden owned
  clip becoming compatible (137 compatible total).
- Animation Inspector now starts with a **Summary** section showing duration,
  current/import classification labels and evidence, root displacement in
  armature/world spaces, mean/median/max speed, net effective yaw and 3D
  rotations, loop continuity and entry/exit/contact staging points.
- Added **Copy Report to Clipboard**: copies the complete report text with no
  truncation (tested in the GUI clipboard with full length/hash match).
- Added **Copy JSON to Clipboard**: copies complete structured data
  (`cdanim.inspection` v1) containing the summary, import snapshot, live
  Action measurement, motion/events/contact/staging measurements for external
  analysis.
- Added **Open in Text Editor**: writes the full report into a reusable Blender
  Text block and opens it in a Text Editor (new window when none exists),
  navigable and copyable on demand.
- All detail sections remain available in full; the dialog keeps the copy/Open
  buttons and Summary above a scrollable line UIList so the actions stay
  visible while reading details.
- Added `tests/check_inspector_ux.py`; existing analysis/motion/preview/M6
  tests remain PASS. Known baseline debt remains unchanged.

## 0.46.0-rc.2

Validation candidate built from the frozen M0–M6 implementation, with a
blocking import soft-lock fix. Blender manifest `version` remains the numeric
`0.46.0` (`bl_info` `(0, 46, 0)`); `release_tag = "0.46.0-rc.2"` identifies
this validation build.

- Fixed the multi-clip **Import character** soft lock on rigs with sway/chain
  bones (for example the Alpine Ibex): each imported clip activated with
  `simulate=True` and re-ran `chains.bake`/`cloth.set_range` over all frames.
  `anim.activate_clip(..., simulate=False)` now defers that work while
  preserving Action/slot/face-layer semantics, and `_build_character` applies
  all selected clips first and simulates chains/cloth once on the final active
  Action and facial layer. A 3-clip Ibex import now runs one chain bake
  (~3.5 s total including meshes); a 627-clip stress import completes (~19 s
  headless) instead of blocking Blender for minutes.
- Added `tests/check_import_activation.py` covering deferred simulation, face
  layer preservation, single final chain bake and the real Ibex multi-clip
  path.
- The 10 pre-existing baseline failures remain documented separately and were
  not fixed in this bugfix.

## 0.46.0-rc.1

Validation candidate built from the frozen M0–M6 implementation.
Blender manifest `version` is the numeric-compatible `0.46.0` (`bl_info`
`(0, 46, 0)`); `release_tag = "0.46.0-rc.1"` and the validation archive name
identify this release candidate. No upstream release, push or merge is implied.

- Reversible previews (isolated, overlay and NLA composition) with snapshot and
  rollback of scene, pose, Action/slot and NLA state, including Save/Save As,
  reopen, undo/redo and lifecycle handlers.
- Structured clip metadata (`cdanim.clipdata` v1) with import snapshot vs live
  Action separation, non-exclusive provenance contexts, motion-blend summaries,
  legacy 0.45.1 fallback, non-destructive merge and shared caches.
- Creature Browser with combinable package-slot/reference filters, provenance
  details and on-demand source clip analysis; Inspector report separating
  verified facts, hypotheses and undecoded/unknown information.
- Root-motion/skeletal/world motion diagnostics with explicit source,
  pose-basis, armature-local and Blender-world spaces, object-scale reporting,
  velocity/yaw/full-rotation, loop seam continuity, raw `cd_meta` events/phases,
  heuristic contact/gait analysis and Right/Forward/TurningSpeed relations.
- M6 end-to-end validation: Browser → batch import → metadata/provenance →
  preview → Inspector, read-only entry/exit/contact staging points, persistence
  after manual Action edits and save/reopen, duplicate-track regression
  (`B_Add_Tail_000..002`), and bounded performance with hundreds of Actions.
- The 10 pre-existing baseline test failures (LOD header flag `0x400`,
  `check_gear` table expectations, missing `out/mocap/90_32.bvh` fixture)
  remain documented as separate technical debt and were not fixed in this
  validation candidate.

## 0.45.1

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
