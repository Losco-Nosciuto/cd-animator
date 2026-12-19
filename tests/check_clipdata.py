"""Check structured clip metadata ownership, legacy fallback and persistence (M3).

    blender -b --factory-startup --python-exit-code 1 --python tests/check_clipdata.py

Self-contained synthetic .paa / .paa_metabin fixtures in TMPDIR. No game files
are read. It verifies structured intrinsic/channel metadata, unknown-flag/tag
preservation, legacy 0.45.1 fallback, non-exclusive provenance merge,
classification evidence rules, save/reopen persistence and preservation of all
legacy cd_* properties.
"""

import hashlib
import json
import math
import os
import sys
import tempfile
from pathlib import Path

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cd_animator  # noqa: E402
from cd_animator import anim, clip, clipdata, meta  # noqa: E402
from cd_animator.formats import metabin_codec, paa_codec  # noqa: E402
from cd_animator.formats.paa_codec import (  # noqa: E402
    BoneTrack, Header, Lead, PosKey, RotKey, TrackData,
    FLAG_KINDS, FLAG_REC1, FLAG_REC2, FLAG_REF, FLAG_SKELETON,
    KIND_HALF, KIND_SLOTS, TAG_UTF8,
)

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


def near(a, b, tol=1e-5):
    return abs(a - b) <= tol


def make_armature():
    scene = bpy.context.scene
    arm_data = bpy.data.armatures.new("MetaArm")
    arm = bpy.data.objects.new("MetaArm", arm_data)
    scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    for name, head, tail, parent in (
        ("Bip01", (0, 0, 0), (0, 0.5, 0), None),
        ("A", (0, 0.5, 0), (0, 1.0, 0), "Bip01"),
        ("B", (0, 1.0, 0), (0, 1.5, 0), "A"),
    ):
        eb = arm_data.edit_bones.new(name)
        eb.head, eb.tail = head, tail
        if parent:
            eb.parent = arm_data.edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    for index, bone in enumerate(arm.data.bones):
        bone["cd_axis"] = "+Y"
        bone["cd_index"] = index
    arm["cd_game_path"] = "character/model/test/test_rig"
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    return arm


def write_fixture(folder):
    flags = FLAG_REC1 | FLAG_REF | FLAG_REC2 | FLAG_SKELETON | FLAG_KINDS | 0x2000
    rec1 = (1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.1, 0.2, 0.3)
    rec2 = (0.9, 0.9, 0.9, 0.0, 0.0, 0.0, 1.0, 0.4, 0.5, 0.6)
    lead = Lead(rec1=rec1, rec2=rec2, ref_scale=0.9723, duration=1.0,
                skeleton=b"character/model/test/test_rig.pab", slots=KIND_SLOTS)
    header = Header(version=3, flags=flags, tag_marker=TAG_UTF8,
                    tag=b"<male>;\x00", source_hash=0)
    q_move = (0.0, 0.0, 0.247404, 0.968912)
    tracks = [
        BoneTrack("A", paa_codec.bone_hash("A"),
                  [RotKey(0, 0.0, 0.0, 0.0, 1.0), RotKey(10, *q_move)],
                  [PosKey(0, 0.1, 0.2, 0.3)], KIND_HALF, []),
        BoneTrack("B", paa_codec.bone_hash("B"),
                  [RotKey(0, 0.0, 0.0, 0.0, 1.0)],
                  [PosKey(0, 0.0, 0.0, 0.0), PosKey(15, 0.5, 0.0, 0.0)],
                  KIND_HALF, [PosKey(0, 1.1, 1.1, 1.1)]),
        BoneTrack("Bip01", paa_codec.bone_hash("Bip01"),
                  [], [PosKey(0, 0.0, 0.0, 0.0), PosKey(15, 1.0, 0.0, 0.0)],
                  KIND_HALF, []),
    ]
    data = paa_codec.encode_file(header, TrackData(lead, tracks, False))
    clip_path = Path(folder) / "add_test_clip.paa"
    clip_path.write_bytes(data)
    mb = metabin_codec.new_metabin(
        1.0,
        events=[metabin_codec.Event(0.2, 0.5, 2)],
        phases=[metabin_codec.Phase(0.0, 0.5, 0, 1, 0.1, 0.2, 0.3)],
    )
    (Path(folder) / "add_test_clip.paa_metabin").write_bytes(metabin_codec.write_metabin(mb))
    return clip_path, data


