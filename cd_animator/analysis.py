"""Lazy analysis and classification for clips and current Blender Actions.

This module deliberately separates:

* import snapshot metadata stored in `clipdata` (measured when a `.paa` was
  imported), from
* analysis of the current Action's F-Curves owned by Blender (measured live,
  with a deterministic cache key that changes when the Action curves change).

It also provides on-demand analysis of a source `.paa` in the game packs for
UI detail panels. Full clip decoding never runs during record/clip search or
redraw; only the selected clip is decoded when its detail panel is opened.
"""

from __future__ import annotations

import copy
import hashlib
import struct
from array import array
from collections import OrderedDict

import bpy
from bpy_extras import anim_utils

from . import clipdata
from .formats import paa as paa_format
from .formats import paa_codec

ANALYSIS_VERSION = 2
SCOPE_IMPORT = "import_source_snapshot"
SCOPE_CURRENT = "current_action"
SCOPE_SOURCE_ON_DEMAND = "source_clip_on_demand"
SCOPE_LEGACY = "legacy_cd_blocks"

SOURCE_CACHE = OrderedDict()
ACTION_CACHE = OrderedDict()
MAX_CACHE = 256

MAIN_REGIONS = ("trunk", "head", "left_arm", "right_arm", "left_leg", "right_leg")


def clear_cache():
    SOURCE_CACHE.clear()
    ACTION_CACHE.clear()
    try:
        from . import motion
        motion.clear_cache()
    except Exception:
        pass


def cache_info():
    return {"source_entries": len(SOURCE_CACHE), "action_entries": len(ACTION_CACHE),
            "version": ANALYSIS_VERSION}


def _remember(cache, key, value):
    if key in cache:
        cache.move_to_end(key)
    cache[key] = value
    while len(cache) > MAX_CACHE:
        cache.popitem(last=False)


def _copy(value):
    return copy.deepcopy(value)


# ---------------------------------------------------------------------------
# Skeleton/face helpers and region mapping
# ---------------------------------------------------------------------------

def face_bones_from_armature(obj):
    if obj is None or getattr(obj, "type", None) != "ARMATURE":
        return frozenset()
    root = obj.data.bones.get("B_face_com") if hasattr(obj.data.bones, "get") else None
    if root is None:
        return frozenset()
    return frozenset({root.name} | {b.name for b in root.children_recursive})


def _skeleton_face_bones(idx, skeleton):
    if not skeleton:
        return frozenset()
    cache = getattr(idx, "_analysis_face_bones", None)
    if cache is None:
        cache = idx._analysis_face_bones = {}
    key = skeleton[:-4] if skeleton.endswith(".pab") else skeleton
    if key in cache:
        return cache[key]
    faces = frozenset()
    try:
        entry = idx.by_path.get(key + ".pab")
        if entry is not None:
            sk = paa_format.read_pab(clipdata_paz_read(entry))
            root = next((i for i, b in enumerate(sk.bones) if b.name == "B_face_com"), None)
            if root is not None:
                children = {i: [] for i in range(len(sk.bones))}
                for i, b in enumerate(sk.bones):
                    if 0 <= b.parent < len(sk.bones):
                        children[b.parent].append(i)
                stack = [root]
                names = set()
                while stack:
                    i = stack.pop()
                    names.add(sk.bones[i].name)
                    stack.extend(children.get(i, ()))
                faces = frozenset(names)
    except Exception:
        faces = frozenset()
    cache[key] = faces
    return faces


def clipdata_paz_read(entry):
    from .formats import paz
    return paz.read(entry)


