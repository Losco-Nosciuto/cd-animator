# CD Animator fork — Rapporto consolidato M0–M6

Data: 19 dicembre 2026.

Branch: `feature/m1-m6` (base congelata `import/0.45.1-baseline` = `4dcba4b`).
Implementazione M0–M6 congelata al commit `aa93be0` (versione storica `0.45.1`).
Build di collaudo successiva all'approvazione M6: **`0.46.0-rc.3`**
(manifest numerico `0.46.0`, `release_tag = "0.46.0-rc.3"`), dettagli in
[RELEASE_0.46.0-rc.3.md](RELEASE_0.46.0-rc.3.md).
Ambiente di validazione: Blender headless `5.3.0` (`02f0899d78e3`), profili
isolati, `--factory-startup`, `PYTHONDONTWRITEBYTECODE=1`, fixture temporanee
in `TMPDIR`; gioco letto in sola lettura.

## 1. Sintesi

M0–M6 hanno prodotto un fork locale validato di CD Animator 0.45.1 con:

- **M0**: fork, baseline `0.45.1` sul branch `import/0.45.1-baseline`, backup
  completo con manifest e test di parità fork.
- **M1**: baseline test ripetibile su Blender 5.3.0 e gioco corrente: 15 PASS
  (incluso `validate_creature_browser`), 10 FAIL preesistenti documentati e
  tenuti separati.
- **M2**: preview reversibile isolata/overlay/NLA con snapshot e rollback di
  scena, posa, Action/slot, NLA, oggetto; gestione save/Save As, riapertura,
  undo/redo, handler di vita.
- **M3**: metadati strutturati `cdanim.clipdata` versionati in
  `Action["cd_clipdata"]`, snapshot import, contesti di provenienza multipli,
  fallback legacy 0.45.1 senza mutazioni, cache e merge non distruttivo.
- **M4**: Creature Browser con contesti non esclusivi e filtri combinabili,
  analisi live vs snapshot import, report Inspector, cache condivise,
  classificazione con evidenza separata (fatti/ipotesi/non decodificato),
  analisi sorgente on-demand senza decodifica nella lista.
- **M5**: diagnostica moto/root/skeletal/world, unità e scala oggetto separate,
  displacement/traiettoria/velocità/yaw/rotazione/loop, eventi/fasi raw con
  semantiche ignote esplicite, contatti/gait e confronto parametri
  Right/Forward/TurningSpeed, validazione Ibex.
- **M6**: validazione finale end-to-end Browser → import → metadati → preview →
  Inspector, persistenza dopo edit manuali/save/reopen, regressione blocchi
  duplicati `B_Add_Tail_000..002`, staging points diagnostici read-only,
  performance con 300 Action, rapporto consolidato, protocollo manuale e ZIP
  installabile di validazione.

Nessuna modifica agli asset originali di gioco, alle directory vecchie, ai
backup M0 o all'installazione Blender 0.45.1 esistente. Nessun push, merge,
release, tag, PR pubblica o installazione definitiva.

## 2. Milestone, commit e documenti

| Milestone | Commit principali | Documento | Contenuto |
|---|---|---|---|
| M0 | `4dcba4b` | `docs/M1_BASELINE.md`, `HANDOFF.md` | fork baseline 0.45.1, backup M0, parità package/test fork |
| M1 | `573b979` | `docs/M1_BASELINE.md` | suite baseline 15 PASS / 10 FAIL, cause e riferimento regressione |
| M2 | `068f8f9`, `ba442a4`, `013e4c7` | `docs/M2_PREVIEW.md` | preview isolata/overlay/NLA, save/reopen, undo/redo, rollback |
| M3 | `f5269f7`, `f9eb02c` | `docs/M3_METADATA.md` | `cdanim.clipdata`, provenienza, merge, legacy fallback, cache |
| M4 | `038747a`, `3b5495f` | `docs/M4_BROWSER.md` | browser contesti/filtri, analisi live/source, Inspector, performance |
| M5 | `7789533`, `4b04b9a` | `docs/M5_MOTION.md` | moto/root/world, eventi/fasi, contatti/gait, blend, Ibex |
| M6 | `261e862` (implementativo; questo report nel commit successivo) | `docs/M6_VALIDATION.md`, `docs/COORDINATES_UNITS.md`, `docs/MANUAL_VALIDATION.md`, questo report | validazione integrata, staging read-only, persistenza, performance, collaudo |

