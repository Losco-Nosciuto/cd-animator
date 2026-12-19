"""Check M6 end-to-end validation: preview, metadata persistence and staging.

    blender -b --factory-startup --python-exit-code 1 --python tests/check_m6_pipeline.py

Self-contained synthetic fixtures in TMPDIR only; no game files are read.
Covers full-body/partial isolated preview order, partial/partial, pre-existing
NLA isolation and exact restore, overlay of a partial Action on a locomotion
base, Action slots and Fake User, face/chains companion compatibility,
metadata persistence after manual Action edits and save/reopen, legacy
Blender-file compatibility, read-only entry/exit/contact staging points, and
bounded performance with hundreds of Actions.
"""

import json
import os
import sys
import tempfile
import time
from unittest.mock import patch

import bpy
from mathutils import Quaternion

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import cd_animator  # noqa: E402
from cd_animator import (analysis, anim, chains, clipdata, cloth, inspector,  # noqa: E402
                         motion, preview)
import check_clipdata as fixtures  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


def near(a, b, tol=1e-4):
    return a is not None and abs(a - b) <= tol


def make_armature(name="M6Arm", with_feet=False):
    scene = bpy.context.scene
    arm_data = bpy.data.armatures.new(name)
    arm = bpy.data.objects.new(name, arm_data)
    scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    specs = [
        ("A", (0, 0, 0), (0, 1, 0), None),
        ("B", (0, 1, 0), (0, 2, 0), "A"),
        ("Bip01", (0, 0, 0), (0, 1, 0), None),
        ("Bip01 Pelvis", (0, 0.2, 0), (0, 1.2, 0), "Bip01"),
        ("Bip01 Head", (0, 1.2, 0), (0, 1.7, 0), "Bip01 Pelvis"),
        ("B_face_com", (0, 1.5, 0), (0, 2.0, 0), "Bip01 Head"),
        ("ChainBone", (0, 1.0, 0.4), (0, 1.5, 0.4), "Bip01 Pelvis"),
    ]
    if with_feet:
        specs += [
            ("Bip01 L Foot", (0.2, 0, 0), (0.2, 0.5, 0), "Bip01"),
            ("Bip01 R Foot", (-0.2, 0, 0), (-0.2, 0.5, 0), "Bip01"),
            ("Bip01 L Toe0", (0.2, 0, 0), (0.2, 0.3, 0), "Bip01 L Foot"),
            ("Bip01 R Toe0", (-0.2, 0, 0), (-0.2, 0.3, 0), "Bip01 R Foot"),
        ]
    for bname, head, tail, parent in specs:
        eb = arm_data.edit_bones.new(bname)
        eb.head, eb.tail = head, tail
        if parent:
            eb.parent = arm_data.edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    arm["cd_game_path"] = "character/model/test/test_rig"
    return arm


def make_action(name, arm, channels, frame_end=10, fake_user=True):
    action = bpy.data.actions.new(name)
    action.use_fake_user = fake_user
    slot = action.slots.new(id_type="OBJECT", name=arm.name)
    layer = action.layers.new("Layer")
    strip = layer.strips.new(type="KEYFRAME")
    bag = strip.channelbag(slot, ensure=True)
    for bone, props in channels.items():
        for prop, indices in props.items():
            for index, keys in indices.items():
                fc = bag.fcurves.new(f'pose.bones["{bone}"].{prop}', index=index)
                fc.group = bag.groups.get(bone) or bag.groups.new(bone)
                fc.keyframe_points.add(len(keys))
                for i, (frame, value) in enumerate(keys):
                    fc.keyframe_points[i].co = (frame, value)
                    fc.keyframe_points[i].interpolation = "LINEAR"
                fc.update()
    action.use_frame_range = True
    action.frame_start = 0
    action.frame_end = frame_end
    return action, slot


def qkeys(axis, angles_deg, frame_end):
    out = {}
    for i in range(4):
        out[i] = []
    for frame, deg in angles_deg:
        q = Quaternion(axis, deg * 3.141592653589793 / 180.0)
        for i, value in enumerate((q.w, q.x, q.y, q.z)):
            out[i].append((frame, value))
    # Always keep keys at frame 0 and frame_end for deterministic tests.
    if angles_deg[0][0] != 0 or angles_deg[-1][0] != frame_end:
        raise ValueError("angles must include start and end frames")
    return out


def rotation_channels(bone, axis, angles, frame_end):
    return {bone: {"rotation_quaternion": qkeys(axis, angles, frame_end)}}


def location_channels(bone, keys):
    channels = {bone: {"location": {}}}
    for i in range(3):
        channels[bone]["location"][i] = [(f, value[i]) for f, value in keys]
    return channels


