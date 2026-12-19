# Sistemi di coordinate, unità, tolleranze e convenzioni dei segni

Documento di riferimento per CD Animator fork M0–M6 (build di collaudo
`0.46.0-rc.1`, manifest numerico `0.46.0`, validato su Blender 5.3.0 headless;
implementazione M0–M6 congelata al commit `aa93be0`). Descrive ciò che il codice misura e mostra; dove un
dato non è decodificato viene dichiarato esplicitamente.

## 1. Sistemi di coordinate

### 1.1 Sorgente di gioco (Crimson Desert)

- Sistema **left-handed, +Y verso l'alto**, personaggio rivolto verso **-Z**,
  lato sinistro verso **+X** (`convert.py`).
- Una chiave di clip `K` è una trasformazione locale applicata sopra il bind:
  `local = bind @ K` (rotazione e posizione); i blocchi `.paa` memorizzano
  quaternioni `(x,y,z,w)` e posizioni `(x,y,z)` in unità sorgente.
- `Bip01` è la radice dello scheletro animato; `B_MoveControl_01` è una radice
  separata. Insieme sono i portatori di travel (`retarget.TRAVEL`); una
  variazione di `Bip01` da sola non viene equiparata a travel.
- Gli assi/valori grezzi sorgente non vengono interpretati come Blender Z-up
  finché non passano per l'import o per una conversione dichiarata.

### 1.2 Blender

- Sistema **right-handed, +Z verso l'alto**, personaggio rivolto verso **-Y**,
  lato sinistro verso **+X**.
- Conversione di import: scambio Y↔Z (`T' = M T M` con `M` swap); quaternione
  Blender `(w,-x,-z,-y)` dal gioco `(x,y,z,w)`; vettore `(x,z,y)`.
- Ogni osso ha rest Blender `bind @ C`, dove `C` è una rotazione di 90° che
  porta il +Y dell'osso verso il figlio; `C` è salvata in `bone["cd_axis"]`.
  La basis di posa è `C^-1 K C` (`convert.key_to_basis`).
- Campionamento: 30 fps; i blocchi LOD `KIND_I8` contano tick da 1/5 s
  (`LOD_TICK = 6` frame). L'import copia le chiavi con interpolazione LINEARE.
- L'import non converte le unità in metri e non applica `ref_scale` del lead
  clip né la scala del modello: la scala oggetto/armatura resta una proprietà
  separata dell'oggetto Blender.

### 1.3 Spazi usati dalle diagnostiche M5/M6

| Spazio | Significato | Unità | Yaw/rotazioni |
|---|---|---|---|
| `source_clip_raw` | chiavi `.paa` decodificate, snapshot compatto `source_motion` | unità sorgente non convertite | nessuna assunzione di up-axis; solo differenze grezze |
| `pose_basis_curve_values` | valori grezzi F-Curve importati in basis osso | magnitudini sorgente (assi permutati da C) | nessuno yaw mondo |
| `armature_local` | matrici di posa nello spazio armatura | unità Blender / armature | yaw/rotazioni rispetto a +Z Blender dichiarato |
| `blender_world` | posa armatura trasformata da `matrix_world` oggetto/genitore | unità Blender mondo; scala oggetto inclusa | yaw/rotazioni mondo |

- `units.object_scale`, `object_location`, `object_rotation_quaternion_wxyz`
  sono riportati a parte; `meter_assumption` e `assumed_meter` sono sempre
  `false`. `source_ref_scale` è mostrato ma `source_ref_scale_applied = false`.
- Per l'armature-local la convenzione di proiezione è:
  **forward = (0,-1,0)**, **right = (-1,0,0)**, **up = (0,0,1)**, dedotta da
  `convert.py` e registrata come `basis_note`; non è un metadato di gioco.
- Il calcolo della posa M5/M6 avviene leggendo le F-Curve e le matrici di
  riposo senza cambiare frame, Action attiva, slot, posa o NLA.

## 2. Unità e tempo

- **Tempo**: secondi (`s`) e frame a 30 fps; `frame = secondi × 30`. Le
  finestre evento/fase in `cd_meta` sono in secondi; i frame LOD sono tick da
  6 frame (1/5 s).
- **Spostamenti**: unità sorgente (snapshot raw) oppure unità Blender
  armature/world. Non esiste alcuna conversione implicita metro = unità
  sorgente; le tabelle riportano la label dello spazio.
- **Velocità lineari**: unità dello spazio / secondo (`units/s`); **velocità
  angolari**: `deg/s` o `rad/s` esplicitamente etichettati; **angoli**: gradi
  nelle viste Inspector/report, radianti solo dove dichiarato (`rad/s`,
  `yaw_rate_rad_s`).
- **Scala oggetto**: in Blender world gli spostamenti sono moltiplicati dalla
  scala oggetto (esempio Ibex `scale = 1.2`: `B_MoveControl_01` 4.3 unità
  armature → 5.16 unità mondo); il valore è misurato dal `matrix_world`
  ricostruito da `matrix_basis` e parent, non assunto.
- **Parametri blend**: `MovingSpeedRightInLocal`, `MovingSpeedForwardInLocal`,
  `TurningSpeed` sono copiati dai file `.motionblending`; unità, origine e
  selezione runtime sono **non decodificate**. I confronti usano rapporti e
  correlazioni numeriche, non conversioni di unità.
- **Eventi/fasi**: `begin/end/t0/t1` secondi; `type` intero raw; `a,b` interi
  raw; `x,y,z` float raw. Nessuna unità fisica viene attribuita a `x,y,z`.

