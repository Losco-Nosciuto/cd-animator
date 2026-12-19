"""Check M5 motion, events, contact/gait and blend-parameter diagnostics.

    blender -b --factory-startup --python-exit-code 1 --python tests/check_motion.py

Self-contained synthetic armature/actions in TMPDIR. No game files are read.
Verifies separate source/armature/world spaces, scale handling, root vs
skeletal motion, displacement/yaw/velocity/loop seam, raw event/phase
inspection with unknown semantics, heuristic contact/gait analysis, blend
parameter comparisons, evidence separation and non-mutating live measurement.
"""

import math
import os
import sys
import tempfile
from pathlib import Path

import bpy
from mathutils import Quaternion

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import cd_animator  # noqa: E402
from cd_animator import analysis, anim, clipdata, inspector, meta, motion  # noqa: E402
from cd_animator.formats import metabin_codec, paa_codec  # noqa: E402
from cd_animator.formats.paa_codec import BoneTrack, PosKey, RotKey  # noqa: E402
import check_clipdata as fixtures  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


def near(a, b, tol=1e-3):
    return a is not None and abs(a - b) <= tol


def make_armature(name="MotionArm"):
    scene = bpy.context.scene
    arm_data = bpy.data.armatures.new(name)
    arm = bpy.data.objects.new(name, arm_data)
    scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    bones = (
        ("Bip01", (0, 0, 0), (0, 1, 0), None),
        ("Bip01 Pelvis", (0, 0.2, 0), (0, 1.2, 0), "Bip01"),
        ("Bip01 Head", (0, 1.2, 0), (0, 1.7, 0), "Bip01 Pelvis"),
        ("B_MoveControl_01", (0, 0, 0), (0, 0.5, 0), None),
        ("Bip01 L Foot", (0.2, 0, 0), (0.2, 0.5, 0), "Bip01"),
        ("Bip01 R Foot", (-0.2, 0, 0), (-0.2, 0.5, 0), "Bip01"),
        ("Bip01 L Toe0", (0.2, 0, 0), (0.2, 0.3, 0), "Bip01 L Foot"),
        ("Bip01 R Toe0", (-0.2, 0, 0), (-0.2, 0.3, 0), "Bip01 R Foot"),
    )
    for bname, head, tail, parent in bones:
        eb = arm_data.edit_bones.new(bname)
        eb.head, eb.tail = head, tail
        if parent:
            eb.parent = arm_data.edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    arm["cd_game_path"] = "character/model/test/test_rig"
    return arm


def make_action(name, arm, channels, frame_end=30):
    """channels: {bone: {prop: {index: [(frame, value), ...]}}}"""
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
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


def qkeys(axis, angles_deg):
    out = []
    for frame, deg in angles_deg:
        q = Quaternion(axis, math.radians(deg))
        out.append((frame, (q.w, q.x, q.y, q.z)))
    return out


def translation_quat_channels(bone, frames_values, axis=(0, 0, 1)):
    quats = [(f, math.degrees(a)) for f, a in frames_values]
    return {
        bone: {
            "location": {i: [(frame, value[i]) for frame, value in frames_values] for i in range(3)},
            "rotation_quaternion": {i: qkeys(axis, quats)[j] for i in range(4) for j in [0]},
        }
    }


def build_linear_channels(bone, loc_keys, rot_keys, axis=(0, 0, 1)):
    """loc_keys [(frame, (x,y,z))], rot_keys [(frame, deg)]."""
    channels = {bone: {"location": {i: [(f, value[i]) for f, value in loc_keys] for i in range(3)}}}
    if rot_keys:
        qs = qkeys(axis, rot_keys)
        channels[bone]["rotation_quaternion"] = {
            i: [(frame, q[i]) for frame, q in qs] for i in range(4)
        }
    return channels


def add_cd_meta(action, events, phases):
    m = action.cd_meta
    m.events.clear()
    m.phases.clear()
    for begin, end, typ in events:
        e = m.events.add()
        e.begin, e.end, e.type = begin, end, typ
    for t0, t1, a, b, x, y, z in phases:
        p = m.phases.add()
        p.t0, p.t1, p.a, p.b, p.x, p.y, p.z = t0, t1, a, b, x, y, z
    m.loaded = True