def action_props(action):
    keys = ("cd_source", "cd_lod", "cd_duration", "cd_rec1", "cd_blocks", "cd_template",
            "cd_face", "cd_batch_clip", "cd_batch_rig", "cd_key", "cd_loop", "cd_sound",
            "cd_sound_frame", "cd_prop", "cd_prop_hand", "cd_plays")
    out = {}
    for key in keys:
        if key in action:
            value = action[key]
            if hasattr(value, "to_list"):
                value = value.to_list()
            elif hasattr(value, "__iter__") and not isinstance(value, (str, bytes)):
                try:
                    value = list(value)
                except TypeError:
                    value = str(value)
            out[key] = value
    return out


def test_import_metadata():
    print("structured import metadata and channel structure:")
    folder = tempfile.mkdtemp(prefix="cd_clipdata_", dir=os.environ.get("TMPDIR"))
    clip_path, data = write_fixture(folder)
    arm = make_armature()
    action, _unknown = anim.import_clip(bpy.context, arm, str(clip_path),
                                        layer=False, activate=False)
    report("cd_clipdata" in action and clipdata.has_structured(action),
           "import stores versioned structured metadata on the Action")
    data = clipdata.read(action)
    report(data["schema"] == clipdata.SCHEMA and data["schema_version"] == clipdata.SCHEMA_VERSION
           and data["storage"] == "structured",
           "metadata schema identity/version is present")
    identity = data["identity"]
    report(identity["source"] == str(clip_path)
           and identity["content_sha256"] == hashlib.sha256(clip_path.read_bytes()).hexdigest()
           and identity["size_bytes"] == len(clip_path.read_bytes())
           and identity["name"] == "add_test_clip",
           "identity keeps source path, content hash and name")
    intrinsic = data["intrinsic"]
    report(intrinsic["format"] == "paa" and intrinsic["format_version"] == 3
           and intrinsic["header_flags"] == (FLAG_REC1 | FLAG_REF | FLAG_REC2 | FLAG_SKELETON
                                             | FLAG_KINDS | 0x2000)
           and (intrinsic["header_flags"] & 0x2000),
           "raw header flags including an undecoded bit are preserved as raw data")
    report(intrinsic["lod"] is False and intrinsic["tag_marker"] == TAG_UTF8
           and intrinsic["tag_raw_hex"] == b"<male>;\x00".hex()
           and intrinsic["tag_text"] == "<male>;",
           "tag marker/raw bytes/text and LOD flag are preserved")
    report(near(intrinsic["duration"], 1.0) and intrinsic["sample_rate"] == 30
           and intrinsic["lod_tick_frames"] == 6 and intrinsic["frame_count"] == 30
           and intrinsic["kind_slots"] == KIND_SLOTS,
           "duration and sampling information are recorded")
    report(intrinsic["skeleton_declared"] == "character/model/test/test_rig.pab"
           and intrinsic["skeleton_declared_raw_hex"]
           == b"character/model/test/test_rig.pab".hex()
           and intrinsic["skeleton_used"] == "character/model/test/test_rig",
           "declared and used skeleton are kept separate")
    report(all(near(a, b) for a, b in zip(intrinsic["rec1"], (1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.1, 0.2, 0.3)))
           and all(near(a, b) for a, b in zip(intrinsic["rec2"], (0.9, 0.9, 0.9, 0.0, 0.0, 0.0, 1.0, 0.4, 0.5, 0.6)))
           and near(intrinsic["ref_scale"], 0.9723),
           "rec1, rec2 and ref_scale are preserved")
    channels = data["channels"]
    report(channels["measurement"] == "decoded_keys" and channels["track_count"] == 3
           and channels["unique_bones"] == 3 and channels["duplicate_tracks"] == [],
           "channel track counts and duplicates are summarized")
    tracks = {row["name"]: row["channels"] for row in channels["tracks"]}
    report(tracks["A"]["rotation"] == {"keys": 2, "variable": True, "constant_offset": False}
           and tracks["A"]["position"] == {"keys": 1, "variable": False, "constant_offset": True}
           and tracks["B"]["rotation"] == {"keys": 1, "variable": False, "constant_offset": False}
           and tracks["B"]["position"]["variable"] is True
           and tracks["B"]["scale"] == {"keys": 1, "variable": False, "constant_offset": True}
           and tracks["Bip01"]["position"]["variable"] is True,
           "per-channel keyed/variable/constant/constant-offset facts are recorded")
    report(channels["variable_channel_count"] == 3
           and channels["constant_channel_count"] == 3
           and channels["constant_offset_channel_count"] == 2,
           "channel summary counts match the measured structure")
    roots = channels["root_channels"]
    report(len(roots) == 1 and roots[0]["name"] == "Bip01"
           and roots[0]["channels"]["position"]["variable"] is True,
           "root channel Bip01 is retained by name and hash")
    report(all(set(c) == {"keys", "variable", "constant_offset"}
               for row in channels["tracks"] for c in row["channels"].values()),
           "channel metadata stores summaries, not raw keyframe arrays")
    text = action["cd_clipdata"]
    report("keyframe_points" not in text and len(text) < 20000,
           "structured metadata stays compact in the Action")
    classification = data["classification"]
    report(classification["scope"] == clipdata.SCOPE_IMPORT
           and classification["facts"]["evidence_level"] == "verified"
           and classification["facts"]["variable_channels"] == 3
           and classification["structure"]["label"] == "Partial Body"
           and classification["function"]["label"] == "Partial Body"
           and classification["function"]["evidence_level"] == "deduced"
           and classification["hypotheses"] and classification["undecoded"],
           "classification separates measured facts, hypotheses and structural deductions")
    report(data["events"]["loaded"] is True and len(data["events"]["items"]) == 1
           and near(data["events"]["items"][0]["begin"], 0.2)
           and data["events"]["items"][0]["type"] == 2
           and len(data["phases"]["items"]) == 1
           and near(data["phases"]["items"][0]["x"], 0.1),
           "events and phases are exposed from the preserved cd_meta ownership")
    old = action_props(action)
    report(old.get("cd_source") == str(clip_path) and old.get("cd_duration") == 1.0
           and old.get("cd_lod") is False and "cd_blocks" in old and "cd_rec1" in old,
           "legacy cd_* properties remain present and unchanged")
    before = action_props(action)
    clipdata.update_duration(action, 2.0)
    after = clipdata.read(action)
    report(near(after["intrinsic"]["duration"], 2.0)
           and after["intrinsic"]["frame_count"] == 60
           and action_props(action) == before,
           "duration metadata updates follow length edits without touching cd_* props")
    clipdata.mark_new_clip(action, str(clip_path))
    after = clipdata.read(action)
    report(after["identity"]["template"] == str(clip_path)
           and after["identity"]["is_new_clip"] is True,
           "new-clip identity keeps template provenance separate")
    bpy.context.view_layer.objects.active = arm
    new_action = clip.new_clip(bpy.context, arm, str(clip_path), "MetaNewClip", 20, hold=True)
    new_meta = clipdata.read(new_action)
    report(new_meta["identity"]["template"] == str(clip_path)
           and new_meta["identity"]["is_new_clip"] is True
           and near(new_meta["intrinsic"]["duration"], 20 / 30, 1e-5)
           and new_meta["intrinsic"]["rec2"] == after["intrinsic"]["rec2"]
           and new_action.get("cd_template") == str(clip_path),
           "new_clip preserves rec2/flags metadata and updates identity/duration")
    return action


