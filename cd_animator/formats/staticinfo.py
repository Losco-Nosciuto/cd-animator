"""Read the game's data tables: its characters and items.

A table is two files in gamedata/binarystaticinfo__/bin/ (group 0008).
In the offset-only layout the header has a u16 count followed by (u32 key,
u32 body offset) pairs. The record's name and key are in the body:

    05 00 00 00  4b 6c 69 66 66  01 00 00 00 ...      "Kliff", key 1

Before the DLC build (1.0.0.3392) the key came first and the name after it.
In the named-header layout, each header entry instead contains the key, a
u32 name length, the UTF-8 name, and a u32 body offset and size. The body
record starts with the key and has no inline name.

The rest of a record is not decoded field by field; the add-on finds the
parts it needs by their shape and checks each against the game's files.

characterinfo (7,315 records). Each record names four files by
hashlittle(name, 0xC5EDE): the character description's base name, the
appearance's full path and an empty name side by side, and the skeleton's
full path 12 bytes ahead of the description. Before the DLC build the
skeleton came right after the empty name. Kliff's are
phm_description_player_kliff,
character/appearance/1_pc/1_phm/cd_phm_macduff/cd_phm_macduff_00000.app_xml,
"" and character/model/1_pc/1_phm/phm_01.pab. Every record names an
appearance; several records may share one, as Kliff, Kliff_AI and
Kliff_Clone do. A record's gear is a u32 count and that many 64-byte
entries, each a u32 iteminfo key and numbers the add-on does not use:

    0a 00 00 00  42 bf 11 00 ...(60 bytes)  9b 46 0f 00 ...   10 items

A record holds several such lists, its loot among them; the gear is the
first whose items have a model of a character's own family (see packs.py).

iteminfo (7,064 records). An item's models are sets of prefabs, each a
scale (three floats, 1 1 1 so far) and a u32 count of prefab name hashes:

    00 00 80 3f  00 00 80 3f  00 00 80 3f  02 00 00 00  <sword> <scabbard>

The first set is the item as worn or held; later ones are the left-hand
version and the model dropped on the ground.
"""

import struct
from dataclasses import dataclass

EMPTY = 0xEAC5E173      # hashlittle(b"", 0xC5EDE)


@dataclass(frozen=True)
class TableRecord:
    key: int
    name: str
    data: bytes
    named_header: bool = False


def read_records(header, body):
    """Records in header order, preserving names in either layout."""
    if len(header) < 2:
        raise ValueError("StaticInfo header is missing its record count")
    n = struct.unpack_from("<H", header, 0)[0]
    if len(header) != 2 + 8 * n:
        return _named_records(header, body, n)
    rows = [struct.unpack_from("<II", header, 2 + 8 * i) for i in range(n)]
    if any(offset > len(body) for _, offset in rows):
        raise ValueError("StaticInfo record starts outside its body")
    starts = sorted({o for _k, o in rows}) + [len(body)]
    end = {o: starts[i + 1] for i, o in enumerate(starts[:-1])}
    records = []
    for key, offset in rows:
        data = body[offset:end[offset]]
        records.append(TableRecord(key, record_name(data), data))
    return records


def _named_records(header, body, count):
    records = []
    pos = 2
    for _ in range(count):
        if pos + 8 > len(header):
            raise ValueError("truncated StaticInfo record header")
        key, length = struct.unpack_from("<II", header, pos)
        name_at = pos + 8
        end = name_at + length
        if end + 8 > len(header):
            raise ValueError("truncated StaticInfo record name or bounds")
        name = header[name_at:end].decode("utf-8").rstrip("\0")
        offset, size = struct.unpack_from("<II", header, end)
        if size < 4 or offset + size > len(body):
            raise ValueError(f"StaticInfo record {key} has invalid body bounds")
        if struct.unpack_from("<I", body, offset)[0] != key:
            raise ValueError(f"StaticInfo record {key} disagrees with its body key")
        records.append(TableRecord(key, name, body[offset:offset + size], named_header=True))
        pos = end + 8
    if pos != len(header):
        raise ValueError("unexpected data at the end of the StaticInfo header")
    return records


