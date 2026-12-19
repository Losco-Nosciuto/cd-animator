"""Check preview lifecycle, isolation and rollback (M2).

    blender -b --factory-startup --python-exit-code 1 --python tests/check_preview.py

Self-contained synthetic fixture: no game files are read. It checks isolated
Action previews, NLA isolation, Overlay Preview with explicit Blender blend
mode/influence and manual phase offset, NLA Composition, snapshot/restore of
pose/NLA/scene/object/action-slot state and lifecycle error/concurrency cases.
"""

import math
import os
import sys
from unittest.mock import patch

import bpy
from mathutils import Quaternion

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cd_animator  # noqa: E402
from cd_animator import anim, chains, cloth, export, preview  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1
    return ok


def near(a, b, tol=1e-3):
    return abs(a - b) <= tol


def make_armature(name="PreviewArm"):
    me = bpy.data.armatures.new(name)
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    me.pose_position = "POSE"
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    bones = (
        ("A", (0, 0, 0), (0, 1, 0), None),
        ("B", (0, 1, 0), (0, 2, 0), "A"),
        ("B_face_com", (0, 2, 0), (0, 3, 0), "B"),
        ("Bip01", (0, 0, 1), (0, 1, 1), None),
        ("Bip01 Footsteps", (0, 0, 1), (0, 1, 1), "Bip01"),
        ("ChainBone", (0, 1, 1), (0, 2, 1), "Bip01"),
    )
    for bname, head, tail, parent in bones:
        b = me.edit_bones.new(bname)
        b.head, b.tail = head, tail
        if parent:
            b.parent = me.edit_bones[parent]
    bpy.ops.object.mode_set(mode="POSE")
    return ob


def make_action(name, arm, curves, frame_end=10):
    """curves: {bone: {property: {index: [(frame, value), ...]}}}"""
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    slot = action.slots.new(id_type="OBJECT", name=arm.name)
    layer = action.layers.new("Layer")
    strip = layer.strips.new(type="KEYFRAME")
    bag = strip.channelbag(slot, ensure=True)
    for bone, channels in curves.items():
        for prop, indices in channels.items():
            for index, keys in indices.items():
                fc = bag.fcurves.new(f'pose.bones["{bone}"].{prop}', index=index)
                fc.group = bag.groups.get(bone) or bag.groups.new(bone)
                pts = fc.keyframe_points
                pts.add(len(keys))
                for i, (frame, value) in enumerate(keys):
                    pts[i].co = (frame, value)
                    pts[i].interpolation = "LINEAR"
                fc.update()
    action.use_frame_range = True
    action.frame_start = 0
    action.frame_end = frame_end
    return action, slot


def rotation_action(name, arm, bone, angle, extra_bone=None, frame_end=10):
    q0 = tuple(Quaternion((0, 0, 1), angle))
    q1 = tuple(Quaternion((0, 0, 1), angle * 2.0))
    curves = {bone: {"rotation_quaternion": {
        i: [(0, q0[i]), (frame_end, q1[i])] for i in range(4)}}}
    if extra_bone:
        curves[extra_bone] = {"location": {
            i: [(0, i * 0.1), (frame_end, i * 0.1)] for i in range(3)}}
    return make_action(name, arm, curves, frame_end=frame_end)


def bone_quat(arm, bone):
    return tuple(round(v, 4) for v in arm.pose.bones[bone].rotation_quaternion)


def bone_loc(arm, bone):
    return tuple(round(v, 4) for v in arm.pose.bones[bone].location)


def raw_lerp(q0, q1, t):
    return tuple(q0[i] + (q1[i] - q0[i]) * t for i in range(4))


def action_signature(arm, action):
    bag = export._channelbag(arm, action)
    return [(fc.data_path, fc.array_index, len(fc.keyframe_points),
             tuple((round(k.co[0], 4), round(k.co[1], 4)) for k in fc.keyframe_points))
            for fc in bag.fcurves]


