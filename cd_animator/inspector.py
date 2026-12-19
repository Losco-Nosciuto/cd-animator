"""Readable inspection summaries for imported Actions.

The inspector shows the import snapshot (source clip metadata measured at
import), the live measurement of the current Action curves, and every stored
provenance context without conflating facts, hypotheses and unresolved data.
"""

from __future__ import annotations

import json

import bpy
from bpy.props import CollectionProperty, IntProperty, StringProperty

from . import analysis, clipdata, motion

INSPECTOR_JSON_SCHEMA = "cdanim.inspection"
INSPECTOR_JSON_VERSION = 1
DEFAULT_TEXT_NAME = "CD Animator Inspector"


def _component_lines(classification):
    if not classification:
        return []
    facts = classification.get("facts", {})
    structure = classification.get("structure", {})
    function = classification.get("function", {})
    lines = [
        f"  structure: {structure.get('label', 'Unknown')} "
        f"[{structure.get('evidence_level', 'unknown')}] "
        f"keyed={facts.get('keyed_channels')} variable={facts.get('variable_channels')} "
        f"constant={facts.get('constant_channels')} offset={facts.get('constant_offset_channels')}",
        f"  function: {function.get('label', 'Unknown')} "
        f"[{function.get('evidence_level', 'unknown')}]",
    ]
    basis = function.get("basis") or structure.get("basis") or []
    if basis:
        lines.append("  basis: " + "; ".join(str(x) for x in basis))
    roots = facts.get("root_channels") or []
    if roots:
        lines.append("  root channels: " + ", ".join(roots))
    regions = facts.get("regions") or {}
    if regions:
        parts = [f"{name}={len(row.get('variable') or [])}/{len(row.get('keyed') or [])}"
                 for name, row in sorted(regions.items())]
        lines.append("  regions (deduced, variable/keyed): " + ", ".join(parts))
    return lines


component_lines = _component_lines


def _n(value, digits=3):
    if value is None:
        return "?"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return str(value)


def _vec_text(value, digits=3):
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        return "?"
    return "(" + ", ".join(_n(float(v), digits) for v in value[:3]) + ")"


def _metrics_brief(metrics, *, space_label=None):
    if not metrics:
        return "none"
    orient = metrics.get("orientation") or {}
    parts = [
        f"net {_vec_text(metrics.get('net_displacement'))} (len {_n(metrics.get('net_displacement_length'))})",
        f"path {_n(metrics.get('path_length'))}",
        f"mean/max speed {_n((metrics.get('speed') or {}).get('mean'))}/{_n((metrics.get('speed') or {}).get('max'))}",
    ]
    if orient:
        parts.append(f"net rot {_n(orient.get('net_rotation_deg'), 2)}°")
        parts.append(f"accum rot {_n(orient.get('accumulated_3d_rotation_deg'), 2)}°")
        if "effective_yaw_deg" in orient:
            parts.append(f"yaw {_n(orient.get('effective_yaw_deg'), 2)}°")
    if space_label:
        parts.insert(0, space_label)
    return " · ".join(parts)


def source_motion_lines(motion_info):
    """Readable raw source-key motion summary for on-demand clip analysis."""
    lines = []
    if not isinstance(motion_info, dict):
        return ["  source motion: unavailable"]
    if motion_info.get("error"):
        return [f"  source motion unavailable: {motion_info['error']}"]
    units = motion_info.get("units", {})
    lines.append(f"  source raw space: {motion_info.get('measurement')} "
                 f"· units: {units.get('space', 'source key units')} "
                 f"· meter assumption: {_n(units.get('assumed_meter', False))}")
    roots = motion_info.get("root_channels", {})
    for name, data in roots.items():
        if not data.get("present"):
            lines.append(f"  source root {name}: no decoded root keys")
        else:
            lines.append(f"  source root {name}: rot_keys={data.get('rotation_keys')} "
                         f"pos_keys={data.get('position_keys')} · "
                         + _metrics_brief(data.get("metrics")))
    seam = motion_info.get("loop_seam_raw") or {}
    lines.append(f"  source raw seam: max position gap {_n(seam.get('max_position_gap_source_units'))} "
                 f"source units · max rotation gap {_n(seam.get('max_rotation_gap_deg'), 2)}° "
                 f"· keyed tracks {seam.get('keyed_tracks')}")
    evidence = motion_info.get("evidence", {})
    for item in evidence.get("verified", [])[:2]:
        lines.append(f"  source verified: {item}")
    for item in evidence.get("undecoded", [])[:3]:
        lines.append(f"  source undecoded/unknown: {item}")
    return lines


