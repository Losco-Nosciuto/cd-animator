"""The game's own files, read from its packs instead of from unpacked copies.

The game folder comes from the add-on's preferences, or from Steam's library
list when that is empty. The index of groups 0008 (the data tables of
characters and items), 0009 (clips, skeletons, meshes, their materials and
textures, characters' appearances and prefabs, blends) and 0010 (clip
metadata, action charts) is read once per session, about 3 seconds. Files taken from the packs are written to a cache in Blender's
user folder: a clip, its LOD and its metadata side by side, so the importer
and exporter find them as they would unpacked copies, and the cached clip
stays the template its action is written against.
"""

import hashlib
import heapq
import os
import re
from dataclasses import dataclass
from pathlib import Path

import bpy

from .formats import paz

GROUPS = {"0008": {"staticinfoheader", "staticinfobody"},
          "0009": {"paa", "pab", "pabc", "pac", "pac_xml", "dds", "app_xml", "prefab", "prefabdata_xml",
                   "motionblending", "xml"},
          "0010": {"paa_metabin", "paac", "xml"}}
MOTION = "character/motion/"
MOTION_LOD = "character/motion/motion_lod__/"
ANIMMETA = "actionchart/bin__/animmeta/"
MODEL = "character/model/"
MODEL_PROPERTY = "character/modelproperty/"
APPEARANCE = "character/appearance/"
PREFAB = "character/bin__/prefab/"
VARIATION = "character/binary/skeletonvariation/"
SOCKETS = "character/descriptors/socketbonedata/"
DESCRIPTIONS = "character/descriptors/characterdescription/"
TABLES = "gamedata/binarystaticinfo__/bin/"
BASE = "Base"
GAME = "Crimson Desert"


class PackError(Exception):
    pass