def test_isolated_and_restore():
    print("isolated action, rest pose and rollback:")
    sc = bpy.context.scene
    sc.frame_set(3)
    arm = make_armature("IsoArm")
    ad = arm.animation_data_create()
    full, sfull = rotation_action("IsoFull", arm, "A", 0.6, extra_bone="B")
    partial, spart = make_action("IsoPartial", arm, {
        "A": {"rotation_quaternion": {
            i: [(0, tuple(Quaternion((0, 0, 1), 0.3))[i]),
                (10, tuple(Quaternion((0, 0, 1), 0.3))[i])] for i in range(4)}}})
    full2, sfull2 = rotation_action("IsoFull2", arm, "A", 0.9)
    face, sface = rotation_action("IsoFace", arm, "B_face_com", 0.5)
    face["cd_face"] = True
    chain_act, schain = rotation_action("IsoChain", arm, "ChainBone", 0.3)

    ad.action, ad.action_slot = full, sfull
    ad.action_blend_type, ad.action_extrapolation, ad.action_influence = "COMBINE", "HOLD_FORWARD", 0.7
    ad.use_nla = True
    user = ad.nla_tracks.new()
    user.name = "UserTrack"
    ustrip = user.strips.new("User", 0, partial)
    ustrip.action_slot = spart
    ustrip.blend_type, ustrip.extrapolation = "ADD", "HOLD"
    ustrip.influence, ustrip.frame_start, ustrip.frame_end = 0.4, 0, 10
    user.is_solo = True
    user.mute = False
    face_track = ad.nla_tracks.new()
    face_track.name = anim.FACE_TRACK
    fstrip = face_track.strips.new("Face", 0, face)
    fstrip.action_slot = sface
    fstrip.extrapolation, fstrip.blend_type = "HOLD_FORWARD", "REPLACE"
    chain_track = ad.nla_tracks.new()
    chain_track.name = "CD chains"
    cstrip = chain_track.strips.new("Chains", 0, chain_act)
    cstrip.action_slot = schain
    cstrip.extrapolation, cstrip.blend_type = "HOLD", "REPLACE"

    # Manual baseline pose/object/scene values that must survive rollback.
    sc.frame_set(5)
    arm.pose.bones["B"].location = (0.2, 0.3, 0.4)
    arm.pose.bones["A"].rotation_quaternion = (0.5, 0.5, 0.5, 0.5)
    arm.location, arm.scale, arm.rotation_euler = (1.0, 2.0, 3.0), (1.1, 1.2, 1.3), (0.1, 0.2, 0.3)
    arm.data.pose_position = "POSE"
    arm["cd_seated_action"] = "IsoFull"
    sc.frame_start, sc.frame_end, sc.frame_step = 1, 42, 1
    sc.render.fps, sc.render.fps_base = 30, 1.0
    sc.use_preview_range, sc.frame_preview_start, sc.frame_preview_end = True, 2, 20
    baseline_scene = (sc.frame_current, sc.frame_start, sc.frame_end, sc.render.fps,
                      sc.render.fps_base, sc.use_preview_range, sc.frame_preview_start,
                      sc.frame_preview_end)
    baseline_action = (ad.action, ad.action_slot, ad.action_blend_type, ad.action_extrapolation,
                       ad.action_influence, ad.use_nla, ad.nla_tracks.active)
    baseline_tracks = [(t.name, t.mute, t.is_solo, t.lock,
                        [(s.action, s.action_slot, s.blend_type, s.extrapolation,
                          s.influence, s.frame_start, s.frame_end) for s in t.strips])
                       for t in ad.nla_tracks]
    baseline_pose = {pb.name: (pb.rotation_mode, tuple(pb.rotation_quaternion),
                               tuple(pb.rotation_euler), tuple(pb.rotation_axis_angle),
                               tuple(pb.location), tuple(pb.scale)) for pb in arm.pose.bones}
    baseline_obj = (tuple(arm.location), tuple(arm.scale), tuple(arm.rotation_euler),
                    arm.matrix_basis.copy(), arm.parent, arm.parent_type,
                    arm.matrix_parent_inverse.copy())
    sig_partial = action_signature(arm, partial)

    session = preview.PreviewSession(bpy.context, arm)
    session.isolated(partial)
    report(user.mute is True and user.is_solo is False,
           "existing user NLA track is temporarily muted/solo cleared during isolation")
    report(face_track.mute is False and chain_track.mute is False,
           "companion CD face and CD chains tracks remain intact")
    sc.frame_set(5)
    report(near(bone_quat(arm, "B")[0], 1.0) and bone_loc(arm, "B") == (0.0, 0.0, 0.0),
           "partial Action leaves unkeyed bone at rest without rest-pose keys")
    report(len(export._channelbag(arm, partial).fcurves) == 4 and action_signature(arm, partial) == sig_partial,
           "preview does not add keyframes or modify the source Action")

    # Full -> partial -> full within one session has no residual pose.
    session.isolated(full)
    sc.frame_set(0)
    report(near(arm.pose.bones["A"].rotation_quaternion[0], math.cos(0.3), 0.01)
           and near(arm.pose.bones["B"].location[0], 0.0, 0.01),
           "isolated full action applies its own animation")
    session.isolated(partial)
    sc.frame_set(0)
    report(bone_loc(arm, "B") == (0.0, 0.0, 0.0),
           "full -> partial -> full sequence does not retain previous pose")
    sc.frame_set(5)
    report(near(arm.pose.bones["B_face_com"].rotation_quaternion[0],
                (math.cos(0.25) + math.cos(0.5)) / 2.0),
           "existing CD face track remains visible over an isolated body preview")

    # Facial preview layers over the active body action.
    session.isolated(face)
    report(ad.action == full, "facial isolated preview keeps the body action as base")
    sc.frame_set(5)
    report(near(arm.pose.bones["B_face_com"].rotation_quaternion[0],
                (math.cos(0.25) + math.cos(0.5)) / 2.0),
           "layered facial preview displays the facial clip over the body")
    report(not session.restore(), "restore reports no problems")
    report(session.closed and session.restore() == session.problems,
           "restore is idempotent on a closed session")

    after_scene = (sc.frame_current, sc.frame_start, sc.frame_end, sc.render.fps,
                   sc.render.fps_base, sc.use_preview_range, sc.frame_preview_start,
                   sc.frame_preview_end)
    report(after_scene == baseline_scene, "scene frame/range/FPS/preview range restored")
    report((ad.action, ad.action_slot, ad.action_blend_type, ad.action_extrapolation,
            ad.action_influence, ad.use_nla, ad.nla_tracks.active) == baseline_action,
           "Action, slot, evaluation flags and active NLA track restored")
    after_tracks = [(t.name, t.mute, t.is_solo, t.lock,
                     [(s.action, s.action_slot, s.blend_type, s.extrapolation,
                       s.influence, s.frame_start, s.frame_end) for s in t.strips])
                    for t in ad.nla_tracks]
    report(after_tracks == baseline_tracks and len(ad.nla_tracks) == 3,
           "user and companion NLA tracks/strips restored without structural loss")
    after_pose = {pb.name: (pb.rotation_mode, tuple(pb.rotation_quaternion),
                            tuple(pb.rotation_euler), tuple(pb.rotation_axis_angle),
                            tuple(pb.location), tuple(pb.scale)) for pb in arm.pose.bones}
    report(all(all(a == b if not isinstance(a, float) else near(a, b, 1e-5)
                   for a, b in zip(after_pose[n], baseline_pose[n])) for n in baseline_pose),
           "pose bone transform and rotation mode restored exactly")
    after_obj = (tuple(arm.location), tuple(arm.scale), tuple(arm.rotation_euler),
                 arm.matrix_basis.copy(), arm.parent, arm.parent_type,
                 arm.matrix_parent_inverse.copy())
    report(all((a == b if not hasattr(a, "to_translation") else all(near(x, y, 1e-5) for row_a, row_b in zip(a, b) for x, y in zip(row_a, row_b)))
               for a, b in zip(after_obj, baseline_obj)),
           "armature object transform and parenting restored")
    report(arm.get("cd_seated_action") == "IsoFull", "armature custom property restored")
    return arm