def motion_lines(result, limit=6):
    """Readable diagnostic lines for motion, events, contacts and blends."""
    if not isinstance(result, dict):
        return ["  motion inspection unavailable"]
    lines = []
    units = result.get("units", {})
    lines.append("  spaces/units (no implicit metre conversion, no source recompute):")
    lines.append("    source clip keys: raw decoded key units; snapshot in Action: "
                 + ("yes" if (units.get("source_clip_units") or {}).get("raw_snapshot_available") else "no/legacy"))
    lines.append("    pose-basis curves: " + str((units.get("pose_basis_curve_values") or {}).get("label")))
    lines.append("    armature-local: " + str((units.get("armature_local") or {}).get("label")))
    lines.append("    Blender world: " + str((units.get("blender_world") or {}).get("label")))
    lines.append(f"    object scale {_vec_text(units.get('object_scale'))} · location "
                 f"{_vec_text(units.get('object_location'))} · up axis {_vec_text(units.get('up_axis'))} "
                 f"· meter assumption {_n(units.get('meter_assumption', False))} "
                 f"· source ref_scale {units.get('source_ref_scale')} applied "
                 f"{_n(units.get('source_ref_scale_applied', False))}")
    src = result.get("source_snapshot")
    if isinstance(src, dict):
        lines.append("  source snapshot raw root channels:")
        for name, data in (src.get("root_channels") or {}).items():
            if data.get("present"):
                lines.append(f"    {name}: " + _metrics_brief(data.get("metrics")))
    root = result.get("root_motion", {})
    lines.append(f"  root motion: legacy travels rule {_n(root.get('legacy_travels_rule'))} "
                 f"· selected carrier {root.get('selected_carrier')} "
                 f"· missing {root.get('missing_root_bones') or []}")
    for name, data in (root.get("travel_carriers") or {}).items():
        if not data.get("present"):
            lines.append(f"    {name}: not in armature")
            continue
        curve_m = data.get("source_curve_metrics")
        if curve_m:
            lines.append(f"    {name} pose-basis source-key values: " + _metrics_brief(curve_m))
        lines.append(f"    {name} armature-local: " + _metrics_brief(data.get("armature")))
        lines.append(f"    {name} Blender world: " + _metrics_brief(data.get("world")))
    local_vel = root.get("local_velocity_armature")
    if local_vel:
        lines.append(f"    local body-frame velocity: forward {_n(local_vel.get('mean_forward_speed'))} "
                     f"u/s · right {_n(local_vel.get('mean_right_speed'))} u/s "
                     f"(coordinate convention: {local_vel.get('basis_note')})")
    skel = result.get("skeletal_motion", {})
    lines.append(f"  skeletal motion: reference bone {skel.get('reference_bone')}")
    if skel.get("reference_armature"):
        lines.append("    reference armature-local: " + _metrics_brief(skel["reference_armature"]))
    if skel.get("reference_world"):
        lines.append("    reference Blender world: " + _metrics_brief(skel["reference_world"]))
    if skel.get("pelvis_relative_to_root"):
        lines.append("    pelvis relative to root Bip01: "
                     + _metrics_brief(skel["pelvis_relative_to_root"]))
    loop = result.get("loop_continuity", {})
    lines.append(f"  loop continuity: {loop.get('seam_status')} "
                 f"· max pose gap {_n(loop.get('max_bone_position_gap_armature'))} armature units "
                 f"({loop.get('max_bone_position_gap_bone')}) · max rotation gap "
                 f"{_n(loop.get('max_bone_rotation_gap_deg'), 2)}° ({loop.get('max_bone_rotation_gap_bone')}) "
                 f"· world seam velocity jump {_n(loop.get('seam_velocity_jump_world'))} units/s")
    staging = result.get("staging_points")
    if isinstance(staging, dict):
        entry = staging.get("entry") or {}
        exit_ = staging.get("exit") or {}
        lines.append("  staging points (derived read-only; no runtime anchor/controller): "
                     f"entry frame {_n(entry.get('frame'))} ({_n(entry.get('time_s'))} s) "
                     f"root armature {_vec_text(entry.get('root_position_armature'))} "
                     f"world {_vec_text(entry.get('root_position_world'))} · "
                     f"exit frame {_n(exit_.get('frame'))} ({_n(exit_.get('time_s'))} s) "
                     f"root armature {_vec_text(exit_.get('root_position_armature'))} "
                     f"world {_vec_text(exit_.get('root_position_world'))}")
        for bone, intervals in (staging.get("contacts") or {}).items():
            if intervals:
                first = intervals[0]
                last = intervals[-1]
                lines.append(f"    {bone} contact points: {len(intervals)} windows · first "
                             f"{_n(first.get('begin_s'))}..{_n(first.get('end_s'))} s at "
                             f"{_vec_text(first.get('begin_position_world'))}.."
                             f"{_vec_text(first.get('end_position_world'))} world · last "
                             f"{_n(last.get('begin_s'))}..{_n(last.get('end_s'))} s")
    events = result.get("events", {})
    lines.append(f"  Events/Phases (raw cd_meta, loaded={_n(events.get('loaded'))}): "
                 f"events {events.get('event_count')} · beyond duration {events.get('events_beyond_duration')} "
                 f"· degenerate {events.get('degenerate_event_count')} "
                 f"· unknown types {events.get('unknown_type_event_count')} "
                 f"· phases {events.get('phase_count')} · phase b values {events.get('phase_b_values')} "
                 f"(complete 0..3 {_n(events.get('phase_b_complete_0_3'))}; semantics unknown/candidate)")
    for item in events.get("raw_events", [])[:3]:
        lines.append(f"    event type {item.get('type')} [{item.get('legacy_label')}, "
                     f"semantics {item.get('semantic_status')}] "
                     f"{_n(item.get('begin_s'))}..{_n(item.get('end_s'))} s"
                     + (" · beyond duration" if item.get("beyond_duration") else "")
                     + (" · degenerate" if item.get("degenerate_full_duration") else ""))
    contacts = result.get("contacts", {})
    lines.append(f"  contacts/gait (world space; heuristic speed/height thresholds): "
                 f"bones {contacts.get('available_bones')} · thresholds "
                 f"{contacts.get('thresholds', {}).get('speed_threshold_world_units_per_s')} u/s "
                 f"or {contacts.get('thresholds', {}).get('relative_speed_fraction_of_foot_median')}×foot median, "
                 f"{contacts.get('thresholds', {}).get('height_tolerance_world_units')} u")
    for name, data in (contacts.get("feet") or {}).items():
        lines.append(f"    {name}: intervals {data.get('contact_interval_count')} · duty "
                     f"{_n(data.get('duty_factor'))} · height range {_n(data.get('height_range'))} "
                     f"· median/max speed {_n(data.get('median_speed'))}/{_n(data.get('max_speed'))}")
    lr = contacts.get("left_right")
    if lr:
        lines.append(f"    gait L/R: both {_n(lr.get('both_contact_fraction'))} · alternation ratio "
                     f"{_n(lr.get('alternation_ratio'))} · corr0 {_n(lr.get('contact_correlation_at_zero'))} "
                     f"· best lag {lr.get('best_lag_frames')} frames "
                     f"(corr {_n(lr.get('best_lag_correlation'))})")
    alignment = contacts.get("event_alignment") or {}
    lines.append(f"    event alignment: checked {alignment.get('checked_count')} · consistent "
                 f"{alignment.get('consistent')} · contradictions {alignment.get('contradictions')} "
                 f"· unknown semantics {alignment.get('unknown_semantics')}")
    contradictions = [item for item in alignment.get("items", [])
                      if str(item.get("legacy_label_check")).startswith("contradicts_")][:3]
    for item in contradictions:
        measured = item.get("measured") or {}
        lines.append(f"      contradiction type {item.get('type')} ({item.get('legacy_label')}): "
                     f"measured relative speed {measured.get('relative_speed_class')} "
                     f"(median {_n(measured.get('median_speed'))} vs clip median "
                     f"{_n(measured.get('overall_median_speed'))})")
    blend = result.get("blend_parameters", {})
    observations = blend.get("observations") or []
    lines.append(f"  blend parameters (Right/Forward/TurningSpeed): {len(observations)} observations "
                 f"· correlations {len(blend.get('correlations') or [])} (deduced relation, runtime use unverified)")
    for obs in observations[:limit]:
        named = obs.get("named_parameters") or {}
        lines.append(f"    {str(obs.get('blend')).rsplit('/', 1)[-1]} slot {obs.get('slot')} "
                     f"example {obs.get('example_index')} dims {obs.get('dimensions')} "
                     f"· Right {named.get('right')} Forward {named.get('forward')} Turning {named.get('turning')}")
        for dim, comp in (obs.get("comparisons") or {}).items():
            for key, row in comp.items():
                if key.startswith("vs_"):
                    lines.append(f"      {dim} {key[3:]}: feature {_n(row.get('feature'))} "
                                 f"ratio {_n(row.get('ratio_parameter_over_feature'))} "
                                 f"sign_agree {_n(row.get('sign_agreement'))}")
    for corr in (blend.get("correlations") or [])[:limit]:
        lines.append(f"    correlation {str(corr.get('blend')).rsplit('/', 1)[-1]} "
                     f"{corr.get('dimension')} vs {corr.get('feature')}: r="
                     f"{_n(corr.get('pearson_r'))} (n={corr.get('count')})")
    evidence = result.get("evidence", {})
    lines.append("  measured evidence/hypotheses/undecoded:")
    for item in evidence.get("verified", [])[:3]:
        lines.append(f"    verified: {item}")
    for item in evidence.get("hypotheses", [])[:3]:
        if isinstance(item, dict):
            lines.append(f"    hypothesis [{item.get('evidence_level', 'unknown')}]: {item.get('statement')}")
    for item in evidence.get("undecoded", [])[:5]:
        lines.append(f"    undecoded/unknown: {item}")
    return lines


