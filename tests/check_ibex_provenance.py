"""Validate M4 directional motion-blend provenance against the Alpine Ibex reference.

    blender -b --factory-startup --python-exit-code 1 --python tests/check_ibex_provenance.py -- [game folder]

Uses the game's Base CharacterInfo record Animal_AlpineIbex_10 (key 1002315)
and the P0/P0.01 counts as a validation reference, without hardcoding any of
these values in the add-on code.
"""

import os
import re
import sys
from types import SimpleNamespace
from unittest.mock import patch

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cd_animator  # noqa: E402
from cd_animator import clipdata, creature_browser, creatures, packs  # noqa: E402
from cd_animator.formats import paa_codec  # noqa: E402

FAILS = 0


class _Items(list):
    def add(self):
        row = SimpleNamespace()
        self.append(row)
        return row

    def clear(self):
        super().clear()


class _BrowserOp:
    def __init__(self, record):
        self.records = _Items([SimpleNamespace(source=record.source, path=str(record.key))])
        self.clips = _Items()
        self.issues = _Items()
        self.record_index = 0
        self.clip_index = -1
        self.issue_index = 0
        self.clip_view = "EXPLICIT"
        self.clip_query = ""
        self.slot_filter = ""
        self.show_direct = self.show_included = self.show_blend = self.show_candidates = True
        self._choices = {}
        self._choice_record = None
        self.count_direct = self.count_included = self.count_blend = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


DIRECTIONAL = re.compile(r"_(?:fl|fr|bl|br|[flrb])_[lr](?:_|$)")


