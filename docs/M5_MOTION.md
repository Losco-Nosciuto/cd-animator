# M5 — Root Motion & Animation Event Inspection

Data: 19 dicembre 2026.

Branch: `feature/m1-m6`.
Base: M4 (`3b5495f`).

## Obiettivo

Implementare strumenti diagnostici affidabili per distinguere movimento
scheletrico, root motion e movimento nello spazio Blender, misurare velocità,
spostamento, orientamento e continuità dei loop, analizzare contatti/gait ed
eventi/fasi, e verificare la relazione tra parametri Right/Forward/TurningSpeed
e cinematica misurata. Nessuna conversione implicita delle unità, nessuna
assunzione metro = unità sorgente, nessun character controller/IK/foot
locking/animation engine custom.

## File interessati

- `cd_animator/motion.py` (nuovo): misura live delle Action senza mutare scena,
  Action o posa; valutazione pose da F-Curve e matrici di riposo; metriche
  root/skeletal/world; seam loop; analisi raw eventi/fasi; contatti/gait
  euristici; confronto parametri blend; cache deterministica.
- `cd_animator/clipdata.py`: snapshot compatto `source_motion` misurato dalle
  chiavi sorgente grezze all'import, separato dai dati live; fallback legacy
  con `source_motion = None`.
- `cd_animator/analysis.py`: `inspect_clip` on-demand include la misura raw
  sorgente; `ANALYSIS_VERSION = 2`; `clear_cache()` svuota anche la cache
  motion.
- `cd_animator/inspector.py`: sezione Motion/Events/Contacts/Blend nel report
  dell'Action; `motion_lines`, `source_motion_lines`; operatore
  `inspect_action` aggiornato.
- `cd_animator/creature_browser.py`: il pannello **Show source clip analysis**
  mostra anche la misura raw sorgente on-demand.
- `cd_animator/__init__.py`: import modulo `motion`.
- `tests/check_motion.py` (nuovo): fixture sintetiche autosufficienti.
- `tests/check_ibex_motion.py` (nuovo): validazione reale sullo stambecco
  `Animal_AlpineIbex_10` (chiave 1002315), senza logica specie-specifica nel
  plugin.
- `README.md`, `docs/sidebar.md`: documentazione delle nuove diagnostiche.

## Spazi, unità e scala oggetto

`motion.measure_action` espone separatamente:

- **source clip raw**: chiavi decodificate `.paa` in unità sorgente non
  convertite (`assumed_meter = false`), salvate anche come snapshot compatto
  `source_motion` in `cd_clipdata`;
- **pose-basis curve values**: valori grezzi delle F-Curve importati (magnitudini
  numeriche delle chiavi sorgente in basis osso Blender, senza conversione a
  metri);
- **armature-local**: coordinate Blender nello spazio armatura, trasformazione
  oggetto esclusa;
- **Blender world**: coordinate mondo con location/rotazione/scala oggetto
  incluse, con `object_scale`, `object_location`, quaternione oggetto e
  `source_ref_scale` riportato ma **non applicato** (`source_ref_scale_applied
  = false`);