def action_signature(action):
    """Deep deterministic fingerprint of an Action's curves/properties/meta."""
    data = {
        "name": action.name,
        "use_fake_user": bool(action.use_fake_user),
        "use_frame_range": bool(action.use_frame_range),
        "frame_start": float(action.frame_start),
        "frame_end": float(action.frame_end),
        "props": {},
        "slots": [],
        "curves": [],
        "meta": {
            "loaded": bool(getattr(action.cd_meta, "loaded", False)),
            "events": [(float(e.begin), float(e.end), int(e.type)) for e in action.cd_meta.events],
            "phases": [(float(p.t0), float(p.t1), int(p.a), int(p.b),
                        float(p.x), float(p.y), float(p.z)) for p in action.cd_meta.phases],
        },
    }
    for key in sorted(action.keys()):
        if key == "cd_clipdata":
            data["props"][key] = action[key]
        else:
            value = action[key]
            try:
                value = json.loads(json.dumps(value, default=lambda x: list(x)))
            except TypeError:
                value = str(value)
            data["props"][key] = value
    for slot in action.slots:
        data["slots"].append((slot.identifier, slot.name_display, slot.target_id_type))
    for layer in action.layers:
        for strip in layer.strips:
            for slot in action.slots:
                bag = strip.channelbag(slot, ensure=False)
                if bag is None:
                    continue
                for fc in bag.fcurves:
                    data["curves"].append((
                        slot.identifier, fc.data_path, int(fc.array_index),
                        tuple((round(float(p.co[0]), 6), round(float(p.co[1]), 8),
                               p.interpolation) for p in fc.keyframe_points),
                    ))
    data["curves"].sort()
    return data


def scene_signature(scene):
    return (scene.frame_current, scene.frame_start, scene.frame_end,
            scene.frame_step, scene.render.fps, scene.render.fps_base,
            scene.use_preview_range, scene.frame_preview_start, scene.frame_preview_end)


def track_signature(ad):
    return [(t.name, t.mute, t.is_solo, t.lock,
             [(s.action.name if s.action else None,
               s.action_slot.identifier if s.action_slot else None,
               s.blend_type, s.extrapolation, float(s.influence),
               float(s.frame_start), float(s.frame_end)) for s in t.strips])
            for t in ad.nla_tracks]


def pose_signature(arm):
    return {pb.name: (pb.rotation_mode, tuple(pb.rotation_quaternion),
                      tuple(pb.rotation_euler), tuple(pb.rotation_axis_angle),
                      tuple(pb.location), tuple(pb.scale)) for pb in arm.pose.bones}


def csignatures(arm, actions):
    ad = arm.animation_data
    return {
        "scene": scene_signature(bpy.context.scene),
        "ad": (ad.action.name if ad and ad.action else None,
               ad.action_slot.identifier if ad and ad.action_slot else None,
               ad.action_blend_type, ad.action_extrapolation, ad.action_influence,
               ad.use_nla, ad.nla_tracks.active.name if ad.nla_tracks.active else None),
        "tracks": track_signature(ad),
        "pose": pose_signature(arm),
        "object": (tuple(arm.location), tuple(arm.scale), tuple(arm.rotation_euler),
                   tuple(arm.matrix_basis[0]), tuple(arm.matrix_basis[3]),
                   arm.get("cd_test_prop")),
        "actions": {a.name: action_signature(a) for a in actions},
    }


def assert_signature_same(before, after, label):
    report(before == after, label)
    if before != after:
        for key in before:
            if before[key] != after[key]:
                print(f"      differs: {key}")


