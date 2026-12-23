"""Run with blender -b --factory-startup --python-exit-code 1 --python this_file.py."""

import importlib.util
import struct
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import bpy


ROOT = Path(__file__).resolve().parents[1] / "cd_animator"
spec = importlib.util.spec_from_file_location("cd_animator", ROOT / "__init__.py",
                                              submodule_search_locations=[str(ROOT)])
addon = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = addon
spec.loader.exec_module(addon)

from cd_animator import actioncharts, creatures, packs
from cd_animator.formats import paa_codec, paac, staticinfo


def staticinfo_formats():
    name = "Animal_Test_123".encode()
    key = 801
    header = struct.pack("<HII", 1, key, 0)
    for data in (struct.pack("<II", key, len(name)) + name,
                 struct.pack("<I", len(name)) + name + struct.pack("<I", key)):
        row, = staticinfo.read_records(header, data)
        assert (row.key, row.name, row.data) == (key, name.decode(), data)
        assert staticinfo.record_key(data) == key
        assert staticinfo.read_table(header, data) == [(key, data)]
    data = struct.pack("<I", key) + b"record payload"
    header = struct.pack("<HII", 1, key, len(name)) + name + struct.pack("<II", 0, len(data))
    row, = staticinfo.read_records(header, data)
    assert (row.key, row.name, row.data, row.named_header) == (key, name.decode(), data, True)
    try:
        staticinfo.read_records(header, data[:-1])
    except ValueError:
        pass
    else:
        raise AssertionError("truncated StaticInfo record was accepted")


def chart(animation=None, includes=(), blend=None, compact=False):
    doc = paac.Chart()
    doc.compact_layout = compact
    doc.strings[0] = list(includes)
    doc.include_names = list(range(len(includes)))
    node = paac.Node()
    node.header.anim_index_a = node.header.anim_index = 0 if animation else 0xFFFF
    node.header.blend_index_a = 0 if blend else 0xFFFF
    node.header.blend_index_b = 0xFFFF
    doc.nodes = [node]
    doc.strings[1] = [animation] if animation else []
    doc.strings[5] = [blend] if blend else []
    layouts = paac.COMPACT_ARRAY_LAYOUTS if compact else paac.NODE_ARRAY_LAYOUTS
    node.ai_move_speeds.append(paac.Rec(layouts[3]))
    return doc


def chart_formats_and_graph():
    for compact in (False, True):
        data = chart("a/idle.paa", compact=compact).pack()
        doc = paac.Chart.parse(data)
        assert doc.compact_layout == compact and doc.pack() == data
        assert len(doc.nodes[0].ai_move_speeds[0].pack()) == (0xA4 if compact else 0x94)
    root = actioncharts.chart_path("a/root")
    nested = actioncharts.chart_path("a/nested")
    malformed = actioncharts.chart_path("a/malformed")
    blend = actioncharts.BLENDS + "a/walk.motionblending"
    broken_blend = actioncharts.BLENDS + "a/broken.motionblending"
    data = {
        root: chart("A\\Idle.paa", ("A\\Nested", "a/malformed", "a/missing"), blend, compact=True).pack(),
        nested: chart("b/idle.paa", ("a/root",), broken_blend).pack(),
        malformed: b"bad",
        blend: b"blend",
        broken_blend: b"broken",
        packs.MOTION + "a/idle.paa": b"",
        packs.MOTION + "b/idle.paa": b"",
    }

    def parse_blend(content):
        if content == b"broken":
            raise ValueError("fixture cannot be decoded")
        return SimpleNamespace(root=SimpleNamespace(values={
            "_animationFileNames": [b"A\\idle.paa", b"a/missing.paa"],
        }))

    with patch.object(actioncharts, "game_bytes", side_effect=lambda _, path: data[path]), \
            patch.object(creatures.motionblend, "parse", side_effect=parse_blend):
        result = creatures.resolve_animations(SimpleNamespace(by_path=data), (root,))
    assert result.clips == {"a/idle": (root, blend), "b/idle": (nested,)}
    assert result.direct == ("a/idle",) and result.inherited == ("b/idle",)
    assert result.raw_total == 2 and not result.rejected
    for message in ("Circular chart", "Unreadable action chart", "Missing action chart",
                    "Missing or invalid animation", "Unreadable motion blend"):
        assert any(issue.startswith(message) for issue in result.issues), result.issues
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "old.paac"
        path.write_bytes(chart().pack())
        try:
            actioncharts._parse_file(path, root, chart(compact=True))
        except actioncharts.ChartError:
            pass
        else:
            raise AssertionError("an incompatible loader override was accepted")


