"""Check M6 real-game validation on the Alpine Ibex reference.

    blender -b --factory-startup --python-exit-code 1 --python tests/check_m6_ibex.py -- [game folder]

Read-only validation against the game's Base record Animal_AlpineIbex_10
(key 1002315), using temporary copies/cache in TMPDIR and an isolated profile.
Covers the full pipeline Browser -> import -> metadata/provenance -> preview
-> Inspector, metadata persistence after manual Action edits and save/reopen,
real entry/exit/contact staging points, and the 0.45.1 duplicate-bone-track
regression (`B_Add_Tail_000..002` in `cd_rd_prh_basic_00_00_abn_dam_05_00`).
"""

import json
import os
import sys
import tempfile
from collections import Counter
from types import SimpleNamespace

import bpy
from bpy_extras import anim_utils

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import cd_animator  # noqa: E402
from cd_animator import (analysis, anim, batch, clipdata, creature_browser,  # noqa: E402
                         creatures, export, inspector, motion, packs, preview, skeleton)
from cd_animator.formats import paa_codec, paz  # noqa: E402
import check_m6_pipeline as pipeline  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


def near(a, b, tol=1e-3):
    return a is not None and abs(a - b) <= tol


class _Items(list):
    def add(self):
        row = SimpleNamespace()
        self.append(row)
        return row

    def clear(self):
        super().clear()


class _BrowserOp:
    def __init__(self, record):
        self.records = _Items([SimpleNamespace(source=record.source, path=str(record.key))])
        self.clips = _Items()
        self.issues = _Items()
        self.record_index = 0
        self.clip_index = -1
        self.issue_index = 0
        self.clip_view = "EXPLICIT"
        self.clip_query = ""
        self.slot_filter = ""
        self.show_direct = self.show_included = self.show_blend = self.show_candidates = True
        self._choices = {}
        self._choice_record = None
        self.count_direct = self.count_included = self.count_blend = 0


def browser_paths(idx, record, queries):
    op = _BrowserOp(record)
    creature_browser._apply_clips(op, bpy.context)
    found = {}
    for query in queries:
        op.clip_query = query
        creature_browser._apply_clips(op, bpy.context)
        row = next((r for r in op.clips if query in r.path), None)
        if row is None:
            return None, None, op
        row.chosen = True
        op._choices[row.path] = True
        found[query] = (row.path, row.kinds, row.slots)
    op.clip_query = ""
    creature_browser._apply_clips(op, bpy.context)
    chosen = [row.path for row in op.clips if row.chosen]
    return chosen, found, op


def import_clip_copy(idx, arm, tmp, name):
    base = name.rsplit("/", 1)[-1]
    path = os.path.join(tmp, base + ".paa")
    with open(path, "wb") as f:
        f.write(paz.read(idx.by_path[packs.MOTION + name + ".paa"]))
    mb = idx.by_path.get(packs.ANIMMETA + name + ".paa_metabin")
    if mb is not None:
        with open(os.path.join(tmp, base + ".paa_metabin"), "wb") as f:
            f.write(paz.read(mb))
    return anim.import_clip(bpy.context, arm, path, layer=False, activate=False)