def add_blend_provenance(action, clip_path, params, dims):
    blend_path = "character/binary/motionblending/test/locomotion.motionblending"
    dims_json = [{"name": name, "enable_parameter_calculation": True} for name in dims]
    summary = {
        "path": blend_path,
        "dimensions": dims_json,
        "parameter_min_max": [0.0, 1.0] * len(dims),
        "example_count": 1,
    }
    ctx = {
        "clip_path": clip_path,
        "context": {
            "kind": "character_record",
            "character": {"source": "Base", "key": 1, "name": "Synthetic"},
            "package": "TestPackage", "package_slot": "DefaultUpperMain",
            "root_chart": "actionchart/bin__/upperaction/test.paac",
            "skeleton": "character/model/test/test_rig.pab",
        },
        "references": {
            "direct_nodes": [{"chart": "test", "node": 0, "action_key": 1}],
            "included_nodes": [],
            "blends": [{
                "blend": blend_path, "slot": 0, "example_indices": [0],
                "examples": [{"index": 0, "parameters": list(params),
                              "probability": [1.0]}],
                "via": [],
            }],
        },
        "compatibility": {"skeleton": "character/model/test/test_rig.pab", "status": "compatible"},
    }
    clipdata.merge_provenance(action, [ctx], {blend_path: summary})