def _region(name, face_bones=()):
    n = name or ""
    if n in face_bones or n == "B_face_com":
        return "face"
    if n in ("Bip01", "B_MoveControl_01", "Bip01 Footsteps") or n.startswith("B_TL_"):
        return "root"
    low = n.lower()
    if ("sway_" in low or "add_tail" in low or low.startswith("sway")
            or n.startswith("B_Add_Ear") or n.startswith("B_Tail")):
        return "secondary"
    if n.startswith("Bip01 Neck") or n.startswith("Bip01 Head") or n.startswith("Bip01 Neck_Base"):
        return "head"
    if n.startswith("Bip01 Pelvis") or n.startswith("Bip01 Spine") or n in ("Bip01 Spine",):
        return "trunk"
    side = None
    rest = n
    if n.startswith("Bip01 L "):
        side, rest = "left", n[len("Bip01 L "):]
    elif n.startswith("Bip01 R "):
        side, rest = "right", n[len("Bip01 R "):]
    if side:
        if rest.startswith(("Clavicle", "UpperArm", "Forearm", "Hand", "Finger", "Shoulder")):
            return side + "_arm"
        if rest.startswith(("Thigh", "Calf", "HorseLink", "Ankle", "Foot", "Toe")):
            return side + "_leg"
    if n.startswith("Bip01 L Thigh") or n.startswith("Bip01 R Thigh"):
        return ("left" if " L " in n else "right") + "_leg"
    return "other"


def _region_summary(keyed_names, variable_names, face_bones=()):
    regions = {}
    for name in sorted(set(keyed_names) | set(variable_names)):
        region = _region(name, face_bones)
        row = regions.setdefault(region, {"keyed": [], "variable": []})
        if name in keyed_names:
            row["keyed"].append(name)
        if name in variable_names:
            row["variable"].append(name)
    return regions


# ---------------------------------------------------------------------------
# Classification with explicit facts / hypotheses / unknown information
# ---------------------------------------------------------------------------

def _container_additive_basis(contexts):
    evidence = []
    for entry in contexts or ():
        for node in entry.get("references", {}).get("included_nodes", ()):
            chart = (node.get("chart") or "").rsplit("/", 1)[-1]
            if "additiveset" in chart.lower():
                evidence.append(f"included chart container: {chart}")
        for node in entry.get("references", {}).get("direct_nodes", ()):
            chart = (node.get("chart") or "").rsplit("/", 1)[-1]
            if "additiveset" in chart.lower():
                evidence.append(f"chart container: {chart}")
    return sorted(set(evidence))


