"""Blender dialog for the CharacterInfo catalog and tracked animation import."""

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, IntProperty, StringProperty
from bpy.types import Operator, PropertyGroup, UIList

from . import batch, clipdata, creatures, packs, skeleton

RECORD_PREVIEW = 250
CLIP_PREVIEW = 1000
_active_browser = None
_scheduling_suspended = False


def _selected(items, index):
    return items[index] if 0 <= index < len(items) else None


def _current(op, context):
    catalog = creatures.catalog(packs.index(context))
    item = _selected(op.records, op.record_index)
    record = catalog.records.get((item.source, int(item.path))) if item else None
    return catalog, record


def apply_selection(browser, action):
    """Apply a bulk selection action to the filter's current rows, clearing hidden choices.

    DIRECT and INHERITED select only that kind; INVERT complements the visible
    list. This makes the result exact even when a previous filter hid checks.
    """
    rows = list(browser.clips)
    if action == "SELECT":
        value = lambda row: True
    elif action == "DESELECT":
        value = lambda row: False
    elif action == "DIRECT":
        value = lambda row: row.kind == "Direct"
    elif action == "INHERITED":
        value = lambda row: row.kind == "Inherited"
    elif action == "INVERT":
        value = lambda row: not row.chosen
    else:
        return
    for row in rows:
        row.chosen = bool(value(row))
    browser._choices = {row.path: row.chosen for row in rows}


def select_rows(browser, value):
    """Compatibility helper: check or uncheck the current filtered list."""
    apply_selection(browser, "SELECT" if value else "DESELECT")


def _checked_paths(browser):
    """All selections for this record, including rows hidden by the current filter."""
    choices = {path: True for path, value in getattr(browser, "_choices", {}).items() if value}
    choices.update({item.path: item.chosen for item in browser.clips if item.chosen})
    for item in browser.clips:
        if not item.chosen:
            choices.pop(item.path, None)
    return sorted(choices)


def import_paths(browser):
    """Checked rows, or the first animation in the filtered list when none are checked."""
    checked = _checked_paths(browser)
    if checked:
        return checked
    first = _selected(browser.clips, 0)
    return [first.path] if first is not None else []


_timers = {}


def _redraw():
    try:
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
    except (AttributeError, ReferenceError, RuntimeError):
        pass


def _cancel_timer(kind):
    fn = _timers.pop(kind, None)
    if fn is not None:
        try:
            if bpy.app.timers.is_registered(fn):
                bpy.app.timers.unregister(fn)
        except (ReferenceError, RuntimeError, ValueError):
            pass


def _cancel_timers():
    for kind in list(_timers):
        _cancel_timer(kind)


def _schedule(kind, delay):
    if _active_browser is None:
        return
    _cancel_timer(kind)

    def run():
        if _timers.get(kind) is not run:
            return None
        _timers.pop(kind, None)
        op = _active_browser
        if op is None:
            return None
        try:
            if kind == "records":
                _apply_records(op, bpy.context)
            else:
                _apply_clips(op, bpy.context)
            _redraw()
        except (ReferenceError, RuntimeError):
            pass
        return None

    _timers[kind] = run
    bpy.app.timers.register(run, first_interval=delay)


def _request_records(op, context):
    if not _scheduling_suspended:
        _schedule("records", 0.30)


def _request_clips(op, context):
    if not _scheduling_suspended:
        _schedule("clips", 0.18)


def _record_changed(op, context):
    if not _scheduling_suspended:
        _schedule("clips", 0.02)


def _view_changed(op, context):
    if not _scheduling_suspended:
        _schedule("clips", 0.02)