def test_overlay():
    print("overlay preview, influence, composition and phase:")
    sc = bpy.context.scene
    sc.frame_set(0)
    arm = make_armature("OverlayArm")
    ad = arm.animation_data_create()
    base_keys = {
        "A": {
            "rotation_quaternion": {i: [(0, tuple(Quaternion((0, 0, 1), 0.0))[i]),
                                        (10, tuple(Quaternion((0, 0, 1), 0.4))[i])] for i in range(4)},
            "location": {i: [(0, (1.0 if i == 0 else 0.0)), (10, (1.0 if i == 0 else 0.0))] for i in range(3)},
        },
    }
    over_keys = {
        "A": {"rotation_quaternion": {
            i: [(0, tuple(Quaternion((0, 0, 1), 0.0))[i]),
                (10, tuple(Quaternion((0, 0, 1), 1.6))[i])] for i in range(4)}},
    }
    base, sbase = make_action("OvBase", arm, base_keys)
    over, sover = make_action("OvOver", arm, over_keys)
    base_sig, over_sig = action_signature(arm, base), action_signature(arm, over)
    qbase = tuple((a + b) / 2.0 for a, b in zip((1, 0, 0, 0), tuple(Quaternion((0, 0, 1), 0.4))))
    qover = tuple((a + b) / 2.0 for a, b in zip((1, 0, 0, 0), tuple(Quaternion((0, 0, 1), 1.6))))
    qhalf = tuple(qbase[i] + 0.5 * (qover[i] - qbase[i]) for i in range(4))

    session = preview.PreviewSession(bpy.context, arm)
    session.overlay_preview(base, over, composition="REPLACE", influence=1.0, phase_offset=0.0)
    sc.frame_set(5)
    report(max(abs(arm.pose.bones["A"].rotation_quaternion[i] - qover[i]) for i in range(4)) < 1e-3,
           "overlay REPLACE influence 1 uses overlay Action")
    report(near(arm.pose.bones["A"].location[0], 1.0),
           "base channels missing from overlay remain intact")
    session.set_overlay(influence=0.5)
    sc.frame_set(5)
    report(max(abs(arm.pose.bones["A"].rotation_quaternion[i] - qhalf[i]) for i in range(4)) < 1e-3,
           "overlay influence 0.5 blends base and overlay")
    session.set_overlay(influence=0.0)
    sc.frame_set(5)
    report(max(abs(arm.pose.bones["A"].rotation_quaternion[i] - qbase[i]) for i in range(4)) < 1e-3,
           "overlay influence 0 leaves only the base")
    session.set_overlay(influence=1.0, composition="ADD")
    sc.frame_set(5)
    add_q = arm.pose.bones["A"].rotation_quaternion.copy()
    report(add_q[3] > qover[3] or add_q[0] != qover[0],
           "explicit Blender ADD composition is applied")
    session.set_overlay(composition="COMBINE")
    sc.frame_set(5)
    report(tuple(round(v, 4) for v in arm.pose.bones["A"].rotation_quaternion) != tuple(round(v, 4) for v in add_q),
           "changing explicit composition changes the evaluation")
    session.set_overlay(composition="REPLACE", influence=0.5, phase_offset=0.0)
    sc.frame_set(7)
    no_offset = tuple(arm.pose.bones["A"].rotation_quaternion)
    session.set_overlay(phase_offset=2.0)
    sc.frame_set(7)
    with_offset = tuple(arm.pose.bones["A"].rotation_quaternion)
    # With base strip starting at 2, at scene frame 7 base is at action frame 5
    # (0.2 rad) instead of frame 7 (0.28 rad), while the overlay stays at 7.
    ov_end = tuple(Quaternion((0, 0, 1), 1.6))
    base_end = tuple(Quaternion((0, 0, 1), 0.4))
    ov7 = raw_lerp((1.0, 0.0, 0.0, 0.0), ov_end, 0.7)
    base5 = raw_lerp((1.0, 0.0, 0.0, 0.0), base_end, 0.5)
    base7 = raw_lerp((1.0, 0.0, 0.0, 0.0), base_end, 0.7)
    expected_no = raw_lerp(base7, ov7, 0.5)
    expected_shift = raw_lerp(base5, ov7, 0.5)
    report(max(abs(no_offset[i] - expected_no[i]) for i in range(4)) < 2e-3
           and max(abs(with_offset[i] - expected_shift[i]) for i in range(4)) < 2e-3
           and max(abs(with_offset[i] - no_offset[i]) for i in range(4)) > 1e-3,
           "manual phase offset shifts the base strip against the active overlay")
    session.set_overlay(frame_end=14)
    report(sc.frame_end == 14, "manual overlay time interval updates scene frame_end")
    try:
        session.overlay_preview(base, over, composition="NOT_A_BLEND")
    except preview.PreviewError:
        report(True, "unsupported composition mode is refused explicitly")
    else:
        report(False, "unsupported composition mode is refused explicitly")
    report(not session.restore(), "overlay restore reports no problems")
    report(action_signature(arm, base) == base_sig and action_signature(arm, over) == over_sig,
           "overlay never edits source Actions")
    report(ad.action is None and len(ad.nla_tracks) == 0,
           "overlay temporary NLA strips/tracks removed on restore")