def test_spaces_root_skeletal_loop():
    print("units/spaces, root vs skeletal motion, orientation/velocity and loop seam:")
    arm = make_armature("SpaceArm")
    arm.scale = (2.0, 2.0, 2.0)
    channels = {}
    channels.update(build_linear_channels("Bip01", [(0, (0, 0, 0)), (30, (0, -6, 0))],
                                          [(0, 0), (30, 90)]))
    channels.update(build_linear_channels("B_MoveControl_01",
                                          [(0, (0, 0, 0)), (30, (-0.5, -3, 0))], None))
    channels.update(build_linear_channels("Bip01 Pelvis",
                                          [(0, (0, 0.2, 0)), (30, (0, 0.7, 0))], None))
    action, slot = make_action("MotionBasic", arm, channels, 30)
    add_cd_meta(action, [(0.0, 0.2, 0), (1.0, 1.5, 2), (0.5, 0.5, 9)],
                [(0.0, 0.25, 0, 0, 0.1, -0.2, 0.3), (0.25, 0.5, 1, 1, 0.2, -0.1, 0.4),
                 (0.5, 0.75, 0, 2, 0.3, 0.0, 0.5), (0.75, 1.0, 0, 3, 0.4, 0.1, 0.6)])
    add_blend_provenance(action, "test/motion", [0.5, 3.0, 1.5707963],
                         ["MovingSpeedRightInLocal", "MovingSpeedForwardInLocal", "TurningSpeed"])
    # Capture scene/action/pose to ensure no mutation by measurement.
    ad = arm.animation_data_create()
    ad.action, ad.action_slot = action, slot
    bpy.context.scene.frame_set(7)
    before_pose = {pb.name: (tuple(pb.location), tuple(pb.rotation_quaternion))
                   for pb in arm.pose.bones}
    before_scene = (bpy.context.scene.frame_current, ad.action, ad.action_slot)

    res = motion.measure_action(arm, action)
    report(res["scope"] == "current_action"
           and res["measurement"] == "pose_sampled_from_current_action_curves"
           and near(res["duration"], 1.0) and res["sample_count"] == 31,
           "measurement reports current-action scope, duration and samples")
    report(bpy.context.scene.frame_current == before_scene[0]
           and ad.action == before_scene[1] and ad.action_slot == before_scene[2]
           and all((tuple(pb.location), tuple(pb.rotation_quaternion)) == before_pose[pb.name]
                   for pb in arm.pose.bones),
           "measurement does not mutate scene frame, active Action/slot or pose")
    units = res["units"]
    report(units["meter_assumption"] is False
           and all(units[key]["assumed_meter"] is False
                   for key in ("source_clip_units", "pose_basis_curve_values",
                               "armature_local", "blender_world"))
           and units["blender_world"]["object_scale_applied"] is True
           and units["armature_local"]["object_scale_applied"] is False
           and all(near(v, 2.0) for v in units["object_scale"]),
           "source/pose-basis/armature/world spaces and object scale are distinct, no metre assumption")
    carriers = res["root_motion"]["travel_carriers"]
    mc = carriers["B_MoveControl_01"]
    bip = carriers["Bip01"]
    report(res["root_motion"]["selected_carrier"] == "B_MoveControl_01"
           and near(mc["armature"]["net_displacement_length"], math.hypot(3.0, 0.5), 1e-3)
           and near(mc["world"]["net_displacement_length"],
                    math.hypot(3.0, 0.5) * 2.0, 1e-3),
           "root carrier is measured separately in armature-local and scaled Blender world")
    report(near(mc["source_curve_metrics"]["net_displacement_length"],
                math.hypot(3.0, 0.5), 1e-3)
           and mc["source_curve_metrics"]["coordinate_space"]
           == "imported_source_keys_in_blender_pose_basis",
           "root pose-basis curve values are shown separately from evaluated/world motion")
    report(near(bip["armature"]["net_displacement_length"], 6.0, 1e-3)
           and near(bip["world"]["net_displacement_length"], 12.0, 1e-3)
           and near(bip["armature"]["orientation"]["effective_yaw_deg"], 90.0, 1.0)
           and near(bip["armature"]["orientation"]["net_rotation_deg"], 90.0, 1.0)
           and near(bip["armature"]["orientation"]["accumulated_3d_rotation_deg"], 90.0, 1.0)
           and near(bip["armature"]["speed"]["mean"], 6.0, 1e-3)
           and near(bip["armature"]["speed"]["max"], 6.0, 1e-3),
           "root net displacement, path speed, effective yaw and full 3D rotation are measured")
    skel = res["skeletal_motion"]
    report(skel["reference_bone"] == "Bip01 Pelvis"
           and near(skel["reference_armature"]["net_displacement_length"],
                    math.hypot(0.9, 6.4), 1e-2)
           and skel["pelvis_relative_to_root"] is not None
           and near(skel["pelvis_relative_to_root"]["net_displacement_length"], 0.5, 1e-3),
           "skeletal reference and pelvis-to-root articulation are separated from root travel")
    loop = res["loop_continuity"]
    report(loop["seam_status"] == "open_seam"
           and not loop["closed_within_tolerance"]
           and loop["max_bone_position_gap_armature"] > 6.0
           and near(loop["travel_carrier_net_displacement_armature"][1], -3.0, 1e-3),
           "open travel seam is reported explicitly instead of inferred from name")
    # Closed loop action.
    closed_channels = build_linear_channels("Bip01", [(0, (0, 0, 0)), (15, (0, -1, 0)), (30, (0, 0, 0))],
                                            [(0, 0), (15, 30), (30, 0)])
    closed, cslot = make_action("MotionClosed", arm, closed_channels, 30)
    cres = motion.measure_action(arm, closed)
    report(cres["loop_continuity"]["seam_status"] == "closed_within_tolerance"
           and cres["loop_continuity"]["closed_within_tolerance"]
           and cres["loop_continuity"]["max_bone_position_gap_armature"] < 1e-4
           and cres["loop_continuity"]["max_bone_rotation_gap_deg"] < 0.1,
           "returning clip seam closes within declared tolerances")

    events = res["events"]
    report(events["loaded"] and events["event_count"] == 3
           and events["events_beyond_duration"] == 1
           and events["unknown_type_event_count"] == 1
           and events["phase_count"] == 4
           and events["phase_b_complete_0_3"]
           and events["phase_a_values"] == {"0": 3, "1": 1}
           and events["raw_events"][0]["semantic_status"] == "unknown"
           and events["raw_events"][1]["ends_after_duration"]
           and events["raw_events"][1]["semantic_status"] == "legacy_label_unverified"
           and events["raw_events"][2]["semantic_status"] == "unknown_type_out_of_0_7_range"
           and all(p["b_semantics"].startswith("candidate") for p in events["raw_phases"]),
           "raw events/phases expose timing, unknown semantics and beyond-duration flags")
    blend = res["blend_parameters"]
    obs = blend["observations"]
    report(len(obs) == 1 and obs[0]["dimensions"] ==
           ["MovingSpeedRightInLocal", "MovingSpeedForwardInLocal", "TurningSpeed"]
           and obs[0]["named_parameters"] == {"right": 0.5, "forward": 3.0, "turning": 1.5707963},
           "declared Right/Forward/TurningSpeed dimensions and values are retained")
    comp = obs[0]["comparisons"]
    report(near(comp["forward"]["vs_mean_path_speed"]["feature"],
                math.hypot(3.0, 0.5), 1e-3)
           and comp["forward"]["vs_mean_path_speed"]["sign_agreement"] is True
           and near(comp["right"]["vs_right_speed_initial"]["feature"], 0.5, 1e-3)
           and comp["right"]["vs_right_speed_initial"]["sign_agreement"] is True
           and near(comp["turning"]["vs_yaw_rate_rad_s"]["feature"], math.pi / 2.0, 1e-2)
           and comp["turning"]["vs_yaw_rate_rad_s"]["sign_agreement"] is True,
           "Right/Forward/TurningSpeed comparisons use measured kinematics and report sign agreement")
    report(blend["evidence"]["hypotheses"]
           and any("not verified in game runtime" in (h.get("statement", "") + h.get("basis", ""))
                   for h in blend["evidence"]["hypotheses"])
           and any("runtime" in item for item in blend["evidence"]["undecoded"]),
           "blend relation is marked deduced/hypothetical, not runtime proof")

    text = inspector.action_report_text(arm, action)
    report("Motion, events, contact/gait and blend diagnostics" in text
           and "source clip keys" in text and "Blender world" in text
           and "object scale" in text and "root motion:" in text
           and "loop continuity:" in text and "Events/Phases" in text
           and "blend parameters" in text and "measured evidence/hypotheses/undecoded" in text,
           "inspector report includes M5 motion, events, loop and blend sections")
    # Cache invalidation on object scale and manual action edit.
    arm.scale = (3.0, 3.0, 3.0)
    scaled = motion.measure_action(arm, action)
    report(scaled["digest"] == res["digest"] and scaled["object_digest"] != res["object_digest"]
           and near(scaled["root_motion"]["travel_carriers"]["Bip01"]["world"]
                    ["net_displacement_length"], 18.0, 1e-3),
           "object scale change invalidates measurement cache and updates world metrics")
    arm.scale = (2.0, 2.0, 2.0)
    from bpy_extras import anim_utils
    bag = anim_utils.action_get_channelbag_for_slot(action, slot)
    for fc in bag.fcurves:
        if fc.data_path == 'pose.bones["B_MoveControl_01"].location' and fc.array_index == 1:
            for p in fc.keyframe_points:
                p.co[1] = 0.0
            fc.update()
    edited = motion.measure_action(arm, action)
    report(edited["digest"] != res["digest"]
           and abs(edited["root_motion"]["travel_carriers"]["B_MoveControl_01"]
                   ["armature"]["net_displacement"][1]) < 1e-4,
           "manual F-Curve edit invalidates cache and updates measured motion")
    return arm