def game_metadata(idx):
    examples = (
        ("Owl", 30060, "m0003_00_eagle", "CD_Common_BigBird"),
        ("Eagle", 30050, "m0003_00_eagle", "CD_Common_BigBird"),
        ("Condor", 31415, "m0003_00_eagle", "CD_Common_BigBird"),
        ("Wolf", 30018, "m0011_00_dog", "CD_M0002_Wolf"),
        ("Fox", 30046, "m0011_00_dog", "CD_M0002_Fox"),
        ("Parrot", 30082, "m0003_00_crow", "CD_Common_Bird"),
        ("Crow", 30029, "m0003_00_crow", "CD_Common_Bird"),
    )
    catalog = creatures.catalog(idx)
    assert creatures.catalog(idx) is catalog
    for animal, key, rig, package in examples:
        matches = catalog.search(f"animal_{animal}_wild_{key}")
        assert any(row.source == packs.BASE for row in matches)
        for row in matches:
            details = catalog.details(row)
            assert row.key == key and details.model.skeleton.endswith("/" + rig)
            assert package in dict(details.packages)
            assert details.model.parts and all(mesh + ".pac" in idx.by_path for _, mesh in details.model.parts)
            refs = catalog.animations(details)
            assert refs.clips and not refs.issues, (animal, refs.issues)
            assert set(refs.clips).isdisjoint(catalog.candidates(details))
            assert (len(refs.clips) + len(refs.additive) + len(refs.unverified)
                    + len(refs.rejected) == refs.raw_total)
            assert len(refs.direct) + len(refs.inherited) == len(refs.clips)
        print(f"{animal}: {key}, {rig}, {package}, {len(refs.clips)} compatible of {refs.raw_total} references "
              f"({len(refs.direct)} direct, {len(refs.inherited)} inherited)")
    fox = catalog.details(catalog.records[(packs.BASE, 1004065)])
    assert fox.appearance.endswith("m0002_00_fox_0001_00005")
    refs = catalog.animations(fox)
    statuses = [check.status for check in refs.rejected.values()]
    assert refs.raw_total == 5622 and len(refs.clips) == 233
    assert len(refs.direct) == 142 and len(refs.inherited) == 91
    assert len(refs.additive) == 97 and not refs.unverified
    assert statuses.count("rejected") == 5284 and statuses.count("empty") == 8
    assert not any(name.startswith("1_pc/") for name in refs.clips)
    assert any("cd_fox" in name for name in refs.clips)
    assert any("/m0002_00_dog/" in name for name in refs.clips)
    assert sum("fox" in name for name in refs.clips) == 30
    assert "1_pc/1_phm/cd_phm_sword_00_01_add_stand_idle_000" in refs.rejected
    assert "1_pc/1_phm/01_npc/cd_phm_adult_00_00_add_nor_std_hello_00" in refs.additive
    assert any(name.endswith("cd_fox_basic_00_00_add_std_tail_00") for name in refs.inherited)
    print("Fox 30051 rig validation:", refs.raw_total, "references ->", len(refs.clips), "compatible,",
          len(refs.additive), "additive candidates,", len(refs.rejected), "excluded")
    bear = catalog.details(catalog.records[(packs.BASE, 30048)])
    bear_refs = catalog.animations(bear)
    target = "1_pc/13_pim/01_npc/cd_ss00054_24_impsmell2_1act_pim_ing_00"
    assert target not in bear_refs.clips and target in bear_refs.rejected
    assert "belongs to skeleton" in bear_refs.rejected[target].reason
    assert packs.canonical_game_path(
        "character/model/2_mon/cd_m0001_00_twofeet/cd_m0001_00_bear/cd_m0001_00_bear.pab"
    ) == "character/model/2_mon/m0001_00_twofeet/m0001_00_bear/m0001_00_bear"
    assert creatures._inferred_skeletons(idx, target) == frozenset(
        {"character/model/1_pc/1_phm/phm_01"})
    assert len(bear_refs.clips) == 260
    assert len(bear_refs.additive) == 62 and len(bear_refs.unverified) == 4
    assert not any(name.startswith("1_pc/") for name in bear_refs.clips)
    bear_own = next(name for name in bear_refs.clips
                    if "/cd_m0001_00_bear/00_mon/cd_bear_basic_" in name)
    assert creatures._inferred_skeletons(idx, bear_own) == frozenset(
        {packs.canonical_game_path(bear.skeleton)})
    assert any("/cd_m0001_00_bear/00_mon/cd_bear_basic_" in name for name in bear_refs.clips)
    bear_candidates = catalog.candidates(bear)
    assert bear_candidates and all(name.startswith("2_mon/cd_m0001_00_twofeet/cd_m0001_00_bear/")
                                   for name in bear_candidates)
    assert set(bear_refs.clips).isdisjoint(bear_candidates)
    print("Bear 30048 ownership validation:", len(bear_refs.clips), "compatible,",
          len(bear_refs.additive), "additive candidates,", len(bear_refs.unverified), "unverified,",
          len(bear_refs.rejected), "excluded,", len(bear_candidates), "folder candidates")
    eagle_record = catalog.records[(packs.BASE, 30050)]
    eagle_refs = catalog.animations(catalog.details(eagle_record))
    assert len(eagle_refs.clips) == 77
    assert any("/m0003_00_crow/" in name for name in eagle_refs.clips)
    assert any("/m0003_00_goose/" in name for name in eagle_refs.rejected)
    snake_record = catalog.records[("dlc_01", 32402)]
    assert snake_record.name == "Animal_Blacktail_Rattlesnake_Wild_32402"
    snake_details = catalog.details(snake_record)
    assert snake_details.model.skeleton.endswith("/m0005_00_snake/m0005_00_cobra")
    snake_refs = catalog.animations(snake_details)
    snake_candidates = catalog.candidates(snake_details)
    snake_folder = set(packs.clips_for(idx, snake_details.model.skeleton))
    assert len(snake_folder) == 25
    snake_folder_refs = [name for name in snake_refs.references if name in snake_folder]
    assert len(snake_folder_refs) == 18
    assert len(snake_refs.clips) == 18
    assert len(snake_refs.direct) == 15 and len(snake_refs.inherited) == 3
    assert len(snake_refs.additive) == 0 and len(snake_refs.unverified) == 0
    assert len(snake_refs.rejected) == 912
    assert not any(name in snake_folder for name in snake_refs.rejected)
    assert len(snake_candidates) == 7
    assert set(snake_candidates).isdisjoint(snake_refs.clips)
    snake_prefix = "2_mon/cd_m0005_00_snake/cd_m0005_00_cobra/cd_m0354_00_00_"
    snake_m0354 = sorted(name for name in snake_refs.clips if snake_prefix in name)
    assert len(snake_m0354) == 7
    assert any(name.endswith("_move_turn_l_00") for name in snake_m0354)
    assert any(name.endswith("_move_turn_r_00") for name in snake_m0354)
    turn = next(name for name in snake_m0354 if name.endswith("_move_turn_l_00"))
    snake_check = creatures._check_clip(idx, turn, snake_details.model.skeleton,
                                         creatures._rig_hashes(idx, snake_details.model.skeleton))
    assert (snake_check.status, snake_check.tracks, snake_check.matched, snake_check.unknown) == (
        "compatible", 19, 18, 1)
    assert "1/19 tracks not in rig" in snake_check.reason
    assert "1 animated bone skipped on import" in snake_check.reason
    assert snake_check.evidence == "path"
    scorpion = "2_mon/cd_m0006_00_insect/cd_m0006_00_scorpion/00_mon/cd_scorpion_basic_00_00_nor_move_walk_f_ing_00"
    assert scorpion in snake_refs.rejected and scorpion not in snake_refs.clips
    assert "belongs to skeleton" in snake_refs.rejected[scorpion].reason
    print("Snake 32402 partial-track validation:", len(snake_refs.clips), "compatible,",
          len(snake_refs.direct), "direct,", len(snake_refs.inherited), "inherited,",
          len(snake_candidates), "folder candidates, 0 rejected in folder")
    elephant = catalog.details(catalog.records[(packs.BASE, 30053)])
    elephant_refs = catalog.animations(elephant)
    assert len(elephant_refs.clips) == 137
    assert len(elephant_refs.direct) == 111 and len(elephant_refs.inherited) == 26
    assert len(elephant_refs.additive) == 66 and not elephant_refs.unverified
    assert len(elephant_refs.rejected) == 5371
    assert not any(name in set(packs.clips_for(idx, elephant.model.skeleton))
                   for name in elephant_refs.rejected)
    print("Elephant additive regression:", len(elephant_refs.clips), "compatible,",
          len(elephant_refs.additive), "additive,", len(elephant_refs.unverified), "unverified")
    ibex = catalog.records[(packs.BASE, 1002315)]
    ibex_refs = catalog.animations(catalog.details(ibex))
    assert len(ibex_refs.clips) == 576 and len(ibex_refs.additive) == 49
    assert not ibex_refs.unverified and len(ibex_refs.rejected) == 5330
    print("Shared package/skeleton regression (Ibex):", len(ibex_refs.clips), "compatible,",
          len(ibex_refs.additive), "additive,", len(ibex_refs.rejected), "excluded")
    assert all(r.name == "Animal_Eagle_Wild_30050" for r in catalog.search("30050"))
    assert {r.key for r in catalog.search("Animal_Fox_Wild_30050")} == {1004064}
    print("Exact key 30050 and fox record 1004064 remain separate")

    charts = actioncharts.chart_paths(idx)
    unreadable = []
    for path in charts:
        data = actioncharts.game_bytes(idx, path)
        try:
            parsed = paac.Chart.parse(data)
        except paac.ParseError:
            unreadable.append(path)
            continue
        assert parsed.pack() == data, path
    assert all("/description/commonactioninfo" in path for path in unreadable), unreadable
    print(f"PAAC byte-identical round trips: {len(charts) - len(unreadable)}/{len(charts)}; "
          f"unsupported: {', '.join(path.rsplit('/', 1)[-1] for path in unreadable)}")
    return catalog


