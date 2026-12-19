# M6 — Validation & Regression Testing

Data: 19 dicembre 2026.

Branch: `feature/m1-m6`.
Base: M5 (`4b04b9a`).

## Obiettivo

Validazione finale integrazione e regressione della pipeline CD Animator fork
0.45.1: Creature Browser → import batch/import character → metadati/provenienza
→ preview reversibile → Inspector/misure M5. M6 non introduce controller,
anchor runtime, IK, foot locking o engine di animazione: aggiunge solo
l'esposizione diagnostica read-only dei punti di ingresso/uscita/contatto e i
test/documenti di collaudo.

## Modifiche applicative M6

- `cd_animator/motion.py`: arricchisce le finestre di contatto con posizioni
  mondo `begin/end/mean` e aggiunge `staging_points` derivati in sola lettura
  (entry, exit, contatti per piede, root travel, posizioni piedi
  armature/world, unità e nota esplicita "no runtime anchor system,
  controller, IK or foot locking").
- `cd_animator/inspector.py`: mostra nel report le righe `staging points
  (derived read-only; no runtime anchor/controller)` e i `contact points` per
  piede con posizioni mondo.
- `tests/check_m6_pipeline.py` (nuovo): 34 controlli sintetici.
- `tests/check_m6_ibex.py` (nuovo): 29 controlli reali sul riferimento Ibex.
- `docs/COORDINATES_UNITS.md` (nuovo): spazi, unità, tolleranze, segni.
- `docs/MANUAL_VALIDATION.md` (nuovo): protocollo di collaudo manuale.
- `docs/TECH_DEBT_BASELINE.md`: aggiunta valutazione M6 di impatto/blocco
  release dei 10 fallimenti, senza correggerli né ampliarli.
- `docs/M0-M6_REPORT.md` (nuovo): rapporto consolidato M0–M6.

## Copertura minima M6

| # | Requisito M6 | Verifica automatizzata | Esito |
|---|---|---|---|
| 1 | Full-body → Partial → Full-body | `check_m6_pipeline.test_preview_pipeline`: sequenza isolata full → partial head → partial pelvis → full con reset canali | PASS |
| 2 | Partial → Partial | stessa sequenza: nessun residuo del partial precedente | PASS |
| 3 | Isolated con NLA preesistente | traccia utente + `CD face` + `CD chains`; utente mutata, compagne visibili | PASS |
| 4 | Ripristino stack NLA | firma completa scena/Action/slot/NLA/pose/oggetto sorgenti dopo restore | PASS |
| 5 | Overlay partial su locomozione base | sintetico (`influence` 1/0.5, REPLACE/ADD) e reale Ibex (testa parziale su walk) | PASS |
| 6 | Action Slot e Fake User | Action multi-slot seleziona slot armatura; Fake User preservato; batch reale crea Fake User | PASS |
| 7 | Compatibilità Face e Chains | tracce compagne visibili in preview; `chains.bake`/`cloth.set_range` vietati in preview; `check_face`/`check_chains` baseline verdi | PASS |
| 8 | Preservazione metadati | snapshot import vs live dopo edit manuale curve/range/evento; save/reopen sintetico e reale Ibex | PASS |
| 9 | Batch Import senza duplicati | operatore `creature_import` reale due volte sulla stessa selezione: 2 importati, poi 0 importati/2 saltati, conteggio Action invariato | PASS |
| 10 | Provenienze multiple | contesti DefaultUpperMain/RideOnHorse sintetici e reali Ibex, blend summary non sovrascritti | PASS |
| 11 | Compatibilità file Blender esistenti | Action legacy 0.45.1 senza `cd_clipdata` salvata/riaperta: fallback `legacy_0.45.1`, nessuna migrazione automatica | PASS |
| 12 | Assenza modifiche Action sorgente | fingerprint profondo di curve/proprietà/eventi/fasi prima/dopo preview, Inspector, misure e staging | PASS |
| 13 | Prestazioni con centinaia di Action | 300 Action sintetiche: read/inspect/motion/report e 120 switch preview; cache limitate | PASS |
| extra | Regressione blocchi duplicati 0.45.1 | clip reale Ibex `cd_rd_prh_basic_00_00_abn_dam_05_00`: 45 blocchi, 2 blocchi per `B_Add_Tail_000/001/002`, 10 F-Curve uniche per osso, export 45 tracce con duplicati preservati | PASS |
| extra | Pipeline Browser → preview → Inspector | record reale Ibex: righe Browser con provenance, import operator, report batch, preview isolata/overlay, report Inspector con snapshot/live/moto/eventi/contatti/staging/provenienza | PASS |
| extra | Punti ingresso/uscita/contatto senza modificare Action | `staging_points` sintetici (scala oggetto 2) e reali walk Ibex (entry frame 0, exit frame 46, root 4.3 unità armature / 5.16 mondo, contatti con posizioni mondo) | PASS |

## Dettagli test M6

### `tests/check_m6_pipeline.py` — 34 controlli PASS

- Preview full/partial/partial/full, NLA preesistente e stack compagne.
- Overlay partial su base locomotion con influenza 1.0/0.5 e composizione
  REPLACE/ADD; base preservata.
- Multi-slot e Fake User; nessuna mutazione delle Action sorgente.
- Metadati: import structurato + due contesti + blend; modifica manuale di
  curve, range e `cd_meta`; snapshot import immutato, live aggiornato;
  Inspector senza mutazioni; save/reopen; Action legacy 0.45.1 in fallback.
- Staging read-only: entry/exit root e piedi in armature/world con scala
  oggetto 2; contact point world; stance ferma in mondo; nessuna modifica ad
  Action/scena/conteggio Action.
- Performance con 300 Action: tempi misurati nel runner isolato
  `create=0.006s read=0.003s inspect=0.025s motion=0.255s preview120=0.069s
  reports50=0.052s total=0.411s`; cache `analysis ≤ 256`,
  `motion ≤ 128`.

### `tests/check_m6_ibex.py` — 29 controlli PASS

- Record Base `Animal_AlpineIbex_10` (key 1002315), scheletro condiviso, scala
  modello 1.2.
- Browser Ibex → selezione walk e partial testa → `CDANIM_OT_creature_import`
  reale → due Action Fake User con metadati strutturati, `source_motion`,
  contesti Ibex e report batch; secondo import `Skipped: 2` senza duplicati.
- Preview isolata walk + overlay partial head su base: pelvis invariato
  (<1e-4), testa modificata; restore baseline e firme sorgenti invariate.
- Inspector reale: snapshot import, live, unità/spazi, root motion, loop,
  staging, eventi/fasi, contatti/gait, blend e provenienza.
- Staging reale walk: entry frame 0/exit 46, root net −4.3 armature / −5.16
  mondo, contatti con posizioni mondo; nessuna modifica Action.
- Regressione duplicati reale `cd_rd_prh_basic_00_00_abn_dam_05_00`: 45
  blocchi, duplicati `B_Add_Tail_000/001/002`, F-Curve uniche, export senza
  errori con 45 tracce e duplicati preservati, misurazione senza mutazioni.
- Edit manuale reale su walk (curva `B_MoveControl_01` + evento `cd_meta`) →
  snapshot import immutato, motion live aggiornato, save/reopen con metadati,
  provenienza, `source_motion`, evento e modifica curva persistiti; legacy
  props `cd_*` invariati.

## Regressione completa M6

Ambiente: Blender headless 5.3.0, profilo isolato, `--factory-startup`,
`PYTHONDONTWRITEBYTECODE=1`, fixture temporanee in `TMPDIR`; nessun asset
originale modificato. Log: `/tmp/opencode/m6-tests/logs/`.

Totale suite estesa M1–M6: **26 PASS / 10 FAIL su 36 esecuzioni**.
I 10 FAIL sono esattamente i fallimenti baseline preesistenti di
`docs/TECH_DEBT_BASELINE.md`: LOD `0x400` in 8 test, `check_gear`,
`check_mocap`. I 15 test baseline verdi restano invariati; tutti i test
M2–M6 e fork sono PASS.

| Test | Exit | Esito | Controlli |
|---|---:|---|---:|
| `tests/check_m6_pipeline.py` | 0 | PASS | 34 |
| `tests/check_m6_ibex.py` | 0 | PASS | 29 |
| `tests/check_motion.py` | 0 | PASS | 26 |
| `tests/check_ibex_motion.py` | 0 | PASS | 20 |
| `tests/check_analysis.py` | 0 | PASS | 23 |
| `tests/check_browser_provenance.py` | 0 | PASS | 12 |
| `tests/check_ibex_provenance.py` | 0 | PASS | 15 |
| `tests/check_clipdata.py` | 0 | PASS | 45 |
| `tests/check_clipdata_game.py` | 0 | PASS | 14 |
| `tests/check_preview.py` | 0 | PASS | 62 |
| `tests/check_preview_save.py` | 0 | PASS | 40 |
| `tests/validate_creature_browser.py` | 0 | PASS | baseline fork |
| test baseline verdi (15) | 0 | PASS | invariati |
| test baseline debt (10) | 1 | FAIL invariati | debito separato |

## Valutazione debito baseline per release

Dettaglio in `docs/TECH_DEBT_BASELINE.md`:

- **8 fallimenti LOD `0x400`**: bloccanti per una release che dichiari
  compatibilità completa di import/export LOD, nuovo clip, invio e retarget sul
  gioco corrente; non bloccanti per il sottoinsieme full-clip
  Browser/preview/metadati/Inspector/M5 validato qui, purché il limite sia
  dichiarato.
- **`check_gear`**: non bloccante funzionalmente (gear reale funziona); da
  aggiornare per una suite pubblica completamente verde.
- **`check_mocap`**: non bloccante per il core; bloccante per dichiarare
  verificato il flusso mocap finché la fixture pubblica `out/mocap/90_32.bvh`
  non è presente.

## Build di verifica

- File: `/tmp/opencode/m6-build-final/cd_animator-0.45.1.zip`
- Dimensione: 300648 byte; 51 file.
- SHA-256: `04977b5ba759c3c64ce9cf175ff5e9d98df7a944e8738a6865f282e4e703dbf4`.
- Contenuti identici byte per byte ai 51 file correnti di `cd_animator`.
- Nota: questo era lo ZIP storico della validazione M6 (versione `0.45.1`,
  nessuna installazione eseguita in quella fase), congelato al commit
  `aa93be0`. Dopo l'approvazione M6 l'implementazione è stata congelata e
  confezionata come build di collaudo **`0.46.0-rc.2`** (manifest numerico
  `0.46.0`, `release_tag = "0.46.0-rc.2"`, ZIP
  `/tmp/opencode/m6-rc2-build-final/cd_animator-0.46.0-rc.2.zip`, SHA-256
  `30bc5b163dd5f9e6e595f912326a01b0737debf77152727e17f2dfde6e03f40c`) e
  installata in Blender 5.3 dopo backup/rimozione della 0.45.1; dettagli in
  `docs/RELEASE_0.46.0-rc.2.md`.
- Protocollo manuale: `docs/MANUAL_VALIDATION.md`.
- Coordinate/unità/tolleranze/segni: `docs/COORDINATES_UNITS.md`.

## Limiti

- Validazione riproducibile solo su Blender 5.3.0 headless; nessuna
  dichiarazione per 4.4/4.5/5.2 non ritestate in questo fork.
- I 10 fallimenti baseline restano aperti e separati, non corretti in M6.
- Nessun sistema anchor runtime/controller/IK/foot locking: `staging_points`
  sono dati diagnostici ricavabili in sola lettura, non un formato di runtime.
- Uso runtime di root motion, blend e semantica di eventi/fasi resta
  rispettivamente ipotesi/non decodificato come documentato in M4/M5.