## 3. Orientamento, yaw e rotazioni

- **Rotazione 3D netta**: angolo minimo (0..180°) tra orientamento iniziale e
  finale; **rotazione 3D accumulata**: somma degli angoli tra campioni
  consecutivi.
- **Yaw effettivo**: twist firmato accumulato attorno all'asse up dichiarato
  (+Z Blender) calcolato su ogni passo tra campioni; il segno è quello della
  rotazione nella convenzione right-handed Blender. È riportata anche
  l'ampiezza assoluta. La rotazione 3D completa resta separata dallo yaw.
- Sui clip di turning del riferimento Ibex: `nor_std_turn_l_90` dà yaw circa
  `+89°`, `turn_r_90` circa `-89°`, `turn_l_180` circa `+179°` (coerente con
  +Z Blender); `Bip01` orienta il corpo, mentre il travel traslazionale è
  misurato su `B_MoveControl_01` / `Bip01` separatamente.
- **Segno TurningSpeed**: sui 14 clip `locomotion` validati, il parametro
  `TurningSpeed` ha segno opposto allo yaw twist Blender misurato
  (`r = -0.99999`; rapporto circa -1 per i clip con parametro non nullo). Il
  report espone `sign_agreement` letterale senza correggere il segno.
- **Segni Right/Forward**: `Forward` correla positivamente con la velocità
  media di tracciato (`r = 0.979`); `Right` correla con la velocità laterale
  locale misurata nel frame del corpo (`r = 0.966`, `local_right_speed`). Anche
  qui il segno viene riportato senza forzature.
- Quaternioni nei risultati M5/M6: formato dichiarato `"wxyz"`; nelle chiavi
  sorgente grezze `RotKey` il formato è `(x,y,z,w)` come nel file.

## 4. Tolleranze e soglie diagnostiche

Le soglie sono esplicite nei risultati e configurabili dove esposte; non sono
verità del motore di gioco.

| Ambito | Parametro di default | Note |
|---|---|---|
| Campionamento motion | max 600 campioni, passo 1 frame sotto 600 frame | FPS 30 |
| Chiusura loop | gap posizione ≤ `1e-4` unità armature; rotazione ≤ `0.1°` | `closed_within_tolerance` vs `open_seam`; salto di velocità al seam riportato in unità mondo/s |
| Contatti piedi – velocità | ≤ `1.0` unità mondo/s **oppure** ≤ `0.5 ×` mediana della velocità del piede | soglia effettiva riportata per piede |
| Contatti piedi – altezza | entro `0.05` unità mondo dal minimo campionato del piede | altezza sull'asse Z mondo; nessun piano di terra assunto |
| Eventi oltre durata | fine > durata clip + `0.05 s` | tolleranza aritmetica |
| Evento degenere | finestra ≥ `0.9 ×` durata clip | flag esplicito |
| Allineamento evento/piede | rapporto velocità finestra / mediana clip: `<0.9` bassa, `>1.1` alta, altrimenti vicina | se la mediana clip è ≈0 si usa la soglia base di velocità |
| Evento tipo 6/7 (apice) | altezza media / range ≥ `0.5` coerente; `<0.3` contraddizione | altrimenti ambiguo |
| Metadati canali | variazione > `1e-6`; rotazione stessa se dot ~1 entro `1e-6`; costante-offset rest `1e-5`/`1e-6` | `clipdata.py`; usati per keyed/variable/constant/offset |
| Merge provenance | dedup canonica JSON ordinata, merge non distruttivo | contesti distinti per record/package/slot/root/skeleton |
| Cache analisi | `ANALYSIS_VERSION = 2`; `MOTION_VERSION = 1`; cache LRU 256/128 | invalidazione digest F-Curve, range, slot, rig, oggetto, contesto, stamp indice |
| Test preview | confronti posa/oggetto entro `1e-5` / `1e-3` nelle fixture | tolleranze di test, non API |

## 5. Convenzioni semantiche e dati non decodificati

- **Eventi 0–7**: `meta.TAG_NAMES` è un'etichetta legacy derivata da un
  campione umano; P0/P0.01 hanno trovato i tipi 2/3 e 4/5 invertiti su
  cavallo/stambecco. I tipi 0/1 e fuori range sono `unknown`; 2..7 restano
  `legacy_label_unverified`. Le finestre oltre durata vengono marcate, non
  troncate silenziosamente.
- **Fasi**: `b ∈ {0,1,2,3}` è solo un candidato sotto-fase; `a`, `x`, `y`, `z`
  restano non decodificati.
- **Additivo**: `Additive Candidate` richiede evidenza di contenitore
  (`additiveset`) ed è sempre `deduced`; non deriva da nome, numero di ossa o
  cartella. I bit header sconosciuti restano raw.
- **Contatti**: le finestre di contatto sono euristiche diagnostiche
  (velocità/altezza) e non sostituiscono i tag di gioco né un sistema di
  anchor runtime/controller/IK/foot locking.
- **Root motion**: l'autorità runtime tra controller dell'entità e canali
  root (`B_MoveControl_01`/`Bip01`) non è osservata e resta ipotesi.
- **Blend/additivi runtime**: formula additiva, pesi, selezione esempio e
  sincronizzazione fasi del motore restano non decodificati.
- **Compatibilità Blender**: verificata solo su Blender 5.3.0 headless; nessuna
  dichiarazione per versioni non testate.
