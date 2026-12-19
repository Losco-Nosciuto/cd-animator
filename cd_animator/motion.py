"""Diagnostic motion, event, contact and blend-parameter inspection (M5).

This module measures what a clip or Blender Action actually does, without
converting units implicitly and without trying to reproduce the game's
character controller. It separates:

* raw source clip keys (decoded `.paa` key units, no metre assumption);
* Blender pose-basis F-Curve values (imported source magnitudes in bone basis);
* Blender armature-local space (object transform excluded);
* Blender world space (object location/rotation/scale included);
* root travel channels (`B_MoveControl_01`, `Bip01`), articulated skeletal
  motion of the body/feet, and the composed world trajectory;
* measured events/phases from `cd_meta`, keeping unknown semantics explicit;
* heuristic, non-destructive limb/ground-contact and gait diagnostics;
* measured kinematics versus motion-blend parameters (Right/Forward/
  TurningSpeed), marked as deduced correspondence rather than runtime proof.

No scene, Action or original asset is modified: Action pose evaluation is
computed directly from its F-Curves and the armature's rest matrices.
"""

from __future__ import annotations

import copy
import hashlib
import math
import re
import struct
from array import array
from collections import Counter, OrderedDict

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from . import meta, retarget

MOTION_VERSION = 1
FPS = 30.0
MAX_CACHE = 128
MOTION_CACHE = OrderedDict()

UP_AXIS = (0.0, 0.0, 1.0)
# Import convention from convert.py: game forward -Z/left +X becomes Blender
# forward -Y/left +X. This is an explicit convention, not a source assumption.
ARM_FORWARD = (0.0, -1.0, 0.0)
ARM_RIGHT = (-1.0, 0.0, 0.0)

DEFAULT_CONTACT_SPEED_THRESHOLD = 1.0
DEFAULT_CONTACT_RELATIVE_SPEED_FRACTION = 0.5
DEFAULT_HEIGHT_TOLERANCE = 0.05
DEFAULT_LOOP_POSITION_TOLERANCE = 1e-4
DEFAULT_LOOP_ROTATION_TOLERANCE_DEG = 0.1
DEFAULT_MAX_SAMPLES = 600

_CHECK_FOOT = re.compile(r"(?:^|[._ ])(?:foot|toe|hoof|paw)(?:[._0-9 ]|$)", re.IGNORECASE)
_SIDE_LEFT = re.compile(r"(?:^|[._ ])l(?:[._ ]|$)|\bleft\b|_l$", re.IGNORECASE)
_SIDE_RIGHT = re.compile(r"(?:^|[._ ])r(?:[._ ]|$)|\bright\b|_r$", re.IGNORECASE)


def clear_cache():
    MOTION_CACHE.clear()


def cache_info():
    return {"motion_entries": len(MOTION_CACHE), "version": MOTION_VERSION}


def _remember(key, value):
    if key in MOTION_CACHE:
        MOTION_CACHE.move_to_end(key)
    MOTION_CACHE[key] = value
    while len(MOTION_CACHE) > MAX_CACHE:
        MOTION_CACHE.popitem(last=False)


def _vec(value):
    return [float(value[0]), float(value[1]), float(value[2])]


def _quat_wxyz(quat):
    return [float(quat.w), float(quat.x), float(quat.y), float(quat.z)]


def _clamp(value, low, high):
    return max(low, min(high, value))


def _clean_float(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _json_safe(value):
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, float):
        return _clean_float(value)
    if isinstance(value, (Vector, Quaternion, Euler)):
        return [_json_safe(float(v)) for v in value]
    if isinstance(value, (int, str, bool)) or value is None:
        return value
    return str(value)


def _angle_between(q1, q2):
    """Minimal angle in degrees between two orientations (quaternion sign-free)."""
    dot = abs(q1.w * q2.w + q1.x * q2.x + q1.y * q2.y + q1.z * q2.z)
    return math.degrees(2.0 * math.acos(_clamp(dot, 0.0, 1.0)))


def _rel_quat(q1, q0):
    """World/armature rotation applied from q0 to q1: q1 @ q0^-1."""
    q = q1 @ q0.inverted()
    q.normalize()
    return q


def _twist_angle(q, axis):
    """Signed twist of quaternion about unit axis (radians, [-pi, pi])."""
    if q.w < 0.0:
        q = -q
    proj = q.x * axis[0] + q.y * axis[1] + q.z * axis[2]
    return 2.0 * math.atan2(proj, q.w)


def _yaw_deg_from_step(q_rel, axis=UP_AXIS):
    a = _twist_angle(q_rel, axis)
    while a > math.pi:
        a -= 2.0 * math.pi
    while a <= -math.pi:
        a += 2.0 * math.pi
    return math.degrees(a)


def _trajectory_metrics(frames, positions, rotations, fps=FPS, up_axis=UP_AXIS):
    """Quantitative trajectory metrics in the coordinate units supplied."""
    n = len(positions)
    if not n:
        return None
    duration = max((frames[-1] - frames[0]) / fps, 0.0) if n > 1 else 0.0
    start = Vector(positions[0])
    end = Vector(positions[-1])
    net = end - start
    path_length = 0.0
    step_vectors = []
    step_distances = []
    step_times = []
    for i in range(1, n):
        dt = max((frames[i] - frames[i - 1]) / fps, 1e-9)
        dist = (Vector(positions[i]) - Vector(positions[i - 1])).length
        path_length += dist
        step_distances.append(dist / dt)
        step_vectors.append((Vector(positions[i]) - Vector(positions[i - 1])) / dt)
        step_times.append((frames[i] - frames[i - 1]) / fps)
    mean_speed = path_length / duration if duration > 0.0 else 0.0
    max_speed = max(step_distances) if step_distances else 0.0
    peak_index = max(range(len(step_distances)), key=lambda i: step_distances[i]) if step_distances else 0
    median_speed = 0.0
    if step_distances:
        ordered = sorted(step_distances)
        mid = len(ordered) // 2
        median_speed = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) * 0.5
    max_speed_time = ((frames[peak_index] + frames[peak_index + 1]) * 0.5 - frames[0]) / fps if step_distances else 0.0
    initial_velocity = step_vectors[0] if step_vectors else Vector((0.0, 0.0, 0.0))
    final_velocity = step_vectors[-1] if step_vectors else Vector((0.0, 0.0, 0.0))
    average_velocity = net / duration if duration > 0.0 else Vector((0.0, 0.0, 0.0))
    horizontal_net = math.hypot(net.x, net.y)

    out = {
        "samples": n,
        "duration_s": duration,
        "start_position": _vec(start),
        "end_position": _vec(end),
        "net_displacement": _vec(net),
        "net_displacement_length": float(net.length),
        "net_horizontal_displacement": float(horizontal_net),
        "path_length": float(path_length),
        "net_to_path_ratio": float(net.length / path_length) if path_length > 1e-12 else None,
        "speed": {
            "mean": float(mean_speed),
            "median": float(median_speed),
            "max": float(max_speed),
            "max_time_s": float(max_speed_time),
            "units_per_second": True,
        },
        "velocity": {
            "average": _vec(average_velocity),
            "initial": _vec(initial_velocity),
            "final": _vec(final_velocity),
            "initial_speed": float(initial_velocity.length),
            "final_speed": float(final_velocity.length),
        },
        "orientation": None,
    }
    valid_rotations = rotations is not None and len(rotations) == n and all(q is not None for q in rotations)
    if valid_rotations:
        q0 = Quaternion(rotations[0])
        q1 = Quaternion(rotations[-1])
        q_rel = _rel_quat(q1, q0)
        if q_rel.w < 0.0:
            q_rel = -q_rel
        net_angle = math.degrees(2.0 * math.acos(_clamp(q_rel.w, 0.0, 1.0)))
        axis = Vector((q_rel.x, q_rel.y, q_rel.z))
        if axis.length > 1e-12:
            axis.normalize()
        else:
            axis = Vector((0.0, 0.0, 0.0))
        accumulated_deg = 0.0
        yaw_accum = 0.0
        max_ang_speed = 0.0
        max_ang_time = 0.0
        for i in range(1, n):
            dt = max((frames[i] - frames[i - 1]) / fps, 1e-9)
            dq = _rel_quat(Quaternion(rotations[i]), Quaternion(rotations[i - 1]))
            dq_sign = dq if dq.w >= 0.0 else -dq
            ang = math.degrees(2.0 * math.acos(_clamp(dq_sign.w, 0.0, 1.0)))
            accumulated_deg += ang
            if ang / dt > max_ang_speed:
                max_ang_speed = ang / dt
                max_ang_time = ((frames[i - 1] + frames[i]) * 0.5 - frames[0]) / fps
            if up_axis is not None:
                yaw_accum += _yaw_deg_from_step(dq, up_axis)
        orientation = {
            "quaternion_format": "wxyz",
            "start_quaternion": _quat_wxyz(q0),
            "end_quaternion": _quat_wxyz(q1),
            "net_rotation_deg": float(net_angle),
            "net_rotation_axis": _vec(axis) if axis.length > 1e-12 else None,
            "accumulated_3d_rotation_deg": float(accumulated_deg),
            "angular_speed": {
                "mean_deg_per_second": float(accumulated_deg / duration) if duration > 0.0 else 0.0,
                "max_deg_per_second": float(max_ang_speed),
                "max_time_s": float(max_ang_time),
            },
        }
        if up_axis is not None:
            orientation["effective_yaw_deg"] = float(yaw_accum)
            orientation["effective_yaw_amplitude_deg"] = float(abs(yaw_accum))
            orientation["up_axis"] = _vec(up_axis)
            orientation["yaw_note"] = ("signed accumulated twist around the declared axis; "
                                       "source up-axis convention is not assumed")
        out["orientation"] = orientation
    return out


