# HANDOFF — M0 completato, in attesa del nuovo workspace OpenCode

Data: 19 dicembre 2026 (ora locale).

## Checkpoint bloccante

Questo workspace è pronto per essere aperto in **OpenCode Desktop**.
L'utente deve aprire la directory:

`/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/CDAnimator`

e confermare esplicitamente che il nuovo workspace funziona prima di iniziare
M1 e qualsiasi implementazione M2–M6. La sessione precedente e la directory di
sviluppo precedente **non sono state rinominate, spostate o cancellate**.

Riferimenti alla sessione precedente:

- Sessione OpenCode: `ses_d75afcedbffdumr6sJdn3ztLcC`
- Directory di lavoro precedente:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/CDAnimator-Blender-0.43.0-Creature-Browser`
- Il contesto completo della precedente sessione resta nella vecchia sessione;
  questo documento trasferisce stato, commit, test, backup e piano approvato.

## Repository GitHub

- Fork ufficiale: <https://github.com/Losco-Nosciuto/cd-animator>
- Upstream: <https://github.com/shin2344234/cd-animator>
- Relazione verificata via GitHub API: il fork ha `fork: true` e
  `parent.full_name = shin2344234/cd-animator`.
- Account autenticato `gh`: `Losco-Nosciuto` (LN Design).
- Remotes locali:
  - `origin` = `https://github.com/Losco-Nosciuto/cd-animator.git`
  - `upstream` = `https://github.com/shin2344234/cd-animator.git`
- Repository upstream non modificato; nessun push effettuato.
- Pubblicazione delle modifiche sul fork: **non ancora autorizzata**;
  attendere verifica e autorizzazione separata.

## Baseline upstream e migrazione locale

- Upstream: MIT, autore Seth (`shin2344234`), repository `cd-animator`.
- Tag di base identificato con certezza: `v0.42.0`
- Commit upstream di base:
  `d3c6652f9ed07deb45c387df3c7d2623fc94610d`
- Base verificata confrontando la vecchia 0.42.1 locale con `v0.42.0`:
  differenze locali limitate a Batch Import, `anim.import_clip(...,
  activate=False)`, versione manifest e versione `bl_info`.
- Nostra versione locale trasferita: **0.45.1** (non è una release upstream).
- Branch locale corrente: `import/0.45.1-baseline`
- Commit di migrazione locale (non pushato):
  `55e800782932e098fc307706d53eb2320bc3d1f3`
  (`Import local 0.45.1 fork baseline: Creature Browser, parsers, batch import`)
- La storia upstream è preservata; il commit di migrazione è il primo commit
  locale sopra `v0.42.0`.
- Non è stato eseguito alcun aggiornamento automatico all'ultima upstream
  (`main` upstream è fermo a `d3c6652`).

### Contenuto trasferito

Modifiche rispetto a `v0.42.0`:

- `cd_animator/formats/staticinfo.py`: layout named-header (`TableRecord`) e
  campi pacchetti CharacterInfo;
- `cd_animator/formats/paac.py`: layout PAAC compatto e adattatore;
- `cd_animator/formats/paa_codec.py`: `read_track_headers` leggero per
  validazione tracce;
- `cd_animator/actioncharts.py`: pacchetti azione, percorsi normalizzati,
  cache usi v2;
- `cd_animator/creatures.py` (nuovo): catalogo CharacterInfo, risoluzione
  appearance/skeleton/pacchetti, validazione tracce/hash, provenienze;
- `cd_animator/creature_browser.py` (nuovo): Creature Browser, filtri,
  selezione diretta/ereditata/inversione, import integrato, debounce;
- `cd_animator/batch.py` (nuovo): import batch riutilizzabile;
- `cd_animator/anim.py`: `import_clip(... activate=True)` e fix blocchi
  traccia duplicati per osso (0.45.1);
- `cd_animator/packs.py`: indici tabelle Base/DLC, `TableRecord`, risoluzione;
- `cd_animator/__init__.py`: integrazione Creature Browser, opzioni import
  personaggio senza liste animazioni, operatori;
- `cd_animator/CHANGELOG.md`: 0.42.1, 0.43.0, 0.44.0, 0.44.1, 0.45.0, 0.45.1;
- `cd_animator/BATCH_IMPORT_README.txt`: istruzioni aggiornate;
- `README.md` originale upstream aggiornato con nota fork, sezione Creature
  Browser/batch import, comando test fork e crediti preservati;