def classify_channels(channels, *, scope=None, face_bones=(), contexts=()):
    """Classify a channel measurement, keeping facts and interpretations apart.

    Both import snapshot channels and live Action measurements use this
    function; `scope` records which source the facts came from.
    """
    scope = scope or channels.get("scope") or SCOPE_CURRENT
    measurement = channels.get("measurement")
    known = (measurement in ("decoded_keys", "current_action_curves")
             and channels.get("variable_channel_count") is not None)
    rows = channels.get("tracks", []) or []
    keyed_names = set()
    variable_names = set()
    constant_offset_names = set()
    variable_channel_count = 0
    if known:
        for row in rows:
            name = row.get("name") or f"unk_{int(row.get('hash', 0)):08x}"
            row_channels = row.get("channels", {}) or {}
            for c in row_channels.values():
                if c.get("keys"):
                    keyed_names.add(name)
                    if c.get("variable") is True:
                        variable_names.add(name)
                        variable_channel_count += 1
                    if c.get("constant_offset") is True:
                        constant_offset_names.add(name)
    faces = frozenset(face_bones or ())
    regions = _region_summary(keyed_names, variable_names, faces)
    keyed_channels = channels.get("keyed_channel_count") or 0
    variable_channels = channels.get("variable_channel_count")
    constant_channels = channels.get("constant_channel_count")
    offset_channels = channels.get("constant_offset_channel_count")
    root_names = sorted({r.get("name") for r in channels.get("root_channels", []) if r.get("name")})
    facts = {
        "scope": scope,
        "measured_from": channels.get("measured_from",
                                      "imported source clip decoded keys" if scope == SCOPE_IMPORT
                                      else "Blender Action F-Curves" if scope == SCOPE_CURRENT
                                      else "legacy cd_blocks metadata" if scope == SCOPE_LEGACY
                                      else "source clip decoded keys"),
        "measurement": measurement,
        "evidence_level": "verified" if known else "unknown",
        "keyed_tracks": channels.get("keyed_tracks"),
        "variable_tracks": channels.get("variable_tracks"),
        "keyed_channels": keyed_channels,
        "variable_channels": variable_channels,
        "constant_channels": constant_channels,
        "constant_offset_channels": offset_channels,
        "keyed_bones": sorted(keyed_names) if known else None,
        "variable_bones": sorted(variable_names) if known else None,
        "constant_offset_bones": sorted(constant_offset_names) if known else None,
        "root_channels": root_names,
        "regions": regions if known else None,
        "face_bones_available": bool(faces),
        "region_mapping_note": "regions are deduced from bone names, not from game metadata",
    }
    hypotheses = []
    undecoded = [
        "runtime use of action-chart graph reachability is not proven",
        "unused or unknown header flag bits remain raw values",
    ]
    if not known:
        structure = {
            "label": "Unknown",
            "evidence_level": "unknown",
            "basis": ["legacy metadata has no decoded key variability"],
            "keyed_tracks": channels.get("keyed_tracks"),
            "keyed_channels": keyed_channels,
            "variable_channels": None,
            "constant_channels": None,
            "constant_offset_channels": None,
            "static_pose": None,
        }
        function = {
            "label": "Unknown",
            "evidence_level": "unknown",
            "basis": ["channel variability is unknown in legacy metadata"],
        }
        return {
            "scope": scope,
            "facts": facts,
            "structure": structure,
            "function": function,
            "hypotheses": [{"statement": "functional role cannot be deduced before key values are measured",
                            "evidence_level": "unknown"}],
            "undecoded": undecoded,
        }

    keyed_tracks = channels.get("keyed_tracks") or 0
    variable_tracks = channels.get("variable_tracks") or 0
    static = bool(keyed_channels > 0 and variable_channel_count == 0)
    covered = {_region(name, faces) for name in variable_names} & set(MAIN_REGIONS)
    full_body = bool(MAIN_REGIONS and set(MAIN_REGIONS) <= covered)
    face_only = bool(known and keyed_names and keyed_names <= faces and variable_names <= faces
                     and (variable_names or offset_channels))
    secondary_only = bool(known and variable_names and not face_only
                          and all(_region(name, faces) == "secondary" for name in variable_names))
    additive_basis = _container_additive_basis(contexts)

    if static:
        structure_label = "Static Pose"
        structure_ev = "verified"
        function_label = "Static Correction Pose" if (offset_channels or 0) > 0 else "Unknown"
        function_ev = "deduced" if function_label != "Unknown" else "unknown"
        function_basis = ["zero variable channels measured",
                          f"{offset_channels or 0} constant non-rest channels"]
        if function_label == "Static Correction Pose":
            hypotheses.append({"statement": "constant offset pose acts as a correction pose",
                               "evidence_level": "deduced"})
    elif face_only:
        structure_label = "Facial"
        structure_ev = "verified" if faces else "deduced"
        function_label = "Facial"
        function_ev = "verified" if faces else "deduced"
        function_basis = ["all keyed/variable bones are in the armature face hierarchy"
                          if faces else "bone names suggest facial tracks"]
    elif secondary_only:
        structure_label = "Secondary Motion"
        structure_ev = "deduced"
        function_label = "Secondary Motion"
        function_ev = "deduced"
        function_basis = ["variable bones are secondary sway/tail helpers"]
    elif full_body:
        structure_label = "Full Body"
        structure_ev = "deduced"
        function_label = "Full Body"
        function_ev = "deduced"
        function_basis = [f"variable bones cover body regions: {', '.join(sorted(covered))}"]
    else:
        structure_label = "Partial Body"
        structure_ev = "deduced"
        function_label = "Partial Body"
        function_ev = "deduced"
        function_basis = [f"variable bones cover only regions: {', '.join(sorted(covered)) or 'other'}"]

    if additive_basis and function_label not in ("Static Correction Pose", "Facial"):
        # Structural container evidence can only propose a candidate; it is
        # never a verification of the game's additive composition formula.
        function_label = "Additive Candidate"
        function_ev = "deduced"
        function_basis = additive_basis + [
            "container evidence only; additive composition formula is not verified",
        ]
        hypotheses.append({"statement": "clip may be used as an additive layer candidate",
                           "evidence_level": "deduced",
                           "note": "not proven by name, bone count or container alone"})
    hypotheses.append({"statement": f"functional label {function_label} from structural/context evidence",
                       "evidence_level": function_ev})
    structure = {
        "label": structure_label,
        "evidence_level": structure_ev,
        "basis": function_basis if not known else [
            "measured keyed/variable/constant/constant-offset channels",
            f"regions covered: {', '.join(sorted(covered)) or 'none'}",
        ],
        "keyed_tracks": keyed_tracks,
        "keyed_channels": keyed_channels,
        "variable_channels": variable_channels,
        "constant_channels": constant_channels,
        "constant_offset_channels": offset_channels,
        "static_pose": static,
    }
    function = {
        "label": function_label,
        "evidence_level": function_ev,
        "basis": function_basis,
    }
    return {
        "scope": scope,
        "facts": facts,
        "structure": structure,
        "function": function,
        "hypotheses": hypotheses,
        "undecoded": undecoded,
    }


