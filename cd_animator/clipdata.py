"""Structured, versioned clip metadata owned by CD Animator.

This module separates four kinds of information that used to be mixed
between Blender's Action properties, the `.paa` parser and the Creature
Browser:

* identity and raw intrinsic clip data (source path, container flags/tag,
  declared skeleton, lead transforms/duration, sampling);
* compact channel structure (keyed/variable/constant channels, root tracks);
* provenance contexts from CharacterInfo/action packages/charts/includes and
  motion blends, stored non-exclusively and merged without overwriting;
* functional classification placeholders with an explicit evidence level.

The structured record is stored as compact JSON in the Action's
`cd_clipdata` custom property. Existing `cd_*` properties, `cd_meta` events and
phases, and legacy 0.45.1 Actions are preserved: reading a legacy Action
builds the same schema from its old properties without modifying it. No raw
keyframe data is duplicated; channel summaries keep counts and flags only.
"""

from __future__ import annotations

import hashlib
import json

SCHEMA = "cdanim.clipdata"
SCHEMA_VERSION = 1
PROPERTY = "cd_clipdata"

EVIDENCE_VERIFIED = "verified"
EVIDENCE_DEDUCED = "deduced"
EVIDENCE_UNKNOWN = "unknown"
EVIDENCE_LEVELS = (EVIDENCE_VERIFIED, EVIDENCE_DEDUCED, EVIDENCE_UNKNOWN)

ROOT_CHANNELS = ("B_MoveControl_01", "Bip01")
CHANNEL_NAMES = ("rotation", "position", "scale")
SCOPE_IMPORT = "import_source_snapshot"
SCOPE_CURRENT = "current_action"
SCOPE_SOURCE_ON_DEMAND = "source_clip_on_demand"
SCOPE_LEGACY = "legacy_cd_blocks"

_UNREADABLE = (ValueError, KeyError, OSError, SyntaxError, TypeError)


def _json_default_number(value):
    return float(value)


