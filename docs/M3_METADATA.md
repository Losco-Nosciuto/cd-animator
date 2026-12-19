# M2 hardening — Salvataggio/Save As, riapertura, undo/redo

Data: 19 dicembre 2026.

Branch: `feature/m1-m6`.

## Verifica e correzioni M2

Durante una sessione di preview attiva, `save_pre` ripristina ora lo snapshot
baseline coordinato della scena prima che Blender scriva il file. `save_post`
e `save_post_fail` riapplicano la preview live mantenendo frame e stato
visualizzato. Il file scritto non contiene quindi:

- tracce NLA temporanee (`CD Preview Base`, `CD Preview Face`, ecc.);
- modifiche temporanee di `mute`, `is_solo`, azione/slot, influenza/blend o
  intervallo delle tracce utente;
- pose alterate, trasformazioni oggetto/rider o proprietà `cd_seated_action`;
- variazioni transitorie di frame, intervallo scena, preview range o FPS.

Più sessioni contemporanee sulla stessa scena condividono ora un unico
snapshot baseline coordinato (`_SceneCoord`), così il salvataggio con sessioni
su armature diverse non scrive stati intermedi di una sessione dentro il file.

Alla riapertura del `.blend` non risultano tracce temporanee, pose alterate,
modifiche di intervallo/FPS né sessioni di preview attive: il file contiene lo
stato baseline pre-preview.

Per undo/redo, gli operatori di preview non aggiungono passi alla cronologia
Blender. `undo_pre`/`redo_pre` ripristinano e chiudono le sessioni prima che
Blender scambi lo stato e `undo_post`/`redo_post` invalidano eventuali
riferimenti stale. Una sonda GUI locale su Blender 5.3 ha confermato che
Undo chiude la preview senza lasciare tracce temporanee e Redo non resuscita
una sessione chiusa; in modalità background l'operatore `bpy.ops.ed.undo` non
è disponibile, quindi il test automatico verifica direttamente gli handler.

File interessati: `cd_animator/preview.py`, `tests/check_preview_save.py`
(nuovo), `docs/sidebar.md`, `docs/M2_PREVIEW.md`.

Test dedicato: `tests/check_preview_save.py`, **PASS**, 40 controlli `ok`
(`save_pre`/`save_post_fail`, Save As e Save con due sessioni concorrenti,
riapertura pulita del file, undo/redo senza sessioni stale).

---

# M3 — Metadata Ownership & Preservation

Data: 19 dicembre 2026.

Commit implementativo M2 hardening: `ba442a4`.
Commit implementativo M3: `f5269f7`
(`Implement structured clip metadata ownership, provenance and legacy fallback (M3)`).

## Obiettivo e separazione dei dati

`cd_animator/clipdata.py` (nuovo) introduce una rappresentazione strutturata,
versionata e persistente dei metadati delle clip, separando:

1. **identità** (`identity`): percorso sorgente, percorso logico game quando
   ricavabile dalla cache, nome, SHA-256 e dimensione del file sorgente,
   template e flag nuova clip;
2. **dati intrinseci grezzi** (`intrinsic`): versione container, header flags
   raw (inclusi eventuali bit non decodificati), marker/tag originale in hex e
   testo decodificato di comodo, source hash, LOD, durata, FPS 30, tick LOD,
   frame count, `kind_slots`, skeleton dichiarato (raw hex + testo) e skeleton
   utilizzato, `rec1`, `rec2` e `ref_scale`;
3. **struttura dei canali** (`channels`): riepilogo compatto misurato dalle
   chiavi decodificate, con conteggi per rotazione/posizione/scala
   keyed/variabili/costanti/offset-costanti, tracce duplicate, root channels
   (`Bip01`, `B_MoveControl_01`) e righe compatte per traccia (hash, nome,
   tipo, conteggi e flag per canale — nessuna chiave raw);
4. **classificazione** (`classification`): struttura misurata con livello di
   evidenza separato dalla classificazione funzionale, che parte da
   `unknown`; `set_classification` richiede un livello di evidenza esplicito
   e rifiuta un'etichetta additiva priva di una base di evidenza;
5. **provenienza** (`provenance`): contesti non esclusivi (`contexts`) e
   riepiloghi compatti dei blend (`blends`), con contesto CharacterInfo
   (sorgente Base/DLC, chiave, nome), package, package slot
   (`DefaultUpperMain`, `RideOnHorse`, ...), chart radice, skeleton, nodi
   diretti, nodi da chart inclusi con catena `via`, riferimenti da motion
   blend con slot/indici esempio/parametri, e stato di compatibilità
   scheletrica per contesto.

Eventi e fasi restano di proprietà dello storico `Action.cd_meta` (nessuna
duplicazione di sorgenti grandi): `clipdata.read`/`write` li espongono nella
vista strutturata leggendoli dallo stato live.

Lo schema è `SCHEMA = "cdanim.clipdata"`, `SCHEMA_VERSION = 1`, persistito
come JSON compatto nella proprietà custom `Action["cd_clipdata"]`. Nessuna
chiave raw o grande dato sorgente viene copiata nelle Action.

## Fallback legacy 0.45.1

Leggendo un'Action 0.45.1 priva di `cd_clipdata`, `clipdata.read` ricostruisce
lo stesso schema dai vecchi campi (`cd_source`, `cd_lod`, `cd_duration`,
`cd_rec1`, `cd_blocks`, `cd_template`, `cd_batch_clip`, `cd_meta`) con marker
`storage = "legacy_0.45.1"`. I campi non disponibili restano `None`/unknown
(es. `rec2`, `ref_scale`, header flags, skeleton dichiarato); la struttura
canali deriva da `cd_blocks` con variabilità marcata come non nota invece di
essere indovinata. La lettura non muta l'Action.