def provenance_lines(contexts, blends=None, limit=5):
    lines = []
    if not contexts:
        lines.append("  no provenance contexts stored")
        return lines
    for index, entry in enumerate(contexts, 1):
        context = entry.get("context", {})
        character = context.get("character", {})
        slot = context.get("package_slot") or "?"
        package = context.get("package") or "?"
        root = (context.get("root_chart") or "").rsplit("/", 1)[-1]
        who = character.get("name") or "?"
        source = character.get("source") or "?"
        key = character.get("key")
        lines.append(f"  [{index}] {who} ({source} key {key}) · {package} · slot {slot} · root {root}")
        compat = entry.get("compatibility", {})
        if compat:
            status = compat.get("status", "unknown")
            reason = compat.get("reason") or ""
            lines.append(f"      compatibility: {status} [verified]"
                         + (f" ({reason})" if reason and status != "compatible" else ""))
        refs = entry.get("references", {})
        direct = refs.get("direct_nodes") or []
        included = refs.get("included_nodes") or []
        blend_refs = refs.get("blends") or []
        if direct:
            shown = [f"{(n.get('chart') or '').rsplit('/', 1)[-1]}#{n.get('node')}"
                     for n in direct[:limit]]
            more = f" (+{len(direct) - limit})" if len(direct) > limit else ""
            lines.append(f"      direct nodes: {', '.join(shown)}{more}")
        if included:
            shown = []
            for node in included[:limit]:
                chain = " > ".join(p.rsplit("/", 1)[-1] for p in node.get("via", []))
                leaf = f"{(node.get('chart') or '').rsplit('/', 1)[-1]}#{node.get('node')}"
                shown.append(f"{leaf} via {chain}" if chain else leaf)
            more = f" (+{len(included) - limit})" if len(included) > limit else ""
            lines.append(f"      included references: {', '.join(shown)}{more}")
        if blend_refs:
            shown = []
            for ref in blend_refs[:limit]:
                path = (ref.get("blend") or "").rsplit("/", 1)[-1]
                slot = ref.get("slot")
                examples = ref.get("example_indices") or []
                params = []
                for example in (ref.get("examples") or [])[:2]:
                    p = example.get("parameters")
                    if isinstance(p, list):
                        params.append("[" + ", ".join(f"{v:g}" if isinstance(v, (int, float)) else str(v)
                                                     for v in p[:4]) + "]")
                extra = f" params {', '.join(params)}" if params else ""
                shown.append(f"{path} slot {slot}" + (f" examples {examples[:6]}" if examples else "") + extra)
            more = f" (+{len(blend_refs) - limit})" if len(blend_refs) > limit else ""
            lines.append(f"      motion blends: {'; '.join(shown)}{more}")
            summaries = blends or {}
            for ref in blend_refs[:2]:
                summary = summaries.get(ref.get("blend"))
                if summary:
                    dims = ", ".join(d.get("name") or "?" for d in summary.get("dimensions", []))
                    lines.append(f"        {ref.get('blend', '').rsplit('/', 1)[-1]}: "
                                 f"dimensions [{dims}] · examples {summary.get('example_count')} "
                                 f"· min/max {summary.get('parameter_min_max', [])[:6]}")
        if not (direct or included or blend_refs):
            lines.append("      no resolved references")
    return lines


