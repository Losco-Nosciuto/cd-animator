"""Check Save / Save As, reopen and undo/redo handling during preview.

    blender -b --factory-startup --python-exit-code 1 --python tests/check_preview_save.py

The fixture is synthetic and written only to a temporary folder under
TMPDIR. It checks that saving while preview sessions are active writes the
pre-preview state (no temporary NLA tracks, pose or scene changes), that the
live preview continues after save, that reopening the file is clean, and that
undo/redo handlers leave no stale sessions or transient state.
"""

import os
import sys
import tempfile

import bpy
from mathutils import Quaternion

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cd_animator  # noqa: E402
from cd_animator import preview  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


def near(a, b, tol=1e-5):
    return abs(a - b) <= tol


def scene_signature(scene):
    return (scene.frame_current, scene.frame_start, scene.frame_end,
            scene.render.fps, scene.render.fps_base,
            scene.use_preview_range, scene.frame_preview_start,
            scene.frame_preview_end, scene.frame_step)


def make_armature(scene, name):
    me = bpy.data.armatures.new(name)
    ob = bpy.data.objects.new(name, me)
    scene.collection.objects.link(ob)
    me.pose_position = "POSE"
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    a = me.edit_bones.new("A")
    a.head, a.tail = (0, 0, 0), (0, 1, 0)
    b = me.edit_bones.new("B")
    b.head, b.tail = (0, 1, 0), (0, 2, 0)
    b.parent = a
    bpy.ops.object.mode_set(mode="POSE")
    return ob


def make_action(name, arm, angle):
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    slot = action.slots.new(id_type="OBJECT", name=arm.name)
    layer = action.layers.new("Layer")
    strip = layer.strips.new(type="KEYFRAME")
    bag = strip.channelbag(slot, ensure=True)
    q = Quaternion((0, 0, 1), angle)
    for i in range(4):
        fc = bag.fcurves.new('pose.bones["A"].rotation_quaternion', index=i)
        fc.keyframe_points.add(2)
        fc.keyframe_points[0].co = (0, q[i])
        fc.keyframe_points[1].co = (10, q[i])
        fc.update()
    action.use_frame_range = True
    action.frame_start, action.frame_end = 0, 10
    return action, slot


def action_name(action):
    return action.name if action is not None else None


def slot_id(slot):
    return slot.identifier if slot is not None else None


def track_signature(anim_data):
    return [(t.name, t.mute, t.is_solo, t.lock,
             [(action_name(s.action), slot_id(s.action_slot), s.blend_type,
               s.extrapolation, s.influence, s.frame_start, s.frame_end)
              for s in t.strips])
            for t in anim_data.nla_tracks]


def build_fixture():
    scene = bpy.context.scene
    scene.frame_set(3)
    arm1 = make_armature(scene, "SaveArm1")
    ad1 = arm1.animation_data_create()
    a1, sa1 = make_action("SaveA1", arm1, 0.2)
    b1, sb1 = make_action("SaveB1", arm1, 0.8)
    ad1.action, ad1.action_slot = a1, sa1
    ad1.use_nla = True
    t1 = ad1.nla_tracks.new()
    t1.name = "UserSave1"
    s1 = t1.strips.new("u1", 0, a1)
    s1.action_slot = sa1
    s1.influence = 0.3
    s1.blend_type, s1.extrapolation = "COMBINE", "HOLD_FORWARD"
    s1.frame_start, s1.frame_end = 0, 10
    arm1.location = (1.0, 2.0, 3.0)
    arm1.scale = (1.0, 1.0, 1.0)
    arm1.pose.bones["B"].location = (0.1, 0.2, 0.3)
    arm1["cd_seated_action"] = "SaveA1"

    arm2 = make_armature(scene, "SaveArm2")
    ad2 = arm2.animation_data_create()
    a2, sa2 = make_action("SaveA2", arm2, 0.3)
    b2, sb2 = make_action("SaveB2", arm2, 0.7)
    ad2.action, ad2.action_slot = a2, sa2
    ad2.use_nla = True
    t2 = ad2.nla_tracks.new()
    t2.name = "UserSave2"
    s2 = t2.strips.new("u2", 0, a2)
    s2.action_slot = sa2
    s2.influence = 0.4
    s2.blend_type, s2.extrapolation = "ADD", "HOLD"
    s2.frame_start, s2.frame_end = 0, 10

    scene.frame_start, scene.frame_end, scene.frame_step = 2, 33, 1
    scene.render.fps, scene.render.fps_base = 30, 1.0
    scene.use_preview_range = True
    scene.frame_preview_start, scene.frame_preview_end = 1, 20
    scene.frame_set(3)
    return {
        "scene": scene, "arm1": arm1, "arm2": arm2, "ad1": ad1, "ad2": ad2,
        "a1": a1, "a2": a2, "b1": b1, "b2": b2,
        "sa1": sa1, "sa2": sa2, "sb1": sb1, "sb2": sb2,
    }