def test_preview_pipeline():
    print("M6 preview pipeline: full/partial, NLA isolation/restore, overlay, slots, face/chains:")
    scene = bpy.context.scene
    scene.frame_set(4)
    arm = make_armature("M6PrevArm")
    ad = arm.animation_data_create()

    full, sfull = make_action("M6Full", arm, {
        **location_channels("A", [(0, (0, 0, 0)), (10, (0.2, 0, 0))]),
        **rotation_channels("B", (0, 0, 1), [(0, 0), (10, 40)], 10),
        **rotation_channels("Bip01 Head", (0, 0, 1), [(0, 0), (10, 30)], 10),
        **location_channels("Bip01 Pelvis", [(0, (0, 0, 0)), (10, (0, 0.3, 0))]),
    }, 10)
    partial_head, sh = make_action("M6PartialHead", arm,
                                   rotation_channels("Bip01 Head", (0, 0, 1),
                                                     [(0, 0), (10, 70)], 10), 10)
    partial_pelvis, sp = make_action("M6PartialPelvis", arm,
                                     location_channels("Bip01 Pelvis", [(0, (0, 0, 0)),
                                                                        (10, (0.4, 0, 0))]), 10)
    base, sb = make_action("M6BaseLoco", arm, {
        **rotation_channels("Bip01", (0, 0, 1), [(0, 0), (10, 20)], 10),
        **location_channels("Bip01 Pelvis", [(0, (0, 0, 0)), (10, (0, 0.2, 0))]),
        **rotation_channels("Bip01 Head", (0, 0, 1), [(0, 0), (10, 10)], 10),
    }, 10)
    face, sf = make_action("M6Face", arm,
                           rotation_channels("B_face_com", (0, 1, 0), [(0, 0), (10, 25)], 10), 10)
    face["cd_face"] = True
    chain_act, sc = make_action("M6Chain", arm,
                                rotation_channels("ChainBone", (0, 0, 1), [(0, 0), (10, 35)], 10), 10)
    user_action, su = make_action("M6UserNla", arm,
                                  rotation_channels("A", (0, 0, 1), [(0, 0), (10, 15)], 10), 10)
    multi = bpy.data.actions.new("M6MultiSlot")
    multi.use_fake_user = True
    other_slot = multi.slots.new(id_type="OBJECT", name="OtherRig")
    own_slot = multi.slots.new(id_type="OBJECT", name=arm.name)
    layer = multi.layers.new("Layer")
    strip = layer.strips.new(type="KEYFRAME")
    for slot, angle in ((other_slot, 0.2), (own_slot, 0.9)):
        bag = strip.channelbag(slot, ensure=True)
        q = Quaternion((0, 0, 1), angle)
        for i in range(4):
            fc = bag.fcurves.new('pose.bones["Bip01"].rotation_quaternion', index=i)
            fc.keyframe_points.add(2)
            fc.keyframe_points[0].co = (0, q[i])
            fc.keyframe_points[1].co = (10, q[i])
            fc.update()
    multi.use_frame_range = True
    multi.frame_start, multi.frame_end = 0, 10
    source_actions = [full, partial_head, partial_pelvis, base, face, chain_act,
                      user_action, multi]

    ad.action, ad.action_slot = full, sfull
    ad.action_blend_type, ad.action_extrapolation, ad.action_influence = "COMBINE", "HOLD_FORWARD", 0.8
    ad.use_nla = True
    user_track = ad.nla_tracks.new()
    user_track.name = "UserTrack"
    ustrip = user_track.strips.new("User", 0, user_action)
    ustrip.action_slot = su
    ustrip.blend_type, ustrip.extrapolation = "ADD", "HOLD"
    ustrip.influence, ustrip.frame_start, ustrip.frame_end = 0.35, 0, 10
    user_track.is_solo = True
    face_track = ad.nla_tracks.new()
    face_track.name = anim.FACE_TRACK
    fstrip = face_track.strips.new("Face", 0, face)
    fstrip.action_slot = sf
    fstrip.blend_type, fstrip.extrapolation = "REPLACE", "HOLD_FORWARD"
    chain_track = ad.nla_tracks.new()
    chain_track.name = "CD chains"
    cstrip = chain_track.strips.new("Chains", 0, chain_act)
    cstrip.action_slot = sc
    cstrip.blend_type, cstrip.extrapolation = "REPLACE", "HOLD"
    arm.location, arm.scale, arm.rotation_euler = (1.0, 2.0, 3.0), (1.1, 1.2, 1.3), (0.1, 0.2, 0.3)
    arm["cd_test_prop"] = "preserve-me"
    arm.pose.bones["B"].location = (0.1, 0.2, 0.3)
    scene.frame_set(4)
    scene.frame_start, scene.frame_end = 1, 42
    baseline = csignatures(arm, source_actions)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("preview must not regenerate chains/cloth")

    with patch.object(chains, "bake", forbidden), patch.object(cloth, "set_range", forbidden):
        session = preview.PreviewSession(bpy.context, arm)
        session.isolated(full)
        report(user_track.mute is True and user_track.is_solo is False
               and face_track.mute is False and chain_track.mute is False,
               "isolated preview mutes user NLA while keeping CD face/chains companions")
        scene.frame_set(5)
        report(abs(arm.pose.bones["Bip01 Head"].rotation_quaternion.w
                   - Quaternion((0, 0, 1), 0.25 * 3.141592653589793 / 180.0 * 2).w) > 1e-3
               and abs(arm.pose.bones["B_face_com"].rotation_quaternion.w
                       - Quaternion((0, 1, 0), 0.25 * 3.141592653589793 / 180.0 * 2).w) > 1e-4
               and abs(arm.pose.bones["ChainBone"].rotation_quaternion.w
                       - Quaternion((0, 0, 1), 0.25 * 3.141592653589793 / 180.0 * 2).w) > 1e-4,
               "isolated full action plus face/chains companion tracks are visible")
        # Full -> PartialHead -> PartialPelvis -> PartialHead -> Full.
        session.isolated(partial_head)
        scene.frame_set(5)
        report(near(arm.pose.bones["B"].rotation_quaternion.w, 1.0, 1e-6)
               and near(arm.pose.bones["B"].location[0], 0.0, 1e-6)
               and abs(arm.pose.bones["Bip01 Head"].rotation_quaternion.w - 1.0) > 1e-3,
               "full -> partial resets unkeyed bones while applying partial channels")
        session.isolated(partial_pelvis)
        scene.frame_set(5)
        report(near(arm.pose.bones["Bip01 Head"].rotation_quaternion.w, 1.0, 1e-6)
               and abs(arm.pose.bones["Bip01 Pelvis"].location.x) > 1e-3,
               "partial -> partial leaves no residual channels from the first partial")
        session.isolated(full)
        scene.frame_set(5)
        report(abs(arm.pose.bones["B"].rotation_quaternion.w - 1.0) > 1e-3
               and abs(arm.pose.bones["Bip01 Head"].rotation_quaternion.w - 1.0) > 1e-3
               and abs(arm.pose.bones["Bip01 Pelvis"].location.y) > 1e-3,
               "partial -> full restores every full-body channel")
        # Partial overlay on base locomotion.
        session.overlay_preview(base, partial_head, composition="REPLACE", influence=1.0,
                                phase_offset=0.0)
        scene.frame_set(5)
        base_root_q = Quaternion((0, 0, 1), 10 * 3.141592653589793 / 180.0)
        base_head_q = Quaternion((0, 0, 1), 5 * 3.141592653589793 / 180.0)
        partial_head_q = Quaternion((0, 0, 1), 35 * 3.141592653589793 / 180.0)
        report(arm.pose.bones["Bip01"].rotation_quaternion.rotation_difference(base_root_q).angle < 1e-3
               and abs(arm.pose.bones["Bip01 Pelvis"].location.y - 0.1) < 1e-3
               and arm.pose.bones["Bip01 Head"].rotation_quaternion.rotation_difference(
                   partial_head_q).angle < 1e-3,
               "partial overlay on base locomotion keeps base body and applies partial head")
        session.set_overlay(influence=0.5)
        scene.frame_set(5)
        mid_actual = arm.pose.bones["Bip01 Head"].rotation_quaternion.normalized()
        mid_angle_deg = mid_actual.angle * 180.0 / 3.141592653589793
        report(near(mid_angle_deg, 20.0, 1.5)
               and 5.0 < mid_angle_deg < 35.0,
               "partial overlay influence 0.5 blends base and partial channels mid-way")
        session.set_overlay(composition="ADD", influence=1.0)
        scene.frame_set(5)
        add_q = arm.pose.bones["Bip01 Head"].rotation_quaternion.copy()
        session.set_overlay(composition="REPLACE", influence=1.0)
        scene.frame_set(5)
        report(add_q != arm.pose.bones["Bip01 Head"].rotation_quaternion,
               "explicit overlay composition changes evaluation")
        session.restore()
        report(not session.restore() and session.closed,
               "preview restore is clean and idempotent")

    # Multi-slot selection and Fake User.
    session = preview.PreviewSession(bpy.context, arm).isolated(multi)
    report(session.action == multi and ad.action_slot == own_slot
           and ad.action == multi and multi.use_fake_user is True,
           "multi-slot Action selects the armature slot and preserves Fake User")
    session.restore()
    assert_signature_same(baseline, csignatures(arm, source_actions),
                          "preview pipeline restores scene/NLA/pose/object and leaves every source Action unchanged")
    report(preview.active_session(arm) is None
           and all(action.use_fake_user for action in source_actions),
           "no preview session remains and Fake User survives on all source Actions")