def _classification_summary(classification):
    if not isinstance(classification, dict):
        return {
            "structure": {"label": "Unknown", "evidence_level": "unknown"},
            "function": {"label": "Unknown", "evidence_level": "unknown"},
            "facts_evidence_level": "unknown",
            "scope": None,
        }
    structure = classification.get("structure") or {}
    function = classification.get("function") or {}
    facts = classification.get("facts") or {}
    return {
        "structure": {"label": structure.get("label", "Unknown"),
                      "evidence_level": structure.get("evidence_level", "unknown")},
        "function": {"label": function.get("label", "Unknown"),
                     "evidence_level": function.get("evidence_level", "unknown")},
        "facts_evidence_level": facts.get("evidence_level", "unknown"),
        "scope": classification.get("scope"),
    }


def _summary_data(action_name, stored, current, motion_result, motion_error=None):
    intrinsic = stored.get("intrinsic") or {}
    summary = {
        "action": action_name or "?",
        "duration_s": current.get("duration"),
        "frame_start": current.get("frame_start"),
        "frame_end": current.get("frame_end"),
        "fps": current.get("fps", 30),
        "import_snapshot_duration_s": intrinsic.get("duration"),
        "classification": {
            "current": _classification_summary(current.get("classification")),
            "import_snapshot": _classification_summary(stored.get("classification")),
        },
        "displacement": None,
        "speed": None,
        "orientation": None,
        "loop_continuity": None,
        "staging_points": None,
        "motion_error": motion_error,
    }
    if not isinstance(motion_result, dict):
        return summary
    root = motion_result.get("root_motion") or {}
    carrier = root.get("selected_carrier")
    transport = (root.get("travel_carriers") or {}).get(carrier) or {}
    armature = transport.get("armature") or {}
    world = transport.get("world") or {}
    if armature:
        summary["displacement"] = {
            "root_carrier": carrier,
            "armature_net_displacement": armature.get("net_displacement"),
            "armature_net_length": armature.get("net_displacement_length"),
            "armature_path_length": armature.get("path_length"),
            "world_net_displacement": world.get("net_displacement"),
            "world_net_length": world.get("net_displacement_length"),
            "world_path_length": world.get("path_length"),
            "units_note": "Blender armature-local/world units; no implicit metre assumption",
        }
        speed = armature.get("speed") or {}
        summary["speed"] = {
            "root_carrier": carrier,
            "mean": speed.get("mean"),
            "median": speed.get("median"),
            "max": speed.get("max"),
            "max_time_s": speed.get("max_time_s"),
            "unit": "armature units/s (object scale excluded; world uses object scale)",
        }
        orient = armature.get("orientation") or {}
        if orient:
            summary["orientation"] = {
                "effective_yaw_deg": orient.get("effective_yaw_deg"),
                "net_rotation_deg": orient.get("net_rotation_deg"),
                "accumulated_3d_rotation_deg": orient.get("accumulated_3d_rotation_deg"),
                "up_axis": orient.get("up_axis"),
                "yaw_note": orient.get("yaw_note"),
            }
    loop = motion_result.get("loop_continuity") or {}
    summary["loop_continuity"] = {
        "status": loop.get("seam_status"),
        "closed_within_tolerance": loop.get("closed_within_tolerance"),
        "max_position_gap_armature": loop.get("max_bone_position_gap_armature"),
        "max_position_gap_bone": loop.get("max_bone_position_gap_bone"),
        "max_rotation_gap_deg": loop.get("max_bone_rotation_gap_deg"),
        "max_rotation_gap_bone": loop.get("max_bone_rotation_gap_bone"),
        "position_tolerance": loop.get("position_tolerance"),
        "rotation_tolerance_deg": loop.get("rotation_tolerance_deg"),
        "seam_velocity_jump_world": loop.get("seam_velocity_jump_world"),
    }
    staging = motion_result.get("staging_points") or {}
    if staging:
        entry = staging.get("entry") or {}
        exit_ = staging.get("exit") or {}
        keep = ("frame", "time_s", "root_carrier", "root_position_armature",
                "root_position_world", "root_orientation_armature_wxyz",
                "root_orientation_world_wxyz", "reference_bone",
                "reference_position_armature", "reference_position_world",
                "foot_positions_armature", "foot_positions_world")
        contacts = staging.get("contacts") or {}
        summary["staging_points"] = {
            "diagnostic_only": staging.get("diagnostic_only"),
            "note": staging.get("note"),
            "entry": {key: entry.get(key) for key in keep},
            "exit": {key: exit_.get(key) for key in keep},
            "contact_window_counts": {bone: len(intervals)
                                      for bone, intervals in contacts.items() if intervals},
            "root_travel": staging.get("root_travel"),
        }
    return summary