def main():
    global FAILS
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    cd_animator.register()
    try:
        if argv:
            packs.game_folder = lambda context=None: argv[0]
        idx = packs.index()
        catalog = creatures.catalog(idx)
        record = catalog.records.get((packs.BASE, 1002315))
        report(record is not None and record.name == "Animal_AlpineIbex_10",
               "validation record is Base Animal_AlpineIbex_10 (key 1002315)")
        if record is None:
            return
        details = catalog.details(record)
        clips = clipdata.record_provenance(idx, catalog, record)["clips"]
        tmp = tempfile.mkdtemp(prefix="cd_m6_ibex_", dir=os.environ.get("TMPDIR"))
        pab_path = os.path.join(tmp, "rig.pab")
        with open(pab_path, "wb") as f:
            f.write(paz.read(idx.by_path[details.model.skeleton + ".pab"]))
        arm, _odd = skeleton.build_armature(bpy.context, pab_path)
        arm.name = "M6IbisArm"
        arm["cd_game_path"] = details.model.skeleton
        arm.scale = (details.model.scale, details.model.scale, details.model.scale)
        bpy.context.view_layer.objects.active = arm
        arm.select_set(True)

        # 1. Browser listing/filter/provenance -> actual import operator -> batch report.
        queries = ("cd_rd_prh_00_00_nor_move_walk_f_step3_00",
                   "cd_rd_prh_basic_00_00_add_move_head_l_000")
        chosen, found, op = browser_paths(idx, record, queries)
        report(op is not None and chosen is not None and len(chosen) == 2
               and found is not None
               and all(row[0] in clips for row in found.values())
               and any("Direct" in row[1] or "Motion Blend" in row[1]
                       for row in found.values()),
               "Creature Browser resolves Ibex clips with non-empty provenance kinds")
        if not chosen:
            return
        before_names = {a.name for a in bpy.data.actions}
        result = bpy.ops.cd_animator.creature_import(
            creature_source=record.source, creature_key=str(record.key),
            clips="\n".join(chosen))
        report(result == {"FINISHED"}, "Creature Browser import operator finishes on the Ibex armature")
        new_actions = [a for a in bpy.data.actions if a.name not in before_names]
        report(len(new_actions) == 2 and all(a.use_fake_user for a in new_actions),
               "batch import creates two independent Fake User Actions")
        walk_action = next((a for a in new_actions
                            if "walk_f_step3_00" in a.get("cd_batch_clip", "")), None)
        partial_action = next((a for a in new_actions
                               if "add_move_head_l_000" in a.get("cd_batch_clip", "")), None)
        report(walk_action is not None and partial_action is not None
               and all(a.get("cd_batch_clip") and a.get("cd_batch_rig")
                       and a.get("cd_source") for a in new_actions),
               "browser-imported Actions keep batch clip/rig/source identity")
        if walk_action is None or partial_action is None:
            return
        stored_walk = clipdata.read(walk_action)
        stored_partial = clipdata.read(partial_action)
        report(stored_walk["storage"] == "structured"
               and stored_walk["channels"]["scope"] == clipdata.SCOPE_IMPORT
               and stored_walk["source_motion"] is not None
               and stored_walk["provenance"]["contexts"]
               and stored_partial["provenance"]["contexts"]
               and all(c["context"]["character"]["key"] == record.key
                       and c["context"]["package"] == "CD_R0001_Horse"
                       for c in stored_walk["provenance"]["contexts"])
               and any(c["context"]["package_slot"] == "DefaultUpperMain"
                       for c in stored_partial["provenance"]["contexts"]),
               "structured import snapshot, source_motion and Ibex provenance reach imported Actions")
        ad = arm.animation_data
        report(ad is not None and ad.action in new_actions and ad.action_slot is not None,
               "batch preview_last activates the last imported Action with its slot")
        report(any(t.name.startswith("CD Animator Batch Report")
                   and "Imported: 2" in t.as_string() and "Failed: 0" in t.as_string()
                   for t in bpy.data.texts),
               "batch report records OK/imported counts")
        action_count = len(bpy.data.actions)
        second = bpy.ops.cd_animator.creature_import(
            creature_source=record.source, creature_key=str(record.key),
            clips="\n".join(chosen))
        report(second == {"FINISHED"} and len(bpy.data.actions) == action_count
               and any(t.name.startswith("CD Animator Batch Report")
                       and "Imported: 0 | Skipped: 2" in t.as_string()
                       for t in bpy.data.texts),
               "re-importing the same browser selection skips existing Actions without duplicates")

        # 2. Preview and Inspector pipeline on real imported Actions.
        baseline = pipeline.csignatures(arm, new_actions)
        walk_sig = pipeline.action_signature(walk_action)
        partial_sig = pipeline.action_signature(partial_action)
        text = inspector.action_report_text(arm, walk_action)
        report("Import snapshot (measured from the source clip at import" in text
               and "Current Action (live Blender F-Curve measurement" in text
               and "source clip keys" in text and "armature-local" in text
               and "Blender world" in text and "root motion:" in text
               and "loop continuity:" in text and "staging points (derived read-only" in text
               and "Events/Phases" in text and "contact points:" in text
               and "Provenance contexts (all retained, non-exclusive)" in text
               and "CD_R0001_Horse" in text and "1002315" in text,
               "Inspector report combines import snapshot, live motion, contacts, stages and provenance")
        session = preview.PreviewSession(bpy.context, arm)
        session.isolated(walk_action)
        bpy.context.scene.frame_set(5)
        base_pelvis = arm.pose.bones["Bip01 Pelvis"].matrix.copy()
        base_head = arm.pose.bones["Bip01 Head"].matrix.copy()
        report(ad.action == walk_action and ad.action_slot is not None,
               "isolated preview shows the browser-imported walk Action")
        session.overlay_preview(walk_action, partial_action, composition="REPLACE",
                                influence=1.0, phase_offset=0.0)
        bpy.context.scene.frame_set(5)
        overlay_pelvis = arm.pose.bones["Bip01 Pelvis"].matrix.copy()
        overlay_head = arm.pose.bones["Bip01 Head"].matrix.copy()
        pelvis_delta = max(abs(a - b) for row_a, row_b in zip(base_pelvis, overlay_pelvis)
                           for a, b in zip(row_a, row_b))
        head_delta = (base_head.to_quaternion().rotation_difference(
            overlay_head.to_quaternion()).angle)
        report(pelvis_delta < 1e-4 and head_delta > 1e-3,
               "partial additive head Action overlays base locomotion without changing body pose")
        session.restore()
        assert_same = pipeline.csignatures(arm, new_actions) == baseline
        report(assert_same and pipeline.action_signature(walk_action) == walk_sig
               and pipeline.action_signature(partial_action) == partial_sig
               and preview.active_session(arm) is None,
               "real preview restores baseline and leaves both source Actions untouched")

        # 3. Real entry/exit/contact staging points without editing Astions.
        before_measure_sig = pipeline.action_signature(walk_action)
        walk_measure = motion.measure_action(arm, walk_action)
        staging = walk_measure["staging_points"]
        entry, exit_ = staging["entry"], staging["exit"]
        root_net_arm = [exit_["root_position_armature"][i] - entry["root_position_armature"][i]
                        for i in range(3)]
        root_net_world = [exit_["root_position_world"][i] - entry["root_position_world"][i]
                          for i in range(3)]
        contacts = staging["contacts"].get("Bip01 L Foot") or []
        report(staging["diagnostic_only"] is True
               and "no runtime anchor" in staging["note"]
               and entry["frame"] == 0.0 and exit_["frame"] == 46.0
               and near(entry["time_s"], 0.0) and near(exit_["time_s"], 46 / 30.0, 0.01)
               and near(root_net_arm[1], -4.3, 0.03)
               and near(root_net_world[1], -5.16, 0.05)
               and near(staging["root_travel"]["armature_net_displacement"][1], -4.3, 0.03)
               and near(staging["root_travel"]["world_net_displacement"][1], -5.16, 0.05),
               "real walk exposes read-only entry/exit root staging points in local and world spaces")
        report(contacts and all(set(("begin_frame", "end_frame", "begin_s", "end_s",
                                     "begin_position_world", "end_position_world",
                                     "mean_position_world")) <= set(iv) for iv in contacts)
               and len(entry["foot_positions_world"]) >= 2
               and len(exit_["foot_positions_world"]) >= 2,
               "real walk contact intervals carry measured world contact positions and foot staging")
        inspector.action_report_text(arm, walk_action)
        motion.measure_action(arm, walk_action)
        report(pipeline.action_signature(walk_action) == before_measure_sig
               and len(bpy.data.actions) == action_count,
               "real staging measurement and Inspector do not modify the Action or create Actions")

        # 4. 0.45.1 duplicate-bone-track regression on the real Ibex clip.
        dup_name = next((n for n in idx.clips
                         if n.endswith("cd_rd_prh_basic_00_00_abn_dam_05_00")
                         and "cd_r0002_00_horse" in n), None)
        if dup_name is None:
            dup_name = next((n for n in idx.clips if n.endswith("cd_rd_prh_basic_00_00_abn_dam_05_00")), None)
        report(dup_name is not None, "duplicate-track Ibex clip is present in the game index")
        if dup_name:
            paa_codec.register_names([b.name for b in arm.data.bones])
            raw_dup = paz.read(idx.by_path[packs.MOTION + dup_name + ".paa"])
            _hdr, td_dup = paa_codec.decode_file(raw_dup)
            counts = Counter(bt.name for bt in td_dup.bones)
            dup_expected = ("B_Add_Tail_000", "B_Add_Tail_001", "B_Add_Tail_002")
            report(len(td_dup.bones) == 45
                   and all(counts.get(name) == 2 for name in dup_expected),
                   "real clip holds two raw blocks each for B_Add_Tail_000/001/002 (45 blocks total)")
            dup_action, dup_unknown = import_clip_copy(idx, arm, tmp, dup_name)
            dup_stored = clipdata.read(dup_action)
            blocks = json.loads(dup_action["cd_blocks"])
            block_counts = Counter(b.get("name") for b in blocks if b.get("name"))
            dup_slot = next(s for s in dup_action.slots if s.target_id_type == "OBJECT")
            dup_bag = anim_utils.action_get_channelbag_for_slot(dup_action, dup_slot)
            fcurve_pairs = [(fc.data_path, fc.array_index) for fc in dup_bag.fcurves]
            curves_ok = True
            for bone in dup_expected:
                bone_curves = [fc for fc in dup_bag.fcurves if f'"{bone}"' in fc.data_path]
                if len(bone_curves) != 10 or len({(fc.data_path, fc.array_index)
                                                  for fc in bone_curves}) != 10:
                    curves_ok = False
            report(not dup_unknown
                   and all(name in dup_stored["channels"]["duplicate_tracks"] for name in dup_expected)
                   and len(blocks) == 45
                   and all(block_counts[name] == 2 for name in dup_expected)
                   and curves_ok and len({(p, i) for p, i in fcurve_pairs}) == len(fcurve_pairs),
                   "import keeps duplicate blocks in cd_blocks/metadata and one F-Curve per channel")
            dup_sig = pipeline.action_signature(dup_action)
            _h, out_td, problems = export.build_track_data(arm, dup_action, bake=False)
            out_counts = Counter(bt.name for bt in out_td.bones)
            report(len(out_td.bones) == 45
                   and all(out_counts.get(name) == 2 for name in dup_expected)
                   and not problems,
                   "duplicate-track clip exports cleanly with its 45 blocks preserved")
            dup_result = motion.measure_action(arm, dup_action)
            report(dup_result["staging_points"]["exit"]["frame"] == dup_action.frame_end
                   and pipeline.action_signature(dup_action) == dup_sig,
                   "duplicate-track Action remains readable/measurable without mutation")

        # 5. Manual Action edits + save/reopen persistence on real imported metadata.
        stored_before_edit = clipdata.read(walk_action)
        pre_edit_sig = pipeline.action_signature(walk_action)
        legacy_props_before = pre_edit_sig["props"]
        digest_before_edit = analysis.inspect_action(arm, walk_action)["digest"]
        slot = next(s for s in walk_action.slots if s.target_id_type == "OBJECT")
        bag = anim_utils.action_get_channelbag_for_slot(walk_action, slot)
        edited_curve = None
        for fc in bag.fcurves:
            if fc.data_path == 'pose.bones["B_MoveControl_01"].location' and fc.array_index == 1:
                for i, point in enumerate(fc.keyframe_points):
                    if i > 0:
                        point.co[1] = float(point.co[1]) - 0.5
                fc.update()
                edited_curve = fc
                break
        manual_event = walk_action.cd_meta.events.add()
        manual_event.begin, manual_event.end, manual_event.type = 0.05, 0.1, 7
        edited_sig = pipeline.action_signature(walk_action)
        stored_after_edit = clipdata.read(walk_action)
        report(edited_curve is not None
               and stored_after_edit["channels"] == stored_before_edit["channels"]
               and stored_after_edit["channels"]["scope"] == clipdata.SCOPE_IMPORT
               and stored_after_edit["intrinsic"]["duration"] == stored_before_edit["intrinsic"]["duration"]
               and len(stored_after_edit["events"]["items"])
               == len(stored_before_edit["events"]["items"]) + 1
               and edited_sig != pre_edit_sig,
               "real Action metadata snapshot stays import-scoped after manual curve/event edits")
        edited_live = analysis.inspect_action(arm, walk_action)
        edited_motion = motion.measure_action(arm, walk_action)
        report(edited_live["digest"] != digest_before_edit
               and edited_motion["source_snapshot"] is not None
               and near(edited_motion["root_motion"]["travel_carriers"]["B_MoveControl_01"]
                        ["armature"]["net_displacement_length"], 4.8, 0.1),
               "live Inspector/motion reflect manual real-Action curve edits")
        edited_sig_before_save = pipeline.action_signature(walk_action)
        save_path = os.path.join(tmp, "m6_ibex_metadata.blend")
        walk_name, arm_name = walk_action.name, arm.name
        saved = bpy.ops.wm.save_as_mainfile(filepath=save_path)
        report(saved == {"FINISHED"} and os.path.isfile(save_path),
               "temporary Ibex metadata blend saved")
        opened = bpy.ops.wm.open_mainfile(filepath=save_path)
        report(opened == {"FINISHED"}, "saved Ibex metadata blend reopens")
        try:
            cd_animator.register()
        except (RuntimeError, ValueError):
            pass
        reopened_action = bpy.data.actions.get(walk_name)
        reopened_arm = bpy.data.objects.get(arm_name)
        report(reopened_action is not None and reopened_arm is not None,
               "reopened Ibex blend keeps the imported walk Action and armature")
        if reopened_action is not None and reopened_arm is not None:
            reopened = clipdata.read(reopened_action)
            report(reopened["storage"] == "structured"
                   and reopened["channels"]["scope"] == clipdata.SCOPE_IMPORT
                   and reopened["channels"]["track_count"] == stored_before_edit["channels"]["track_count"]
                   and reopened["source_motion"] == stored_before_edit["source_motion"]
                   and len(reopened["provenance"]["contexts"])
                   == len(stored_before_edit["provenance"]["contexts"])
                   and all(c["context"]["character"]["key"] == record.key
                           for c in reopened["provenance"]["contexts"])
                   and len(reopened["events"]["items"])
                   == len(stored_after_edit["events"]["items"])
                   and any(e["type"] == 7 for e in reopened["events"]["items"]),
                   "real structured metadata, provenance, source_motion and manual event survive reopen")
            report(pipeline.action_signature(reopened_action) == edited_sig_before_save
                   and pipeline.action_signature(reopened_action)["props"] == legacy_props_before,
                   "real manual curve edits and legacy cd_* properties persist after reopen")
            reopened_live = analysis.inspect_action(reopened_arm, reopened_action)
            reopened_motion = motion.measure_action(reopened_arm, reopened_action)
            report(reopened_live["digest"] == edited_live["digest"]
                   and reopened_motion["staging_points"]["exit"]["frame"] == 46.0
                   and "Import snapshot" in inspector.action_report_text(reopened_arm, reopened_action),
                   "reopened real Action live scope matches edits while import snapshot remains distinct")
    finally:
        try:
            preview.restore_all()
        except Exception:
            pass
        try:
            cd_animator.unregister()
        except (RuntimeError, ValueError):
            pass
    print("PASS" if not FAILS else f"FAIL: {FAILS} checks")
    sys.stdout.flush()
    return FAILS


if __name__ == "__main__":
    os._exit(0 if main() == 0 else 1)
