"""Check M4 live Action measurement, classification evidence and lazy caches.

    blender -b --factory-startup --python-exit-code 1 --python tests/check_analysis.py

Self-contained synthetic fixture in TMPDIR. Verifies that import-snapshot
metadata stays distinct from live Action F-Curve measurements after manual
edits, that classification separates facts/hypotheses/undecoded information,
and that source-clip analysis cache keys invalidate deterministically.
"""

import copy
import os
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import cd_animator  # noqa: E402
from cd_animator import analysis, anim, clipdata, inspector  # noqa: E402
from cd_animator.formats import paz  # noqa: E402
import check_clipdata as fixtures  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


def make_channels(variable=(), keyed=(), offset=(), measurement="decoded_keys"):
    variable = set(variable)
    keyed = set(keyed)
    offset = set(offset)
    names = sorted(variable | keyed | offset)
    tracks = []
    var_count = const_count = off_count = keyed_count = 0
    for name in names:
        is_var = name in variable
        is_off = name in offset
        has = name in (variable | keyed | offset)
        channels = {
            "rotation": {"keys": 1 if has else 0, "variable": is_var,
                         "constant_offset": bool(is_off and not is_var)},
            "position": {"keys": 0, "variable": False, "constant_offset": False},
            "scale": {"keys": 0, "variable": False, "constant_offset": False},
        }
        if has:
            keyed_count += 1
            if is_var:
                var_count += 1
            else:
                const_count += 1
            if is_off and not is_var:
                off_count += 1
        tracks.append({"hash": 0, "name": name, "kind": 2, "channels": channels})
    return {
        "scope": clipdata.SCOPE_CURRENT if measurement == "current_action_curves" else clipdata.SCOPE_IMPORT,
        "measurement": measurement,
        "measured_from": "synthetic",
        "track_count": len(tracks),
        "unique_bones": len(tracks),
        "duplicate_tracks": [],
        "keyed_tracks": keyed_count,
        "variable_tracks": var_count,
        "constant_tracks": const_count,
        "keyed_channel_count": keyed_count,
        "variable_channel_count": var_count if measurement != "legacy_blocks" else None,
        "constant_channel_count": const_count if measurement != "legacy_blocks" else None,
        "constant_offset_channel_count": off_count if measurement != "legacy_blocks" else None,
        "keyed": {"rotation": keyed_count},
        "variable": {"rotation": var_count},
        "constant": {"rotation": const_count},
        "constant_offset": {"rotation": off_count},
        "root_channels": [t for t in tracks if t["name"] in clipdata.ROOT_CHANNELS],
        "tracks": tracks,
    }