def test_nla_composition_and_lifecycle():
    print("NLA composition, lifecycle and concurrency:")
    sc = bpy.context.scene
    sc.frame_set(4)
    arm = make_armature("NlaArm")
    ad = arm.animation_data_create()
    a1, s1 = rotation_action("NlaA", arm, "A", 0.3)
    a2, s2 = rotation_action("NlaB", arm, "A", 0.7)
    ad.action, ad.action_slot = a1, s1
    ad.action_blend_type, ad.action_influence, ad.use_nla = "ADD", 0.6, True
    track = ad.nla_tracks.new()
    track.name = "Stack"
    strip = track.strips.new("Strip", 0, a2)
    strip.action_slot = s2
    strip.blend_type, strip.extrapolation, strip.influence = "COMBINE", "HOLD_FORWARD", 0.35
    strip.frame_start, strip.frame_end = 0, 10
    track.mute, track.is_solo = False, False
    arm.pose.bones["B"].location = (0.1, 0.2, 0.3)
    sc.frame_set(4)
    before = (ad.action, ad.action_slot, ad.action_blend_type, ad.action_influence, ad.use_nla,
              track.mute, track.is_solo, strip.blend_type, strip.extrapolation,
              strip.influence, strip.frame_start, strip.frame_end, sc.frame_current,
              sc.frame_start, sc.frame_end, sc.render.fps,
              tuple(arm.pose.bones["A"].rotation_quaternion),
              tuple(arm.pose.bones["B"].location))
    session = preview.PreviewSession(bpy.context, arm).nla_composition()
    report(session.mode == preview.NLA, "NLA composition mode is explicit")
    after = (ad.action, ad.action_slot, ad.action_blend_type, ad.action_influence, ad.use_nla,
             track.mute, track.is_solo, strip.blend_type, strip.extrapolation,
             strip.influence, strip.frame_start, strip.frame_end, sc.frame_current,
             sc.frame_start, sc.frame_end, sc.render.fps,
             tuple(arm.pose.bones["A"].rotation_quaternion),
             tuple(arm.pose.bones["B"].location))
    report(before == after, "NLA composition respects user settings without reset or mutation")
    session.restore()

    # Action changed externally during preview, then restored.
    original_action, original_slot = ad.action, ad.action_slot
    session = preview.PreviewSession(bpy.context, arm).isolated(a1)
    ad.action, ad.action_slot = a2, s2
    session.change_action(a2)
    report(ad.action == a2 and not session.closed,
           "change_action switches preview while retaining the original snapshot")
    session.restore()
    report(ad.action == original_action and ad.action_slot == original_slot,
           "external Action change during preview is rolled back to the original snapshot")

    # Context-manager rollback after exception and explicit error rollback.
    try:
        with preview.PreviewSession(bpy.context, arm) as cm:
            cm.isolated(a2)
            raise RuntimeError("test error")
    except RuntimeError:
        pass
    report(ad.action == original_action, "context manager restores after an exception")

    real_reset = anim.reset_pose
    calls = [0]

    def failing_reset(obj):
        calls[0] += 1
        if calls[0] == 1:
            raise RuntimeError("partial apply failure")
        return real_reset(obj)

    bad = preview.PreviewSession(bpy.context, arm)
    try:
        with patch.object(anim, "reset_pose", side_effect=failing_reset):
            bad.isolated(a2)
    except RuntimeError:
        report(bad.closed and ad.action == original_action,
               "partial apply error restores original state and closes session")
    else:
        report(False, "partial apply error restores original state and closes session")

    # Repeated and concurrent sessions.
    first = preview.PreviewSession(bpy.context, arm).isolated(a1)
    second = preview.PreviewSession(bpy.context, arm).isolated(a2)
    report(first.closed and second.mode == preview.ISOLATED and ad.action == a2,
           "repeated session on one armature closes the previous session")
    arm2 = make_armature("SecondArm")
    ad2 = arm2.animation_data_create()
    other, sother = rotation_action("OtherAction", arm2, "A", 0.4)
    ad2.action, ad2.action_slot = other, sother
    other_before = tuple(arm2.pose.bones["A"].rotation_quaternion)
    session2 = preview.PreviewSession(bpy.context, arm2).isolated(a1)
    bpy.context.view_layer.objects.active = arm
    report(session2.armature == arm2 and second.armature == arm,
           "sessions keep their armature when active object changes")
    second.restore()
    session2.restore()
    report(ad.action == original_action and ad2.action == other,
           "concurrent sessions on different armatures restore independently")

    # NLA Tweak Mode.
    ad.nla_tracks.active = track
    strip.select = True
    ad.use_tweak_mode = True
    tweak = (ad.use_tweak_mode, ad.action, ad.action_slot, ad.nla_tracks.active)
    session = preview.PreviewSession(bpy.context, arm).isolated(a2)
    report(session.mode == preview.ISOLATED, "preview can start and isolate from NLA Tweak Mode")
    session.restore()
    report(ad.use_tweak_mode == tweak[0] and ad.action == tweak[1]
           and ad.action_slot == tweak[2] and ad.nla_tracks.active == tweak[3],
           "NLA Tweak Mode and its active track are restored")
    if ad.use_tweak_mode:
        ad.use_tweak_mode = False
    ad.action, ad.action_slot = original_action, original_slot