def test_legacy_fallback_and_merge():
    print("legacy 0.45.1 fallback and non-destructive provenance merge:")
    legacy = bpy.data.actions.new("Legacy0451")
    legacy.use_fake_user = True
    legacy["cd_source"] = "/tmp/fake/legacy_clip.paa"
    legacy["cd_lod"] = False
    legacy["cd_duration"] = 1.0
    legacy["cd_rec1"] = [1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.1, 0.2, 0.3]
    blocks = [
        {"hash": paa_codec.bone_hash("A"), "name": "A", "kind": KIND_HALF,
         "scale": 0, "rot": 2, "pos": 1, "aux": 0, "neg": []},
        {"hash": paa_codec.bone_hash("Bip01"), "name": "Bip01", "kind": KIND_HALF,
         "scale": 0, "rot": 0, "pos": 2, "aux": 0, "neg": []},
    ]
    legacy["cd_blocks"] = json.dumps(blocks)
    legacy.cd_meta.loaded = True
    e = legacy.cd_meta.events.add()
    e.begin, e.end, e.type = 0.1, 0.4, 3
    p = legacy.cd_meta.phases.add()
    p.t0, p.t1, p.a, p.b, p.x, p.y, p.z = 0.0, 0.5, 1, 2, 0.3, 0.4, 0.5
    old_props = action_props(legacy)
    report(legacy.get("cd_clipdata") is None, "legacy fixture has no structured property")
    data = clipdata.read(legacy)
    report(legacy.get("cd_clipdata") is None,
           "reading legacy metadata does not mutate the Action")
    report(data["schema_version"] == 1 and data["storage"] == "legacy_0.45.1"
           and data["identity"]["source"] == "/tmp/fake/legacy_clip.paa"
           and near(data["intrinsic"]["duration"], 1.0)
           and data["intrinsic"]["lod"] is False
           and data["intrinsic"]["rec2"] is None
           and data["intrinsic"]["ref_scale"] is None
           and data["intrinsic"]["header_flags"] is None
           and data["intrinsic"]["skeleton_declared"] is None,
           "legacy fallback maps old properties and leaves unknown fields unknown")
    report(data["channels"]["measurement"] == "legacy_blocks"
           and data["channels"]["track_count"] == 2
           and data["channels"]["variable_tracks"] is None
           and data["channels"]["tracks"][0]["channels"]["rotation"]["keys"] == 2
           and data["channels"]["root_channels"][0]["name"] == "Bip01",
           "legacy channel structure is derived from cd_blocks without guessing variability")
    report(data["classification"]["facts"]["evidence_level"] == "unknown"
           and data["classification"]["structure"]["label"] == "Unknown"
           and data["classification"]["function"]["label"] == "Unknown"
           and len(data["events"]["items"]) == 1 and len(data["phases"]["items"]) == 1,
           "legacy classification stays unknown and cd_meta events/phases are visible")

    clip_path = "test/clip"
    ctx1 = {
        "clip_path": clip_path,
        "context": {
            "kind": "character_record",
            "character": {"source": "Base", "key": 30060, "name": "Animal_Owl_Wild_30060"},
            "package": "CD_Common_BigBird",
            "package_slot": "DefaultUpperMain",
            "root_chart": "actionchart/bin__/upperaction/a.paac",
            "skeleton": "character/model/test/rig.pab",
        },
        "references": {
            "direct_nodes": [{"chart": "a", "node": 2, "action_key": 10}],
            "included_nodes": [],
            "blends": [],
        },
        "compatibility": {"skeleton": "character/model/test/rig.pab", "status": "compatible"},
    }
    ctx2 = {
        "clip_path": clip_path,
        "context": {
            "kind": "character_record",
            "character": {"source": "dlc_01", "key": 30061, "name": "Riding_Owl_1"},
            "package": "CD_R0001_Horse",
            "package_slot": "RideOnHorse",
            "root_chart": "actionchart/bin__/upperaction/b.paac",
            "skeleton": "character/model/test/rig.pab",
        },
        "references": {
            "direct_nodes": [],
            "included_nodes": [{"chart": "included", "node": 4, "action_key": 20,
                                "via": ["b", "included"]}],
            "blends": [{"blend": "character/binary/motionblending/test/blend.motionblending",
                        "slot": 0, "example_indices": [1], "examples": [], "via": []}],
        },
        "compatibility": {"skeleton": "character/model/test/rig.pab", "status": "compatible"},
    }
    blend_path = "character/binary/motionblending/test/blend.motionblending"
    summary1 = {"path": blend_path, "dimensions": [{"name": "Speed"}],
                "parameter_min_max": [0.0, 10.0], "example_count": 2}
    clipdata.merge_provenance(legacy, [ctx1], {blend_path: summary1})
    report(clipdata.has_structured(legacy) and legacy.get("cd_clipdata") is not None,
           "merging provenance migrates legacy Action to structured storage")
    report(action_props(legacy) == old_props,
           "migration preserves every legacy cd_* property value")
    merged = clipdata.read(legacy)
    report(len(merged["provenance"]["contexts"]) == 1
           and merged["provenance"]["contexts"][0]["context"]["character"]["key"] == 30060
           and merged["provenance"]["blends"][blend_path]["example_count"] == 2,
           "first CharacterInfo context and blend summary are stored")
    clipdata.merge_provenance(legacy, [ctx2], {
        blend_path: {"path": blend_path, "new_field": "kept", "example_count": 999}})
    merged = clipdata.read(legacy)
    contexts = merged["provenance"]["contexts"]
    report(len(contexts) == 2
           and {c["context"]["character"]["key"] for c in contexts} == {30060, 30061}
           and {c["context"]["package_slot"] for c in contexts} == {"DefaultUpperMain", "RideOnHorse"},
           "second CharacterInfo/package slot is appended, not overwritten")
    report(merged["provenance"]["blends"][blend_path]["example_count"] == 2
           and merged["provenance"]["blends"][blend_path]["new_field"] == "kept"
           and merged["provenance"]["blends"][blend_path]["parameter_min_max"] == [0.0, 10.0],
           "blend summaries merge without overwriting existing fields")
    ctx1_again = json.loads(json.dumps(ctx1))
    ctx1_again["references"]["direct_nodes"].append({"chart": "a", "node": 9, "action_key": 11})
    ctx1_again["references"]["included_nodes"].append({"chart": "inc2", "node": 1, "action_key": 12,
                                                       "via": ["a", "inc2"]})
    clipdata.merge_provenance(legacy, [ctx1_again])
    merged = clipdata.read(legacy)
    contexts = merged["provenance"]["contexts"]
    c1 = next(c for c in contexts if c["context"]["character"]["key"] == 30060)
    c2 = next(c for c in contexts if c["context"]["character"]["key"] == 30061)
    report(len(contexts) == 2 and len(c1["references"]["direct_nodes"]) == 2
           and len(c1["references"]["included_nodes"]) == 1
           and c2["references"]["included_nodes"][0]["node"] == 4,
           "same-context references union while the other context stays intact")
    clipdata.merge_provenance(legacy, [ctx1_again])
    report(len(clipdata.read(legacy)["provenance"]["contexts"][0]["references"]["direct_nodes"]) == 2
           and len(clipdata.read(legacy)["provenance"]["contexts"]) == 2,
           "re-merging the same context deduplicates by stable identity")

    # Classification evidence rules.
    try:
        clipdata.set_classification(legacy, "partial_body", "guessed")
    except ValueError:
        report(True, "invalid evidence level is refused")
    else:
        report(False, "invalid evidence level is refused")
    try:
        clipdata.set_classification(legacy, "additive_candidate", "deduced", basis=[])
    except ValueError:
        report(True, "additive label without an explicit evidence basis is refused")
    else:
        report(False, "additive label without an explicit evidence basis is refused")
    clipdata.set_classification(legacy, "partial_body", "verified", basis=["channel_mask"])
    fn = clipdata.read(legacy)["classification"]["function"]
    report(fn["label"] == "partial_body" and fn["evidence_level"] == "verified"
           and fn["basis"] == ["channel_mask"],
           "classification stores label, evidence level and basis separately")
    return legacy