def _steam_libraries():
    roots = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            roots.append(winreg.QueryValueEx(k, "SteamPath")[0])
    except (ImportError, OSError):
        pass
    roots += [r"C:\Program Files (x86)\Steam", os.path.expanduser("~/.steam/steam")]
    found = []
    for root in roots:
        found.append(root)
        vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
        try:
            with open(vdf, encoding="utf-8", errors="replace") as f:
                found += [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
        except OSError:
            pass
    return found


def find_game():
    """The game folder from Steam's libraries, or None."""
    for lib in _steam_libraries():
        folder = os.path.join(lib, "steamapps", "common", GAME)
        if os.path.isfile(os.path.join(folder, "0009", "0.pamt")):
            return folder
    return None


def game_folder(context=None):
    prefs = None
    try:
        prefs = (context or bpy.context).preferences.addons[__package__].preferences
    except (KeyError, AttributeError):
        pass
    folder = getattr(prefs, "game_folder", "") if prefs else ""
    folder = bpy.path.abspath(folder) if folder else find_game()
    if not folder or not os.path.isfile(os.path.join(folder, "0009", "0.pamt")):
        raise PackError("Crimson Desert's folder was not found; set it in the add-on's preferences")
    return folder


class Index:
    def __init__(self, folder):
        self.folder = folder
        self.by_path = {}
        for group, keep in GROUPS.items():
            for e in paz.read_index(os.path.join(folder, group, "0.pamt"), keep):
                self.by_path[e.path.lower()] = e
        # Since exe 1.0.0.3479 the lip sync clips are in the voice group of
        # their language (0005 Korean, 0006 English, 0035 Chinese on this
        # install), so only installed languages have them.
        for group in _other_groups(folder):
            for e in paz.read_index(os.path.join(folder, group, "0.pamt"), {"paa", "paa_metabin"}):
                p = e.path.lower()
                if p.startswith(MOTION):
                    self.by_path[p] = e
        # Clips by their path under character/motion/, without .paa; LODs left out.
        self.clips = sorted(p[len(MOTION):-4] for p in self.by_path
                            if p.startswith(MOTION) and not p.startswith(MOTION_LOD) and p.endswith(".paa"))
        self.skeletons = sorted(p[:-4] for p in self.by_path if p.endswith(".pab"))
        self.meshes = sorted(p[:-4] for p in self.by_path if p.endswith(".pac"))
        # Characters by their path under character/appearance/, without .app_xml.
        self.appearances = sorted(p[len(APPEARANCE):-8] for p in self.by_path
                                  if p.startswith(APPEARANCE) and p.endswith(".app_xml"))
        # Prefabs and their data files by name; a few names repeat, and the first is kept.
        self.prefabs, self.prefab_data = {}, {}
        for p in sorted(self.by_path):
            if p.startswith(PREFAB) and p.endswith(".prefab"):
                self.prefabs.setdefault(p.rsplit("/", 1)[-1][:-7], p)
            elif p.endswith(".prefabdata_xml"):
                self.prefab_data.setdefault(p.rsplit("/", 1)[-1][:-15], p)
        self._bone_hashes = None
        self._clips_by_folder = {}
        self._sockets = {}
        self._part_rules = {}
        self._tables = {}
        self._table_rows = {}
        self._gear = {}
        self.stamp = _stamp(folder)

    def table(self, name):
        """{key: record bytes} of data table `name`, such as iteminfo, in
        the header's order (formats/staticinfo.py)."""
        if name not in self._tables:
            self._tables[name] = {key: row.data for key, row in self.table_records(name).items()}
        return self._tables[name]

    def table_records(self, name, source=BASE):
        """StaticInfo rows by real key, retaining the names stored in the header or body."""
        key = (source, name)
        if key not in self._table_rows:
            from .formats import staticinfo
            if source == BASE:
                paths = self.by_path
                stem = TABLES + name
            else:
                path = self.dlc_table_indexes()[source]
                entries = paz.read_index(path, {"staticinfoheader", "staticinfobody"})
                paths = {e.path.lower(): e for e in entries}
                stem = f"{TABLES}{name}.{source}"
            head = paths.get(stem + ".staticinfoheader")
            body = paths.get(stem + ".staticinfobody")
            if head is None or body is None:
                raise PackError(f"no {name} table in {source}")
            self._table_rows[key] = {row.key: row for row in staticinfo.read_records(paz.read(head), paz.read(body))}
        return self._table_rows[key]

    def dlc_table_indexes(self):
        """DLC StaticInfo indexes only; no changes to asset lookup precedence."""
        return {p.parents[1].name: p for p in _dlc_table_indexes(self.folder)}

    def bone_hashes(self):
        """Every bone name hash of every skeleton in the game, read once."""
        if self._bone_hashes is None:
            from .formats import paa, paa_codec
            out = set()
            for name in self.skeletons:
                for b in paa.read_pab(paz.read(self.by_path[name + ".pab"])).bones:
                    out.add(paa_codec.bone_hash(b.name))
            self._bone_hashes = out
        return self._bone_hashes


def _other_groups(folder):
    """The pack groups GROUPS leaves out, in order."""
    return [g for g in sorted(os.listdir(folder))
             if g not in GROUPS and os.path.isfile(os.path.join(folder, g, "0.pamt"))]


def _dlc_table_indexes(folder):
    return sorted(p for p in Path(folder).glob("dlc/dlc_*/0008/0.pamt") if p.is_file())


def _stamp(folder):
    """The index files' times: one per group of GROUPS and the newest of the
    rest, short enough for the cache file names built from it."""
    def mtime(g):
        return os.path.getmtime(os.path.join(folder, g, "0.pamt"))
    return (*map(mtime, GROUPS), max(map(mtime, _other_groups(folder)), default=0.0),
            *(p.stat().st_mtime for p in _dlc_table_indexes(folder)))


_index = None


def index(context=None):
    """The index for the current game folder, read on first use and again
    after a game update changes it."""
    global _index
    folder = game_folder(context)
    if _index is None or _index.folder != folder or _index.stamp != _stamp(folder):
        _index = Index(folder)
    return _index


def loaded():
    return _index is not None


def canonical_game_path(path):
    """Canonical model/skeleton path: lower case, forward slashes, no ``.pab``
    and without the optional ``cd_`` prefix on each path segment.

    The game uses both spellings for the same skeleton (for example
    ``2_mon/cd_m0001_00_twofeet/cd_m0001_00_bear`` in clip headers and
    ``2_mon/m0001_00_twofeet/m0001_00_bear`` in the pack index).
    """
    if not path:
        return ""
    if isinstance(path, bytes):
        path = path.decode("utf-8", "replace")
    parts = []
    for segment in str(path).strip().replace("\\", "/").lower().split("/"):
        if not segment or segment == ".":
            continue
        if segment.startswith("cd_"):
            segment = segment[3:]
        if segment:
            parts.append(segment)
    out = "/".join(parts)
    return out[:-4] if out.endswith(".pab") else out


def _canonical_clip_entries(idx):
    entries = getattr(idx, "_canonical_clip_entries", None)
    if entries is None:
        entries = idx._canonical_clip_entries = [
            (name, canonical_game_path(name)) for name in idx.clips
        ]
    return entries


def clips_for(idx, skeleton):
    """The clips in skeleton `skeleton`'s own folder (its game path without
    .pab), such as 1_pc/1_phm/ for Kliff's phm_01, or every clip when that
    folder has none: 124 of the game's 273 skeletons have no clips of their
    own folder, and some none at all. The folder's own clips come first and
    its subfolders' after, each in path order, and search() keeps that order
    for names that match equally well. Before search() ranked its matches it
    stopped at the first 300, and Kliff's 00_mon and 00_riding clips came
    before the 14,021 in 1_pc/1_phm/ itself."""
    folder = skeleton[len(MODEL):].rsplit("/", 1)[0] + "/" if skeleton and skeleton.startswith(MODEL) else ""
    if folder not in idx._clips_by_folder:
        found = [c for c in idx.clips if c.startswith(folder)] if folder else []
        if found:
            found.sort(key=lambda c: "/" in c[len(folder):])
        elif folder:
            folder_key = canonical_game_path(folder)
            prefix = folder_key.rstrip("/") + "/"
            matched = [(name, canon[len(prefix):]) for name, canon in _canonical_clip_entries(idx)
                       if canon.startswith(prefix)]
            matched.sort(key=lambda item: "/" in item[1])
            found = [name for name, _relative in matched]
        idx._clips_by_folder[folder] = found or idx.clips
    return idx._clips_by_folder[folder]


# The characters Blender's search popup splits a name and the typed text
# into words at (blenlib's string_search.cc).
WORD_BREAKS = re.compile(r"[\s_/\-]+")
RANK_MAX = 20000   # matches past which search() keeps the list's order
# A skeleton's basic set, its everyday motions, such as cd_phm_basic_ for
# every man and cd_rd_broom_basic_ for the broom.
BASIC = re.compile(r"(?:^|[_/])basic(?:[_/]|$)")


def search(names, text, limit=300):
    """At most `limit` names holding every word of `text`, closest first.

    A typed word that starts a word of the name scores 10, one inside a word
    3, and each pair of words out of the typed order loses 1, as in
    Blender's search box. Of equally close names a skeleton's basic set
    comes first, then the name with the fewest letters, then the list's
    order, which puts a skeleton's own folder first. An empty text keeps the
    list's order.

    Blender's search box re-sorts whatever it is given, the fewest letters
    first among its best score, so the basic set's place shows only in the
    add-on's own lists, such as the Clip fields'. Elsewhere the ranking
    decides which names reach the box."""
    text = text.lower().replace("\\", "/")
    words = text.split()
    parts = [p for p in WORD_BREAKS.split(text) if p]
    # ponytail: past RANK_MAX matches, as for one or two typed letters, the
    # list's order stands, since ranking Kliff's 199,424 clips takes over a
    # second a keystroke. Index the names' words if short queries matter.
    cap = RANK_MAX + 1 if parts else limit
    hits = []
    for n in names:
        if all(w in n for w in words):
            hits.append(n)
            if len(hits) >= cap:
                return hits[:limit]
    if not parts:
        return hits
    start = r"(?:^|[\s_/\-])"
    in_order = re.compile(start + r".*?[\s_/\-]".join(map(re.escape, parts)))
    starts = [re.compile(start + re.escape(p)) for p in parts]

    def closeness(name):
        if in_order.search(name):
            score = 10 * len(parts)
        else:
            begun = sum(1 for s in starts if s.search(name))
            score = 10 * begun + 3 * (len(parts) - begun) - (begun == len(parts))
        return -score, not BASIC.search(name), len(WORD_BREAKS.sub("", name)), len(name)

    return heapq.nsmallest(limit, hits, key=closeness)


def resolve(names, text, kind, prefix="", ext=""):
    """One name from `names` for what the user typed: the name itself, its
    game path (`prefix` + name + `ext`, as the loader's log prints it), or a
    unique ending such as the file name alone."""
    t = text.strip().lower().replace("\\", "/")
    if prefix and t.startswith(prefix):
        t = t[len(prefix):]
    if ext and t.endswith(ext):
        t = t[:-len(ext)]
    if not t:
        raise PackError(f"no {kind} named")
    lookup = set(names)
    if t in lookup:
        return t
    hits = [n for n in names if n == t or n.endswith("/" + t)]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise PackError(f"no {kind} in the game is called {text.strip()}")
    raise PackError(f"{len(hits)} {kind}s end in {text.strip()}; pick one with its folder, such as {hits[0]}")


def cache_root():
    try:
        return bpy.utils.extension_path_user(__package__, path="game", create=True)
    except (ValueError, AttributeError, KeyError):
        return bpy.utils.user_resource("DATAFILES", path=os.path.join("cd_animator", "game"), create=True)


# Windows opens no path past 259 letters and makes no folder past 247, and
# Blender's Python is not exempt even with long paths turned on. The game's
# deepest clips and meshes pass that under the add-on's cache, so their
# folder becomes long/<hash>, with a FOLDER_NOTE naming the game folder.
PATH_MAX, FOLDER_MAX = 259, 247
FOLDER_NOTE = "game_folder.txt"


def _cache_folder(kind, folder, longest):
    """The cache folder for the game folder `folder` (with /) under `kind`,
    holding file names of up to `longest` letters."""
    path = os.path.join(cache_root(), kind, *folder.split("/"))
    if len(path) <= FOLDER_MAX and len(path) + 1 + longest <= PATH_MAX:
        return path
    key = f"{kind}/{folder}"
    path = os.path.join(cache_root(), "long", hashlib.sha1(key.encode()).hexdigest()[:16])
    _write(os.path.join(path, FOLDER_NOTE), key.encode())
    return path


def cached_clip(local):
    """The clip cached at `local`, a path under character/motion/ without
    .paa, or None when `local` is not a clip in the cache."""
    if not local.lower().endswith(".paa"):
        return None
    folder, leaf = os.path.split(local[:-4])
    try:
        with open(os.path.join(folder, FOLDER_NOTE), encoding="utf-8") as f:
            kind, _, game = f.read().partition("/")
        return game + "/" + leaf if kind == "clips" else None
    except OSError:
        pass
    try:
        rel = os.path.relpath(local[:-4], os.path.join(cache_root(), "clips"))
    except ValueError:
        return None
    return None if rel.startswith("..") else rel.replace("\\", "/")


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "rb") as f:
            if f.read() == data:
                return path
    except OSError:
        pass
    with open(path, "wb") as f:
        f.write(data)
    return path


