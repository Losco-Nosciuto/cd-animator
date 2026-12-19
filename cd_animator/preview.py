"""Reversible preview sessions for imported actions.

A preview is an explicit, restorable change to how an armature is displayed.
It is separate from importing a clip: importing creates an Action, while a
PreviewSession changes only transient scene/armature/animation state and can
roll that state back later.

Three modes are supported:

* ISOLATED: one Action evaluated alone. The pose is reset first, so bones
  without channels stay on the rest pose, and non-companion NLA tracks are
  temporarily muted (never deleted). CD face and CD chains tracks remain
  companions.
* OVERLAY: a base Action on a temporary NLA strip plus an overlay Action as
  the active Action. The overlay uses an explicitly chosen Blender blend mode
  and influence; channels absent from the overlay keep the base result.
  Manual `phase_offset` shifts the base strip's scene start by that many
  frames (positive advances the overlay relative to the base); `frame_start`
  and `frame_end` set the manual preview interval.
* NLA: normal evaluation of the user's NLA stack. Nothing is reset, muted or
  structurally changed; user settings are respected.

Snapshots record Action/slot, NLA tracks/strips, pose bones, object transform,
scene range/frame/FPS and evaluation state. Source Actions are never edited.
"""

from __future__ import annotations

from dataclasses import dataclass

import bpy
from . import anim

ISOLATED = "ISOLATED"
OVERLAY = "OVERLAY"
NLA = "NLA"
MODES = (ISOLATED, OVERLAY, NLA)
COMPOSITION_MODES = ("REPLACE", "COMBINE", "ADD", "SUBTRACT", "MULTIPLY")
_COMPANION_TRACKS = (anim.FACE_TRACK, "CD chains")
_TEMP_BASE = "CD Preview Base"
_TEMP_FACE = "CD Preview Face"
_TEMP_OVERLAY = "CD Preview Overlay"


class PreviewError(Exception):
    """A preview could not be applied or restored safely."""


@dataclass
class _SceneState:
    scene: object
    frame_current: int
    frame_subframe: float
    frame_start: int
    frame_end: int
    frame_step: int
    use_preview_range: bool
    preview_start: int
    preview_end: int
    fps: int
    fps_base: float


@dataclass
class _BoneState:
    rotation_mode: str
    rotation_quaternion: tuple
    rotation_euler: tuple
    rotation_axis_angle: tuple
    location: tuple
    scale: tuple


@dataclass
class _StripState:
    strip: object
    action: object | None
    action_slot: object | None
    values: dict


@dataclass
class _TrackState:
    track: object
    values: dict
    strips: list


@dataclass
class _AnimState:
    had_data: bool
    action: object | None
    action_slot: object | None
    active_track: object | None
    values: dict
    tracks: list


@dataclass
class _ObjectState:
    parent: object | None
    parent_type: str
    parent_bone: str
    matrix_parent_inverse: object
    matrix_basis: object
    matrix_world: object
    rotation_mode: str
    location: tuple
    rotation_euler: tuple
    rotation_quaternion: tuple
    rotation_axis_angle: tuple
    scale: tuple
    pose_position: str
    seated_action_present: bool
    seated_action: object


def _vec(v):
    return tuple(v)


def _action_bounds(action):
    """(start, end) in frames for an Action, using its explicit frame range."""
    if action is None:
        return 0.0, 1.0
    if getattr(action, "use_frame_range", False):
        start, end = float(action.frame_start), float(action.frame_end)
    else:
        rng = action.frame_range
        start, end = float(rng[0]), float(rng[1])
    if end <= start:
        end = start + 1.0
    return start, end


def _resolve_action(value):
    if isinstance(value, str):
        action = bpy.data.actions.get(value)
        if action is None:
            raise PreviewError(f"No action called {value}")
        return action
    if value is None:
        raise PreviewError("No action was given to preview")
    if not isinstance(value, bpy.types.Action):
        raise PreviewError(f"{value!r} is not a Blender Action")
    return value


def _resolve_slot(action, armature, slot=None):
    slots = list(action.slots)
    if slot is not None:
        if isinstance(slot, str):
            found = next((s for s in slots if s.identifier == slot), None)
        else:
            found = next((s for s in slots if s == slot), None)
        if found is None:
            raise PreviewError(f"Action {action.name} has no slot {slot!r}")
        return found
    if not slots:
        raise PreviewError(f"Action {action.name} has no slots")
    wanted = "OB" + armature.name
    old = next((s for s in slots if s.identifier == wanted), None)
    if old is not None:
        return old
    by_display = next((s for s in slots if s.name_display == armature.name), None)
    if by_display is not None:
        return by_display
    object_slot = next((s for s in slots if s.target_id_type == "OBJECT"), None)
    return object_slot or slots[0]


def _is_face_action(action):
    return action is not None and action.get("cd_face") is True


def _snapshot_scene(scene):
    return _SceneState(
        scene=scene,
        frame_current=int(scene.frame_current),
        frame_subframe=float(getattr(scene, "frame_subframe", 0.0)),
        frame_start=int(scene.frame_start),
        frame_end=int(scene.frame_end),
        frame_step=int(getattr(scene, "frame_step", 1)),
        use_preview_range=bool(getattr(scene, "use_preview_range", False)),
        preview_start=int(getattr(scene, "frame_preview_start", getattr(scene, "preview_start", scene.frame_start))),
        preview_end=int(getattr(scene, "frame_preview_end", getattr(scene, "preview_end", scene.frame_end))),
        fps=int(scene.render.fps),
        fps_base=float(scene.render.fps_base),
    )


def _snapshot_strip(strip):
    strip_action = getattr(strip, "action", None)
    strip_slot = getattr(strip, "action_slot", None)
    fields = (
        "name", "mute", "influence", "blend_type", "extrapolation",
        "frame_start", "frame_end", "action_frame_start", "action_frame_end",
        "repeat", "scale", "use_animated_influence", "use_sync_length",
        "use_reverse", "blend_in", "blend_out", "use_auto_blend",
        "use_animated_time", "use_animated_time_cyclic",
    )
    values = {}
    for field in fields:
        try:
            values[field] = getattr(strip, field)
        except (AttributeError, RuntimeError, ReferenceError):
            pass
    return _StripState(strip, strip_action, strip_slot, values)


