# Protocollo di collaudo manuale M6

Scopo: validare manualmente il pacchetto CD Animator fork `0.45.1` costruito
per M0–M6 prima di qualunque installazione definitiva, incremento versione,
merge, push o pubblicazione.

## 0. Regole e prerequisiti

- Ambiente di riferimento: **Blender 5.3.0** (unica versione testata per questo
  fork); gioco Crimson Desert installato e leggibile in sola lettura.
- **Non** installare lo ZIP nel profilo Blender di produzione dove è già
  presente CD Animator 0.45.1. Usare un profilo Blender temporaneo/portable o
  una macchina di collaudo; l'installazione definitiva resta vietata finché non
  autorizzata.
- Non salvare o modificare `Stambecco.blend` o altri file originali; usare solo
  copie temporanee e file `.blend` nuovi in una cartella di lavoro dedicata.
- Non modificare gli archivi di gioco, le directory vecchie o i backup M0.
- ZIP da collaudare:
  `/tmp/opencode/m6-build-final/cd_animator-0.45.1.zip`
  - dimensione: `300648` byte; 51 file;
  - SHA-256:
    `04977b5ba759c3c64ce9cf175ff5e9d98df7a944e8738a6865f282e4e703dbf4`;
  - verificare `sha256sum` (Linux) o `Get-FileHash -Algorithm SHA256`
    (PowerShell) prima dell'installazione nel profilo di prova.
- Installare solo nel profilo di prova da **Edit > Preferences > Get
  Extensions > Install from Disk** (lasciare lo ZIP zippato) e riavviare
  Blender con quel profilo. Annotare data/ora e profilo usato.
- Riferimenti: `docs/COORDINATES_UNITS.md`, `docs/M0-M6_REPORT.md`,
  `docs/M6_VALIDATION.md`, `docs/TECH_DEBT_BASELINE.md`.

## 1. Verifica pacchetto e ambiente

1. Aprire Blender di prova e confermare in Preferences che l'estensione è
   caricata come `CD Animator 0.45.1`.
2. Aprire il pannello laterale N (3D Viewport) e verificare che siano presenti
   **Creature Browser**, i pulsanti di **Preview (reversible)** e l'icona info
   nell'Action attiva.
3. Aprire **Window > Toggle System Console** (o log di avvio) e verificare
   assenza di traceback Python all'avvio/registrazione.

Esito atteso: caricamento senza errori; versione ancora `0.45.1`.

## 2. Creature Browser → import → metadati

1. Premere **Creature Browser** in **CD Animator → From the game**.
2. Cercare `AlpineIbex` oppure `1002315`; selezionare
   `Animal_AlpineIbex_10` (Base, key 1002315).
3. Controllare:
   - skeleton risolto `r0002_00_horse.pab`;
   - package `CD_R0001_Horse` con slot `DefaultUpperMain` e `RideOnHorse`;
   - vista **Referenced**: conteggio atteso **627** clip compatibili
     (DefaultUpperMain 458, RideOnHorse 409, comuni 240, solo D 218, solo R
     169);
   - filtri combinabili: **Motion blend** + **RideOnHorse** devono restituire
     **212** clip; **Folder candidates** resta una vista separata non
     verificata.
4. Cercare `walk_f_step3_00` e selezionare la riga
   `.../cd_rd_prh_00_00_nor_move_walk_f_step3_00`; aprire
   **Show source clip analysis (on demand)**. Controllare:
   - `scope source_on_demand`, nessuna decodifica durante ricerca/ridisegno;
   - `source raw space · assumed_meter: no`;
   - root `B_MoveControl_01` con path circa `4.3` unità sorgente;
   - classificazione separata in facts/hypotheses/undecoded.
5. Selezionare anche `cd_rd_prh_basic_00_00_add_move_head_l_000` (clip parziale
   testa/collo, 5 ossa, Primo/ultimo ritorno identità); lasciare entrambe
   spuntate.
6. Selezionare un'armatura con lo stesso scheletro dello stambecco (oppure
   creare un personaggio Ibex con **Import character**) e premere **Import 2
   selected**.
   - Il report in Text Editor `CD Animator Batch Report` deve mostrare
     `Imported: 2 | Skipped: 0 | Failed: 0`.
   - Entrambe le Action devono avere **Fake User** attivo, proprietà
     `cd_source`/`cd_batch_clip`, `cd_clipdata` strutturato e contesti di
     provenienza Ibex (chiave 1002315, package `CD_R0001_Horse`).
7. Premere di nuovo **Import 2 selected** sugli stessi clip: il nuovo report
   deve mostrare `Imported: 0 | Skipped: 2`; nessuna Action duplicata in
   Outliner/Blender File.

Esito atteso: browser, filtri, analisi sorgente, import batch, provenance e
skip duplicati coerenti.