def fetch_clip(idx, name):
    """Unpack clip `name` (a path under character/motion/, no extension) with
    its LOD and metadata into the cache; the clip's local path."""
    e = idx.by_path.get(MOTION + name + ".paa")
    if e is None:
        raise PackError(f"no clip {name} in the game")
    folder = _cache_folder("clips", os.path.dirname(name), len(os.path.basename(name) + ".paa_metabin"))
    stem = os.path.join(folder, os.path.basename(name))
    path = _write(stem + ".paa", paz.read(e))
    lod = idx.by_path.get(MOTION_LOD + name + "_lod.paa")
    if lod is not None:
        _write(stem + "_lod.paa", paz.read(lod))
    mb = idx.by_path.get(ANIMMETA + name + ".paa_metabin")
    if mb is not None:
        _write(stem + ".paa_metabin", paz.read(mb))
    return path


def fetch_mesh(idx, name):
    """Unpack mesh `name` (its game path without .pac) into the cache; its
    local path."""
    e = idx.by_path.get(name + ".pac")
    if e is None:
        raise PackError(f"no mesh {name} in the game")
    folder, leaf = name.rsplit("/", 1) if "/" in name else ("", name)
    return _write(os.path.join(_cache_folder("meshes", folder, len(leaf) + 4), leaf + ".pac"), paz.read(e))