def _snapshot_animation(armature):
    ad = armature.animation_data
    if ad is None:
        return _AnimState(False, None, None, None, {}, [])
    active_track = None
    try:
        active_track = ad.nla_tracks.active
    except (AttributeError, RuntimeError, ReferenceError):
        pass
    fields = ("use_nla", "use_tweak_mode", "action_blend_type", "action_extrapolation",
              "action_influence", "use_pin")
    values = {}
    for field in fields:
        try:
            values[field] = getattr(ad, field)
        except (AttributeError, RuntimeError, ReferenceError):
            pass
    tracks = []
    for track in ad.nla_tracks:
        tvals = {}
        for field in ("name", "mute", "is_solo", "lock"):
            try:
                tvals[field] = getattr(track, field)
            except (AttributeError, RuntimeError, ReferenceError):
                pass
        tracks.append(_TrackState(track, tvals, [_snapshot_strip(s) for s in track.strips]))
    return _AnimState(True, ad.action, ad.action_slot, active_track, values, tracks)


def _snapshot_object(armature):
    seated_present = "cd_seated_action" in armature
    return _ObjectState(
        parent=armature.parent,
        parent_type=armature.parent_type,
        parent_bone=getattr(armature, "parent_bone", ""),
        matrix_parent_inverse=armature.matrix_parent_inverse.copy(),
        matrix_basis=armature.matrix_basis.copy(),
        matrix_world=armature.matrix_world.copy(),
        rotation_mode=armature.rotation_mode,
        location=_vec(armature.location),
        rotation_euler=_vec(armature.rotation_euler),
        rotation_quaternion=_vec(armature.rotation_quaternion),
        rotation_axis_angle=_vec(armature.rotation_axis_angle),
        scale=_vec(armature.scale),
        pose_position=armature.data.pose_position,
        seated_action_present=seated_present,
        seated_action=armature.get("cd_seated_action") if seated_present else None,
    )


def _snapshot_pose(armature):
    out = {}
    for pb in armature.pose.bones:
        out[pb.name] = _BoneState(
            pb.rotation_mode,
            _vec(pb.rotation_quaternion),
            _vec(pb.rotation_euler),
            _vec(pb.rotation_axis_angle),
            _vec(pb.location),
            _vec(pb.scale),
        )
    return out


class _Snapshot:
    def __init__(self, armature, scene, scene_state=None):
        self.scene = scene_state if scene_state is not None else _snapshot_scene(scene)
        self.object = _snapshot_object(armature)
        self.pose = _snapshot_pose(armature)
        self.animation = _snapshot_animation(armature)


@dataclass
class _OverlayState:
    base_action: object
    overlay_action: object
    base_slot: object
    overlay_slot: object
    base_track: object
    base_strip: object
    base_start: float
    base_length: float
    influence: float
    composition: str
    phase_offset: float
    frame_start: float
    frame_end: int | None
    explicit_end: bool


@dataclass
class _SceneCoord:
    scene: object
    baseline: _SceneState
    sessions: list
    order: list


# ---------------------------------------------------------------------------
# Live sessions and lifecycle handlers
# ---------------------------------------------------------------------------

_SESSIONS = []
_SAVE_SUSPENDED = []
_SCENE_COORDS = {}
_HANDLERS_INSTALLED = False


def _scene_coord(scene):
    """Shared baseline for all open sessions on one scene."""
    key = scene.as_pointer()
    coord = _SCENE_COORDS.get(key)
    if coord is not None:
        try:
            if coord.scene == scene:
                return coord
        except ReferenceError:
            pass
    coord = _SceneCoord(scene, _snapshot_scene(scene), [], [])
    _SCENE_COORDS[key] = coord
    return coord


def _scene_state_write(state, restore_frame):
    scene = state.scene
    try:
        scene.render.fps = state.fps
        scene.render.fps_base = state.fps_base
        scene.frame_start = state.frame_start
        scene.frame_end = state.frame_end
        scene.frame_step = state.frame_step
        if hasattr(scene, "use_preview_range"):
            scene.use_preview_range = state.use_preview_range
            if hasattr(scene, "frame_preview_start"):
                scene.frame_preview_start = state.preview_start
                scene.frame_preview_end = state.preview_end
            else:
                if hasattr(scene, "preview_start"):
                    scene.preview_start = state.preview_start
                if hasattr(scene, "preview_end"):
                    scene.preview_end = state.preview_end
    except (AttributeError, RuntimeError, TypeError):
        pass
    if restore_frame:
        try:
            scene.frame_set(int(state.frame_current), subframe=float(state.frame_subframe))
        except (AttributeError, TypeError, RuntimeError):
            try:
                scene.frame_current = state.frame_current
            except (AttributeError, RuntimeError):
                pass


def _apply_scene_presentation(session, coord):
    """Restore the scene fields owned by the newest live preview session, or
    the shared baseline when no preview presentation remains."""
    coord.order[:] = [s for s in coord.order
                      if not s._closed and not s._suspended_for_save
                      and s._scene_presentation is not None and s in coord.sessions]
    if not coord.order:
        _scene_state_write(coord.baseline, True)
        return
    top = coord.order[-1]
    pres = top._scene_presentation
    state = _SceneState(
        scene=coord.scene,
        frame_current=coord.baseline.frame_current,
        frame_subframe=coord.baseline.frame_subframe,
        frame_start=pres["frame_start"],
        frame_end=pres["frame_end"],
        frame_step=coord.baseline.frame_step,
        use_preview_range=coord.baseline.use_preview_range,
        preview_start=coord.baseline.preview_start,
        preview_end=coord.baseline.preview_end,
        fps=pres["fps"],
        fps_base=pres["fps_base"],
    )
    _scene_state_write(state, False)
    # Keep the currently displayed frame; clear any stale frame state only
    # when closing down to no active preview above.
    try:
        coord.scene.frame_set(int(coord.scene.frame_current),
                              subframe=float(getattr(coord.scene, "frame_subframe", 0.0)))
    except (AttributeError, TypeError, RuntimeError):
        pass


def active_session(armature=None):
    """The newest open session, or the one for `armature` when given."""
    for session in reversed(_SESSIONS):
        if session.closed:
            continue
        if armature is None or session.armature == armature:
            return session
    return None


def active_sessions():
    return [s for s in _SESSIONS if not s.closed]


def restore_all():
    """Restore every open session. Returns a list of (session, problems)."""
    results = []
    for session in list(reversed(_SESSIONS)):
        try:
            results.append((session, session.restore()))
        except Exception as exc:  # keep closing the others
            session.problems.append(f"restore failed: {exc}")
            results.append((session, list(session.problems)))
            session._closed = True
    return results