## 3. Preview reversibile e pipeline Action

Con lo stesso armature e i due clip importati:

1. Impostare l'Action walk attiva; premere **Preview active action (isolated)**.
2. Aggiungere preventivamente una traccia NLA manuale su un'altra Action,
   oltre eventuali tracce `CD face` / `CD chains`. In modalità isolata la
   traccia utente deve essere temporaneamente mutata, mentre le tracce
   compagne `CD face` e `CD chains` devono restare visibili.
3. Alternare in preview: Full body (walk) → Partial (`add_move_head_l`) →
   Partial diverso (se disponibile) → Full body. Controllare che:
   - le ossa non chiavate dalla partial non conservino residui della posa
     precedente;
   - il ritorno alla full ripristini tutti i canali;
   - nessuna Action sorgente venga modificata (curve, proprietà, eventi
     `cd_meta`).
4. Con walk come base, usare **Overlay preview...** scegliendo come overlay
   la partial testa/collo, composizione **REPLACE**, influenza **1.0**.
   - Le ossa del corpo devono restare quelle della locomozione base;
   - testa/collo devono seguire l'overlay;
   - riducendo l'influenza a **0.5** il risultato deve essere intermedio;
   - con composizione **ADD** il risultato deve cambiare.
5. Premere **End preview (restore)**. Verificare il ripristino di:
   frame/range/FPS/scene, Action/slot attivi, blend/influence/extrapolation,
   stack NLA (nessuna traccia `CD Preview ...` residua), pose, transform
   oggetto. Ripetere l'apertura/chiusura: il restore deve essere idempotente.
6. Test **Action Slot / Fake User**: usare una Action multi-slot (o verificare
   i clip importati); in preview deve essere selezionato lo slot OBJECT
   dell'armatura; `use_fake_user` resta attivo.
7. Salvare con **Save As** in un `.blend` temporaneo mentre una preview è
   attiva: il file salvato non deve contenere tracce/NLA/pose/scene temporanee
   della preview; la preview live può continuare dopo il salvataggio. Riaprire
   il file: nessuna sessione preview attiva o residuo. Provare **Undo/Redo**
   durante preview: Undo chiude la preview e torna al baseline; Redo non la
   resuscita.
8. Verificare che **Chains** e **Cloth** non vengano rigenerati dalla preview
   (nessuna nuova cottura `CD chains`/modifica range cloth dovuta alla preview).

Esito atteso: tutte le preview sono reversibili, verificabili e non distruttive;
nessuna modifica alle Action sorgente.

## 4. Inspector: moto, eventi, contatti, staging, modifiche manuali

1. Con walk attiva premere l'icona **info** nell'Action box e leggere
   **Inspect animation metadata and motion**. Verificare la presenza e la
   coerenza di:
   - **Import snapshot** vs **Current Action** (scope `import_source_snapshot`
     vs `current_action`, durata 1.533 s / 46 frame);
   - **spaces/units**: source clip keys, pose-basis, armature-local, Blender
     world, `object scale` del modello (1.2), `meter assumption: no`,
     `source ref_scale` non applicato;
   - **root motion**: `B_MoveControl_01` ~4.3 unità armature e ~5.16 mondo;
     `legacy travels rule: yes`; `Bip01` separato; pelvis relativa al root;
   - **loop continuity**: `open_seam` con gap ~4.3 unità (travel), non un loop
     chiuso;
   - **staging points (derived read-only; no runtime anchor/controller)**:
     entry frame 0 / 0 s e exit frame 46 / 1.533 s, posizioni root
     armature/world, posizioni piedi; contact points per i piedi con
     begin/end posizione mondo; nessuna modifica all'Action;
   - **Events/Phases**: 19 eventi, 8 fasi, `b` completo `{0,1,2,3}`, eventi
     oltre durata, semantiche `legacy_label_unverified`/`unknown`;
   - **contacts/gait**: soglie euristiche esplicite (1.0 u/s o 0.5× mediana,
     altezza 0.05 u), intervalli di contatto, alternanza L/R, contraddizioni
     con le etichette legacy;
   - **blend parameters**: dimensioni Right/Forward/TurningSpeed e confronti
     numerici con la cinematica; relazione marcata `deduced` e uso runtime
     `undecoded`;
   - **Provenance contexts**: contesti multipli non esclusivi per
     DefaultUpperMain/RideOnHorse, package, root chart, blend e dimensioni;
   - sezioni distinte **verified / hypothesis / undecoded/unknown**.
2. Ripetere l'ispezione su un clip di turno sul posto
   (`...nor_std_turn_l_90_00` / `...r_90_00`): `Bip01` yaw ~`+90°` / `-90°`,
   nessun travel `B_MoveControl_01`, contatti/gait presenti.