Altri documenti di supporto: `docs/TECH_DEBT_BASELINE.md` (registro separato
dei 10 fallimenti e valutazione di blocco release), `docs/sidebar.md`,
`README.md`.

## 3. Architettura risultante

### 3.1 Metadati e proprietà Action

- `Action["cd_clipdata"]` (JSON compatto, schema `cdanim.clipdata` v1) separa:
  identità/hash sorgente, dati intrinseci raw (flag/tag/LOD/durata/lead),
  struttura canali, classificazione con evidenza, provenienza non esclusiva,
  riepiloghi blend, `source_motion` raw (aggiunto M5), eventi/fasi esposti live
  da `cd_meta`.
- Tutte le proprietà legacy `cd_*` (`cd_source`, `cd_lod`, `cd_duration`,
  `cd_rec1`, `cd_blocks`, `cd_template`, `cd_face`, `cd_batch_*`, `cd_key`,
  `cd_loop`, `cd_sound`, `cd_prop`, `cd_plays`) sono preservate; le Action
  0.45.1 senza `cd_clipdata` usano fallback `legacy_0.45.1` senza migrazione
  automatica.
- `cd_meta` resta la fonte proprietaria di eventi/fasi; `clipdata.read` li
  espone aggiornati senza duplicarli nel JSON.

### 3.2 Creature Browser e provenienza

- Risoluzione da `CharacterInfo` → appearance/modello/scheletro → package e
  chart radice/include → nodi diretti, inclusioni e motion blend.
- Contesti non esclusivi per CharacterInfo/package/package_slot/root_chart/
  skeleton, deduplicati e uniti senza sovrascrivere; `DefaultUpperMain` e
  `RideOnHorse` distinti.
- Filtri combinabili Package slot / Direct / Included chart / Motion blend /
  Folder candidates; Folder candidates resta non verificato.
- Lista costruita senza decodifica completa delle clip; analisi sorgente
  on-demand con cache invalidabile.

### 3.3 Preview reversibile

- `PreviewSession` con modalità ISOLATED / OVERLAY / NLA e snapshot coordinato
  per scena; ripristina Action/slot, NLA, posa, oggetto, range/FPS/frame e
  flag di valutazione.
- Tracce compagne `CD face` e `CD chains` preservate; tracce utente mutata solo
  temporaneamente in isolamento; nessuna cottura chains/cloth dalla preview.
- Save/Save As durante preview scrivono il baseline pre-preview e riprendono
  dopo; load/exit/undo/redo invalidano o ripristinano correttamente.

### 3.4 Inspector e diagnostica M5/M6

- `inspector.action_report_text` confronta snapshot import vs misura live
  F-Curve, più provenienza, classificazione, moto, eventi/fasi, contatti/gait,
  confronto parametri blend, staging points e sezioni verified/hypothesis/
  undecoded.
- `motion.measure_action` valuta le pose direttamente da F-Curve + rest matrix
  senza mutare scena/Action; cache con digest deterministico e invalidazione
  per edit curve/range, rig, oggetto (scala) e contesto.
- `staging_points` (M6) derivano entry/exit/contact point read-only in
  armature-local e mondo; non sono un sistema anchor runtime né un controller.

## 4. Coordinate, unità, tolleranze e segni

Documento completo: `docs/COORDINATES_UNITS.md`.