def _apply_clips(op, context):
    catalog, record = _current(op, context)
    identity = (record.source, record.key) if record is not None else None
    if getattr(op, "_choice_record", None) != identity:
        op._choices = {}
        op._choice_record = identity
    else:
        choices = dict(getattr(op, "_choices", {}))
        choices.update({item.path: item.chosen for item in op.clips})
        op._choices = choices
    op.clips.clear()
    op.issues.clear()
    op.clip_index = -1
    op.issue_index = 0
    if record is None:
        op.clip_count = 0
        return
    details = catalog.details(record)
    animations = catalog.animations(details)
    names = list(animations.clips) if op.clip_view == "EXPLICIT" else catalog.candidates(details)
    words = op.clip_query.strip().lower().replace("\\", "/").split()
    matches = [path for path in names if all(word in path for word in words)]
    op.clip_count = len(matches)
    direct = set(animations.direct)
    for path in matches[:CLIP_PREVIEW]:
        row = op.clips.add()
        row.name = path.rsplit("/", 1)[-1]
        row.path = path
        if op.clip_view == "EXPLICIT":
            row.kind = "Direct" if path in direct else "Inherited"
        else:
            row.kind = "Candidate"
        row.chosen = op._choices.get(path, False)
    for message in (*catalog.issues, *details.issues, *animations.issues):
        op.issues.add().name = message


def _apply_records(op, context):
    global _scheduling_suspended
    previous = _selected(op.records, op.record_index)
    previous_key = (previous.source, int(previous.path)) if previous is not None else None
    op.records.clear()
    op.error = ""
    try:
        catalog = creatures.catalog(packs.index(context))
    except (packs.PackError, OSError, ValueError) as exc:
        op.error = str(exc)
        op.clips.clear()
        op.issues.clear()
        op.record_count = op.clip_count = 0
        was = _scheduling_suspended
        _scheduling_suspended = True
        try:
            op.record_index = -1
        finally:
            _scheduling_suspended = was
        return
    matches = catalog.search(op.query)
    op.record_count = len(matches)
    for record in matches[:RECORD_PREVIEW]:
        row = op.records.add()
        row.name = record.name
        row.path = str(record.key)
        row.source = record.source
    target = -1
    if previous_key is not None:
        for index, row in enumerate(op.records):
            if (row.source, int(row.path)) == previous_key:
                target = index
                break
    if target < 0 and len(matches) == 1 and len(op.records) == 1:
        target = 0
    was = _scheduling_suspended
    _scheduling_suspended = True
    try:
        op.record_index = target
    finally:
        _scheduling_suspended = was
    _apply_clips(op, context)


class CDANIM_PG_creature_browser_row(PropertyGroup):
    path: StringProperty()
    source: StringProperty()
    kind: StringProperty()
    chosen: BoolProperty(name="Import", default=False)