# ---------------------------------------------------------------------------
# F-Curve-only pose evaluation (non-invasive)
# ---------------------------------------------------------------------------

def _curve_map(fcurves):
    bones = {}
    for fc in fcurves:
        path = fc.data_path
        if not path.startswith('pose.bones["'):
            continue
        bone, _, prop = path[len('pose.bones["'):].partition('"].')
        if prop in ("location", "rotation_quaternion", "rotation_euler",
                    "rotation_axis_angle", "scale"):
            bones.setdefault(bone, {}).setdefault(prop, {})[fc.array_index] = fc
    return bones


def _eval_channel(mapping, index, default, frame):
    fc = mapping.get(index)
    if fc is None:
        return float(default)
    try:
        return float(fc.evaluate(frame))
    except (ValueError, TypeError):
        return float(default)


def _basis_matrix(curves_for_bone, frame):
    loc = Vector((
        _eval_channel(curves_for_bone.get("location", {}), 0, 0.0, frame),
        _eval_channel(curves_for_bone.get("location", {}), 1, 0.0, frame),
        _eval_channel(curves_for_bone.get("location", {}), 2, 0.0, frame),
    ))
    q = None
    qmap = curves_for_bone.get("rotation_quaternion", {})
    if qmap:
        q = Quaternion((
            _eval_channel(qmap, 0, 1.0, frame),
            _eval_channel(qmap, 1, 0.0, frame),
            _eval_channel(qmap, 2, 0.0, frame),
            _eval_channel(qmap, 3, 0.0, frame),
        ))
    emap = curves_for_bone.get("rotation_euler", {})
    if q is None and emap:
        e = Euler((
            _eval_channel(emap, 0, 0.0, frame),
            _eval_channel(emap, 1, 0.0, frame),
            _eval_channel(emap, 2, 0.0, frame),
        ), "XYZ")
        q = e.to_quaternion()
    amap = curves_for_bone.get("rotation_axis_angle", {})
    if q is None and amap:
        angle = _eval_channel(amap, 0, 0.0, frame)
        axis = (_eval_channel(amap, 1, 0.0, frame),
                _eval_channel(amap, 2, 0.0, frame),
                _eval_channel(amap, 3, 1.0, frame))
        q = Quaternion(axis, angle)
    if q is None:
        q = Quaternion((1.0, 0.0, 0.0, 0.0))
    if q.magnitude <= 1e-12:
        q = Quaternion((1.0, 0.0, 0.0, 0.0))
    else:
        q.normalize()
    smap = curves_for_bone.get("scale", {})
    scale = Vector((
        _eval_channel(smap, 0, 1.0, frame),
        _eval_channel(smap, 1, 1.0, frame),
        _eval_channel(smap, 2, 1.0, frame),
    ))
    return (Matrix.Translation(loc) @ q.to_matrix().to_4x4()
            @ Matrix.Diagonal((scale.x, scale.y, scale.z, 1.0)))


class _PoseSampler:
    """Evaluate an Action's pose matrices in armature space from its F-Curves."""

    def __init__(self, armature_data, fcurves):
        self.bones = {b.name: b for b in armature_data.bones} if armature_data else {}
        self.curves = _curve_map(fcurves)
        self._relative_rest = {}
        for name, bone in self.bones.items():
            if bone.parent is not None and bone.parent.name in self.bones:
                self._relative_rest[name] = bone.parent.matrix_local.inverted() @ bone.matrix_local
            else:
                self._relative_rest[name] = bone.matrix_local.copy()
        self._frame_cache = {}

    def has_bone(self, name):
        return name in self.bones

    def pose_matrix(self, name, frame):
        if name not in self.bones:
            return None
        fkey = float(frame)
        cache = self._frame_cache.setdefault(fkey, {})
        if name in cache:
            return cache[name]
        bone = self.bones[name]
        if bone.parent is not None and bone.parent.name in self.bones:
            parent_matrix = self.pose_matrix(bone.parent.name, frame)
            base = parent_matrix @ self._relative_rest[name]
        else:
            base = self._relative_rest[name]
        matrix = base @ _basis_matrix(self.curves.get(name, {}), frame)
        cache[name] = matrix
        return matrix

    def keyed_bone_names(self):
        return sorted(self.curves)


def _curve_channel_metrics(curves_for_bone, frames, fps):
    """Evaluate raw pose-basis curve values (imported source-key magnitudes)."""
    has_pos = bool(curves_for_bone.get("location"))
    has_rot = bool(curves_for_bone.get("rotation_quaternion") or
                   curves_for_bone.get("rotation_euler") or
                   curves_for_bone.get("rotation_axis_angle"))
    if not has_pos and not has_rot:
        return None
    positions = []
    rotations = []
    for f in frames:
        basis = _basis_matrix(curves_for_bone, f)
        positions.append(basis.translation.copy())
        rotations.append(basis.to_quaternion())
    metrics = _trajectory_metrics(frames, positions, rotations if has_rot else None,
                                  fps=fps, up_axis=None)
    key_counts = {}
    for prop, mapping in curves_for_bone.items():
        if prop in ("location", "rotation_quaternion", "rotation_euler",
                    "rotation_axis_angle", "scale"):
            key_counts[prop] = sum(len(fc.keyframe_points) for fc in mapping.values())
    metrics["key_counts"] = key_counts
    metrics["has_position_channels"] = has_pos
    metrics["has_rotation_channels"] = has_rot
    metrics["coordinate_space"] = "imported_source_keys_in_blender_pose_basis"
    return metrics


# ---------------------------------------------------------------------------
# Events and phases (raw cd_meta inspection)
# ---------------------------------------------------------------------------

LEGACY_TAG_NOTE = ("TAG_NAMES comes from meta.py's human-derived sample; P0/P0.01 found "
                   "types 2/3 vs 4/5 reversed on horse/ibex clips. Labels are kept as "
                   "legacy unverified labels, not game truth.")


def _event_dict(event):
    if isinstance(event, dict):
        return {"begin": float(event.get("begin", 0.0)),
                "end": float(event.get("end", 0.0)),
                "type": int(event.get("type", 0))}
    return {"begin": float(event.begin), "end": float(event.end), "type": int(event.type)}


def _phase_dict(phase):
    if isinstance(phase, dict):
        return {"t0": float(phase.get("t0", 0.0)), "t1": float(phase.get("t1", 0.0)),
                "a": int(phase.get("a", 0)), "b": int(phase.get("b", 0)),
                "x": float(phase.get("x", 0.0)), "y": float(phase.get("y", 0.0)),
                "z": float(phase.get("z", 0.0))}
    return {"t0": float(phase.t0), "t1": float(phase.t1), "a": int(phase.a),
            "b": int(phase.b), "x": float(phase.x), "y": float(phase.y),
            "z": float(phase.z)}