def _canonical(value):
    """Stable compact representation for deduplication keys."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      default=_json_default_number)


def _copy(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=_json_default_number))


def _decode_bytes(value):
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.rstrip(b"\0")
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.decode("utf-8", "replace")
    return str(value)


def _clean_name(value):
    if not value:
        return None
    text = str(value).strip().replace("\\", "/").lower()
    return text or None


# ---------------------------------------------------------------------------
# Channel structure
# ---------------------------------------------------------------------------

def _rotation_same(a, b, tol=1e-6):
    """Quaternions q and -q are the same rotation."""
    dot = abs(a.x * b.x + a.y * b.y + a.z * b.z + a.w * b.w)
    na = a.x * a.x + a.y * a.y + a.z * a.z + a.w * a.w
    nb = b.x * b.x + b.y * b.y + b.z * b.z + b.w * b.w
    if na <= 0 or nb <= 0:
        return a.x == b.x and a.y == b.y and a.z == b.z and a.w == b.w
    return abs(1.0 - dot / (na * nb) ** 0.5) <= tol


def _channel_summary(keys, channel):
    count = len(keys)
    if not keys:
        return {"keys": 0, "variable": False, "constant_offset": False}
    first = keys[0]
    if channel == "rotation":
        variable = any(not _rotation_same(first, key) for key in keys[1:])
        is_rest = (abs(abs(first.w) - 1.0) <= 1e-5 and abs(first.x) <= 1e-5
                   and abs(first.y) <= 1e-5 and abs(first.z) <= 1e-5)
    elif channel == "position":
        rest = (0.0, 0.0, 0.0)
        variable = any(any(abs(getattr(key, c) - getattr(first, c)) > 1e-6
                           for c in ("x", "y", "z")) for key in keys[1:])
        is_rest = all(abs(getattr(first, c) - rest[i]) <= 1e-6 for i, c in enumerate(("x", "y", "z")))
    else:
        variable = any(any(abs(getattr(key, c) - getattr(first, c)) > 1e-6
                           for c in ("x", "y", "z")) for key in keys[1:])
        is_rest = all(abs(getattr(first, c) - 1.0) <= 1e-6 for c in ("x", "y", "z"))
    return {
        "keys": count,
        "variable": bool(variable),
        "constant_offset": bool(not variable and not is_rest),
    }


def summarize_channels(td):
    """Compact measurable structure of a decoded TrackData."""
    tracks = []
    keyed = {name: 0 for name in CHANNEL_NAMES}
    variable = {name: 0 for name in CHANNEL_NAMES}
    constant = {name: 0 for name in CHANNEL_NAMES}
    offsets = {name: 0 for name in CHANNEL_NAMES}
    keyed_tracks = variable_tracks = 0
    names_seen = {}
    roots = []
    for bt in td.bones:
        channels = {
            "rotation": _channel_summary(bt.rot_keys, "rotation"),
            "position": _channel_summary(bt.pos_keys, "position"),
            "scale": _channel_summary(bt.scale_keys, "scale"),
        }
        has_keys = any(c["keys"] for c in channels.values())
        has_variable = any(c["variable"] for c in channels.values())
        keyed_tracks += bool(has_keys)
        variable_tracks += bool(has_variable)
        for name in CHANNEL_NAMES:
            c = channels[name]
            if c["keys"]:
                keyed[name] += 1
                if c["variable"]:
                    variable[name] += 1
                else:
                    constant[name] += 1
                if c["constant_offset"]:
                    offsets[name] += 1
        key = bt.name or f"unk_{bt.name_hash:08x}"
        names_seen[key] = names_seen.get(key, 0) + 1
        row = {
            "hash": int(bt.name_hash),
            "name": bt.name if bt.name and not bt.name.startswith("unk_") else None,
            "kind": int(bt.kind),
            "channels": channels,
        }
        tracks.append(row)
        if row["name"] in ROOT_CHANNELS:
            roots.append(row)
    return {
        "scope": SCOPE_IMPORT,
        "measurement": "decoded_keys",
        "measured_from": "imported source clip decoded keys",
        "track_count": len(tracks),
        "unique_bones": len(names_seen),
        "duplicate_tracks": sorted(name for name, count in names_seen.items() if count > 1),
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
        "root_channels": [_copy(r) for r in roots],
        "tracks": tracks,
    }


def _legacy_channels(action):
    """Best-effort channel structure from a 0.45.1 Action's cd_blocks."""
    raw = action.get("cd_blocks")
    blocks = []
    if isinstance(raw, str):
        try:
            blocks = json.loads(raw)
        except ValueError:
            blocks = []
    if not isinstance(blocks, list):
        blocks = []
    tracks = []
    names_seen = {}
    keyed = {name: 0 for name in CHANNEL_NAMES}
    for block in blocks:
        if not isinstance(block, dict):
            continue
        name = block.get("name")
        channels = {}
        has_keys = False
        has_variable = False
        for field, canonical in (("rot", "rotation"), ("pos", "position"), ("scale", "scale")):
            count = int(block.get(field, 0) or 0)
            has_keys |= bool(count)
            # Legacy blocks only store counts/sign flips, not key values;
            # variability and constants are unknown rather than guessed.
            channels[canonical] = {"keys": count, "variable": None, "constant_offset": None}
            keyed[canonical] += bool(count)
        names_seen[name or block.get("hash")] = names_seen.get(name or block.get("hash"), 0) + 1
        row = {
            "hash": int(block.get("hash", 0) or 0),
            "name": name,
            "kind": block.get("kind"),
            "channels": channels,
        }
        tracks.append(row)
    roots = [row for row in tracks if row.get("name") in ROOT_CHANNELS]
    return {
        "scope": SCOPE_LEGACY,
        "measurement": "legacy_blocks",
        "measured_from": "legacy 0.45.1 cd_blocks metadata (variability unknown)",
        "track_count": len(tracks),
        "unique_bones": len(names_seen),
        "duplicate_tracks": sorted(str(name) for name, count in names_seen.items() if count > 1),
        "keyed_tracks": sum(1 for row in tracks if any(c["keys"] for c in row["channels"].values())),
        "variable_tracks": None,
        "constant_tracks": None,
        "keyed_channel_count": sum(keyed.values()),
        "variable_channel_count": None,
        "constant_channel_count": None,
        "constant_offset_channel_count": None,
        "keyed": keyed,
        "variable": {name: None for name in CHANNEL_NAMES},
        "constant": {name: None for name in CHANNEL_NAMES},
        "constant_offset": {name: None for name in CHANNEL_NAMES},
        "root_channels": roots,
        "tracks": tracks,
    }


# ---------------------------------------------------------------------------
# Events and phases (owned by meta.py / Action.cd_meta)
# ---------------------------------------------------------------------------