Il primo merge di provenienza su un'Action legacy migra il record a storage
strutturato preservando tutti i valori delle proprietà `cd_*` esistenti e la
proprietà `migrated_from = "legacy_0.45.1"`. Tutti i `cd_*`, inclusi
`cd_source`, `cd_blocks`, `cd_rec1`, `cd_meta` e proprietà batch/face/move,
restano invariati e vengono preservati al salvataggio/riapertura.

## Provenienza e merge non distruttivo

- `record_provenance(idx, catalog, record, clip_names=None)` risolve il grafo
  reale del record: chart radice di ogni package slot, chart inclusi con
  catena, nodi diretti, motion blend con slot e parametri compatti, stato di
  compatibilità per rig; i risultati sono memorizzati in cache sul catalogo.
- `clipdata.merge_provenance` accetta contesti e riepiloghi blend e unisce per
  chiave stabile di contesto (record/package/slot/root chart/skeleton),
  mantenendo tutti i contesti precedenti, deduplicando i riferimenti e non
  sovrascrivendo i campi già presenti.
- `attach_record_provenance` è integrato in `_build_character` di
  `__init__.py` (Import character da Creature Browser), in `batch.import_clips`
  / `CDANIM_OT_creature_import` (import su armatura esistente, anche per clip
  già esistenti saltate) e in `anim.import_clip` per i metadati intrinseci,
  struttura canali, identità e hash contenuto.
- `clip.new_clip` imposta template/nuova clip e aggiorna durata; `clip._set_end`
  aggiorna `intrinsic.duration`/`frame_count` senza toccare i vecchi `cd_*`.
- `batch.import_clips` restituisce anche la mappa delle Action coinvolte per
  consentire il merge di provenienza sulle Action esistenti.

## Test M3 e regressioni

Ambiente: Blender headless 5.3.0, profilo isolato, `--factory-startup`,
`PYTHONDONTWRITEBYTECODE=1`, fixture sintetiche in `TMPDIR`; nessun asset di
gioco copiato o modificato.

| Test | Exit | Esito | Copertura |
|---|---:|---|---|
| `tests/check_clipdata.py` | 0 | PASS (45 controlli) | schema, flags/tag raw, rec1/rec2/ref_scale, canali, eventi/fasi, fallback legacy, merge provenienze/blend, regole evidenza, save/reopen, `new_clip` |
| `tests/check_clipdata_game.py` | 0 | PASS (14 controlli) | provenienza reale gioco: slot package Ibex, 5.955 clip / 48 blend summary, nodi diretti/inclusi/blend, compatibilità, merge multi-CharacterInfo |
| `tests/check_preview.py` | 0 | PASS (62 controlli) | regressione M2 preview |
| `tests/check_preview_save.py` | 0 | PASS (40 controlli) | regressione M2 salvataggio/Save As/riapertura/undo-redo |
| `tests/validate_creature_browser.py` | 0 | PASS | baseline fork |

Suite baseline 0.45.1 rieseguita: **15 test baseline verdi confermati**, **10
fallimenti baseline invariati** rispetto a `docs/M1_BASELINE.md` (LOD `0x400`
in 8 test, `check_gear`, `check_mocap` fixture esterna). Nessuna nuova
regressione introdotta da M2 hardening o M3.

Log: `/tmp/opencode/m3-tests/logs/`.

## Decisioni e limiti documentati

- I bit di header non decodificati restano valore numerico raw; il testo del
  tag è conservato insieme ai byte originali in hex.
- La struttura canali viene misurata dalle chiavi decodificate all'import; le
  Action legacy usano `cd_blocks` con variabilità `None`. Dopo modifiche
  manuali delle curve in Blender il riepilogo salvato non viene ricalcolato
  automaticamente (potrà essere aggiornato dall'analisi on-demand delle
  milestone successive).
- Eventi e fasi restano di proprietà di `cd_meta`: la vista strutturata li
  legge live e li riscrive aggiornati a ogni `write`; non vengono duplicati
  come sorgente indipendente.
- `record_provenance` distingue Base/DLC, record, package slot, chart radice,
  catena include, nodo e blend; non dichiara l'uso runtime delle clip.
- La classificazione funzionale non deduce additività da nome o numero di
  ossa; eventuali etichette richiedono evidenza esplicita.
- Versione addon e `CHANGELOG.md` restano a `0.45.1` in attesa di validazione.

## Build di verifica

- File: `/tmp/opencode/m3-build-final/cd_animator-0.45.1.zip`
- Dimensione: 264957 byte; 48 file (include `clipdata.py`).
- SHA-256: `b9f9230cc1b173f4d71972820164dfd74d66d7111ba2d21864eca46433db551d`.
- Contenuti identici byte per byte ai 48 file correnti di `cd_animator`.
- Nessuna installazione definitiva; installazione Blender 0.45.1 esistente,
  vecchie directory e backup M0 non modificati.

## Vincoli operativi

Nessuna modifica agli archivi di gioco, a LN AnymALL, all'installazione
Blender esistente, alle vecchie directory o ai backup; nessun push, release,
tag pubblico o pull request; base upstream non aggiornata automaticamente;
nessun uso di Blender MCP o asset proprietari nel repository.