def _drop_sessions():
    for session in list(_SESSIONS):
        coord = getattr(session, "_scene_coord", None)
        if coord is not None and session in coord.sessions:
            coord.sessions.remove(session)
        if coord is not None and session in coord.order:
            coord.order.remove(session)
        session._closed = True
        session._suspended_for_save = False
        session._scene_coord = None
        session._scene_presentation = None
        session._temp_tracks = []
        session._overlay = None
        session._snapshot = None
    _SESSIONS.clear()
    _SAVE_SUSPENDED.clear()
    _SCENE_COORDS.clear()


def _resume_saved_sessions():
    sessions = list(_SAVE_SUSPENDED)
    _SAVE_SUSPENDED.clear()
    for session in sessions:
        try:
            session._resume_after_save()
        except Exception as exc:
            session.problems.append(f"resume after save failed: {exc}")


@bpy.app.handlers.persistent
def _on_save_pre(*_args):
    # Restore the pre-preview state while Blender writes the file; save_post
    # re-applies the live preview so the UI continues where it was. Capture
    # every session's live scene frame before any session restores a shared
    # scene.
    _SAVE_SUSPENDED.clear()
    pending = []
    for session in list(_SESSIONS):
        request = session._preview_request()
        if request is None:
            continue
        ui = (int(session.scene.frame_current),
              float(getattr(session.scene, "frame_subframe", 0.0)))
        pending.append((session, request, ui))
    for session, request, ui in pending:
        try:
            if session._suspend_for_save(request, ui):
                _SAVE_SUSPENDED.append(session)
        except Exception as exc:
            session.problems.append(f"save suspend failed: {exc}")


@bpy.app.handlers.persistent
def _on_save_post(*_args):
    _resume_saved_sessions()


@bpy.app.handlers.persistent
def _on_save_post_fail(*_args):
    _resume_saved_sessions()


@bpy.app.handlers.persistent
def _on_load_pre(_dummy=None):
    _SAVE_SUSPENDED.clear()
    try:
        restore_all()
    except Exception:
        _drop_sessions()
    _SAVE_SUSPENDED.clear()


@bpy.app.handlers.persistent
def _on_load_post(_dummy=None):
    _drop_sessions()


@bpy.app.handlers.persistent
def _on_exit_pre(_dummy=None):
    _SAVE_SUSPENDED.clear()
    try:
        restore_all()
    except Exception:
        _drop_sessions()


@bpy.app.handlers.persistent
def _on_undo_pre(_dummy=None):
    # Leave the preview before Blender swaps the undo state: preview changes
    # are not undo steps, so the file returns to its pre-preview baseline.
    try:
        restore_all()
    except Exception:
        _drop_sessions()


@bpy.app.handlers.persistent
def _on_redo_pre(_dummy=None):
    try:
        restore_all()
    except Exception:
        _drop_sessions()


@bpy.app.handlers.persistent
def _on_undo_post(_dummy=None):
    # Blender may have replaced datablocks; snapshots may no longer be valid.
    _drop_sessions()


@bpy.app.handlers.persistent
def _on_redo_post(_dummy=None):
    _drop_sessions()


def _install_handlers():
    global _HANDLERS_INSTALLED
    if _HANDLERS_INSTALLED:
        return
    pairs = (
        (bpy.app.handlers.save_pre, _on_save_pre),
        (bpy.app.handlers.save_post, _on_save_post),
        (bpy.app.handlers.save_post_fail, _on_save_post_fail),
        (bpy.app.handlers.load_pre, _on_load_pre),
        (bpy.app.handlers.load_post, _on_load_post),
        (bpy.app.handlers.exit_pre, _on_exit_pre),
        (bpy.app.handlers.undo_pre, _on_undo_pre),
        (bpy.app.handlers.undo_post, _on_undo_post),
        (bpy.app.handlers.redo_pre, _on_redo_pre),
        (bpy.app.handlers.redo_post, _on_redo_post),
    )
    for collection, fn in pairs:
        if fn not in collection:
            collection.append(fn)
    _HANDLERS_INSTALLED = True


def _remove_handlers():
    global _HANDLERS_INSTALLED
    for collection, fn in (
        (bpy.app.handlers.save_pre, _on_save_pre),
        (bpy.app.handlers.save_post, _on_save_post),
        (bpy.app.handlers.save_post_fail, _on_save_post_fail),
        (bpy.app.handlers.load_pre, _on_load_pre),
        (bpy.app.handlers.load_post, _on_load_post),
        (bpy.app.handlers.exit_pre, _on_exit_pre),
        (bpy.app.handlers.undo_pre, _on_undo_pre),
        (bpy.app.handlers.undo_post, _on_undo_post),
        (bpy.app.handlers.redo_pre, _on_redo_pre),
        (bpy.app.handlers.redo_post, _on_redo_post),
    ):
        if fn in collection:
            collection.remove(fn)
    _HANDLERS_INSTALLED = False


def register():
    _install_handlers()


def unregister():
    restore_all()
    _remove_handlers()


# ---------------------------------------------------------------------------
# PreviewSession
# ---------------------------------------------------------------------------