def _events_from_action(action):
    meta = getattr(action, "cd_meta", None)
    if meta is None:
        return {"loaded": False, "source": "cd_meta", "items": []}, {"source": "cd_meta", "items": []}
    try:
        loaded = bool(meta.loaded)
        events = [{"begin": float(e.begin), "end": float(e.end), "type": int(e.type)}
                  for e in meta.events]
        phases = [{"t0": float(p.t0), "t1": float(p.t1), "a": int(p.a), "b": int(p.b),
                   "x": float(p.x), "y": float(p.y), "z": float(p.z)} for p in meta.phases]
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return {"loaded": False, "source": "cd_meta", "items": []}, {"source": "cd_meta", "items": []}
    return ({"loaded": loaded, "source": "cd_meta", "items": events},
            {"source": "cd_meta", "items": phases})


# ---------------------------------------------------------------------------
# Structured record creation, read/write and legacy fallback
# ---------------------------------------------------------------------------

def _default_classification(channels):
    measurement = channels.get("measurement")
    evidence = EVIDENCE_VERIFIED if measurement == "decoded_keys" else EVIDENCE_UNKNOWN
    variable = channels.get("variable_channel_count")
    static = None if variable is None else (channels.get("keyed_channel_count", 0) > 0 and variable == 0)
    return {
        "scope": channels.get("scope", SCOPE_IMPORT),
        "facts": {
            "scope": channels.get("scope", SCOPE_IMPORT),
            "measurement": channels.get("measurement"),
            "evidence_level": evidence,
            "keyed_tracks": channels.get("keyed_tracks"),
            "variable_channels": variable,
            "constant_channels": channels.get("constant_channel_count"),
            "constant_offset_channels": channels.get("constant_offset_channel_count"),
            "root_channels": sorted({r.get("name") for r in channels.get("root_channels", [])
                                     if r.get("name")}),
        },
        "structure": {
            "label": "Unknown",
            "keyed_tracks": channels.get("keyed_tracks"),
            "keyed_channels": channels.get("keyed_channel_count"),
            "variable_channels": variable,
            "constant_channels": channels.get("constant_channel_count"),
            "constant_offset_channels": channels.get("constant_offset_channel_count"),
            "static_pose": static,
            "evidence_level": evidence,
            "basis": [],
        },
        "function": {
            "label": "Unknown",
            "evidence_level": EVIDENCE_UNKNOWN,
            "basis": [],
        },
        "hypotheses": [],
        "undecoded": ["functional role not measured; unknown flags remain raw"],
    }


def _identity(action, source, logical_path, name, data=None, template=None):
    return {
        "source": source,
        "logical_path": _clean_name(logical_path),
        "name": name or (source.rsplit("/", 1)[-1].rsplit(".", 1)[0] if source else action.name),
        "content_sha256": hashlib.sha256(data).hexdigest() if isinstance(data, (bytes, bytearray)) else None,
        "size_bytes": len(data) if isinstance(data, (bytes, bytearray)) else None,
        "template": template if template is not None else action.get("cd_template"),
        "is_new_clip": bool("cd_template" in action),
    }


def _tag_text(header):
    try:
        return header.text
    except (AttributeError, UnicodeDecodeError, ValueError):
        return None


def from_import(action, path, data, header, td, armature=None):
    """Build and store structured metadata for a freshly imported clip."""
    logical = None
    try:
        from . import packs
        logical = packs.cached_clip(path)
    except (ImportError, ValueError, OSError, AttributeError):
        logical = None
    if not logical and isinstance(action.get("cd_batch_clip"), str):
        logical = action.get("cd_batch_clip")
    lead = td.lead
    declared_raw = lead.skeleton
    declared = _decode_bytes(declared_raw) if declared_raw is not None else None
    skeleton_used = armature.get("cd_game_path") if armature is not None else None
    channels = summarize_channels(td)
    try:
        from . import analysis
        faces = analysis.face_bones_from_armature(armature)
        classification = analysis.classify_channels(channels, scope=SCOPE_IMPORT,
                                                    face_bones=faces)
    except Exception:
        classification = _default_classification(channels)
    events, phases = _events_from_action(action)
    try:
        from . import motion
        source_motion = motion._json_safe(
            motion.source_motion_summary(td, header, max_samples=120))
    except Exception:
        source_motion = None
    record = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "storage": "structured",
        "identity": _identity(action, path, logical, None, data),
        "intrinsic": {
            "format": "paa",
            "format_version": int(header.version),
            "header_flags": int(header.flags),
            "lod": bool(td.lod),
            "tag_marker": int(header.tag_marker),
            "tag_raw_hex": bytes(header.tag).hex(),
            "tag_text": _tag_text(header),
            "source_hash": int(header.source_hash),
            "duration": float(lead.duration),
            "sample_rate": 30,
            "lod_tick_frames": 6,
            "frame_count": int(round(float(lead.duration) * 30)),
            "kind_slots": int(lead.slots),
            "skeleton_declared": declared,
            "skeleton_declared_raw_hex": (bytes(declared_raw).hex() if declared_raw is not None else None),
            "skeleton_used": skeleton_used,
            "rec1": list(lead.rec1) if lead.rec1 is not None else None,
            "rec2": list(lead.rec2) if lead.rec2 is not None else None,
            "ref_scale": float(lead.ref_scale) if lead.ref_scale is not None else None,
        },
        "channels": channels,
        "classification": classification,
        "provenance": {"contexts": [], "blends": {}},
        "events": events,
        "phases": phases,
        "source_motion": source_motion,
    }
    write(action, record)
    return record