def find_mesh(idx, file_name):
    """The game path of the mesh whose file is called `file_name`, or None
    when no mesh or more than one has that name."""
    stem = os.path.splitext(os.path.basename(file_name))[0].lower()
    hits = [n for n in idx.meshes if n.rsplit("/", 1)[-1] == stem]
    return hits[0] if len(hits) == 1 else None


def material_file(idx, name):
    """The bytes of mesh `name`'s material file (.pac_xml), or None."""
    if not name.startswith(MODEL):
        return None
    e = idx.by_path.get(MODEL_PROPERTY + name[len(MODEL):] + ".pac_xml")
    return paz.read(e) if e is not None else None


def fetch_texture(idx, path):
    """Unpack texture `path` (its game path, with .dds) into the cache; its
    local path, or None when the packs do not have it."""
    e = idx.by_path.get(path.lower())
    if e is None:
        return None
    folder, leaf = path.lower().rsplit("/", 1) if "/" in path else ("", path.lower())
    local = os.path.join(_cache_folder("textures", folder, len(leaf)), leaf)
    if os.path.isfile(local) and os.path.getsize(local) == e.size:
        return local
    return _write(local, paz.read(e))


@dataclass
class Character:
    skeleton: str        # game path without .pab
    parts: list          # [(component, mesh game path without .pac)]
    skipped: list        # components shown only in some states
    missing: list        # prefabs the packs lack
    variations: list     # skeleton variation game paths, body first
    scale: float         # the body's CharacterScale
    socket_files: dict   # component: its prefab's socket file, for weapons
    prefabs: list         # (appearance section, name, prefab path, prefabdata path)