def _summary_lines(summary):
    current_cls = summary["classification"]["current"]
    import_cls = summary["classification"]["import_snapshot"]
    lines = [
        "Summary:",
        f"  action: {summary['action']} · duration: {_n(summary['duration_s'], 3)} s "
        f"· frames {_n(summary['frame_start'], 1)}..{_n(summary['frame_end'], 1)} "
        f"@ {_n(summary['fps'], 1)} fps · import snapshot duration: "
        f"{_n(summary['import_snapshot_duration_s'], 3)} s",
        f"  classification: current {current_cls['structure']['label']} "
        f"[{current_cls['structure']['evidence_level']}] · import snapshot "
        f"{import_cls['structure']['label']} [{import_cls['structure']['evidence_level']}]",
        f"  function: current {current_cls['function']['label']} "
        f"[{current_cls['function']['evidence_level']}] · import snapshot "
        f"{import_cls['function']['label']} [{import_cls['function']['evidence_level']}]",
    ]
    displacement = summary.get("displacement")
    if displacement:
        lines.append(f"  displacement: root carrier {displacement['root_carrier']} "
                     f"· armature net {_vec_text(displacement['armature_net_displacement'])} "
                     f"len {_n(displacement['armature_net_length'])} u · path "
                     f"{_n(displacement['armature_path_length'])} u")
        lines.append(f"    world net {_vec_text(displacement['world_net_displacement'])} "
                     f"len {_n(displacement['world_net_length'])} u · path "
                     f"{_n(displacement['world_path_length'])} u "
                     f"({displacement['units_note']})")
    else:
        lines.append("  displacement: unavailable")
    speed = summary.get("speed")
    if speed:
        lines.append(f"  speed: mean {_n(speed['mean'])} u/s · median {_n(speed['median'])} u/s "
                     f"· max {_n(speed['max'])} u/s ({speed['unit']})")
    else:
        lines.append("  speed: unavailable")
    orientation = summary.get("orientation")
    if orientation:
        lines.append(f"  net yaw: {_n(orientation['effective_yaw_deg'], 2)}° "
                     f"(effective signed twist around declared up axis) · net 3D rotation: "
                     f"{_n(orientation['net_rotation_deg'], 2)}° · accumulated 3D rotation: "
                     f"{_n(orientation['accumulated_3d_rotation_deg'], 2)}°")
    else:
        lines.append("  net yaw: unavailable")
    loop = summary.get("loop_continuity")
    if loop:
        lines.append(f"  loop continuity: {loop['status']} "
                     f"· closed={_n(bool(loop['closed_within_tolerance']))} "
                     f"· max pose gap {_n(loop['max_position_gap_armature'])} u "
                     f"({loop['max_position_gap_bone']}) · max rotation gap "
                     f"{_n(loop['max_rotation_gap_deg'], 2)}° ({loop['max_rotation_gap_bone']})")
        lines.append(f"    tolerances {_n(loop['position_tolerance'])} u / "
                     f"{_n(loop['rotation_tolerance_deg'], 2)}° · seam velocity jump "
                     f"{_n(loop['seam_velocity_jump_world'])} world u/s")
    else:
        lines.append("  loop continuity: unavailable")
    staging = summary.get("staging_points")
    if staging and staging.get("entry") and staging.get("exit"):
        entry, exit_ = staging["entry"], staging["exit"]
        lines.append(f"  staging points: entry frame {_n(entry.get('frame'))} "
                     f"({_n(entry.get('time_s'))} s) · root armature "
                     f"{_vec_text(entry.get('root_position_armature'))} · world "
                     f"{_vec_text(entry.get('root_position_world'))}")
        lines.append(f"    exit frame {_n(exit_.get('frame'))} ({_n(exit_.get('time_s'))} s) "
                     f"· root armature {_vec_text(exit_.get('root_position_armature'))} · world "
                     f"{_vec_text(exit_.get('root_position_world'))}")
        contacts = staging.get("contact_window_counts") or {}
        contact_text = ", ".join(f"{bone}={count}" for bone, count in sorted(contacts.items()))
        lines.append(f"    contact windows: {contact_text or 'none'}")
    else:
        lines.append("  staging points: unavailable")
    if summary.get("motion_error"):
        lines.append(f"  motion unavailable: {summary['motion_error']}")
    return lines