def analyze_events(raw_events, raw_phases, duration, *, loaded=True, source="cd_meta",
                   fps=FPS, tolerance=0.05):
    """Analyze raw event/phase windows without inventing semantics."""
    duration = max(float(duration), 0.0)
    events = []
    for raw in raw_events or ():
        e = _event_dict(raw)
        begin, end, typ = e["begin"], e["end"], e["type"]
        in_range = 0 <= typ <= 7
        legacy_label = meta.TAG_NAMES.get(typ, "Unknown type") if in_range else "Unknown type"
        semantics_known = False
        semantic_status = ("legacy_label_unverified" if in_range and typ >= 2
                           else "unknown" if in_range else "unknown_type_out_of_0_7_range")
        span = max(end - begin, 0.0)
        degenerate = bool(duration > 0.0 and span >= 0.9 * duration)
        starts_before = begin < -tolerance
        ends_after = end > duration + tolerance
        outside = starts_before or ends_after or begin >= duration
        clipped_begin = max(0.0, min(begin, duration))
        clipped_end = max(0.0, min(end, duration))
        item = {
            "type": typ,
            "begin_s": begin,
            "end_s": end,
            "begin_frame": begin * fps,
            "end_frame": end * fps,
            "duration_s": span,
            "in_type_range_0_7": in_range,
            "legacy_label": legacy_label,
            "legacy_label_source": "meta.py TAG_NAMES",
            "semantics_known": semantics_known,
            "semantic_status": semantic_status,
            "starts_before_clip": starts_before,
            "ends_after_duration": ends_after,
            "beyond_duration": ends_after,
            "outside_duration": outside,
            "degenerate_full_duration": degenerate,
            "clipped_window_s": [clipped_begin, clipped_end],
            "evidence": {
                "timing": "verified raw metadata",
                "semantics": "unknown" if semantic_status == "unknown" or semantic_status == "unknown_type_out_of_0_7_range"
                             else "legacy label only; not verified for this rig",
            },
        }
        events.append(item)
    phases = []
    for raw in raw_phases or ():
        p = _phase_dict(raw)
        t0, t1 = p["t0"], p["t1"]
        item = dict(p)
        item.update({
            "duration_s": max(t1 - t0, 0.0),
            "begins_before_0": t0 < -tolerance,
            "ends_after_duration": t1 > duration + tolerance,
            "outside_duration": t0 < -tolerance or t1 > duration + tolerance,
            "a_semantics": "unknown",
            "b_semantics": "candidate sub-phase marker (0..3 observed); meaning not verified",
            "xyz_semantics": "unknown",
        })
        phases.append(item)
    type_counts = Counter(e["type"] for e in events)
    b_values = Counter(p["b"] for p in phases)
    a_values = Counter(p["a"] for p in phases)
    b_set = set(p["b"] for p in phases if 0 <= p["b"] <= 3)
    summary = {
        "loaded": bool(loaded),
        "source": source,
        "duration_s": duration,
        "event_count": len(events),
        "phase_count": len(phases),
        "event_types": {str(k): int(v) for k, v in sorted(type_counts.items())},
        "events_beyond_duration": sum(1 for e in events if e["beyond_duration"]),
        "events_outside_duration": sum(1 for e in events if e["outside_duration"]),
        "events_clipped_required": any(e["ends_after_duration"] or e["beyond_duration"] for e in events),
        "degenerate_event_count": sum(1 for e in events if e["degenerate_full_duration"]),
        "unknown_type_event_count": sum(1 for e in events if not e["in_type_range_0_7"]),
        "unknown_semantics_event_count": sum(1 for e in events if not e["semantics_known"]),
        "phase_a_values": {str(k): int(v) for k, v in sorted(a_values.items())},
        "phase_b_values": {str(k): int(v) for k, v in sorted(b_values.items())},
        "phase_b_complete_0_3": b_set == {0, 1, 2, 3},
        "phase_b_candidate_values": sorted(b_set),
        "phase_x_range": ([min(p["x"] for p in phases), max(p["x"] for p in phases)]
                          if phases else None),
        "phase_y_range": ([min(p["y"] for p in phases), max(p["y"] for p in phases)]
                          if phases else None),
        "phase_z_range": ([min(p["z"] for p in phases), max(p["z"] for p in phases)]
                          if phases else None),
        "phases_outside_duration": sum(1 for p in phases if p["outside_duration"]),
        "legacy_tag_note": LEGACY_TAG_NOTE,
        "raw_events": events,
        "raw_phases": phases,
        "evidence": {
            "verified": ["event times/types and phase t0/t1/a/b/x/y/z are raw cd_meta values",
                         "event/phase relation to clip duration is measured arithmetically"],
            "hypotheses": [{"statement": "phase b in 0..3 may mark four cycle sub-phases",
                            "evidence_level": "deduced",
                            "basis": "0..3 distribution measured; semantics not verified"}],
            "undecoded": ["event type meaning 0/1 and out-of-range values",
                          "event semantics for 2..7 beyond legacy labels",
                          "phase selectors a,b and vector x,y,z meanings"],
        },
    }
    return summary


def read_action_meta_analysis(action, duration, *, fps=FPS):
    clip_meta = getattr(action, "cd_meta", None)
    if clip_meta is None:
        return analyze_events([], [], duration, loaded=False, source="cd_meta", fps=fps)
    try:
        loaded = bool(clip_meta.loaded)
        raw_events = [_event_dict(e) for e in clip_meta.events]
        raw_phases = [_phase_dict(p) for p in clip_meta.phases]
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return analyze_events([], [], duration, loaded=False, source="cd_meta", fps=fps)
    return analyze_events(raw_events, raw_phases, duration, loaded=loaded, source="cd_meta", fps=fps)


# ---------------------------------------------------------------------------
# Source raw clip keys (decoded .paa TrackData)
# ---------------------------------------------------------------------------

def _find_track(td, name):
    from .formats import paa_codec
    target = paa_codec.bone_hash(name)
    for track in td.bones:
        if track.name == name or track.name_hash == target:
            return track
    return None


def _eval_source_keys(keys, frame, step, quat=False):
    if not keys:
        return None
    prepared = []
    for key in keys:
        f = float(key.frame) * step
        if quat:
            prepared.append((f, (key.x, key.y, key.z, key.w)))
        else:
            prepared.append((f, (key.x, key.y, key.z)))
    prepared.sort(key=lambda item: item[0])
    if frame <= prepared[0][0]:
        value = prepared[0][1]
    elif frame >= prepared[-1][0]:
        value = prepared[-1][1]
    else:
        value = prepared[-1][1]
        for i in range(len(prepared) - 1):
            a_f, a_v = prepared[i]
            b_f, b_v = prepared[i + 1]
            if a_f <= frame <= b_f:
                t = (frame - a_f) / (b_f - a_f) if b_f > a_f else 0.0
                value = tuple(a_v[j] + (b_v[j] - a_v[j]) * t for j in range(len(a_v)))
                break
    if quat:
        q = Quaternion((value[3], value[0], value[1], value[2]))
        if q.magnitude > 1e-12:
            q.normalize()
        else:
            q = Quaternion((1.0, 0.0, 0.0, 0.0))
        return q
    return Vector(value)


def source_motion_summary(td, header=None, *, fps=FPS, max_samples=DEFAULT_MAX_SAMPLES):
    """Compact raw source-key motion summary for Action clipdata snapshots."""
    from .formats import paa_codec
    duration = float(td.lead.duration)
    total_frames = max(duration * fps, 0.0)
    n = max(1, min(int(round(total_frames)), max_samples))
    frames = [total_frames * i / n for i in range(n + 1)] if total_frames > 0 else [0.0]
    root_channels = {}
    for bone_name in retarget.TRAVEL:
        track = _find_track(td, bone_name)
        if track is None:
            root_channels[bone_name] = {
                "present": False, "rotation_keys": 0, "position_keys": 0, "metrics": None,
            }
            continue
        step = paa_codec.frame_step(track.kind)
        positions = [_eval_source_keys(track.pos_keys, f, step, quat=False) for f in frames]
        rotations = [_eval_source_keys(track.rot_keys, f, step, quat=True) for f in frames]
        positions = [p if p is not None else Vector((0.0, 0.0, 0.0)) for p in positions]
        rotations_clean = rotations if track.rot_keys else None
        metrics = _trajectory_metrics(frames, positions, rotations_clean, fps=fps, up_axis=None)
        if metrics is not None:
            metrics["coordinate_space"] = "source_clip_local_key_values"
            metrics["has_position_channels"] = bool(track.pos_keys)
            metrics["has_rotation_channels"] = bool(track.rot_keys)
        root_channels[bone_name] = {
            "present": bool(track.pos_keys or track.rot_keys),
            "rotation_keys": len(track.rot_keys),
            "position_keys": len(track.pos_keys),
            "key_frame_step": step,
            "metrics": metrics,
        }
    # Raw seam gap across tracks that have keys at the first/last sampled frame.
    max_pos_gap = 0.0
    max_rot_gap = 0.0
    keyed_tracks = 0
    for track in td.bones:
        if not (track.pos_keys or track.rot_keys):
            continue
        keyed_tracks += 1
        step = paa_codec.frame_step(track.kind)
        if track.pos_keys and len(frames) > 1:
            p0 = _eval_source_keys(track.pos_keys, frames[0], step, quat=False)
            p1 = _eval_source_keys(track.pos_keys, frames[-1], step, quat=False)
            max_pos_gap = max(max_pos_gap, (p1 - p0).length)
        if track.rot_keys and len(frames) > 1:
            q0 = _eval_source_keys(track.rot_keys, frames[0], step, quat=True)
            q1 = _eval_source_keys(track.rot_keys, frames[-1], step, quat=True)
            max_rot_gap = max(max_rot_gap, _angle_between(q0, q1))
    return {
        "version": MOTION_VERSION,
        "scope": "source_clip_raw_snapshot",
        "measurement": "decoded_source_keys",
        "units": {
            "space": "source_clip_local_key_values",
            "label": "unconverted source clip key units (no implicit conversion)",
            "assumed_meter": False,
            "source_header": {
                "version": int(header.version) if header is not None else None,
                "flags": int(header.flags) if header is not None else None,
                "ref_scale": float(td.lead.ref_scale) if td.lead.ref_scale is not None else None,
                "ref_scale_applied": False,
            },
        },
        "duration_s": duration,
        "fps": fps,
        "sample_count": len(frames),
        "root_channels": root_channels,
        "loop_seam_raw": {
            "keyed_tracks": keyed_tracks,
            "max_position_gap_source_units": float(max_pos_gap),
            "max_rotation_gap_deg": float(max_rot_gap),
            "up_axis_note": "raw source axes are not assumed to be Blender Z-up",
        },
        "evidence": {
            "verified": ["raw decoded key values, key frames and timing",
                         "endpoint and seam differences computed in source key units"],
            "hypotheses": [],
            "undecoded": ["source coordinate system/up-axis convention in raw key space",
                          "meaning of source units; no metre conversion applied"],
        },
    }


# ---------------------------------------------------------------------------
# Contacts and gait (heuristic, measured in world space)
# ---------------------------------------------------------------------------

def _contact_bone_names(armature_obj):
    if armature_obj is None or getattr(armature_obj, "type", None) != "ARMATURE":
        return []
    names = [b.name for b in armature_obj.data.bones]
    preferred = [n for n in retarget.FEET if n in names]
    if preferred:
        return preferred
    return sorted(n for n in names if _CHECK_FOOT.search(n))


def _bone_side(name):
    if _SIDE_LEFT.search(name):
        return "L"
    if _SIDE_RIGHT.search(name):
        return "R"
    return None


