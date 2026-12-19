# M2 — Preview Lifecycle & Rollback

Data: 19 dicembre 2026.

Branch: `feature/m1-m6`.
Commit implementativo: `068f8f9` (`Implement reversible preview sessions and
lifecycle rollback (M2)`).
Baseline di riferimento: `import/0.45.1-baseline` (`4dcba4b`).

## Oggetto della milestone

Separare l'import definitivo dalla preview e introdurre un sistema di preview
esplicito, reversibile e non distruttivo per le Action già presenti nel file
Blender, senza modificare le Action sorgente, senza eliminare tracce NLA
dell'utente e senza rigenerare `chains.bake` o `cloth.set_range`.

L'import esistente (`anim.activate_clip`) resta invariato per non rompere il
comportamento e i test della baseline 0.45.1. La preview usa ora il nuovo
`PreviewSession` ed è esposta tramite pulsanti dedicati nel pannello laterale.

## File interessati

- `cd_animator/preview.py` (nuovo): `PreviewSession`, snapshot/rollback,
  modalità Isolated / Overlay / NLA, handler del ciclo di vita Blender,
  operatori UI e API di comodo.
- `cd_animator/__init__.py`: import del modulo `preview`, registrazione delle
  classi e degli handler, box **Preview (reversible)** nel pannello laterale,
  ripristino delle sessioni aperte alla disattivazione dell'addon.
- `tests/check_preview.py` (nuovo): fixture sintetica autosufficiente per
  isolamento, overlay, NLA, rollback, lifecycle e compatibilità.
- `docs/sidebar.md`: documentazione dei nuovi controlli di preview.

Nessuna modifica ai parser dei formati, agli Action importer/exporter, ai
branch precedenti o ai backup. Versione manifest/addon e `CHANGELOG.md` non
sono state incrementate: la milestone è in attesa di validazione.

## Decisioni architetturali e comportamento

### Snapshot e ripristino

`PreviewSession` cattura prima di ogni preview:

- Action attiva, slot, `action_blend_type`, `action_extrapolation`,
  `action_influence`, `use_nla`, `use_tweak_mode` e traccia NLA attiva;
- tutte le tracce NLA dell'utente e i loro strip: `mute`, `is_solo`, `lock`,
  azione/slot, influenza, blend, estrapolazione, intervallo, parametri di
  tempo/scala/animazione e stato di mute dello strip;
- posa completa delle ossa (modalità di rotazione, quaternion, Euler,
  axis-angle, location, scale) e `pose_position` dell'armatura;
- trasformazione locale/mondiale dell'oggetto, parenting, `matrix_parent_inverse`
  e proprietà `cd_seated_action`;
- frame corrente/subframe, intervallo scena, `frame_step`, range di preview,
  FPS e `fps_base`.

Il ripristino è idempotente e raccoglie eventuali problemi in
`session.problems` senza interrompere il rollback degli altri campi. Il
salvataggio e il ripristino di `is_solo` vengono eseguiti in due passate perché
Blender azzera i flag solo delle altre tracce quando se ne modifica uno.

### Isolated Action

- Snapshot completo, reset della posa tramite `anim.reset_pose`, nessuna
  chiave di rest-pose creata: le ossa senza canali restano alla posa di riposo
  e i canali mancanti non ereditano la clip precedente.
- Isolamento NLA temporaneo tramite `mute` e azzeramento temporaneo di
  `is_solo`; nessuna traccia utente viene rimossa o modificata strutturalmente.
  Le tracce companion `CD face` e `CD chains` restano attive come previsto
  dall'addon.
- Selezione dello slot corretto dell'Action (preferenza per lo slot OBJECT
  dell'armatura; supporto per slot espliciti e Action multi-slot).
- Compatibilità facciale: una clip facciale (``cd_face=True``) in modalità
  layer viene mostrata sopra l'Action corpo attiva tramite una traccia
  temporanea, mentre una preview corpo conserva la traccia `CD face` esistente
  e sposta solo temporaneamente un'eventuale facciale attiva sul layer facciale.