- Gioco: left-handed, +Y up, facing −Z, sinistra +X; Blender: right-handed,
  +Z up, facing −Y, sinistra +X; conversione Y↔Z, quaternioni e basis osso
  `C^-1 K C` con `cd_axis`.
- Spazi separati: sorgente raw, pose-basis importato, armature-local, Blender
  world; scala oggetto solo in world; `ref_scale` sorgente riportato ma non
  applicato; nessuna ipotesi metro = unità sorgente.
- Convenzione proiezione armature-local: forward `−Y`, right `−X`, up `+Z`
  (dedotta da `convert.py` e marcata come tale); yaw effettivo = twist firmato
  accumulato attorno a +Z.
- Segni verificati su Ibex: `turn_l_90` yaw ≈ +89°, `turn_r_90` ≈ −89°;
  `TurningSpeed` ha segno opposto allo yaw Blender (`r = −0.99999`) e viene
  riportato letteralmente.
- Tolleranze: loop 1e-4 unità armature / 0.1°; contatti soglia velocità
  `1.0` unità mondo/s oppure `0.5 ×` mediana piede, altezza `0.05` unità mondo;
  eventi oltre durata `+0.05 s`, degeneri se durata ≥ 90%; tolleranze di
  classificazione canali e cache documentate nel testo dedicato.

## 5. Validazione e regressioni

### 5.1 Test dedicati per milestone

| Test | Ambito | Esito M6 |
|---|---|---|
| `tests/check_preview.py` | M2 preview isolamento/overlay/NLA/rollback | PASS (62) |
| `tests/check_preview_save.py` | M2 save/reopen/undo-redo | PASS (40) |
| `tests/check_clipdata.py` | M3 metadati, legacy, merge, persistenza | PASS (45) |
| `tests/check_clipdata_game.py` | M3 provenienza reale gioco | PASS (14) |
| `tests/check_analysis.py` | M4 live vs snapshot, cache sorgente | PASS (23) |
| `tests/check_browser_provenance.py` | M4 filtri/contesti/dettagli | PASS (12) |
| `tests/check_ibex_provenance.py` | M4 validazione stambecco/blend | PASS (15) |
| `tests/check_motion.py` | M5 moto/eventi/contatti/blend sintetici | PASS (26) |
| `tests/check_ibex_motion.py` | M5 validazione cinematica Ibex | PASS (20) |
| `tests/check_m6_pipeline.py` | M6 preview, persistenza, staging, performance | PASS (34) |
| `tests/check_m6_ibex.py` | M6 pipeline reale Browser→preview→Inspector, duplicati, persistenza | PASS (29) |
| `tests/validate_creature_browser.py` | baseline fork | PASS |

### 5.2 Suite completa M6

Risultato: **26 PASS / 10 FAIL su 36 esecuzioni**.
I 10 FAIL sono identici al baseline M1 e registrati separatamente in
`docs/TECH_DEBT_BASELINE.md`:

- 8 fallimenti per flag LOD header `0x400`: `check_import`, `check_export`,
  `check_new_clip`, `check_packs`, `check_new_name`, `check_retarget`,
  `check_send`, `check_skeletons`;
- `check_gear`: 3 asserzioni di tabella obsolete (named-header/iteminfo 7073
  vs 7064), funzionalità gear OK;
- `check_mocap`: fixture esterna CMU `out/mocap/90_32.bvh` assente.

I 15 test baseline verdi restano invariati; tutti i test M2–M6, fork e i due
nuovi test M6 sono PASS. Log: `/tmp/opencode/m6-tests/logs/`.

### 5.3 Copertura M6 e regressione duplicati

Copertura dei 13 punti M6 e della regressione duplicati in
`docs/M6_VALIDATION.md`. In particolare:

- clip reale Ibex `cd_rd_prh_basic_00_00_abn_dam_05_00`:
  `B_Add_Tail_000/001/002` hanno due blocchi grezzi ciascuno (45 blocchi
  totali); import conserva blocchi/metadati `duplicate_tracks` e una sola
  F-Curve per canale (10 curve per osso); export di 45 tracce conserva i
  duplicati e decodifica senza errori; misure/Inspector non mutano l'Action.