def test_persistence(imported, legacy_untouched):
    print("save/reopen persistence of structured metadata and legacy props:")
    imported_before = clipdata.read(imported)
    imported_props = action_props(imported)
    legacy_props = action_props(legacy_untouched)
    legacy_before = clipdata.read(legacy_untouched)
    imported_name = imported.name
    legacy_name = legacy_untouched.name
    # Give legacy a fake user and a second legacy action that remains legacy.
    legacy_untouched.use_fake_user = True
    path = os.path.join(os.environ.get("TMPDIR", tempfile.gettempdir()),
                        "cd_clipdata_persistence_%d.blend" % os.getpid())
    result = bpy.ops.wm.save_as_mainfile(filepath=path)
    report(result == {"FINISHED"} and os.path.isfile(path),
           "temporary blend saves with structured metadata")
    result = bpy.ops.wm.open_mainfile(filepath=path)
    report(result == {"FINISHED"}, "saved blend reopens")
    imp = bpy.data.actions.get(imported_name)
    leg = bpy.data.actions.get(legacy_name)
    report(imp is not None and leg is not None
           and clipdata.has_structured(imp) and not clipdata.has_structured(leg),
           "reopened Actions retain structured/legacy storage distinction")
    if imp is None or leg is None:
        return
    report(imp.get("cd_clipdata") is not None and leg.get("cd_clipdata") is None,
           "persistent custom properties survive save/reopen")
    after_imp = clipdata.read(imp)
    report(after_imp["identity"]["source"] == imported_before["identity"]["source"]
           and after_imp["intrinsic"]["rec2"] == imported_before["intrinsic"]["rec2"]
           and after_imp["intrinsic"]["header_flags"] == imported_before["intrinsic"]["header_flags"]
           and after_imp["channels"] == imported_before["channels"]
           and after_imp["events"]["items"] == imported_before["events"]["items"]
           and after_imp["phases"]["items"] == imported_before["phases"]["items"],
           "structured intrinsic/channel/event/phase metadata survives reopen")
    report(isinstance(after_imp["provenance"].get("contexts"), list)
           and isinstance(after_imp["provenance"].get("blends"), dict)
           and after_imp["classification"]["function"]["label"] == "Partial Body"
           and after_imp["classification"]["scope"] == clipdata.SCOPE_IMPORT,
           "provenance and classification sections survive reopen")
    report(action_props(imp) == imported_props and action_props(leg) == legacy_props,
           "legacy cd_* properties remain unchanged across save/reopen")
    after_leg = clipdata.read(leg)
    report(after_leg["storage"] == "legacy_0.45.1"
           and after_leg["identity"]["source"] == "/tmp/fake/legacy_clip.paa"
           and site_ok(after_leg, legacy_before),
           "legacy-only Action still reads through 0.45.1 fallback after reopen")
    try:
        os.remove(path)
    except OSError:
        pass


