# Piano approvato M1–M6 e migrazione M0

Documento di riferimento per la nuova sessione OpenCode. Il piano M1–M6 è
stato approvato dal committente il 19 dicembre 2026. La fase M0 (fork GitHub
e migrazione workspace) è stata eseguita e deve essere confermata dall'utente
prima di iniziare M1.

## Stato di partenza

- Fork ufficiale: <https://github.com/Losco-Nosciuto/cd-animator>
- Upstream: <https://github.com/shin2344234/cd-animator>
- Tag upstream di base: `v0.42.0`
- Commit upstream di base: `d3c6652f9ed07deb45c387df3c7d2623fc94610d`
- Branch locale di migrazione: `import/0.45.1-baseline`
- Versione portata nel fork: `0.45.1` (locale; non è una release upstream)
- Licenza: MIT — Copyright (c) 2026 Seth
- Documenti P0 esterni di riferimento:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/LN_AnymALL/docs/`
  (`P0_Report_Ibex.md`, `P0_Report_Ibex_Appendice_Azioni.md`,
  `P0_01_Report_Ibex.md`, `plan.md`)

## Deliverable M0

- Fork verificato GitHub come fork di `shin2344234/cd-animator`.
- Nuova directory: `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/CDAnimator`
- Branch locale con le modifiche 0.45.1 trasferite sopra `v0.42.0`, senza
  aggiornamento automatico all'ultima upstream.
- Remotes: `origin` = fork personale, `upstream` = repository originale.
- README upstream aggiornato con le funzionalità fork; changelog completo in
  `cd_animator/CHANGELOG.md`; `.gitignore` per cache/asset locali.
- Backup integrale e manifest hash disponibili fuori repository in
  `../Backups/CDAnimator-M0-20261219-173518/` e archivio
  `../Backups/CDAnimator-M0-backup-20261219-173518.tar.gz`.
- Vecchie directory e installazione Blender 0.45.1 non modificate.
- Pubblicazione del branch/commit sul fork: **non autorizzata**; attendere
  verifica e autorizzazione separata.

---

# Piano M1–M6

## Obiettivo

Rendere CD Animator affidabile per importazione, classificazione,
investigazione e visualizzazione delle animazioni in Blender, preservando le
funzionalità esistenti e senza trasformarlo in un animation editor completo.

## M1 — Baseline e regressioni

Prima di modifiche funzionali:

1. Verificare integrità del repository, `origin`/`upstream` e stato del branch.
2. Eseguire la suite baseline 0.45.1 e il test fork
   `tests/validate_creature_browser.py` in profilo Blender isolato.
3. Confermare la parità con la precedente directory di sviluppo.
4. Creare un branch dedicato al refactoring M2–M6 e conservare la baseline
   `import/0.45.1-baseline` come riferimento stabile.

## M2 — Preview Lifecycle & Rollback

Implementare tre modalità reversibili:

### Isolated Action

- Snapshot completo prima della preview.
- Reset pose.
- Isolamento temporaneo delle NLA interferenti, preferendo mute/stato
  temporaneo a modifiche strutturali.
- Attivazione Action e slot corretti.
- Ossa non animate in rest pose senza creare keyframe rest-pose.
- Gestione dei canali mancanti.

### Overlay Preview

- Base Action + Overlay Action.
- Influenza regolabile 0–1.
- Modalità di composizione supportata da Blender scelta esplicitamente.
- Nessuna interpretazione automatica dell'additività senza evidenze.
- Sincronizzazione manuale di fase e intervallo temporale.
- Base intatta sui canali non presenti nell'overlay.

### NLA Composition

- Valutazione normale dello stack NLA.
- Rispetto delle impostazioni utente.
- Nessun reset o ripristino indesiderato.

### Requisiti PreviewSession

- Gestire: cambio Action durante preview, cambio armatura, caricamento/chiusura
  file, disattivazione addon, sessioni ripetute/concorrenti, NLA Tweak Mode.
- Ripristinare: Action precedente, slot, stato tracce NLA/strip (`mute`,
  `is_solo`, influenza, blend, estrapolazione, intervallo), frame corrente,
  intervallo scena, FPS, stato di valutazione, posa e trasformazioni base.
- Non cancellare tracce utente, non modificare Action sorgente.
- Compatibilità con `CD face`, `CD chains`, cloth e rider.
- Evitare rigenerazioni `chains.bake`/cloth non necessarie o ripristinarle
  integralmente.
- Ripristino anche dopo errore, annullamento o applicazione parziale.

## M3 — Metadata Ownership & Preservation

Separare:

- metadati intrinseci della clip (header, lead, skeleton dichiarato, durata,
  flags, tag, ref_scale, rec2 dove decodificato);
- struttura dei canali (keyed/variabili/costanti, regioni, root channels);
- classificazione funzionale con livello di evidenza;
- provenienza contestuale per CharacterInfo/pacchetto/chart/include/blend.

Regole:

- Una clip può appartenere a più creature/chart con ruoli diversi.
- Non sovrascrivere provenienze precedenti analizzando un nuovo CharacterInfo.
- Conservare rec2, parametri blend, fasi e flag già decodificati senza
  duplicare grandi dati sorgente nelle Action.
- Preservare tutte le proprietà `cd_*` e le Action legacy.
- Non dichiarare additiva una clip per solo nome o numero di ossa animate.
- Schema metadati versionato; fallback in lettura per Action 0.45.1.

## M4 — Creature Browser, Provenance & Performance

- Distinguere Direct, Included Chart, Motion Blend e Folder Candidate.
- Provenienza non esclusiva: ogni clip può avere più riferimenti completi di
  package, chart, slot, catena include, blend, percorso, compatibilità e
  origine Base/DLC quando nota.
- Direct non significa “esclusivo della specie”.
- Filtri combinabili e pannelli dettaglio collassabili.
- Mantenere ricerca nome/ID, selezione multipla, checkbox, batch import,
  skip existing, fake user, preview last e validazione scheletrica.
- Analisi lazy/cache con invalidazione deterministica; nessuna decodifica
  completa delle clip durante ricerca/ridisegno.
- Misurare tempi rispetto alla baseline 0.45.1.
- Classificare struttura e funzione separatamente (Full Body, Partial Body,
  Additive Candidate, Static Correction Pose, Facial, Secondary Motion,
  Unknown), con etichette verificate/dedotte/ignote.
- Non ridisegnare inutilmente la UI.

## M5 — Root Motion & Animation Event Inspection

- Distinguere unità sorgente, coordinate locali armatura, mondo Blender e
  scala oggetto.
- Mostrare spostamento netto, lunghezza traiettoria, yaw effettivo e rotazione
  tridimensionale complessiva.
- Nessuna conversione implicita o assunzione metro = unità sorgente.
- Ispezionare eventi/fasi da `cd_meta`; segnalare tipi non decodificati/ignoti.
- In-place/travel preview solo se reversibile, verificabile e non distruttiva.
- Nessun character controller, IK, foot locking procedurale o animation engine
  custom.

## M6 — Validation & Regression Testing

Copertura minima:

1. Full-body → Partial → Full-body.
2. Partial → Partial.
3. Isolated con NLA preesistente.
4. Ripristino stack NLA.
5. Overlay Action parziale su locomozione base.
6. Action Slot e Fake User.
7. Compatibilità Face e Chains.
8. Preservazione metadati.
9. Batch Import senza duplicati.
10. Provenienze multiple.
11. Compatibilità file Blender esistenti.
12. Assenza modifiche Action sorgente.
13. Prestazioni con centinaia di Action.

Includere sempre la regressione 0.45.1 dei blocchi traccia duplicati per lo
stesso osso (`B_Add_Tail_000…002` nella clip ibex/horse
`cd_rd_prh_basic_00_00_abn_dam_05_00`).

## Test e fixture

- Usare Blender headless 5.3.0, profili isolati, `PYTHONDONTWRITEBYTECODE=1`,
  cache temporanea.
- Non usare Blender MCP.
- Fixture sintetiche o copie temporanee autorizzate; mai `Stambecco.blend`
  originale; nessun asset proprietario nel repository.
- Test esistenti: `tests/validate_creature_browser.py` (baseline fork),
  test upstream `tests/check_*.py`.
- Nuovi test previsti: preview isolation/rollback, metadata, provenance/cache,
  root/event inspection, benchmark browser.
- Non dichiarare compatibilità con versioni Blender non testate.
- Non fare commit, push, release o installazione definitiva senza i relativi
  controlli e autorizzazioni.

## Rischi principali

- Ordine di valutazione NLA/Action/Slot in Blender 5.3 e differenze 4.4/4.5.
- Operazioni collaterali di `chains.bake`, `cloth.set_range`, rider seating.
- Semantica additiva/delta non equivalente a un generico blend Blender.
- Dati DLC e risoluzione asset attualmente limitata all'indice base.
- Ambiguità semantiche nei campi ancora non decodificati dello schema chart.
- Crescita delle proprietà Action: conservare solo riepiloghi compatti.
