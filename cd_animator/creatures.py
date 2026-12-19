"""CharacterInfo catalog and animation references for the Creature Browser."""

import struct
from collections import defaultdict
from dataclasses import dataclass, field
from xml.etree.ElementTree import ParseError as XMLParseError

from . import actioncharts, packs
from .formats import motionblend, paa, paa_codec, paac, paz, staticinfo

_UNREADABLE = (ValueError, SyntaxError, OSError, struct.error, KeyError, paac.ParseError,
               actioncharts.ChartError, XMLParseError, packs.PackError)


@dataclass(frozen=True)
class Record:
    source: str
    row: staticinfo.TableRecord

    @property
    def key(self):
        return self.row.key

    @property
    def name(self):
        return self.row.name

    @property
    def label(self):
        return self.source if self.source == packs.BASE else f"DLC ({self.source})"


@dataclass(frozen=True)
class Details:
    appearance: str | None
    description: str | None
    skeleton: str | None
    model: packs.Character | None
    packages: tuple
    issues: tuple


@dataclass(frozen=True)
class ClipCheck:
    status: str
    tracks: int = 0
    matched: int = 0
    unknown: int = 0
    declared: str = ""
    reason: str = ""


@dataclass(frozen=True)
class Animations:
    clips: dict                   # rig-compatible clip -> tuple of referencing chart/blend paths
    issues: tuple
    references: dict = field(default_factory=dict)  # all referenced clip -> tuple origins
    direct_all: tuple = ()
    inherited_all: tuple = ()
    direct: tuple = ()            # rig-compatible direct references
    inherited: tuple = ()         # rig-compatible inherited references
    rejected: dict = field(default_factory=dict)    # non-compatible clip -> ClipCheck

    @property
    def raw_total(self):
        return len(self.references)


class Catalog:
    def __init__(self, idx):
        self.idx = idx
        self.records = {}
        self.issues = []
        for source in (packs.BASE, *idx.dlc_table_indexes()):
            try:
                rows = idx.table_records("characterinfo", source)
            except _UNREADABLE as exc:
                self.issues.append(f"{source} CharacterInfo: {exc}")
                continue
            self.records.update(((source, r.key), Record(source, r)) for r in rows.values())
        self.by_name = sorted(self.records.values(), key=lambda r: (r.name.casefold(), r.key, r.source))
        self._by_key = defaultdict(list)
        for record in self.records.values():
            self._by_key[str(record.key)].append(record)
        self._details = {}
        self._animations = {}
        self._animations_raw = {}
        self._clip_errors = {}
        self._models = {}
        self._asset_hashes = (defaultdict(set), defaultdict(set), defaultdict(set))
        descriptions, appearances, skeletons = self._asset_hashes
        for path in idx.by_path:
            if path.startswith(packs.DESCRIPTIONS) and path.endswith(".xml"):
                descriptions[packs._name_hash(path.rsplit("/", 1)[-1][:-4])].add(path)
            elif path.startswith(packs.APPEARANCE) and path.endswith(".app_xml"):
                appearances[packs._name_hash(path)].add(path)
            elif path.endswith(".pab"):
                skeletons[packs._name_hash(path)].add(path)
        try:
            self._packages = actioncharts.character_packages(idx)
        except _UNREADABLE as exc:
            self._packages = {}
            self.issues.append(f"Action package registry: {exc}")

    def search(self, text):
        text = text.strip().casefold()
        if text.isascii() and text.isdecimal():
            return self._by_key.get(text.lstrip("0") or "0", [])
        words = text.split()
        return [r for r in self.by_name if all(word in r.name.casefold() for word in words)]

    def details(self, record):
        key = (record.source, record.key)
        if key not in self._details:
            self._details[key] = self._resolve(record)
        return self._details[key]

    def _resolve(self, record):
        descriptions, appearances, skeletons = self._asset_hashes
        row = record.row
        issues = []
        files = staticinfo.character_files(row.data, appearances.__contains__, skeletons.__contains__)
        description = appearance = skeleton = model = None

        def find(mapping, value, label):
            paths = mapping.get(value, ())
            if len(paths) == 1:
                return next(iter(paths))
            if paths or value != staticinfo.EMPTY:
                issues.append(f"{label} hash {value:08X}: {'ambiguous' if paths else 'not in the asset index'}")
            return None

        if files:
            description = find(descriptions, files[0], "Description")
            appearance = find(appearances, files[1], "Appearance")
            skeleton = find(skeletons, files[2], "Skeleton")
        else:
            issues.append("CharacterInfo appearance and skeleton could not be resolved in the asset index")
        if appearance:
            appearance = appearance[len(packs.APPEARANCE):-8]
            if appearance not in self._models:
                try:
                    self._models[appearance] = packs.character(self.idx, appearance)
                except _UNREADABLE as exc:
                    self._models[appearance] = str(exc)
            found = self._models[appearance]
            if isinstance(found, str):
                issues.append(f"Appearance: {found}")
            else:
                model = found
                if skeleton and model.skeleton + ".pab" != skeleton:
                    issues.append(f"Skeleton differs: the body prefab names {model.skeleton}.pab")
                issues.extend(f"Missing prefab: {name}" for name in model.missing)
                issues.extend(f"Missing mesh: {path}.pac" for _, path in model.parts
                              if path + ".pac" not in self.idx.by_path)
        packages = []
        hashes = staticinfo.character_packages(row.data, self._packages.__contains__, named_header=row.named_header)
        for value in dict.fromkeys(h for h in hashes if h is not None):
            matches = self._packages[value]
            if len(matches) == 1:
                packages.append(matches[0])
            else:
                issues.append(f"Ambiguous action package hash {value:08X}")
        if not packages:
            issues.append("No action package resolved from CharacterInfo")
        return Details(appearance, description, skeleton, model, tuple(packages), tuple(issues))

    def _skeleton(self, details):
        if details.model is not None:
            return details.model.skeleton
        return (details.skeleton or "").removesuffix(".pab") or None

    def animations(self, details):
        roots = tuple(dict.fromkeys(chart for _, charts in details.packages for _, chart in charts))
        skeleton = self._skeleton(details)
        key = (roots, skeleton)
        if key not in self._animations:
            self._animations[key] = resolve_animations(self.idx, roots, skeleton)
        return self._animations[key]

    def candidates(self, details):
        skeleton = self._skeleton(details)
        if not skeleton or not skeleton.startswith(packs.MODEL):
            return []
        folder = skeleton[len(packs.MODEL):].rpartition("/")[0]
        if not folder:
            return []
        explicit = self.animations(details).references
        return [n for n in packs.clips_for(self.idx, skeleton)
                if n.startswith(folder + "/") and n not in explicit]

    def clip_error(self, name):
        """Check that a selected clip decodes."""
        if name not in self._clip_errors:
            try:
                data = actioncharts.game_bytes(self.idx, packs.MOTION + name + ".paa")
                paa_codec.decode_file(data)
                self._clip_errors[name] = ""
            except _UNREADABLE as exc:
                self._clip_errors[name] = f"Unreadable animation: {exc}"
        return self._clip_errors[name]


