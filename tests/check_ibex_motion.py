"""Validate M5 motion/event/contact/blend diagnostics against the Alpine Ibex.

    blender -b --factory-startup --python-exit-code 1 --python tests/check_ibex_motion.py -- [game folder]

Reads the game's Base CharacterInfo record Animal_AlpineIbex_10 (key 1002315)
read-only and imports selected clips into a temporary armature/synthetic temp
copies in TMPDIR (never modifies original assets). Validates the P0/P0.01
reference evidence without adding any species-specific logic to the add-on.
"""

import math
import os
import re
import sys
import tempfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cd_animator  # noqa: E402
from cd_animator import anim, clipdata, creatures, motion, packs, skeleton  # noqa: E402
from cd_animator.formats import paz  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


def near(a, b, tol=1e-3):
    return a is not None and abs(a - b) <= tol


def find_clip(clips, suffix):
    exact = [name for name in clips if name.rsplit("/", 1)[-1] == suffix]
    if exact:
        return sorted(exact, key=lambda n: ("prh_00_00" not in n, n))[0]
    matches = [name for name in clips if suffix in name]
    return sorted(matches)[0] if matches else None


def import_clip_copy(idx, arm, tmp, name):
    base = name.rsplit("/", 1)[-1]
    clip_path = os.path.join(tmp, base + ".paa")
    with open(clip_path, "wb") as f:
        f.write(paz.read(idx.by_path[packs.MOTION + name + ".paa"]))
    mb = idx.by_path.get(packs.ANIMMETA + name + ".paa_metabin")
    if mb is not None:
        with open(os.path.join(tmp, base + ".paa_metabin"), "wb") as f:
            f.write(paz.read(mb))
    action, _unknown = anim.import_clip(bpy.context, arm, clip_path, layer=False, activate=False)
    return action