def _measure_motion(obj, action, stored):
    try:
        return motion.measure_action(obj, action, stored=stored), None
    except (ValueError, KeyError, AttributeError, TypeError, RuntimeError) as exc:
        return None, str(exc)


def _body_lines(action, stored, current, motion_result, motion_error):
    identity = stored.get("identity", {})
    intrinsic = stored.get("intrinsic", {})
    channels = stored.get("channels", {})
    lines = [
        f"Action: {action.name} · storage: {stored.get('storage')} · schema v{stored.get('schema_version')}",
        f"Source: {identity.get('source') or 'unknown'}",
        f"Template: {identity.get('template') or 'none'} · new clip: {identity.get('is_new_clip')}",
        "",
        "Import snapshot (measured from the source clip at import; not the current Action):",
        f"  scope: {channels.get('scope')} · measurement: {channels.get('measurement')}",
        f"  duration: {intrinsic.get('duration')} s · frames: {intrinsic.get('frame_count')} "
        f"· LOD: {intrinsic.get('lod')}",
        f"  raw header flags: {intrinsic.get('header_flags')} (undecoded bits remain raw) "
        f"· tag raw: {intrinsic.get('tag_raw_hex')}",
        f"  skeleton declared: {intrinsic.get('skeleton_declared')} "
        f"· skeleton used: {intrinsic.get('skeleton_used')}",
        f"  rec1: {intrinsic.get('rec1')} · rec2: {intrinsic.get('rec2')} "
        f"· ref_scale: {intrinsic.get('ref_scale')}",
    ]
    lines += _component_lines(stored.get("classification", {}))
    lines += [
        "",
        "Current Action (live Blender F-Curve measurement; reflects manual edits):",
        f"  scope: {current.get('scope')} · slot: {current.get('slot')} "
        f"· range: {current.get('frame_start'):g}..{current.get('frame_end'):g} "
        f"· duration: {current.get('duration'):.3f} s",
    ]
    lines += _component_lines(current.get("classification", {}))
    lines.append(f"  non-bone F-Curves ignored for bone-channel counts: "
                 f"{current.get('channels', {}).get('non_bone_fcurves', 0)}")
    lines += ["", "Motion, events, contact/gait and blend diagnostics (measured; hypotheses kept separate):"]
    if motion_result is not None:
        lines += motion_lines(motion_result)
    else:
        lines.append(f"  motion inspection unavailable: {motion_error}")
    lines += ["", "Verified facts vs hypotheses vs undecoded:"]
    facts = current.get("classification", {}).get("facts", {})
    lines.append(f"  verified: measurement={facts.get('measurement')} "
                 f"evidence={facts.get('evidence_level')} "
                 f"keyed_channels={facts.get('keyed_channels')} variable={facts.get('variable_channels')}")
    for item in current.get("classification", {}).get("hypotheses", [])[:6]:
        if isinstance(item, dict):
            lines.append(f"  hypothesis [{item.get('evidence_level', 'unknown')}]: "
                         f"{item.get('statement', '')}")
        else:
            lines.append(f"  hypothesis: {item}")
    for item in current.get("classification", {}).get("undecoded", [])[:8]:
        lines.append(f"  undecoded/unknown: {item}")
    lines += ["", "Provenance contexts (all retained, non-exclusive):"]
    lines += provenance_lines(stored.get("provenance", {}).get("contexts", []),
                              stored.get("provenance", {}).get("blends", {}))
    return lines