def read_table(header, body):
    """[(key, record bytes)] in the header's order."""
    return [(rec.key, rec.data) for rec in read_records(header, body)]


def _name_at(rec):
    """Where a record's name length is: 0 on the DLC build and later, 4 on
    older ones, whose records start with their key."""
    n = struct.unpack_from("<I", rec, 0)[0] if len(rec) >= 4 else 0
    if not 0 < n < 256 or len(rec) < 8 + n:
        return 4
    # Names are UTF-8, a few with roman numerals: Goblin_Merchant_Fabric_Armor_Ⅲ.
    try:
        return 0 if rec[4:4 + n].decode("utf-8").isprintable() else 4
    except UnicodeDecodeError:
        return 4


def record_name(rec):
    """The name a record holds, such as Kliff."""
    if len(rec) < 8:
        return ""
    at = _name_at(rec)
    n = struct.unpack_from("<I", rec, at)[0]
    return rec[at + 4:at + 4 + n].split(b"\0", 1)[0].decode("utf-8", "replace") if n < 256 else ""


def character_packages(rec, is_package, *, named_header):
    """(lower, upper) action package hashes at the CharacterInfo package fields.

    Offset-only records embed a length and name in front of these fields.
    No value is returned for an empty or unknown package hash.
    """
    offset = 0x8F
    if not named_header:
        if len(rec) < 8:
            return None, None
        name_length = struct.unpack_from("<I", rec, _name_at(rec))[0]
        offset += 4 + name_length
    if offset + 8 > len(rec):
        return None, None
    return tuple(value if is_package(value) else None for value in struct.unpack_from("<II", rec, offset))


def record_key(rec):
    """The key a record holds, the one the header lists it under."""
    if len(rec) < 8:
        return None
    if _name_at(rec):
        return struct.unpack_from("<I", rec, 0)[0]
    n = struct.unpack_from("<I", rec, 0)[0]
    return struct.unpack_from("<I", rec, 4 + n)[0] if len(rec) >= 8 + n else None


def character_files(rec, is_appearance, is_skeleton):
    """(description hash, appearance hash, skeleton hash) of a character
    record, or None. `is_appearance(hash)` and `is_skeleton(hash)` tell the
    path hashes of appearances and skeletons, to check the place."""
    key = struct.pack("<I", EMPTY)
    at = rec.find(key, 8)
    while at >= 8:
        description, app = struct.unpack_from("<2I", rec, at - 8)
        if is_appearance(app):
            # The skeleton follows the empty name before the DLC build and
            # comes 12 bytes ahead of the description from it on.
            for s in (at + 4, at - 20):
                if 0 <= s <= len(rec) - 4 and is_skeleton(struct.unpack_from("<I", rec, s)[0]):
                    return description, app, struct.unpack_from("<I", rec, s)[0]
        at = rec.find(key, at + 1)
    return None


def item_lists(rec, is_item):
    """[(offset, [item keys])]: every run in a character record that reads
    as a u32 count and that many 64-byte entries starting with an item key,
    in record order. `is_item(key)` tells an iteminfo key."""
    out = []
    for o in range(8, len(rec) - 8):
        n = struct.unpack_from("<I", rec, o)[0]
        if not 1 <= n <= 64 or o + 4 + 64 * n > len(rec):
            continue
        keys = [struct.unpack_from("<I", rec, o + 4 + 64 * i)[0] for i in range(n)]
        if all(is_item(k) for k in keys):
            out.append((o, keys))
    return out


def model_sets(rec, is_prefab):
    """[(scale, [prefab hashes])] of an item record, in record order; the
    first is the item as worn or held. `is_prefab(hash)` tells a prefab
    name hash."""
    out = []
    for o in range(8, len(rec) - 16):
        n = struct.unpack_from("<I", rec, o + 12)[0]
        if not 1 <= n <= 8 or o + 16 + 4 * n > len(rec):
            continue
        scale = struct.unpack_from("<3f", rec, o)
        if not all(0.01 < s < 100 for s in scale):
            continue
        hashes = struct.unpack_from(f"<{n}I", rec, o + 16)
        if all(is_prefab(h) for h in hashes):
            out.append((scale, list(hashes)))
    return out