def _legacy_record(action):
    source = action.get("cd_source") if isinstance(action.get("cd_source"), str) else None
    channels = _legacy_channels(action)
    duration = action.get("cd_duration") if "cd_duration" in action else None
    rec1 = list(action["cd_rec1"]) if "cd_rec1" in action else None
    template = action.get("cd_template")
    events, phases = _events_from_action(action)
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "storage": "legacy_0.45.1",
        "identity": _identity(action, source, action.get("cd_batch_clip"), None, template=template),
        "intrinsic": {
            "format": "paa",
            "format_version": None,
            "header_flags": None,
            "lod": bool(action.get("cd_lod")) if "cd_lod" in action else None,
            "tag_marker": None,
            "tag_raw_hex": None,
            "tag_text": None,
            "source_hash": None,
            "duration": float(duration) if duration is not None else None,
            "sample_rate": 30,
            "lod_tick_frames": 6,
            "frame_count": int(round(float(duration) * 30)) if duration is not None else None,
            "kind_slots": None,
            "skeleton_declared": None,
            "skeleton_declared_raw_hex": None,
            "skeleton_used": None,
            "rec1": rec1,
            "rec2": None,
            "ref_scale": None,
        },
        "channels": channels,
        "classification": _default_classification(channels),
        "provenance": {"contexts": [], "blends": {}},
        "events": events,
        "phases": phases,
        "source_motion": None,
    }


def _raw_property(action):
    value = action.get(PROPERTY)
    if not isinstance(value, str):
        return None
    try:
        data = json.loads(value)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _ensure_sections(data, action):
    data.setdefault("schema", SCHEMA)
    data.setdefault("schema_version", SCHEMA_VERSION)
    data.setdefault("storage", "structured")
    data.setdefault("identity", _identity(action, action.get("cd_source") if isinstance(action.get("cd_source"), str) else None, None, None))
    data.setdefault("intrinsic", {})
    data.setdefault("channels", _legacy_channels(action))
    data.setdefault("classification", _default_classification(data["channels"]))
    data["classification"].setdefault("scope", data["channels"].get("scope", SCOPE_IMPORT))
    data["channels"].setdefault("scope", SCOPE_IMPORT if data.get("storage") == "structured"
                                else SCOPE_LEGACY if data.get("storage") == "legacy_0.45.1"
                                else SCOPE_IMPORT)
    prov = data.setdefault("provenance", {})
    prov.setdefault("contexts", [])
    prov.setdefault("blends", {})
    events, phases = _events_from_action(action)
    data["events"] = events
    data["phases"] = phases
    data.setdefault("source_motion", None)
    return data


def read(action):
    """Return the structured metadata for Action, with legacy fallback."""
    data = _raw_property(action)
    if data is None:
        data = _legacy_record(action)
        return _ensure_sections(data, action)
    data = _copy(data)
    return _ensure_sections(data, action)


def write(action, data):
    """Persist a structured metadata record without touching legacy cd_* props."""
    data = _copy(data)
    data["schema"] = SCHEMA
    data.setdefault("schema_version", SCHEMA_VERSION)
    if data.get("storage") == "legacy_0.45.1":
        data["migrated_from"] = "legacy_0.45.1"
        data["storage"] = "structured"
    else:
        data.setdefault("storage", "structured")
    _ensure_sections(data, action)
    action[PROPERTY] = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True,
                                  default=_json_default_number)
    return data