class CDANIM_UL_creature_browser_rows(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        if active_propname == "clip_index":
            row.prop(item, "chosen", text="")
        row.label(text=item.name)
        detail = row.row()
        detail.alignment = "RIGHT"
        detail.active = False
        if item.source:
            source = item.source if item.source == packs.BASE else f"DLC ({item.source})"
            detail.label(text=f"{item.path} · {source}")
        elif item.path:
            text = item.path.rpartition("/")[0]
            if item.kind:
                text = f"{item.kind} · {text}"
            detail.label(text=text)


class CDANIM_OT_creature_selection(Operator):
    """Select animations currently listed in the Creature Browser by kind or invert them"""

    bl_idname = "cd_animator.creature_selection"
    bl_label = "Select animations"
    bl_options = {"INTERNAL"}

    action: EnumProperty(name="Selection", default="SELECT", options={"HIDDEN", "SKIP_SAVE"}, items=(
        ("SELECT", "Select all", "Check every animation in the current filtered list"),
        ("DESELECT", "Deselect all", "Uncheck every animation in the current filtered list"),
        ("DIRECT", "Select All Direct", "Check only direct references in the current filtered list"),
        ("INHERITED", "Select All Inherited", "Check only inherited references in the current filtered list"),
        ("INVERT", "Invert Selection", "Toggle the checked state of the current filtered list"),
    ))

    def execute(self, context):
        if _active_browser is None:
            return {"CANCELLED"}
        apply_selection(_active_browser, self.action)
        if context.area is not None:
            context.area.tag_redraw()
        return {"FINISHED"}


class CDANIM_OT_creature_import(Operator):
    """Import checked Creature Browser clips as independent actions using the existing importer"""

    bl_idname = "cd_animator.creature_import"
    bl_label = "Import selected animations"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    creature_source: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    creature_key: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    clips: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        if not skeleton.is_cd_armature(context.object):
            cls.poll_message_set("Select a CD Animator armature first")
            return False
        return True

    def execute(self, context):
        obj = context.object
        try:
            idx = packs.index(context)
            catalog = creatures.catalog(idx)
            record = catalog.records.get((self.creature_source, int(self.creature_key)))
            if record is None:
                raise packs.PackError("The Creature Browser record is no longer available")
            details = catalog.details(record)
            if details.model is None or obj.get("cd_game_path") != details.model.skeleton:
                raise packs.PackError("Select an armature imported with this creature's skeleton")
            names = [line.strip() for line in self.clips.splitlines() if line.strip() and line.strip() in idx.clips]
            if not names:
                self.report({"WARNING"}, "No checked animations to import")
                return {"CANCELLED"}
            result = batch.import_clips(context, obj, idx, names)
            actions = result.get("actions", {})
            if actions:
                clipdata.attach_record_provenance(actions, idx, catalog, record)
        except (packs.PackError, OSError, ValueError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        level = "WARNING" if result["failed"] or result["warnings"] else "INFO"
        self.report({level}, result["summary"] + " | See Text Editor report")
        return {"FINISHED"}


class CDANIM_OT_creature_browser(Operator):
    """Find creatures by CharacterInfo record and browse compatible animations and assets"""

    bl_idname = "cd_animator.creature_browser"
    bl_label = "Creature Browser"
    bl_options = {"INTERNAL"}

    query: StringProperty(name="Record name or key", default="animal", update=_request_records,
                          options={"TEXTEDIT_UPDATE", "SKIP_SAVE"})
    clip_view: EnumProperty(name="Animations", items=[
        ("EXPLICIT", "Referenced",
         "Track-compatible clips referenced by the action package or inherited through included charts and blends"),
        ("CANDIDATES", "Folder candidates",
         "Other clips in the rig's motion folder; not declared by the package and not rig-validated"),
    ], update=_view_changed, options={"SKIP_SAVE"})
    clip_query: StringProperty(name="Find animation", update=_request_clips, options={"TEXTEDIT_UPDATE", "SKIP_SAVE"})
    show_issues: BoolProperty(name="Show reference diagnostics", options={"SKIP_SAVE"})
    records: CollectionProperty(type=CDANIM_PG_creature_browser_row)
    clips: CollectionProperty(type=CDANIM_PG_creature_browser_row)
    issues: CollectionProperty(type=CDANIM_PG_creature_browser_row)
    record_index: IntProperty(default=-1, update=_record_changed)
    clip_index: IntProperty(default=-1)
    issue_index: IntProperty()
    record_count: IntProperty()
    clip_count: IntProperty()
    error: StringProperty()

    def invoke(self, context, event):
        global _active_browser, _scheduling_suspended
        _active_browser = self
        _scheduling_suspended = True
        try:
            _apply_records(self, context)
        finally:
            _scheduling_suspended = False
        if self.error:
            _active_browser = None
            self.report({"ERROR"}, self.error)
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=820)

    def check(self, context):
        return True

    def execute(self, context):
        global _active_browser
        _cancel_timers()
        _active_browser = None
        return {"FINISHED"}

    def cancel(self, context):
        global _active_browser
        _cancel_timers()
        _active_browser = None

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "query")
        if self.error:
            layout.label(text=self.error, icon="ERROR")
            return
        layout.template_list("CDANIM_UL_creature_browser_rows", "records", self, "records", self, "record_index", rows=5)
        layout.label(text=self._preview("records", self.record_count, RECORD_PREVIEW))
        catalog, record = _current(self, context)
        if record is None:
            layout.label(text="Select a record to inspect its assets and animations.", icon="INFO")
            for message in catalog.issues:
                layout.label(text=message, icon="ERROR")
            return

        details = catalog.details(record)
        model = details.model
        box = layout.box()
        box.label(text=f"{record.name}  ·  {record.key}  ·  {record.label}")
        box.label(text=f"Appearance: {details.appearance or 'unresolved'}")
        rig = (details.skeleton or (model.skeleton + ".pab" if model else "")).rsplit("/", 1)[-1]
        box.label(text=f"Skeleton: {rig or 'unresolved'}", icon="ARMATURE_DATA")
        names = ", ".join(name for name, _ in details.packages)
        box.label(text=f"Action package: {names or 'unresolved'}", icon="NODETREE")
        if model:
            box.label(text=f"{len(model.prefabs)} prefabs · {len(model.parts)} meshes · {len(model.variations)} variations")
        if record.source != packs.BASE:
            box.label(text="DLC record; assets resolved against the base index.", icon="INFO")

        animations = catalog.animations(details)
        layout.prop(self, "clip_view", expand=True)
        if self.clip_view == "EXPLICIT":
            layout.label(text=f"{len(animations.clips):,} compatible of {animations.raw_total:,} referenced clips")
            layout.label(text=f"{len(animations.direct):,} direct · {len(animations.inherited):,} inherited · "
                              f"{len(animations.rejected):,} excluded by validation")
        layout.prop(self, "clip_query")
        layout.template_list("CDANIM_UL_creature_browser_rows", "clips", self, "clips", self, "clip_index", rows=7)
        layout.label(text=self._preview("matching animations", self.clip_count, CLIP_PREVIEW))
        selected = _selected(self.clips, self.clip_index)
        error = ""
        if selected:
            layout.label(text=selected.path + ".paa")
            if self.clip_view == "EXPLICIT":
                sources = animations.clips.get(selected.path, ())
                summary = ", ".join(path.rsplit("/", 1)[-1] for path in sources[:3])
                more = f" (+{len(sources) - 3})" if len(sources) > 3 else ""
                layout.label(text=f"{selected.kind} · referenced by {summary}{more}")
            else:
                layout.label(text="Motion-folder candidate; rig compatibility is unverified.", icon="INFO")
            error = catalog.clip_error(selected.path)
            if error:
                layout.label(text=error, icon="ERROR")

        if self.issues:
            layout.prop(self, "show_issues", text=f"Show {len(self.issues)} diagnostics")
            if self.show_issues:
                layout.template_list("CDANIM_UL_creature_browser_rows", "issues", self, "issues",
                                     self, "issue_index", rows=4)

        checked = _checked_paths(self)
        clips_to_import = import_paths(self)
        if self.clips:
            row = layout.row(align=True)
            row.operator_context = "EXEC_DEFAULT"
            op = row.operator(CDANIM_OT_creature_selection.bl_idname, text="Select all")
            op.action = "SELECT"
            op = row.operator(CDANIM_OT_creature_selection.bl_idname, text="Deselect all")
            op.action = "DESELECT"
            extra = layout.row(align=True)
            extra.operator_context = "EXEC_DEFAULT"
            op = extra.operator(CDANIM_OT_creature_selection.bl_idname, text="Select All Direct")
            op.action = "DIRECT"
            op = extra.operator(CDANIM_OT_creature_selection.bl_idname, text="Select All Inherited")
            op.action = "INHERITED"
            op = extra.operator(CDANIM_OT_creature_selection.bl_idname, text="Invert Selection")
            op.action = "INVERT"
            layout.label(text=f"{len(checked)} animation{'s' if len(checked) != 1 else ''} checked")
        import_row = layout.row(align=True)
        import_row.operator_context = "INVOKE_DEFAULT"
        if model:
            self._import_button(import_row, record, details.appearance, clips_to_import)
        obj = context.object
        if clips_to_import and model and skeleton.is_cd_armature(obj) and obj.get("cd_game_path") == model.skeleton:
            batch_row = layout.row(align=True)
            batch_row.operator_context = "EXEC_DEFAULT"
            label = (f"Import {len(clips_to_import)} selected" if checked
                     else "Import first animation")
            op = batch_row.operator(CDANIM_OT_creature_import.bl_idname, text=label, icon="ACTION")
            op.creature_source = record.source
            op.creature_key = str(record.key)
            op.clips = "\n".join(clips_to_import)

    @staticmethod
    def _preview(noun, count, limit):
        shown = f" (showing the first {limit:,}; narrow the search)" if count > limit else ""
        return f"{count:,} {noun}{shown}"

    @staticmethod
    def _import_button(layout, record, appearance, clips):
        op = layout.operator("cd_animator.game_character", text="Import character", icon="IMPORT")
        op.character = appearance
        op.creature_source = record.source
        op.creature_key = str(record.key)
        op.creature_clips = "\n".join(clips)


CLASSES = (CDANIM_PG_creature_browser_row, CDANIM_UL_creature_browser_rows,
           CDANIM_OT_creature_selection, CDANIM_OT_creature_import, CDANIM_OT_creature_browser)
