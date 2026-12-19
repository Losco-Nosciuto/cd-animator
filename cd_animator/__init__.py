"""CD Animator: Crimson Desert skeletons and animations in Blender."""

import os
import types
import re

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy.app.handlers import persistent
from bpy.types import AddonPreferences, Operator, OperatorFileListElement, UIList
from bpy_extras.io_utils import ExportHelper, ImportHelper
from mathutils import Matrix

from . import (actioncharts, analysis, anim, chains, clip, clipdata, cloth, convert, creature_browser, creatures, export,
               ik, ingame, inspector, mesh, meta, mocap, motion, packs, preview, retarget, skeleton, sounds, sway, voice)
from .formats import material, pac, paa_codec
from .formats import sockets as sockets_format

bl_info = {
    "name": "CD Animator",
    "author": "Seth",
    "version": (0, 46, 0),
    "blender": (4, 4, 0),
    "location": "File > Import",
    "description": "Import Crimson Desert skeletons, meshes and animation clips, and export clips with their LOD and metadata",
    "category": "Import-Export",
}


class CDANIM_OT_import_pab(Operator, ImportHelper):
    """Import a Crimson Desert skeleton (.pab) as an armature"""
    bl_idname = "cd_animator.import_pab"
    bl_label = "Import Crimson Desert skeleton"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".pab"
    filter_glob: StringProperty(default="*.pab", options={"HIDDEN"})

    def execute(self, context):
        if context.object and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            obj, odd_scale = skeleton.build_armature(context, self.filepath)
        except (ValueError, OSError) as exc:
            self.report({"ERROR"}, f"Could not read {os.path.basename(self.filepath)}: {exc}")
            return {"CANCELLED"}
        if odd_scale:
            self.report({"WARNING"}, f"{len(odd_scale)} bones with children have a bind scale. Their children sit where the game puts them, "
                                     "but keys that move those children are not scaled by it")
        self.report({"INFO"}, f"Imported {obj['cd_bone_count']} bones")
        return {"FINISHED"}