def test_contacts_gait_and_event_alignment():
    print("limb/ground-contact heuristic and gait/event synchronization:")
    arm = make_armature("GaitArm")
    channels = {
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
    action, slot = make_action("GaitAction", arm, channels, 30)
    # Left stance 0..15, swing 15..30; right swing 0..15, stance 15..30.
    add_cd_meta(action, [
        (0.05, 0.35, 4),     # left planted during left stance -> consistent
        (0.55, 0.95, 2),     # left swing -> consistent
        (0.10, 0.40, 5),     # right planted legacy label during right swing -> contradiction
        (0.60, 0.90, 3),     # right swing during right stance -> contradiction
        (0.0, 0.2, 0),       # unknown semantics
        (0.0, 0.2, 1),       # unknown semantics
        (0.8, 1.5, 4),       # beyond duration
    ], [(0.0, 0.5, 0, 0, 0.0, 0.0, 0.0), (0.5, 1.0, 0, 1, 0.1, -0.1, 0.2)])
    add_blend_provenance(action, "test/gait", [0.0, 0.0, 0.0],
                         ["MovingSpeedRightInLocal", "MovingSpeedForwardInLocal", "TurningSpeed"])
    res = motion.measure_action(arm, action)
    contacts = res["contacts"]
    feet = contacts["feet"]
    report(set(feet) >= {"Bip01 L Foot", "Bip01 R Foot", "Bip01 L Toe0", "Bip01 R Toe0"}
           and feet["Bip01 L Foot"]["contact_interval_count"] >= 1
           and feet["Bip01 R Foot"]["contact_interval_count"] >= 1
           and 0.2 <= feet["Bip01 L Foot"]["duty_factor"] <= 0.8
           and 0.2 <= feet["Bip01 R Foot"]["duty_factor"] <= 0.8
           and feet["Bip01 L Foot"]["speed_threshold_effective"] >= contacts["thresholds"]
           ["speed_threshold_world_units_per_s"],
           "contact intervals/duty are measured with explicit heuristic thresholds")
    lr = contacts["left_right"]
    report(lr is not None and lr["left_bone"] == "Bip01 L Foot"
           and lr["right_bone"] == "Bip01 R Foot"
           and lr["alternation_ratio"] > 0.3
           and "best_lag_frames" in lr and "contact_correlation_at_zero" in lr,
           "gait left/right synchronization and alternation are measured without foot locking")
    alignment = contacts["event_alignment"]
    checks = [(e["type"], e["legacy_label_check"]) for e in alignment["items"]]
    report(alignment["contradictions"] >= 2 and alignment["consistent"] >= 1
           and alignment["unknown_semantics"] >= 2
           and any(t == 0 and c == "semantics_unknown" for t, c in checks)
           and any(t == 1 and c == "semantics_unknown" for t, c in checks)
           and any(t == 4 and e["beyond_duration"] for t, e in
                   [(item["type"], item) for item in alignment["items"]])
           and any(str(c).startswith("consistent_") for _t, c in checks)
           and any(str(c).startswith("contradicts_") for _t, c in checks),
           "event windows are compared with measured foot speed/height and flag legacy contradictions")
    report(all(item["measured"] is None or "relative_speed_class" in item["measured"]
               for item in alignment["items"])
           and res["events"]["events_beyond_duration"] == 1
           and res["events"]["degenerate_event_count"] == 0
           and all(p["a_semantics"] == "unknown" for p in res["events"]["raw_phases"]),
           "contact/event diagnostics preserve unknown semantics and beyond-duration information")
    report(any("heuristic contact intervals" in h["statement"]
               for h in res["evidence"]["hypotheses"])
           and any("ground plane" in item for item in res["evidence"]["undecoded"]),
           "contact heuristics are labeled as deductions, not game ground truth")


def test_source_measurement_and_cache():
    print("raw source units, clipdata snapshot and on-demand source analysis:")
    folder = tempfile.mkdtemp(prefix="cd_motion_", dir=os.environ.get("TMPDIR"))
    clip_path, data = fixtures.write_fixture(folder)
    header, td = paa_codec.decode_file(data)
    raw = motion.source_motion_summary(td, header)
    report(raw["units"]["assumed_meter"] is False
           and raw["units"]["space"] == "source_clip_local_key_values"
           and raw["root_channels"]["Bip01"]["present"]
           and near(raw["root_channels"]["Bip01"]["metrics"]["net_displacement_length"], 1.0, 1e-4)
           and raw["root_channels"]["B_MoveControl_01"]["present"] is False
           and raw["loop_seam_raw"]["keyed_tracks"] >= 3,
           "raw source key measurement reports source units and seam without metre conversion")
    # Add a raw B_MoveControl_01 track to a synthetic TD check.
    td_move = paa_codec.decode_file(data)[1]
    from types import SimpleNamespace
    move_track = BoneTrack("B_MoveControl_01", paa_codec.bone_hash("B_MoveControl_01"),
                           [], [PosKey(0, 0, 0, 0), PosKey(30, 2, 0, 0)], 2, [])
    td_move.bones.append(move_track)
    raw2 = motion.source_motion_summary(td_move, header)
    report(raw2["root_channels"]["B_MoveControl_01"]["present"]
           and near(raw2["root_channels"]["B_MoveControl_01"]["metrics"]["path_length"],
                    2.0, 1e-4)
           and abs(raw2["root_channels"]["B_MoveControl_01"]["metrics"]["speed"]["mean"] - 2.0) < 1e-3,
           "source root carrier metrics use raw source key units and source duration")
    arm = fixtures.make_armature()
    action, _unknown = anim.import_clip(bpy.context, arm, str(clip_path), layer=False, activate=False)
    stored = clipdata.read(action)
    report(stored["source_motion"] is not None
           and stored["source_motion"]["units"]["assumed_meter"] is False
           and "root_channels" in stored["source_motion"]
           and len(action["cd_clipdata"]) < 20000,
           "import stores compact raw-source motion snapshot separately from live analysis")
    action_res = motion.measure_action(arm, action)
    report(action_res["source_snapshot"] is not None
           and action_res["source_snapshot"]["measurement"] == "decoded_source_keys"
           and action_res["units"]["source_clip_units"]["raw_snapshot_available"] is True,
           "Action measurement keeps source snapshot distinct from live armature/world values")
    # On-demand source clip analysis includes raw source motion.
    from types import SimpleNamespace as NS
    from cd_animator.formats import paz
    path = "character/motion/test/add_test_clip.paa"
    entry = paz.Entry(path, str(clip_path), 0, len(data), len(data), 0)
    idx = NS(by_path={path: entry}, stamp=(1.0, 2.0), folder=folder)
    analysis.clear_cache()
    info = analysis.inspect_clip(idx, "test/add_test_clip", skeleton=None)
    report(info["motion"]["scope"] == analysis.SCOPE_SOURCE_ON_DEMAND
           and info["motion"]["units"]["assumed_meter"] is False
           and info["motion"]["root_channels"]["Bip01"]["present"]
           and "source raw space:" in "\n".join(inspector.source_motion_lines(info["motion"])),
           "on-demand source analysis includes source-unit motion summary for detail panel")
    analysis.clear_cache()


def main():
    cd_animator.register()
    try:
        test_spaces_root_skeletal_loop()
        test_contacts_gait_and_event_alignment()
        test_source_measurement_and_cache()
    finally:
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