class PreviewSession:
    """Snapshot an armature and scene, apply previews, then restore exactly."""

    def __init__(self, context, armature=None):
        if armature is None:
            if isinstance(context, bpy.types.Object):
                armature = context
                context = bpy.context
            else:
                armature = getattr(context, "object", None)
        if not isinstance(armature, bpy.types.Object) or armature.type != "ARMATURE":
            raise PreviewError("PreviewSession needs an armature object")
        scene = getattr(context, "scene", None) or bpy.context.scene
        self.context = context
        self.scene = scene
        self.armature = armature
        self.problems = []
        self._closed = False
        self._dirty = False
        self._mode = None
        self._temp_tracks = []
        self._overlay = None
        self._preview_action = None
        self._preview_slot = None
        self._isolated_request = None
        self._reset_pose = True
        self._suspended_for_save = False
        self._suspended_request = None
        self._suspended_ui = None
        self._scene_presentation = None
        _install_handlers()
        previous = active_session(armature)
        if previous is not None and previous is not self:
            previous.restore()
        self._scene_coord = _scene_coord(scene)
        self._snapshot = _Snapshot(armature, scene, self._scene_coord.baseline)
        self._scene_coord.sessions.append(self)
        _SESSIONS.append(self)

    # -- basic properties ---------------------------------------------------

    @property
    def closed(self):
        return self._closed

    @property
    def mode(self):
        return self._mode

    @property
    def action(self):
        return self._preview_action

    @property
    def overlay_state(self):
        return self._overlay

    @property
    def influence(self):
        return self._overlay.influence if self._overlay is not None else None

    @property
    def composition(self):
        return self._overlay.composition if self._overlay is not None else None

    @property
    def phase_offset(self):
        return self._overlay.phase_offset if self._overlay is not None else None

    @property
    def base_action(self):
        return self._overlay.base_action if self._overlay is not None else None

    @property
    def overlay_action(self):
        return self._overlay.overlay_action if self._overlay is not None else None

    # -- context manager ----------------------------------------------------

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.restore()
        return False

    # -- public preview modes ----------------------------------------------

    def isolated(self, action, *, slot=None, layer=True, frame_start=0,
                 frame_end=None, reset_pose=True):
        """Preview one Action alone, with interfering NLA temporarily muted."""
        if self._closed:
            raise PreviewError("Preview session is closed")
        try:
            action = _resolve_action(action)
            slot = _resolve_slot(action, self.armature, slot)
            if self._dirty:
                self._restore_internal()
            self._dirty = True
            self._apply_isolated(action, slot, layer, frame_start, frame_end, reset_pose)
            return self
        except Exception:
            self._fail_and_restore()
            raise

    def overlay_preview(self, base_action, overlay_action, *, base_slot=None,
                        overlay_slot=None, composition="REPLACE", influence=1.0,
                        phase_offset=0.0, frame_start=0.0, frame_end=None,
                        reset_pose=True):
        """Preview base + overlay with explicit Blender blend mode/influence."""
        if self._closed:
            raise PreviewError("Preview session is closed")
        if composition not in COMPOSITION_MODES:
            raise PreviewError(f"Unsupported composition mode {composition!r}; "
                               f"choose one of {', '.join(COMPOSITION_MODES)}")
        try:
            influence = float(influence)
            phase_offset = float(phase_offset)
        except (TypeError, ValueError) as exc:
            raise PreviewError(f"Invalid overlay value: {exc}") from exc
        if not 0.0 <= influence <= 1.0:
            raise PreviewError("Overlay influence must be between 0 and 1")
        try:
            base_action = _resolve_action(base_action)
            overlay_action = _resolve_action(overlay_action)
            base_slot = _resolve_slot(base_action, self.armature, base_slot)
            overlay_slot = _resolve_slot(overlay_action, self.armature, overlay_slot)
            if self._dirty:
                self._restore_internal()
            self._dirty = True
            self._apply_overlay(base_action, base_slot, overlay_action, overlay_slot,
                                composition, influence, phase_offset,
                                float(frame_start), frame_end, reset_pose)
            return self
        except Exception:
            self._fail_and_restore()
            raise

    # Short conventional alias.
    overlay = overlay_preview

    def nla_composition(self):
        """Enter NLA composition mode without changing the user's NLA setup."""
        if self._closed:
            raise PreviewError("Preview session is closed")
        try:
            if self._dirty:
                self._restore_internal()
            self._dirty = False
            self._mode = NLA
            self._preview_action = None
            self._preview_slot = None
            self._overlay = None
            return self
        except Exception:
            self._fail_and_restore()
            raise

    def change_action(self, action, *, slot=None):
        """Switch the previewed Action without replacing the original snapshot."""
        if self._closed:
            raise PreviewError("Preview session is closed")
        if self._mode == OVERLAY and self._overlay is not None:
            ov = self._overlay
            return self.overlay_preview(
                ov.base_action, action, base_slot=ov.base_slot, overlay_slot=slot,
                composition=ov.composition, influence=ov.influence,
                phase_offset=ov.phase_offset, frame_start=ov.frame_start,
                frame_end=ov.frame_end if ov.explicit_end else None)
        return self.isolated(action, slot=slot)

    def set_overlay(self, *, influence=None, composition=None, phase_offset=None,
                    frame_end=None):
        """Adjust an active overlay preview without replacing the snapshot."""
        if self._closed:
            raise PreviewError("Preview session is closed")
        if self._mode != OVERLAY or self._overlay is None:
            raise PreviewError("No overlay preview is active")
        if influence is not None:
            influence = float(influence)
            if not 0.0 <= influence <= 1.0:
                raise PreviewError("Overlay influence must be between 0 and 1")
        if composition is not None and composition not in COMPOSITION_MODES:
            raise PreviewError(f"Unsupported composition mode {composition!r}")
        if phase_offset is not None:
            phase_offset = float(phase_offset)
        if frame_end is not None:
            frame_end = int(round(frame_end))
            if frame_end < int(round(self._overlay.frame_start)):
                raise PreviewError("Overlay frame_end is before frame_start")
        ov = self._overlay
        ad = self.armature.animation_data
        if ad is None:
            raise PreviewError("Armature lost its animation data")
        # Re-assert the previewed overlay if another action was assigned
        # during the preview.
        try:
            ad.action = ov.overlay_action
            ad.action_slot = ov.overlay_slot
            ad.use_nla = True
        except (RuntimeError, AttributeError):
            pass
        if influence is not None:
            ov.influence = influence
            ad.action_influence = influence
        if composition is not None:
            ov.composition = composition
            ad.action_blend_type = composition
        if phase_offset is not None:
            ov.phase_offset = phase_offset
            start = ov.frame_start + phase_offset
            ov.base_start = start
            try:
                ov.base_strip.frame_start = float(start)
                ov.base_strip.frame_end = float(start + ov.base_length)
            except (AttributeError, TypeError, RuntimeError) as exc:
                raise PreviewError(f"Cannot shift base strip: {exc}") from exc
        if frame_end is not None:
            ov.frame_end = frame_end
            ov.explicit_end = True
        if not ov.explicit_end:
            _, ov_end = _action_bounds(ov.overlay_action)
            ov.frame_end = int(round(max(ov.base_start + ov.base_length, ov_end, 1.0)))
        self.scene.frame_end = max(int(round(ov.frame_end)), int(round(ov.frame_start)) + 1)
        self._evaluate()
        return self

    # -- restore / cancel ---------------------------------------------------

    def restore(self):
        """Restore the snapshot; safe to call more than once."""
        if self._closed:
            return list(self.problems)
        try:
            self._restore_internal()
        finally:
            self._closed = True
            self._dirty = False
            self._suspended_for_save = False
            self._suspended_request = None
            self._suspended_ui = None
            self._mode = None
            self._overlay = None
            self._preview_action = None
            self._preview_slot = None
            self._isolated_request = None
            self._scene_presentation = None
            if self in _SESSIONS:
                _SESSIONS.remove(self)
            if self in _SAVE_SUSPENDED:
                _SAVE_SUSPENDED.remove(self)
            self._detach_scene_coord()
            self._snapshot = None
        return list(self.problems)

    def _detach_scene_coord(self):
        coord = getattr(self, "_scene_coord", None)
        if coord is None:
            return
        if self in coord.sessions:
            coord.sessions.remove(self)
        if self in coord.order:
            coord.order.remove(self)
        if not coord.sessions:
            key = coord.scene.as_pointer() if coord.scene is not None else None
            if key is not None and _SCENE_COORDS.get(key) is coord:
                _SCENE_COORDS.pop(key, None)
        self._scene_coord = None

    update_overlay = set_overlay
    end = restore

    def cancel(self):
        return self.restore()

    def close(self):
        return self.restore()

    def _fail_and_restore(self):
        try:
            if self._dirty:
                self._restore_internal()
        except Exception as exc:
            self.problems.append(f"rollback after error failed: {exc}")
        finally:
            self._closed = True
            self._dirty = False
            self._suspended_for_save = False
            self._suspended_request = None
            self._suspended_ui = None
            self._mode = None
            self._overlay = None
            self._preview_action = None
            self._preview_slot = None
            self._isolated_request = None
            self._scene_presentation = None
            if self in _SESSIONS:
                _SESSIONS.remove(self)
            if self in _SAVE_SUSPENDED:
                _SAVE_SUSPENDED.remove(self)
            self._detach_scene_coord()
            self._snapshot = None

    # -- save suspension and resume ----------------------------------------

    def _preview_request(self):
        if self._closed:
            return None
        if self._mode == ISOLATED and self._isolated_request is not None:
            return (ISOLATED, dict(self._isolated_request))
        if self._mode == OVERLAY and self._overlay is not None:
            ov = self._overlay
            return (OVERLAY, {
                "base_action": ov.base_action,
                "base_slot": ov.base_slot,
                "overlay_action": ov.overlay_action,
                "overlay_slot": ov.overlay_slot,
                "composition": ov.composition,
                "influence": ov.influence,
                "phase_offset": ov.phase_offset,
                "frame_start": ov.frame_start,
                "frame_end": ov.frame_end if ov.explicit_end else None,
                "reset_pose": self._reset_pose,
            })
        return None

    def _suspend_for_save(self, request=None, ui=None):
        """Restore the snapshot so the file is written without preview state."""
        if request is None:
            request = self._preview_request()
        if request is None:
            return False
        if self._suspended_for_save:
            return False
        if ui is None:
            ui = (int(self.scene.frame_current),
                  float(getattr(self.scene, "frame_subframe", 0.0)))
        self._suspended_request = request
        self._suspended_ui = ui
        self._suspended_for_save = True
        try:
            self._restore_internal()
        except Exception:
            self._suspended_for_save = False
            self._suspended_request = None
            self._suspended_ui = None
            raise
        return True

    def _resume_after_save(self):
        """Re-apply the live preview after a Save or Save As operation."""
        if not self._suspended_for_save:
            return
        self._suspended_for_save = False
        request = self._suspended_request
        ui = self._suspended_ui
        self._suspended_request = None
        self._suspended_ui = None
        if self._closed or request is None:
            return
        kind, args = request
        try:
            self._dirty = True
            if kind == ISOLATED:
                self._apply_isolated(
                    args["action"], args["slot"], args["layer"],
                    args["frame_start"], args["frame_end"], args["reset_pose"])
            elif kind == OVERLAY:
                self._apply_overlay(
                    args["base_action"], args["base_slot"], args["overlay_action"],
                    args["overlay_slot"], args["composition"], args["influence"],
                    args["phase_offset"], float(args["frame_start"]),
                    args["frame_end"], args["reset_pose"])
            if ui is not None:
                try:
                    self.scene.frame_set(int(ui[0]), subframe=float(ui[1]))
                except (AttributeError, TypeError, RuntimeError):
                    self.scene.frame_set(int(ui[0]))
                self._evaluate()
        except Exception as exc:
            self.problems.append(f"resume after save failed: {exc}")
            try:
                self._restore_internal()
            except Exception as rollback_exc:
                self.problems.append(f"rollback after save resume failed: {rollback_exc}")
            self._closed = True
            self._dirty = False
            self._mode = None
            self._overlay = None
            self._scene_presentation = None
            if self in _SESSIONS:
                _SESSIONS.remove(self)
            self._detach_scene_coord()
            self._snapshot = None

    # -- internal application ----------------------------------------------

    def _animation_data(self, create=False):
        ad = self.armature.animation_data
        if ad is None and create:
            ad = self.armature.animation_data_create()
        return ad

    def _unique_track_name(self, ad, base):
        names = {t.name for t in ad.nla_tracks}
        if base not in names:
            return base
        i = 2
        while f"{base}.{i:03d}" in names:
            i += 1
        return f"{base}.{i:03d}"

    def _remove_temp_tracks(self):
        ad = self._animation_data()
        if ad is not None:
            for track in list(self._temp_tracks):
                for current in list(ad.nla_tracks):
                    if current == track:
                        try:
                            ad.nla_tracks.remove(current)
                        except (RuntimeError, ReferenceError):
                            pass
                        break
        self._temp_tracks = []

    def _leave_tweak_mode(self, ad):
        if getattr(ad, "use_tweak_mode", False):
            try:
                ad.use_tweak_mode = False
            except (RuntimeError, AttributeError) as exc:
                raise PreviewError(f"Could not leave NLA Tweak Mode: {exc}") from exc

    def _isolate_nla(self, ad, *, mute_companions=False):
        """Temporarily mute interfering tracks; keep companion face/chains
        tracks if allowed, and clear solo flags so the preview evaluates."""
        ad.use_nla = True
        for track in ad.nla_tracks:
            try:
                track.is_solo = False
            except (AttributeError, RuntimeError):
                pass
            if track.name in _COMPANION_TRACKS and not mute_companions:
                continue
            try:
                track.mute = True
            except (AttributeError, RuntimeError):
                pass

    def _add_temp_track(self, ad, name):
        track = ad.nla_tracks.new()
        track.name = self._unique_track_name(ad, name)
        self._temp_tracks.append(track)
        return track

    def _add_strip(self, track, name, action, slot, start, length, *,
                   blend="REPLACE", extrapolation="HOLD", influence=1.0):
        strip = track.strips.new(name, 0, action)
        try:
            strip.action_slot = slot
        except (AttributeError, TypeError, RuntimeError):
            pass
        strip.blend_type = blend
        strip.extrapolation = extrapolation
        strip.influence = float(influence)
        strip.frame_start = float(start)
        strip.frame_end = float(start + max(float(length), 1.0))
        return strip

    def _set_scene(self, start, end):
        scene = self.scene
        scene.render.fps = anim.FPS
        scene.render.fps_base = 1.0
        start = int(round(start))
        end = max(int(round(end)), start + 1)
        scene.frame_start = start
        scene.frame_end = end
        self._scene_presentation = {
            "frame_start": start, "frame_end": end,
            "fps": anim.FPS, "fps_base": 1.0,
        }
        coord = getattr(self, "_scene_coord", None)
        if coord is not None:
            if self in coord.order:
                coord.order.remove(self)
            coord.order.append(self)

    def _evaluate(self):
        scene = self.scene
        try:
            scene.frame_set(int(scene.frame_current), subframe=float(getattr(scene, "frame_subframe", 0.0)))
        except (AttributeError, TypeError, RuntimeError):
            scene.frame_set(int(scene.frame_current))
        view_layer = getattr(self.context, "view_layer", None)
        if view_layer is not None:
            try:
                view_layer.update()
            except (RuntimeError, ReferenceError):
                pass

    def _apply_isolated(self, action, slot, layer, frame_start, frame_end, reset_pose):
        arm = self.armature
        self._reset_pose = bool(reset_pose)
        self._isolated_request = {
            "action": action, "slot": slot, "layer": layer,
            "frame_start": frame_start, "frame_end": frame_end,
            "reset_pose": bool(reset_pose),
        }
        ad = self._animation_data(create=True)
        if ad is None:
            raise PreviewError("Could not create animation data on the armature")
        self._leave_tweak_mode(ad)
        if reset_pose:
            anim.reset_pose(arm)

        # A facial clip with layering keeps its body clip as the base layer.
        if _is_face_action(action) and layer:
            self._isolate_nla(ad, mute_companions=True)
            body_action = ad.action if ad.action is not None and not _is_face_action(ad.action) else None
            if body_action is not None:
                try:
                    body_slot = ad.action_slot
                    if body_slot is None:
                        body_slot = _resolve_slot(body_action, arm)
                    ad.action = body_action
                    ad.action_slot = body_slot
                except (RuntimeError, AttributeError):
                    pass
            else:
                ad.action = None
            ad.use_nla = True
            start, end = _action_bounds(action)
            track = self._add_temp_track(ad, _TEMP_FACE)
            self._add_strip(track, "Face", action, slot, 0.0, max(end - start, 1.0),
                            blend="REPLACE", extrapolation="HOLD_FORWARD")
            total = max(end - start, 1.0)
            if body_action is not None:
                bstart, bend = _action_bounds(body_action)
                total = max(total, bend - bstart)
            self._preview_action = action
            self._preview_slot = slot
        else:
            # Preserve an active facial clip as a companion when previewing a
            # body action (the same body+face relationship the importer uses).
            baseline = self._snapshot.animation
            old_face = baseline.action if baseline.had_data else None
            old_face_slot = baseline.action_slot if baseline.had_data else None
            self._isolate_nla(ad)
            if (layer and old_face is not None and _is_face_action(old_face)
                    and ad.nla_tracks.get(anim.FACE_TRACK) is None):
                try:
                    if old_face_slot is None:
                        old_face_slot = _resolve_slot(old_face, arm)
                    fstart, fend = _action_bounds(old_face)
                    ftrack = self._add_temp_track(ad, _TEMP_FACE)
                    self._add_strip(ftrack, "Face", old_face, old_face_slot, 0.0,
                                    max(fend - fstart, 1.0), blend="REPLACE",
                                    extrapolation="HOLD_FORWARD")
                except (RuntimeError, PreviewError):
                    pass
            ad.action = action
            ad.action_slot = slot
            ad.action_blend_type = "REPLACE"
            ad.action_extrapolation = "HOLD"
            ad.action_influence = 1.0
            self._preview_action = action
            self._preview_slot = slot

        start, end = _action_bounds(action)
        total = max(end - start, 1.0)
        face = anim.face_action(arm)
        if face is not None:
            fstart, fend = _action_bounds(face)
            total = max(total, fend - fstart)
        if arm.get("cd_seated"):
            anim.seat_rider(arm)
        self._set_scene(frame_start, total if frame_end is None else frame_end)
        self._mode = ISOLATED
        self._overlay = None
        self._evaluate()

    def _apply_overlay(self, base_action, base_slot, overlay_action, overlay_slot,
                        composition, influence, phase_offset, frame_start,
                        frame_end, reset_pose):
        arm = self.armature
        self._reset_pose = bool(reset_pose)
        ad = self._animation_data(create=True)
        if ad is None:
            raise PreviewError("Could not create animation data on the armature")
        self._leave_tweak_mode(ad)
        if reset_pose:
            anim.reset_pose(arm)
        self._isolate_nla(ad)

        base_start_act, base_end_act = _action_bounds(base_action)
        base_len = max(base_end_act - base_start_act, 1.0)
        ov_start_act, ov_end_act = _action_bounds(overlay_action)
        ov_len = max(ov_end_act - ov_start_act, 1.0)

        # The overlay Action is evaluated as the active Action at the scene
        # frame. The base Action lives on a temporary NLA strip; placing its
        # start at frame_start + phase_offset gives the requested phase shift.
        base_scene_start = float(frame_start) + float(phase_offset)
        track = self._add_temp_track(ad, _TEMP_BASE)
        strip = self._add_strip(track, "Base", base_action, base_slot,
                                base_scene_start, base_len,
                                blend="REPLACE", extrapolation="HOLD", influence=1.0)
        ad.action = overlay_action
        ad.action_slot = overlay_slot
        ad.action_blend_type = composition
        ad.action_extrapolation = "HOLD"
        ad.action_influence = float(influence)
        ad.use_nla = True

        end_auto = max(base_scene_start + base_len, ov_len, 1.0)
        explicit = frame_end is not None
        scene_end = int(round(frame_end if explicit else end_auto))
        if scene_end < int(round(frame_start)):
            raise PreviewError("Overlay frame_end is before frame_start")
        if arm.get("cd_seated"):
            anim.seat_rider(arm)
        self._set_scene(frame_start, scene_end)
        self._overlay = _OverlayState(
            base_action=base_action, overlay_action=overlay_action,
            base_slot=base_slot, overlay_slot=overlay_slot,
            base_track=track, base_strip=strip,
            base_start=base_scene_start, base_length=base_len,
            influence=float(influence), composition=composition,
            phase_offset=float(phase_offset), frame_start=float(frame_start),
            frame_end=scene_end, explicit_end=explicit,
        )
        self._preview_action = overlay_action
        self._preview_slot = overlay_slot
        self._mode = OVERLAY
        self._evaluate()

    # -- restore internals --------------------------------------------------

    def _restore_strip(self, state):
        strip = state.strip
        # Action first, then slot: Blender clears the slot when action changes.
        try:
            strip.action = state.action
        except (AttributeError, TypeError, RuntimeError, ReferenceError) as exc:
            self.problems.append(f"strip action restore failed: {exc}")
        if state.action is not None and state.action_slot is not None:
            try:
                strip.action_slot = state.action_slot
            except (AttributeError, TypeError, RuntimeError, ReferenceError) as exc:
                self.problems.append(f"strip slot restore failed: {exc}")
        for field, value in state.values.items():
            try:
                setattr(strip, field, value)
            except (AttributeError, TypeError, RuntimeError, ReferenceError) as exc:
                self.problems.append(f"strip {field} restore failed: {exc}")

    def _restore_internal(self):
        snapshot = self._snapshot
        if snapshot is None:
            return
        arm = self.armature
        scene = self.scene

        self._remove_temp_tracks()

        # Restore animation_data and all its NLA state.
        ad = arm.animation_data
        anim_state = snapshot.animation
        if anim_state.had_data:
            if ad is None:
                ad = arm.animation_data_create()
            if ad is None:
                raise PreviewError("Could not recreate the armature's animation data")
            try:
                if getattr(ad, "use_tweak_mode", False):
                    ad.use_tweak_mode = False
            except (RuntimeError, AttributeError):
                pass
            # Restore user tracks/strips from the snapshot references.
            for track_state in anim_state.tracks:
                track = track_state.track
                try:
                    # Make sure the track is still in this animation data.
                    if not any(t == track for t in ad.nla_tracks):
                        continue
                except (RuntimeError, ReferenceError):
                    continue
                for strip_state in track_state.strips:
                    self._restore_strip(strip_state)
                for field, value in track_state.values.items():
                    if field == "is_solo":
                        continue
                    try:
                        setattr(track, field, value)
                    except (AttributeError, TypeError, RuntimeError, ReferenceError) as exc:
                        self.problems.append(f"track {field} restore failed: {exc}")
            # Blender clears solo flags across tracks when another track's
            # is_solo is changed, so restore false first and true last.
            for solo_value in (False, True):
                for track_state in anim_state.tracks:
                    if bool(track_state.values.get("is_solo", False)) != solo_value:
                        continue
                    try:
                        track_state.track.is_solo = solo_value
                    except (AttributeError, TypeError, RuntimeError, ReferenceError) as exc:
                        self.problems.append(f"track is_solo restore failed: {exc}")
            # Restore action/slot and evaluation flags.
            try:
                ad.action = anim_state.action
            except (RuntimeError, AttributeError, ReferenceError) as exc:
                self.problems.append(f"action restore failed: {exc}")
            if anim_state.action is not None and anim_state.action_slot is not None:
                try:
                    ad.action_slot = anim_state.action_slot
                except (RuntimeError, AttributeError, ReferenceError) as exc:
                    self.problems.append(f"action slot restore failed: {exc}")
            for field, value in anim_state.values.items():
                if field == "use_tweak_mode":
                    continue
                try:
                    setattr(ad, field, value)
                except (AttributeError, TypeError, RuntimeError, ReferenceError) as exc:
                    self.problems.append(f"animation {field} restore failed: {exc}")
            if anim_state.active_track is not None:
                try:
                    ad.nla_tracks.active = anim_state.active_track
                except (AttributeError, TypeError, RuntimeError, ReferenceError):
                    pass
            # Restore NLA Tweak Mode last, with its original active track.
            if anim_state.values.get("use_tweak_mode"):
                try:
                    ad.use_tweak_mode = True
                except (AttributeError, TypeError, RuntimeError, ReferenceError) as exc:
                    self.problems.append(f"NLA Tweak Mode restore unavailable: {exc}")
            else:
                try:
                    ad.use_tweak_mode = False
                except (AttributeError, RuntimeError):
                    pass
        else:
            if ad is not None:
                try:
                    arm.animation_data_clear()
                except (AttributeError, RuntimeError):
                    pass

        # Restore armature pose position and object transform/parenting.
        try:
            arm.data.pose_position = snapshot.object.pose_position
        except (AttributeError, RuntimeError):
            pass
        obj_state = snapshot.object
        try:
            arm.parent = obj_state.parent
            arm.parent_type = obj_state.parent_type
            if obj_state.parent_type == "BONE":
                arm.parent_bone = obj_state.parent_bone
            arm.matrix_parent_inverse = obj_state.matrix_parent_inverse.copy()
            arm.matrix_basis = obj_state.matrix_basis.copy()
            arm.rotation_mode = obj_state.rotation_mode
            arm.location = obj_state.location
            arm.rotation_euler = obj_state.rotation_euler
            arm.rotation_quaternion = obj_state.rotation_quaternion
            arm.rotation_axis_angle = obj_state.rotation_axis_angle
            arm.scale = obj_state.scale
        except (AttributeError, RuntimeError, ReferenceError, TypeError) as exc:
            self.problems.append(f"object transform restore failed: {exc}")
        if obj_state.seated_action_present:
            try:
                arm["cd_seated_action"] = obj_state.seated_action
            except (TypeError, RuntimeError):
                pass
        else:
            try:
                if "cd_seated_action" in arm:
                    del arm["cd_seated_action"]
            except (TypeError, RuntimeError):
                pass

        # Restore scene presentation/range/FPS through the shared scene
        # coordinator, then the exact pose. When other preview sessions on
        # the same scene remain open, keep their newest scene presentation
        # instead of returning to the baseline while they are still active.
        coord = getattr(self, "_scene_coord", None)
        self._scene_presentation = None
        if coord is not None:
            if self in coord.order:
                coord.order.remove(self)
            try:
                _apply_scene_presentation(self, coord)
            except (AttributeError, RuntimeError, TypeError) as exc:
                self.problems.append(f"scene restore failed: {exc}")
        else:
            try:
                _scene_state_write(snapshot.scene, True)
            except (AttributeError, RuntimeError, TypeError) as exc:
                self.problems.append(f"scene restore failed: {exc}")
        try:
            arm.data.pose_position = snapshot.object.pose_position
        except (AttributeError, RuntimeError):
            pass
        for name, state in snapshot.pose.items():
            pb = arm.pose.bones.get(name) if hasattr(arm.pose.bones, "get") else None
            if pb is None:
                try:
                    pb = arm.pose.bones[name]
                except (KeyError, TypeError):
                    continue
            try:
                pb.rotation_mode = state.rotation_mode
                pb.rotation_quaternion = state.rotation_quaternion
                pb.rotation_euler = state.rotation_euler
                pb.rotation_axis_angle = state.rotation_axis_angle
                pb.location = state.location
                pb.scale = state.scale
            except (AttributeError, TypeError, RuntimeError) as exc:
                self.problems.append(f"pose bone {name} restore failed: {exc}")
        view_layer = getattr(self.context, "view_layer", None)
        if view_layer is not None:
            try:
                view_layer.update()
            except (RuntimeError, ReferenceError):
                pass
        # Blender's depsgraph evaluation on update must not undo an exact
        # manually posed restoration; reapply the saved pose values last.
        for name, state in snapshot.pose.items():
            pb = arm.pose.bones.get(name) if hasattr(arm.pose.bones, "get") else None
            if pb is None:
                continue
            try:
                pb.rotation_quaternion = state.rotation_quaternion
                pb.rotation_euler = state.rotation_euler
                pb.rotation_axis_angle = state.rotation_axis_angle
                pb.location = state.location
                pb.scale = state.scale
            except (AttributeError, TypeError, RuntimeError):
                pass
        self._dirty = False