# ---------------------------------------------------------------------------
# Current Action measurement (Blender F-Curves, live)
# ---------------------------------------------------------------------------

def _action_slot(action, obj=None, slot=None):
    slots = list(action.slots) if hasattr(action, "slots") else []
    if slot is not None:
        if isinstance(slot, str):
            found = next((s for s in slots if s.identifier == slot), None)
        else:
            found = next((s for s in slots if s == slot), None)
        if found is None:
            raise ValueError(f"Action {action.name} has no slot {slot!r}")
        return found
    ad = obj.animation_data if obj is not None else None
    if ad is not None and ad.action == action and ad.action_slot is not None:
        for s in slots:
            if s == ad.action_slot:
                return s
    if obj is not None:
        wanted = "OB" + obj.name
        found = next((s for s in slots if s.identifier == wanted), None)
        if found is not None:
            return found
        found = next((s for s in slots if s.name_display == obj.name), None)
        if found is not None:
            return found
    return next((s for s in slots if s.target_id_type == "OBJECT"), slots[0] if slots else None)


def _action_fcurves(action, slot):
    if slot is None:
        return []
    bag = anim_utils.action_get_channelbag_for_slot(action, slot)
    return list(bag.fcurves) if bag is not None else []


def _action_digest(action, slot, fcurves):
    h = hashlib.blake2b(digest_size=16)
    h.update(struct.pack("<I", int(getattr(action, "use_frame_range", False))))
    h.update(struct.pack("<ff", float(action.frame_start), float(action.frame_end)))
    if slot is not None:
        h.update(slot.identifier.encode("utf-8", "replace"))
    for fc in sorted(fcurves, key=lambda f: (f.data_path, f.array_index)):
        h.update(fc.data_path.encode("utf-8", "replace"))
        h.update(struct.pack("<iH", int(fc.array_index), len(fc.keyframe_points)))
        n = len(fc.keyframe_points)
        if n:
            buf = array("f", [0.0]) * (n * 2)
            fc.keyframe_points.foreach_get("co", buf)
            h.update(buf.tobytes())
    # A curve count changing (e.g. added or removed) is visible in the digest
    # through the loop above; include the count explicitly for empty gaps.
    h.update(struct.pack("<I", len(fcurves)))
    return h.hexdigest()


