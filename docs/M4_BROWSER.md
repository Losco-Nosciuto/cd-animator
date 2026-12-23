# M4 — Creature Browser, Provenance & Performance

Data: 19 dicembre 2026.

Branch: `feature/m1-m6`.
Commit implementativo: `038747a`
(`Implement M4 provenance contexts, live analysis, combinable filters and staged browser details`).

## Obiettivo

Consolidare il Creature Browser con contesti di provenienza multipli e
consultabili, filtri combinabili, analisi lazy/cache senza decodifica completa
durante ricerca/ridisegno, classificazione separata tra struttura e funzione
con livello di evidenza, e separazione esplicita tra snapshot misurato
all'importazione e stato misurato sulle Action correnti.

## File interessati

- `cd_animator/analysis.py` (nuovo): misura live delle F-Curve delle Action
  correnti, classificazione con fatti/ipotesi/non decodificato, analisi
  on-demand delle clip sorgente con cache a invalidazione deterministica.
- `cd_animator/inspector.py` (nuovo): report leggibile e operatore
  `cd_animator.inspect_action` per confrontare snapshot import e Action
  corrente, con tutti i contesti di provenienza.
- `cd_animator/creature_browser.py`: riepilogo provenienza per riga (kinds e
  package slot), filtri combinabili, contatori filtrati, pannelli dettaglio
  collassabili per contesti di provenienza e analisi sorgente on-demand.
- `cd_animator/clipdata.py`: `scope` esplicito per snapshot import e fallback
  legacy, classificazione strutturata calcolata all'import con
  fatti/ipotesi/undecoded, cache strutturale del grafo condivisa tra record
  che usano lo stesso package/root context.
- `cd_animator/creatures.py`: cache condivise di parsing chart/blend e di
  validazione scheletrica delle tracce, riusate da `resolve_animations` e dal
  resolver di provenienza per evitare doppio parsing nello stesso indice.
- `cd_animator/__init__.py`: registrazione dell'operatore Inspector e pulsante
  info nel box dell'Action attiva.
- `tests/check_analysis.py`, `tests/check_browser_provenance.py`,
  `tests/check_ibex_provenance.py` (nuovi); `tests/check_clipdata.py`
  aggiornato per i nuovi campi di classificazione.
- `docs/TECH_DEBT_BASELINE.md` (nuovo): registro separato dei 10 fallimenti
  baseline preesistenti.
- `docs/sidebar.md`, `README.md`: documentazione di filtri, contesti,
  analisi sorgente e Inspector.

## Misure all'importazione vs Action corrente

- Lo snapshot di import in `Action["cd_clipdata"]` dichiara esplicitamente
  `channels.scope = "import_source_snapshot"` e
  `classification.scope = "import_source_snapshot"` / `facts.scope`; per le
  Action legacy il fallback è `legacy_cd_blocks` con variabilità `None`/unknown.
- `analysis.inspect_action(obj, action)` misura live le F-Curve dell'Action
  corrente (`scope = "current_action"`, `measurement =
  "current_action_curves"`), con digest deterministico di curve, indici,
  chiavi, range, slot, gerarchia face e contesto. Una modifica manuale di
  chiavi o range cambia il digest e invalida la cache; la snapshot di import
  resta marcata come tale e non viene spacciata per stato corrente.
- `inspector.action_report` mostra affiancati: snapshot import, misura live
  Action corrente, provenienze multiple, fatti verificati, ipotesi e
  informazioni non decodificate. Il pulsante info nel box dell'Action attiva
  apre questo report.

## Contesti di provenienza consultabili e filtri

- Ogni riga del Creature Browser porta `kinds` e `slots` calcolati dai contesti
  `clipdata`/`record_provenance`: **Direct**, **Included Chart**, **Motion
  Blend** e package slot distinti (es. **DefaultUpperMain**, **RideOnHorse**).
  I riferimenti diretti non sono trattati come esclusivi della specie.
- Filtri combinabili: `Package slot`, `Direct`, `Included chart`, `Motion
  blend`, `Additive candidates` (opt-in, clips da contenitore `additiveset`
  con tracce compatibili ma proprietario diverso) e `Unverified` (opt-in,
  proprietario non determinabile); i contatori mostrano le righe filtrate. Le
  clip dirette del chart radice restano visibili. La vista `Folder candidates`
  resta separata e non verificata.