# ---------------------------------------------------------------------------
# Convenience API and UI operators
# ---------------------------------------------------------------------------

def preview_isolated(context, armature, action, **kwargs):
    return PreviewSession(context, armature).isolated(action, **kwargs)


def preview_overlay(context, armature, base_action, overlay_action, **kwargs):
    return PreviewSession(context, armature).overlay_preview(base_action, overlay_action, **kwargs)


def preview_nla(context, armature):
    return PreviewSession(context, armature).nla_composition()


def end_preview(armature=None):
    session = active_session(armature)
    return session.restore() if session is not None else None


def _action_names(self, context, edit_text):
    return sorted(a.name for a in bpy.data.actions if edit_text.lower() in a.name.lower())


class CDANIM_OT_preview_isolated(bpy.types.Operator):
    """Preview the active action alone, restoring the previous state with End Preview"""
    bl_idname = "cd_animator.preview_isolated"
    bl_label = "Preview active action (isolated)"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        obj = context.object
        ad = obj.animation_data if obj else None
        if ad is None or ad.action is None:
            cls.poll_message_set("Select an armature with an active action")
            return False
        return True

    def execute(self, context):
        arm = context.object
        action = arm.animation_data.action
        try:
            PreviewSession(context, arm).isolated(action)
        except PreviewError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Previewing {action.name} in isolation")
        return {"FINISHED"}