def _current_channels(action, obj=None, slot=None):
    fcurves = _action_fcurves(action, slot)
    bones = {}
    non_bone = 0
    for fc in fcurves:
        path = fc.data_path
        if not path.startswith('pose.bones["'):
            non_bone += 1
            continue
        bone, _, prop = path[len('pose.bones["'):].partition('"].')
        kind = {"rotation_quaternion": "rotation", "rotation_euler": "rotation",
                "location": "position", "scale": "scale"}.get(prop)
        if kind is None:
            continue
        bones.setdefault(bone, {}).setdefault(kind, []).append(fc)
    tracks = []
    keyed = {name: 0 for name in clipdata.CHANNEL_NAMES}
    variable = {name: 0 for name in clipdata.CHANNEL_NAMES}
    constant = {name: 0 for name in clipdata.CHANNEL_NAMES}
    offsets = {name: 0 for name in clipdata.CHANNEL_NAMES}
    keyed_tracks = variable_tracks = 0
    names_seen = {}
    roots = []
    for bone in sorted(bones):
        entry = bones[bone]
        channels = {}
        for kind in clipdata.CHANNEL_NAMES:
            curves = entry.get(kind, [])
            key_count = max((len(fc.keyframe_points) for fc in curves), default=0)
            if key_count == 0:
                channels[kind] = {"keys": 0, "variable": False, "constant_offset": False}
                continue
            is_variable = False
            first_values = {}
            has_value = False
            for fc in curves:
                pts = fc.keyframe_points
                if not len(pts):
                    continue
                first = float(pts[0].co[1])
                first_values[fc.array_index] = first
                has_value = True
                if any(abs(float(p.co[1]) - first) > 1e-6 for p in pts[1:]):
                    is_variable = True
            first_values.setdefault(0, 0.0)
            if kind == "rotation":
                x = first_values.get(0, 0.0)
                y = first_values.get(1, 0.0)
                z = first_values.get(2, 0.0)
                w = first_values.get(3, 1.0)
                is_rest = (abs(abs(w) - 1.0) <= 1e-5 and abs(x) <= 1e-5
                           and abs(y) <= 1e-5 and abs(z) <= 1e-5)
            elif kind == "position":
                is_rest = all(abs(first_values.get(i, 0.0)) <= 1e-6 for i in range(3))
            else:
                is_rest = all(abs(first_values.get(i, 1.0) - 1.0) <= 1e-6 for i in range(3))
            channels[kind] = {
                "keys": key_count,
                "variable": bool(is_variable),
                "constant_offset": bool(not is_variable and has_value and not is_rest),
            }
        has_keys = any(c["keys"] for c in channels.values())
        has_var = any(c["variable"] for c in channels.values())
        keyed_tracks += bool(has_keys)
        variable_tracks += bool(has_var)
        for name in clipdata.CHANNEL_NAMES:
            c = channels[name]
            if c["keys"]:
                keyed[name] += 1
                if c["variable"]:
                    variable[name] += 1
                else:
                    constant[name] += 1
                if c["constant_offset"]:
                    offsets[name] += 1
        names_seen[bone] = 1
        row = {
            "hash": int(paa_codec.bone_hash(bone)),
            "name": bone,
            "kind": None,
            "channels": channels,
        }
        tracks.append(row)
        if bone in clipdata.ROOT_CHANNELS:
            roots.append(row)
    return {
        "scope": SCOPE_CURRENT,
        "measurement": "current_action_curves",
        "measured_from": "Blender Action F-Curves (live)",
        "track_count": len(tracks),
        "unique_bones": len(tracks),
        "duplicate_tracks": [],
        "keyed_tracks": keyed_tracks,
        "variable_tracks": variable_tracks,
        "constant_tracks": keyed_tracks - variable_tracks,
        "keyed_channel_count": sum(keyed.values()),
        "variable_channel_count": sum(variable.values()),
        "constant_channel_count": sum(constant.values()),
        "constant_offset_channel_count": sum(offsets.values()),
        "keyed": keyed,
        "variable": variable,
        "constant": constant,
        "constant_offset": offsets,
        "root_channels": roots,
        "tracks": tracks,
        "non_bone_fcurves": non_bone,
    }


def _context_hint(contexts):
    hints = []
    for entry in contexts or ():
        refs = entry.get("references", {}) if isinstance(entry, dict) else {}
        for key in ("direct_nodes", "included_nodes"):
            for node in refs.get(key, ()):
                chart = (node.get("chart") or "").rsplit("/", 1)[-1]
                if "additiveset" in chart.lower():
                    hints.append(chart.lower())
    return tuple(sorted(set(hints)))


def _action_bounds(action):
    if getattr(action, "use_frame_range", False):
        return float(action.frame_start), float(action.frame_end)
    rng = action.frame_range
    return float(rng[0]), float(rng[1])