- Le clip con ownership verificato (skeleton dichiarato o percorso del rig)
  restano compatibili anche se alcune tracce animate non sono presenti nel
  rig: il motivo `N/M tracks not in rig; N animated bones skipped on import`
  è mostrato nei contesti di provenienza, coerente con l'importer che salta
  quelle ossa e le preserva all'export. I mismatch reali di skeleton restano
  esclusi; `Additive candidates`/`Unverified` restano invariati.
- `Show provenance contexts` elenca tutti i contesti non esclusivi con record
  CharacterInfo (Base/DLC, chiave, nome), package, slot, chart radice,
  compatibilità, nodi diretti, inclusioni con catena `via`, motion blend con
  slot/indici esempio/parametri e dimensioni/min-max del blend.
- `Show source clip analysis` decodifica solo la clip selezionata, on-demand e
  in cache; non viene eseguita durante ricerca o ridisegno della lista.
- `inspector.provenance_lines` e `action_report` espongono gli stessi contesti
  anche per le Action importate.

## Fatti verificati, ipotesi e non decodificato

La classificazione prodotta da `analysis.classify_channels` separa:

- `facts`: misure con `evidence_level` (`verified` per chiavi decodificate o
  F-Curve misurate, `unknown` per metadati legacy non decodificati), canali
  keyed/variabili/costanti/offset, ossa e regioni (con nota che le regioni
  sono dedotte dai nomi osso);
- `structure` e `function`: etichette (`Full Body`, `Partial Body`, `Static
  Correction Pose`, `Facial`, `Secondary Motion`, `Additive Candidate`,
  `Unknown`) con rispettivo livello `verified`/`deduced`/`unknown` e base;
- `hypotheses`: deduzioni esplicite, non presentate come fatti;
- `undecoded`: informazioni non decodificate, inclusi bit flag raw e uso
  runtime del grafo.

`Additive Candidate` richiede evidenza di contenitore (chart incluso/tipo
`additiveset`) ed è sempre `deduced`: non viene dedotta da nome `add_`, numero
di ossa o solo appartenenza a una cartella. I bit header sconosciuti restano
valori numerici raw.

## Validazione stambecco e blend direzionali

`tests/check_ibex_provenance.py` usa il record Base
`Animal_AlpineIbex_10` (chiave 1002315) come riferimento P0/P0.01 senza
hardcodare valori nel plugin:

- grafo filtrato per ownership 576 clip compatibili: **DefaultUpperMain 407**,
  **RideOnHorse 365**, comuni 196, solo D 211, solo R 169; restano 49 additive
  candidate opt-in (nessuna clip unverified);
- **134 varianti direzionali di turning**, tutte raggiungibili solo tramite
  esempi di motion blend, ripartite **74 DefaultUpperMain / 134 RideOnHorse /
  60 solo RideOnHorse**;
- ogni riferimento direzionale conserva slot, indici esempio e parametri; il
  riepilogo Browser le classifica come `Motion Blend` e i filtri combinati
  `RideOnHorse` + `Motion Blend` restituiscono 212 clip;
- metadati dei blend confermati: `locomotion` con dimensioni
  `MovingSpeedRightInLocal`, `MovingSpeedForwardInLocal`, `TurningSpeed`,
  114 esempi; `locomotion_f` a 2 assi senza turning, 38 esempi;
  `horse_movelv2` 74, `rodeo` 25, `swim_ride_horse_move` 6.

## Performance, cache e invalidazione

Cache implementate:

- parsing chart/blend e controllo tracce scheletriche condivisi per indice
  `packs.Index` tra `creatures.resolve_animations` e `clipdata`;
- grafo di provenienza strutturale memorizzato per package/root context e
  riusato tra record CharacterInfo che condividono lo stesso package;
- `analysis.inspect_action`: digest deterministico di F-Curve, chiavi, range,
  slot, ossa face, contesto e versione `ANALYSIS_VERSION`;
- `analysis.inspect_clip`: chiave `(folder, clip_path, skeleton, context hint,
  idx.stamp, ANALYSIS_VERSION)`; un cambio build/indice o `clear_cache()`
  invalida la voce.