def test_metadata_persistence_manual_edits():
    print("M6 metadata persistence after manual edits, save/reopen and legacy file compatibility:")
    folder = tempfile.mkdtemp(prefix="cd_m6_meta_", dir=os.environ.get("TMPDIR"))
    clip_path, _data = fixtures.write_fixture(folder)
    arm = fixtures.make_armature()
    arm.name = "M6MetaArm"
    action, _unknown = anim.import_clip(bpy.context, arm, str(clip_path),
                                        layer=False, activate=False)
    action["cd_custom_keep"] = "legacy-value"
    # Attach two non-exclusive contexts and a blend summary.
    clip_name = "character/motion/test/add_test_clip"
    blend_path = "character/binary/motionblending/test/locomotion.motionblending"
    ctx1 = {
        "clip_path": clip_name,
        "context": {"kind": "character_record",
                    "character": {"source": "Base", "key": 30060, "name": "Animal_One"},
                    "package": "TestPackage", "package_slot": "DefaultUpperMain",
                    "root_chart": "actionchart/bin__/upperaction/a.paac",
                    "skeleton": "character/model/test/test_rig.pab"},
        "references": {"direct_nodes": [{"chart": "a.paac", "node": 1, "action_key": 10}],
                       "included_nodes": [], "blends": []},
        "compatibility": {"skeleton": "character/model/test/test_rig.pab", "status": "compatible"},
    }
    ctx2 = {
        "clip_path": clip_name,
        "context": {"kind": "character_record",
                    "character": {"source": "dlc_01", "key": 30061, "name": "Riding_One"},
                    "package": "TestPackage", "package_slot": "RideOnHorse",
                    "root_chart": "actionchart/bin__/upperaction/b.paac",
                    "skeleton": "character/model/test/test_rig.pab"},
        "references": {"direct_nodes": [],
                       "included_nodes": [{"chart": "inc.paac", "node": 4, "action_key": 20,
                                           "via": ["b.paac", "inc.paac"]}],
                       "blends": [{"blend": blend_path, "slot": 2, "example_indices": [1],
                                   "examples": [{"index": 1, "parameters": [0.5, 3.0, 0.2]}],
                                   "via": []}]},
        "compatibility": {"skeleton": "character/model/test/test_rig.pab", "status": "compatible"},
    }
    clipdata.merge_provenance(action, [ctx1, ctx2], {
        blend_path: {"path": blend_path,
                     "dimensions": [{"name": "MovingSpeedRightInLocal"},
                                    {"name": "MovingSpeedForwardInLocal"},
                                    {"name": "TurningSpeed"}],
                     "example_count": 1, "parameter_min_max": [0.0, 10.0] * 3},
    })
    stored_before = clipdata.read(action)
    legacy_props_before = fixtures.action_props(action)
    source_motion_before = stored_before["source_motion"]
    assert source_motion_before is not None
    # Create a legacy 0.45.1-only Action (no cd_clipdata) for compatibility.
    legacy = bpy.data.actions.new("M6LegacyOnly")
    legacy.use_fake_user = True
    legacy["cd_source"] = "/tmp/fake/m6_legacy.paa"
    legacy["cd_lod"] = False
    legacy["cd_duration"] = 1.0
    legacy["cd_rec1"] = [1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.1, 0.2, 0.3]
    legacy["cd_blocks"] = json.dumps([{"hash": 1, "name": "Bip01", "kind": 2,
                                       "scale": 0, "rot": 0, "pos": 2, "aux": 0, "neg": []}])
    legacy["cd_key"] = "legacy_key"
    legacy["cd_loop"] = True
    legacy.cd_meta.loaded = True
    le = legacy.cd_meta.events.add()
    le.begin, le.end, le.type = 0.1, 0.4, 4
    lp = legacy.cd_meta.phases.add()
    lp.t0, lp.t1, lp.a, lp.b, lp.x, lp.y, lp.z = 0.0, 0.5, 0, 2, 0.1, 0.2, 0.3
    legacy_props = fixtures.action_props(legacy)
    legacy_sig = action_signature(legacy)

    # Manual Action edits: curves + frame range + event metadata.
    pre_edit_sig = action_signature(action)
    digest_before_edit = analysis.inspect_action(arm, action)["digest"]
    from bpy_extras import anim_utils
    slot = next(s for s in action.slots if s.target_id_type == "OBJECT")
    bag = anim_utils.action_get_channelbag_for_slot(action, slot)
    changed_keys = []
    for fc in bag.fcurves:
        if fc.data_path in ('pose.bones["B"].location', 'pose.bones["Bip01"].location') and fc.array_index == 0:
            value = 1.25 if fc.data_path == 'pose.bones["B"].location' else 2.5
            for i, point in enumerate(fc.keyframe_points):
                point.co[1] = 0.0 if i == 0 else value
            fc.update()
            changed_keys.append(fc.data_path)
    action.frame_end = 20
    manual_event = action.cd_meta.events.add()
    manual_event.begin, manual_event.end, manual_event.type = 0.3, 0.8, 4
    edited_sig = action_signature(action)
    stored_after_edit = clipdata.read(action)
    report(len(changed_keys) == 2
           and stored_after_edit["channels"]["scope"] == clipdata.SCOPE_IMPORT
           and stored_after_edit["channels"] == stored_before["channels"]
           and stored_after_edit["intrinsic"]["duration"] == stored_before["intrinsic"]["duration"]
           and len(stored_after_edit["events"]["items"]) == len(stored_before["events"]["items"]) + 1
           and edited_sig != pre_edit_sig,
           "manual Action edits leave import channel snapshot untouched while cd_meta exposes the new event")
    live = analysis.inspect_action(arm, action)
    live_motion = motion.measure_action(arm, action)
    report(live["scope"] == analysis.SCOPE_CURRENT
           and near(live["duration"], 20 / 30.0, 1e-5)
           and live["digest"] != digest_before_edit,
           "live inspection reflects edited range and invalidates the previous digest")
    report(live["digest"]
           and live_motion["source_snapshot"] is not None
           and live_motion["root_motion"]["travel_carriers"]["Bip01"]["armature"]
           ["net_displacement"][0] != 0.0
           and live_motion["staging_points"]["exit"]["frame"] == 20.0,
           "live motion and staging follow manual curve/range edits without touching stored snapshot")
    sig_before_report = action_signature(action)
    text = inspector.action_report_text(arm, action)
    report("Import snapshot (measured from the source clip at import" in text
           and "Current Action (live Blender F-Curve measurement" in text
           and "source clip keys" in text and "staging points" in text
           and "M6LegacyOnly" not in text,
           "inspector separates import snapshot, live edits and motion/staging sections")
    report(action_signature(action) == sig_before_report,
           "inspection/reporting does not mutate the edited Action")
    legacy_read = clipdata.read(legacy)
    report(legacy.get("cd_clipdata") is None
           and legacy_read["storage"] == "legacy_0.45.1"
           and legacy_read["classification"]["facts"]["evidence_level"] == "unknown"
           and legacy_read["events"]["items"][0]["type"] == 4
           and action_signature(legacy) == legacy_sig,
           "legacy 0.45.1 Action reads through fallback without migration or mutation")

    out = os.path.join(folder, "m6_metadata_persistence.blend")
    result = bpy.ops.wm.save_as_mainfile(filepath=out)
    report(result == {"FINISHED"} and os.path.isfile(out), "temporary M6 metadata blend saved")
    action_name, legacy_name, arm_name = action.name, legacy.name, arm.name
    saved_edited_sig = edited_sig
    saved_stored = stored_after_edit
    result = bpy.ops.wm.open_mainfile(filepath=out)
    report(result == {"FINISHED"}, "saved M6 metadata blend reopens")
    try:
        cd_animator.register()
    except (RuntimeError, ValueError):
        pass
    reopened_action = bpy.data.actions.get(action_name)
    reopened_legacy = bpy.data.actions.get(legacy_name)
    reopened_arm = bpy.data.objects.get(arm_name)
    report(reopened_action is not None and reopened_legacy is not None and reopened_arm is not None,
           "reopened file retains imported and legacy Actions and armature")
    if reopened_action is None or reopened_legacy is None or reopened_arm is None:
        return
    reopened = clipdata.read(reopened_action)
    report(reopened["storage"] == "structured"
           and reopened["schema"] == clipdata.SCHEMA
           and reopened["channels"]["scope"] == clipdata.SCOPE_IMPORT
           and reopened["channels"]["track_count"] == stored_before["channels"]["track_count"]
           and reopened["source_motion"] == source_motion_before
           and len(reopened["provenance"]["contexts"]) == 2
           and {c["context"]["package_slot"] for c in reopened["provenance"]["contexts"]}
           == {"DefaultUpperMain", "RideOnHorse"}
           and reopened["provenance"]["blends"][blend_path]["example_count"] == 1
           and len(reopened["events"]["items"]) == len(stored_after_edit["events"]["items"])
           and any(e["type"] == 4 for e in reopened["events"]["items"]),
           "structured import snapshot, source_motion, multiple contexts, blend and events survive reopen")
    report(fixtures.action_props(reopened_action) == legacy_props_before
           and action_signature(reopened_action) == saved_edited_sig,
           "manual curves/range/metadata edits and legacy cd_* props persist after reopen")
    live_reopened = analysis.inspect_action(reopened_arm, reopened_action)
    motion_reopened = motion.measure_action(reopened_arm, reopened_action)
    report(live_reopened["scope"] == analysis.SCOPE_CURRENT
           and near(live_reopened["duration"], 20 / 30.0, 1e-5)
           and motion_reopened["source_snapshot"] is not None
           and motion_reopened["staging_points"]["exit"]["frame"] == 20.0
           and "Import snapshot" in inspector.action_report_text(reopened_arm, reopened_action),
           "reopened live inspection follows manual edits while import snapshot stays labeled")
    leg_read = clipdata.read(reopened_legacy)
    report(reopened_legacy.get("cd_clipdata") is None
           and leg_read["storage"] == "legacy_0.45.1"
           and leg_read["classification"]["structure"]["label"] == "Unknown"
           and fixtures.action_props(reopened_legacy) == legacy_props
           and action_signature(reopened_legacy) == legacy_sig,
           "reopened legacy Blender file keeps 0.45.1 fallback without automatic migration")