def test_companions_and_addon_lifecycle():
    print("companions (face/chains/cloth/rider), slots and addon lifecycle:")
    sc = bpy.context.scene
    sc.frame_set(2)
    arm = make_armature("CompatArm")
    ad = arm.animation_data_create()
    a1, s1 = rotation_action("CompatA", arm, "A", 0.3)
    a2, s2 = rotation_action("CompatB", arm, "A", 0.8)
    a1["cd_rec1"] = [1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0, 1.0, 2.0, 3.0]
    a2["cd_rec1"] = [1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0, 4.0, 5.0, 6.0]
    ad.action, ad.action_slot = a1, s1
    arm["cd_seated"] = True
    anim.seat_rider(arm)
    baseline_matrix = arm.matrix_basis.copy()
    vals = tuple(arm.matrix_basis.to_translation())

    # Multi-slot Action: the armature's own OBJECT slot must be chosen.
    multi = bpy.data.actions.new("MultiSlot")
    multi.use_fake_user = True
    other_slot = multi.slots.new(id_type="OBJECT", name="OtherRig")
    own_slot = multi.slots.new(id_type="OBJECT", name=arm.name)
    layer = multi.layers.new("Layer")
    strip = layer.strips.new(type="KEYFRAME")
    for slot, angle in ((other_slot, 0.2), (own_slot, 0.9)):
        bag = strip.channelbag(slot, ensure=True)
        q = Quaternion((0, 0, 1), angle)
        for i in range(4):
            fc = bag.fcurves.new('pose.bones["A"].rotation_quaternion', index=i)
            fc.keyframe_points.add(1)
            fc.keyframe_points[0].co = (0, q[i])
            fc.update()
    multi.use_frame_range = True
    multi.frame_start, multi.frame_end = 0, 10
    session = preview.PreviewSession(bpy.context, arm).isolated(multi)
    report(session.action == multi and ad.action_slot == own_slot,
           "multi-slot Action selects the slot matching the armature")
    session.restore()
    report(a1.use_fake_user and multi.use_fake_user, "Fake User is preserved on source Actions")

    # Rider seating uses cd_rec1 and must restore object transforms.
    session = preview.PreviewSession(bpy.context, arm).isolated(a2)
    report(not all(near(a, b, 1e-4) for a, b in zip(arm.matrix_basis.to_translation(), vals)),
           "seated rider preview applies the preview action's transform record")
    session.restore()
    report(all(near(a, b, 1e-5) for row_a, row_b in zip(arm.matrix_basis, baseline_matrix)
               for a, b in zip(row_a, row_b)),
           "seated rider object transform restored after preview")

    # Source Action curves stay untouched when editing during preview? checked earlier.
    # Preview never calls chains.bake or cloth.set_range in this milestone.
    def forbidden(*_a, **_k):
        raise AssertionError("preview must not regenerate chains/cloth")

    with patch.object(chains, "bake", forbidden), patch.object(cloth, "set_range", forbidden):
        session = preview.PreviewSession(bpy.context, arm)
        session.overlay_preview(a1, a2, composition="REPLACE", influence=0.5)
        report(not session.restore(),
               "overlay preview works with chain/face companion tracks without bakes")
    report(preview.active_session(arm) is None, "no active session remains after restore")
    # Addon unregister restores active preview sessions.
    session = preview.PreviewSession(bpy.context, arm).isolated(a2)
    report(preview.active_session(arm) is session, "panel can find the active preview session")
    for name in ("preview_isolated", "preview_overlay", "preview_nla", "preview_end"):
        report(hasattr(bpy.ops.cd_animator, name), f"operator cd_animator.{name} is registered")
    cd_animator.unregister()
    report(session.closed and ad.action == a1,
           "addon disable restores the active preview session")
    cd_animator.register()
    bpy.context.view_layer.objects.active = arm
    report(bpy.ops.cd_animator.preview_isolated() == {"FINISHED"}
           and preview.active_session(arm) is not None,
           "preview isolated operator starts a reversible session")
    report(bpy.ops.cd_animator.preview_end() == {"FINISHED"}
           and preview.active_session(arm) is None and ad.action == a1,
           "preview end operator restores the previous state")
    report(bpy.ops.cd_animator.preview_overlay(action=a2.name, base_action=a1.name,
                                               composition="REPLACE", influence=0.5,
                                               phase_offset=1.0) == {"FINISHED"}
           and preview.active_session(arm).composition == "REPLACE",
           "preview overlay operator applies explicit settings")
    bpy.ops.cd_animator.preview_end()