- persistenza reale e sintetica dopo modifica manuale di curve/range/eventi e
  save/reopen; Action legacy 0.45.1 riaperta senza migrazione;
- staging points reali `walk_f_step3_00`: entry frame 0, exit frame 46, root
  net −4.3 armature-local / −5.16 mondo (scala 1.2), contatti con posizioni
  mondo; nessuna mutazione Action.

### 5.4 Performance

- M4 (Ibex 627 righe Browser, benchmark singola esecuzione): primo refresh
  esplicito 1.03 s baseline 0.45.1 → 2.03 s M4 (costruzione iniziale grafo
  provenienza); refresh ricerca in cache 0.495 ms → 0.893 ms; vista candidati
  4.43 ms → 5.40 ms; secondo record stessi root/package 0.515 ms → 8.30 ms
  (da ~2.27 s prima della cache strutturale condivisa); lista costruita senza
  `paa_codec.decode_file`.
- M5: misura cinematica di clip Ibex reali circa 0.004–0.017 s per clip nel
  probe headless; `measure_action` in sola lettura da F-Curve.
- M6 (test sintetico isolato con 300 Action): `create=0.006s`,
  `read=0.003s`, `inspect=0.025s`, `motion=0.255s`, 120 switch preview
  `0.069s`, 50 report Inspector `0.052s`, totale `0.411s`; cache limitate
  (`analysis ≤ 256`, `motion ≤ 128`).

## 6. Build di verifica

Tutti gli ZIP sono stati costruiti fuori repository con
`blender --command extension build --source-dir cd_animator --output-dir ...`
e confrontati byte per byte con `cd_animator/`; nessuna installazione
definitiva.

| Milestone | ZIP | Byte | File | SHA-256 |
|---|---|---:|---:|---|
| M1 | `/tmp/opencode/m1-build/cd_animator-0.45.1.zip` | 243118 | 46 | `473877491063a18a69c702701fff6fbe81169de6b6ea271b8cd0879f96414ff5` |
| M2 | `/tmp/opencode/m2-build-final/cd_animator-0.45.1.zip` | 253193 | 47 | `d1c489d28241780b124946fd173f4ad9cf7e4dff26b657fa4b70ef4e8a32d709` |
| M3 | `/tmp/opencode/m3-build-final/cd_animator-0.45.1.zip` | 264957 | 48 | `b9f9230cc1b173f4d71972820164dfd74d66d7111ba2d21864eca46433db551d` |
| M4 | `/tmp/opencode/m4-build-final/cd_animator-0.45.1.zip` | 277378 | 50 | `62ba9c105ae03c0501754b66ebfc2f3b84bb2d9fef01fb98ef8e9966ef8b4187` |
| M5 | `/tmp/opencode/m5-build-final/cd_animator-0.45.1.zip` | 299703 | 51 | `33d6d9db713d9f97d6e4a0ef743b32ad873eda668a51f1c8c32929627081585d` |
| **M6 (validazione storica)** | `/tmp/opencode/m6-build-final/cd_animator-0.45.1.zip` | **300648** | **51** | `04977b5ba759c3c64ce9cf175ff5e9d98df7a944e8738a6865f282e4e703dbf4` |
| **0.46.0-rc.3 (collaudo manuale)** | `/tmp/opencode/m6-rc3-build-final/cd_animator-0.46.0-rc.3.zip` | **306879** | **51** | `8e92616a70d3091c9ed3b37a786cea26885cd07654370e2a650cfafbfdb3aaeb` |
| 0.46.0-rc.2 (superata da rc.3) | `/tmp/opencode/m6-rc2-build-final/cd_animator-0.46.0-rc.2.zip` | 302422 | 51 | `30bc5b163dd5f9e6e595f912326a01b0737debf77152727e17f2dfde6e03f40c` |
| 0.46.0-rc.1 (superata da rc.2) | `/tmp/opencode/m6-rc1-build-final/cd_animator-0.46.0-rc.1.zip` | 301526 | 51 | `5467cb060dbe3d949a04c005494ec474b1671f8b51ffda8429cad69282ce35a6` |