def baseline_signature(fixture):
    scene = fixture["scene"]
    arm1, arm2 = fixture["arm1"], fixture["arm2"]
    ad1, ad2 = fixture["ad1"], fixture["ad2"]
    return {
        "scene": scene_signature(scene),
        "arm1_action": (action_name(ad1.action), slot_id(ad1.action_slot),
                        ad1.action_blend_type, ad1.action_extrapolation,
                        ad1.action_influence, ad1.use_nla),
        "arm2_action": (action_name(ad2.action), slot_id(ad2.action_slot),
                        ad2.action_blend_type, ad2.action_extrapolation,
                        ad2.action_influence, ad2.use_nla),
        "tracks1": track_signature(ad1),
        "tracks2": track_signature(ad2),
        "pose1": (tuple(arm1.pose.bones["A"].rotation_quaternion),
                  tuple(arm1.pose.bones["A"].location),
                  tuple(arm1.pose.bones["B"].location)),
        "pose2": (tuple(arm2.pose.bones["A"].rotation_quaternion),
                  tuple(arm2.pose.bones["A"].location),
                  tuple(arm2.pose.bones["B"].location)),
        "obj1": (tuple(arm1.location), tuple(arm1.scale),
                 tuple(arm1.rotation_euler), arm1.parent, arm1.parent_type,
                 tuple(arm1.matrix_basis[0]), tuple(arm1.matrix_basis[3]),
                 arm1.get("cd_seated_action")),
        "obj2": (tuple(arm2.location), tuple(arm2.scale),
                 tuple(arm2.rotation_euler), arm2.parent, arm2.parent_type,
                 tuple(arm2.matrix_basis[0]), tuple(arm2.matrix_basis[3]),
                 arm2.get("cd_seated_action")),
    }


def assert_baseline(data, want):
    scene = data["scene"]
    arm1, arm2 = data["arm1"], data["arm2"]
    ad1, ad2 = data["ad1"], data["ad2"]
    got = baseline_signature(data)
    report(scene_signature(scene) == want["scene"],
           "scene frame/range/FPS/preview range restored to baseline")
    report(got["arm1_action"] == want["arm1_action"]
           and got["arm2_action"] == want["arm2_action"],
           "base actions, slots and evaluation flags match saved baseline")
    report(got["tracks1"] == want["tracks1"] and got["tracks2"] == want["tracks2"],
           "user NLA tracks/strips match saved baseline with no preview tracks")
    report(not any(t.name.startswith("CD Preview")
                   for t in list(ad1.nla_tracks) + list(ad2.nla_tracks)),
           "no temporary preview NLA tracks are present")
    pose_ok = all(near(a, b) for a, b in zip(got["pose1"][0] + got["pose1"][1] + got["pose1"][2],
                                             want["pose1"][0] + want["pose1"][1] + want["pose1"][2]))
    pose_ok = pose_ok and all(near(a, b) for a, b in zip(
        got["pose2"][0] + got["pose2"][1] + got["pose2"][2],
        want["pose2"][0] + want["pose2"][1] + want["pose2"][2]))
    report(pose_ok, "poses match saved baseline")
    report(got["obj1"] == want["obj1"] and got["obj2"] == want["obj2"],
           "armature transforms and custom properties match saved baseline")


