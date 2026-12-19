"""Readable inspection summaries for imported Actions.

The inspector shows the import snapshot (source clip metadata measured at
import), the live measurement of the current Action curves, and every stored
provenance context without conflating facts, hypotheses and unresolved data.
"""

from __future__ import annotations

import bpy

from . import analysis, clipdata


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


def action_report(obj, action):
    """Return human-readable lines comparing import snapshot and live Action."""
    stored = clipdata.read(action)
    current = analysis.inspect_action(obj, action)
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


def action_report_text(obj, action):
    return "\n".join(action_report(obj, action))


class CDANIM_OT_inspect_action(bpy.types.Operator):
    """Show import snapshot, live Action measurement and provenance contexts"""
    bl_idname = "cd_animator.inspect_action"
    bl_label = "Inspect animation metadata"
    bl_options = {"INTERNAL"}

    report_text: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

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
            self.report_text = action_report_text(obj, action)
        except (ValueError, KeyError, AttributeError, TypeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=760)

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        for line in self.report_text.splitlines():
            self.layout.label(text=line[:240])


CLASSES = (CDANIM_OT_inspect_action,)
