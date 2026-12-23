"""Check M4 Creature Browser provenance contexts, combinable filters and detail text.

    blender -b --factory-startup --python-exit-code 1 --python tests/check_browser_provenance.py
"""

import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cd_animator  # noqa: E402
from cd_animator import creature_browser, inspector  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


def contexts():
    character = {"name": "Animal_AlpineIbex_10", "source": "Base", "key": 1002315}
    return [
        {
            "clip_path": "a/clip",
            "context": {"kind": "character_record", "character": character,
                        "package": "CD_R0001_Horse", "package_slot": "DefaultUpperMain",
                        "root_chart": "actionchart/bin__/upperaction/d.paac",
                        "skeleton": "rig.pab"},
            "references": {"direct_nodes": [{"chart": "d.paac", "node": 1, "action_key": 11}],
                           "included_nodes": [], "blends": []},
            "compatibility": {"skeleton": "rig.pab", "status": "compatible"},
        },
        {
            "clip_path": "a/clip",
            "context": {"kind": "character_record", "character": character,
                        "package": "CD_R0001_Horse", "package_slot": "RideOnHorse",
                        "root_chart": "actionchart/bin__/upperaction/r.paac",
                        "skeleton": "rig.pab"},
            "references": {"direct_nodes": [],
                           "included_nodes": [{"chart": "inc.paac", "node": 4, "action_key": 12,
                                               "via": ["r.paac", "inc.paac"]}],
                           "blends": []},
            "compatibility": {"skeleton": "rig.pab", "status": "compatible"},
        },
        {
            "clip_path": "a/clip",
            "context": {"kind": "character_record", "character": character,
                        "package": "CD_R0001_Horse", "package_slot": "RideOnHorse",
                        "root_chart": "actionchart/bin__/upperaction/r.paac",
                        "skeleton": "rig.pab"},
            "references": {"direct_nodes": [], "included_nodes": [],
                           "blends": [{"blend": "character/binary/motionblending/horse/locomotion.motionblending",
                                       "slot": 3, "example_indices": [10],
                                       "examples": [{"index": 10, "parameters": [0.0, 2.8, -2.05]}],
                                       "via": [{"chart": "r.paac", "node": 2, "field": "blend_index_a"}]}]},
            "compatibility": {"skeleton": "rig.pab", "status": "compatible"},
        },
    ]


def main():
    cd_animator.register()
    try:
        ctxs = contexts()
        slots, kinds = creature_browser.provenance_summary(ctxs)
        report(slots == ["DefaultUpperMain", "RideOnHorse"],
               "multiple package slots are retained for one clip")
        report(kinds == ["Direct", "Included Chart", "Motion Blend"],
               "Direct, Included Chart and Motion Blend are distinguished")
        report(len(creature_browser.contexts_for_slot(ctxs, "DefaultUpperMain")) == 1
               and len(creature_browser.contexts_for_slot(ctxs, "RideOnHorse")) == 2,
               "slot selection preserves every matching context")
        report(creature_browser.clip_visible(ctxs) is True
               and creature_browser.clip_visible(ctxs, slot_filter="DefaultUpperMain") is True
               and creature_browser.clip_visible(ctxs, slot_filter="RideOnHorse") is True,
               "no filter shows every context")
        report(creature_browser.clip_visible(ctxs, slot_filter="DefaultUpperMain",
                                             show_direct=True, show_included=False,
                                             show_blend=False) is True
               and creature_browser.clip_visible(ctxs, slot_filter="RideOnHorse",
                                                 show_direct=True, show_included=False,
                                                 show_blend=False) is False,
               "slot and reference-kind filters combine exactly")
        report(creature_browser.clip_visible(ctxs, show_direct=False, show_included=True,
                                             show_blend=False) is True
               and creature_browser.clip_visible(ctxs, show_direct=False, show_included=False,
                                                 show_blend=True) is True
               and creature_browser.clip_visible(ctxs, show_direct=False, show_included=False,
                                                 show_blend=False) is False,
               "reference-kind toggles combine without making exclusive assumptions")
        report(creature_browser.clip_visible([], candidates=True, show_candidates=True) is True
               and creature_browser.clip_visible([], candidates=True, show_candidates=False) is False
               and creature_browser.clip_visible(ctxs, candidates=True, show_candidates=True) is True,
               "folder candidates stay separate and can be hidden")
        props = bpy.ops.cd_animator.creature_browser.get_rna_type().properties
        report(all(props.get(name) is not None for name in ("slot_filter", "show_direct", "show_included",
                                                            "show_blend", "show_additive", "show_unverified",
                                                            "show_candidates", "show_provenance",
                                                            "show_analysis", "count_direct", "count_included",
                                                            "count_blend")),
               "Creature Browser exposes combinable filters and collapsible details")
        row_props = creature_browser.CDANIM_PG_creature_browser_row.bl_rna.properties
        report(all(name in row_props for name in ("kinds", "slots", "direct", "included", "blend")),
               "clip rows carry kinds, slots and reference flags")
        fake = type("Fake", (), {"_slot_options": ["DefaultUpperMain", "RideOnHorse"]})()
        items = creature_browser._slot_items(fake, bpy.context)
        report([item[0] for item in items] == ["", "DefaultUpperMain", "RideOnHorse"],
               "package-slot enum offers All plus the record slots")
        lines = "\n".join(inspector.provenance_lines(ctxs, {
            "character/binary/motionblending/horse/locomotion.motionblending": {
                "dimensions": [{"name": "MovingSpeedRightInLocal"}],
                "parameter_min_max": [-14.0, 14.0], "example_count": 114}}))
        report("slot DefaultUpperMain" in lines and "slot RideOnHorse" in lines
               and "direct nodes:" in lines and "included references:" in lines
               and "motion blends:" in lines and "locomotion.motionblending slot 3" in lines
               and "dimensions [MovingSpeedRightInLocal]" in lines,
               "detail text lists every context, include chain and motion blend parameters")
        warning_ctx = [{
            "context": {"character": {"name": "Animal_Blacktail_Rattlesnake_Wild_32402",
                                      "source": "dlc_01", "key": 32402},
                        "package": "CD_NeutralCreature_Run_Cobra",
                        "package_slot": "DefaultUpperMain", "root_chart": "a/cobra.paac"},
            "references": {"direct_nodes": [{"chart": "a/cobra.paac", "node": 1}],
                           "included_nodes": [], "blends": []},
            "compatibility": {"status": "compatible",
                              "reason": "1/19 tracks not in rig; 1 animated bone skipped on import"},
        }]
        warning_lines = "\n".join(inspector.provenance_lines(warning_ctx))
        report("compatibility: compatible [verified] (1/19 tracks not in rig; "
               "1 animated bone skipped on import)" in warning_lines,
               "compatible partial-track warning is shown in provenance details")
        additive = [{"context": {"character": {"name": "One", "source": "Base", "key": 1},
                                 "package": "P", "package_slot": "DefaultUpperMain",
                                 "root_chart": "a/x.paac"},
                     "references": {"direct_nodes": [{"chart": "a/x.paac", "node": 0}],
                                    "included_nodes": [{"chart": "basic_upper_additiveset.paac",
                                                        "node": 1, "via": ["a/x.paac", "basic_upper_additiveset.paac"]}],
                                    "blends": []},
                     "compatibility": {"status": "compatible"}}]
        report(creature_browser.clip_visible(additive, show_direct=True, show_included=True,
                                             show_blend=False) is True
               and "included references:" in "\n".join(inspector.provenance_lines(additive)),
               "additive-set inclusion remains an explicit Included Chart context")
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
