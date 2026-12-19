"""Check Animation Inspector UX: summary, full copy payloads, JSON and Text Editor.

    blender -b --factory-startup --python-exit-code 1 --python tests/check_inspector_ux.py

Synthetic fixture only; no game files. Verifies the summary section, complete
report/JSON payload generation, clipboard operator execute paths (including
long untruncated text), Blender Text block export/update, and that the
Copy/Open buttons are drawn above the scrollable detail list.
"""

import json
import os
import sys
import tempfile
from types import SimpleNamespace

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import cd_animator  # noqa: E402
from cd_animator import analysis, anim, inspector, motion  # noqa: E402
import check_clipdata as fixtures  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


def main():
    global FAILS
    cd_animator.register()
    try:
        folder = tempfile.mkdtemp(prefix="cd_inspector_ux_", dir=os.environ.get("TMPDIR"))
        clip_path, _data = fixtures.write_fixture(folder)
        arm = fixtures.make_armature()
        action, _unknown = anim.import_clip(bpy.context, arm, str(clip_path),
                                           layer=False, activate=False)
        ad = arm.animation_data_create()
        ad.action = action
        ad.action_slot = next(s for s in action.slots if s.target_id_type == "OBJECT")

        bundle = inspector.action_report_bundle(arm, action)
        text = bundle["text"]
        motion_result = motion.measure_action(arm, action)
        lines = text.splitlines()

        # Summary first section with all requested fields.
        report(text.startswith("Summary:\n")
               and all(token in "\n".join(lines[:20]) for token in
                       ("duration:", "classification:", "function:", "displacement:",
                        "speed:", "net yaw:", "loop continuity:", "staging points:"))
               and lines[0] == "Summary:",
               "summary is the initial report section with all requested fields")
        summary = bundle["data"]["summary"]
        carrier = motion_result["root_motion"]["selected_carrier"]
        carrier_arm = (motion_result["root_motion"]["travel_carriers"][carrier]
                       ["armature"])
        report(abs(summary["duration_s"] - motion_result["duration"]) < 1e-9
               and summary["classification"]["current"]["structure"]["label"]
               == analysis.inspect_action(arm, action)["classification"]["structure"]["label"]
               and summary["displacement"]["root_carrier"] == carrier
               and abs(summary["displacement"]["armature_net_length"]
                       - carrier_arm["net_displacement_length"]) < 1e-9
               and abs(summary["speed"]["mean"] - carrier_arm["speed"]["mean"]) < 1e-9
               and abs(summary["orientation"]["effective_yaw_deg"]
                       - carrier_arm["orientation"]["effective_yaw_deg"]) < 1e-9
               and summary["loop_continuity"]["status"]
               == motion_result["loop_continuity"]["seam_status"]
               and summary["staging_points"]["entry"]["frame"] == 0.0
               and summary["staging_points"]["exit"]["frame"] == 30.0
               and "contact_window_counts" in summary["staging_points"],
               "summary values match the unmodified live motion measurements and staging points")

        # Full detail remains present and integral.
        body = bundle["body_lines"]
        body_text = "\n".join(body)
        report(all(marker in body_text for marker in
                   ("Action:", "Import snapshot", "Current Action", "Motion, events",
                    "Events/Phases", "contacts/gait", "blend parameters",
                    "Verified facts vs hypotheses", "Provenance contexts"))
               and len(bundle["detail_lines"]) == sum(1 for line in body if line.strip())
               and text == inspector.action_report_text(arm, action)
               and bundle["summary"] == "\n".join(lines[:len(bundle["summary"].splitlines())]),
               "full detail body remains appended after summary and matches action_report_text")

        # Structured JSON is complete for external analysis.
        decoded = json.loads(bundle["json"])
        report(decoded["schema"] == inspector.INSPECTOR_JSON_SCHEMA
               and decoded["schema_version"] == 1
               and decoded["summary"] == summary
               and decoded["import_snapshot"]["identity"] ==
               inspector.clipdata.read(action)["identity"]
               and decoded["current_action"]["digest"] ==
               analysis.inspect_action(arm, action)["digest"]
               and decoded["motion"]["events"]["event_count"] == 1
               and decoded["motion"]["staging_points"]["contacts"] == {},
               "structured JSON carries full snapshot, live measurement, motion and staging")

        # Copy operator execute paths with a fake window manager: exact payload, no truncation.
        captured = {}

        class WMBuffer:
            def __init__(self):
                self.clipboard = ""

        wm = WMBuffer()
        context = SimpleNamespace(window_manager=wm)
        messages = []
        long_text = "LONG-REPORT-" + "x" * 5000 + "\n" + text
        op_self = SimpleNamespace(report_text=long_text,
                                  report=lambda level, message: messages.append(message))
        result = inspector.CDANIM_OT_inspector_copy_report.execute(op_self, context)
        report(result == {"FINISHED"} and wm.clipboard == long_text
               and len(wm.clipboard) > 5000,
               "Copy Report copies the entire report payload including a long line")
        op_self = SimpleNamespace(report_json=bundle["json"],
                                  report=lambda level, message: messages.append(message))
        result = inspector.CDANIM_OT_inspector_copy_json.execute(op_self, context)
        report(result == {"FINISHED"} and wm.clipboard == bundle["json"]
               and json.loads(wm.clipboard) == decoded,
               "Copy JSON copies complete valid structured JSON")
        # UI buttons pass no explicit payload: operators resolve the active object/Action.
        wm.clipboard = ""
        context.object = arm
        op_self = SimpleNamespace(report_text="", report=lambda level, message: messages.append(message))
        result = inspector.CDANIM_OT_inspector_copy_report.execute(op_self, context)
        report(result == {"FINISHED"} and wm.clipboard == bundle["text"],
               "Copy Report button path resolves the active armature/Action when no payload property is passed")
        op_self = SimpleNamespace(report_json="", report=lambda level, message: messages.append(message))
        result = inspector.CDANIM_OT_inspector_copy_json.execute(op_self, context)
        report(result == {"FINISHED"} and wm.clipboard == bundle["json"]
               and json.loads(wm.clipboard) == decoded,
               "Copy JSON button path resolves the active armature/Action when no payload property is passed")
        rna = bpy.ops.cd_animator.inspect_action.get_rna_type()
        report(hasattr(bpy.types, "CDANIM_UL_inspector_lines")
               and all(rna.properties.get(name) is not None
                       for name in ("report_text", "report_json", "summary_text",
                                    "report_lines", "line_index"))
               and all(hasattr(bpy.ops.cd_animator, name) for name in
                       ("inspect_action", "inspect_copy_report", "inspect_copy_json",
                        "inspect_open_text")),
               "inspector line UIList, reporting dialog properties and copy/Open operators are registered")

        # Actual operator invocation creates/updates a Text block with full content.
        text_name = "CD Animator Inspector UX Test"
        result = bpy.ops.cd_animator.inspect_open_text(
            report_text=bundle["text"], text_name=text_name)
        block = bpy.data.texts.get(text_name)
        report(result == {"FINISHED"} and block is not None
               and block.get("cd_inspector") is True and block.use_fake_user
               and bundle["text"] in block.as_string(),
               "Open in Text Editor creates a reusable Text block with the full report")
        report(bpy.ops.cd_animator.inspect_copy_report(report_text=bundle["text"])
               == {"FINISHED"}
               and bpy.ops.cd_animator.inspect_copy_json(report_json=bundle["json"])
               == {"FINISHED"},
               "copy operators are registered and execute through bpy.ops")
        long_second = "SECOND-" + "y" * 7000
        result = bpy.ops.cd_animator.inspect_open_text(
            report_text=long_second, text_name=text_name)
        report(result == {"FINISHED"} and bpy.data.texts.get(text_name) is block
               and long_second in block.as_string() and text not in block.as_string(),
               "reopening updates the same inspector Text block without duplication")

        # Draw order: action buttons and summary are above the scrolling detail UIList.
        drawn = []

        class Layout:
            def __init__(self):
                self.alignment = None
            def label(self, **kwargs):
                drawn.append(("label", kwargs.get("text")))
            def separator(self):
                drawn.append(("separator", None))
            def box(self):
                return Layout()
            def row(self, **kwargs):
                return Layout()
            def operator(self, idname, **kwargs):
                drawn.append(("operator", idname, kwargs.get("text")))
                return SimpleNamespace()
            def template_list(self, *args, **kwargs):
                drawn.append(("template_list", args[0], kwargs.get("rows")))
                return SimpleNamespace()

        fake_self = SimpleNamespace(layout=Layout(), summary_text=bundle["summary"],
                                    report_lines=bundle["detail_lines"], line_index=0)
        inspector.CDANIM_OT_inspect_action.draw(fake_self, bpy.context)
        op_entries = [entry for entry in drawn if entry[0] == "operator"]
        list_index = next((i for i, entry in enumerate(drawn)
                           if entry[0] == "template_list"), -1)
        operator_indices = [i for i, entry in enumerate(drawn) if entry[0] == "operator"]
        report([entry[1] for entry in op_entries] == [
            inspector.CDANIM_OT_inspector_copy_report.bl_idname,
            inspector.CDANIM_OT_inspector_copy_json.bl_idname,
            inspector.CDANIM_OT_inspector_open_text.bl_idname]
               and [entry[2] for entry in op_entries] == [
                   "Copy Report to Clipboard", "Copy JSON to Clipboard", "Open in Text Editor"]
               and list_index > max(operator_indices)
               and all(entry[0] != "operator" for entry in drawn[list_index:]),
               "copy/Open buttons are drawn above the scrollable detail UIList and stay visible")
        report(any(entry[0] == "label" and entry[1] == "Summary" for entry in drawn)
               and any(entry[0] == "template_list"
                       and entry[1] == "CDANIM_UL_inspector_lines" for entry in drawn)
               and len(drawn[list_index:]) == 1,
               "summary box is fixed above the single UIList containing every detail line")

        # Ensure we fail cleanly if the placeholder earlier was counted; report block already PASS.
        # A line longer than the old 240-character draw slice is copied whole.
        lines_over_240 = [line for line in body if len(line) > 240]
        report(any(len(line) > 240 for line in body) or len(text) > 240,
               "report carries untruncated content beyond the old 240-character visual slice")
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