def catalog(idx):
    if getattr(idx, "_creature_catalog", None) is None:
        idx._creature_catalog = Catalog(idx)
    return idx._creature_catalog


def _rig_hashes(idx, skeleton):
    cache = getattr(idx, "_creature_rig_hashes", None)
    if cache is None:
        cache = idx._creature_rig_hashes = {}
    if skeleton not in cache:
        entry = idx.by_path.get(skeleton + ".pab")
        try:
            bones = paa.read_pab(paz.read(entry)).bones if entry is not None else ()
            cache[skeleton] = frozenset(paa_codec.bone_hash(b.name) for b in bones)
        except _UNREADABLE:
            cache[skeleton] = None
    return cache[skeleton]


_MISSING = object()


def _cached_parse(idx, attr, path, parse):
    """Cache one parsed chart/blend per pack index, including failures.

    The Creature Browser's graph resolution and the metadata provenance
    resolver share these caches, so selecting a record does not parse the
    same charts and blends twice.
    """
    cache = getattr(idx, attr, None)
    if cache is None:
        cache = setattr(idx, attr, {}) or getattr(idx, attr)
    cached = cache.get(path, _MISSING)
    if cached is _MISSING:
        try:
            cached = parse(actioncharts.game_bytes(idx, path))
        except Exception as exc:  # preserve the original failure for callers
            cached = exc
        cache[path] = cached
    if isinstance(cached, Exception):
        raise cached
    return cached


def cached_chart(idx, path):
    return _cached_parse(idx, "_creature_chart_cache", path, paac.Chart.parse)


def cached_blend(idx, path):
    return _cached_parse(idx, "_creature_blend_cache", path, motionblend.parse)


def _check_clip(idx, name, skeleton, rig_hashes):
    """Check keyed track hashes, then reject an existing declared skeleton that differs."""
    cache = getattr(idx, "_creature_clip_check_cache", None)
    if cache is None:
        cache = idx._creature_clip_check_cache = {}
    key = (skeleton, name)
    if key in cache:
        return cache[key]
    entry = idx.by_path.get(packs.MOTION + name + ".paa")
    if entry is None:
        result = ClipCheck("missing", reason="animation is not in the pack index")
        cache[key] = result
        return result
    try:
        _header, skeleton_name, tracks = paa_codec.read_track_headers(paz.read(entry))
    except _UNREADABLE as exc:
        result = ClipCheck("unreadable", reason=str(exc))
        cache[key] = result
        return result
    keyed = [bone_hash for bone_hash, keys in tracks if keys]
    if not keyed:
        result = ClipCheck("empty", reason="no keyed bone tracks")
        cache[key] = result
        return result
    unknown = sum(bone_hash not in rig_hashes for bone_hash in keyed)
    if unknown:
        result = ClipCheck("rejected", len(keyed), len(keyed) - unknown, unknown,
                           reason=f"{unknown}/{len(keyed)} tracks not in rig")
        cache[key] = result
        return result
    declared = ""
    if skeleton_name:
        declared = skeleton_name.decode("utf-8", "replace").strip().lower().replace("\\", "/")
        if declared and not declared.startswith(packs.MODEL):
            candidate = packs.MODEL + declared
            declared = candidate if candidate in idx.by_path else declared
    if declared and declared in idx.by_path and declared != skeleton + ".pab":
        result = ClipCheck("rejected", len(keyed), len(keyed), 0, declared,
                           f"animation declares a different skeleton: {declared}")
    else:
        result = ClipCheck("compatible", len(keyed), len(keyed), 0, declared)
    cache[key] = result
    return result