class CDANIM_OT_preview_overlay(bpy.types.Operator):
    """Preview an overlay action over a base action with explicit blend mode and influence"""
    bl_idname = "cd_animator.preview_overlay"
    bl_label = "Preview overlay"
    bl_options = {"REGISTER"}

    action: bpy.props.StringProperty(name="Overlay action", search=_action_names)
    base_action: bpy.props.StringProperty(name="Base action (empty: active)", search=_action_names)
    composition: bpy.props.EnumProperty(name="Composition", default="REPLACE", items=[
        ("REPLACE", "Replace", "Blender Replace"),
        ("COMBINE", "Combine", "Blender Combine"),
        ("ADD", "Add", "Blender Add"),
        ("SUBTRACT", "Subtract", "Blender Subtract"),
        ("MULTIPLY", "Multiply", "Blender Multiply"),
    ])
    influence: bpy.props.FloatProperty(name="Influence", min=0.0, max=1.0, default=1.0)
    phase_offset: bpy.props.FloatProperty(
        name="Phase offset (frames)", default=0.0,
        description="Shift the base strip against the overlay; positive advances the overlay relative to the base")
    frame_end: bpy.props.IntProperty(name="End frame", min=0, default=-1)

    @classmethod
    def poll(cls, context):
        obj = context.object
        if obj is None or obj.type != "ARMATURE":
            cls.poll_message_set("Select an armature")
            return False
        return True

    def invoke(self, context, event):
        if not self.action:
            ad = context.object.animation_data
            if ad is not None and ad.action is not None:
                self.base_action = self.base_action or ad.action.name
        return context.window_manager.invoke_props_dialog(self, width=420)

    def execute(self, context):
        arm = context.object
        ad = arm.animation_data
        base = self.base_action.strip() or (ad.action.name if ad and ad.action else "")
        overlay = self.action.strip()
        if not overlay:
            self.report({"ERROR"}, "Name an overlay action")
            return {"CANCELLED"}
        try:
            session = PreviewSession(context, arm)
            session.overlay_preview(base, overlay, composition=self.composition,
                                    influence=self.influence, phase_offset=self.phase_offset,
                                    frame_end=self.frame_end if self.frame_end >= 0 else None)
        except PreviewError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Previewing overlay {overlay} over {base}")
        return {"FINISHED"}


class CDANIM_OT_preview_nla(bpy.types.Operator):
    """Preview the normal NLA stack without resetting pose or changing user NLA settings"""
    bl_idname = "cd_animator.preview_nla"
    bl_label = "Preview NLA composition"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        obj = context.object
        if obj is None or obj.type != "ARMATURE":
            cls.poll_message_set("Select an armature")
            return False
        return True

    def execute(self, context):
        try:
            PreviewSession(context, context.object).nla_composition()
        except PreviewError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Previewing the NLA stack")
        return {"FINISHED"}


class CDANIM_OT_preview_end(bpy.types.Operator):
    """End the current preview and restore the previous pose, action and NLA state"""
    bl_idname = "cd_animator.preview_end"
    bl_label = "End preview"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return active_session(context.object) is not None

    def execute(self, context):
        session = active_session(context.object)
        if session is None:
            return {"CANCELLED"}
        problems = session.restore()
        if problems:
            self.report({"WARNING"}, "; ".join(problems[:3]))
        self.report({"INFO"}, "Preview ended and previous state restored")
        return {"FINISHED"}


CLASSES = (CDANIM_OT_preview_isolated, CDANIM_OT_preview_overlay,
           CDANIM_OT_preview_nla, CDANIM_OT_preview_end)