Lo ZIP storico M6 (0.45.1) è stato sostituito per il collaudo manuale dalla
build confezionata `0.46.0-rc.3` (manifest numerico `0.46.0`), con backup
ripristinabile della 0.45.1 installata e installazione della RC in Blender
5.3; vedere `docs/RELEASE_0.46.0-rc.3.md` e `docs/MANUAL_VALIDATION.md`.

## 7. Debito tecnico e valutazione release

Vedi `docs/TECH_DEBT_BASELINE.md`:

- **Bloccanti per una release che dichiari compatibilità completa LOD/export/
  invio/retarget sul gioco corrente**: gli 8 test LOD `0x400` (parser LOD
  preliminare non aggiornato). Il sottoinsieme full-clip Browser/preview/
  metadati/Inspector/M5 è invece validato e utilizzabile dichiarando il limite.
- **Non bloccante funzionalmente, ma da sistemare per una suite verde**:
  `check_gear` (aspettative test obsolete; funzionalità verificata da
  `check_character`/`check_props`).
- **Non bloccante per il core, bloccante per dichiarare verificato il mocap**:
  `check_mocap` (fixture pubblica esterna mancante; primi 3 check PASS).

Nessuno dei 10 fallimenti è stato modificato o corretto in M0–M6.

## 8. Limiti, dati non decodificati e sicurezza

- Compatibilità verificata solo su Blender 5.3.0; non dichiarata per 4.4/4.5/5.2.
- Uso runtime di root motion/controller, formule additive, pesi blend,
  selezione esempi, sincronizzazione fasi e semantica piena di eventi/fasi
  restano non decodificati/ipotesi; etichette legacy eventi non sono verità.
- Contatti/gait e staging points sono diagnostiche euristiche/read-only; non
  esiste alcun sistema anchor runtime, controller, IK o foot locking.
- I 10 fallimenti baseline restano separati e documentati.
- Vincoli verificati durante M0–M6: installazione Blender 0.45.1 di
  produzione non toccata (`blender_manifest.toml` SHA-256
  `3f275105042d17380e512e05f7ca8e89968d999075e7b940df30db794335fb55`, mtime
  `2026-12-19 11:18:35`), backup M0 SHA-256
  `b03dc6a03acc250268d012e3c1bcdc86a013fdec2b56fb0f8c3b4ccc5e1911bd` con
  `SHA256SUMS.tsv` verificato; nessun push/merge/release/tag/PR; branch
  `feature/m1-m6` con commit locali; base `import/0.45.1-baseline` invariata.
- Dopo l'approvazione M6 (fase packaging rc.1): la 0.45.1 installata è stata
  salvata in backup ripristinabile e rimossa; la build `0.46.0-rc.3` è stata
  installata in Blender 5.3. Il backup M0 è rimasto invariato.

## 9. Prossimo passo consigliato

1. Eseguire il collaudo manuale della build `0.46.0-rc.3` (già installata in
   Blender 5.3 dopo backup/rimozione della 0.45.1) seguendo
   `docs/MANUAL_VALIDATION.md`; usare la copia ripristinabile 0.45.1 solo in
   caso di rollback.
2. Raccogliere esito della scheda di collaudo; decidere separatamente se
   pianificare una milestone dedicata al debito LOD `0x400` e agli altri due
   fallimenti baseline (non corretti in questa fase).
3. Solo dopo approvazione esplicita del collaudo: eventuale release finale
   `0.46.0`, merge/push/pubblicazione; nessuna di queste azioni è stata
   eseguita.