def main():
    global FAILS
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    cd_animator.register()
    try:
        if argv:
            packs.game_folder = lambda context=None: argv[0]
        idx = packs.index()
        catalog = creatures.catalog(idx)
        record = catalog.records.get((packs.BASE, 1002315))
        report(record is not None and record.name == "Animal_AlpineIbex_10",
               "Ibex validation record is Base Animal_AlpineIbex_10 (key 1002315)")
        if record is None:
            return
        details = catalog.details(record)
        animations = catalog.animations(details)
        compatible = set(animations.clips)
        provenance = clipdata.record_provenance(idx, catalog, record)
        clips = provenance["clips"]

        def slot_set(name):
            return {e["context"]["package_slot"] for e in clips.get(name, [])}

        def refs(name):
            return [e["references"] for e in clips.get(name, [])]

        # Ownership-filtered counts for the same P0/P0.01 graph: union 576
        # (D 407, R 365, both 196, onlyD 211, onlyR 169).
        d_slots = {name for name in compatible if "DefaultUpperMain" in slot_set(name)}
        r_slots = {name for name in compatible if "RideOnHorse" in slot_set(name)}
        report(len(compatible) == 576 and len(d_slots) == 407 and len(r_slots) == 365
               and len(d_slots & r_slots) == 196 and len(d_slots - r_slots) == 211
               and len(r_slots - d_slots) == 169,
               "compatible graph split matches ownership-filtered DefaultUpperMain/RideOnHorse counts")

        directional = sorted(name for name in compatible
                             if DIRECTIONAL.search(name.rsplit("/", 1)[-1]))
        d_dir = {name for name in directional if "DefaultUpperMain" in slot_set(name)}
        r_dir = {name for name in directional if "RideOnHorse" in slot_set(name)}
        report(len(directional) == 134 and len(d_dir) == 74 and len(r_dir) == 134
               and len(r_dir - d_dir) == 60,
               "134 directional turning variants split 74 D / 134 R / 60 R-only")

        blend_only = all(any(r["blends"] for r in refs(name))
                         and not any(r["direct_nodes"] or r["included_nodes"] for r in refs(name))
                         for name in directional)
        report(blend_only,
               "directional variants are reachable only through motion blend examples")

        examples_ok = True
        slots_ok = True
        for name in directional:
            entries = clips.get(name, [])
            blend_refs = [b for e in entries for b in e["references"]["blends"]]
            if not blend_refs or not all(b.get("slot") is not None and b.get("example_indices")
                                         for b in blend_refs):
                examples_ok = False
            if any(b.get("examples") and any(not isinstance(x.get("parameters"), list)
                                            for x in b["examples"]) for b in blend_refs):
                examples_ok = False
            # Browser helper must expose slots and only Motion Blend for these rows.
            slots, kinds = creature_browser.provenance_summary(entries)
            if not slots or kinds != ["Motion Blend"]:
                slots_ok = False
            if any(e["compatibility"]["status"] != "compatible" for e in entries):
                slots_ok = False
        report(examples_ok, "directional blend references carry slot, example indices and parameters")
        report(slots_ok,
               "browser summary keeps package slots and classifies directional clips as Motion Blend only")
        additive_probe = next((name for name in animations.additive if clips.get(name.lower())), None)
        report(additive_probe is not None
               and all(e["compatibility"]["status"] == "additive"
                       for e in clips[additive_probe.lower()]),
               "additive candidates keep a separate compatibility status in provenance")
        report(all(creature_browser.clip_visible(clips[name], slot_filter=slot,
                                                 show_direct=False, show_included=False,
                                                 show_blend=True)
                   for name in directional for slot in slot_set(name)),
               "combinable slot + Motion Blend filter selects every directional variant")

        # Directional blend parameter metadata from the same record.
        def blend_for(suffix):
            return next((summary for path, summary in provenance["blends"].items()
                         if path.endswith(suffix)), None)

        locomotion = blend_for("/locomotion.motionblending")
        locomotion_f = blend_for("/locomotion_f.motionblending")
        movelv2 = blend_for("/horse_movelv2.motionblending")
        rodeo = blend_for("/rodeo.motionblending")
        swim = blend_for("/swim_ride_horse_move.motionblending")
        dims = [d.get("name") for d in (locomotion or {}).get("dimensions", [])]
        report(locomotion is not None and dims == ["MovingSpeedRightInLocal", "MovingSpeedForwardInLocal",
                                                   "TurningSpeed"]
               and len(locomotion.get("parameter_min_max", [])) == 6
               and locomotion.get("example_count") == 114,
               "locomotion blend exposes Right/Forward/TurningSpeed dimensions and 114 examples")
        report(locomotion_f is not None and len(locomotion_f.get("dimensions", [])) == 2
               and all(d.get("name") != "TurningSpeed" for d in locomotion_f["dimensions"])
               and locomotion_f.get("example_count") == 38,
               "locomotion_f remains a two-axis blend without TurningSpeed")
        report(all(b is not None for b in (movelv2, rodeo, swim))
               and movelv2.get("example_count") == 74 and rodeo.get("example_count") == 25
               and swim.get("example_count") == 6,
               "secondary directional blends keep their expected example counts")
        report("TurningSpeed" in " ".join(dims)
               and all(any(d.get("name") == "TurningSpeed" for d in b.get("dimensions", []))
                       for b in (movelv2, rodeo)),
               "directional turning dimension is present in movelv2/rodeo metadata")

        # Browser list/filter integration on the real Ibex record, with full
        # clip decoding forbidden: provenance/list work decodes headers only.
        op = _BrowserOp(record)
        fresh = creatures.Catalog(idx)
        with patch.object(creature_browser.creatures, "catalog", return_value=fresh), \
                patch.object(paa_codec, "decode_file", side_effect=AssertionError("full clip decode during list")):
            creature_browser._apply_clips(op, bpy.context)
            report(op.clip_count == 576 and len(op.clips) == 576
                   and op._slot_options == ["DefaultUpperMain", "RideOnHorse"]
                   and all(row.kinds and row.slots for row in op.clips),
                   "browser builds 576 verified rows with kinds/slots without decoding any clip keys")
            op.show_included = False
            op.show_direct = False
            op.show_blend = True
            op.slot_filter = "RideOnHorse"
            creature_browser._apply_clips(op, bpy.context)
            expected = sum(1 for name in compatible
                           if "RideOnHorse" in slot_set(name)
                           and any(e["references"]["blends"] for e in clips[name]
                                   if e["context"]["package_slot"] == "RideOnHorse"))
            report(op.clip_count == expected and len(op.clips) == expected
                   and all("Motion Blend" in row.kinds for row in op.clips),
                   f"combinable RideOnHorse + Motion Blend filter returns {expected} clips")
            op.clip_view = "CANDIDATES"
            op.slot_filter = ""
            creature_browser._apply_clips(op, bpy.context)
            expected_candidates = catalog.candidates(details)
            report(op.clip_count == len(expected_candidates)
                   and all(row.kind == "Candidate" for row in op.clips[:20]),
                   "folder candidates remain a separate unverified view")
            op.clip_view = "EXPLICIT"
            op.show_candidates = False
            creature_browser._apply_clips(op, bpy.context)
            report(op.clip_count > 0 and all(row.kind != "Candidate" for row in op.clips[:20]),
                   "candidate toggle does not alter explicit referenced rows")
            op.show_direct = op.show_included = op.show_blend = True
            op.slot_filter = ""
            op.show_additive = True
            creature_browser._apply_clips(op, bpy.context)
            expected_additive = sum(
                1 for name in animations.additive
                if creature_browser.clip_visible(clips.get(name.lower(), []),
                                                 show_direct=op.show_direct,
                                                 show_included=op.show_included,
                                                 show_blend=op.show_blend))
            report(op.clip_count == 576 + expected_additive
                   and any(row.kind == "Additive candidate" for row in op.clips[:600]),
                   "additive candidates are opt-in and labeled separately from compatible rows")
    finally:
        try:
            cd_animator.unregister()
        except (RuntimeError, ValueError):
            pass
    print("PASS" if not FAILS else f"FAIL: {FAILS} checks")
    sys.stdout.flush()
    return FAILS


if __name__ == "__main__":
    os._exit(0 if main() == 0 else 1)