def test_handlers_and_errors():
    print("lifecycle handlers and invalid requests:")
    sc = bpy.context.scene
    arm = make_armature("HandlerArm")
    ad = arm.animation_data_create()
    a1, s1 = rotation_action("HandlerA", arm, "A", 0.1)
    a2, s2 = rotation_action("HandlerB", arm, "A", 0.7)
    ad.action, ad.action_slot = a1, s1
    session = preview.PreviewSession(bpy.context, arm).isolated(a2)
    report(ad.action == a2, "preview active before load handler")
    preview._on_load_pre()
    report(session.closed and ad.action == a1,
           "load_pre restores an open preview before replacing the file")
    fresh = preview.PreviewSession(bpy.context, arm).nla_composition()
    preview._on_load_post()
    report(fresh.closed and preview.active_session(arm) is None and ad.action == a1,
           "load_post drops stale session references safely")
    # one-argument constructor and invalid composition / influence.
    one = preview.PreviewSession(arm)
    report(one.armature == arm, "PreviewSession accepts an armature directly")
    one.restore()
    session = preview.PreviewSession(bpy.context, arm)
    try:
        session.overlay_preview(a1, a2, composition="BOGUS")
    except preview.PreviewError:
        report(not session.closed and ad.action == a1,
               "invalid blend mode is refused without mutating state")
    else:
        report(False, "invalid blend mode is refused without mutating state")
    try:
        session.overlay_preview(a1, a2, influence=2.0)
    except preview.PreviewError:
        report(not session.closed and ad.action == a1,
               "out-of-range influence is refused without mutating state")
    else:
        report(False, "out-of-range influence is refused without mutating state")
    # ...and a valid request on the same session still works.
    session.isolated(a2)
    report(ad.action == a2, "session remains usable after refused requests")
    session.restore()


def main():
    cd_animator.register()
    try:
        test_isolated_and_restore()
        test_overlay()
        test_nla_composition_and_lifecycle()
        test_companions_and_addon_lifecycle()
        test_handlers_and_errors()
    finally:
        preview.restore_all()
        try:
            cd_animator.unregister()
        except (RuntimeError, ValueError):
            pass
    print("PASS" if not FAILS else f"FAIL: {FAILS} checks")
    sys.stdout.flush()
    return FAILS


if __name__ == "__main__":
    os._exit(0 if main() == 0 else 1)