3. Su `trot_f_step3_00`: verificare che l'event alignment segnali
   contraddizioni con le etichette legacy (tipi 2/3 a bassa velocità relativa,
   tipi 4/5 ad alta velocità), coerentemente con P0/P0.01.
4. Su `gallop_f_step3_00`: root net ~`-13.127` unità armature, yaw ~0,
   eventi sparsi oltre durata.
5. **Modifica manuale**: in Graph Editor/Editor F-Curve modificare un valore di
   chiave dell'Action walk e/o il frame end, aggiungere un evento in `cd_meta`.
   Verificare:
   - l'Inventory/Inspector live (`current_action`) riflette la modifica
     (digest/durata/moto/staging aggiornati);
   - lo snapshot di import (`import_source_snapshot`) resta marcato come
     snapshot sorgente e non viene spacciato per stato live;
   - l'Action non viene mutata dall'apertura dell'Inspector o dalla lettura
     delle misure;
   - dopo **Save As** e riapertura, proprietà `cd_*`, `cd_clipdata`,
     provenienza, `source_motion`, eventi/fasi e modifica manuale persistono;
     un'Action legacy senza `cd_clipdata` resta in fallback `legacy_0.45.1`
     senza migrazione automatica.
6. Verificare i punti di ingresso/uscita/contatto derivati (staging) senza
   aspettative di sistema anchor runtime: sono trasformate diagnostiche
   read-only; non devono esistere controller, IK o foot locking aggiunti.

## 5. Regressione blocchi duplicati 0.45.1

1. Nel Creature Browser cercare `abn_dam_05_00` per il rig Ibex/horse
   (`.../4_riding/cd_r0002_00_fourfeet/cd_r0002_00_horse/cd_rd_prh_basic_00_00_abn_dam_05_00`).
2. Importare il clip (o aprire una copia temporanea già importata) e
   controllare:
   - nessun crash/traceback;
   - `cd_blocks` conserva 45 blocchi, con due blocchi ciascuno per
     `B_Add_Tail_000`, `B_Add_Tail_001`, `B_Add_Tail_002`;
   - nell'Action ogni osso duplicato ha una sola curva per canale/indice (non
     curve duplicate) e il clip è ispezionabile/previewabile;
   - la proprietà `cd_clipdata` elenca i tre nomi in `duplicate_tracks`.
3. In alternativa eseguire il test dedicato:
   `blender -b --factory-startup --python-exit-code 1 --python tests/check_m6_ibex.py -- "<cartella gioco>"`.
   Deve terminare con `PASS` (29 controlli) e includere i controlli sui blocchi
   duplicati.

## 6. Limiti noti da non confondere con regressioni M6

I 10 fallimenti baseline restano separati e documentati in
`docs/TECH_DEBT_BASELINE.md`:

- 8 test falliscono sul **flag LOD `0x400`** del gioco corrente (export/LOD,
  nuovo clip da template, invio, retarget, alcuni import/verify): se il
  collaudo manuale usa export con LOD/companion o crea clip da template LOD,
  questi errori sono attesi e bloccanti per una release che dichiari
  compatibilità completa LOD/export/invio;
- `check_gear`: 3 asserzioni di tabella obsolete, funzionalità gear OK;
- `check_mocap`: fixture esterna CMU assente, primi 3 controlli OK.

Non correggere questi test durante il collaudo manuale: registrare eventuali
nuovi errori come regressioni distinte.

## 7. Chiusura e ripristino

1. Eseguire **End preview (restore)** se ancora attiva.
2. Chiudere Blender di prova; rimuovere il profilo temporaneo e i `.blend`
   temporanei solo dopo aver conservato log/screenshot.
3. Verificare che l'installazione Blender di produzione sia invariata:
   `blender_manifest.toml` SHA-256
   `3f275105042d17380e512e05f7ca8e89968d999075e7b940df30db794335fb55`,
   timestamp `2026-12-19 11:18:35`; backup M0 SHA-256
   `b03dc6a03acc250268d012e3c1bcdc86a013fdec2b56fb0f8c3b4ccc5e1911bd` e
   `SHA256SUMS.tsv` verificato.
4. Compilare la scheda di esito:

| Sezione | Esito (PASS/FAIL/NOTE) | Data/ora | Operatore | Log/allegati |
|---|---|---|---|---|
| 1. Pacchetto e ambiente | | | | |
| 2. Browser → import → metadati | | | | |
| 3. Preview reversibile / NLA / overlay | | | | |
| 4. Inspector / staging / modifiche manuali | | | | |
| 5. Duplicati `B_Add_Tail_000..002` | | | | |
| 6. Limiti noti dichiarati | | | | |
| 7. Ripristino e ambiente pulito | | | | |

Fermarsi qui: nessuna installazione definitiva, nessun incremento versione,
nessun merge, push o pubblicazione senza approvazione esplicita.