def _report_text_name(action):
    name = action.name if action is not None else "Action"
    return (DEFAULT_TEXT_NAME + " - " + name)[:60]


def action_report_bundle(obj, action):
    stored = clipdata.read(action)
    current = analysis.inspect_action(obj, action)
    motion_result, motion_error = _measure_motion(obj, action, stored)
    summary = _summary_data(action.name if action is not None else None,
                            stored, current, motion_result, motion_error)
    summary_lines = _summary_lines(summary)
    body_lines = _body_lines(action, stored, current, motion_result, motion_error)
    lines = summary_lines + [""] + body_lines
    text = "\n".join(lines)
    data = {
        "schema": INSPECTOR_JSON_SCHEMA,
        "schema_version": INSPECTOR_JSON_VERSION,
        "action": {
            "name": action.name if action is not None else None,
            "storage": stored.get("storage"),
            "schema_version": stored.get("schema_version"),
        },
        "summary": summary,
        "import_snapshot": stored,
        "current_action": current,
        "motion": motion_result if motion_result is not None else {"unavailable": motion_error},
    }
    json_text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, default=str)
    return {
        "text": text,
        "summary": "\n".join(summary_lines),
        "detail_lines": [line for line in body_lines if line.strip()],
        "body_lines": body_lines,
        "lines": lines,
        "data": data,
        "json": json_text,
        "text_name": _report_text_name(action),
    }


def action_report(obj, action):
    """Return human-readable lines comparing import snapshot and live Action."""
    return action_report_bundle(obj, action)["lines"]


def action_report_text(obj, action):
    return "\n".join(action_report(obj, action))


def _current_target(context):
    obj = getattr(context, "object", None)
    action = obj.animation_data.action if obj and obj.animation_data else None
    if obj is None or action is None:
        raise ValueError("Select a CD Animator armature playing an imported action")
    return obj, action


def _bundle_from_context(context):
    obj, action = _current_target(context)
    return action_report_bundle(obj, action)


def _unique_inspector_text_name(wanted):
    base = (wanted or DEFAULT_TEXT_NAME)[:60]
    name, suffix = base, 1
    while True:
        existing = bpy.data.texts.get(name)
        if existing is None or existing.get("cd_inspector"):
            return name
        name = f"{base[:56]}.{suffix:03d}"
        suffix += 1


def _open_report_text_editor(context, text):
    wm = getattr(context, "window_manager", None) or bpy.context.window_manager
    for window in wm.windows:
        try:
            for area in window.screen.areas:
                if area.type == "TEXT_EDITOR":
                    space = area.spaces.active
                    space.text = text
                    for attr, value in (("show_line_numbers", True),
                                        ("show_word_wrap", True),
                                        ("show_syntax_highlight", False)):
                        if hasattr(space, attr):
                            setattr(space, attr, value)
                    return True
        except (AttributeError, ReferenceError, TypeError, RuntimeError):
            continue
    if bpy.app.background:
        return False
    before = {window.as_pointer() for window in wm.windows}
    try:
        bpy.ops.wm.window_new()
    except (AttributeError, RuntimeError, TypeError):
        return False
    new_window = next((window for window in wm.windows
                       if window.as_pointer() not in before), None)
    if new_window is None:
        return False
    try:
        area = max(new_window.screen.areas,
                   key=lambda a: max(a.width, 1) * max(a.height, 1))
        area.type = "TEXT_EDITOR"
        space = area.spaces.active
        space.text = text
        for attr, value in (("show_line_numbers", True),
                            ("show_word_wrap", True),
                            ("show_syntax_highlight", False)):
            if hasattr(space, attr):
                setattr(space, attr, value)
        return True
    except (AttributeError, ReferenceError, TypeError, RuntimeError):
        return False


class CDANIM_PG_inspector_line(bpy.types.PropertyGroup):
    text: StringProperty()