def game_operators(idx, catalog):
    from cd_animator import batch, creature_browser
    folder = "2_mon/m0003_00_bird/m0003_00_eagle/00_mon"
    primary = folder + "/cd_eagle_basic_00_00_nor_std_idle_00"
    other = folder + "/cd_eagle_basic_00_00_nor_std_idle_01"
    third = folder + "/cd_eagle_basic_00_00_nor_std_idle_03"
    assert all(name in idx.clips for name in (primary, other, third))
    rig = "character/model/2_mon/m0003_00_bird/m0003_00_eagle/m0003_00_eagle"
    assert bpy.ops.cd_animator.game_skeleton(skeleton=rig) == {"FINISHED"}
    assert bpy.ops.cd_animator.game_clip(clip=primary, voice=False) == {"FINISHED"}
    assert bpy.context.object.animation_data.action is not None

    owl = catalog.details(catalog.records[(packs.BASE, 30060)])
    assert bpy.ops.cd_animator.game_character(character=owl.appearance, clip=primary,
                                              textures=False, cloth=False, sway=False, voice=False) == {"FINISHED"}
    assert any(o.type == "MESH" for o in bpy.context.object.children)
    clips_prop = "\n".join((third, other))
    assert bpy.ops.cd_animator.game_character(character=owl.appearance, creature_source=packs.BASE,
                                              creature_key="30060", creature_clips=clips_prop,
                                              textures=False, cloth=False, sway=False,
                                              voice=False) == {"FINISHED"}
    arm = bpy.context.object
    assert arm["cd_record"] == "Animal_Owl_Wild_30060"
    assert arm["cd_record_source"] == packs.BASE
    sources = [a.get("cd_source", "") for a in bpy.data.actions]
    assert all(any(src.endswith(name + ".paa") for src in sources) for name in (third, other))
    fourth = next(name for name in idx.clips if name.startswith(folder + "/")
                  and name not in (primary, other, third))
    assert bpy.ops.cd_animator.creature_import(creature_source=packs.BASE, creature_key="30060",
                                               clips=fourth) == {"FINISHED"}
    assert any(a.get("cd_batch_clip") == fourth for a in bpy.data.actions)
    count_fourth = sum(a.get("cd_batch_clip") == fourth for a in bpy.data.actions)
    assert bpy.ops.cd_animator.creature_import(creature_source=packs.BASE, creature_key="30060",
                                               clips=fourth) == {"FINISHED"}
    assert sum(a.get("cd_batch_clip") == fourth for a in bpy.data.actions) == count_fourth
    count_other = sum(a.get("cd_batch_clip") == other for a in bpy.data.actions)
    assert bpy.ops.cd_animator.creature_import(creature_source=packs.BASE, creature_key="30060",
                                               clips=other) == {"FINISHED"}
    assert sum(a.get("cd_batch_clip") == other for a in bpy.data.actions) == count_other
    assert paa_codec.decode_file(actioncharts.game_bytes(idx, packs.MOTION + third + ".paa"))[1].bones

    listing = bpy.data.texts.new("Creature regression list")
    listing.write(owl.appearance + "\n")
    assert bpy.ops.cd_animator.game_characters(text=listing.name, textures=False,
                                               cloth=False, sway=False, voice=False) == {"FINISHED"}
    horse_rig = "character/model/4_riding/r0002_00_fourfeet/r0002_00_horse/r0002_00_horse"
    duplicate_clip = "4_riding/cd_r0002_00_fourfeet/cd_r0002_00_horse/cd_rd_prh_basic_00_00_abn_dam_05_00"
    assert bpy.ops.cd_animator.game_skeleton(skeleton=horse_rig) == {"FINISHED"}
    assert bpy.ops.cd_animator.game_clip(clip=duplicate_clip, voice=False) == {"FINISHED"}
    action = bpy.context.object.animation_data.action
    template_blocks = __import__("json").loads(action["cd_blocks"])
    assert sum(b["name"] in ("B_Add_Tail_000", "B_Add_Tail_001", "B_Add_Tail_002")
               for b in template_blocks) == 6
    print("Duplicate track blocks imported once per channel: Alpine Ibex/horse damage clip")
    assert bpy.ops.cd_animator.creature_browser.get_rna_type().identifier.endswith("_creature_browser")
    assert bpy.ops.cd_animator.creature_selection.get_rna_type().identifier.endswith("_creature_selection")
    assert bpy.ops.cd_animator.creature_import.get_rna_type().identifier.endswith("_creature_import")
    assert not hasattr(batch, "CDANIM_OT_batch_game_clips")
    try:
        bpy.ops.cd_animator.batch_game_clips.get_rna_type()
    except (KeyError, RuntimeError):
        pass
    else:
        raise AssertionError("the old batch popup operator is still registered")
    assert creature_browser.CDANIM_PG_creature_browser_row.bl_rna.properties.get("chosen") is not None
    rows = [SimpleNamespace(path="d1", kind="Direct", chosen=False),
            SimpleNamespace(path="d2", kind="Direct", chosen=False),
            SimpleNamespace(path="i1", kind="Inherited", chosen=True),
            SimpleNamespace(path="c1", kind="Candidate", chosen=False)]
    fake = SimpleNamespace(clips=rows, _choices={"old": True})
    creature_browser.apply_selection(fake, "DIRECT")
    assert [r.chosen for r in rows] == [True, True, False, False]
    assert set(fake._choices) == {"d1", "d2", "i1", "c1"}
    creature_browser.apply_selection(fake, "INHERITED")
    assert [r.chosen for r in rows] == [False, False, True, False]
    creature_browser.apply_selection(fake, "INVERT")
    assert [r.chosen for r in rows] == [True, True, False, True]
    creature_browser.apply_selection(fake, "DESELECT")
    assert not any(r.chosen for r in rows)
    creature_browser.apply_selection(fake, "SELECT")
    assert all(r.chosen for r in rows)
    checked_fake = SimpleNamespace(clips=[SimpleNamespace(path="first", chosen=False),
                                          SimpleNamespace(path="second", chosen=True)], _choices={})
    assert creature_browser.import_paths(checked_fake) == ["second"]
    fallback_fake = SimpleNamespace(clips=[SimpleNamespace(path="first", chosen=False)], _choices={})
    assert creature_browser.import_paths(fallback_fake) == ["first"]
    gc = bpy.ops.cd_animator.game_character.get_rna_type()
    assert all(gc.properties.get(name) is not None for name in
               ("level", "textures", "proportions", "gear", "cloth", "sway", "voice", "creature_clips"))


addon.register()
try:
    staticinfo_formats()
    chart_formats_and_graph()
    idx = packs.index()
    catalog = game_metadata(idx)
    with tempfile.TemporaryDirectory(prefix="cdanim-cache-") as cache, patch.object(packs, "cache_root", return_value=cache):
        game_operators(idx, catalog)
    print("Creature Browser validation passed")
finally:
    addon.unregister()
