> **Superata da `0.46.0-rc.3`** (correzione UX dell'Animation Inspector;
> il bugfix soft lock multi-clip resta incluso). Per il collaudo usare
> `docs/RELEASE_0.46.0-rc.3.md` e `cd_animator-0.46.0-rc.3.zip`; questa
> scheda resta come riferimento storico.

# Build di collaudo 0.46.0-rc.2

Data: 19 dicembre 2026.

Questa build sostituisce `0.46.0-rc.1` dopo il soft lock riscontrato durante il
collaudo manuale con **Import character** multi-clip sullo stambecco.

## Identità e modifiche

- Implementazione M0–M6 congelata al commit `aa93be0`; correzione bugfix
  successiva (commit locale nel ramo `feature/m1-m6`) limitata a:
  - `cd_animator/anim.py`: `activate_clip(..., simulate=True)`; con
    `simulate=False` aggiorna Action/slot/face layer/range senza eseguire
    `chains.bake`/`cloth.set_range`.
  - `cd_animator/__init__.py`: `_build_character` importa i clip con
    `activate=False`, applica Action/slot/face layer in ordine con
    `simulate=False`, poi esegue la simulazione chains/cloth **una sola volta**
    sullo stato finale (Action attiva + eventuale facciale).
  - `tests/check_import_activation.py`: regressione sintetica e reale Ibex.
- Manifest Blender:
  - `version = "0.46.0"` (versione numerica compatibile con Blender, invariata);
  - `release_tag = "0.46.0-rc.2"`.
- `bl_info["version"]`: `(0, 46, 0)`.
- `CHANGELOG.md`: sezione `# CD Animator 0.46.0-rc.2` con il bugfix; la
  sezione `0.46.0-rc.1` resta come storico.
- I 10 fallimenti baseline restano separati in `docs/TECH_DEBT_BASELINE.md` e
  non sono stati corretti.

## Root cause del soft lock

Diagnosi sul processo Blender bloccato (PID 263038):
`py-spy dump --pid 263038 --locals --nonblocking` mostrava lo stack:

```
CDANIM_OT_game_character.execute
  _build_character (__init__.py:761)
    anim.import_clip (anim.py:222)
      activate_clip (anim.py:252)
        chains.bake (chains.py:447)
          solve / scene.frame_set (chains.py:436)
```

- L'utente aveva selezionato/importato tutti i **627 clip compatibili** tramite
  **Import character** dal Creature Browser (cache clip popolata con 1.210
  `.paa`, inclusi i LOD).
- Il personaggio Ibex ha 7 ossa sway (`hair_...:Sway_*`, `tail_...:Sway_*`)
  con `cd_chain=True`. Ogni `anim.import_clip(... activate=True)` chiamava
  `activate_clip`, che eseguiva `chains.bake` sull'intero range del clip (e,
  dopo l'aggiunta di una facciale lunga, fino a 240 frame) per **ogni** clip.
- 627 clip × bake completo (4 subtick/frame × 10 iterazioni di vincoli, più
  `scene.frame_set` per frame) bloccava il thread principale della UI per
  molti minuti, con picchi multi-core; il plugin non era morto ma la UI era
  saturata. Il processo è stato terminato dopo aver conservato l'autosave.

## Correzione

- `activate_clip` accetta `simulate=True/False`: con `False` applica subito
  Action/slot/faccia/range (mantenendo l'ordine body/faccia originale) ma
  rimanda la simulazione.
- `_build_character` importa tutti i clip senza attivazione, applica gli stati
  con `simulate=False` e infine chiama una sola volta
  `activate_clip(..., active, layer=False, simulate=True)`.
- Risultato: un solo `chains.bake`/`cloth.set_range` sullo stato finale,
  invece di uno per clip; nessuna modifica alla semantica di preview/face/
  Action o ai metadati.

Misure headless (profilo isolato):
- Ibex, 3 clip + 3 mesh: **3.50 s** totali, `chains.bake` chiamato **1 volta**;
- Ibex, stress 627 clip: **18.7 s** totali, `chains.bake` chiamato **1 volta**
  (nessun blocco di minuti);
- `tests/check_import_activation.py`: PASS (7 controlli);
- regressioni mirate `check_face`, `check_chains`, `check_character`,
  `check_bake`, `check_m6_pipeline`, `check_preview`: tutte PASS.

## ZIP installabile e installazione

- File build:
  `/tmp/opencode/m6-rc2-build-final/cd_animator-0.46.0-rc.2.zip`
- Copia persistente:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-0.46.0-rc.2-20261219-232511.zip`
  (con `.sha256` verificabile).
- Dimensione: **302422 byte**, 51 file.
- SHA-256:
  `30bc5b163dd5f9e6e595f912326a01b0737debf77152727e17f2dfde6e03f40c`.
- Manifest interno: `version = "0.46.0"`, `release_tag = "0.46.0-rc.2"`.
- Vecchia installazione rc.1 rimossa e sostituita in Blender 5.3 con
  `extension remove cd_animator` + `install-file -r user_default -e`; file
  installati identici byte per byte allo ZIP; manifest installato SHA-256
  `583aceb3f9749f5231ba0e2a4f47f537ca808fd99f64c8a067ab499bf2e653c5`.

## Backup e recupero

- Backup ripristinabile della versione installata 0.45.1 (creato prima
  dell'installazione rc.1, invariato):
  - tar:
    `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-installed-0.45.1-20261219-230819.tar.gz`
    (SHA-256 `e5205e853274f5ed5b95100f0c8ff0ea383440b98ace8ad6cd0684d33c503a36`);
  - directory con `SHA256SUMS.tsv` verificato e `pre-install-userpref.blend`:
    `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-installed-0.45.1-20261219-230819/`.
- Vecchio ZIP rc.1 (superato, non usare per nuovo collaudo):
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-0.46.0-rc.1-20261219-230819.zip`
  (SHA-256 `5467cb060dbe3d949a04c005494ec474b1671f8b51ffda8429cad69282ce35a6`).
- Autosave del processo bloccato conservato prima della chiusura:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-softlock-autosave-263038-20261219-232340.blend`
  (SHA-256 `9e844deeece15b8aaf34d9bb6a3aaab03ff0ad68bce1680ac45ba0db6d01b72d`).
- Backup M0 originale invariato (SHA-256
  `b03dc6a03acc250268d012e3c1bcdc86a013fdec2b56fb0f8c3b4ccc5e1911bd`).

## Stato e vincoli

- Build di collaudo manuale: usare `0.46.0-rc.2` e il protocollo
  `docs/MANUAL_VALIDATION.md`.
- Nessuna release finale `0.46.0`, nessun merge, push, tag o pubblicazione.
- Nessuna correzione al debito tecnico baseline.
