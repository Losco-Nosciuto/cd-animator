"""Check structured metadata provenance resolved from the game's records (M3).

    blender -b --factory-startup --python-exit-code 1 --python tests/check_clipdata_game.py -- [game folder]

Reads the installed game's packs to verify that CharacterInfo/package/chart/
include/blend provenance is resolved with separate package slots, compatibility
evidence and non-destructive merging. Synthetic Actions are used for the merge
checks, so no game assets are copied or modified.
"""

import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cd_animator  # noqa: E402
from cd_animator import clipdata, creatures, packs  # noqa: E402

FAILS = 0


def report(ok, what):
    global FAILS
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    sys.stdout.flush()
    if not ok:
        FAILS += 1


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
        if record is None:
            record = next((r for r in catalog.records.values()
                           if r.source == packs.BASE and "AlpineIbex" in r.name), None)
        report(record is not None, "Alpine Ibex CharacterInfo record is available")
        if record is None:
            return
        details = catalog.details(record)
        slots = {slot for _package, charts in details.packages for slot, _chart in charts}
        report({"DefaultUpperMain", "RideOnHorse"} <= slots,
               "package exposes distinct DefaultUpperMain and RideOnHorse slots")
        provenance = clipdata.record_provenance(idx, catalog, record)
        clips = provenance["clips"]
        report(len(clips) > 5000 and len(provenance["blends"]) > 10,
               f"provenance graph resolved {len(clips):,} clips and "
               f"{len(provenance['blends']):,} blend summaries")

        entries = [e for rows in clips.values() for e in rows]
        report(all(e["context"]["character"]["key"] == record.key
                   and e["context"]["character"]["source"] == record.source
                   and e["context"]["package"] == "CD_R0001_Horse"
                   and e["context"]["root_chart"].startswith("actionchart/bin__/")
                   for e in entries),
               "contexts carry CharacterInfo source/key/name, package and root chart")
        report(any(e["references"]["direct_nodes"] for e in entries)
               and any(e["references"]["included_nodes"] for e in entries)
               and any(e["references"]["blends"] for e in entries),
               "direct chart nodes, included-chart nodes and blend references stay distinct")
        included = next(e for e in entries if e["references"]["included_nodes"])
        via = included["references"]["included_nodes"][0].get("via", [])
        report(len(via) >= 2 and via[0] == included["context"]["root_chart"]
               and via[-1] == included["references"]["included_nodes"][0]["chart"],
               "included-chart references carry their root-to-chart include chain")
        blend_ref = next(b for e in entries for b in e["references"]["blends"])
        summary = provenance["blends"].get(blend_ref["blend"])
        report(summary is not None and "dimensions" in summary
               and "parameter_min_max" in summary and "example_count" in summary
               and blend_ref["slot"] >= 0,
               "blend references keep slot index, example indices and compact parameters")
        report(any(e["compatibility"]["status"] == "compatible" for e in entries)
               and any(e["compatibility"]["status"] == "rejected" for e in entries),
               "compatibility status is attached per context without hiding rejected clips")
        multi = next((name for name, rows in clips.items()
                      if {e["context"]["package_slot"] for e in rows} == {"DefaultUpperMain", "RideOnHorse"}),
                     None)
        report(multi is not None,
               "a clip shared by both package slots keeps both contexts")
        if multi is None:
            return

        # Non-destructive merge on a synthetic Action: same package roots from
        # a second CharacterInfo record adds a new context without overwriting
        # the first one.
        action = bpy.data.actions.new("MetaGameProbe")
        action.use_fake_user = True
        clipdata.attach_record_provenance({multi: action}, idx, catalog, record)
        first = clipdata.read(action)["provenance"]
        report(len(first["contexts"]) == 2
               and all(c["context"]["character"]["key"] == record.key for c in first["contexts"]),
               "attach_record_provenance stores all contexts for the imported clip")
        blend_clip = next((name for name, rows in clips.items()
                           if any(e["references"]["blends"] for e in rows)), None)
        blend_action = bpy.data.actions.new("MetaBlendProbe")
        blend_action.use_fake_user = True
        if blend_clip is not None:
            clipdata.attach_record_provenance({blend_clip: blend_action}, idx, catalog, record)
        blend_prov = clipdata.read(blend_action)["provenance"]
        report(blend_clip is not None and len(blend_prov["blends"]) > 0
               and all(path in provenance["blends"] for path in blend_prov["blends"])
               and len(blend_prov["blends"]) < len(provenance["blends"]),
               "only blend summaries referenced by the clip are stored")
        other = None
        for candidate in catalog.records.values():
            if candidate.source == record.source and candidate.key == record.key:
                continue
            d = catalog.details(candidate)
            if {package for package, _charts in d.packages} == {"CD_R0001_Horse"}:
                other = candidate
                break
        report(other is not None, "a second CharacterInfo record sharing the package exists")
        if other is not None:
            clipdata.attach_record_provenance({multi: action}, idx, catalog, other)
            merged = clipdata.read(action)["provenance"]
            keys = {c["context"]["character"]["key"] for c in merged["contexts"]}
            report(len(merged["contexts"]) == 4 and {record.key, other.key} <= keys,
                   "merging another CharacterInfo appends provenance and preserves the first")
            clipdata.attach_record_provenance({multi: action}, idx, catalog, other)
            again = clipdata.read(action)["provenance"]
            report(len(again["contexts"]) == 4,
                   "repeating the same CharacterInfo analysis does not duplicate contexts")
    finally:
        try:
            cd_animator.unregister()
        except (RuntimeError, ValueError):
            pass
    print("PASS" if not FAILS else f"FAIL: {FAILS} checks")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
    os._exit(0 if FAILS == 0 else 1)