- `.gitignore` aggiornato per ZIP, cache test, asset/archivi locali e `.blend`;
- `docs/M1-M6_PLAN.md`: piano M1–M6 approvato;
- `tests/validate_creature_browser.py`: test headless fork adattato alla
  struttura upstream `cd_animator/` (identico all'originale salvo il path del
  package).

## Backup M0

- Directory backup:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-M0-20261219-173518`
- Archivio ripristinabile:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-M0-backup-20261219-173518.tar.gz`
  SHA-256: `b03dc6a03acc250268d012e3c1bcdc86a013fdec2b56fb0f8c3b4ccc5e1911bd`
- Manifest hash: `SHA256SUMS.tsv` nella directory backup (148 file).
- Contiene copie integrali di:
  - `CDAnimator-Blender-0.43.0-Creature-Browser` (sviluppo precedente)
  - `CDAnimator-Blender-0.42.1-Batch` (originale locale)
  - `CDAnimator-DLC-Research`
  - tutti i ZIP `CDAnimator-Blender-0.42.1` … `0.45.1`
- Verifica eseguita: `sha256sum -c SHA256SUMS.tsv`, estrazione archivio in
  `/tmp/opencode` e `diff -qr` senza differenze; archivio leggibile.
- Le directory vecchie non sono state rimosse né modificate. Cleanup differito
  solo dopo conferma del nuovo workspace e autorizzazione esplicita.

## Parità funzionale e test M0

- Confronto sorgenti: 44 file di codice/configurazione del package
  `CDAnimator/cd_animator` identici alla vecchia 0.45.1 modulo normalizzazione
  CRLF/LF; solo documentazione aggiornata intenzionalmente.
- Test headless eseguito nel nuovo repository con Blender 5.3.0:
  `TMPDIR=/tmp/opencode PYTHONDONTWRITEBYTECODE=1 blender -b --factory-startup --python-exit-code 1 --python tests/validate_creature_browser.py`
- Esito: **Creature Browser validation passed**; output identico alla baseline
  0.45.1 (40 righe).
- Copertura: parser StaticInfo/PAAC, 7 creature, Fox 30051 (5622 → 335
  compatibili), selezione, import character, import batch, skip duplicati,
  clip ibex/horse con blocchi duplicati `B_Add_Tail_000…002`.
- Build di parità in directory temporanea:
  `/tmp/opencode/m0-build/CDAnimator-Blender-0.45.1.zip` (46 file, stessi nomi
  dello ZIP 0.45.1 precedente, manifest `0.45.1`). Nessuna installazione
  definitiva eseguita.
- Installazione Blender precedente (0.45.1 in
  `~/.config/blender/5.3/extensions/user_default/cd_animator`) **non
  modificata**.

## P0 e piano approvato

- Piano approvato: [docs/M1-M6_PLAN.md](docs/M1-M6_PLAN.md)
- Rapporti P0 esterni al repository:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/LN_AnymALL/docs/P0_Report_Ibex.md`,
  `P0_Report_Ibex_Appendice_Azioni.md`, `P0_01_Report_Ibex.md`, `plan.md`.
- I rapporti P0 non sono copiati nel repository perché contengono percorsi e
  osservazioni locali di gioco; restano disponibili sul filesystem locale.

## Attività residue

1. **Checkpoint M0:** utente apre `CDAnimator` in OpenCode Desktop, verifica
   repository/branch/documenti e conferma la migrazione.
2. **M1:** verificare integrità, origin/upstream, test baseline 0.45.1,
   parità con vecchia directory; creare branch dedicato M2–M6.
3. **M2–M6:** implementare secondo `docs/M1-M6_PLAN.md` e direttive utente
   (preview lifecycle/rollback, metadata ownership, provenance/cache
   performance, root motion/event inspection, validazione 13 casi).
4. **Cleanup differito M0.6:** solo dopo conferma, presentare elenco esatto
   percorsi vecchi e attendere approvazione prima di rimuovere.
5. **Pubblicazione/installazione:** non eseguire push sul fork, release o
   installazione definitiva senza autorizzazione separata.