def test_staging_points_read_only():
    print("M6 read-only entry/exit/contact staging points:")
    arm = make_armature("M6Staging", with_feet=True)
    arm.scale = (2.0, 2.0, 2.0)
    gitch = {
        "Bip01 L Foot": {
            "location": {
                0: [(0, 0.0), (15, 0.0), (22, 0.0), (30, 0.0)],
                1: [(0, 0.0), (15, 0.0), (22, 0.4), (30, 0.8)],
                2: [(0, 0.0), (15, 0.0), (22, 0.5), (30, 0.0)],
            }
        },
        "Bip01 R Foot": {
            "location": {
                0: [(0, -0.8), (8, -0.4), (15, 0.0), (30, 0.0)],
                1: [(0, 0.0), (15, 0.0), (30, 0.0)],
                2: [(0, 0.0), (8, 0.5), (15, 0.0), (30, 0.0)],
            }
        },
    }
    gait_action, _s = make_action("M6GaitStaging", arm, gitch, 30)
    moving_action, _s2 = make_action("M6MovingStaging", arm, location_channels(
        "Bip01", [(0, (0, 0, 0)), (30, (0, -6, 0))]), 30)
    count_before = len(bpy.data.actions)
    gait_sig = action_signature(gait_action)
    moving_sig = action_signature(moving_action)
    scene = bpy.context.scene
    scene.frame_set(7)
    arm.animation_data_create()
    arm.animation_data.action = moving_action
    arm.animation_data.action_slot = next(s for s in moving_action.slots if s.target_id_type == "OBJECT")
    frame_before = scene.frame_current

    moving = motion.measure_action(arm, moving_action)
    staging = moving["staging_points"]
    entry, exit_ = staging["entry"], staging["exit"]
    root_net = [exit_["root_position_armature"][i] - entry["root_position_armature"][i]
                for i in range(3)]
    world_net = [exit_["root_position_world"][i] - entry["root_position_world"][i]
                 for i in range(3)]
    report(staging["diagnostic_only"] is True
           and "no runtime anchor" in staging["note"]
           and staging["units"]["assumed_meter"] is False
           and entry["frame"] == 0.0 and exit_["frame"] == 30.0
           and near(entry["time_s"], 0.0) and near(exit_["time_s"], 1.0)
           and near(root_net[1], -6.0, 1e-3) and near(world_net[1], -12.0, 1e-3)
           and near(staging["root_travel"]["armature_net_displacement"][1], -6.0, 1e-3)
           and near(staging["root_travel"]["world_net_displacement"][1], -12.0, 1e-3),
           "entry/exit staging points derive exact armature/world root transforms and travel")
    report(near(world_net[1], -12.0, 1e-3)
           and near(staging["root_travel"]["world_net_displacement"][1], -12.0, 1e-3)
           and all(near(staging["entry"]["foot_positions_world"]["Bip01 L Foot"][i],
                        staging["entry"]["foot_positions_armature"]["Bip01 L Foot"][i] * 2.0, 1e-3)
                   for i in range(3))
           and all(near(staging["exit"]["foot_positions_world"]["Bip01 R Foot"][i],
                        staging["exit"]["foot_positions_armature"]["Bip01 R Foot"][i] * 2.0, 1e-3)
                   for i in range(3)),
           "staging points report both armature-local and object-scaled world foot positions")

    gait = motion.measure_action(arm, gait_action)
    gstaging = gait["staging_points"]
    left_contacts = gstaging["contacts"].get("Bip01 L Foot") or []
    right_contacts = gstaging["contacts"].get("Bip01 R Foot") or []
    report(left_contacts and right_contacts
           and all(set(("begin_frame", "end_frame", "begin_s", "end_s",
                        "begin_position_world", "end_position_world", "mean_position_world"))
                   <= set(interval) for interval in left_contacts + right_contacts)
           and len(left_contacts[0]["begin_position_world"]) == 3
           and len(left_contacts[0]["end_position_world"]) == 3,
           "contact intervals expose measured begin/end/mean world positions as staging points")
    first = left_contacts[0] if left_contacts else None
    if first:
        report(first["begin_frame"] <= 15.0
               and all(abs(first["begin_position_world"][i] - first["end_position_world"][i]) < 0.1
                       for i in (0, 1)),
               "stance contact points remain at a fixed world position without foot locking")
    # Multiple read-only inspection paths must not modify Actions or scene.
    for _ in range(2):
        analysis.inspect_action(arm, gait_action)
        analysis.inspect_action(arm, moving_action)
        motion.measure_action(arm, gait_action)
        motion.measure_action(arm, moving_action)
        inspector.action_report_text(arm, moving_action)
        inspector.action_report_text(arm, gait_action)
    report(action_signature(gait_action) == gait_sig
           and action_signature(moving_action) == moving_sig
           and len(bpy.data.actions) == count_before
           and scene.frame_current == frame_before,
           "entry/exit/contact staging and Inspector leave Actions, metadata, scene and Action count unchanged")
    report("staging points (derived read-only" in inspector.action_report_text(arm, moving_action)
           and "contact points:" in inspector.action_report_text(arm, gait_action),
           "Inspector exposes derived staging and contact point lines")