def character(idx, name):
    """Character appearance `name` (its path under character/appearance/,
    without .app_xml) resolved to its skeleton, meshes and skeleton
    variations."""
    from .formats import appearance
    e = idx.by_path.get(APPEARANCE + name + ".app_xml")
    if e is None:
        raise PackError(f"no character {name} in the game")
    app = appearance.read_appearance(paz.read(e))

    def parts_of(prefab):
        path = idx.prefabs.get(prefab.lower())
        return appearance.prefab_parts(paz.read(idx.by_path[path])) if path else None

    meshes, skipped, missing = appearance.assemble(app, parts_of)
    skel = None
    data = idx.prefab_data.get((app.nude or "").lower())
    if data:
        skel = appearance.skeleton_of(paz.read(idx.by_path[data]))
    if not skel:
        raise PackError(f"{name} names no skeleton for its body")
    skel = (MODEL + skel.lower()).rsplit(".", 1)[0]
    if skel + ".pab" not in idx.by_path:
        raise PackError(f"{name}'s skeleton {skel} is not in the game")

    # Each prefab's data file may name a skeleton variation: the body's for
    # the body, the head's for the face. Later ones win where they overlap.
    variations = []
    socket_files = {}
    prefabs = []
    for section, prefab, _attributes in app.prefabs:
        path = idx.prefabs.get(prefab.lower())
        if path:
            socket_files.update(appearance.prefab_sockets(paz.read(idx.by_path[path])))
        data = idx.prefab_data.get(prefab.lower())
        prefabs.append((section, prefab, path, data))
        found = appearance.variation_of(paz.read(idx.by_path[data])) if data else None
        path = VARIATION + found.lower() if found else None
        if path and path in idx.by_path and path not in variations:
            variations.append(path)
    return Character(skel, [(c, m.lower()[:-4]) for c, m in meshes], skipped, missing,
                     variations, appearance.character_scale(app), socket_files, prefabs)


def prefab(idx, name):
    """A prefab's parts: [(component, mesh game path without .pac, socket
    file game path or None)]."""
    from .formats import appearance
    path = idx.prefabs.get(name.lower())
    if path is None:
        raise PackError(f"no prefab {name} in the game")
    data = paz.read(idx.by_path[path])
    files = appearance.prefab_sockets(data)
    return [(c, m.lower()[:-4], files.get(c)) for c, m in appearance.prefab_parts(data)]


@dataclass
class Gear:
    record: str          # the character record's name, such as Kliff
    description: str     # the character description it names, or None
    items: list          # [(item name, [prefab name])], in the record's order


def _name_hash(name):
    from .formats.hashlittle import hashlittle
    return hashlittle(name.lower().encode("utf-8"), 0xC5EDE)