def test_classification_categories():
    print("classification facts, hypotheses and evidence levels:")
    full = make_channels(variable=("Bip01 Pelvis", "Bip01 Head", "Bip01 L UpperArm",
                                   "Bip01 R UpperArm", "Bip01 L Thigh", "Bip01 R Thigh"),
                         keyed=("Bip01 Pelvis", "Bip01 Head", "Bip01 L UpperArm",
                                "Bip01 R UpperArm", "Bip01 L Thigh", "Bip01 R Thigh"))
    res = analysis.classify_channels(full, scope=analysis.SCOPE_CURRENT)
    report(res["facts"]["evidence_level"] == "verified"
           and res["structure"]["label"] == "Full Body"
           and res["function"]["label"] == "Full Body"
           and res["function"]["evidence_level"] == "deduced"
           and res["hypotheses"] and res["undecoded"],
           "full-body structure is deduced from measured regions and keeps hypotheses/undecoded separate")
    partial = make_channels(variable=("Bip01 Head",), keyed=("Bip01 Head",))
    res = analysis.classify_channels(partial)
    report(res["structure"]["label"] == "Partial Body"
           and res["function"]["label"] == "Partial Body"
           and res["function"]["evidence_level"] == "deduced",
           "partial-body classification is explicit about deduction")
    static = make_channels(keyed=("Bip01 Spine",), offset=("Bip01 Spine",))
    res = analysis.classify_channels(static)
    report(res["structure"]["label"] == "Static Pose"
           and res["facts"]["variable_channels"] == 0
           and res["function"]["label"] == "Static Correction Pose"
           and res["function"]["evidence_level"] == "deduced",
           "static constant-offset pose is classified separately")
    facial = make_channels(variable=("B_Tooth",), keyed=("B_Tooth",))
    res = analysis.classify_channels(facial, face_bones=("B_face_com", "B_Tooth"))
    report(res["structure"]["label"] == "Facial"
           and res["function"]["label"] == "Facial"
           and res["function"]["evidence_level"] == "verified",
           "facial clip is recognized from the face-bone hierarchy")
    secondary = make_channels(variable=("Sway_back",), keyed=("Sway_back",))
    res = analysis.classify_channels(secondary)
    report(res["structure"]["label"] == "Secondary Motion"
           and res["function"]["label"] == "Secondary Motion",
           "secondary sway helper clip is classified as secondary motion")
    no_context = analysis.classify_channels(partial)
    additive_context = [{
        "references": {
            "direct_nodes": [],
            "included_nodes": [{"chart": "actionchart/bin__/upperaction/1_pc/1_phm/basic_upper_additiveset.paac",
                                "node": 238}],
            "blends": [],
        }
    }]
    with_context = analysis.classify_channels(partial, contexts=additive_context)
    report(no_context["function"]["label"] == "Partial Body"
           and with_context["function"]["label"] == "Additive Candidate"
           and with_context["function"]["evidence_level"] == "deduced"
           and any("container evidence only" in b for b in with_context["function"]["basis"]),
           "additive candidate needs container evidence and remains deduced, never name/bone-count based")
    legacy = make_channels(measurement="legacy_blocks")
    res = analysis.classify_channels(legacy, scope=analysis.SCOPE_LEGACY)
    report(res["facts"]["evidence_level"] == "unknown"
           and res["structure"]["label"] == "Unknown"
           and res["function"]["label"] == "Unknown",
           "legacy metadata without key variability stays unknown")
    report(all(set(res) >= {"facts", "structure", "function", "hypotheses", "undecoded"}
               for res in (analysis.classify_channels(partial),)),
           "verified facts, hypotheses and undecoded lists are distinct fields")


def test_current_action_vs_import_snapshot():
    print("import snapshot vs live current-Action measurement:")
    folder = tempfile.mkdtemp(prefix="cd_analysis_", dir=os.environ.get("TMPDIR"))
    clip_path, _data = fixtures.write_fixture(folder)
    arm = fixtures.make_armature()
    action, _unknown = anim.import_clip(bpy.context, arm, str(clip_path),
                                        layer=False, activate=False)
    stored = clipdata.read(action)
    report(stored["channels"]["scope"] == clipdata.SCOPE_IMPORT
           and stored["classification"]["scope"] == clipdata.SCOPE_IMPORT
           and stored["classification"]["facts"]["evidence_level"] == "verified"
           and stored["channels"]["variable_channel_count"] == 3
           and stored["classification"]["function"]["label"] == "Partial Body",
           "import metadata marks its channels and classification as import snapshot")
    live = analysis.inspect_action(arm, action)
    report(live["scope"] == analysis.SCOPE_CURRENT
           and live["channels"]["scope"] == clipdata.SCOPE_CURRENT
           and live["channels"]["measurement"] == "current_action_curves"
           and live["channels"]["variable_channel_count"] == 3
           and live["classification"]["scope"] == analysis.SCOPE_CURRENT,
           "live inspector measures current Action curves in a separate scope")
    first_digest = live["digest"]
    # Manual edit: make B's position curve constant at rest and change frame end.
    from bpy_extras import anim_utils
    slot = next(s for s in action.slots if s.target_id_type == "OBJECT")
    bag = anim_utils.action_get_channelbag_for_slot(action, slot)
    changed = False
    for fc in bag.fcurves:
        if fc.data_path == 'pose.bones["B"].location' and fc.array_index == 0:
            for point in fc.keyframe_points:
                point.co[1] = 0.0
            fc.update()
            changed = True
    report(changed, "synthetic manual curve edit was applied")
    edited = analysis.inspect_action(arm, action)
    stored_after = clipdata.read(action)
    report(edited["digest"] != first_digest
           and edited["channels"]["variable_channel_count"] < live["channels"]["variable_channel_count"],
           "live measurement cache invalidates deterministically after a manual key edit")
    report(stored_after["channels"]["scope"] == clipdata.SCOPE_IMPORT
           and stored_after["channels"]["variable_channel_count"] == 3
           and stored_after["classification"]["scope"] == clipdata.SCOPE_IMPORT,
           "import snapshot remains labeled as import data and is not presented as live state")
    action.frame_end = 20
    resized = analysis.inspect_action(arm, action)
    report(resized["frame_end"] == 20 and abs(resized["duration"] - 20 / 30) < 1e-6
           and resized["digest"] != edited["digest"],
           "live measurement follows Action range edits and invalidates cache")
    rows = make_channels(variable=("Bip01 Head",), keyed=("Bip01 Head",))
    text = inspector.action_report_text(arm, action)
    report("Import snapshot (measured from the source clip at import" in text
           and "Current Action (live Blender F-Curve measurement" in text
           and "Verified facts vs hypotheses vs undecoded" in text
           and "scope: import_source_snapshot" in text
           and "scope: current_action" in text,
           "inspector report explicitly separates import snapshot and current Action")
    report("Provenance contexts (all retained, non-exclusive)" in text
           and "no provenance contexts stored" in text,
           "inspector report shows empty provenance explicitly")
    report(bpy.ops.cd_animator.inspect_action.get_rna_type().identifier.endswith("_inspect_action"),
           "inspector operator is registered for selected imported actions")