class CDANIM_UL_inspector_lines(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.alignment = "LEFT"
        row.label(text=item.text if item.text else " ")


class CDANIM_OT_inspect_action(bpy.types.Operator):
    """Show summary, full detail, copy actions and text-block export for the active Action"""
    bl_idname = "cd_animator.inspect_action"
    bl_label = "Inspect animation metadata and motion"
    bl_options = {"INTERNAL"}

    report_text: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    report_json: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    summary_text: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    text_name: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    report_lines: CollectionProperty(type=CDANIM_PG_inspector_line)
    line_index: IntProperty(default=0)

    @classmethod
    def poll(cls, context):
        obj = context.object
        action = obj.animation_data.action if obj and obj.animation_data else None
        if action is None or "cd_source" not in action:
            cls.poll_message_set("Select a CD Animator armature playing an imported action")
            return False
        return True

    def invoke(self, context, event):
        obj = context.object
        action = obj.animation_data.action
        try:
            bundle = action_report_bundle(obj, action)
        except (ValueError, KeyError, AttributeError, TypeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report_text = bundle["text"]
        self.report_json = bundle["json"]
        self.summary_text = bundle["summary"]
        self.text_name = bundle["text_name"]
        self.report_lines.clear()
        for line in bundle["detail_lines"]:
            self.report_lines.add().text = line
        self.line_index = 0
        return context.window_manager.invoke_props_dialog(self, width=900)

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        row = self.layout.row(align=True)
        row.operator(CDANIM_OT_inspector_copy_report.bl_idname,
                     text="Copy Report to Clipboard", icon="COPYDOWN")
        row.operator(CDANIM_OT_inspector_copy_json.bl_idname,
                     text="Copy JSON to Clipboard", icon="DUPLICATE")
        row.operator(CDANIM_OT_inspector_open_text.bl_idname,
                     text="Open in Text Editor", icon="TEXT")
        self.layout.separator()
        box = self.layout.box()
        box.label(text="Summary", icon="INFO")
        summary_lines = self.summary_text.splitlines()
        for line in summary_lines[1:]:
            box.label(text=line)
        self.layout.separator()
        self.layout.label(text=f"Full details ({len(self.report_lines):,} lines; scroll list):")
        self.layout.template_list("CDANIM_UL_inspector_lines", "",
                                  self, "report_lines", self, "line_index", rows=12)


class CDANIM_OT_inspector_copy_report(bpy.types.Operator):
    """Copy the complete inspector report to the system clipboard without truncation"""
    bl_idname = "cd_animator.inspect_copy_report"
    bl_label = "Copy Report to Clipboard"
    bl_options = {"INTERNAL"}

    report_text: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        try:
            text = self.report_text or _bundle_from_context(context)["text"]
        except (ValueError, KeyError, AttributeError, TypeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if not text:
            self.report({"ERROR"}, "The inspector report is empty")
            return {"CANCELLED"}
        context.window_manager.clipboard = text
        self.report({"INFO"}, f"Copied full report to clipboard: {len(text):,} chars, "
                              f"{text.count(chr(10)) + 1:,} lines")
        return {"FINISHED"}


class CDANIM_OT_inspector_copy_json(bpy.types.Operator):
    """Copy the structured inspector data as JSON to the system clipboard"""
    bl_idname = "cd_animator.inspect_copy_json"
    bl_label = "Copy JSON to Clipboard"
    bl_options = {"INTERNAL"}

    report_json: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        try:
            text = self.report_json or _bundle_from_context(context)["json"]
        except (ValueError, KeyError, AttributeError, TypeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if not text:
            self.report({"ERROR"}, "The inspector JSON payload is empty")
            return {"CANCELLED"}
        try:
            json.loads(text)
        except (TypeError, ValueError) as exc:
            self.report({"ERROR"}, f"The inspector JSON payload is invalid: {exc}")
            return {"CANCELLED"}
        context.window_manager.clipboard = text
        self.report({"INFO"}, f"Copied structured inspector JSON to clipboard: {len(text):,} chars")
        return {"FINISHED"}


class CDANIM_OT_inspector_open_text(bpy.types.Operator):
    """Create/update the full inspector report in a Blender Text block and open it in a Text Editor"""
    bl_idname = "cd_animator.inspect_open_text"
    bl_label = "Open in Text Editor"
    bl_options = {"INTERNAL"}

    report_text: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    text_name: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        try:
            bundle = None if self.report_text else _bundle_from_context(context)
            text_value = self.report_text or bundle["text"]
            wanted = self.text_name or (bundle["text_name"] if bundle else DEFAULT_TEXT_NAME)
        except (ValueError, KeyError, AttributeError, TypeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if not text_value:
            self.report({"ERROR"}, "The inspector report is empty")
            return {"CANCELLED"}
        name = _unique_inspector_text_name(wanted)
        text = bpy.data.texts.get(name)
        if text is None:
            text = bpy.data.texts.new(name)
        text["cd_inspector"] = True
        text.use_fake_user = True
        text.clear()
        text.write(text_value)
        try:
            text.cursor_set(0, character=0)
        except (AttributeError, TypeError, ValueError):
            pass
        opened = _open_report_text_editor(context, text)
        self.report({"INFO"}, f"Inspector report in Text block '{text.name}'"
                              + (" (opened in Text Editor)" if opened else " (open it in a Text Editor)"))
        return {"FINISHED"}


CLASSES = (CDANIM_PG_inspector_line, CDANIM_UL_inspector_lines, CDANIM_OT_inspect_action,
           CDANIM_OT_inspector_copy_report, CDANIM_OT_inspector_copy_json,
           CDANIM_OT_inspector_open_text)