class CDANIM_OT_import_paa(Operator, ImportHelper):
    """Import Crimson Desert animation clips (.paa) onto the selected armature"""
    bl_idname = "cd_animator.import_paa"
    bl_label = "Import Crimson Desert animation"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".paa"
    filter_glob: StringProperty(default="*.paa", options={"HIDDEN"})
    files: CollectionProperty(type=OperatorFileListElement, options={"HIDDEN", "SKIP_SAVE"})
    directory: StringProperty(subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        if not skeleton.is_cd_armature(context.object):
            cls.poll_message_set("Select an armature made by the .pab importer first")
            return False
        return True

    def execute(self, context):
        obj = context.object
        if obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        paths = [os.path.join(self.directory, f.name) for f in self.files if f.name] or [self.filepath]
        done = 0
        for path in paths:
            try:
                action, unknown = anim.import_clip(context, obj, path)
            except (ValueError, OSError) as exc:
                self.report({"ERROR"}, f"Could not read {os.path.basename(path)}: {exc}")
                continue
            done += 1
            if unknown:
                self.report({"WARNING"}, f"{action.name}: {len(unknown)} animated bones are not in this skeleton and were skipped")
        if not done:
            return {"CANCELLED"}
        self.report({"INFO"}, f"Imported {done} clip{'s' if done != 1 else ''}")
        return {"FINISHED"}


def _clip_choices(self, context):
    obj = context.object if context else None
    out = []
    body = obj.animation_data.action if obj and obj.animation_data else None
    if body is not None and "cd_source" in body:
        out.append(("ACTION", body.name, "The armature's active action"))
    face = anim.face_action(obj) if obj else None
    if face is not None:
        out.append(("FACE", face.name, "The facial clip on the armature's face layer"))
    return out or [("ACTION", "Active action", "The armature's active action")]


class CDANIM_OT_export_paa(Operator, ExportHelper):
    """Write the active armature's current action, or the facial clip on its face, as a Crimson Desert clip (.paa)"""
    bl_idname = "cd_animator.export_paa"
    bl_label = "Export Crimson Desert animation"

    filename_ext = ".paa"
    filter_glob: StringProperty(default="*.paa", options={"HIDDEN"})
    companions: BoolProperty(
        name="LOD and metadata",
        description="Also write <name>_lod.paa and <name>.paa_metabin, which the game loads with every clip",
        default=True)
    bake: BoolProperty(
        name="Bake constraints and IK",
        description="Write bones moved by constraints, IK, drivers or Euler rotation as Blender shows them, "
        "sampled every frame. Off writes only their quaternion and location keys",
        default=True)
    clip: EnumProperty(name="Clip", items=_clip_choices,
                       description="Which clip to write when the armature plays a facial clip over its action")

    @classmethod
    def poll(cls, context):
        obj = context.object
        if not skeleton.is_cd_armature(obj) or not (cls._action(obj, "ACTION") or cls._action(obj, "FACE")):
            cls.poll_message_set("Select an armature whose action was imported from a .paa clip")
            return False
        return True

    @staticmethod
    def _action(obj, which):
        if which == "FACE":
            return anim.face_action(obj)
        action = obj.animation_data.action if obj.animation_data else None
        return action if action is not None and "cd_source" in action else None

    def invoke(self, context, event):
        if not self.filepath:
            obj = context.object
            action = self._action(obj, "ACTION") or self._action(obj, "FACE")
            self.filepath = action.name + self.filename_ext
        return super().invoke(context, event)

    def execute(self, context):
        obj = context.object
        if obj.mode == "EDIT":
            bpy.ops.object.mode_set(mode="POSE")
        action = self._action(obj, self.clip) or self._action(obj, "ACTION") or self._action(obj, "FACE")
        # The file name follows the clip picked when it is still the other
        # clip's name.
        other = self._action(obj, "FACE" if self.clip == "ACTION" else "ACTION")
        folder, base = os.path.split(self.filepath)
        if other is not None and other is not action and base == other.name + self.filename_ext:
            self.filepath = os.path.join(folder, action.name + self.filename_ext)
        try:
            if self.companions:
                written, problems = export.export_with_companions(obj, action, self.filepath, self.bake)
            else:
                _data, problems = export.export_clip(obj, action, self.filepath, self.bake)
                written = [self.filepath]
        except (export.ExportError, ValueError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        for p in problems:
            self.report({"WARNING"}, p)
        self.report({"INFO"}, "Wrote " + ", ".join(os.path.basename(p) for p in written))
        return {"FINISHED"}


def _cd_armatures(context):
    return [o for o in context.selected_objects if skeleton.is_cd_armature(o)]


class CDANIM_OT_new_clip(Operator, ImportHelper):
    """Start a new clip from a shipped one: its bone layout, header and metadata, under a new name and length"""
    bl_idname = "cd_animator.new_clip"
    bl_label = "New Crimson Desert clip"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".paa"
    filter_glob: StringProperty(default="*.paa", options={"HIDDEN"})
    clip_name: StringProperty(
        name="Name", description="The new clip's name, which is also its file name on export. "
        "Empty gives the template's name with _new")
    frames: IntProperty(
        name="Length", min=0, soft_max=3000, default=0,
        description="Frames at 30 fps. 0 keeps the template's length")
    start: EnumProperty(
        name="Start from", default="MOTION",
        items=[("MOTION", "Template's motion", "Keep every key of the template clip"),
               ("HOLD", "Template's first frame", "Every bone holds the template's first frame for the whole clip")])
    stretch_events: BoolProperty(
        name="Stretch events", default=True,
        description="Scale the template's events and phases to the new length")

    @classmethod
    def poll(cls, context):
        if not skeleton.is_cd_armature(context.object):
            cls.poll_message_set("Select an armature made by the .pab importer first")
            return False
        return True

    def execute(self, context):
        return _start_clip(self, context, self.filepath)


def _start_clip(op, context, template):
    obj = context.object
    if obj.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    stem = os.path.splitext(os.path.basename(template))[0]
    name = op.clip_name.strip() or stem + "_new"
    try:
        frames = op.frames
        if not frames:
            with open(template, "rb") as f:
                frames = round(paa_codec.decode_file(f.read())[1].lead.duration * anim.FPS)
        action = clip.new_clip(context, obj, template, name, frames, op.start == "HOLD", op.stretch_events)
    except (ValueError, OSError) as exc:
        op.report({"ERROR"}, f"Could not start a clip from {os.path.basename(template)}: {exc}")
        return {"CANCELLED"}
    op.report({"INFO"}, f"{action.name}: {frames} frames from {stem}")
    return {"FINISHED"}


def _clip_pool(op, context):
    """The clips an operator's Clip field searches: those of the character's
    skeleton in Import character, else of the selected armature's, and every
    clip when the skeleton has none of its own."""
    idx = packs.index(context)
    if hasattr(op, "character"):
        skel = _character_skeleton(context, op.character)
    else:
        obj = context.object
        skel = obj.get("cd_game_path") if skeleton.is_cd_armature(obj) else None
    return packs.clips_for(idx, skel) if skel else idx.clips


class CDANIM_PG_clip(bpy.types.PropertyGroup):
    """One clip in a Clip field's list, its path under character/motion/ as its name."""


class CDANIM_UL_clips(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        folder, _, leaf = item.name.rpartition("/")
        row = layout.row()
        row.label(text=leaf)
        sub = row.row()
        sub.alignment = "RIGHT"
        sub.active = False
        sub.label(text=folder)


_picking = False   # True while a picked row writes its name into the Clip field


def _list_clips(self, context):
    """Fill the dialog's list with the clips closest to its Clip text, best
    first, at each letter typed. Blender's own search box would re-sort them
    shortest first, so the dialog draws its own list."""
    if _picking:
        return
    text = self.clip.strip().replace("\\", "/")
    if text.lower().startswith(packs.MOTION):   # a path pasted from CDAnimator.log
        text = text[len(packs.MOTION):]
    if text.lower().endswith(".paa"):
        text = text[:-len(".paa")]
    try:
        names = packs.search(_clip_pool(self, context), text)
    except (packs.PackError, OSError):
        names = []
    self.clips.clear()
    for n in names:
        self.clips.add().name = n
    self.picked = -1


def _pick_clip(self, context):
    global _picking
    if 0 <= self.picked < len(self.clips):
        _picking = True
        try:
            self.clip = self.clips[self.picked].name
        finally:
            _picking = False


def _draw_clip_field(op, layout, context):
    if context.region and context.region.type == "HUD":
        # The redo panel runs the operator again at every change, and the
        # field changes at every letter typed, so there it only shows.
        # The panel draws the operator itself, whose own properties hold the
        # field's name; a dialog's draw and the checks pass the properties.
        props = getattr(op, "properties", op)
        layout.label(text=f"{props.bl_rna.properties['clip'].name}: {op.clip}")
        return
    layout.prop(op, "clip")
    layout.template_list("CDANIM_UL_clips", "", op, "clips", op, "picked", rows=8)


def _clip_field(name):
    """A Clip field typed into, with the list of the closest clips under it
    in `clips` and the row picked from it in `picked`."""
    return StringProperty(name=name, options={"TEXTEDIT_UPDATE"}, update=_list_clips, description=_GAME_CLIP)


_CLIP_LIST = dict(type=CDANIM_PG_clip, options={"HIDDEN", "SKIP_SAVE"})
_CLIP_PICKED = dict(default=-1, min=-1, update=_pick_clip, options={"HIDDEN", "SKIP_SAVE"})


def _skeleton_names(self, context, edit_text):
    try:
        return packs.search(packs.index(context).skeletons, edit_text)
    except (packs.PackError, OSError):
        return []


def _open_index(op, context):
    """Read the game's index before a search field needs it; False after
    reporting why it could not be read."""
    if not packs.loaded():
        context.window.cursor_set("WAIT")
    try:
        packs.index(context)
    except (packs.PackError, OSError, ValueError) as exc:
        op.report({"ERROR"}, str(exc))
        return False
    finally:
        context.window.cursor_set("DEFAULT")
    return True


_GAME_CLIP = ("A clip in the game. Type words of its name, such as broom idle, and pick from the list "
              "below, which puts the closest first, or paste a path from CDAnimator.log")


class CDANIM_OT_game_skeleton(Operator):
    """Import a skeleton straight from the game's packs"""
    bl_idname = "cd_animator.game_skeleton"
    bl_label = "Import skeleton from the game"
    bl_options = {"REGISTER", "UNDO"}

    skeleton: StringProperty(
        name="Skeleton", search=_skeleton_names, search_options={"SUGGESTION"},
        description="A skeleton in the game, such as phm_01 for Kliff or cd_r0032_00_broom. Type words to search")

    def invoke(self, context, event):
        if not _open_index(self, context):
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=560)

    def execute(self, context):
        if context.object and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            idx = packs.index(context)
            name = packs.resolve(idx.skeletons, self.skeleton, "skeleton", ext=".pab")
            path = packs.fetch_skeleton(idx, name)
            obj, odd_scale = skeleton.build_armature(context, path)
        except (packs.PackError, ValueError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        obj["cd_game_path"] = name
        if odd_scale:
            self.report({"WARNING"}, f"{len(odd_scale)} bones with children have a bind scale. Their children sit where the game puts them, "
                                     "but keys that move those children are not scaled by it")
        self.report({"INFO"}, f"Imported {obj['cd_bone_count']} bones from {name}")
        return {"FINISHED"}


class CDANIM_OT_game_clip(Operator):
    """Import an animation clip straight from the game's packs onto the selected armature"""
    bl_idname = "cd_animator.game_clip"
    bl_label = "Import animation from the game"
    bl_options = {"REGISTER", "UNDO"}

    clip: _clip_field("Clip")
    clips: CollectionProperty(**_CLIP_LIST)
    picked: IntProperty(**_CLIP_PICKED)
    voice: BoolProperty(name="Voice", default=True,
                        description="For a lip sync clip from 99_autofacial, play its voice line from frame 0")

    @classmethod
    def poll(cls, context):
        if not skeleton.is_cd_armature(context.object):
            cls.poll_message_set("Select an armature made by the .pab importer first")
            return False
        return True

    def invoke(self, context, event):
        if not _open_index(self, context):
            return {"CANCELLED"}
        _list_clips(self, context)
        return context.window_manager.invoke_props_dialog(self, width=560)

    def draw(self, context):
        self.layout.use_property_split = True
        _draw_clip_field(self, self.layout, context)
        self.layout.prop(self, "voice")

    def execute(self, context):
        obj = context.object
        if obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            idx = packs.index(context)
            name = packs.resolve(idx.clips, self.clip, "clip", prefix=packs.MOTION, ext=".paa")
            path = packs.fetch_clip(idx, name)
            action, unknown = anim.import_clip(context, obj, path)
        except (packs.PackError, ValueError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if unknown:
            self.report({"WARNING"}, f"{action.name}: {len(unknown)} animated bones are not in this skeleton and were skipped")
        if anim.face_action(obj) is action:
            self.report({"INFO"}, f"Imported {action.name} on the face, over {obj.animation_data.action.name}")
        else:
            self.report({"INFO"}, f"Imported {action.name}")
        if self.voice:
            strip, note = voice.add_for_clip(context, idx, obj, name)
            if note:
                self.report({"INFO"} if strip else {"WARNING"}, note)
        return {"FINISHED"}


def _mesh_names(self, context, edit_text):
    try:
        return packs.search(packs.index(context).meshes, edit_text)
    except (packs.PackError, OSError):
        return []


def _game_materials(op, context, name, game_path, variant):
    """(materials, texture loader, variant count, note) for a mesh, from its
    material file in the packs; no materials when textures are off or the
    file is not found."""
    if not op.textures:
        return None, None, 0, ""
    try:
        idx = packs.index(context)
        game_path = game_path or packs.find_mesh(idx, name)
        data = packs.material_file(idx, game_path) if game_path else None
        if data is None:
            return None, None, 0, "no material file found in the game, so no textures"
        mats, variants = material.read_materials(data, variant)
    except (packs.PackError, ValueError, OSError, SyntaxError) as exc:
        return None, None, 0, f"its material file could not be read ({exc}), so no textures"

    images = {}
    failed = set()

    def load(path, color):
        key = (path, color)
        if key not in images:
            img = None
            try:
                local = packs.fetch_texture(idx, path)
                if local:
                    img = bpy.data.images.load(local, check_existing=True)
                    img.colorspace_settings.name = "sRGB" if color else "Non-Color"
            except (ValueError, OSError, RuntimeError):
                img = None
            if img is None:
                failed.add(path)
            images[key] = img
        return images[key]

    load.failed = failed
    return mats, load, variants, ""


def _socket_matrix(arm, socket):
    """Armature-space Blender matrix of a character socket at rest."""
    local = convert.matrix_in(socket.rotation, socket.translation)
    bone = arm.data.bones.get(socket.parent) if socket.parent else None
    if bone is None:
        return local
    # A Blender bone is the game bone turned by its axis correction (convert.py).
    axis = convert.AXIS_CORRECTION[bone.get("cd_axis", "+Y")].to_matrix().to_4x4()
    return bone.matrix_local @ axis.inverted() @ local


def _child_matrix(m, socket):
    """Blender matrix of a weapon's own socket in the weapon mesh's space."""
    local = convert.matrix_in(socket.rotation, socket.translation)
    bone = next((b for b in m.bones if b.name == socket.parent), None) if socket.parent else None
    if bone is None:
        return local
    w = bone.world
    game = Matrix((w[0:4], w[4:8], w[8:12], w[12:16]))
    return convert.SWAP @ game @ convert.SWAP @ local


def _part_rule(context, arm, component):
    """The socket rule for prefab component `component` on armature `arm`,
    or None."""
    skel = arm.get("cd_game_path")
    if not (skel and component):
        return None
    playable = str(arm.get("cd_character", "")).startswith("1_pc/")
    return packs.part_rules(packs.index(context), skel, playable, arm.get("cd_description")).get(component)


def _socket_layout(context, arm, m, name, component, socket_file, drawn, socket, follow=None):
    """(bone map, placement, where) to put mesh `m` rigidly at a socket of
    armature `arm`: the socket `socket` names, or else the one the part
    rules give component `component`, drawn or put away. The mesh's own
    socket named by the same rule, from `socket_file`, lands on it. A part
    with no rule takes `follow`, (bone, placement, where) of another part
    of its prefab, as the arrows in a quiver do."""
    idx = packs.index(context)
    skel = arm.get("cd_game_path")
    if not skel:
        raise packs.PackError(f"{name} has bones of its own and goes to a socket, which needs a skeleton "
                              "imported from the game")
    where, child_name = sockets_format.placement(_part_rule(context, arm, component), drawn)
    if not (where or socket) and follow:
        bone, placement, where = follow
        return {h: bone for h in m.palette}, placement, where
    own = packs.sockets(idx, socket_file) if socket_file else {}
    if socket:
        where = socket
        if child_name is None and "Basic_ChildSocket" in own:
            child_name = "Basic_ChildSocket"
    if not where:
        raise packs.PackError(f"{name}: no socket rule for {component or 'its part'}; pick a socket")
    target = packs.sockets(idx, skel).get(where)
    if target is None:
        raise packs.PackError(f"{name}: {skel.rsplit('/', 1)[-1]} has no socket {where}")
    if target.parent and target.parent not in arm.data.bones:
        raise packs.PackError(f"{name}: socket {where} hangs from {target.parent}, which {arm.name} lacks")
    child = own.get(child_name) if child_name else None
    placement = _socket_matrix(arm, target)
    if child is not None:
        placement = placement @ _child_matrix(m, child).inverted()
    bone = target.parent or arm.data.bones[0].name
    return {h: bone for h in m.palette}, placement, where + (f" by its {child_name}" if child else "")


def _place_mesh(op, context, arm, data, name, game_path=None, variant=0,
                component=None, socket_file=None, drawn=True, socket=None, follow=None):
    """Read mesh bytes `data` and put the mesh on armature `arm`. A mesh
    with bones of its own follows the armature's bones of the same names;
    one whose root the armature lacks, such as a weapon, goes rigidly to a
    socket (_socket_layout), as does any mesh when `socket` names one.
    `follow` is for _socket_layout. The object keeps its socket in
    cd_socket and cd_socket_bone, and its placement in cd_placement.
    Returns (object, vertex count, part count, [(level, message)]); raises
    ValueError, mesh.MeshError, packs.PackError or OSError."""
    try:
        m = pac.read_pac(data, op.level, mesh.known_hashes(arm))
    except ValueError as exc:
        if "palette" not in str(exc):
            raise
        # The palette may name bones this skeleton lacks; try every bone in the game.
        m = pac.read_pac(data, op.level, mesh.known_hashes(arm, packs.index(context).bone_hashes()))
    notes = []
    remap = placement = None
    where = None
    if m.bones or socket:
        remap = mesh.own_bone_map(arm, m) if m.bones and not socket else None
        if remap is None:
            remap, placement, where = _socket_layout(context, arm, m, name, component, socket_file, drawn, socket,
                                                     follow)
            notes.append(("INFO", f"{name} at {where}"))
    if m.bones and remap is not None:
        # Bones of the mesh's own that the armature lacks, chains among them.
        remap = dict(remap)
        chains.add_bones(context, arm, m, name, remap, placement)
    mats, load, variants, note = _game_materials(op, context, name, game_path, variant)
    obj, missing = mesh.build_mesh(context, arm, m, name, mats, load, remap, placement)
    if where:
        obj["cd_socket"] = where
        obj["cd_socket_bone"] = next(iter(remap.values()), "")
        obj["cd_placement"] = [x for row in placement for x in row]
    if component:
        obj["cd_component"] = component
    if getattr(op, "sway", True) and sway.add(context, arm, obj, m, name):
        notes.append(("INFO", f"{name}: sways with {obj['cd_sway']} spring bones"))
    if getattr(op, "cloth", True):
        swinging = {h for h, n in (remap or {}).items() if arm.data.bones.get(n) and arm.data.bones[n].get("cd_chain")}
        made = cloth.setup(context, arm, obj, m, swinging)
        if made is not None:
            notes.append(("INFO", f"{name}: {sum(1 for p in made.data.vertices)} vertices of cloth"))
    if note:
        notes.append(("WARNING", f"{name}: {note}"))
    if load is not None and load.failed:
        notes.append(("WARNING", f"{name}: {len(load.failed)} textures are not in the packs or could not be read, "
                                 f"such as {sorted(load.failed)[0]}"))
    if variants > 1:
        obj["cd_variant"] = min(variant, variants - 1)
        notes.append(("INFO", f"{name} has {variants} colour variants; this is variant {obj['cd_variant']}"))
    if missing:
        notes.append(("WARNING", f"{name}: {len(missing)} of its {len(m.palette)} bones are not in {arm.name}; "
                                 "vertices weighted to them follow their other bones only"))
    return obj, sum(len(sb.positions) for sb in m.submeshes), len(m.submeshes), notes


def _import_mesh(op, context, data, name, game_path=None):
    """Read mesh bytes `data` and put the mesh on the selected armature."""
    arm = context.object
    if arm.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    try:
        _obj, count, parts, notes = _place_mesh(op, context, arm, data, name, game_path, op.variant)
    except (ValueError, mesh.MeshError, packs.PackError, OSError) as exc:
        op.report({"ERROR"}, f"Could not import {name}: {exc}")
        return {"CANCELLED"}
    for level, text in notes:
        op.report({level}, text)
    op.report({"INFO"}, f"Imported {name}: {count} vertices in {parts} parts on {arm.name}")
    return {"FINISHED"}


def _character_names(self, context, edit_text):
    try:
        return packs.search(packs.index(context).appearances, edit_text)
    except (packs.PackError, OSError):
        return []


KLIFF = "1_pc/1_phm/cd_phm_macduff/cd_phm_macduff_00000"
_character_skeletons = {}


def _character_skeleton(context, text):
    """The skeleton game path of the character `text` names, or None."""
    key = text.strip().lower()
    if key not in _character_skeletons:
        try:
            idx = packs.index(context)
            name = packs.resolve(idx.appearances, key, "character", prefix=packs.APPEARANCE, ext=".app_xml")
            _character_skeletons[key] = packs.character(idx, name).skeleton
        except (packs.PackError, ValueError, OSError, SyntaxError):
            _character_skeletons[key] = None
    return _character_skeletons[key]


_face_clips = {}


def facial_clips(idx, skeleton):
    """The facial clips among a skeleton's clips: those in a 99_ folder
    with facial in its name, such as 99_facial/99_emotion and
    99_autofacial/english(us) for Kliff."""
    clips = packs.clips_for(idx, skeleton)
    key = (id(idx), id(clips))
    if key not in _face_clips:
        _face_clips[key] = [c for c in clips if any(p.startswith("99_") and "facial" in p for p in c.split("/")[:-1])]
    return _face_clips[key]


def _draw_character_skeleton(layout, context, text):
    """A row under the Character field naming the skeleton its body resolves
    to, and so the folder the Clip list comes from. A mod that gives Kliff
    another body shows here as phw_01, with a list of the women's clips."""
    skel = _character_skeleton(context, text)
    split = layout.row().split(factor=0.4)
    name = split.column()
    name.alignment = "RIGHT"
    name.label(text="Skeleton")
    if skel:
        folder, _, leaf = skel[len(packs.MODEL):].rpartition("/")
        split.label(text=f"{leaf}, clips from {folder}", icon="ARMATURE_DATA")
    else:
        split.label(text="No skeleton found for this character", icon="ERROR")


def _character_face_names(self, context, edit_text):
    """Facial clips for the skeleton of the character in the same dialog."""
    try:
        idx = packs.index(context)
        skel = _character_skeleton(context, self.character)
        return packs.search(facial_clips(idx, skel) if skel else idx.clips, edit_text)
    except (packs.PackError, OSError):
        return []


def _build_character(op, context, idx, text, clip="", record=None, description=None):
    """Build character `text` (a name the character search accepts) with
    the options on `op` (level, textures, proportions, gear), and put clip `clip`
    on it when given. Returns (armature, meshes placed, [(level, message)]);
    raises packs.PackError, ValueError, OSError or SyntaxError when the
    character cannot be built at all."""
    name = packs.resolve(idx.appearances, text, "character", prefix=packs.APPEARANCE, ext=".app_xml")
    ch = packs.character(idx, name)
    gear = packs.gear(idx, name, row=record.row if record else None)
    items = _gear_parts(idx, gear) if gear and op.gear != "NONE" else []
    # A playable character's look is its gear. Anyone else keeps the
    # outfit of its appearance and gets only the weapons and props; their
    # records' armour is the wearable version, the one they drop.
    playable = name.startswith("1_pc/")
    worn = {c for _item, prefabs in items for _prefab, parts in prefabs for c, _p, _f in parts} if playable else set()
    varied = skeleton.variation_in(packs.variation(idx, ch.variations)) if op.proportions else None
    arm, _odd = skeleton.build_armature(context, packs.fetch_skeleton(idx, ch.skeleton), variation=varied)
    arm["cd_game_path"] = ch.skeleton
    arm["cd_character"] = name
    if record:
        arm["cd_record"] = record.name
        arm["cd_record_key"] = str(record.key)
        arm["cd_record_source"] = record.source
        if description:
            arm["cd_description"] = description.rsplit("/", 1)[-1].removesuffix(".xml")
    elif gear:
        arm["cd_record"] = gear.record
        if gear.description:
            arm["cd_description"] = gear.description
    if varied:
        arm["cd_variations"] = [p.rsplit("/", 1)[-1] for p in ch.variations]
        arm.scale = (ch.scale, ch.scale, ch.scale)
    arm.name = name.rsplit("/", 1)[-1]
    failed, notes, placed = [], [], 0
    for component, path in ch.parts:
        if component in worn:
            continue
        mesh_name = mesh.mesh_name(path)
        try:
            with open(packs.fetch_mesh(idx, path), "rb") as f:
                data = f.read()
            obj, _count, _parts, more = _place_mesh(op, context, arm, data, mesh_name, path,
                                                    component=component, socket_file=ch.socket_files.get(component))
        except (ValueError, mesh.MeshError, packs.PackError, OSError) as exc:
            failed.append(f"{mesh_name} ({exc})")
            continue
        obj["cd_component"] = component
        notes += [n for n in more if n[0] == "WARNING"]
        placed += 1
    if items:
        more, count = _place_gear(op, context, idx, arm, items, failed, armour=playable,
                                  have=set() if playable else {c for c, _p in ch.parts})
        notes += more
        placed += count
    pushed = _stack_gear(context, idx, arm)
    if pushed:
        notes.append(("INFO", f"{arm.name}: moved out over the clothes: {pushed}"))
    cloth.collide_body(arm)
    if ch.missing:
        notes.append(("WARNING", f"{arm.name}: prefabs not in the game: {', '.join(ch.missing)}"))
    if failed:
        notes.append(("WARNING", f"{arm.name}: {len(failed)} meshes could not be read: {'; '.join(failed[:3])}"))
    if ch.skipped:
        notes.append(("INFO", f"{arm.name}: left out parts shown only in some states: {', '.join(ch.skipped)}"))
    if varied:
        notes.append(("INFO", f"{arm.name}: own proportions from {', '.join(arm['cd_variations'])}, "
                              f"{arm.get('cd_varied_bones', 0)} bones; scale {ch.scale:g}"))
    clips = [c.strip() for c in ([clip] if isinstance(clip, str) else clip) if c and c.strip()]
    if not clips:
        hung = _hang_chains(context, arm)
        if hung:
            notes.append(hung)
    imported_any = False
    for clip in clips:
        try:
            # A short name may end several clips' paths; the skeleton's own
            # clips are tried first, then every clip.
            try:
                clip_name = packs.resolve(packs.clips_for(idx, ch.skeleton), clip, "clip", prefix=packs.MOTION, ext=".paa")
            except packs.PackError:
                clip_name = packs.resolve(idx.clips, clip, "clip", prefix=packs.MOTION, ext=".paa")
            action, unknown = anim.import_clip(context, arm, packs.fetch_clip(idx, clip_name),
                                               layer=True, activate=False)
            if record is not None:
                try:
                    clipdata.attach_record_provenance({clip_name: action}, idx, creatures.catalog(idx), record)
                except (ValueError, OSError, KeyError, AttributeError):
                    pass
            # Apply Action/slot/face-layer state now, deferred chain/cloth
            # simulation until the final selection is known. Re-baking chains
            # for every clip made a multi-clip character import block Blender
            # for minutes on rigs with sway/chain bones.
            anim.activate_clip(context, arm, action, layer=True, simulate=False)
            imported_any = True
            on_face = anim.face_action(arm) is action
            notes.append(("INFO", f"{arm.name}: playing {action.name}{' on the face' if on_face else ''}"))
            if getattr(op, "voice", True):
                strip, note = voice.add_for_clip(context, idx, arm, clip_name)
                if note:
                    notes.append(("INFO" if strip else "WARNING", note))
            if unknown:
                notes.append(("WARNING", f"{arm.name}: {len(unknown)} bones {action.name} animates are not in "
                                         f"this skeleton; it may be a clip for another one"))
        except (packs.PackError, ValueError, OSError) as exc:
            notes.append(("WARNING", f"{arm.name}: clip not imported: {exc}"))
    if imported_any:
        ad = arm.animation_data
        active = ad.action if ad is not None else None
        if active is not None:
            try:
                # Establish chains/cloth once on the final active Action and
                # face layer, rather than once per imported clip.
                anim.activate_clip(context, arm, active, layer=False, simulate=True)
            except (packs.PackError, ValueError, OSError, RuntimeError) as exc:
                notes.append(("WARNING", f"{arm.name}: clip preview setup failed: {exc}"))
    notes.append(("INFO", f"Built {arm.name}: {placed} meshes on {ch.skeleton.rsplit('/', 1)[-1]}"))
    return arm, placed, notes


def _gear_parts(idx, gear):
    """[(item name, [(prefab, [(component, mesh path, socket file)])])] of
    `gear` (packs.Gear), leaving out empty models and parts shown only in
    some states."""
    from .formats import appearance
    out = []
    for item, prefabs in gear.items:
        found = []
        for prefab in prefabs:
            if prefab.startswith("cd_t9999_") or prefab not in idx.prefabs:
                continue
            parts = [(c, m, f) for c, m, f in packs.prefab(idx, prefab) if not appearance.hidden(c)]
            if parts:
                found.append((prefab, parts))
        if found:
            out.append((item, found))
    return out


def _hand(skeleton_sockets, socket):
    """"L" or "R" for a socket on a bone of one side, such as LForearm_Socket
    on Bip_Shield_L, so that a shield and a bow both count as the left
    hand; otherwise the socket's own name."""
    bone = skeleton_sockets[socket].parent if socket in skeleton_sockets else ""
    side = re.search(r"[_ ]([LR])$", bone)
    return side.group(1) if side else socket


def _place_gear(op, context, idx, arm, items, failed, armour=True, have=()):
    """Put gear `items` (_gear_parts) on `arm`: armour on the bones and
    each weapon at its socket. With op.gear "DRAWN" a weapon goes in hand
    when no earlier one holds that side, and is put away otherwise, as
    Kliff's bow is behind his sword and shield; a scabbard stays where it
    is put away. A part whose rule says Visible="Out", as most of a
    player's weapons do, shows only in use, and an item none of whose
    parts shows is left out. So is an item put away at a socket an earlier
    item holds, one with a part whose component is in `have`, as a guard's
    spear already in its appearance, and with `armour` False every item
    with no socket rule.
    Returns ([(level, message)], meshes placed); adds unreadable meshes to
    `failed`."""
    skeleton_sockets = packs.sockets(idx, arm["cd_game_path"])
    hands, taken, notes, placed, skipped, unseen = set(), set(), [], 0, [], []
    for item, prefabs in items:
        rules = {c: _part_rule(context, arm, c) for _prefab, parts in prefabs for c, _p, _f in parts}
        ruled = [r for r in rules.values() if r]
        if not (ruled or armour) or any(c in have for c in rules):
            continue
        out = next((r["OutSocketBone"] for r in ruled if r.get("OutSocketBone")), None)
        away = next((r["InSocketBone"] for r in ruled if r.get("InSocketBone")), None)
        hand = _hand(skeleton_sockets, out) if out else None
        drawn = op.gear == "DRAWN" and out is not None and hand not in hands
        shown = {c for c, r in rules.items() if drawn or not (r and r.get("Visible") == "Out")}
        if ruled and not any(rules[c] for c in shown):
            unseen.append(item)
            continue
        if not drawn and away in taken:
            skipped.append(f"{item} ({away})")
            continue
        if drawn:
            hands.add(hand)
        if away:
            taken.add(away)
        follow = None
        for prefab, parts in prefabs:
            for component, path, socket_file in parts:
                if component not in shown:
                    continue
                mesh_name = mesh.mesh_name(path)
                try:
                    with open(packs.fetch_mesh(idx, path), "rb") as f:
                        data = f.read()
                    obj, _count, _parts, more = _place_mesh(
                        op, context, arm, data, mesh_name, path, component=component, socket_file=socket_file,
                        drawn=drawn, follow=follow)
                except (ValueError, mesh.MeshError, packs.PackError, OSError) as exc:
                    failed.append(f"{mesh_name} ({exc})")
                    continue
                obj["cd_component"] = component
                obj["cd_item"] = item
                if follow is None and "cd_placement" in obj:
                    flat = obj["cd_placement"]
                    follow = (obj["cd_socket_bone"], Matrix([flat[0:4], flat[4:8], flat[8:12], flat[12:16]]),
                              obj["cd_socket"])
                notes += [n for n in more if n[0] == "WARNING"]
                placed += 1
    notes.append(("INFO", f"{arm.name}: gear of {arm.get('cd_record')}: {', '.join(i for i, _p in items)}"))
    if unseen:
        notes.append(("INFO", f"{arm.name}: left out gear the game shows only in use: {', '.join(unseen)}"))
    if skipped:
        notes.append(("INFO", f"{arm.name}: left out gear whose socket is taken: {', '.join(skipped)}"))
    return notes, placed


def _stack_gear(context, idx, arm, radius=0.1):
    """Move equipment at stacked sockets (formats/sockets.py, Stack) out
    over the clothes, as the game does with a shield on the back over the
    cloak. Each object moves once; it keeps the distance in cd_pushed. How far is how much further the stack's inner parts stand out
    than the bare body along the origin bone's axis, within `radius` of
    that axis line, at rest. Returns a summary such as "Back 12.1 cm", or
    ""."""
    parts = {}
    for o in arm.children:
        if o.type == "MESH" and "cd_component" in o:
            parts.setdefault(o["cd_component"], []).append(o)
    done = []
    for stack in packs.stacks(idx, arm["cd_game_path"]):
        movers = [o for o in arm.children if str(o.get("cd_socket", "")).split(" ", 1)[0] in stack.sockets
                  and "cd_pushed" not in o]
        bone = arm.data.bones.get(stack.origin)
        if not movers or bone is None:
            continue
        frame = bone.matrix_local @ convert.AXIS_CORRECTION[bone.get("cd_axis", "+Y")].to_matrix().to_4x4().inverted()
        origin = frame.translation
        axis = (frame.to_3x3() @ convert.vec_in(stack.axis)).normalized()

        def reach(objects):
            best = None
            for o in objects:
                for v in o.data.vertices:
                    d = v.co - origin
                    along = d.dot(axis)
                    if (d - axis * along).length < radius and (best is None or along > best):
                        best = along
            return best

        inner = reach(o for c in stack.inner for o in parts.get(c, ()))
        body = reach(parts.get("CD_Nude", ()))
        if inner is None or body is None or inner <= body:
            continue
        shift = Matrix.Translation(axis * (inner - body))
        for o in movers:
            o.data.transform(shift)
            flat = o["cd_placement"]
            moved = shift @ Matrix([flat[0:4], flat[4:8], flat[8:12], flat[12:16]])
            o["cd_placement"] = [x for row in moved for x in row]
            o["cd_pushed"] = inner - body
            o.data.update()
        done.append(f"{stack.name} {(inner - body) * 100:.1f} cm")
    return ", ".join(done)


_CHARACTER_OPTIONS = dict(
    level=dict(name="Detail level", min=0, max=3, default=0,
               description="0 is the most detailed; 3 is the coarsest the game draws far away"),
    textures=dict(name="Textures", default=True,
                  description="Give the parts the game's textures, from each mesh's material file"),
    voice=dict(name="Voice", default=True,
               description="For a lip sync clip from 99_autofacial, play its voice line from frame 0"),
    sway=dict(name="Hair sway", default=True,
              description="Let hair lag behind the head and spring back, as much as the game lets each strand"),
    cloth=dict(name="Cloth", default=True,
               description="Let cloaks, coat tails and other cloth hang and flow with Blender's cloth simulation, "
               "held where the game holds them"),
    gear=dict(name="Gear", default="AWAY", items=(
        ("AWAY", "Put away", "Add the armour and weapons the game's character record gives the character, "
         "weapons sheathed or on the back"),
        ("DRAWN", "In use", "Add the character's armour and weapons, weapons in hand. A weapon whose hand "
         "is already taken is left out"),
        ("NONE", "None", "Only the appearance's outfit, no gear")),
        description="The armour and weapons from the character's record in the game's data. A playable "
        "character's armour replaces the appearance's parts of the same kind; other characters keep their "
        "outfit and get the weapons and props"),
    proportions=dict(name="Own proportions", default=True,
                     description="Build the skeleton with the character's own skeleton variation and "
                     "scale, as the game does, instead of the shared skeleton"),
)


class CDANIM_OT_game_character(Operator):
    """Build a character from the game: its skeleton and every mesh of its look, textured, with an optional clip"""
    bl_idname = "cd_animator.game_character"
    bl_label = "Import character from the game"
    bl_options = {"REGISTER", "UNDO"}

    character: StringProperty(
        name="Character", search=_character_names, search_options={"SUGGESTION"}, default=KLIFF, update=_list_clips,
        description="A character's appearance in the game. Kliff is cd_phm_macduff_00000; "
        "other characters are under 1_pc, 3_npc, 2_mon and 4_riding. Type words to search")
    clip: StringProperty(
        name="Clip", options={"TEXTEDIT_UPDATE"}, update=_list_clips, default="",
        description="A clip to play on the character, optional. The list below holds the clips made for "
                    "the character's skeleton, the closest to the words typed here first")
    creature_source: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    creature_key: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    creature_clips: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    clips: CollectionProperty(**_CLIP_LIST)
    picked: IntProperty(**_CLIP_PICKED)
    face: StringProperty(
        name="Facial clip", search=_character_face_names, search_options={"SUGGESTION"}, default="",
        description="A facial clip to play on the character's face over the clip, optional: an expression from "
        "99_facial or a spoken line from 99_autofacial. Type words to search")
    level: IntProperty(**_CHARACTER_OPTIONS["level"])
    textures: BoolProperty(**_CHARACTER_OPTIONS["textures"])
    proportions: BoolProperty(**_CHARACTER_OPTIONS["proportions"])
    gear: EnumProperty(**_CHARACTER_OPTIONS["gear"])
    cloth: BoolProperty(**_CHARACTER_OPTIONS["cloth"])
    sway: BoolProperty(**_CHARACTER_OPTIONS["sway"])
    voice: BoolProperty(**_CHARACTER_OPTIONS["voice"])

    def invoke(self, context, event):
        if not _open_index(self, context):
            return {"CANCELLED"}
        if not self.creature_source:
            _list_clips(self, context)
        return context.window_manager.invoke_props_dialog(self, width=560)

    def draw(self, context):
        self.layout.use_property_split = True
        if self.creature_source:
            self.layout.label(text=f"Character: {self.character.rsplit('/', 1)[-1]}",
                              icon="OUTLINER_OB_ARMATURE")
            count = sum(bool(line.strip()) for line in self.creature_clips.splitlines())
            self.layout.label(text=f"Animations from Creature Browser: {count:,}", icon="ACTION")
            self.layout.separator()
        else:
            self.layout.prop(self, "character")
            _draw_character_skeleton(self.layout, context, self.character)
            _draw_clip_field(self, self.layout, context)
            self.layout.prop(self, "face")
        for name in ("level", "textures", "proportions", "gear", "cloth", "sway", "voice"):
            self.layout.prop(self, name)

    def execute(self, context):
        if context.object and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            idx = packs.index(context)
            record = description = None
            if self.creature_source:
                catalog = creatures.catalog(idx)
                record = catalog.records.get((self.creature_source, int(self.creature_key)))
                if record is None:
                    raise packs.PackError("The Creature Browser record is no longer available")
                details = catalog.details(record)
                name = packs.resolve(idx.appearances, self.character, "character",
                                     prefix=packs.APPEARANCE, ext=".app_xml")
                if name == details.appearance:
                    description = details.description
                else:
                    record = None  # the user chose a different appearance in the import dialog
            requested_clips = ([self.clip, self.face] if not self.creature_clips
                               else [*self.creature_clips.splitlines(), self.face])
            arm, placed, notes = _build_character(self, context, idx, self.character, requested_clips,
                                                  record=record, description=description)
        except (packs.PackError, ValueError, OSError, SyntaxError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        for o in context.view_layer.objects:
            o.select_set(o == arm)
        context.view_layer.objects.active = arm
        for level, text in notes:
            self.report({level}, text)
        return {"FINISHED"} if placed else {"CANCELLED"}


_prefab_names = []


def _prefab_names_search(self, context, edit_text):
    try:
        idx = packs.index(context)
        if len(_prefab_names) != len(idx.prefabs):
            _prefab_names[:] = sorted(idx.prefabs)
        return packs.search(_prefab_names, edit_text)
    except (packs.PackError, OSError):
        return []


def _socket_names(self, context, edit_text):
    try:
        skel = context.object.get("cd_game_path") if skeleton.is_cd_armature(context.object) else None
        names = sorted(packs.sockets(packs.index(context), skel)) if skel else []
        return [n for n in names if edit_text.lower() in n.lower()]
    except (packs.PackError, OSError):
        return []


class CDANIM_OT_game_prop(Operator):
    """Attach a weapon or prop from the game to the selected character at the socket the game uses for it,
    in hand or put away"""
    bl_idname = "cd_animator.game_prop"
    bl_label = "Attach weapon or prop from the game"
    bl_options = {"REGISTER", "UNDO"}

    prop: StringProperty(
        name="Weapon or prop", search=_prefab_names_search, search_options={"SUGGESTION"},
        description="A prefab in the game, such as cd_phm_01_sword_0001_01_r for a sword in the right hand. "
        "Type words to search")
    state: EnumProperty(name="Where", default="OUT", items=(
        ("OUT", "In use", "The socket the game uses while the weapon is drawn, such as the right hand"),
        ("IN", "Put away", "The socket the game uses while it is put away, such as the scabbard at the hip")))
    socket: StringProperty(
        name="Socket", search=_socket_names, search_options={"SUGGESTION"}, default="",
        description="Leave empty to use the game's socket for this weapon, or name one of the skeleton's sockets")
    level: IntProperty(**_CHARACTER_OPTIONS["level"])
    textures: BoolProperty(**_CHARACTER_OPTIONS["textures"])
    cloth: BoolProperty(**_CHARACTER_OPTIONS["cloth"])
    sway: BoolProperty(**_CHARACTER_OPTIONS["sway"])

    @classmethod
    def poll(cls, context):
        if not (skeleton.is_cd_armature(context.object) and context.object.get("cd_game_path")):
            cls.poll_message_set("Select an armature imported from the game first")
            return False
        return True

    def invoke(self, context, event):
        if not _open_index(self, context):
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=560)

    def execute(self, context):
        arm = context.object
        if arm.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            idx = packs.index(context)
            name = packs.resolve(sorted(idx.prefabs), self.prop, "prefab", ext=".prefab")
            parts = packs.prefab(idx, name)
        except (packs.PackError, ValueError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        placed, notes = 0, []
        for component, path, socket_file in parts:
            mesh_name = mesh.mesh_name(path)
            try:
                with open(packs.fetch_mesh(idx, path), "rb") as f:
                    data = f.read()
                obj, _count, _parts, more = _place_mesh(
                    self, context, arm, data, mesh_name, path, component=component, socket_file=socket_file,
                    drawn=self.state == "OUT", socket=self.socket.strip() or None)
            except (ValueError, mesh.MeshError, packs.PackError, OSError) as exc:
                notes.append(("WARNING", f"{mesh_name}: {exc}"))
                continue
            obj["cd_component"] = component
            notes += more
            placed += 1
        pushed = _stack_gear(context, idx, arm) if placed else ""
        if pushed:
            notes.append(("INFO", f"Moved out over the clothes: {pushed}"))
        hung = _hang_chains(context, arm) if placed else None
        if hung:
            notes.append(hung)
        for o in context.view_layer.objects:
            o.select_set(o == arm)
        context.view_layer.objects.active = arm
        for level, text in notes:
            self.report({level}, text)
        self.report({"INFO"} if placed else {"ERROR"}, f"Attached {placed} of {len(parts)} parts of {name}")
        return {"FINISHED"} if placed else {"CANCELLED"}


LIST_TEXT = "CD characters"
LIST_TEMPLATE = """# Characters for Build characters, one per line: the character, then a clip
# to play on it if you want one, and a facial clip after it if you want one.
# Any name can be a unique ending of its path, as the Import character and
# Import animation searches show them.
# Lines starting with # are skipped. Run Build characters again when done.
cd_phm_macduff_00000  1_pc/1_phm/00_riding/cd_phm_rd_broom_basic_00_00_nor_std_idle_01
cd_m0004_00_wyvern_0001_00000  cd_rd_wyvern_basic_00_00_air_std_idle_00
"""


def read_list(text):
    """[(character, [clips])] from the lines of a character list."""
    rows = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            words = line.split()
            rows.append((words[0], words[1:]))
    return rows


def _text_names(self, context, edit_text):
    return [t.name for t in bpy.data.texts if edit_text.lower() in t.name.lower()]


def _width(arm):
    """The character's extent along X from its meshes, scaled, and the
    leftmost point, both in metres."""
    lo, hi = 0.0, 0.0
    for o in arm.children:
        if o.type == "MESH":
            xs = [c[0] for c in o.bound_box]
            lo, hi = min(lo, min(xs)), max(hi, max(xs))
    return (hi - lo) * arm.scale[0], lo * arm.scale[0]


class CDANIM_OT_game_characters(Operator):
    """Build every character in a list, each in its own collection side by side, with the clip given for it.
    The list is a text block; the first run writes one to fill in"""
    bl_idname = "cd_animator.game_characters"
    bl_label = "Build characters from a list"
    bl_options = {"REGISTER", "UNDO"}

    text: StringProperty(name="List", search=_text_names, default=LIST_TEXT,
                         description="The text block holding the list, one character and optional clip per line")
    level: IntProperty(**_CHARACTER_OPTIONS["level"])
    textures: BoolProperty(**_CHARACTER_OPTIONS["textures"])
    proportions: BoolProperty(**_CHARACTER_OPTIONS["proportions"])
    gear: EnumProperty(**_CHARACTER_OPTIONS["gear"])
    cloth: BoolProperty(**_CHARACTER_OPTIONS["cloth"])
    sway: BoolProperty(**_CHARACTER_OPTIONS["sway"])
    voice: BoolProperty(**_CHARACTER_OPTIONS["voice"])
    gap: FloatProperty(name="Gap", default=0.5, min=0.0, unit="LENGTH",
                       description="Space left between neighbouring characters")
    folder: StringProperty(name="Save each to", subtype="DIR_PATH", default="",
                           description="A folder to also write each character to, as a .blend of its own that "
                           "opens on a scene holding it. Empty keeps them in this file only")

    def invoke(self, context, event):
        if not _open_index(self, context):
            return {"CANCELLED"}
        if self.text not in bpy.data.texts:
            t = bpy.data.texts.new(self.text or LIST_TEXT)
            t.write(LIST_TEMPLATE)
            self.text = t.name
            self.report({"WARNING"}, f"Wrote a list to fill in, the text block {t.name}: open it in a Text Editor, "
                                     "put one character per line, then run Build characters again")
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=560)

    def execute(self, context):
        text = bpy.data.texts.get(self.text)
        if text is None:
            self.report({"ERROR"}, f"No text block called {self.text}")
            return {"CANCELLED"}
        rows = read_list(text.as_string())
        if not rows:
            self.report({"ERROR"}, f"{self.text} lists no characters")
            return {"CANCELLED"}
        if context.object and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            idx = packs.index(context)
        except (packs.PackError, OSError, ValueError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        top = bpy.data.collections.get(LIST_TEXT)
        if top is None:
            top = bpy.data.collections.new(LIST_TEXT)
            context.scene.collection.children.link(top)
        before = context.view_layer.active_layer_collection
        x = 0.0
        built, failed, notes = [], [], []
        for character, clips in rows:
            coll = bpy.data.collections.new(character.rsplit("/", 1)[-1])
            top.children.link(coll)
            context.view_layer.active_layer_collection = _layer_collection(context.view_layer.layer_collection, coll)
            try:
                arm, placed, more = _build_character(self, context, idx, character, clips)
            except (packs.PackError, ValueError, OSError, SyntaxError) as exc:
                failed.append(f"{character} ({exc})")
                for o in list(coll.all_objects):
                    bpy.data.objects.remove(o)
                bpy.data.collections.remove(coll)
                continue
            coll.name = arm.name
            notes += [n for n in more if n[0] == "WARNING"]
            width, left = _width(arm)
            arm.location.x = x - left
            x += width + self.gap
            built.append((arm, coll))
        context.view_layer.active_layer_collection = before

        saved = 0
        if self.folder and built:
            folder = bpy.path.abspath(self.folder)
            os.makedirs(folder, exist_ok=True)
            for arm, coll in built:
                scene = bpy.data.scenes.new(arm.name)
                scene.collection.children.link(coll)
                scene.render.fps = context.scene.render.fps
                action = arm.animation_data.action if arm.animation_data else None
                if action is not None:
                    scene.frame_start, scene.frame_end = 0, int(action.frame_range[1])
                # Blender 5.2 crashes writing a new scene whose view layer
                # has not been synced with its collections yet.
                scene.view_layers[0].update()
                try:
                    bpy.data.libraries.write(os.path.join(folder, arm.name + ".blend"), {scene},
                                             path_remap="ABSOLUTE", compress=True)
                    saved += 1
                except (OSError, RuntimeError) as exc:
                    failed.append(f"{arm.name} not saved ({exc})")
                finally:
                    bpy.data.scenes.remove(scene)

        for o in context.view_layer.objects:
            o.select_set(False)
        if built:
            context.view_layer.objects.active = built[-1][0]
        for level, message in notes:
            self.report({level}, message)
        if failed:
            self.report({"WARNING"}, f"{len(failed)} not built: {'; '.join(failed[:3])}")
        done = f"Built {len(built)} of {len(rows)} characters"
        if self.folder:
            done += f", saved {saved} to {self.folder}"
        self.report({"INFO"}, done)
        return {"FINISHED"} if built else {"CANCELLED"}


def _layer_collection(layer, coll):
    """The view layer's entry for collection `coll`, searched from `layer`."""
    if layer.collection == coll:
        return layer
    for child in layer.children:
        found = _layer_collection(child, coll)
        if found is not None:
            return found
    return None


_LEVEL = dict(name="Detail level", min=0, max=3, default=0,
              description="0 is the most detailed; 3 is the coarsest the game draws far away")
_TEXTURES = dict(name="Textures", default=True,
                 description="Give the parts the game's textures, from the mesh's material file in the packs")
_VARIANT = dict(name="Colour variant", min=0, default=0,
                description="Some meshes come in several colour schemes; 0 is the first")


class CDANIM_OT_game_mesh(Operator):
    """Import a mesh from the game's packs onto the selected armature, skinned to its bones"""
    bl_idname = "cd_animator.game_mesh"
    bl_label = "Import mesh from the game"
    bl_options = {"REGISTER", "UNDO"}

    mesh: StringProperty(
        name="Mesh", search=_mesh_names, search_options={"SUGGESTION"},
        description="A mesh in the game, such as nude_00_0001 for Kliff's body. "
        "The field starts with the skeleton's folder; type words to search")
    level: IntProperty(**_LEVEL)
    textures: BoolProperty(**_TEXTURES)
    variant: IntProperty(**_VARIANT)
    cloth: BoolProperty(**_CHARACTER_OPTIONS["cloth"])
    sway: BoolProperty(**_CHARACTER_OPTIONS["sway"])

    @classmethod
    def poll(cls, context):
        if not skeleton.is_cd_armature(context.object):
            cls.poll_message_set("Select an armature made by the .pab importer first")
            return False
        return True

    def invoke(self, context, event):
        if not _open_index(self, context):
            return {"CANCELLED"}
        if not self.mesh and "cd_game_path" in context.object:
            self.mesh = context.object["cd_game_path"].rsplit("/", 1)[0] + "/ "
        return context.window_manager.invoke_props_dialog(self, width=560)

    def execute(self, context):
        try:
            idx = packs.index(context)
            name = packs.resolve(idx.meshes, self.mesh, "mesh", ext=".pac")
            with open(packs.fetch_mesh(idx, name), "rb") as f:
                data = f.read()
        except (packs.PackError, ValueError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return _import_mesh(self, context, data, mesh.mesh_name(name), name)


class CDANIM_OT_import_pac(Operator, ImportHelper):
    """Import a Crimson Desert mesh (.pac) onto the selected armature, skinned to its bones"""
    bl_idname = "cd_animator.import_pac"
    bl_label = "Import Crimson Desert mesh"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".pac"
    filter_glob: StringProperty(default="*.pac", options={"HIDDEN"})
    level: IntProperty(**_LEVEL)
    textures: BoolProperty(**_TEXTURES)
    variant: IntProperty(**_VARIANT)
    cloth: BoolProperty(**_CHARACTER_OPTIONS["cloth"])
    sway: BoolProperty(**_CHARACTER_OPTIONS["sway"])

    @classmethod
    def poll(cls, context):
        if not skeleton.is_cd_armature(context.object):
            cls.poll_message_set("Select an armature made by the .pab importer first")
            return False
        return True

    def execute(self, context):
        try:
            with open(self.filepath, "rb") as f:
                data = f.read()
        except OSError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return _import_mesh(self, context, data, mesh.mesh_name(self.filepath))


class CDANIM_OT_game_new_clip(Operator):
    """Start a new clip from one of the game's clips: its bone layout, header and metadata, under a new name and length"""
    bl_idname = "cd_animator.game_new_clip"
    bl_label = "New clip from a game clip"
    bl_options = {"REGISTER", "UNDO"}

    clip: _clip_field("Template")
    clips: CollectionProperty(**_CLIP_LIST)
    picked: IntProperty(**_CLIP_PICKED)
    clip_name: StringProperty(
        name="Name", description="The new clip's name, which is also its file name on export. "
        "Empty gives the template's name with _new")
    frames: IntProperty(
        name="Length", min=0, soft_max=3000, default=0,
        description="Frames at 30 fps. 0 keeps the template's length")
    start: EnumProperty(
        name="Start from", default="MOTION",
        items=[("MOTION", "Template's motion", "Keep every key of the template clip"),
               ("HOLD", "Template's first frame", "Every bone holds the template's first frame for the whole clip")])
    stretch_events: BoolProperty(
        name="Stretch events", default=True,
        description="Scale the template's events and phases to the new length")

    @classmethod
    def poll(cls, context):
        if not skeleton.is_cd_armature(context.object):
            cls.poll_message_set("Select an armature made by the .pab importer first")
            return False
        return True

    def invoke(self, context, event):
        if not _open_index(self, context):
            return {"CANCELLED"}
        _list_clips(self, context)
        return context.window_manager.invoke_props_dialog(self, width=560)

    def draw(self, context):
        self.layout.use_property_split = True
        _draw_clip_field(self, self.layout, context)
        for name in ("clip_name", "frames", "start", "stretch_events"):
            self.layout.prop(self, name)

    def execute(self, context):
        try:
            idx = packs.index(context)
            name = packs.resolve(idx.clips, self.clip, "clip", prefix=packs.MOTION, ext=".paa")
            path = packs.fetch_clip(idx, name)
        except (packs.PackError, ValueError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return _start_clip(self, context, path)


class CDANIM_AP_prefs(AddonPreferences):
    bl_idname = __package__

    game_folder: StringProperty(
        name="Game folder", subtype="DIR_PATH",
        description="Crimson Desert's install folder, the one holding 0009 and 0010. "
        "Empty looks for it in Steam's libraries")

    def draw(self, context):
        self.layout.prop(self, "game_folder")
        if not self.game_folder:
            found = packs.find_game()
            self.layout.label(text=f"Found: {found}" if found else "Not found in Steam's libraries; set it above",
                              icon="CHECKMARK" if found else "ERROR")


class CDANIM_OT_set_length(Operator):
    """Change the active clip's length. A shorter clip loses its keys past the new end"""
    bl_idname = "cd_animator.set_length"
    bl_label = "Set clip length"
    bl_options = {"REGISTER", "UNDO"}

    frames: IntProperty(name="Length", min=1, soft_max=3000, description="Frames at 30 fps")
    stretch_events: BoolProperty(name="Stretch events", default=False,
                                 description="Scale the clip's events and phases with its length")

    @classmethod
    def poll(cls, context):
        return _clip_action(context) is not None

    def invoke(self, context, event):
        self.frames = int(_clip_action(context).frame_end)
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        try:
            clip.set_length(context, context.object, _clip_action(context), self.frames, self.stretch_events)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class CDANIM_OT_event_add(Operator):
    """Add an event at the current frame"""
    bl_idname = "cd_animator.event_add"
    bl_label = "Add event"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _clip_action(context) is not None

    def execute(self, context):
        m = _clip_action(context).cd_meta
        e = m.events.add()
        e.begin_frame = e.end_frame = context.scene.frame_current
        m.loaded = True
        m.active_event = len(m.events) - 1
        return {"FINISHED"}


class CDANIM_OT_event_remove(Operator):
    """Remove the selected event"""
    bl_idname = "cd_animator.event_remove"
    bl_label = "Remove event"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        action = _clip_action(context)
        return action is not None and 0 <= action.cd_meta.active_event < len(action.cd_meta.events)

    def execute(self, context):
        m = _clip_action(context).cd_meta
        m.events.remove(m.active_event)
        m.active_event = min(m.active_event, len(m.events) - 1)
        return {"FINISHED"}


class CDANIM_UL_events(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "begin_frame", text="")
        row.prop(item, "end_frame", text="")
        row.prop(item, "type", text="")
        row.label(text=meta.TAG_NAMES.get(item.type, ""))


def _motion_names(self, context, edit_text):
    return packs.search(mocap.motions(), edit_text)


class CDANIM_OT_mocap(Operator):
    """Import a motion from the CMU Graphics Lab motion capture database, found by words from its description, ready
    for Retarget from armature: downloaded once from the database's BVH release and imported at the game's 30 frames a
    second, the game armature left active. CMU asks published work to credit mocap.cs.cmu.edu"""
    bl_idname = "cd_animator.mocap"
    bl_label = "Motion capture from CMU"
    bl_options = {"REGISTER", "UNDO"}

    motion: StringProperty(name="Motion", search=_motion_names, search_options={"SUGGESTION"},
                           description="Words from the motion's description, such as dance or jump, or its name, "
                           "such as 93_03")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=520)

    def execute(self, context):
        target = context.object if skeleton.is_cd_armature(context.object) else None
        ready = target is not None and _clip_action(context) is not None
        try:
            motion = mocap.find(self.motion)
            path = mocap.fetch(motion)
        except (mocap.MocapError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.scene.render.fps, context.scene.render.fps_base = anim.FPS, 1.0
        bpy.ops.import_anim.bvh(filepath=path, use_fps_scale=True)
        source = context.view_layer.objects.active
        source["cd_mocap"] = motion
        if target is not None:
            target.select_set(True)
            context.view_layer.objects.active = target
        frames = source.animation_data.action.frame_range
        self.report({"INFO"}, f"Imported {motion}, {round(frames[1] - frames[0])} frames at 30 a second"
                    + (", ready for Retarget from armature" if ready else
                       "; make a new clip on the game armature, then Retarget from armature"))
        return {"FINISHED"}


class CDANIM_OT_retarget(Operator):
    """Key the active clip from another selected armature's animation, such as an imported BVH (with Scale FPS) or
    Mixamo FBX: each matched bone turns as the source bone does, the pelvis travels as the source hips do, scaled by
    leg length, with the feet on the floor. A T-pose first frame, as CMU's BVH files have, is the source's rest pose and
    stays out of the clip. A start, an end and a speed take part of the source, faster or slower. With Travel the game
    moves him as far as the actor went. Make a new clip from a game clip first, to key into"""
    bl_idname = "cd_animator.retarget"
    bl_label = "Retarget from armature"
    bl_options = {"REGISTER", "UNDO"}

    face_forward: BoolProperty(name="Face forward", default=True,
                               description="Turn the motion so the hips face on the first frame as the skeleton's "
                               "rest does, wherever the actor faced")
    start: IntProperty(name="Start", default=0, min=0,
                       description="The source's frame the clip starts on; 0 starts where the source does, after a "
                       "T-pose")
    end: IntProperty(name="End", default=0, min=0, description="The source's frame the clip ends on; 0 runs to the end")
    speed: FloatProperty(name="Speed", default=1.0, min=0.05, max=20.0,
                         description="How fast the clip plays the source: 0.5 is half speed and twice as long")
    travel: BoolProperty(name="Travel", default=False,
                         description="Key the actor's travel over the ground on B_MoveControl_01 and Bip01, so the "
                         "game moves him with it and he ends where the actor did. Off, the body moves within the "
                         "clip and he is back where he started when it ends")

    @classmethod
    def poll(cls, context):
        if _clip_action(context) is None:
            cls.poll_message_set("Make the game armature active with a clip, such as a new clip from a game clip")
            return False
        if not any(o.type == "ARMATURE" and o is not context.object for o in context.selected_objects):
            cls.poll_message_set("Also select the armature that has the animation")
            return False
        return True

    def execute(self, context):
        target = context.object
        source = next(o for o in context.selected_objects if o.type == "ARMATURE" and o is not target)
        src_action = source.animation_data.action if source.animation_data else None
        if src_action is None:
            self.report({"ERROR"}, f"{source.name} has no animation to retarget")
            return {"CANCELLED"}
        first, last = (int(round(x)) for x in src_action.frame_range)
        action = _clip_action(context)
        reference, frames = retarget.split(target, source, range(first, last + 1))
        try:
            frames = retarget.times(frames, self.start or None, self.end or None, self.speed)
            clip.set_length(context, target, action, len(frames) - 1)
            pairs = retarget.retarget(target, source, action, frames, self.face_forward, reference, self.travel)
        except (retarget.RetargetError, ValueError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        missing = [g for g, _c in retarget.HUMAN if g in target.pose.bones and g not in dict(pairs)]
        self.report({"INFO"}, f"Retargeted {len(pairs)} bones over {len(frames)} frames, from the source's "
                    f"{frames[0]:g} to {frames[-1]:g}" + (f" at speed {self.speed:g}" if self.speed != 1 else "")
                    + (", travelling" if self.travel else "")
                    + (f", with frame {reference}'s T-pose for the source's rest" if reference is not None else "")
                    + (f"; no source for {', '.join(missing)}" if missing else ""))
        return {"FINISHED"}


class CDANIM_OT_make_loop(Operator):
    """Blend the clip's end into its start so it ends on the pose it starts with and loops without a seam, as an idle
    or an emote does. Its first frames take over its last, so it gets that many frames shorter"""
    bl_idname = "cd_animator.make_loop"
    bl_label = "Make it loop"
    bl_options = {"REGISTER", "UNDO"}

    frames: IntProperty(name="Blend frames", default=15, min=1, max=300,
                        description="How many frames the end blends into the start over; 15 is half a second")

    @classmethod
    def poll(cls, context):
        return _clip_action(context) is not None

    def execute(self, context):
        action = _clip_action(context)
        try:
            clip.make_loop(context, context.object, action, self.frames)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"{action.name} loops: {int(action.frame_end)} frames, its end blended into its start "
                    f"over {self.frames}")
        return {"FINISHED"}


class CDANIM_OT_end_on_idle(Operator):
    """Blend the clip's last frames into the first frame of Kliff's standing idle, which the game plays when a move
    ends, so he eases into standing instead of jumping from the clip's last pose. A clip that travels keeps its
    travel"""
    bl_idname = "cd_animator.end_on_idle"
    bl_label = "End on his idle"
    bl_options = {"REGISTER", "UNDO"}

    frames: IntProperty(name="Blend frames", default=15, min=1, max=300,
                        description="How many frames the end blends into his idle over; 15 is half a second")

    @classmethod
    def poll(cls, context):
        action = _clip_action(context)
        if action is None:
            return False
        if not (actioncharts.template_clip(action) or "").lower().startswith(actioncharts.MOVE_FOLDER):
            cls.poll_message_set("Only clips started from one of Kliff's (1_pc/1_phm) end on his idle")
            return False
        return True

    def execute(self, context):
        action = _clip_action(context)
        try:
            idle = packs.fetch_clip(packs.index(context), actioncharts.IDLE_CLIP)
            clip.end_on(context.object, action, self.frames, anim.first_pose(context.object, idle))
        except (packs.PackError, ValueError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"{action.name} ends on his standing idle, blended over its last {self.frames} frames")
        return {"FINISHED"}


class CDANIM_OT_tag_footsteps(Operator):
    """Replace the clip's footstep events (types 2 to 7) with ones from its feet: planted while a foot moves slower
    than 1 m/s, swinging between, and the top of each step. Other events stay"""
    bl_idname = "cd_animator.tag_footsteps"
    bl_label = "Tag footsteps"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if _clip_action(context) is None:
            return False
        if not all(b in context.object.pose.bones for b in meta.FEET):
            cls.poll_message_set("The skeleton has no Bip01 L Foot and Bip01 R Foot")
            return False
        return True

    def execute(self, context):
        n = meta.tag_footsteps(context.object, _clip_action(context))
        self.report({"INFO"}, f"Wrote {n} footstep events from the feet")
        return {"FINISHED"}


def _clip_action(context):
    obj = context.object
    action = obj.animation_data.action if obj and obj.animation_data else None
    return action if action is not None and "cd_source" in action else None


class CDANIM_OT_bake_chains(Operator):
    """Simulate the selected character's chains, such as a flail's, its hair and its cloth, such as a cloak,
    over the scene's frames and store the result, so every frame shows it. Export leaves them out"""
    bl_idname = "cd_animator.bake_chains"
    bl_label = "Simulate chains and cloth"
    bl_options = {"REGISTER", "UNDO"}

    damping: FloatProperty(name="Chain damping", min=0.0, max=0.5, default=0.03,
                           description="Share of a chain's speed lost every quarter frame; more stops the swing sooner")
    collide: BoolProperty(name="Collide", default=True,
                          description="Keep chains out of the body and no lower than the feet")
    cloth: BoolProperty(name="Cloth", default=True, description="Simulate and store the cloth too; it takes "
                        "a few seconds per second of clip")

    @classmethod
    def poll(cls, context):
        obj = context.object
        if not (skeleton.is_cd_armature(obj) and (chains.chain_bones(obj) or cloth.cloth_objects(obj))):
            cls.poll_message_set("Select an armature carrying a chain, hair or cloth, such as a flail or a cloak")
            return False
        return True

    def execute(self, context):
        arm = context.object
        if arm.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        start, end = _chain_range(context, arm)
        n = chains.bake(context, arm, start, end, damping=self.damping, collide=self.collide)
        done = []
        if n:
            done.append(f"{n} chain bones")
        if self.cloth and cloth.cloth_objects(arm):
            cloth.set_range(arm, context.scene.frame_start, context.scene.frame_end)
            done.append(f"{cloth.bake(context, arm)} cloth parts")
        self.report({"INFO"}, f"Simulated {' and '.join(done) or 'nothing'} over frames "
                              f"{context.scene.frame_start} to {context.scene.frame_end}")
        return {"FINISHED"}


def _chain_range(context, arm):
    """Frames to simulate chains over: the scene's while the armature plays
    a clip, else only the current frame, where they hang still."""
    ad = arm.animation_data
    if ad is not None and ad.action is not None:
        return context.scene.frame_start, context.scene.frame_end
    return context.scene.frame_current, context.scene.frame_current


def _hang_chains(context, arm):
    """Simulate `arm`'s chains if it has any; returns a note or None."""
    if not chains.chain_bones(arm):
        return None
    start, end = _chain_range(context, arm)
    n = chains.bake(context, arm, start, end)
    return ("INFO", f"{arm.name}: {n} chain bones simulated over frames {start} to {end}")


class CDANIM_OT_ik_controls(Operator):
    """Give the armature hand and foot controls with elbow and knee controls, keyed to match the active clip, so moving a hand control poses its arm"""
    bl_idname = "cd_animator.ik_controls"
    bl_label = "Add IK controls"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.object
        if not (skeleton.is_cd_armature(obj) and obj.animation_data and obj.animation_data.action):
            cls.poll_message_set("Select an armature playing a clip")
            return False
        return True

    def execute(self, context):
        obj = context.object
        action = obj.animation_data.action
        try:
            found, frames = ik.add_controls(context, obj, action)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Keyed the controls of {len(found)} limbs on {len(frames)} frames of {action.name}. "
                              "Move a hand or foot control to pose its limb, an elbow or knee control to turn it")
        return {"FINISHED"}


class CDANIM_OT_seat_rider(Operator):
    """Parent the active armature to the other selected armature and place it by the active clip's first transform record"""
    bl_idname = "cd_animator.seat_rider"
    bl_label = "Seat rider on mount"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        rider = context.object
        others = [o for o in _cd_armatures(context) if o is not rider]
        if not skeleton.is_cd_armature(rider) or len(others) != 1:
            cls.poll_message_set("Select the mount, then the rider so it is active")
            return False
        return True

    def execute(self, context):
        rider = context.object
        mount = next(o for o in _cd_armatures(context) if o is not rider)
        if not anim.seat_rider(rider, mount):
            self.report({"WARNING"}, "The rider has no imported clip yet; it is parented and will move when one is imported")
        return {"FINISHED"}


class CDANIM_OT_unseat_rider(Operator):
    """Detach the rider from its mount and put it back at the origin"""
    bl_idname = "cd_animator.unseat_rider"
    bl_label = "Unseat rider"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.get("cd_seated")

    def execute(self, context):
        obj = context.object
        obj.parent = None
        obj.matrix_world.identity()
        for key in ("cd_seated", "cd_seated_action"):
            if key in obj:
                del obj[key]
        return {"FINISHED"}


_in_game = {"rows": None, "note": "", "charts": []}


def _check_game(context):
    """Read the loader's folder and log into the In the game list."""
    try:
        root = ingame.folder(context)
        rows = ingame.status(root, ingame.read_log(ingame.bin64(context)))
        charts = actioncharts.in_folder(packs.index(context), root)
        old = actioncharts.stale(packs.index(context), root)
    except (ingame.SendError, actioncharts.ChartError, packs.PackError, OSError) as exc:
        _in_game.update(rows=[], note=str(exc), charts=[])
        return
    present = {name.lower() for name, _files, _state in rows}
    lines = []
    for f, pointed in charts:
        for clip_path, nodes in sorted(pointed.items()):
            leaf = clip_path.rsplit("/", 1)[-1]
            lines.append((os.path.basename(f), leaf, len(nodes), leaf.lower() in present))
    running = ingame.game_running()
    note = "The game is running" if running else "The game is not running" if running is False else ""
    if old:
        note = (f"{len(old)} charts or blends in the loader's folder were made for an older version of the game, "
                f"which this one cannot read, such as {os.path.basename(old[0])}. Delete them and send their clips "
                "again. " + note).strip()
    _in_game.update(rows=rows, charts=lines, note=note)


class CDANIM_OT_send_to_game(Operator):
    """Export the clip into the CD Animator Loader's folder under the game's name for it, so the game plays it from
    its next start"""
    bl_idname = "cd_animator.send_to_game"
    bl_label = "Send to game"
    bl_options = {"REGISTER"}

    clip: EnumProperty(name="Clip", items=_clip_choices,
                       description="Which clip to send when the armature plays a facial clip over its action")
    bake: BoolProperty(name="Bake constraints and IK", default=True,
                       description="Write bones moved by constraints, IK, drivers or Euler rotation as Blender shows "
                       "them, as Export does")

    @classmethod
    def poll(cls, context):
        return CDANIM_OT_export_paa.poll(context)

    def invoke(self, context, event):
        if anim.face_action(context.object) and CDANIM_OT_export_paa._action(context.object, "ACTION"):
            return context.window_manager.invoke_props_dialog(self)
        return self.execute(context)

    def execute(self, context):
        obj = context.object
        if obj.mode == "EDIT":
            bpy.ops.object.mode_set(mode="POSE")
        action = (CDANIM_OT_export_paa._action(obj, self.clip) or CDANIM_OT_export_paa._action(obj, "ACTION")
                  or CDANIM_OT_export_paa._action(obj, "FACE"))
        charts = []
        try:
            root = ingame.folder(context)
            ingame.need_game_loader(context)
            name, written, problems = ingame.send(obj, action, root, self.bake)
            if "cd_template" in action:
                idx = packs.index(context)
                if _is_new(idx, action, name):
                    # Start from the game's nodes, so ones no longer chosen go back.
                    actioncharts.take_out(idx, root, name)
                    plays, key = _plays(action), action.get("cd_key")
                    game_path = actioncharts.new_path(action, name)
                    if plays or key:
                        ingame.need_by_path(context)
                    if plays:
                        charts = actioncharts.send(idx, root, game_path, plays)
                    if key:
                        charts += [c for c in actioncharts.send_move(idx, root, game_path, key, int(action.frame_end),
                                                                     bool(action.get("cd_loop")),
                                                                     clip.travels(obj, action),
                                                                     actioncharts.FACES.get(action.get("cd_face"), 0),
                                                                     _sound_of(action), _prop_of(idx, action))
                                   if c not in charts]
                    if not plays and not key:
                        problems.append(f"No chart or blend plays {name}, so the game will not play it; choose Where it "
                                        "plays or Play on a key")
        except (ingame.SendError, actioncharts.ChartError, export.ExportError, packs.PackError, ValueError,
                OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        for p in problems:
            self.report({"WARNING"}, p)
        _check_game(context)
        running = ingame.game_running()
        after = "Restart the game to see it" if running else "Start the game to see it"
        with_charts = f" and {_files_text(charts)}" if charts else ""
        self.report({"INFO"}, f"Sent {name} to the game ({len(written)} files{with_charts}). {after}")
        return {"FINISHED"}


class CDANIM_OT_check_game(Operator):
    """Read the CD Animator Loader's folder and log: which clips are there, and whether the game found and played
    them"""
    bl_idname = "cd_animator.check_game"
    bl_label = "Check the game"
    bl_options = {"REGISTER"}

    def execute(self, context):
        _check_game(context)
        if _in_game["note"] and not _in_game["rows"]:
            self.report({"INFO"}, _in_game["note"])
        return {"FINISHED"}


class CDANIM_OT_remove_from_game(Operator):
    """Delete this clip's files from the CD Animator Loader's folder, so the game plays its own from its next start"""
    bl_idname = "cd_animator.remove_from_game"
    bl_label = "Take out of the game"
    bl_options = {"REGISTER"}

    name: StringProperty(name="Clip", options={"HIDDEN"})

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event, message=f"Delete {self.name}'s files from the "
                                                     "loader's folder?")

    def execute(self, context):
        try:
            root = ingame.folder(context)
            gone = ingame.remove(root, self.name)
            rewritten, deleted = actioncharts.take_out(packs.index(context), root, self.name)
        except (ingame.SendError, actioncharts.ChartError, packs.PackError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        _check_game(context)
        charts = len(rewritten) + len(deleted)
        and_charts = f", and put back in {_files_text(rewritten + deleted)}" if charts else ""
        self.report({"INFO"}, f"Took {self.name} out of the game ({len(gone)} files{and_charts})")
        return {"FINISHED"}


def _files_text(paths):
    """"2 charts and 1 blend" for a set of chart and blend paths."""
    blends = sum(1 for p in paths if actioncharts.is_blend(p))
    charts = len(paths) - blends
    parts = [f"{charts} chart{'s' if charts != 1 else ''}"] if charts else []
    parts += [f"{blends} blend{'s' if blends != 1 else ''}"] if blends else []
    return " and ".join(parts) or "no files"


def _plays(action):
    """[(chart path, node)] chosen with Where it plays."""
    out = []
    for s in action.get("cd_plays", []) if action is not None else []:
        path, _, node = str(s).rpartition("#")
        if path and node.isdigit():
            out.append((path, int(node)))
    return out


def _sound_of(action):
    """(sound, seconds in) of a move's sound, or None."""
    if not action.get("cd_sound"):
        return None
    return action["cd_sound"], action.get("cd_sound_frame", 0) / anim.FPS


def _show_move(context, arm, action):
    """Put on armature `arm` what the game shows with move `action`, its
    prop in his hand, its expression on his face and its sound in the
    timeline, in place of the last move's. With no key on the action, take
    them off. Returns notes."""
    for obj in [o for o in arm.children if o.get("cd_move_prop")]:
        bpy.data.objects.remove(obj)
    face = anim.face_action(arm)
    if face is not None and face.get("cd_move_face"):
        anim.remove_face(arm)
        bpy.data.actions.remove(face)
    ed = context.scene.sequence_editor
    for strip in [s for s in ed.strips if s.get("cd_move_sound")] if ed else []:
        ed.strips.remove(strip)
    if not action.get("cd_key"):
        return []
    idx = packs.index(context)
    notes = []
    if action.get("cd_prop"):
        opts = types.SimpleNamespace(level=0, textures=True, sway=False, cloth=False)
        socket = actioncharts.HANDS[action.get("cd_prop_hand", "RIGHT")]
        for component, path, socket_file in packs.prefab(idx, action["cd_prop"]):
            with open(packs.fetch_mesh(idx, path), "rb") as f:
                obj, _count, _parts, more = _place_mesh(opts, context, arm, f.read(), mesh.mesh_name(path), path,
                                                        component=component, socket_file=socket_file, socket=socket)
            obj["cd_move_prop"] = action.name
            notes += [n for n in more if n[0] == "WARNING"]
    if action.get("cd_face"):
        clip_path = actioncharts.face_clip(idx, actioncharts.FACES[action["cd_face"]])
        face, _unknown = anim.import_clip(context, arm, packs.fetch_clip(idx, clip_path), layer=True)
        face["cd_move_face"] = action.name
        context.scene.frame_end = max(int(action.frame_end), 1)  # the game's copy of the face lasts the move
    if action.get("cd_sound"):
        try:
            path = sounds.fetch(idx, action["cd_sound"])
        except (sounds.SoundError, ValueError) as exc:
            notes.append(("WARNING", f"{action['cd_sound']}: {exc}"))
        else:
            ed = context.scene.sequence_editor or context.scene.sequence_editor_create()
            used = {s.channel for s in ed.strips}
            strip = ed.strips.new_sound(action["cd_sound"], path, next(c for c in range(1, 129) if c not in used),
                                        action.get("cd_sound_frame", 0))
            strip["cd_move_sound"] = action.name
            context.scene.sync_mode = "AUDIO_SYNC"
    return notes


def _grip_pose(obj, idx, prefab, hand):
    """{data path: values} for clip.hold() to grip prefab `prefab` in
    `hand`, RIGHT or LEFT. That is the first frame of the clip GRIP_CLIPS
    gives for the prefab's grip, its weapon bone where the table puts it,
    or else of GRIP_CLIP. Raises PackError for a grip from GRIP_CLIPS in
    his left hand."""
    name, place = actioncharts.GRIP_CLIP, None
    for _part, _mesh, own in packs.prefab(idx, prefab):
        socket = packs.sockets(idx, own).get(actioncharts.GRIP) if own else None
        if socket:
            name, place = actioncharts.GRIP_CLIPS.get(
                (socket.parent, tuple(round(v, 3) for v in socket.translation)), (name, place))
    if place and hand == "LEFT":
        raise packs.PackError(f"The game holds {prefab} in his right hand only; pick Right")
    pose = anim.first_pose(obj, packs.fetch_clip(idx, name))
    if place:
        pose['pose.bones["Bip_Weapon_R"].location'] = list(place)
    return pose


def _prop_of(idx, action):
    """(prefab game path, socket, grip) of the prop a move shows, or None.
    The grip is the prefab's own socket that goes on the hand's, as the
    game's festival cups hold theirs, when it has one."""
    if not action.get("cd_prop"):
        return None
    name = action["cd_prop"].lower()
    path = idx.prefabs.get(name)
    if path is None:
        raise packs.PackError(f"no prefab {action['cd_prop']} in the game")
    grip = next((actioncharts.GRIP for _part, _mesh, own in packs.prefab(idx, name)
                 if own and actioncharts.GRIP in packs.sockets(idx, own)), "")
    return path, actioncharts.HANDS[action.get("cd_prop_hand", "RIGHT")], grip


def _is_new(idx, action, name):
    """True when the clip is a new one, under a name no pack has."""
    return "cd_template" in action and packs.MOTION + actioncharts.new_path(action, name).lower() + ".paa" \
        not in idx.by_path


def _sound_names(self, context, edit_text):
    try:
        return packs.search(sounds.names(packs.index(context)), edit_text)
    except (sounds.SoundError, packs.PackError, OSError):
        return []


class CDANIM_OT_play_on_key(Operator):
    """Make this new clip a move Kliff plays when a key is pressed while he stands, once or looping until he moves.
    Send to game adds it to his two action charts and the game's input map. Clear the key to take the move away"""
    bl_idname = "cd_animator.play_on_key"
    bl_label = "Play on a key"
    bl_options = {"REGISTER", "UNDO"}

    key: StringProperty(name="Key", description="A keyboard key as the game names it that it binds to nothing, such as "
                        "l, 7, 8 or num1")
    loop: BoolProperty(name="Loop until he moves",
                       description="Play the clip again and again, as an emote, until the key is pressed again "
                       "or Kliff walks, jumps or attacks; off, it plays once and he goes back to his idle")
    face: EnumProperty(name="Expression", items=[("NONE", "None", "His face as his idle has it")]
                       + [(n, n.replace("_", " ").capitalize(), "") for n in actioncharts.FACES],
                       description="An expression from his facial chart that the move starts and that ends with "
                       "it, or within a round of a looping move once he stops")
    sound: StringProperty(name="Sound", search=_sound_names, search_options={"SUGGESTION"},
                          description="One of the game's sounds for the move to play, by its name, such as "
                          "sfx_social_hand_clap; empty for none. A looping move plays it every round")
    sound_frame: IntProperty(name="At frame", min=0, description="The frame of the move the sound starts on")
    prop: StringProperty(name="Prop", search=_prefab_names_search, search_options={"SUGGESTION"},
                         description="One of the game's prefabs for him to hold while the move plays, such as "
                         "cd_t0000_cup_0001; empty for none. That hand closes around it for the whole clip. Type "
                         "words to search")
    hand: EnumProperty(name="Hand", items=(("RIGHT", "Right", "His right hand, RHand_Socket"),
                                           ("LEFT", "Left", "His left hand, LHand_Socket")))

    @classmethod
    def poll(cls, context):
        action = _clip_action(context)
        if action is None or "cd_template" not in action:
            cls.poll_message_set("Start a new clip from a game clip first")
            return False
        if not (actioncharts.template_clip(action) or "").lower().startswith(actioncharts.MOVE_FOLDER):
            cls.poll_message_set("Only clips started from one of Kliff's (1_pc/1_phm) can be a move")
            return False
        return True

    def invoke(self, context, event):
        if not _open_index(self, context):
            return {"CANCELLED"}
        action = _clip_action(context)
        self.key = action.get("cd_key", "l")
        self.loop = bool(action.get("cd_loop"))
        self.face = action.get("cd_face") if action.get("cd_face") in actioncharts.FACES else "NONE"
        self.sound = action.get("cd_sound", "")
        self.sound_frame = action.get("cd_sound_frame", 0)
        self.prop = action.get("cd_prop", "")
        self.hand = action.get("cd_prop_hand", "RIGHT")
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        action = _clip_action(context)
        key = self.key.strip().lower()
        if not key:
            action.pop("cd_key", None)
            action.pop("cd_loop", None)
            action.pop("cd_face", None)
            action.pop("cd_sound", None)
            action.pop("cd_sound_frame", None)
            action.pop("cd_prop", None)
            action.pop("cd_prop_hand", None)
            _show_move(context, context.object, action)
            self.report({"INFO"}, f"{action.name} is no move; Send to game takes it out of the charts")
            return {"FINISHED"}
        try:
            actioncharts.check_key(packs.index(context), key)
            sound = sounds.find(packs.index(context), self.sound) if self.sound.strip() else ""
            prop = (packs.resolve(sorted(packs.index(context).prefabs), self.prop, "prefab", ext=".prefab")
                    if self.prop.strip() else "")
            grip = _grip_pose(context.object, packs.index(context), prop, self.hand) if prop else None
        except (actioncharts.ChartError, sounds.SoundError, packs.PackError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if sound and self.sound_frame >= int(action.frame_end):
            self.report({"ERROR"}, f"The clip ends on frame {int(action.frame_end)}, so a sound on frame "
                        f"{self.sound_frame} would never play")
            return {"CANCELLED"}
        if sound:
            action["cd_sound"], action["cd_sound_frame"] = sound, self.sound_frame
        else:
            action.pop("cd_sound", None)
            action.pop("cd_sound_frame", None)
        if prop:
            action["cd_prop"], action["cd_prop_hand"] = prop, self.hand
            clip.hold(context.object, action, grip, self.hand[0])
        else:
            action.pop("cd_prop", None)
            action.pop("cd_prop_hand", None)
        action["cd_key"] = key
        action["cd_loop"] = self.loop
        if self.face == "NONE":
            action.pop("cd_face", None)
        else:
            action["cd_face"] = self.face
        try:
            for level, text in _show_move(context, context.object, action):
                self.report({level}, text)
        except (actioncharts.ChartError, mesh.MeshError, packs.PackError, ValueError, OSError) as exc:
            self.report({"WARNING"}, f"The move is set, but Blender cannot show its prop or face: {exc}")
        how = "again and again until he moves" if self.loop else "once"
        looks = "" if self.face == "NONE" else f" with the {self.face.replace('_', ' ')} expression"
        looks += f", playing {sound} on frame {self.sound_frame}," if sound else ""
        looks += f" holding {prop} in his {self.hand.lower()} hand, its fingers closed around it," if prop else ""
        self.report({"INFO"}, f"Kliff plays {action.name} {how}{looks} on {key.upper()} while he stands; Send to game "
                    "puts it in")
        return {"FINISHED"}


class CDANIM_PG_use(bpy.types.PropertyGroup):
    chart: StringProperty()
    node: IntProperty()
    chosen: BoolProperty(name="Plays the new clip", default=False)


class CDANIM_UL_uses(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        layout.prop(item, "chosen", text=item.name)


class CDANIM_OT_play_where(Operator):
    """Choose where this new clip plays in the game. The list holds every node of the game's action charts that plays
    the clip it was started from, and every blend that mixes it; the chosen ones play the new clip instead, and the
    rest keep the game's"""
    bl_idname = "cd_animator.play_where"
    bl_label = "Where it plays"
    bl_options = {"REGISTER", "UNDO"}

    uses: CollectionProperty(type=CDANIM_PG_use)
    active: IntProperty()
    source: StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        action = _clip_action(context)
        if action is None or "cd_template" not in action:
            cls.poll_message_set("Start a new clip from a game clip first")
            return False
        return True

    def invoke(self, context, event):
        action = _clip_action(context)
        self.source = actioncharts.template_clip(action) or ""
        if not self.source:
            self.report({"ERROR"}, "This clip was started from a file outside the game, so no chart plays its template")
            return {"CANCELLED"}
        if not _open_index(self, context):
            return {"CANCELLED"}
        idx = packs.index(context)
        chosen = set(_plays(action))
        self.uses.clear()
        listed = set()
        for path, node, key in actioncharts.uses(idx, self.source) + [(p, n, None) for p, n in sorted(chosen)]:
            if (path, node) in listed:
                continue
            listed.add((path, node))
            u = self.uses.add()
            u.chart, u.node, u.chosen = path, node, (path, node) in chosen
            if actioncharts.is_blend(path):
                n = actioncharts.blend_users(idx, path)
                u.name = (f"blend {actioncharts.short(path)}, clip {node}, named by {n} chart "
                          f"node{'s' if n != 1 else ''}")
            else:
                action_part = f", action {key:08X}" if key is not None else ""
                u.name = f"{actioncharts.short(path)}{action_part}, node {node}"
        if not self.uses:
            self.report({"ERROR"}, f"No action chart plays {self.source}")
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=640)

    def draw(self, context):
        col = self.layout.column()
        col.label(text=f"Chart nodes and blends that play {self.source.rsplit('/', 1)[-1]}; ticked ones play "
                  f"{_clip_action(context).name} instead")
        col.template_list("CDANIM_UL_uses", "", self, "uses", self, "active", rows=12)

    def execute(self, context):
        action = _clip_action(context)
        action["cd_plays"] = [f"{u.chart}#{u.node}" for u in self.uses if u.chosen]
        n = len(action["cd_plays"])
        self.report({"INFO"}, f"{action.name} plays in {n} place{'s' if n != 1 else ''} in "
                    f"{_files_text({u.chart for u in self.uses if u.chosen})}; Send to game puts them in" if n else
                    f"Nothing plays {action.name}; the game will not play it")
        return {"FINISHED"}


def _clip_folder(obj):
    """The clips folder of an armature's skeleton, such as 1_pc/1_phm/, or None."""
    skel = obj.get("cd_game_path") if skeleton.is_cd_armature(obj) else None
    if not skel or not skel.startswith(packs.MODEL):
        return None
    return skel[len(packs.MODEL):].rsplit("/", 1)[0] + "/"


class CDANIM_OT_seen_in_game(Operator):
    """List the clips the game played in its current or last session, newest first, as the CD Animator Loader logs
    them; click one to import it onto the selected armature"""
    bl_idname = "cd_animator.seen_in_game"
    bl_label = "Seen in game"
    bl_options = {"REGISTER"}

    everyone: BoolProperty(name="All characters", default=False,
                           description="List every clip, not only those of the selected armature's skeleton")
    blocks: IntProperty(name="Moments", default=8, min=1, max=50,
                        description="How many of the newest moments to list; a moment is the clips that loaded "
                        "together, after 2 s with none")

    _seen = {"blocks": [], "logging": None}

    def invoke(self, context, event):
        try:
            b = ingame.bin64(context)
            CDANIM_OT_seen_in_game._seen = {"blocks": ingame.read_clips(b), "logging": ingame.logging_clips(b)}
        except (packs.PackError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return context.window_manager.invoke_popup(self, width=620)

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        layout = self.layout
        seen = CDANIM_OT_seen_in_game._seen
        if seen["logging"] is not True:
            row = layout.row()
            row.label(text="The loader is not logging clips; turn it on and restart the game", icon="ERROR")
            row.operator(CDANIM_OT_log_clips.bl_idname, text="Turn on")
        folder = _clip_folder(context.object)
        row = layout.row()
        row.prop(self, "everyone")
        row.prop(self, "blocks")
        if folder is None and not self.everyone:
            layout.label(text="Select an armature from the game to see its clips, or tick All characters")
            return
        can_import = skeleton.is_cd_armature(context.object)
        listed = 0
        for when, gap, clips in reversed(seen["blocks"]):
            shown = [c for c in clips if self.everyone or c.lower().startswith(folder)]
            if not shown:
                continue
            box = layout.box()
            box.label(text=f"{when:%H:%M:%S}, " + (f"after {gap:g} s with no new clip" if gap else "as the game started")
                      + f": {len(shown)} clip{'s' if len(shown) != 1 else ''}", icon="TIME")
            col = box.column(align=True)
            col.enabled = can_import
            col.operator_context = "EXEC_DEFAULT"
            for c in shown[:12]:
                face = "facial" in c.lower()
                op = col.operator(CDANIM_OT_game_clip.bl_idname, text=c.rsplit("/", 1)[-1],
                                  icon="USER" if face else "ACTION")
                op.clip = c
            if len(shown) > 12:
                box.label(text=f"and {len(shown) - 12} more; type a name in Import animation for those")
            listed += 1
            if listed >= self.blocks:
                break
        if not listed:
            layout.label(text="The game's log names no clips" + ("" if self.everyone else " of this skeleton"))


class CDANIM_OT_log_clips(Operator):
    """Turn on clip logging in the CD Animator Loader (LogClips=1 in CDAnimator.ini), so the game's log names each
    clip it plays from its next start"""
    bl_idname = "cd_animator.log_clips"
    bl_label = "Turn on clip logging"
    bl_options = {"REGISTER"}

    def execute(self, context):
        try:
            ingame.log_clips(ingame.bin64(context), True)
        except (ingame.SendError, packs.PackError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        CDANIM_OT_seen_in_game._seen["logging"] = True
        self.report({"INFO"}, "The loader logs clips from the game's next start")
        return {"FINISHED"}


class CDANIM_OT_remove_face(Operator):
    """Take the facial clip off the selected armature's face, so the face goes back to rest, and its voice line out
    of the scene. The clip stays in the file as an action"""
    bl_idname = "cd_animator.remove_face"
    bl_label = "Remove facial clip"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if not (skeleton.is_cd_armature(context.object) and anim.face_action(context.object)):
            cls.poll_message_set("Select an armature playing a facial clip on its face")
            return False
        return True

    def execute(self, context):
        name = anim.face_action(context.object).name
        anim.remove_face(context.object)
        voice.remove(context.scene, context.object)
        self.report({"INFO"}, f"Took {name} off the face")
        return {"FINISHED"}


class CDANIM_PT_panel(bpy.types.Panel):
    bl_label = "CD Animator"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "CD Animator"

    def draw(self, context):
        col = self.layout.column(align=True)
        col.operator(CDANIM_OT_import_pab.bl_idname, text="Import skeleton (.pab)", icon="ARMATURE_DATA")
        col.operator(CDANIM_OT_import_paa.bl_idname, text="Import animation (.paa)", icon="ACTION")
        col.operator(CDANIM_OT_import_pac.bl_idname, text="Import mesh (.pac)", icon="MESH_DATA")
        col.operator(CDANIM_OT_export_paa.bl_idname, text="Export animation (.paa)", icon="EXPORT")
        col.operator(CDANIM_OT_new_clip.bl_idname, text="New clip from a template", icon="ADD")
        col.separator()
        col.label(text="From the game")
        col.operator(creature_browser.CDANIM_OT_creature_browser.bl_idname, icon="VIEWZOOM")
        col.operator(CDANIM_OT_game_skeleton.bl_idname, text="Import skeleton", icon="ARMATURE_DATA")
        col.operator(CDANIM_OT_game_clip.bl_idname, text="Import animation", icon="ACTION")
        col.operator(CDANIM_OT_game_mesh.bl_idname, text="Import mesh", icon="MESH_DATA")
        col.operator(CDANIM_OT_game_character.bl_idname, text="Import character", icon="OUTLINER_OB_ARMATURE")
        col.operator(CDANIM_OT_game_characters.bl_idname, text="Build characters from a list", icon="COMMUNITY")
        col.operator(CDANIM_OT_game_prop.bl_idname, text="Attach weapon or prop", icon="TOOL_SETTINGS")
        col.operator(CDANIM_OT_game_new_clip.bl_idname, text="New clip from a game clip", icon="ADD")
        col.operator(CDANIM_OT_mocap.bl_idname, icon="IMPORT")
        col.operator(CDANIM_OT_retarget.bl_idname, icon="ARMATURE_DATA")
        col.separator()
        col.operator(CDANIM_OT_bake_chains.bl_idname, icon="LINKED")
        col.operator(CDANIM_OT_ik_controls.bl_idname, icon="CON_KINEMATIC")
        col.operator(CDANIM_OT_seat_rider.bl_idname, icon="CONSTRAINT_BONE")
        col.operator(CDANIM_OT_unseat_rider.bl_idname, icon="X")
        col.operator(CDANIM_OT_remove_face.bl_idname, icon="X")
        col.separator()
        col.label(text="In the game")
        row = col.row(align=True)
        row.operator(CDANIM_OT_send_to_game.bl_idname, icon="PLAY")
        row.operator(CDANIM_OT_check_game.bl_idname, text="", icon="FILE_REFRESH")
        col.operator(CDANIM_OT_seen_in_game.bl_idname, icon="VIEWZOOM")
        if _in_game["rows"] is None:
            col.label(text="Check the game to list the clips sent")
        else:
            if _in_game["note"]:
                col.label(text=_in_game["note"], icon="INFO")
            if not _in_game["rows"]:
                col.label(text="No clips in the loader's folder")
            for name, _files, (state, when) in _in_game["rows"]:
                row = col.row(align=True)
                label = {"waiting": "waits for the game to start", "ready": "found, not played yet",
                         "played": f"played {when:%H:%M}" if when else "played"}[state]
                icon = {"waiting": "TIME", "ready": "CHECKMARK", "played": "PLAY"}[state]
                row.label(text=f"{name}: {label}", icon=icon)
                op = row.operator(CDANIM_OT_remove_from_game.bl_idname, text="", icon="X")
                op.name = name
            for chart, leaf, n, there in _in_game.get("charts", []):
                what = "slot" if chart.lower().endswith(actioncharts.BLEND_SUFFIX) else "node"
                text = f"{chart}: {n} {what}{'s' if n != 1 else ''} play {leaf}"
                col.label(text=text if there else text + ", which is not in the folder",
                          icon="NODETREE" if there else "ERROR")
        obj = context.object
        if skeleton.is_cd_armature(obj):
            session = preview.active_session(obj)
            if session is not None:
                box = self.layout.box()
                box.label(text=f"Preview: {session.mode or 'active'}", icon="HIDE_OFF")
                box.operator(preview.CDANIM_OT_preview_end.bl_idname, text="End preview (restore)", icon="LOOP_BACK")
            else:
                box = self.layout.box()
                box.label(text="Preview (reversible)")
                box.operator(preview.CDANIM_OT_preview_isolated.bl_idname,
                             text="Preview active action (isolated)", icon="ACTION")
                box.operator(preview.CDANIM_OT_preview_overlay.bl_idname,
                             text="Overlay preview...", icon="NLA")
                box.operator(preview.CDANIM_OT_preview_nla.bl_idname,
                             text="NLA composition", icon="NLA")
        face = anim.face_action(obj) if skeleton.is_cd_armature(obj) else None
        if face is not None:
            self.layout.label(text=f"Face: {face.name}, {int(face.frame_end)} frames", icon="USER")
        strip = voice.strip_of(context.scene, obj) if skeleton.is_cd_armature(obj) else None
        if strip is not None:
            self.layout.label(text=f"Voice: {strip.get('cd_voice_line', strip.name)}", icon="SPEAKER")
        action = obj.animation_data.action if obj and obj.animation_data else None
        if action is not None and "cd_source" in action:
            box = self.layout.box()
            row = box.row()
            row.label(text=action.name)
            row.operator(inspector.CDANIM_OT_inspect_action.bl_idname, text="", icon="INFO")
            row = box.row()
            row.label(text=f"{int(action.frame_end)} frames, {action.frame_end / anim.FPS:.3f} s")
            row.operator(CDANIM_OT_set_length.bl_idname, text="", icon="PREVIEW_RANGE")
            row.operator(CDANIM_OT_make_loop.bl_idname, text="", icon="FILE_REFRESH")
            row.operator(CDANIM_OT_end_on_idle.bl_idname, text="", icon="ARMATURE_DATA")
            if action.get("cd_lod"):
                box.label(text="LOD clip, keys on 1/5 s ticks", icon="INFO")
                return
            if "cd_template" in action:
                box.label(text="Template: " + os.path.basename(action["cd_template"]))
                plays = _plays(action)
                row = box.row()
                row.label(text=f"Plays in {len(plays)} place{'s' if len(plays) != 1 else ''} in "
                          f"{_files_text({p for p, _n in plays})}" if plays else "Nothing plays it yet")
                row.operator(CDANIM_OT_play_where.bl_idname, text="", icon="NODETREE")
                row = box.row()
                row.label(text=(f"Played on {action['cd_key'].upper()}" + (", looping" if action.get("cd_loop") else "")
                                + (f", {action['cd_face'].replace('_', ' ')}" if action.get("cd_face") else ""))
                          if action.get("cd_key") else "On no key")
                row.operator(CDANIM_OT_play_on_key.bl_idname, text="", icon="EVENT_K")
                if action.get("cd_key") and action.get("cd_sound"):
                    box.label(text=f"{action['cd_sound']} on frame {action.get('cd_sound_frame', 0)}", icon="SPEAKER")
                if action.get("cd_key") and action.get("cd_prop"):
                    box.label(text=f"{action['cd_prop']} in his {action.get('cd_prop_hand', 'RIGHT').lower()} hand",
                              icon="VIEW_PAN")
            m = action.cd_meta
            box.label(text="Events: begin, end (frames), type" if m.loaded else "Events: the template's (no metadata read)")
            row = box.row()
            row.template_list("CDANIM_UL_events", "", m, "events", m, "active_event", rows=3)
            col = row.column(align=True)
            col.operator(CDANIM_OT_event_add.bl_idname, text="", icon="ADD")
            col.operator(CDANIM_OT_event_remove.bl_idname, text="", icon="REMOVE")
            col.operator(CDANIM_OT_tag_footsteps.bl_idname, text="", icon="MOD_DYNAMICPAINT")
            if len(m.phases):
                box.label(text=f"{len(m.phases)} phases, kept as the template has them")


@persistent
def _reseat_on_frame(scene, _depsgraph=None):
    """Keep seated riders on the first transform record of whichever clip is active, so
    switching clips in the Action editor moves the rider too."""
    for obj in scene.objects:
        if not obj.get("cd_seated") or obj.animation_data is None:
            continue
        action = obj.animation_data.action
        name = action.name if action else ""
        if obj.get("cd_seated_action") != name:
            obj["cd_seated_action"] = name
            anim.seat_rider(obj)


def _menu_export(self, context):
    self.layout.operator(CDANIM_OT_export_paa.bl_idname, text="Crimson Desert animation (.paa)")


def _menu_import(self, context):
    self.layout.operator(CDANIM_OT_import_pab.bl_idname, text="Crimson Desert skeleton (.pab)")
    self.layout.operator(CDANIM_OT_import_paa.bl_idname, text="Crimson Desert animation (.paa)")
    self.layout.operator(CDANIM_OT_import_pac.bl_idname, text="Crimson Desert mesh (.pac)")
    self.layout.operator(CDANIM_OT_game_skeleton.bl_idname, text="Crimson Desert skeleton from the game")
    self.layout.operator(CDANIM_OT_game_clip.bl_idname, text="Crimson Desert animation from the game")
    self.layout.operator(CDANIM_OT_game_mesh.bl_idname, text="Crimson Desert mesh from the game")
    self.layout.operator(CDANIM_OT_game_character.bl_idname, text="Crimson Desert character from the game")


_classes = (*creature_browser.CLASSES, *preview.CLASSES, *inspector.CLASSES, CDANIM_AP_prefs, CDANIM_PG_clip, CDANIM_UL_clips, CDANIM_OT_import_pab, CDANIM_OT_import_paa, CDANIM_OT_export_paa, CDANIM_OT_new_clip,
            CDANIM_OT_game_skeleton, CDANIM_OT_game_clip, CDANIM_OT_game_new_clip, CDANIM_OT_game_mesh, CDANIM_OT_import_pac, CDANIM_OT_game_character, CDANIM_OT_game_characters, CDANIM_OT_game_prop, CDANIM_OT_bake_chains, CDANIM_OT_ik_controls,
            CDANIM_OT_set_length, CDANIM_OT_make_loop, CDANIM_OT_end_on_idle, CDANIM_OT_event_add, CDANIM_OT_event_remove, CDANIM_UL_events, CDANIM_OT_tag_footsteps, CDANIM_OT_mocap, CDANIM_OT_retarget,
            CDANIM_OT_seat_rider, CDANIM_OT_unseat_rider, CDANIM_OT_remove_face, CDANIM_OT_send_to_game,
            CDANIM_OT_check_game, CDANIM_OT_remove_from_game, CDANIM_OT_seen_in_game, CDANIM_OT_log_clips,
            CDANIM_PG_use, CDANIM_UL_uses, CDANIM_OT_play_where, CDANIM_OT_play_on_key,
            CDANIM_PT_panel)


def register():
    meta.register()
    preview.register()
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.TOPBAR_MT_file_import.append(_menu_import)
    bpy.types.TOPBAR_MT_file_export.append(_menu_export)
    bpy.app.handlers.frame_change_pre.append(_reseat_on_frame)


def unregister():
    preview.unregister()
    if _reseat_on_frame in bpy.app.handlers.frame_change_pre:
        bpy.app.handlers.frame_change_pre.remove(_reseat_on_frame)
    bpy.types.TOPBAR_MT_file_export.remove(_menu_export)
    bpy.types.TOPBAR_MT_file_import.remove(_menu_import)
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
    meta.unregister()
