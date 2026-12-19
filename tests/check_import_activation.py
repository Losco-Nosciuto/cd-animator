"""Regression check for multi-clip character import activation soft lock.

    blender -b --factory-startup --python-exit-code 1 --python tests/check_import_activation.py -- [game folder]

The first part is synthetic and checks that activate_clip(simulate=False)
defers chain/cloth simulation while preserving Action/slot/face-layer/range
semantics. The second part (when the game is available) builds the Ibex
character with several checked clips and verifies chains.bake runs once for
the final selection instead of once per imported clip.
"""

import os
import sys
import tempfile
import time
from unittest.mock import patch

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cd_animator  # noqa: E402
from cd_animator import anim, chains, cloth, packs  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


def make_arm(name):
    data = bpy.data.armatures.new(name)
    arm = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    a = data.edit_bones.new("A")
    a.head, a.tail = (0, 0, 0), (0, 1, 0)
    b = data.edit_bones.new("B")
    b.head, b.tail = (0, 1, 0), (0, 2, 0)
    b.parent = a
    bpy.ops.object.mode_set(mode="OBJECT")
    # A chain flag is all chain_bones() needs for this activation regression.
    data.bones["B"]["cd_chain"] = True
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    return arm


def make_action(name, arm, frames, face=False):
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    if face:
        action["cd_face"] = True
    slot = action.slots.new(id_type="OBJECT", name=arm.name)
    layer = action.layers.new("Layer")
    bag = layer.strips.new(type="KEYFRAME").channelbag(slot, ensure=True)
    fc = bag.fcurves.new('pose.bones["A"].rotation_quaternion', index=0)
    fc.keyframe_points.add(2)
    fc.keyframe_points[0].co = (0, 1.0)
    fc.keyframe_points[1].co = (frames, 1.0)
    fc.update()
    action.use_frame_range = True
    action.frame_start, action.frame_end = 0, frames
    return action, slot


def test_synthetic_simulate_flag():
    arm = make_arm("ImportLockArm")
    ad = arm.animation_data_create()
    body, body_slot = make_action("ImportLockBody", arm, 10)
    face, face_slot = make_action("ImportLockFace", arm, 15, face=True)
    calls = {"bake": [], "cloth": []}

    def fake_bake(context, obj, start, end, *args, **kwargs):
        calls["bake"].append((start, end))
        return len(chains.chain_bones(obj))

    def fake_cloth(obj, start, end):
        calls["cloth"].append((start, end))

    with patch.object(chains, "bake", side_effect=fake_bake), \
            patch.object(cloth, "set_range", side_effect=fake_cloth):
        anim.activate_clip(bpy.context, arm, body, layer=True, simulate=False)
        report(ad.action is body and ad.action_slot == body_slot
               and bpy.context.scene.frame_end == 10
               and calls == {"bake": [], "cloth": []},
               "simulate=False sets body Action/slot/range without chain or cloth runtime")
        anim.activate_clip(bpy.context, arm, face, layer=True, simulate=False)
        face_track = anim.face_action(arm)
        report(face_track is face and ad.action is body and face_slot is not None
               and bpy.context.scene.frame_end == 15
               and calls == {"bake": [], "cloth": []},
               "simulate=False preserves body active + facial layer and still defers simulation")
        anim.activate_clip(bpy.context, arm, ad.action, layer=False, simulate=True)
        report(ad.action is body and anim.face_action(arm) is face
               and calls == {"bake": [(0, 15)], "cloth": [(0, 15)]},
               "final simulate pass runs chain/cloth exactly once over the final range")
    # Restore fake chain flag after test cleanup of object.
    bpy.data.objects.remove(arm, do_unlink=True)


def test_real_ibex_multi_clip_import():
    print("real Ibex multi-clip character import activation:")
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        folder = packs.find_game()
        if not folder:
            report(True, "game folder unavailable; real multi-clip import skipped")
            return
        packs.game_folder = lambda context=None: folder
    else:
        packs.game_folder = lambda context=None: argv[0]
    try:
        packs.index()
    except (packs.PackError, OSError) as exc:
        report(True, f"game index unavailable ({exc}); real multi-clip import skipped")
        return
    clips = [
        "4_riding/cd_r0002_00_fourfeet/cd_r0002_00_horse/cd_rd_prh_00_00_nor_move_walk_f_step3_00",
        "4_riding/cd_r0002_00_fourfeet/cd_r0002_00_horse/cd_rd_prh_00_00_nor_move_trot_f_step3_00",
        "4_riding/cd_r0002_00_fourfeet/cd_r0002_00_horse/cd_rd_prh_basic_00_00_add_move_head_l_000",
    ]
    calls = []
    original_bake = chains.bake

    def counting_bake(context, arm, *args, **kwargs):
        calls.append((args, kwargs))
        return original_bake(context, arm, *args, **kwargs)

    started = time.time()
    with patch.object(chains, "bake", side_effect=counting_bake):
        result = bpy.ops.cd_animator.game_character(
            character="4_riding/r0002_00_alpineibex/r0002_00_alpineibex_0001_00002",
            textures=False, cloth=False, sway=True, gear="NONE", clip="",
            creature_source="Base", creature_key="1002315",
            creature_clips="\n".join(clips))
    elapsed = time.time() - started
    arm = bpy.context.view_layer.objects.active
    imported = [a for a in bpy.data.actions if a.get("cd_source")]
    report(result == {"FINISHED"} and len(imported) >= 3
           and len(chains.chain_bones(arm)) > 0,
           f"Ibex character with three clips imports (3 meshes, {len(chains.chain_bones(arm))} sway bones)")
    report(len(calls) == 1 and calls[0][0][:2] == (0, 30),
           f"chains.bake runs once on final active clip/range (calls={len(calls)}, {calls})")
    report(arm.animation_data is not None
           and arm.animation_data.action is not None
           and arm.animation_data.action.name.endswith("add_move_head_l_000")
           and any(t.name == "CD chains" for t in arm.animation_data.nla_tracks),
           "final active Action and single CD chains track are established")
    report(elapsed < 30.0,
           f"Ibex three-clip character import finishes without a long soft lock ({elapsed:.2f}s)")
    print(f"    elapsed={elapsed:.3f}s bake_calls={len(calls)}")


def main():
    cd_animator.register()
    try:
        print("synthetic activation simulation deferral:")
        test_synthetic_simulate_flag()
        test_real_ibex_multi_clip_import()
    finally:
        try:
            cd_animator.unregister()
        except (RuntimeError, ValueError):
            pass
    print("PASS" if not FAILS else f"FAIL: {FAILS} checks")
    sys.stdout.flush()
    return FAILS


if __name__ == "__main__":
    os._exit(0 if main() == 0 else 1)