def inspect_action(obj, action, slot=None, contexts=None, use_cache=True):
    """Measure and classify the current Action curves live."""
    slot_obj = _action_slot(action, obj, slot)
    fcurves = _action_fcurves(action, slot_obj)
    digest = _action_digest(action, slot_obj, fcurves)
    if contexts is None:
        try:
            contexts = clipdata.read(action).get("provenance", {}).get("contexts", [])
        except Exception:
            contexts = []
    hint = _context_hint(contexts)
    faces = face_bones_from_armature(obj)
    cache_key = (action.as_pointer(), slot_obj.identifier if slot_obj is not None else None,
                 digest, obj.as_pointer() if obj is not None else None,
                 tuple(sorted(faces)), hint, ANALYSIS_VERSION)
    if use_cache and cache_key in ACTION_CACHE:
        ACTION_CACHE.move_to_end(cache_key)
        return _copy(ACTION_CACHE[cache_key])
    channels = _current_channels(action, obj, slot_obj)
    classification = classify_channels(channels, scope=SCOPE_CURRENT, face_bones=faces,
                                        contexts=contexts)
    start, end = _action_bounds(action)
    result = {
        "scope": SCOPE_CURRENT,
        "action": action.name,
        "source": action.get("cd_source") if isinstance(action.get("cd_source"), str) else None,
        "slot": slot_obj.identifier if slot_obj is not None else None,
        "frame_start": start,
        "frame_end": end,
        "duration": max(end - start, 0.0) / 30.0,
        "fps": 30,
        "digest": digest,
        "channels": channels,
        "classification": classification,
    }
    if use_cache:
        _remember(ACTION_CACHE, cache_key, _copy(result))
    return result


# ---------------------------------------------------------------------------
# On-demand source-card (.paa) analysis with deterministic cache
# ---------------------------------------------------------------------------

def _source_cache_key(idx, clip_name, skeleton, hint):
    stamp = getattr(idx, "stamp", None)
    if stamp is None:
        stamp = tuple(sorted((p, getattr(e, "size", 0)) for p, e in getattr(idx, "by_path", {}).items()
                             if p.startswith("character/motion/")))
    try:
        stamp_key = tuple(stamp)
    except TypeError:
        stamp_key = str(stamp)
    return (getattr(idx, "folder", ""), tuple(clip_name.lower().split("/")),
            skeleton or "", tuple(hint or ()), stamp_key, ANALYSIS_VERSION)


def inspect_clip(idx, clip_name, skeleton=None, contexts=None, use_cache=True):
    """Decode one source clip on demand, cache it and classify it."""
    from . import packs
    from .formats import paz
    clip_name = clip_name.lower()
    hint = _context_hint(contexts)
    key = _source_cache_key(idx, clip_name, skeleton, hint)
    if use_cache and key in SOURCE_CACHE:
        SOURCE_CACHE.move_to_end(key)
        return _copy(SOURCE_CACHE[key])
    path = packs.MOTION + clip_name + ".paa"
    entry = idx.by_path.get(path)
    if entry is None:
        raise ValueError(f"clip {clip_name} is not in the pack index")
    data = paz.read(entry)
    header, td = paa_codec.decode_file(data)
    channels = clipdata.summarize_channels(td)
    channels["scope"] = SCOPE_SOURCE_ON_DEMAND
    channels["measured_from"] = "source .paa decoded on demand"
    faces = _skeleton_face_bones(idx, skeleton)
    classification = classify_channels(channels, scope=SCOPE_SOURCE_ON_DEMAND,
                                        face_bones=faces, contexts=contexts)
    try:
        from . import motion
        motion_result = motion.measure_source_td(td, header)
    except Exception as exc:
        motion_result = {"scope": SCOPE_SOURCE_ON_DEMAND, "measurement": "decoded_source_keys",
                         "error": str(exc)}
    result = {
        "scope": SCOPE_SOURCE_ON_DEMAND,
        "clip_path": clip_name,
        "skeleton": skeleton,
        "intrinsic": {
            "format_version": int(header.version),
            "header_flags": int(header.flags),
            "lod": bool(td.lod),
            "tag_marker": int(header.tag_marker),
            "tag_raw_hex": bytes(header.tag).hex(),
            "duration": float(td.lead.duration),
            "frame_count": int(round(float(td.lead.duration) * 30)),
            "skeleton_declared": (td.lead.skeleton.decode("utf-8", "replace")
                                  if td.lead.skeleton is not None else None),
        },
        "channels": channels,
        "classification": classification,
        "motion": motion_result,
    }
    if use_cache:
        _remember(SOURCE_CACHE, key, _copy(result))
    return result