def test_failed_save_resumes_preview(fixture):
    print("failed save resumes the live preview:")
    scene = fixture["scene"]
    arm1, ad1 = fixture["arm1"], fixture["ad1"]
    baseline = baseline_signature(fixture)
    session = preview.PreviewSession(bpy.context, arm1).isolated(fixture["b1"])
    scene.frame_set(6)
    preview_state = (ad1.action, tuple(arm1.pose.bones["A"].rotation_quaternion),
                     scene.frame_current, scene.frame_start, scene.frame_end,
                     [(t.name, t.mute) for t in ad1.nla_tracks])
    preview._on_save_pre()
    report(ad1.action == fixture["a1"] and scene.frame_current == 3
           and scene.frame_start == 2 and scene.frame_end == 33
           and [t.name for t in ad1.nla_tracks] == ["UserSave1"],
           "save_pre temporarily restores the clean baseline")
    report(session._suspended_for_save and not session.closed,
           "session remains open while save is suspended")
    preview._on_save_post_fail()
    resumed = (ad1.action, tuple(arm1.pose.bones["A"].rotation_quaternion),
               scene.frame_current, scene.frame_start, scene.frame_end,
               [(t.name, t.mute) for t in ad1.nla_tracks])
    report(resumed == preview_state and not session.closed,
           "save_post_fail resumes the exact live preview")
    session.restore()
    assert_baseline(fixture, baseline)


def test_undo_redo_handlers(fixture):
    print("undo/redo handlers leave no stale preview:")
    scene = fixture["scene"]
    arm1, ad1 = fixture["arm1"], fixture["ad1"]
    baseline = baseline_signature(fixture)
    bpy.context.view_layer.objects.active = arm1
    bpy.ops.cd_animator.preview_isolated()
    session = preview.active_session(arm1)
    report(session is not None and session.mode == preview.ISOLATED
           and ad1.action == fixture["a1"],
           "preview operator starts an isolated preview")
    report("UNDO" not in preview.CDANIM_OT_preview_isolated.bl_options
           and "UNDO" not in preview.CDANIM_OT_preview_overlay.bl_options,
           "transient preview operators do not create undo steps")
    preview._on_undo_pre()
    preview._on_undo_post()
    report(preview.active_session(arm1) is None and session.closed,
           "undo closes the preview session")
    assert_baseline(fixture, baseline)
    preview._on_redo_pre()
    preview._on_redo_post()
    report(preview.active_session(arm1) is None, "redo does not resurrect a stale session")
    assert_baseline(fixture, baseline)
    # A stale session dropped without pre-handler cleanup must not crash.
    session = preview.PreviewSession(bpy.context, arm1).isolated(fixture["b1"])
    preview._on_undo_post()
    preview._on_redo_post()
    report(session.closed and preview.active_session(arm1) is None,
           "post undo/redo handlers invalidate stale sessions safely")