- Compatibilità rider: se l'armatura è `cd_seated`, viene applicato
  `anim.seat_rider` e la trasformazione dell'oggetto viene ripristinata al
  termine.

### Overlay Preview

- Base Action su uno strip NLA temporaneo e Overlay Action come Action attiva,
  con influenza e modalità di composizione Blender scelte esplicitamente
  (`REPLACE`, `COMBINE`, `ADD`, `SUBTRACT`, `MULTIPLY`). Non viene inferita
  automaticamente alcuna semantica additiva da nomi o metadati.
- Influenza regolabile 0–1 tramite `action_influence` dell'Action attiva;
  i canali non presenti nell'overlay restano quelli della base.
- Sincronizzazione manuale: `phase_offset` sposta l'inizio dello strip base
  rispetto all'overlay (positivo = overlay in anticipo rispetto alla base);
  `frame_start`/`frame_end` e `set_overlay(frame_end=...)` definiscono
  l'intervallo temporale. `set_overlay` aggiorna in vivo influenza,
  composizione, fase e fine intervallo.
- Nessuna modifica alle Action sorgente; strip e tracce temporanee vengono
  rimossi al ripristino.

### NLA Composition

`nla_composition()` non resetta la posa, non muta la Action attiva, non
disattiva `use_nla`, non muta/silenzia tracce e non cambia frame, intervallo o
FPS: valuta normalmente lo stack rispettando le impostazioni dell'utente.

### Ciclo di vita e casi limite

- **Action cambiata durante preview:** `change_action()` aggiorna l'Action
  mostrata mantenendo lo snapshot originale; anche una modifica esterna di
  `ad.action` viene annullata dal `restore()` finale.
- **Cambio armatura / sessioni ripetute e concorrenti:** ogni sessione è
  legata alla propria armatura e non dipende da `context.object`; sessioni su
  armature diverse sono indipendenti, una nuova sessione sulla stessa armatura
  chiude e ripristina la precedente prima di creare il nuovo snapshot.
- **Errori e annullamento:** `isolated`, `overlay_preview` e i context manager
  ripristinano lo snapshot e chiudono la sessione se un errore avviene durante
  l'applicazione; `restore()`, `cancel()`, `close()` e `end()` sono idempotenti.
- **NLA Tweak Mode:** viene temporaneamente lasciato per applicare la preview e
  viene ripristinato con la traccia attiva originale; se Blender non consente
  il ripristino, il problema viene registrato in `session.problems` (fallback
  esplicito).
- **Salvataggio / Save As / riapertura:** `save_pre` ripristina temporaneamente
  lo snapshot baseline (azioni, slot, tracce NLA, pose, trasformazioni,
  scena, FPS e proprietà custom) prima che Blender scriva il file; `save_post`
  e `save_post_fail` riapplicano la preview live mantenendo frame e stato
  visualizzato. Il file salvato contiene quindi lo stato pre-preview: nessuna
  traccia temporanea, posa alterata o modifica transitoria. Alla riapertura
  non restano sessioni attive né residui di preview. Più sessioni sulla stessa
  scena condividono un unico snapshot baseline coordinato.
- **Caricamento/chiusura file:** `load_pre` ripristina le sessioni aperte,
  `load_post` e `exit_pre` gestiscono l'invalidazione senza riferimenti stale.
- **Undo/redo:** i quattro operatori di preview non aggiungono passi di undo;
  `undo_pre`/`redo_pre` ripristinano e chiudono le sessioni prima che Blender
  scambi lo stato, e `undo_post`/`redo_post` invalidano eventuali riferimenti
  stale. Dopo Undo/Redo non restano tracce temporanee o sessioni fantasma.
- **Disattivazione addon:** `unregister()` ripristina le sessioni aperte e
  rimuove gli handler.
- **Chains/cloth:** la preview non chiama `chains.bake` né `cloth.set_range`;
  le tracce `CD chains` esistenti restano intatte. Le Action sorgente non
  vengono mai modificate.

### UI

Il pannello CD Animator espone il box **Preview (reversible)** con:

- `Preview active action (isolated)` (`cd_animator.preview_isolated`);
- `Overlay preview...` (`cd_animator.preview_overlay`, dialogo con Action
  overlay, base, composizione, influenza, offset di fase, fine frame);