def test_performance_hundreds_actions():
    print("M6 performance and bounded caches with hundreds of Actions:")
    arm = make_armature("M6PerfArm")
    arm.animation_data_create()
    actions = []
    t0 = time.perf_counter()
    for i in range(300):
        action, _slot = make_action(
            f"M6Perf_{i:03d}", arm,
            {"Bip01": {"location": {1: [(0, 0.0), (10, -0.01 * (i + 1))]}}}, 10)
        actions.append(action)
    create_s = time.perf_counter() - t0
    t = time.perf_counter()
    for action in actions:
        data = clipdata.read(action)
        if data["schema"] != clipdata.SCHEMA:
            report(False, "structured read failed on performance Actions")
            return
    read_s = time.perf_counter() - t
    t = time.perf_counter()
    digests = set()
    for action in actions:
        live = analysis.inspect_action(arm, action)
        if not live["digest"]:
            report(False, "live inspect failed on performance Actions")
            return
        digests.add(live["digest"])
    inspect_s = time.perf_counter() - t
    t = time.perf_counter()
    measured = 0
    for action in actions:
        result = motion.measure_action(arm, action)
        if result["scope"] != analysis.SCOPE_CURRENT:
            report(False, "motion measure failed on performance Actions")
            return
        measured += 1
    motion_s = time.perf_counter() - t
    t = time.perf_counter()
    session = preview.PreviewSession(bpy.context, arm)
    for i in range(120):
        session.isolated(actions[i % len(actions)])
        bpy.context.scene.frame_set(5)
    session.restore()
    preview_s = time.perf_counter() - t
    t = time.perf_counter()
    reports = 0
    for action in actions[:50]:
        text = inspector.action_report_text(arm, action)
        if "Current Action" in text:
            reports += 1
    report_s = time.perf_counter() - t
    report(len(actions) == 300 and len(digests) == 300 and measured == 300 and reports == 50,
           "300 Actions are readable, inspectable, measurable and reportable without collisions")
    report(analysis.cache_info()["action_entries"] <= analysis.MAX_CACHE
           and motion.cache_info()["motion_entries"] <= motion.MAX_CACHE
           and preview.active_session(arm) is None,
           "analysis/motion caches remain bounded and preview switching leaves no session")
    total = create_s + read_s + inspect_s + motion_s + preview_s + report_s
    print(f"    timings: create={create_s:.3f}s read={read_s:.3f}s inspect={inspect_s:.3f}s "
          f"motion={motion_s:.3f}s preview120={preview_s:.3f}s reports50={report_s:.3f}s total={total:.3f}s")
    report(total < 30.0 and preview_s < 10.0 and motion_s < 10.0,
           "hundreds-of-Actions validation stays within generous interactive budgets")


def main():
    cd_animator.register()
    try:
        test_preview_pipeline()
        test_metadata_persistence_manual_edits()
        test_staging_points_read_only()
        test_performance_hundreds_actions()
    finally:
        preview.restore_all()
        analysis.clear_cache()
        try:
            cd_animator.unregister()
        except (RuntimeError, ValueError):
            pass
    print("PASS" if not FAILS else f"FAIL: {FAILS} checks")
    sys.stdout.flush()
    return FAILS


if __name__ == "__main__":
    os._exit(0 if main() == 0 else 1)