def test_save_and_reopen():
    print("Save As / Save / reopen during active preview:")
    fixture = build_fixture()
    baseline = baseline_signature(fixture)
    scene = fixture["scene"]
    arm1, arm2 = fixture["arm1"], fixture["arm2"]
    ad1, ad2 = fixture["ad1"], fixture["ad2"]

    s1 = preview.PreviewSession(bpy.context, arm1).isolated(fixture["b1"])
    s2 = preview.PreviewSession(bpy.context, arm2).overlay_preview(
        fixture["a2"], fixture["b2"], composition="REPLACE", influence=0.5,
        phase_offset=1.0)
    scene.frame_set(6)
    preview_state = (ad1.action, ad2.action, scene.frame_current,
                     scene.frame_start, scene.frame_end,
                     [t.name for t in ad1.nla_tracks],
                     [t.name for t in ad2.nla_tracks])
    tmp = tempfile.mkdtemp(prefix="cd_preview_save_", dir=os.environ.get("TMPDIR", None))
    path = os.path.join(tmp, "preview_save.blend")

    result = bpy.ops.wm.save_as_mainfile(filepath=path)
    report(result == {"FINISHED"} and os.path.isfile(path),
           "Save As writes the temporary test blend")
    report(preview.active_session(arm1) is s1 and preview.active_session(arm2) is s2
           and not s1.closed and not s2.closed,
           "preview sessions stay active after Save As")
    state_after = (ad1.action, ad2.action, scene.frame_current,
                   scene.frame_start, scene.frame_end,
                   [t.name for t in ad1.nla_tracks],
                   [t.name for t in ad2.nla_tracks])
    report(state_after == preview_state,
           "live preview state is restored exactly after Save As")
    report(any(t.name.startswith("CD Preview Base") for t in ad2.nla_tracks),
           "overlay temporary base strip is present again after Save As")

    result = bpy.ops.wm.save_mainfile()
    report(result == {"FINISHED"} and bpy.data.filepath == path,
           "Save mainfile succeeds while preview is active")
    report(preview.active_session(arm1) is s1 and preview.active_session(arm2) is s2,
           "preview sessions stay active after Save")
    report((ad1.action, ad2.action, scene.frame_current) ==
           (fixture["b1"], fixture["b2"], preview_state[2]),
           "live preview remains the visible state after Save")

    # Reopen the saved fixture and verify the file on disk is clean.
    result = bpy.ops.wm.open_mainfile(filepath=path)
    report(result == {"FINISHED"}, "saved blend reopens")
    reopened_scene = bpy.context.scene
    o1 = bpy.data.objects.get("SaveArm1")
    o2 = bpy.data.objects.get("SaveArm2")
    report(o1 is not None and o2 is not None
           and preview.active_session(o1) is None and preview.active_session(o2) is None,
           "reopened file has both armatures and no active preview sessions")
    if o1 is None or o2 is None:
        return
    data = {
        "scene": reopened_scene, "arm1": o1, "arm2": o2,
        "ad1": o1.animation_data, "ad2": o2.animation_data,
        "a1": bpy.data.actions.get("SaveA1"), "a2": bpy.data.actions.get("SaveA2"),
        "b1": bpy.data.actions.get("SaveB1"), "b2": bpy.data.actions.get("SaveB2"),
    }
    # Both signatures are plain names/values, so they compare across reopen.
    want = baseline
    got = baseline_signature(data)
    report(got["scene"] == want["scene"], "reopened scene has baseline frame/range/FPS")
    report(got["arm1_action"] == want["arm1_action"]
           and got["arm2_action"] == want["arm2_action"],
           "reopened actions, slots and evaluation flags are baseline")
    report(got["tracks1"] == want["tracks1"] and got["tracks2"] == want["tracks2"],
           "reopened NLA tracks/strips are baseline with no temporary tracks")
    report(got["pose1"] == want["pose1"] or all(
        near(a, b) for a, b in zip(got["pose1"][0] + got["pose1"][1] + got["pose1"][2],
                                   want["pose1"][0] + want["pose1"][1] + want["pose1"][2])),
           "reopened pose is baseline without preview residue")
    report(got["obj1"] == want["obj1"] and got["obj2"] == want["obj2"],
           "reopened armature transforms and custom properties are baseline")


def main():
    cd_animator.register()
    try:
        fixture = build_fixture()
        test_failed_save_resumes_preview(fixture)
        test_undo_redo_handlers(fixture)
        # Re-open test uses a fresh fixture in a clean scene.
        bpy.ops.wm.read_factory_settings(use_empty=True)
        # read_factory_settings may leave the add-on registered in this process;
        # ensure handlers/classes remain registered for the fresh scene.
        try:
            cd_animator.register()
        except (RuntimeError, ValueError):
            pass
        test_save_and_reopen()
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