def by_blend_name(observations, suffix):
    return [obs for obs in observations if str(obs.get("blend", "")).endswith(suffix)]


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
               "Ibex validation record is Base Animal_AlpineIbex_10 (key 1002315)")
        if record is None:
            return
        details = catalog.details(record)
        clips = clipdata.record_provenance(idx, catalog, record)["clips"]
        tmp = tempfile.mkdtemp(prefix="cd_ibex_motion_", dir=os.environ.get("TMPDIR"))
        pab_path = os.path.join(tmp, "rig.pab")
        with open(pab_path, "wb") as f:
            f.write(paz.read(idx.by_path[details.model.skeleton + ".pab"]))
        arm, _odd = skeleton.build_armature(bpy.context, pab_path)
        arm.scale = (details.model.scale, details.model.scale, details.model.scale)

        cache = {}

        def load(suffix):
            if suffix in cache:
                return cache[suffix]
            name = find_clip(clips, suffix)
            if name is None:
                cache[suffix] = (None, None, None)
                return cache[suffix]
            action = import_clip_copy(idx, arm, tmp, name)
            clipdata.attach_record_provenance({name: action}, idx, catalog, record)
            stored = clipdata.read(action)
            result = motion.measure_action(arm, action, stored=stored)
            cache[suffix] = (name, action, result)
            return cache[suffix]

        walk = load("cd_rd_prh_00_00_nor_move_walk_f_step3_00")
        report(walk[0] is not None and walk[2] is not None,
               "real walk clip imported and measured without modifying game assets")
        if walk[0] is None:
            return
        wres = walk[2]
        root = wres["root_motion"]
        mc = root["travel_carriers"]["B_MoveControl_01"]["armature"]
        mcw = root["travel_carriers"]["B_MoveControl_01"]["world"]
        report(root["selected_carrier"] == "B_MoveControl_01"
               and root["legacy_travels_rule"] is True
               and near(mc["path_length"], 4.3, 0.02)
               and near(mc["speed"]["mean"], 2.804, 0.01)
               and near(mcw["net_displacement_length"], 5.16, 0.03)
               and all(near(v, 1.2, 1e-3) for v in wres["units"]["object_scale"])
               and wres["units"]["meter_assumption"] is False,
               "walk root motion matches P0 armature/world scale-1.2 separation and Forward speed")
        report(wres["source_snapshot"] is not None
               and wres["source_snapshot"]["measurement"] == "decoded_source_keys"
               and wres["source_snapshot"]["units"]["assumed_meter"] is False
               and wres["source_snapshot"]["root_channels"]["B_MoveControl_01"]["present"],
               "raw source snapshot remains distinct from armature/world live measurement")
        report(wres["skeletal_motion"]["reference_bone"] == "Bip01 Pelvis"
               and wres["skeletal_motion"]["reference_armature"] is not None
               and wres["skeletal_motion"]["pelvis_relative_to_root"] is not None,
               "skeletal/reference motion is measured separately from travel channels")
        report(wres["loop_continuity"]["seam_status"] == "open_seam"
               and wres["loop_continuity"]["max_bone_position_gap_armature"] > 4.0
               and near(wres["loop_continuity"]["travel_carrier_net_displacement_armature"][1],
                        -4.3, 0.03),
               "walk loop seam reflects measured root travel, not name-based assumptions")
        wev = wres["events"]
        report(wev["loaded"] and wev["event_count"] == 19 and wev["phase_count"] == 8
               and wev["phase_b_complete_0_3"] and wev["events_beyond_duration"] >= 1
               and all(not e["semantics_known"] for e in wev["raw_events"])
               and any(e["ends_after_duration"] for e in wev["raw_events"])
               and all(p["a_semantics"] == "unknown" and "candidate" in p["b_semantics"]
                       for p in wev["raw_phases"]),
               "walk events/phases match P0 raw counts, beyond-duration windows and unknown semantics")
        walign = wres["contacts"]["event_alignment"]
        report(walign["contradictions"] > 0 and walign["checked_count"] > 0
               and any(str(item["legacy_label_check"]).startswith("contradicts_")
                       for item in walign["items"]),
               "walk event windows expose measured contradictions with legacy labels")

        # In-place turn clips: yaw in Bip01 with no B_MoveControl_01 travel.
        turn_l = load("cd_rd_horse_basic_00_00_nor_std_turn_l_90_00")
        turn_r = load("cd_rd_horse_basic_00_00_nor_std_turn_r_90_00")
        turn_l180 = load("cd_rd_horse_basic_00_00_nor_std_turn_l_180_00")
        report(turn_l[0] and turn_r[0] and turn_l180[0],
               "Ibex in-place turn clips are available")
        if turn_l[0] and turn_r[0] and turn_l180[0]:
            def yaw_of(result):
                orient = (result["root_motion"]["travel_carriers"]["Bip01"]["armature"]
                          .get("orientation") or {})
                return orient.get("effective_yaw_deg")
            lres, rres, l180 = turn_l[2], turn_r[2], turn_l180[2]
            report(lres["root_motion"]["selected_carrier"] == "Bip01"
                   and rres["root_motion"]["selected_carrier"] == "Bip01"
                   and lres["root_motion"]["legacy_travels_rule"] is False
                   and near(lres["root_motion"]["travel_carriers"]["B_MoveControl_01"]
                            ["armature"]["net_displacement_length"], 0.0, 1e-6)
                   and near(yaw_of(lres), 90.0, 2.0) and near(yaw_of(rres), -90.0, 2.0)
                   and abs(abs(yaw_of(l180)) - 180.0) < 3.0,
                   "turn-in-place clips measure Bip01 yaw +/-90/180 without MoveControl travel")
            report(lres["contacts"]["available_bones"]
                   and lres["contacts"]["left_right"] is not None
                   and lres["contacts"]["left_right"]["alternation_ratio"] > 0.2
                   and any(f["contact_interval_count"] > 0
                           for f in lres["contacts"]["feet"].values()),
                   "in-place turn foot contacts and gait synchronization are measured in world space")

        trot = load("cd_rd_prh_00_00_nor_move_trot_f_step3_00")
        if trot[0]:
            tres = trot[2]
            talign = tres["contacts"]["event_alignment"]
            type_classes = {}
            for item in talign["items"]:
                measured = item.get("measured")
                if measured:
                    type_classes.setdefault(item["type"], []).append(
                        measured.get("relative_speed_class"))
            low_swing = any(c == "below_clip_median_speed"
                            for t in (2, 3) for c in type_classes.get(t, []))
            high_planted = any(c == "above_clip_median_speed"
                               for t in (4, 5) for c in type_classes.get(t, []))
            report(tres["events"]["phase_b_complete_0_3"]
                   and tres["contacts"]["available_bones"]
                   and all(f["contact_interval_count"] >= 1 for f in tres["contacts"]["feet"].values())
                   and talign["contradictions"] > talign["consistent"],
                   "trot contact intervals are detected and legacy event labels mostly contradict motion")
            report(low_swing and high_planted,
                   "trot reproduces P0 reversal: types 2/3 low-speed, types 4/5 high-speed windows")

        gallop = load("cd_rd_prh_00_00_nor_move_gallop_f_step3_00")
        if gallop[0]:
            gres = gallop[2]
            gmc = gres["root_motion"]["travel_carriers"]["B_MoveControl_01"]["armature"]
            report(near(gmc["net_displacement"][1], -13.127, 0.05)
                   and near(gmc["path_length"], 13.127, 0.05)
                   and abs((gres["root_motion"]["travel_carriers"]["Bip01"]["armature"]
                            ["orientation"] or {}).get("effective_yaw_deg", 999)) < 2.0
                   and gres["events"]["events_beyond_duration"] >= 1,
                   "gallop forward displacement/yaw and sparse beyond-duration events match P0 reference")

        # Blend parameter relations across the locomotion examples.
        blend_clips = [
            "cd_rd_prh_00_00_nor_move_walk_f_step3_00",
            "cd_rd_prh_00_00_nor_move_walk_f_l_step3_00",
            "cd_rd_prh_00_00_nor_move_walk_f_r_step3_00",
            "cd_rd_prh_00_00_nor_move_walk_l_l_step3_00",
            "cd_rd_prh_00_00_nor_move_walk_r_r_step3_00",
            "cd_rd_prh_00_00_nor_move_trot_f_step3_00",
            "cd_rd_prh_00_00_nor_move_trot_f_l_step3_00",
            "cd_rd_prh_00_00_nor_move_trot_f_r_step3_00",
            "cd_rd_prh_00_00_nor_move_canter_f_step3_00",
            "cd_rd_prh_00_00_nor_move_canter_f_l_step3_00",
            "cd_rd_prh_00_00_nor_move_canter_f_r_step3_00",
            "cd_rd_prh_00_00_nor_move_gallop_f_step3_00",
            "cd_rd_prh_00_00_nor_move_gallop_f_l_step3_00",
            "cd_rd_prh_00_00_nor_move_gallop_f_r_step3_00",
        ]
        observations = []
        clip_features = {}
        for suffix in blend_clips:
            name, action, result = load(suffix)
            if result is None:
                continue
            obs = by_blend_name(result["blend_parameters"]["observations"],
                                "/locomotion.motionblending")
            if not obs:
                # Add provenance may not have been attached if load path short-circuited;
                # result already carries stored observations from clipdata attachment.
                continue
            chosen = obs[0]
            chosen = dict(chosen)
            chosen["measured_features"] = result["blend_parameters"]["features"]
            chosen["clip"] = suffix
            observations.append(chosen)
            clip_features[suffix] = result["blend_parameters"]["features"]
        report(len(observations) >= 12
               and all(set(o["named_parameters"]) >= {"right", "forward", "turning"}
                       for o in observations),
               f"locomotion metadata provides Right/Forward/TurningSpeed for {len(observations)} real clips")
        relations = motion.analyze_blend_relations(observations, observations[0]["measured_features"]
                                                   if observations else {})
        corr = {(c["dimension"]): c for c in relations["correlations"]}
        fwd = corr.get("forward")
        turn = corr.get("turning")
        right = corr.get("right")
        report(fwd is not None and near(fwd["pearson_r"], 1.0, 0.15)
               and fwd["count"] >= 12,
               "Forward parameter correlates with measured armature path speed across real clips")
        report(turn is not None and abs(turn["pearson_r"]) > 0.95
               and turn["count"] >= 12
               and all(abs(((o["named_parameters"].get("turning") or 0.0) /
                            (o["measured_features"].get("yaw_rate_rad_s") or 1e-9)) + 1.0) < 0.15
                       for o in observations
                       if abs(o["named_parameters"].get("turning") or 0.0) > 0.1),
               "TurningSpeed parameter magnitude/sign relates to measured yaw rate (opposite sign convention)")
        report(right is not None and right["pearson_r"] is not None
               and right["pearson_r"] > 0.8
               and right["count"] >= 12
               and right["feature"] == "local_right_speed",
               "Right parameter correlates with measured local-frame lateral velocity")
        report(any("not verified in game runtime" in (h.get("basis", "") + h.get("statement", ""))
                   for h in relations["evidence"]["hypotheses"])
               and any("runtime" in item for item in relations["evidence"]["undecoded"])
               and relations["features"]["basis_note"].startswith("armature-local axes"),
               "blend relation keeps measured comparison separate from runtime hypothesis")
        report(all(obs["dimensions"] == ["MovingSpeedRightInLocal", "MovingSpeedForwardInLocal",
                                         "TurningSpeed"]
                   for obs in observations[:3]),
               "verified locomotion dimensions remain Right/Forward/TurningSpeed")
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