def gear(idx, name, row=None):
    """The gear of character appearance `name` (as for character()): the
    given CharacterInfo row, or the first Base row naming the appearance,
    and the prefabs of its items as worn or held. Returns None if no gear
    can be resolved."""
    if row is None and name in idx._gear:
        return idx._gear[name]
    from .formats import staticinfo
    chars = idx.table_records("characterinfo")
    items = idx.table_records("iteminfo")
    if "prefab" not in idx._tables:
        idx._tables["prefab"] = {_name_hash(n): n for n in idx.prefabs}
        idx._tables["description"] = {_name_hash(p.rsplit("/", 1)[-1][:-4]): p.rsplit("/", 1)[-1][:-4]
                                      for p in idx.by_path if p.startswith(DESCRIPTIONS) and p.endswith(".xml")}
        apps = {_name_hash(APPEARANCE + a + ".app_xml") for a in idx.appearances}
        idx._tables["skeleton_of"] = {_name_hash(n + ".pab"): n for n in idx.skeletons}
        skels = idx._tables["skeleton_of"]
        # The first record naming an appearance is its character: Kliff
        # before Kliff_AI and Kliff_Clone.
        first = {}
        for candidate in chars.values():
            files = staticinfo.character_files(candidate.data, apps.__contains__, skels.__contains__)
            if files:
                first.setdefault(files[1], (candidate, files[0], files[2]))
        idx._tables["record"] = first
    prefab_of = idx._tables["prefab"]
    app_hash = _name_hash(APPEARANCE + name + ".app_xml")
    if row is None:
        found = idx._tables["record"].get(app_hash)
    else:
        files = staticinfo.character_files(row.data, lambda h: h == app_hash, idx._tables["skeleton_of"].__contains__)
        found = (row, files[0], files[2]) if files else None
    out = None
    if found:
        selected, description, skeleton_hash = found

        def worn(key):
            sets = staticinfo.model_sets(items[key].data, prefab_of.__contains__)
            return [prefab_of[h] for h in sets[0][1]] if sets else []

        # A record lists its loot the same way; the gear is the first list
        # with a model made for the character's family, cd_phm_... for a
        # man, and not only props (cd_t...) or another creature's things.
        skeleton = idx._tables["skeleton_of"][skeleton_hash]
        family = "cd_" + skeleton.rsplit("/", 1)[-1].split("_", 1)[0] + "_"
        for _offset, keys in staticinfo.item_lists(selected.data, items.__contains__):
            models = [(items[k].name, worn(k)) for k in keys]
            if any(p.startswith(family) for _n, ps in models for p in ps):
                out = Gear(selected.name, idx._tables["description"].get(description), models)
                break
    if row is None:
        idx._gear[name] = out
    return out


def sockets(idx, path):
    """{name: formats.sockets.Socket} of a socket file (its game path), or
    of skeleton `path` (game path without .pab); empty when there is none."""
    from .formats import sockets as sockets_format
    if not path.endswith(".sockets.xml"):
        path = SOCKETS + path[len(MODEL):] + ".pab.sockets.xml" if path.startswith(MODEL) else ""
    if path not in idx._sockets:
        e = idx.by_path.get(path)
        idx._sockets[path] = sockets_format.read_sockets(paz.read(e)) if e is not None else {}
    return idx._sockets[path]


def stacks(idx, skeleton):
    """[formats.sockets.Stack] of skeleton `skeleton` (game path without
    .pab); empty when it has no socket file."""
    from .formats import sockets as sockets_format
    e = idx.by_path.get(SOCKETS + skeleton[len(MODEL):] + ".pab.sockets.xml") if skeleton.startswith(MODEL) else None
    return sockets_format.read_stacks(paz.read(e)) if e is not None else []


def part_rules(idx, skeleton, playable=False, description=None):
    """{part name: its socket rule}, merged from every character
    description: `description` first when the character's record names one
    (gear()), then those of the skeleton's family (phm for phm_01), and
    within them the player files first for a playable character and last
    for anyone else."""
    from .formats import sockets as sockets_format
    family = skeleton.rsplit("/", 1)[-1].split("_", 1)[0]
    key = (family, playable, (description or "").lower())
    if key not in idx._part_rules:
        files = sorted(p for p in idx.by_path if p.startswith(DESCRIPTIONS) and p.endswith(".xml"))

        def order(p):
            base = p.rsplit("/", 1)[-1]
            own = base.startswith(family + "_")
            player = "player" in base
            return (base[:-4] != key[2], not own, player != playable, base)

        rules = {}
        for p in sorted(files, key=order):
            sockets_format.read_part_sockets(paz.read(idx.by_path[p]), rules)
        idx._part_rules[key] = rules
    return idx._part_rules[key]


def variation(idx, paths):
    """The merged skeleton variation of game paths `paths`, later ones
    winning: {bone hash: world bind matrix, 16 floats, game space}."""
    from .formats import pabc
    out = {}
    for path in paths:
        out.update(pabc.read_variation(paz.read(idx.by_path[path])))
    return out


def fetch_skeleton(idx, name):
    """Unpack skeleton `name` (its game path without .pab) into the cache."""
    e = idx.by_path.get(name + ".pab")
    if e is None:
        raise PackError(f"no skeleton {name} in the game")
    return _write(os.path.join(cache_root(), "skeletons", os.path.basename(name) + ".pab"), paz.read(e))