Test dedicato verifica che `_apply_clips` sul record stambecco costruisca 627
righe senza chiamare `paa_codec.decode_file` (patchato per fallire durante la
lista): nessuna decodifica completa di clip durante ricerca/ridisegno;
l'analisi sorgente avviene solo nel pannello dettaglio selezionato.

Benchmark singola esecuzione Blender headless 5.3.0 (stesso profilo isolato,
stesso record stambecco, script temporaneo `/tmp/opencode/m4_bench.py`,
package 0.45.1 precedente in copia symlink temporanea read-only):

| Operazione | 0.45.1 baseline | M4 |
|---|---:|---:|
| index + catalog | 3.224 s | 3.200 s |
| primo refresh esplicito record Ibex | 1.030 s | 2.031 s |
| refresh ricerca in cache | 0.00050 s | 0.00089 s |
| refresh vista candidati | 0.00443 s | 0.00540 s |
| secondo record con stessi root/package | 0.00052 s | 0.00830 s |

Il primo refresh M4 include la costruzione del grafo di provenienza completo
(5.955 riferimenti/48 blend summary) non presente nella baseline; le
interazioni successive restano sub-millisecondo/millisecondo grazie alle
cache condivise. La cache del grafo strutturale riduce il secondo record dallo
stesso package da ~2,27 s (prima dell'ottimizzazione) a ~8 ms.

## Test M4 e regressioni

Ambiente: Blender headless 5.3.0, profilo isolato, `--factory-startup`,
`PYTHONDONTWRITEBYTECODE=1`, fixture sintetiche in `TMPDIR`, nessun asset di
gioco copiato o modificato. Log: `/tmp/opencode/m4-tests/logs/`.

| Test | Exit | Esito | Copertura |
|---|---:|---|---|
| `tests/check_analysis.py` | 0 | PASS (23 controlli) | snapshot import vs Action live, cache digest, categorie, fatti/ipotesi/undecoded, cache sorgente |
| `tests/check_browser_provenance.py` | 0 | PASS (12 controlli) | contesti multipli, slot, filtri combinabili, dettagli, proprietà UI |
| `tests/check_ibex_provenance.py` | 0 | PASS (15 controlli) | validazione P0 stambecco, blend direzionali, lista senza decode completo, filtri Browser reali |
| `tests/check_clipdata.py` | 0 | PASS (45 controlli) | regressione metadati/legacy/persistenza M3 aggiornata |
| `tests/check_clipdata_game.py` | 0 | PASS (14 controlli) | regressione provenienza reale M3 |
| `tests/check_preview.py` | 0 | PASS (62 controlli) | regressione preview M2 |
| `tests/check_preview_save.py` | 0 | PASS (40 controlli) | regressione salvataggio/riapertura/undo-redo M2 |
| `tests/validate_creature_browser.py` | 0 | PASS | baseline fork |

Suite baseline completa: **22 test PASS / 10 FAIL** sul totale di 32
esecuzioni; i 10 FAIL sono esattamente i fallimenti preesistenti registrati in
`docs/TECH_DEBT_BASELINE.md` (LOD `0x400` in 8 test, `check_gear`,
`check_mocap` fixture esterna). I 15 test baseline verdi restano invariati;
nessuna nuova regressione introdotta da M4.

## Debito tecnico separato

I 10 fallimenti preesistenti sono registrati in
`docs/TECH_DEBT_BASELINE.md` come debito tecnico separato. Non sono stati
corretti né inclusi nello scope di M4.

## Build di verifica

- File: `/tmp/opencode/m4-build-final/cd_animator-0.45.1.zip`
- Dimensione: 277378 byte; 50 file (inclusi `analysis.py`, `inspector.py`,
  `clipdata.py`).
- SHA-256: `62ba9c105ae03c0501754b66ebfc2f3b84bb2d9fef01fb98ef8e9966ef8b4187`.
- Contenuti identici byte per byte ai 50 file correnti di `cd_animator`.
- Versione addon e `CHANGELOG.md` restano a `0.45.1` in attesa di validazione.
- Nessuna installazione definitiva; installazione Blender 0.45.1 esistente,
  vecchie directory e backup M0 non modificati.

## Vincoli operativi

Nessun push, release, tag pubblico o pull request; base upstream non
aggiornata; nessun asset di test originale modificato; nessun uso di Blender
MCP; archivio LN AnymALL non toccato. Fermato prima di M5 in attesa di
approvazione.