- `meter_assumption = false` in ogni blocco e `up_axis = Z` dichiarato
  esplicitamente per armature/world (nessuna assunzione sull'up-axis sorgente).

Esempio verificato Ibex (`walk_f_step3_00`, scala oggetto 1.2): spostamento
radice `B_MoveControl_01` 4.3 unità armature/locali, 5.16 unità mondo; velocità
media 2.804 unità/s in armature-local contro parametro Forward `2.8043` del
blend `locomotion`.

## Movimento, orientamento e loop

- **Root motion**: `B_MoveControl_01` e `Bip01` misurati separatamente su
  curve pose-basis, spazio armatura e mondo (spostamento netto vettoriale,
  lunghezza, traiettoria, velocità media/mediana/massima, velocità iniziale/
  finale, orientamento). `selected_carrier` preferisce il portatore di
  traslazione; per i turni sul posto senza travel seleziona `Bip01`. La regola
  legacy `clip.travels` è riportata come `legacy_travels_rule` e non usata come
  unica verità.
- **Skeletal motion**: osso di riferimento (`Bip01 Pelvis`, fallback `Bip01`),
  ossa tracciate non-root, e `pelvis_relative_to_root` in spazio locale di
  `Bip01` per separare l'articolazione corporea dal travel.
- **Metriche**: `net_displacement`, `net_displacement_length`, `path_length`,
  velocità lineare, `net_rotation_deg` (rotazione 3D netta), 
  `accumulated_3d_rotation_deg` (rotazione 3D accumulata), `effective_yaw_deg`
  (twist firmato accumulato attorno all'asse dichiarato; ampiezza e nota
  esplicita), velocità angolare media/massima.
- **Continuità loop**: gap di posizione/rotazione tra primo e ultimo frame su
  tutte le ossa chiavate, `seam_status` (`closed_within_tolerance` /
  `open_seam`) con tolleranze esplicite, salto di velocità al seam, travel
  carrier net displacement e ossa con gap maggiore. Nessuna inferenza di loop
  dal nome.

## Eventi e fasi (`cd_meta`)

- I raw eventi (begin/end/type) e fasi (`t0,t1,a,b,x,y,z`) sono letti da
  `Action.cd_meta` e preservati in `raw_events`/`raw_phases`.
- Vengono segnalati: eventi oltre la durata, eventi degeneri sull'intera clip,
  tipi fuori range `0..7`, tipo/etichette non verificati.
- I tipi `0/1` hanno `semantic_status = "unknown"`; i tipi `2..7` mantengono
  l'etichetta legacy `meta.TAG_NAMES` ma con `semantics_known = false` e
  `semantic_status = "legacy_label_unverified"` (nota P0/P0.01: 2/3 vs 4/5
  invertiti su cavallo/stambecco). Nessuna etichetta viene presentata come
  verità di gioco.
- Per le fasi, `b ∈ 0..3` è riportato come candidato sotto-fase
  (`phase_b_complete_0_3`), mentre `a`, `x`, `y`, `z` restano semanticamente
  `unknown`.
- Validazione Ibex: `walk_f_step3_00` ha 19 eventi, 8 fasi con `b` completo
  `{0,1,2,3}`, eventi oltre durata (max 1.87 s vs 1.53 s), tutte le semantiche
  marcate non verificate.

## Contatti arti/terreno e sincronizzazione andature

Analisi euristica, non distruttiva, in spazio mondo (scala oggetto inclusa):

- ossa di contatto generiche: `retarget.FEET` se presenti, altrimenti
  rilevamento per nomi `foot/toe/hoof/paw`; nessun nome species-specifico;
- soglie esplicite: velocità ≤ `1.0` unità mondo/s oppure ≤ `0.5 ×` mediana
  della velocità del piede, altezza entro `0.05` unità dal minimo campionato;
  valori configurabili e riportati come euristici;
- per ogni piede: intervalli di contatto, duty factor, lift height, mean/
  median/max speed, slip orizzontale, span orizzontale;
- gait: frazioni both/neither/one contact, `alternation_ratio`, correlazione
  incrociata dei contatti a lag 0 e miglior lag in frame/secondi;
- allineamento eventi: per le finestre evento dei tipi 2..7 confronta velocità
  relativa misurata del piede rispetto alla mediana della clip e altezza
  relativa; segnala `consistent_with_legacy_*`, `contradicts_legacy_*`,
  `ambiguous_*`, oppure `semantics_unknown` per 0/1/fuori range.
- Validazione Ibex `trot_f_step3_00`: riproduce la reversione P0 (finestre
  tipo 2/3 a bassa velocità relativa, tipo 4/5 ad alta velocità); le
  contraddizioni con le etichette legacy superano le concordanze. I turni sul
  posto producono contatti/gait misurabili e yaw `+90/-90°` via `Bip01`.

## Parametri Right / Forward / TurningSpeed

- Le osservazioni sono estratte dai riferimenti blend salvati in
  `cd_clipdata` (dimensioni e vettori parametri per esempio); non vengono
  inventati se assenti.
- Caratteristiche cinematiche misurate in spazio armature-local:
  forward/right net e iniziali, velocità locale nel frame del corpo (rotazione
  delle velocità incrementali per l'orientamento di riferimento), path speed
  media, yaw rate in deg/s e rad/s; assi di base `forward=-Y/right=-X` dedotti
  dalla convenzione di import e marcati come tali.
- Per ogni osservazione: confronti numerici con feature, rapporto parametro/
  feature e `sign_agreement` letterale; per più osservazioni: correlazioni di
  Pearson per blend/dimensione. Il segno di TurningSpeed può essere opposto allo
  yaw twist mondo Blender per la convenzione di mano; viene riportato senza
  forzature.
- Evidenza: la relazione numerica è `deduced`; unità/origine dei parametri,
  selezione runtime degli esempi e blending effettivo restano `undecoded`.
- Validazione Ibex su 14 clip reali di `locomotion`:
  - Forward vs `mean_path_speed`: `r = 0.979` (n=14);
  - TurningSpeed vs `yaw_rate_rad_s`: `r = -0.99999` (n=14; rapporto circa
    -1 per convenzione di segno della coordinata mondo Blender);
  - Right vs velocità laterale locale `local_right_speed`: `r = 0.966`
    (n=14);
  - dimensioni riportate: `MovingSpeedRightInLocal`,
    `MovingSpeedForwardInLocal`, `TurningSpeed`.

## Preview in-place/travel

Non è stata aggiunta una preview in-place/travel custom: M5 è diagnostica e in
sola lettura. La preview reversibile esistente (`PreviewSession`, M2) resta
l'unico meccanismo di visualizzazione e continua a ripristinare scena/Action/
slot/NLA/posa; non sono stati introdotti character controller, IK, foot
locking procedurale o engine di animazione. Le misure M5 non modificano le
Action né gli asset originali.

## Test M5

Ambiente: Blender headless 5.3.0, profilo isolato, `--factory-startup`,
`PYTHONDONTWRITEBYTECODE=1`, fixture temporanee in `TMPDIR`; nessun asset
originale modificato. Log completi: `/tmp/opencode/m5-tests/logs/`.

| Test | Exit | Esito | Copertura |
|---|---:|---|---|
| `tests/check_motion.py` | 0 | PASS (26 controlli) | spazi/unità/scala oggetto, root vs skeletal, displacement/path/velocità/yaw/rotazione 3D, seam loop, eventi/fasi/unknown/beyond duration, contatti/gait/heuristiche, confronto Right/Forward/TurningSpeed, fonti raw, cache/invalidazione, immutabilità scena/Action |
| `tests/check_ibex_motion.py` | 0 | PASS (20 controlli) | validazione reale stambecco: walk root/scale/events/loop, turn-in-place yaw ±90/180, trot reversal P0, gallop displacement/yaw, 14 clip `locomotion` e correlazioni Right/Forward/TurningSpeed |

Regressione completa: **24 PASS / 10 FAIL** su 34 esecuzioni. I 10 FAIL sono
esattamente i fallimenti preesistenti già registrati in
`docs/TECH_DEBT_BASELINE.md` (LOD `0x400` in 8 test, `check_gear`,
`check_mocap` fixture esterna), invariati e fuori scope M5; i 15 test baseline
verdi restano invariati, più tutti i test M2-M5 PASS.

| Test | Exit | Esito |
|---|---:|---|
| `tests/check_motion.py` | 0 | PASS (26 controlli) |
| `tests/check_ibex_motion.py` | 0 | PASS (20 controlli) |
| `tests/check_analysis.py` | 0 | PASS (23 controlli) |
| `tests/check_browser_provenance.py` | 0 | PASS (12 controlli) |
| `tests/check_ibex_provenance.py` | 0 | PASS (15 controlli) |
| `tests/check_clipdata.py` | 0 | PASS (45 controlli) |
| `tests/check_clipdata_game.py` | 0 | PASS (14 controlli) |
| `tests/check_preview.py` | 0 | PASS (62 controlli) |
| `tests/check_preview_save.py` | 0 | PASS (40 controlli) |
| `tests/validate_creature_browser.py` | 0 | PASS |
| test baseline verdi (15) | 0 | PASS |
| fallimenti baseline registrati (10) | 1 | FAIL invariati (debito tecnico separato) |

## Build di verifica

- File: `/tmp/opencode/m5-build-final/cd_animator-0.45.1.zip`
- Dimensione: 299703 byte; 51 file (include il nuovo `motion.py`).
- SHA-256: `33d6d9db713d9f97d6e4a0ef743b32ad873eda668a51f1c8c32929627081585d`.
- Contenuti identici byte per byte ai 51 file correnti di `cd_animator`.
- Versione addon e `CHANGELOG.md` restano a `0.45.1`; nessuna installazione
  definitiva, nessuna modifica all'installazione Blender esistente, vecchie
  directory o backup M0.

## Limiti e informazioni non decodificate

- Autorità runtime tra character controller e canali root (`B_MoveControl_01`
  / `Bip01`) non osservata: resta ipotesi.
- Significato pieno di eventi 0–7 e fasi `a/b/x/y/z` non decodificato; le
  etichette legacy non sono verità di gioco.
- Unità/origine dei parametri blend e loro selezione runtime non decodificate;
  le correlazioni misurate non provano il comportamento in gioco.
- I contatti sono stime euristiche basate su velocità/altezza campionate, non
  verità del piano di appoggio del motore; nessun foot locking.
- I 10 fallimenti baseline restano debito tecnico separato e non sono stati
  corretti o ampliati in M5.

## Vincoli operativi

Nessun push, release, tag pubblico o PR; base upstream non aggiornata; nessun
asset di gioco modificato; nessun uso di Blender MCP; archivio LN AnymALL non
toccato. Fermato prima di M6 in attesa di approvazione.