def test_source_clip_cache():
    print("lazy source clip inspection and deterministic cache invalidation:")
    folder = tempfile.mkdtemp(prefix="cd_source_analysis_", dir=os.environ.get("TMPDIR"))
    clip_path, data = fixtures.write_fixture(folder)
    path = "character/motion/test/add_test_clip.paa"
    entry = paz.Entry(path, str(clip_path), 0, len(data), len(data), 0)
    idx = SimpleNamespace(by_path={path: entry}, stamp=(1.0, 2.0), folder=folder)
    analysis.clear_cache()
    with patch.object(paz, "read", wraps=paz.read) as reader:
        first = analysis.inspect_clip(idx, "test/add_test_clip", skeleton=None)
        report(first["scope"] == analysis.SCOPE_SOURCE_ON_DEMAND
               and first["channels"]["measurement"] == "decoded_keys"
               and first["classification"]["function"]["evidence_level"] == "deduced"
               and reader.call_count == 1,
               "on-demand source analysis decodes one selected clip once")
        second = analysis.inspect_clip(idx, "test/add_test_clip", skeleton=None)
        report(second == first and reader.call_count == 1,
               "repeated detail draw uses the deterministic source cache")
        idx.stamp = (2.0, 2.0)
        third = analysis.inspect_clip(idx, "test/add_test_clip", skeleton=None)
        report(reader.call_count == 2 and third["channels"] == first["channels"],
               "game/build stamp change invalidates cached source analysis")
        contexts = [{"references": {"direct_nodes": [],
                                    "included_nodes": [{"chart": "basic_upper_additiveset.paac"}],
                                    "blends": []}}]
        fourth = analysis.inspect_clip(idx, "test/add_test_clip", skeleton=None, contexts=contexts)
        report(reader.call_count == 3
               and fourth["classification"]["function"]["label"] == "Additive Candidate",
               "context container evidence is evaluated and cached separately")
        analysis.clear_cache()
        analysis.inspect_clip(idx, "test/add_test_clip", skeleton=None)
        report(reader.call_count == 4, "explicit cache clear forces recomputation")
    analysis.clear_cache()
    info = analysis.cache_info()
    report(info["version"] == analysis.ANALYSIS_VERSION and info["source_entries"] == 0,
           "cache exposes version and clear operation")


def main():
    cd_animator.register()
    try:
        test_classification_categories()
        test_current_action_vs_import_snapshot()
        test_source_clip_cache()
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