def has_structured(action):
    data = _raw_property(action)
    return isinstance(data, dict) and data.get("schema") == SCHEMA


def mark_new_clip(action, template):
    data = read(action)
    data.setdefault("identity", {})["template"] = template
    data["identity"]["is_new_clip"] = True
    if template and not data["identity"].get("source"):
        data["identity"]["source"] = template
    write(action, data)
    return data


def update_identity(action, **fields):
    if not has_structured(action):
        return None
    data = read(action)
    identity = data.setdefault("identity", {})
    changed = False
    for key, value in fields.items():
        if value is not None:
            identity[key] = value
            changed = True
    return write(action, data) if changed else data


def update_duration(action, duration):
    if not has_structured(action):
        return None
    data = read(action)
    intrinsic = data.setdefault("intrinsic", {})
    intrinsic["duration"] = float(duration)
    intrinsic["frame_count"] = int(round(float(duration) * 30))
    return write(action, data)


def set_classification(action, label, evidence_level, basis=(), details=None):
    """Store an explicit functional label and its evidence level.

    This never infers additivity from a clip name or a bone count; callers
    must provide the evidence basis explicitly.
    """
    if evidence_level not in EVIDENCE_LEVELS:
        raise ValueError(f"evidence_level must be one of {', '.join(EVIDENCE_LEVELS)}")
    label = str(label or "unknown").strip().lower()
    if "additive" in label and not basis:
        raise ValueError("an additive classification requires an explicit evidence basis")
    data = read(action)
    function = data.setdefault("classification", {}).setdefault("function", {})
    function["label"] = label
    function["evidence_level"] = evidence_level
    function["basis"] = _copy(list(basis))
    if details:
        function["details"] = _copy(details)
    write(action, data)
    return function


# ---------------------------------------------------------------------------
# Provenance resolution (CharacterInfo / package / chart / include / blend)
# ---------------------------------------------------------------------------

def _blend_root_value(value):
    """Convert a JSON-friendly blend root value, avoiding raw byte blobs."""
    from .formats import motionblend
    if isinstance(value, motionblend.ObjList):
        return [ _blend_root_value(item.values) for item in value.items ]
    if isinstance(value, (list, tuple)):
        return [ _blend_root_value(v) for v in value ]
    if isinstance(value, bytes):
        return _decode_bytes(value)
    if isinstance(value, dict):
        return {str(k): _blend_root_value(v) for k, v in value.items()}
    return value


