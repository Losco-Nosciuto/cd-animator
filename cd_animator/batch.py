"""Shared batch import for clips chosen in the Creature Browser."""

import hashlib
import json
import traceback

import bpy

from . import anim, clipdata, packs


def _normalize(value):
    return value.strip().lower().replace("\\", "/")


def _signature(obj):
    """A stable fingerprint of the original bone mapping, not the object name."""
    bones = [(b.name, b.parent.name if b.parent else "", str(b.get("cd_axis", "")),
              [round(float(v), 7) for row in b.matrix_local for v in row])
             for b in sorted(obj.data.bones, key=lambda bone: bone.name)]
    value = json.dumps([obj.get("cd_game_path", ""), bones], separators=(",", ":"))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _existing_clips(obj, signature):
    """Match full paths, and only reuse actions for the intended rig."""
    existing = set()
    active = obj.animation_data.action if obj.animation_data else None
    for action in bpy.data.actions:
        source = action.get("cd_source")
        if not isinstance(source, str):
            continue
        rig = action.get("cd_batch_rig")
        if rig:
            if rig != signature:
                continue
        elif action != active and not any(slot.identifier == "OB" + obj.name for slot in action.slots):
            continue
        name = action.get("cd_batch_clip") or packs.cached_clip(source)
        if name:
            existing.add(_normalize(name))
    return existing


def _matching_action(obj, signature, name):
    target = _normalize(name)
    active = obj.animation_data.action if obj.animation_data else None
    for action in bpy.data.actions:
        source = action.get("cd_source")
        if not isinstance(source, str):
            continue
        rig = action.get("cd_batch_rig")
        if rig:
            if rig != signature:
                continue
        elif action != active and not any(slot.identifier == "OB" + obj.name for slot in action.slots):
            continue
        clip = action.get("cd_batch_clip") or packs.cached_clip(source)
        if clip and _normalize(clip) == target:
            return action
    return None


def _import_one(context, obj, idx, name, signature, fake_user):
    """Create one independent action; discard partially created actions on failure."""
    before = {action.as_pointer() for action in bpy.data.actions}
    try:
        path = packs.fetch_clip(idx, name)
        action, unknown = anim.import_clip(context, obj, path, activate=False)
        blocks = json.loads(action.get("cd_blocks", "[]"))
        if not any(block.get("name") and any(block.get(k, 0) for k in ("rot", "pos", "scale"))
                   for block in blocks):
            raise ValueError("No matching animated bone channels on the selected rig")
        action["cd_batch_clip"] = name
        action["cd_batch_rig"] = signature
        clipdata.update_identity(action, logical_path=name)
        action.use_fake_user = fake_user
        return action, unknown
    except Exception:
        for action in list(bpy.data.actions):
            if action.as_pointer() not in before:
                bpy.data.actions.remove(action)
        raise


def import_clips(context, obj, idx, names, skip_existing=True, fake_user=True, preview_last=True):
    """Import independent actions for checked Creature Browser clips.

    Uses the existing clip importer and duplicate checks. Returns counts and
    writes the same Text Editor report as the former Batch Import dialog.
    """
    names = list(dict.fromkeys(names))
    signature = _signature(obj)
    existing = _existing_clips(obj, signature) if skip_existing else set()
    if obj.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    wm = context.window_manager
    imported = skipped = failed = warnings = 0
    last = None
    actions = {}
    log = []

    def record(message):
        log.append(message)
        print(message, flush=True)

    record(f"[CD Animator Batch] {len(names)} clips on {obj.name}")
    wm.progress_begin(0, len(names))
    try:
        for i, name in enumerate(names, 1):
            if skip_existing and _normalize(name) in existing:
                skipped += 1
                found = _matching_action(obj, signature, name)
                if found is not None:
                    actions[name] = found
                record(f"[{i}/{len(names)}] SKIP {name}")
            else:
                try:
                    action, unknown = _import_one(context, obj, idx, name, signature, fake_user)
                    last = action
                    actions[name] = action
                    imported += 1
                    existing.add(_normalize(name))
                    note = ""
                    if unknown:
                        warnings += 1
                        note = f" — WARNING: {len(unknown)} unmatched bone tracks"
                    record(f"[{i}/{len(names)}] OK {name}{note}")
                except Exception as exc:
                    failed += 1
                    record(f"[{i}/{len(names)}] FAILED {name}: {exc}")
                    traceback.print_exc()
            wm.progress_update(i)
    finally:
        wm.progress_end()

    if last is not None and preview_last:
        try:
            anim.activate_clip(context, obj, last, layer=False)
        except Exception:
            warnings += 1
            record("[CD Animator Batch] Could not activate the last action.")
            traceback.print_exc()
    summary = f"Imported: {imported} | Skipped: {skipped} | Failed: {failed} | Warnings: {warnings}"
    record("[CD Animator Batch] " + summary)
    report = bpy.data.texts.new("CD Animator Batch Report")
    report.use_fake_user = True
    report.write("\n".join(log) + "\n")
    return {"imported": imported, "skipped": skipped, "failed": failed,
            "warnings": warnings, "summary": summary, "actions": actions}