def site_ok(after, before):
    return (near(after["intrinsic"]["duration"], before["intrinsic"]["duration"])
            and after["intrinsic"]["rec1"] == before["intrinsic"]["rec1"]
            and after["channels"]["track_count"] == before["channels"]["track_count"]
            and len(after["events"]["items"]) == len(before["events"]["items"]))


def test_provenance_real_shapes():
    print("provenance context shapes (multiple roles/slots):")
    action = bpy.data.actions.new("ProvenanceShape")
    action.use_fake_user = True
    clipdata.merge_provenance(action, [
        {
            "clip_path": "a/clip",
            "context": {"kind": "character_record",
                        "character": {"source": "Base", "key": 1, "name": "One"},
                        "package": "Pkg", "package_slot": "DefaultUpperMain",
                        "root_chart": "actionchart/bin__/upperaction/x.paac",
                        "skeleton": "rig.pab"},
            "references": {"direct_nodes": [{"chart": "x", "node": 0, "action_key": 0}],
                           "included_nodes": [], "blends": []},
            "compatibility": {"skeleton": "rig.pab", "status": "compatible"},
        },
        {
            "clip_path": "a/clip",
            "context": {"kind": "character_record",
                        "character": {"source": "Base", "key": 1, "name": "One"},
                        "package": "Pkg", "package_slot": "RideOnHorse",
                        "root_chart": "actionchart/bin__/upperaction/y.paac",
                        "skeleton": "rig.pab"},
            "references": {"direct_nodes": [], "included_nodes": [],
                           "blends": [{"blend": "character/binary/motionblending/a/b.motionblending",
                                       "slot": 2, "example_indices": [4, 5],
                                       "examples": [{"index": 4, "parameters": [1.0, 2.0]}],
                                       "via": [{"chart": "y", "node": 3, "field": "blend_index_a"}]}]},
            "compatibility": {"skeleton": "rig.pab", "status": "compatible"},
        },
    ])
    data = clipdata.read(action)
    contexts = data["provenance"]["contexts"]
    report(len(contexts) == 2
           and contexts[0]["context"]["package_slot"] == "DefaultUpperMain"
           and contexts[1]["context"]["package_slot"] == "RideOnHorse"
           and contexts[1]["references"]["blends"][0]["slot"] == 2
           and contexts[1]["references"]["blends"][0]["example_indices"] == [4, 5],
           "different package slots and blend slots stay distinct for one clip")
    report(contexts[0]["compatibility"]["status"] == "compatible"
           and contexts[0]["references"]["direct_nodes"][0]["node"] == 0,
           "provenance carries compatibility and node evidence")


def main():
    cd_animator.register()
    try:
        imported = test_import_metadata()
        legacy_merged = test_legacy_fallback_and_merge()
        legacy_untouched = bpy.data.actions.new("LegacyUntouched")
        legacy_untouched.use_fake_user = True
        legacy_untouched["cd_source"] = "/tmp/fake/legacy_clip.paa"
        legacy_untouched["cd_lod"] = True
        legacy_untouched["cd_duration"] = 0.5
        legacy_untouched["cd_blocks"] = "[]"
        test_provenance_real_shapes()
        test_persistence(imported, legacy_untouched)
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