def blend_summary(path, blend):
    """Compact parameters and structure of a parsed motion blend."""
    root = blend.root.values
    dims = []
    raw_dims = root.get("_dimensions")
    if raw_dims is not None and hasattr(raw_dims, "items"):
        for item in raw_dims.items:
            vals = item.values
            dims.append({
                "name": _decode_bytes(vals.get("_dimensionType")),
                "enable_parameter_calculation": bool(vals.get("_enableParameterCalculation", False)),
            })
    phase_info = []
    raw_phases = root.get("_phaseInfo")
    if raw_phases is not None and hasattr(raw_phases, "items"):
        for item in raw_phases.items:
            phase_info.append(list(item.values.get("_phases", [])))
    raw_names = root.get("_animationFileNames", [])
    clip_paths = []
    from . import actioncharts
    for raw in raw_names:
        text = raw.decode("ascii", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
        clip_paths.append(actioncharts.clip_name(text) or _decode_bytes(raw))
    examples = root.get("_motionExamples")
    fields = {}
    known = {
        "_skeletonFileName", "_animationFileNames", "_numPhases", "_dimensions",
        "_thirdDimensionSplitInfo", "_parameterMinMax", "_keepInitialBlendWeights",
        "_weightSmoothingMinSpeed", "_weightSmoothingMaxSpeed", "_phaseInfo",
        "_motionExamples", "_delaunayTriangles", "_delaunayPointIndexMap",
    }
    for key, value in root.items():
        if key in known:
            continue
        try:
            fields[key] = _blend_root_value(value)
        except (TypeError, ValueError, RecursionError):
            pass
    return {
        "path": path,
        "skeleton_file": _decode_bytes(root.get("_skeletonFileName")),
        "clip_paths": clip_paths,
        "dimensions": dims,
        "parameter_min_max": list(root.get("_parameterMinMax", [])),
        "third_dimension_split_info": list(root.get("_thirdDimensionSplitInfo", [])),
        "num_phases": root.get("_numPhases"),
        "phase_info": phase_info,
        "keep_initial_blend_weights": root.get("_keepInitialBlendWeights"),
        "weight_smoothing_min_speed": root.get("_weightSmoothingMinSpeed"),
        "weight_smoothing_max_speed": root.get("_weightSmoothingMaxSpeed"),
        "example_count": len(examples.items) if examples is not None and hasattr(examples, "items") else 0,
        "fields": fields,
    }


def _append_unique(rows, row):
    key = _canonical(row)
    for existing in rows:
        if _canonical(existing) == key:
            return
    rows.append(row)


def _merge_reference_lists(old, new):
    out = {k: _copy(v) if not isinstance(v, list) else _copy(v) for k, v in old.items()}
    for key, value in new.items():
        if isinstance(value, list):
            target = out.setdefault(key, [])
            if not isinstance(target, list):
                target = out[key] = []
            for item in value:
                _append_unique(target, item)
        elif key not in out or out[key] is None:
            out[key] = _copy(value)
    return out


def _merge_context_entry(old, new):
    merged = _copy(old)
    merged["references"] = _merge_reference_lists(old.get("references", {}), new.get("references", {}))
    if "compatibility" in new:
        compat = merged.setdefault("compatibility", {})
        for key, value in new["compatibility"].items():
            compat.setdefault(key, _copy(value))
    for key, value in new.items():
        if key in ("references", "compatibility", "context", "clip_path"):
            continue
        if key not in merged or merged[key] is None:
            merged[key] = _copy(value)
    return merged


def _merge_preserving(old, new):
    if isinstance(old, dict) and isinstance(new, dict):
        out = _copy(old)
        for key, value in new.items():
            if key not in out:
                out[key] = _copy(value)
            else:
                out[key] = _merge_preserving(out[key], value)
        return out
    return _copy(old)


def merge_provenance(action, contexts=(), blends=None):
    """Merge provenance contexts and blend summaries without overwriting old ones."""
    data = read(action)
    prov = data.setdefault("provenance", {"contexts": [], "blends": {}})
    prov.setdefault("contexts", [])
    prov.setdefault("blends", {})
    index = {}
    for i, entry in enumerate(prov["contexts"]):
        key = _canonical({"clip_path": entry.get("clip_path"), "context": entry.get("context")})
        index[key] = i
    for entry in contexts:
        entry = _copy(entry)
        key = _canonical({"clip_path": entry.get("clip_path"), "context": entry.get("context")})
        if key in index:
            i = index[key]
            prov["contexts"][i] = _merge_context_entry(prov["contexts"][i], entry)
        else:
            index[key] = len(prov["contexts"])
            prov["contexts"].append(entry)
    for path, summary in (blends or {}).items():
        if path in prov["blends"]:
            prov["blends"][path] = _merge_preserving(prov["blends"][path], summary)
        else:
            prov["blends"][path] = _copy(summary)
    write(action, data)
    return prov


def _chart_blend_path(raw):
    from . import actioncharts
    path = actioncharts.normalized_path(raw)
    if not path.startswith(actioncharts.BLENDS):
        path = actioncharts.BLENDS + path.removeprefix("motionblending/")
    if not path.endswith(actioncharts.BLEND_SUFFIX):
        path += actioncharts.BLEND_SUFFIX
    return path


def _compatibility(idx, clip_name, skeleton, *, direct=False, additive=False):
    if not skeleton:
        return {"skeleton": None, "status": "unknown", "reason": "no target skeleton given"}
    try:
        from . import creatures
        key = skeleton[:-4] if skeleton.endswith(".pab") else skeleton
        rig = creatures._rig_hashes(idx, key)
        if not rig:
            return {"skeleton": skeleton, "status": "unknown",
                    "reason": f"skeleton {key}.pab has no readable bones"}
        check = creatures._check_clip(idx, clip_name, key, rig)
        check = creatures._classify_check(check, direct=direct, additive=additive)
        return {
            "skeleton": skeleton,
            "status": check.status,
            "reason": check.reason,
            "declared_skeleton": check.declared or None,
            "owner": check.owner or None,
            "evidence": check.evidence or None,
            "tracks": check.tracks,
            "matched": check.matched,
            "unknown": check.unknown,
        }
    except _UNREADABLE as exc:
        return {"skeleton": skeleton, "status": "unknown", "reason": str(exc)}


def _record_graph(idx, root_contexts, skeleton, clip_names=None):
    from . import actioncharts, creatures, packs
    targets = None if clip_names is None else {name.lower() for name in clip_names}
    blend_summaries = {}

    def chart(path):
        try:
            return creatures.cached_chart(idx, path)
        except Exception:
            return None

    def blend(path):
        try:
            parsed = creatures.cached_blend(idx, path)
        except Exception:
            return None
        if path not in blend_summaries:
            blend_summaries[path] = blend_summary(path, parsed)
        return parsed

    by_clip = {}
    for root_ctx in root_contexts:
        root = root_ctx["root_chart"]
        root_refs = {}
        blend_nodes = []
        stack = [(root, (root,))]
        seen = set()
        while stack:
            path, chain = stack.pop()
            state_key = (path, chain)
            if state_key in seen or path in chain[:-1] or len(chain) > 64:
                continue
            seen.add(state_key)
            c = chart(path)
            if c is None:
                continue
            owner = {}
            for action_entry in c.actions:
                for i in range(action_entry.node_first, action_entry.node_first + action_entry.node_count):
                    owner[i] = action_entry.key_hash
            table = actioncharts._table(c)
            for i, node in enumerate(c.nodes):
                raw = c.anim_path(node)
                name = actioncharts.clip_name(raw) if raw else None
                if (name and packs.MOTION + name + ".paa" in idx.by_path
                        and (targets is None or name.lower() in targets)):
                    refs = root_refs.setdefault(name.lower(), {
                        "direct_nodes": [], "included_nodes": [], "blends": {}})
                    row = {"chart": path, "node": i, "action_key": owner.get(i, 0)}
                    if len(chain) == 1 and path == root:
                        _append_unique(refs["direct_nodes"], row)
                    else:
                        row["via"] = list(chain)
                        _append_unique(refs["included_nodes"], row)
                for field in ("blend_index_a", "blend_index_b"):
                    index = getattr(node.header, field, 0xFFFF)
                    if index < len(c.strings[5]) and c.strings[5][index]:
                        blend_path = _chart_blend_path(c.strings[5][index])
                        blend_nodes.append((blend_path, path, i, field, chain))
            for index in c.include_names:
                if index < len(c.strings[0]) and c.strings[0][index]:
                    child = actioncharts.chart_path(c.strings[0][index])
                    stack.append((child, (*chain, child)))

        for blend_path, chart_path, node_i, field, chain in blend_nodes:
            parsed = blend(blend_path)
            if parsed is None:
                continue
            root_vals = parsed.root.values
            raw_names = root_vals.get("_animationFileNames", [])
            names = [actioncharts.clip_name(raw.decode("ascii", "replace")
                                            if isinstance(raw, (bytes, bytearray)) else str(raw))
                     for raw in raw_names]
            examples = root_vals.get("_motionExamples")
            example_items = examples.items if examples is not None and hasattr(examples, "items") else []
            for slot, clip_name in enumerate(names):
                if not clip_name:
                    continue
                clip_name = clip_name.lower()
                if targets is not None and clip_name not in targets:
                    continue
                refs = root_refs.setdefault(clip_name, {
                    "direct_nodes": [], "included_nodes": [], "blends": {}})
                blend_key = (blend_path, slot)
                if blend_key not in refs["blends"]:
                    refs["blends"][blend_key] = {
                        "blend": blend_path,
                        "slot": slot,
                        "example_indices": [],
                        "examples": [],
                        "via": [],
                    }
                entry = refs["blends"][blend_key]
                via = {"chart": chart_path, "node": node_i, "field": field}
                if chain and len(chain) > 1:
                    via["via"] = list(chain)
                _append_unique(entry["via"], via)
                for ex_i, example in enumerate(example_items):
                    vals = example.values
                    indices = list(vals.get("_animationDataIndex", []))
                    if slot in indices or (not indices and slot == 0):
                        if ex_i not in entry["example_indices"]:
                            entry["example_indices"].append(ex_i)
                        detail = {
                            "index": ex_i,
                            "parameters": list(vals.get("_parameters", [])),
                            "probability": list(vals.get("_animationDataProbability", [])),
                        }
                        try:
                            detail["phases"] = _blend_root_value(vals.get("_phases"))
                        except (TypeError, ValueError):
                            pass
                        _append_unique(entry["examples"], detail)

        for clip_name, refs in root_refs.items():
            additive = any("additiveset" in str(node.get("chart", "")).lower()
                           for node in (*refs["direct_nodes"], *refs["included_nodes"]))
            if not additive:
                additive = any("additiveset" in str(via.get("chart", "")).lower()
                               for blend in refs["blends"].values()
                               for via in blend.get("via", ()))
            entry = {
                "clip_path": clip_name,
                "context": {
                    "kind": "character_record",
                    "package": root_ctx.get("package"),
                    "package_slot": root_ctx.get("package_slot"),
                    "root_chart": root,
                    "skeleton": skeleton,
                },
                "references": {
                    "direct_nodes": refs["direct_nodes"],
                    "included_nodes": refs["included_nodes"],
                    "blends": sorted(refs["blends"].values(),
                                     key=lambda b: (b["blend"], b["slot"])),
                },
                "compatibility": _compatibility(idx, clip_name, skeleton,
                                                direct=bool(refs["direct_nodes"]),
                                                additive=additive),
            }
            by_clip.setdefault(clip_name, []).append(entry)
    return by_clip, blend_summaries


def _attach_character(entries, record):
    out = []
    for entry in entries:
        context = dict(entry.get("context", {}))
        context["character"] = {
            "source": record.source,
            "key": record.key,
            "name": record.name,
        }
        item = dict(entry)
        item["context"] = context
        out.append(item)
    return out


def record_provenance(idx, catalog, record, clip_names=None):
    """Resolve CharacterInfo/package/chart/include/blend provenance contexts.

    Returns {"clips": {clip_name: [context entries]}, "blends": {path: summary}}.
    Structural graph results are cached per package/root context and shared
    by every CharacterInfo record using the same package.
    """
    cache = getattr(catalog, "_clipdata_provenance", None)
    if cache is None:
        cache = catalog._clipdata_provenance = {}
    key = (record.source, record.key)
    if key not in cache:
        details = catalog.details(record)
        skeleton = catalog._skeleton(details)
        skeleton_path = skeleton + ".pab" if skeleton and not skeleton.endswith(".pab") else skeleton
        root_contexts = []
        for package_name, charts in details.packages:
            for slot_name, chart_path in charts:
                root_contexts.append({
                    "package": package_name,
                    "package_slot": slot_name,
                    "root_chart": _clean_path(chart_path),
                })
        if not root_contexts:
            cache[key] = ({"clips": {}, "blends": {}}, {})
            return cache[key][0]
        graph_key = (_canonical(root_contexts), skeleton_path)
        graph_cache = getattr(catalog, "_clipdata_graph_cache", None)
        if graph_cache is None:
            graph_cache = catalog._clipdata_graph_cache = {}
        if graph_key not in graph_cache:
            graph_cache[graph_key] = _record_graph(idx, root_contexts, skeleton_path)
        raw_clips, blends = graph_cache[graph_key]
        decorated = {name: _attach_character(entries, record)
                     for name, entries in raw_clips.items()}
        cache[key] = ({"clips": decorated, "blends": blends}, graph_key)
    data = cache[key][0]
    clips = data["clips"]
    if clip_names is not None:
        wanted = {name.lower() for name in clip_names}
        clips = {name: entries for name, entries in clips.items() if name in wanted}
    return {"clips": clips, "blends": data["blends"]}


def _clean_path(path):
    from . import actioncharts
    return actioncharts.chart_path(path)


def attach_record_provenance(actions, idx, catalog, record, clip_names=None):
    """Merge a record's provenance and blend summaries into imported Actions.

    `actions` may be {clip_name: action} or a single Action. Existing
    provenance contexts are kept; nothing is overwritten.
    """
    if actions is None:
        return None
    single = not isinstance(actions, dict)
    if single:
        if not clip_names:
            return None
        mapping = {_clean_name(clip_names): actions}
    else:
        mapping = {_clean_name(name): action for name, action in actions.items()}
    names = list(mapping) if clip_names is None else list(dict.fromkeys([_clean_name(clip_names), *mapping]))
    data = record_provenance(idx, catalog, record, names)
    for name, action in mapping.items():
        if action is None:
            continue
        entries = data["clips"].get(name, [])
        used_blend_paths = set()
        for entry in entries:
            for blend in entry.get("references", {}).get("blends", []):
                if blend.get("blend"):
                    used_blend_paths.add(blend["blend"])
        summaries = {path: data["blends"][path] for path in used_blend_paths if path in data["blends"]}
        if entries or summaries:
            merge_provenance(action, entries, summaries)
    return data