def resolve_animations(idx, roots, skeleton=None):
    """Follow node indexes, blend tables and chart includes, and validate
    keyed bone tracks against `skeleton` when it is provided."""
    references = defaultdict(set)
    chart_clips = {}
    issues = set()
    active, visited = set(), set()
    def root_chart(path):
        path = actioncharts.normalized_path(path)
        return path if path.endswith(actioncharts.SUFFIX) else actioncharts.chart_path(path)

    roots = tuple(dict.fromkeys(root_chart(path) for path in roots))
    stack = [(path, False) for path in reversed(roots)]

    while stack:
        path, exiting = stack.pop()
        if exiting:
            active.remove(path)
            visited.add(path)
            continue
        if path in visited:
            continue
        if path in active:
            issues.add(f"Circular chart include: {path}")
            continue
        if actioncharts.is_blend(path):
            visited.add(path)
            if path not in idx.by_path:
                issues.add(f"Missing motion blend: {path}")
                continue
            try:
                blend = cached_blend(idx, path)
                names = [name.decode("ascii") for name in blend.root.values.get("_animationFileNames", [])]
            except _UNREADABLE as exc:
                issues.add(f"Unreadable motion blend {path}: {exc}")
                continue
            for raw in filter(None, names):
                name = actioncharts.clip_name(raw)
                if name and packs.MOTION + name + ".paa" in idx.by_path:
                    references[name].add(path)
                else:
                    issues.add(f"Missing or invalid animation {raw!r} in {path}")
            continue
        if path not in idx.by_path:
            issues.add(f"Missing action chart: {path}")
            visited.add(path)
            continue
        try:
            chart = cached_chart(idx, path)
        except _UNREADABLE as exc:
            issues.add(f"Unreadable action chart {path}: {exc}")
            visited.add(path)
            continue
        active.add(path)
        stack.append((path, True))
        clips = set()
        children = []
        for node in chart.nodes:
            raw = chart.anim_path(node)
            name = actioncharts.clip_name(raw) if raw else None
            if name and packs.MOTION + name + ".paa" in idx.by_path:
                clips.add(name)
                references[name].add(path)
            elif raw or (node.header.anim_index >= len(chart.strings[1]) and node.header.anim_index != 0xFFFF):
                issues.add(f"Missing or invalid animation {raw!r} in {path}")
            for raw_blend in filter(None, chart.blend_paths(node)):
                blend_path = actioncharts.normalized_path(raw_blend)
                if not blend_path.startswith(actioncharts.BLENDS):
                    blend_path = actioncharts.BLENDS + blend_path.removeprefix("motionblending/")
                if not blend_path.endswith(actioncharts.BLEND_SUFFIX):
                    blend_path += actioncharts.BLEND_SUFFIX
                children.append(blend_path)
            for index in (node.header.blend_index_a, node.header.blend_index_b):
                if index >= len(chart.strings[5]) and index != 0xFFFF:
                    issues.add(f"Invalid motion blend index {index} in {path}")
        for index in chart.include_names:
            if index < len(chart.strings[0]) and chart.strings[0][index]:
                children.append(actioncharts.chart_path(chart.strings[0][index]))
            else:
                issues.add(f"Invalid include index {index} in {path}")
        chart_clips[path] = clips
        stack.extend((child, False) for child in reversed(dict.fromkeys(children)))

    root_clips = set().union(*(chart_clips.get(root, set()) for root in roots)) if roots else set()
    direct_all = tuple(sorted(root_clips))
    inherited_all = tuple(sorted(set(references) - root_clips))
    all_references = {name: tuple(sorted(src)) for name, src in sorted(references.items())}
    issues = tuple(sorted(issues))
    if skeleton is None:
        return Animations(all_references, issues, references=all_references,
                          direct_all=direct_all, inherited_all=inherited_all,
                          direct=direct_all, inherited=inherited_all)
    rig_hashes = _rig_hashes(idx, skeleton)
    if not rig_hashes:
        problems = (*issues, f"Skeleton {skeleton}.pab has no readable bones")
        return Animations({}, problems, references=all_references,
                          direct_all=direct_all, inherited_all=inherited_all)
    compatible, rejected = {}, {}
    for name in sorted(all_references):
        check = _check_clip(idx, name, skeleton, rig_hashes)
        if check.status == "compatible":
            compatible[name] = all_references[name]
        else:
            rejected[name] = check
    direct = tuple(name for name in direct_all if name in compatible)
    inherited = tuple(name for name in inherited_all if name in compatible)
    return Animations(compatible, issues, references=all_references,
                      direct_all=direct_all, inherited_all=inherited_all,
                      direct=direct, inherited=inherited, rejected=rejected)