def _contact_intervals(frames, positions, speed_threshold, height_tolerance, fps,
                       relative_speed_fraction=0.0):
    n = len(positions)
    if n == 0:
        return None
    speeds = []
    for i in range(n):
        a = positions[max(i - 1, 0)]
        b = positions[min(i + 1, n - 1)]
        dt = (frames[min(i + 1, n - 1)] - frames[max(i - 1, 0)]) / fps
        speeds.append((b - a).length / dt if dt > 1e-9 else 0.0)
    ordered_speeds = sorted(speeds)
    mid = n // 2
    median_speed = ordered_speeds[mid] if n % 2 else (ordered_speeds[mid - 1] + ordered_speeds[mid]) * 0.5
    effective_speed_threshold = max(float(speed_threshold),
                                    float(relative_speed_fraction) * float(median_speed))
    zs = [p.z for p in positions]
    min_z = min(zs)
    max_z = max(zs)
    height_above_min = [z - min_z for z in zs]
    contacts = [(speeds[i] <= effective_speed_threshold and height_above_min[i] <= height_tolerance)
                for i in range(n)]
    intervals = []
    i = 0
    while i < n:
        if not contacts[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and contacts[j + 1]:
            j += 1
        seg_positions = positions[i:j + 1]
        seg_speeds = speeds[i:j + 1]
        slip = 0.0
        for k in range(1, len(seg_positions)):
            slip += Vector((seg_positions[k].x - seg_positions[k - 1].x,
                            seg_positions[k].y - seg_positions[k - 1].y, 0.0)).length
        if len(seg_positions) > 1:
            horiz_span = math.hypot(seg_positions[-1].x - seg_positions[0].x,
                                    seg_positions[-1].y - seg_positions[0].y)
        else:
            horiz_span = 0.0
        mean_position = sum(seg_positions, Vector((0.0, 0.0, 0.0))) / len(seg_positions)
        intervals.append({
            "begin_frame": float(frames[i]),
            "end_frame": float(frames[j]),
            "begin_s": float((frames[i] - frames[0]) / fps),
            "end_s": float((frames[j] - frames[0]) / fps),
            "duration_s": float((frames[j] - frames[i]) / fps),
            "contact_samples": int(j - i + 1),
            "begin_position_world": _vec(seg_positions[0]),
            "end_position_world": _vec(seg_positions[-1]),
            "mean_position_world": _vec(mean_position),
            "slip_path_xy": float(slip),
            "horizontal_span_xy": float(horiz_span),
            "mean_speed": float(sum(seg_speeds) / len(seg_speeds)),
            "max_speed": float(max(seg_speeds)),
            "min_height": float(min(p.z for p in seg_positions)),
            "max_height": float(max(p.z for p in seg_positions)),
        })
        i = j + 1
    return {
        "speed_threshold_base": float(speed_threshold),
        "relative_speed_fraction": float(relative_speed_fraction),
        "speed_threshold_effective": float(effective_speed_threshold),
        "height_tolerance": float(height_tolerance),
        "contact_samples": int(sum(1 for c in contacts if c)),
        "duty_factor": float(sum(1 for c in contacts if c) / n),
        "contact_intervals": intervals,
        "contact_interval_count": len(intervals),
        "min_height": float(min_z),
        "max_height": float(max_z),
        "height_range": float(max_z - min_z),
        "lift_height_above_min": float(max_z - min_z),
        "mean_speed": float(sum(speeds) / n),
        "median_speed": float(median_speed),
        "max_speed": float(max(speeds)),
        "speed_series": speeds,
        "height_above_min_series": height_above_min,
        "contact_flags": contacts,
        "frames": list(frames),
    }


def _pearson(xs, ys):
    n = len(xs)
    if n < 2 or len(ys) != n:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 1e-18 or vy <= 1e-18:
        return None
    return cov / math.sqrt(vx * vy)


def _analyze_gait_and_events(contact_by_bone, events_analysis, frames, fps,
                             speed_threshold, height_tolerance,
                             relative_speed_fraction=0.0):
    gait = {
        "space": "blender_world_with_object_scale",
        "up_axis": _vec(UP_AXIS),
        "threshold_note": ("contact heuristics use explicit Blender-world unit thresholds; "
                           "no metre assumption and no game contact tags"),
        "contact_speed_threshold": float(speed_threshold),
        "contact_relative_speed_fraction": float(relative_speed_fraction),
        "contact_height_tolerance": float(height_tolerance),
        "feet": {},
        "left_right": None,
        "event_alignment": None,
    }
    for name, data in contact_by_bone.items():
        gait["feet"][name] = {
            "side": _bone_side(name),
            "speed_threshold_effective": data["speed_threshold_effective"],
            "duty_factor": data["duty_factor"],
            "contact_interval_count": data["contact_interval_count"],
            "contact_intervals": data["contact_intervals"],
            "min_height": data["min_height"],
            "max_height": data["max_height"],
            "height_range": data["height_range"],
            "mean_speed": data["mean_speed"],
            "median_speed": data["median_speed"],
            "max_speed": data["max_speed"],
        }
    # Primary left/right foot, preferring Foot over Toe0 when present.
    left = next((n for n in contact_by_bone if _bone_side(n) == "L" and "foot" in n.lower()), None)
    right = next((n for n in contact_by_bone if _bone_side(n) == "R" and "foot" in n.lower()), None)
    if left is None:
        left = next((n for n in contact_by_bone if _bone_side(n) == "L"), None)
    if right is None:
        right = next((n for n in contact_by_bone if _bone_side(n) == "R"), None)
    if left is not None and right is not None:
        left_data = contact_by_bone[left]
        right_data = contact_by_bone[right]
        lc = left_data["contact_flags"]
        rc = right_data["contact_flags"]
        n = len(lc)
        both = sum(1 for a, b in zip(lc, rc) if a and b)
        neither = sum(1 for a, b in zip(lc, rc) if not a and not b)
        one = n - both - neither
        l_interval_starts = [iv["begin_frame"] for iv in left_data["contact_intervals"]]
        r_interval_starts = [iv["begin_frame"] for iv in right_data["contact_intervals"]]
        least_len = min(len(lc), len(rc))
        corr0 = _pearson([1.0 if x else 0.0 for x in lc[:least_len]],
                         [1.0 if x else 0.0 for x in rc[:least_len]])
        best_lag = 0
        best_corr = corr0
        max_lag = least_len // 2
        if max_lag > 0:
            for lag in range(-max_lag, max_lag + 1):
                if lag == 0:
                    continue
                if lag > 0:
                    xs = [1.0 if x else 0.0 for x in lc[:least_len - lag]]
                    ys = [1.0 if x else 0.0 for x in rc[lag:least_len]]
                else:
                    xs = [1.0 if x else 0.0 for x in lc[-lag:least_len]]
                    ys = [1.0 if x else 0.0 for x in rc[:least_len + lag]]
                c = _pearson(xs, ys)
                if c is not None and (best_corr is None or c > best_corr):
                    best_corr = c
                    best_lag = lag
        gait["left_right"] = {
            "left_bone": left,
            "right_bone": right,
            "both_contact_fraction": float(both / n) if n else 0.0,
            "neither_contact_fraction": float(neither / n) if n else 0.0,
            "one_contact_fraction": float(one / n) if n else 0.0,
            "alternation_ratio": float(one / (one + both)) if (one + both) else 0.0,
            "contact_correlation_at_zero": corr0,
            "best_lag_frames": int(best_lag),
            "best_lag_s": float(best_lag * ((frames[-1] - frames[0]) / max(len(frames) - 1, 1)) / fps)
                           if len(frames) > 1 else 0.0,
            "best_lag_correlation": best_corr,
            "left_contact_interval_starts_frames": l_interval_starts,
            "right_contact_interval_starts_frames": r_interval_starts,
        }
    # Event alignment against the measured foot motion.
    event_alignment = []
    raw_events = events_analysis.get("raw_events", []) if events_analysis else []
    duration = float(events_analysis.get("duration_s", 0.0)) if events_analysis else 0.0
    for event in raw_events:
        typ = event["type"]
        side = ("L" if typ in (2, 4, 6) else "R" if typ in (3, 5, 7) else None)
        entry = {
            "type": typ,
            "begin_s": event["begin_s"],
            "end_s": event["end_s"],
            "beyond_duration": event["beyond_duration"],
            "legacy_label": event["legacy_label"],
            "semantic_status": event["semantic_status"],
            "side": side,
            "measured": None,
            "legacy_label_check": "semantics_unknown",
        }
        if side is not None:
            bone = left if side == "L" else right
            if bone is not None:
                data = contact_by_bone[bone]
                f0, f1 = frames[0], frames[-1]
                sec_to_frame = lambda s: f0 + s * fps
                start_f = max(f0, min(f1, sec_to_frame(event["begin_s"])))
                end_f = max(f0, min(f1, sec_to_frame(event["end_s"])))
                sample_idx = [i for i, f in enumerate(frames) if start_f - 1e-6 <= f <= end_f + 1e-6]
                if sample_idx:
                    seg_speeds = [data["speed_series"][i] for i in sample_idx]
                    seg_heights = [data["height_above_min_series"][i] for i in sample_idx]
                    seg_contacts = [data["contact_flags"][i] for i in sample_idx]
                    ordered = sorted(seg_speeds)
                    median_speed = ordered[len(ordered) // 2]
                    overall_median = data["median_speed"]
                    relative = median_speed / overall_median if overall_median > 1e-9 else None
                    if relative is None:
                        relative_class = ("above_clip_median_speed"
                                          if median_speed > float(speed_threshold)
                                          else "below_clip_median_speed")
                    elif relative >= 1.1:
                        relative_class = "above_clip_median_speed"
                    elif relative <= 0.9:
                        relative_class = "below_clip_median_speed"
                    else:
                        relative_class = "near_clip_median_speed"
                    mean_height = sum(seg_heights) / len(seg_heights)
                    height_ratio = (mean_height / data["height_range"]
                                    if data["height_range"] > 1e-9 else None)
                    measured = {
                        "bone": bone,
                        "sample_count": len(sample_idx),
                        "overlap_with_clip_s": [max(0.0, (start_f - f0) / fps),
                                                min(duration, (end_f - f0) / fps)],
                        "clipped_to_clip": bool(sample_idx and
                                                (event["begin_s"] < 0 or event["end_s"] > duration + 1e-9)),
                        "mean_speed": float(sum(seg_speeds) / len(seg_speeds)),
                        "median_speed": float(median_speed),
                        "overall_median_speed": float(overall_median),
                        "relative_speed_to_clip_median": relative,
                        "relative_speed_class": relative_class,
                        "mean_height_above_min": float(mean_height),
                        "height_ratio_of_range": height_ratio,
                        "contact_fraction": float(sum(1 for c in seg_contacts if c) / len(seg_contacts)),
                    }
                    entry["measured"] = measured
                    if typ in (2, 3):
                        # Legacy label: foot swings -> higher than clip-median speed.
                        if relative_class == "above_clip_median_speed":
                            check = "consistent_with_legacy_swing_label"
                        elif relative_class == "below_clip_median_speed":
                            check = "contradicts_legacy_swing_label"
                        else:
                            check = "ambiguous_near_median"
                        entry["legacy_label_check"] = check
                    elif typ in (4, 5):
                        # Legacy label: foot planted -> lower than clip-median speed.
                        if relative_class == "below_clip_median_speed":
                            check = "consistent_with_legacy_planted_label"
                        elif relative_class == "above_clip_median_speed":
                            check = "contradicts_legacy_planted_label"
                        else:
                            check = "ambiguous_near_median"
                        entry["legacy_label_check"] = check
                    elif typ in (6, 7):
                        if height_ratio is not None:
                            entry["legacy_label_check"] = (
                                "consistent_with_legacy_step_top_height" if height_ratio >= 0.5
                                else "contradicts_legacy_step_top_height" if height_ratio < 0.3
                                else "ambiguous_near_step_height")
        event_alignment.append(entry)
    gait["event_alignment"] = {
        "items": event_alignment,
        "checked_count": sum(1 for e in event_alignment if e["measured"] is not None),
        "contradictions": sum(1 for e in event_alignment
                              if str(e["legacy_label_check"]).startswith("contradicts_")),
        "consistent": sum(1 for e in event_alignment
                          if str(e["legacy_label_check"]).startswith("consistent_")),
        "unknown_semantics": sum(1 for e in event_alignment
                                 if e["legacy_label_check"] == "semantics_unknown"),
    }
    return gait


# ---------------------------------------------------------------------------
# Blend parameter observations
# ---------------------------------------------------------------------------

def _blend_dimension_alias(name):
    low = (name or "").lower()
    if "right" in low:
        return "right"
    if "forward" in low:
        return "forward"
    if "turn" in low:
        return "turning"
    return None


def extract_blend_observations(stored):
    """Declared blend parameters per example for this clip, with dimensions."""
    if not isinstance(stored, dict):
        return []
    prov = stored.get("provenance", {}) or {}
    blends = prov.get("blends", {}) or {}
    contexts = prov.get("contexts", []) or []
    observations = []
    seen = set()
    for entry in contexts:
        refs = entry.get("references", {}) or {}
        for blend_ref in refs.get("blends", []) or []:
            blend_path = blend_ref.get("blend")
            summary = blends.get(blend_path, {}) if blend_path else {}
            dims = [d.get("name") or f"dimension_{i}"
                    for i, d in enumerate(summary.get("dimensions", []) or [])]
            for example in blend_ref.get("examples", []) or []:
                params = example.get("parameters")
                if not isinstance(params, list):
                    continue
                names = list(dims)
                if len(names) != len(params):
                    names = [f"dimension_{i}" for i in range(len(params))]
                named = {}
                for name, value in zip(names, params):
                    alias = _blend_dimension_alias(name)
                    if alias and isinstance(value, (int, float)):
                        named[alias] = float(value)
                key = (str(blend_path), str(blend_ref.get("slot")),
                       str(example.get("index")), tuple(float(v) for v in params))
                if key in seen:
                    continue
                seen.add(key)
                observations.append({
                    "blend": blend_path,
                    "slot": blend_ref.get("slot"),
                    "example_index": example.get("index"),
                    "parameters": [float(v) for v in params],
                    "dimensions": names,
                    "named_parameters": named,
                    "parameter_probability": example.get("probability"),
                    "parameter_phases": example.get("phases"),
                })
    return observations


def motion_features(result):
    """Compact kinematic features used for parameter comparisons."""
    root = (result or {}).get("root_motion", {}) or {}
    carrier_name = root.get("selected_carrier")
    carriers = root.get("travel_carriers", {}) or {}
    carrier = carriers.get(carrier_name) or {}
    arm_metrics = carrier.get("armature") or {}
    # Body orientation is on Bip01; use it for yaw even when MC carries travel.
    bip01 = (carriers.get("Bip01") or {}).get("armature") or {}
    orient = (bip01.get("orientation") or arm_metrics.get("orientation") or {})
    duration = float(result.get("duration", 0.0) or 0.0)
    net = Vector(arm_metrics.get("net_displacement") or (0.0, 0.0, 0.0))
    initial = Vector((arm_metrics.get("velocity") or {}).get("initial") or (0.0, 0.0, 0.0))
    final = Vector((arm_metrics.get("velocity") or {}).get("final") or (0.0, 0.0, 0.0))
    forward = Vector(ARM_FORWARD)
    right = Vector(ARM_RIGHT)
    net_velocity = net / duration if duration > 1e-9 else Vector((0.0, 0.0, 0.0))
    path_len = float(arm_metrics.get("path_length", 0.0) or 0.0)
    local_velocity = root.get("local_velocity_armature") or {}
    return {
        "selected_carrier": carrier_name,
        "basis_note": "armature-local axes; forward=-Y/right=-X deduced from import convention",
        "forward_speed_net": float(net_velocity.dot(forward)),
        "right_speed_net": float(net_velocity.dot(right)),
        "local_forward_speed": local_velocity.get("mean_forward_speed"),
        "local_right_speed": local_velocity.get("mean_right_speed"),
        "local_velocity_vector": local_velocity.get("average_local_velocity"),
        "forward_speed_initial": float(initial.dot(forward)),
        "right_speed_initial": float(initial.dot(right)),
        "forward_speed_final": float(final.dot(forward)),
        "right_speed_final": float(final.dot(right)),
        "mean_path_speed": float(path_len / duration) if duration > 1e-9 else 0.0,
        "path_length": path_len,
        "net_displacement_length": float(net.length),
        "effective_yaw_deg": orient.get("effective_yaw_deg"),
        "yaw_rate_deg_s": ((float(orient["effective_yaw_deg"]) / duration)
                           if duration > 1e-9 and orient.get("effective_yaw_deg") is not None else None),
        "yaw_rate_rad_s": ((math.radians(float(orient["effective_yaw_deg"])) / duration)
                           if duration > 1e-9 and orient.get("effective_yaw_deg") is not None else None),
    }


def _ratio(param, feature):
    if param is None or feature is None:
        return None
    if abs(feature) <= 1e-9:
        return None
    return float(param / feature)


def _sign_agreement(param, feature):
    if param is None or feature is None:
        return None
    if abs(param) <= 1e-12 or abs(feature) <= 1e-12:
        return None
    return bool((param >= 0.0) == (feature >= 0.0))


def analyze_blend_relations(observations, features):
    """Compare declared blend parameters with measured clip kinematics.

    Single-clip observations are compared numerically; multiple observations
    also get Pearson correlations. All such comparisons are deduced evidence,
    never proof of runtime blending.
    """
    items = []
    for obs in observations or ():
        obs_features = obs.get("measured_features") or features
        named = obs.get("named_parameters", {}) or {}
        comparisons = {}
        right = named.get("right")
        if right is not None:
            comparisons["right"] = {
                "parameter": right,
                "vs_right_speed_net": {
                    "feature": obs_features.get("right_speed_net"),
                    "ratio_parameter_over_feature": _ratio(right, obs_features.get("right_speed_net")),
                    "sign_agreement": _sign_agreement(right, obs_features.get("right_speed_net")),
                },
                "vs_right_speed_initial": {
                    "feature": obs_features.get("right_speed_initial"),
                    "ratio_parameter_over_feature": _ratio(right, obs_features.get("right_speed_initial")),
                    "sign_agreement": _sign_agreement(right, obs_features.get("right_speed_initial")),
                },
                "vs_local_right_speed": {
                    "feature": obs_features.get("local_right_speed"),
                    "ratio_parameter_over_feature": _ratio(right, obs_features.get("local_right_speed")),
                    "sign_agreement": _sign_agreement(right, obs_features.get("local_right_speed")),
                },
            }
        forward = named.get("forward")
        if forward is not None:
            comparisons["forward"] = {
                "parameter": forward,
                "vs_forward_speed_net": {
                    "feature": obs_features.get("forward_speed_net"),
                    "ratio_parameter_over_feature": _ratio(forward, obs_features.get("forward_speed_net")),
                    "sign_agreement": _sign_agreement(forward, obs_features.get("forward_speed_net")),
                },
                "vs_mean_path_speed": {
                    "feature": obs_features.get("mean_path_speed"),
                    "ratio_parameter_over_feature": _ratio(forward, obs_features.get("mean_path_speed")),
                    "sign_agreement": _sign_agreement(forward, obs_features.get("mean_path_speed")),
                },
                "vs_forward_speed_initial": {
                    "feature": obs_features.get("forward_speed_initial"),
                    "ratio_parameter_over_feature": _ratio(forward, obs_features.get("forward_speed_initial")),
                    "sign_agreement": _sign_agreement(forward, obs_features.get("forward_speed_initial")),
                },
                "vs_local_forward_speed": {
                    "feature": obs_features.get("local_forward_speed"),
                    "ratio_parameter_over_feature": _ratio(forward, obs_features.get("local_forward_speed")),
                    "sign_agreement": _sign_agreement(forward, obs_features.get("local_forward_speed")),
                },
            }
        turning = named.get("turning")
        if turning is not None:
            comparisons["turning"] = {
                "parameter": turning,
                "vs_yaw_rate_rad_s": {
                    "feature": obs_features.get("yaw_rate_rad_s"),
                    "ratio_parameter_over_feature": _ratio(turning, obs_features.get("yaw_rate_rad_s")),
                    "sign_agreement": _sign_agreement(turning, obs_features.get("yaw_rate_rad_s")),
                },
                "vs_yaw_rate_deg_s": {
                    "feature": obs_features.get("yaw_rate_deg_s"),
                    "ratio_parameter_over_feature": _ratio(turning, obs_features.get("yaw_rate_deg_s")),
                    "sign_agreement": _sign_agreement(turning, obs_features.get("yaw_rate_deg_s")),
                },
                "vs_effective_yaw_deg": {
                    "feature": obs_features.get("effective_yaw_deg"),
                    "ratio_parameter_over_feature": _ratio(turning, obs_features.get("effective_yaw_deg")),
                    "sign_agreement": _sign_agreement(turning, obs_features.get("effective_yaw_deg")),
                },
            }
        item = dict(obs)
        item["comparisons"] = comparisons
        items.append(item)

    # Aggregate correlations per blend dimension against key features.
    correlations = []
    for blend_path in sorted({str(o.get("blend")) for o in observations or ()}):
        blend_obs = [o for o in observations if str(o.get("blend")) == blend_path]
        if len(blend_obs) < 2:
            continue
        # Note: parameters are per-clip in measure_action; for multi-clip
        # analysis callers pass observations with their own feature values
        # via `observations[].measured_features` when available.
        for dim in ("right", "forward", "turning"):
            params = []
            feats = []
            for o in blend_obs:
                named = o.get("named_parameters", {}) or {}
                if dim not in named:
                    continue
                mf = o.get("measured_features") or features
                if dim == "right":
                    f = mf.get("local_right_speed")
                elif dim == "forward":
                    f = mf.get("mean_path_speed")
                else:
                    f = mf.get("yaw_rate_rad_s")
                if f is None:
                    continue
                params.append(float(named[dim]))
                feats.append(float(f))
            if len(params) >= 2:
                correlations.append({
                    "blend": blend_path,
                    "dimension": dim,
                    "feature": {"right": "local_right_speed", "forward": "mean_path_speed",
                                "turning": "yaw_rate_rad_s"}[dim],
                    "count": len(params),
                    "pearson_r": _pearson(params, feats),
                    "parameter_values": params,
                    "feature_values": feats,
                })
    return {
        "observations": items,
        "correlations": correlations,
        "features": features,
        "basis_note": ("Right/Forward/TurningSpeed names come from blend metadata; numerical "
                       "comparisons use measured armature-local kinematics. Turning parameter "
                       "sign may be opposite to Blender world yaw twist because of coordinate "
                       "handedness (reported sign_agreement is literal). Parameter units, origin "
                       "and runtime selection are not decoded."),
        "evidence": {
            "verified": ["measured kinematic features from current Action/source analysis",
                         "declared parameter vectors copied from stored blend references"],
            "hypotheses": [{"statement": "named blend parameters may correspond to measured "
                                         "forward/lateral velocity and yaw rate",
                            "evidence_level": "deduced",
                            "basis": "dimension-name comparison and measured numerical relation; "
                                     "not verified in game runtime"}],
            "undecoded": ["exact unit/origin of blend parameter values",
                          "runtime selection/weighting of each example in game",
                          "Right-axis convention beyond import coordinate mapping"],
        },
    }


# ---------------------------------------------------------------------------
# Main Action measurement
# ---------------------------------------------------------------------------

def _rig_digest(obj):
    h = hashlib.blake2b(digest_size=16)
    if obj is None or getattr(obj, "type", None) != "ARMATURE":
        return None
    for bone in obj.data.bones:
        h.update(bone.name.encode("utf-8", "replace"))
        h.update((bone.parent.name if bone.parent else "").encode("utf-8", "replace"))
        for row in bone.matrix_local:
            for value in row:
                h.update(struct.pack("<f", float(value)))
    return h.hexdigest()


def _object_world_matrix(obj):
    """Object world matrix including locally edited scale without depsgraph lag."""
    if obj is None:
        return Matrix.Identity(4)
    try:
        basis = obj.matrix_basis.copy()
    except (AttributeError, RuntimeError, TypeError, ValueError):
        try:
            return obj.matrix_world.copy()
        except (AttributeError, RuntimeError):
            return Matrix.Identity(4)
    parent = getattr(obj, "parent", None)
    if parent is None:
        return basis
    parent_matrix = _object_world_matrix(parent)
    try:
        inverse = obj.matrix_parent_inverse.copy()
    except (AttributeError, RuntimeError):
        inverse = Matrix.Identity(4)
    return parent_matrix @ inverse @ basis


def _object_digest(obj):
    if obj is None:
        return None
    h = hashlib.blake2b(digest_size=16)
    for row in _object_world_matrix(obj):
        for value in row:
            h.update(struct.pack("<f", float(value)))
    return h.hexdigest()


def _sample_frames(start, end, max_samples):
    span = max(float(end) - float(start), 0.0)
    if span <= 0.0:
        return [float(start)]
    n = min(max(int(round(span)), 1), int(max_samples))
    n = max(n, 2)
    return [float(start) + span * i / n for i in range(n + 1)]


def measure_action(obj, action, slot=None, *, stored=None, fps=FPS,
                   contact_speed_threshold=DEFAULT_CONTACT_SPEED_THRESHOLD,
                   contact_relative_speed_fraction=DEFAULT_CONTACT_RELATIVE_SPEED_FRACTION,
                   contact_height_tolerance=DEFAULT_HEIGHT_TOLERANCE,
                   loop_position_tolerance=DEFAULT_LOOP_POSITION_TOLERANCE,
                   loop_rotation_tolerance_deg=DEFAULT_LOOP_ROTATION_TOLERANCE_DEG,
                   max_samples=DEFAULT_MAX_SAMPLES, use_cache=True):
    """Measure live Action kinematics, events, contacts and blend relation.

    Action curves and the armature rest pose are evaluated without changing
    scene frame, active action, pose, NLA or any source data.
    """
    from . import analysis, clipdata
    if type(action).__name__ != "Action" and not hasattr(action, "slots"):
        raise TypeError("measure_action needs a Blender Action")
    if obj is None or getattr(obj, "type", None) != "ARMATURE":
        raise TypeError("measure_action needs an armature object")
    slot_obj = analysis._action_slot(action, obj, slot)
    fcurves = analysis._action_fcurves(action, slot_obj)
    digest = analysis._action_digest(action, slot_obj, fcurves)
    start, end = analysis._action_bounds(action)
    rig_digest = _rig_digest(obj)
    object_digest = _object_digest(obj)
    use_cache = bool(use_cache)
    cache_key = (
        action.as_pointer(), slot_obj.identifier if slot_obj is not None else None,
        digest, rig_digest, object_digest, float(fps),
        float(contact_speed_threshold), float(contact_relative_speed_fraction),
        float(contact_height_tolerance),
        float(loop_position_tolerance), float(loop_rotation_tolerance_deg),
        int(max_samples), MOTION_VERSION,
    )
    if use_cache and cache_key in MOTION_CACHE:
        MOTION_CACHE.move_to_end(cache_key)
        return copy.deepcopy(MOTION_CACHE[cache_key])

    if stored is None:
        try:
            stored = clipdata.read(action)
        except (ValueError, KeyError, OSError, SyntaxError, TypeError, AttributeError):
            stored = {}
    sampler = _PoseSampler(obj.data, fcurves)
    frames = _sample_frames(start, end, max_samples)
    duration = max((frames[-1] - frames[0]) / fps, 0.0)
    object_matrix = _object_world_matrix(obj)
    object_location, object_rotation, object_scale = object_matrix.decompose()
    world_rotation = object_rotation.normalized() if object_rotation.magnitude > 1e-12 else Quaternion((1, 0, 0, 0))

    available_bones = set(sampler.bones)
    roots = [name for name in retarget.TRAVEL if name in available_bones]
    ref_candidates = ("Bip01 Pelvis", "Bip01", "Hips", "Root")
    reference_bone = next((name for name in ref_candidates if name in available_bones), None)
    if reference_bone is None:
        non_roots = [name for name in sampler.keyed_bone_names() if name not in roots and name in available_bones]
        reference_bone = non_roots[0] if non_roots else (sorted(available_bones)[0] if available_bones else None)
    contact_bones = _contact_bone_names(obj)
    secondary = [name for name in ("Bip01", "Bip01 Pelvis", "Bip01 Head")
                 if name in available_bones and name != reference_bone]
    tracked = []
    for name in [*roots, reference_bone, *secondary, *contact_bones]:
        if name and name not in tracked:
            tracked.append(name)
    missing_roots = [name for name in retarget.TRAVEL if name not in available_bones]

    # Sample pose matrices and raw curve values.
    arm_positions = {name: [] for name in tracked}
    arm_rotations = {name: [] for name in tracked}
    world_positions = {name: [] for name in tracked}
    world_rotations = {name: [] for name in tracked}
    for frame in frames:
        for name in tracked:
            matrix = sampler.pose_matrix(name, frame)
            arm_pos = matrix.translation.copy()
            arm_rot = matrix.to_quaternion().normalized()
            world_matrix = object_matrix @ matrix
            world_pos = world_matrix.translation.copy()
            world_rot = (world_rotation @ arm_rot).normalized()
            arm_positions[name].append(arm_pos)
            arm_rotations[name].append(arm_rot)
            world_positions[name].append(world_pos)
            world_rotations[name].append(world_rot)

    def metrics_for(name, space="armature"):
        if space == "world":
            return _trajectory_metrics(frames, world_positions[name], world_rotations[name],
                                       fps=fps, up_axis=UP_AXIS)
        return _trajectory_metrics(frames, arm_positions[name], arm_rotations[name],
                                   fps=fps, up_axis=UP_AXIS)

    # Root channels: raw pose-basis curve values plus armature/world pose.
    travel_carriers = {}
    for name in retarget.TRAVEL:
        present = name in available_bones
        curve_metrics = _curve_channel_metrics(sampler.curves.get(name, {}), frames, fps)
        arm_m = metrics_for(name, "armature") if present else None
        world_m = metrics_for(name, "world") if present else None
        if curve_metrics is not None:
            curve_metrics["coordinate_space"] = "imported_source_keys_in_blender_pose_basis"
            curve_metrics["units"] = "source key numeric magnitudes (no metre conversion)"
        travel_carriers[name] = {
            "present": present,
            "source_curve_metrics": curve_metrics,
            "armature": arm_m,
            "world": world_m,
            "pose_evaluated": present,
            "curve_present": name in sampler.curves,
        }
    legacy_travels_rule = False
    for fc in fcurves:
        if fc.data_path == f'pose.bones["{retarget.TRAVEL[0]}"].location':
            if len({round(float(p.co[1]), 5) for p in fc.keyframe_points}) > 1:
                legacy_travels_rule = True
                break

    def _root_activity(name):
        arm_m = (travel_carriers.get(name) or {}).get("armature") or {}
        if not arm_m:
            return 0.0
        orient = arm_m.get("orientation") or {}
        return float(arm_m.get("path_length", 0.0)) + float(orient.get("accumulated_3d_rotation_deg", 0.0)) / 100.0

    selected_carrier = None
    candidates = [n for n in retarget.TRAVEL if n in available_bones]
    if candidates:
        translation_carriers = [n for n in candidates
                                if float(((travel_carriers.get(n) or {}).get("armature") or {})
                                         .get("path_length", 0.0) or 0.0) > 1e-4]
        if retarget.TRAVEL[0] in translation_carriers:
            selected_carrier = retarget.TRAVEL[0]
        elif translation_carriers:
            selected_carrier = max(translation_carriers, key=_root_activity)
        elif "Bip01" in candidates:
            selected_carrier = "Bip01"
        else:
            selected_carrier = max(candidates, key=_root_activity)
    selected_root_metrics = ((travel_carriers.get(selected_carrier) or {}).get("armature")
                             if selected_carrier else None)

    # Skeletal/body metrics.
    tracked_metrics = {}
    for name in tracked:
        if name in travel_carriers:
            continue
        tracked_metrics[name] = {
            "armature": metrics_for(name, "armature"),
            "world": metrics_for(name, "world"),
        }
    reference_metrics_arm = metrics_for(reference_bone, "armature") if reference_bone else None
    reference_metrics_world = metrics_for(reference_bone, "world") if reference_bone else None
    pelvis_relative = None
    if "Bip01 Pelvis" in available_bones and "Bip01" in available_bones:
        rel_positions = []
        for frame in frames:
            root_m = sampler.pose_matrix("Bip01", frame)
            pelvis_m = sampler.pose_matrix("Bip01 Pelvis", frame)
            rel_positions.append(root_m.inverted() @ pelvis_m.translation)
        pelvis_relative = _trajectory_metrics(frames, rel_positions, None, fps=fps, up_axis=None)
        if pelvis_relative is not None:
            pelvis_relative["coordinate_space"] = "pelvis_in_Bip01_local_space"
            pelvis_relative["note"] = "body articulation relative to root bone Bip01; excludes root travel"

    # Loop continuity across every keyed armature bone (plus tracked bones).
    seam_bones = sorted({name for name in sampler.keyed_bone_names() if name in available_bones}
                        | {name for name in tracked if name in available_bones})
    seam_rows = []
    max_pos_gap = 0.0
    max_rot_gap = 0.0
    worst_pos = None
    worst_rot = None
    if frames:
        first_f, last_f = frames[0], frames[-1]
        for name in seam_bones:
            m0 = sampler.pose_matrix(name, first_f)
            m1 = sampler.pose_matrix(name, last_f)
            if m0 is None or m1 is None:
                continue
            pos_gap = float((m1.translation - m0.translation).length)
            rot_gap = float(_angle_between(m0.to_quaternion(), m1.to_quaternion()))
            if pos_gap > max_pos_gap:
                max_pos_gap = pos_gap
                worst_pos = name
            if rot_gap > max_rot_gap:
                max_rot_gap = rot_gap
                worst_rot = name
            if pos_gap > 1e-6 or rot_gap > 1e-4:
                seam_rows.append({"bone": name, "position_gap_armature": pos_gap,
                                  "rotation_gap_deg": rot_gap})
    seam_velocity_jump = None
    if reference_bone and len(world_positions[reference_bone]) >= 3:
        p = world_positions[reference_bone]
        f0, f1, f2, f3 = frames[0], frames[1], frames[-2], frames[-1]
        dt0 = max((f1 - f0) / fps, 1e-9)
        dt1 = max((f3 - f2) / fps, 1e-9)
        v_first = (p[1] - p[0]) / dt0
        v_last = (p[-1] - p[-2]) / dt1
        seam_velocity_jump = float((v_first - v_last).length)
    seam_closed = bool(max_pos_gap <= loop_position_tolerance
                       and max_rot_gap <= loop_rotation_tolerance_deg)
    loop_continuity = {
        "reference_bone": reference_bone,
        "first_frame": float(frames[0]) if frames else None,
        "last_frame": float(frames[-1]) if frames else None,
        "max_bone_position_gap_armature": float(max_pos_gap),
        "max_bone_position_gap_bone": worst_pos,
        "max_bone_rotation_gap_deg": float(max_rot_gap),
        "max_bone_rotation_gap_bone": worst_rot,
        "position_tolerance": float(loop_position_tolerance),
        "rotation_tolerance_deg": float(loop_rotation_tolerance_deg),
        "seam_velocity_jump_world": seam_velocity_jump,
        "seam_velocity_units": "Blender world units/s",
        "closed_within_tolerance": seam_closed,
        "seam_status": "closed_within_tolerance" if seam_closed else "open_seam",
        "offending_bones": sorted(seam_rows, key=lambda r: max(r["position_gap_armature"],
                                                               r["rotation_gap_deg"] / 100.0),
                                  reverse=True)[:8],
        "travel_carrier_net_displacement_armature":
            (selected_root_metrics or {}).get("net_displacement"),
        "note": "seam differences are measured; loop intent is not inferred from clip names",
    }

    # Events and phases.
    events = read_action_meta_analysis(action, duration, fps=fps)

    # Contacts/gait in Blender world space.
    contact_data = {}
    for name in contact_bones:
        if name not in world_positions:
            continue
        data = _contact_intervals(frames, world_positions[name],
                                  float(contact_speed_threshold),
                                  float(contact_height_tolerance), fps,
                                  relative_speed_fraction=contact_relative_speed_fraction)
        if data is not None:
            contact_data[name] = data
    gait = _analyze_gait_and_events(contact_data, events, frames, fps,
                                    contact_speed_threshold, contact_height_tolerance,
                                    relative_speed_fraction=contact_relative_speed_fraction)

    units = {
        "source_clip_units": {
            "space": "source_clip_local_key_values",
            "label": "unconverted source clip key units; no metre conversion",
            "assumed_meter": False,
            "raw_snapshot_available": bool((stored or {}).get("source_motion")),
        },
        "pose_basis_curve_values": {
            "space": "imported_source_key_values_in_blender_pose_basis",
            "label": "raw F-Curve basis values (source key numeric magnitudes, axis-permuted)",
            "assumed_meter": False,
        },
        "armature_local": {
            "space": "blender_armature_space",
            "label": "Blender armature-local coordinates; object transform excluded",
            "assumed_meter": False,
            "object_scale_applied": False,
        },
        "blender_world": {
            "space": "blender_world_space",
            "label": "Blender world coordinates; object location/rotation/scale included",
            "assumed_meter": False,
            "object_scale_applied": True,
        },
        "object_scale": _vec(object_scale),
        "object_location": _vec(object_location),
        "object_rotation_quaternion_wxyz": _quat_wxyz(object_rotation),
        "up_axis": _vec(UP_AXIS),
        "up_axis_note": "Blender Z-up declared for armature/world headings; source up-axis not assumed",
        "source_ref_scale": ((stored or {}).get("intrinsic", {}) or {}).get("ref_scale"),
        "source_ref_scale_applied": False,
        "meter_assumption": False,
    }

    local_velocity = None
    if selected_carrier and len(frames) > 1 and selected_carrier in arm_positions:
        orientation_seq = (arm_rotations.get("Bip01") or arm_rotations.get(reference_bone)
                           or arm_rotations.get(selected_carrier))
        if orientation_seq:
            q0 = orientation_seq[0]
            local_disp = Vector((0.0, 0.0, 0.0))
            total_dt = 0.0
            positions = arm_positions[selected_carrier]
            for i in range(len(frames) - 1):
                dt = (frames[i + 1] - frames[i]) / fps
                if dt <= 1e-12:
                    continue
                q_delta = orientation_seq[i] @ q0.inverted()
                step_world = positions[i + 1] - positions[i]
                local_disp += q_delta.inverted() @ step_world
                total_dt += dt
            if total_dt > 1e-12:
                avg_local = local_disp / total_dt
                local_velocity = {
                    "coordinate_space": "initial_armature_body_frame_rotated_by_reference_orientation",
                    "mean_forward_speed": float(avg_local.dot(Vector(ARM_FORWARD))),
                    "mean_right_speed": float(avg_local.dot(Vector(ARM_RIGHT))),
                    "average_local_velocity": _vec(avg_local),
                    "basis_note": "forward=-Y/right=-X deduced from import coordinate convention",
                }
    source_snapshot = (stored or {}).get("source_motion")
    features = None
    result_pre = {
        "duration": duration,
        "root_motion": {
            "travel_carriers": travel_carriers,
            "selected_carrier": selected_carrier,
            "legacy_travels_rule": legacy_travels_rule,
            "missing_root_bones": missing_roots,
            "travel_displacement_armature": (selected_root_metrics or {}).get("net_displacement"),
            "travel_path_length_armature": (selected_root_metrics or {}).get("path_length"),
            "selected_carrier_orientation": (selected_root_metrics or {}).get("orientation"),
            "local_velocity_armature": local_velocity,
            "note": ("root travel carriers are measured separately from articulated body bones; "
                     "variation of Bip01 alone is not assumed to be travel"),
        },
    }
    features = motion_features(result_pre)
    blend_relations = analyze_blend_relations(extract_blend_observations(stored), features)

    evidence = {
        "verified": [
            "trajectory, velocity, orientation and seam metrics measured from current Action F-Curves and armature rest matrices",
            "source/armature/world spaces kept distinct with object scale reported separately",
            "raw cd_meta event/phase values and durations are reported without semantic conversion",
        ],
        "hypotheses": [
            {"statement": "heuristic contact intervals approximate ground contact",
             "evidence_level": "deduced",
             "basis": "foot speed <= threshold and height within tolerance of sampled minimum; no game contact tag verification"},
            {"statement": "legacy event labels 2..7 may describe swing/planted/step-top phases",
             "evidence_level": "unknown",
             "basis": "meta.TAG_NAMES is a human-derived legacy label; checked against measured foot motion per event"},
            {"statement": "blend parameters may relate to measured forward/lateral speed and yaw rate",
             "evidence_level": "deduced",
             "basis": "dimension-name comparison and numeric relation; runtime use not observed"},
        ],
        "undecoded": [
            "runtime character controller authority between entity controller and root-motion channels",
            "meaning of event types 0/1 and out-of-range values",
            "full semantics of event types 2..7 and phase selectors a/b/x/y/z",
            "source/blend parameter units and origin; no metre assumption",
            "game ground plane/contact truth beyond sampled minimum-height heuristics",
        ],
    }

    def endpoint_info(kind, index):
        root = selected_carrier if selected_carrier in arm_positions else None
        ref = reference_bone if reference_bone in arm_positions else root
        data = {
            "kind": kind,
            "frame": float(frames[index]),
            "time_s": float((frames[index] - frames[0]) / fps),
            "root_carrier": selected_carrier,
            "root_position_armature": _vec(arm_positions[root][index]) if root else None,
            "root_position_world": _vec(world_positions[root][index]) if root else None,
            "root_orientation_armature_wxyz": _quat_wxyz(arm_rotations[root][index]) if root else None,
            "root_orientation_world_wxyz": _quat_wxyz(world_rotations[root][index]) if root else None,
            "reference_bone": ref,
            "reference_position_armature": _vec(arm_positions[ref][index]) if ref else None,
            "reference_position_world": _vec(world_positions[ref][index]) if ref else None,
            "foot_positions_armature": {
                bone: _vec(arm_positions[bone][index])
                for bone in contact_bones if bone in arm_positions
            },
            "foot_positions_world": {
                bone: _vec(world_positions[bone][index])
                for bone in contact_bones if bone in world_positions
            },
        }
        return data

    staging_contacts = {}
    for bone in contact_bones:
        if bone not in contact_data:
            continue
        intervals = []
        for interval in contact_data[bone]["contact_intervals"]:
            intervals.append({
                "begin_frame": interval["begin_frame"],
                "end_frame": interval["end_frame"],
                "begin_s": interval["begin_s"],
                "end_s": interval["end_s"],
                "duration_s": interval["duration_s"],
                "begin_position_world": interval["begin_position_world"],
                "end_position_world": interval["end_position_world"],
                "mean_position_world": interval["mean_position_world"],
                "min_height": interval["min_height"],
                "max_height": interval["max_height"],
                "mean_speed": interval["mean_speed"],
            })
        staging_contacts[bone] = intervals
    staging_points = {
        "diagnostic_only": True,
        "note": ("read-only derived transforms for entry/exit/contact staging; "
                 "no runtime anchor system, controller, IK or foot locking"),
        "units": {"positions": "armature-local and Blender world (object transform included)",
                  "time": "seconds from clip start at fps; frames in Action range",
                  "assumed_meter": False},
        "entry": endpoint_info("entry", 0),
        "exit": endpoint_info("exit", -1),
        "contacts": staging_contacts,
        "root_travel": {
            "selected_carrier": selected_carrier,
            "armature_net_displacement": (selected_root_metrics or {}).get("net_displacement"),
            "armature_path_length": (selected_root_metrics or {}).get("path_length"),
            "world_net_displacement": (((travel_carriers.get(selected_carrier) or {}).get("world")
                                        or {}).get("net_displacement")),
            "loop_seam_status": loop_continuity["seam_status"],
        },
    }
    result = {
        "version": MOTION_VERSION,
        "scope": analysis.SCOPE_CURRENT,
        "measurement": "pose_sampled_from_current_action_curves",
        "action": action.name,
        "slot": slot_obj.identifier if slot_obj is not None else None,
        "fps": float(fps),
        "frame_start": float(start),
        "frame_end": float(end),
        "duration": float(duration),
        "sample_count": len(frames),
        "sample_step_frames": (float(frames[1] - frames[0]) if len(frames) > 1 else 0.0),
        "digest": digest,
        "rig_digest": rig_digest,
        "object_digest": object_digest,
        "units": units,
        "source_snapshot": source_snapshot,
        "root_motion": result_pre["root_motion"],
        "skeletal_motion": {
            "reference_bone": reference_bone,
            "reference_armature": reference_metrics_arm,
            "reference_world": reference_metrics_world,
            "tracked_bones": tracked_metrics,
            "pelvis_relative_to_root": pelvis_relative,
            "note": ("non-root bones are measured in armature space and relative to Bip01; "
                     "the reference bone world metrics include object scale"),
        },
        "loop_continuity": loop_continuity,
        "staging_points": staging_points,
        "events": events,
        "contacts": {
            "space": "blender_world_with_object_scale",
            "available_bones": contact_bones,
            "thresholds": {
                "speed_threshold_world_units_per_s": float(contact_speed_threshold),
                "relative_speed_fraction_of_foot_median": float(contact_relative_speed_fraction),
                "height_tolerance_world_units": float(contact_height_tolerance),
                "note": "explicit diagnostic heuristics; not game contact truth",
            },
            "feet": gait["feet"],
            "left_right": gait["left_right"],
            "event_alignment": gait["event_alignment"],
        },
        "blend_parameters": blend_relations,
        "evidence": evidence,
    }
    result = _json_safe(result)
    if use_cache:
        _remember(cache_key, copy.deepcopy(result))
    return result


def inspect_action_motion(obj, action, **kwargs):
    return measure_action(obj, action, **kwargs)


# ---------------------------------------------------------------------------
# Source clip measurement (on demand from decoded TrackData in analysis)
# ---------------------------------------------------------------------------

def measure_source_td(td, header=None, *, fps=FPS, **kwargs):
    """Measurement wrapper for a decoded source clip (raw source key units)."""
    from . import analysis
    summary = source_motion_summary(td, header, fps=fps,
                                   max_samples=kwargs.get("max_samples", DEFAULT_MAX_SAMPLES))
    result = dict(summary)
    result["scope"] = analysis.SCOPE_SOURCE_ON_DEMAND
    result["measurement"] = "decoded_source_keys"
    return _json_safe(result)