- `NLA composition` (`cd_animator.preview_nla`);
- `End preview (restore)` (`cd_animator.preview_end`) mentre una sessione è
  attiva.

## Test M2

Ambiente: Blender headless 5.3.0, profilo isolato, `--factory-startup`,
`PYTHONDONTWRITEBYTECODE=1`, cache temporanea.

```bash
blender -b --factory-startup --python-exit-code 1 --python tests/check_preview.py
```

Risultato: **PASS**, 62 controlli `ok`, 0 `FAIL`, uscita 0. Log:
`/tmp/opencode/m2_check_preview.log`.

Copertura del test sintetico:

- Isolated full → partial → full e partial → partial senza residui di posa;
- ossa senza canali at rest e assenza di keyframe rest-pose;
- NLA preesistente mutata solo temporaneamente, tracce companion preservate,
  ripristino completo di stato, strip e `is_solo`;
- snapshot/ripristino di Action, slot, flag di valutazione, pose, oggetto,
  parenting, scena, FPS, range di preview e proprietà custom;
- Overlay con influenza 0/0.5/1, composizione esplicita REPLACE/ADD/COMBINE,
  base intatta sui canali assenti, offset di fase e intervallo temporale,
  source Action invariata;
- NLA Composition senza mutazioni;
- cambio Action, cambio armatura, sessioni ripetute/concorrenti, contesto con
  eccezione, errore durante applicazione parziale, NLA Tweak Mode;
- compatibilità CD face/CD chains (senza rigenerazioni chains/cloth), rider
  seating, Action multi-slot e Fake User;
- handler `load_pre`, `load_post`, disattivazione addon e operatori UI;
- richieste invalide rifiutate senza mutare lo stato;
- regressione dedicata `tests/check_preview_save.py` (40 controlli PASS):
  `save_pre`/`save_post_fail`, Save As e Save con due sessioni concorrenti,
  riapertura pulita del `.blend`, assenza di tracce temporanee/pose alterate,
  gestione undo/redo senza sessioni stale.

### Regressione baseline

Rieseguita la suite baseline 0.45.1 dopo M2 nello stesso profilo isolato
(log in `/tmp/opencode/m2-tests/logs/`). Rispetto a M1:

- **15 test baseline verdi confermati** (`validate_creature_browser`,
  `check_bake`, `check_build_list`, `check_chains`, `check_character`,
  `check_cloth`, `check_face`, `check_ik`, `check_mesh`, `check_props`,
  `check_seen`, `check_sway`, `check_tags`, `check_textures`, `check_voice`);
- **10 fallimenti baseline invariati** rispetto a `docs/M1_BASELINE.md`:
  LOD con flag `0x400` in `check_import`, `check_export`, `check_new_clip`,
  `check_packs`, `check_new_name`, `check_retarget`, `check_send`,
  `check_skeletons`; `check_gear` per layout named-header/conteggio dati
  corrente; `check_mocap` per fixture esterna assente;
- `check_preview` aggiuntivo: PASS (62 controlli).

Nessuna nuova regressione introdotta da M2.

## Build di verifica

Build temporanea fuori repository:

```bash
blender --command extension build --source-dir cd_animator --output-dir /tmp/opencode/m2-build-final
```

- File: `/tmp/opencode/m2-build-final/cd_animator-0.45.1.zip`
- Dimensione: 253193 byte; 47 file (include `preview.py`).
- SHA-256: `d1c489d28241780b124946fd173f4ad9cf7e4dff26b657fa4b70ef4e8a32d709`.
- Contenuti identici byte per byte ai 47 file correnti di `cd_animator`.
- Nessuna installazione definitiva; l'installazione Blender 0.45.1 esistente,
  le vecchie directory e i backup restano non modificati.

## Vincoli operativi rispettati

Nessuna modifica agli archivi di gioco, a LN AnymALL, all'installazione
Blender esistente, alle vecchie directory o ai backup; nessun push, release,
tag pubblico o pull request; base upstream non aggiornata automaticamente.
