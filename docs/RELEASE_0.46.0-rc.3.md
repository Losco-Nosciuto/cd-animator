# Build di collaudo 0.46.0-rc.3

Data: 20 dicembre 2026.

Release candidate di collaudo con la piccola correzione UX
dell'Animation Inspector. **Nessuna modifica al motore di analisi o alle
misure cinematiche**: cambia solo `cd_animator/inspector.py` (più test e
documentazione). Restano invariati i limiti/dati non decodificati M5–M6 e il
debito tecnico baseline.

## Identità

- Implementazione M0–M6 congelata al commit `aa93be0`; bugfix soft lock
  multi-clip in `3af7b38`; questa modifica UX Inspector in commit locale
  successivo sul ramo `feature/m1-m6`.
- Manifest Blender:
  - `version = "0.46.0"` (numerica, compatibile con Blender);
  - `release_tag = "0.46.0-rc.3"`.
- `bl_info["version"] = (0, 46, 0)`.
- `CHANGELOG.md`: sezione `# CD Animator 0.46.0-rc.3`; `0.46.0-rc.2` resta
  come storico.

## Modifiche UX Inspector

- **Summary iniziale** nel report (e in cima al dialogo Inspector) con:
  durata live/import, classificazione e funzione correnti + snapshot import con
  evidenza, displacement root in armature-local e Blender world con path,
  velocità mean/median/max, yaw netto (twist firmato) + rotazione 3D netta/
  accumulata, continuità loop con tolleranze, staging points entry/exit e
  conteggio finestre di contatto per piede.
- **Copy Report to Clipboard**: copia l'intero `report_text` senza
  troncamenti (`line[:240]` rimosso dal percorso di copia; il testo integrale
  è anche in `details` e nel Text block).
- **Copy JSON to Clipboard**: copia JSON strutturato `cdanim.inspection` v1 con
  `summary`, `import_snapshot`, `current_action`, `motion` completo (eventi,
  contatti/gait, staging points, blend, provenienza inclusa nello snapshot).
- **Open in Text Editor**: crea/aggiorna un Text block
  `CD Animator Inspector - <action>` (Fake User, `cd_inspector=True`) con il
  rapporto integrale; riusa/attiva un Text Editor esistente o ne apre uno in
  una nuova finestra Blender.
- **Pulsanti sempre visibili**: Copy Report, Copy JSON e Open in Text Editor
  sono in una riga fissa sopra il Summary; i dettagli sono in una UIList
  scorrevole (`CDANIM_UL_inspector_lines`, 12 righe visibili) con tutte le
  righe di dettaglio integrali. Nessun dettaglio viene sostituito dal Summary.
- I pulsanti funzionano sia passando il payload sia risolvendo l'Armature/
  Action attiva dal contesto (percorso usato dai pulsanti nel dialogo).

## Verifica GUI della copia

Testato in una finestra Blender 5.3.0 reale (profilo GUI isolato, fixture
sintetica, nessun asset di gioco):
- `inspect_copy_report` senza argomenti → clipboard letto dopo il ciclo eventi
  GUI: `report_ok=true`, 6.610 caratteri / 85 righe, SHA-256 uguale al report
  integrale;
- `inspect_copy_json` senza argomenti → clipboard JSON: `json_ok=true`,
  49.165 caratteri, SHA-256 uguale al JSON integrale;
- `inspect_open_text` senza argomenti → `text_ok=true`, Text block
  `CD Animator Inspector - add_test_clip`, finestra Text Editor creata
  (`windows=2`, `text_editor_areas=1`).
- Test sintetico `tests/check_inspector_ux.py`: **PASS, 15 controlli**
  (summary, full detail, JSON, copy operator con contesto finto e payload
  lungo >5.000 caratteri, Text block/update, ordine pulsanti sopra UIList
  scorrevole).

## Regressione

Suite completa M1–M6 + test UX: **27 PASS / 10 FAIL su 37 esecuzioni**.
I 10 FAIL sono esattamente i fallimenti baseline preesistenti (LOD `0x400` ×8,
`check_gear`, `check_mocap`), invariati e registrati in
`docs/TECH_DEBT_BASELINE.md`. I 15 test baseline verdi e tutti i test M2–M6
restano PASS; `tests/check_inspector_ux.py` PASS (15 controlli); log in
`/tmp/opencode/m6-rc3-tests/logs/`.

## ZIP installabile e installazione

- File build:
  `/tmp/opencode/m6-rc3-build-final/cd_animator-0.46.0-rc.3.zip`
- Copia persistente:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-0.46.0-rc.3-20261220-000434.zip`
- Dimensione: **306879 byte**, 51 file.
- SHA-256:
  `8e92616a70d3091c9ed3b37a786cea26885cd07654370e2a650cfafbfdb3aaeb`.
- Manifest interno: `version = "0.46.0"`, `release_tag = "0.46.0-rc.3"`.
- Installata in Blender 5.3 sostituendo rc.2 (`extension remove` +
  `install-file -e`); file installati identici byte per byte allo ZIP;
  manifest installato SHA-256
  `8485cd473535277cd677e8bc13337666cfd6fc75323791762643e1cfa4b9113e`;
  `extension list` vede `cd_animator [installed]`; caricamento headless:
  operatori `inspect_action`, `inspect_copy_report`, `inspect_copy_json`,
  `inspect_open_text` presenti.

## Backup e stato

- Backup ripristinabile 0.45.1 invariato:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-installed-0.45.1-20261219-230819.tar.gz`
  (SHA-256 `e5205e853274f5ed5b95100f0c8ff0ea383440b98ace8ad6cd0684d33c503a36`)
  e directory con `SHA256SUMS.tsv` verificato.
- Backup M0 invariato.
- rc.2 superato: ZIP storico in
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-0.46.0-rc.2-20261219-232511.zip`
  (solo storico; per il collaudo usare rc.3).
- `docs/RELEASE_0.46.0-rc.2.md` marcato superato da rc.3; `README.md`,
  `docs/MANUAL_VALIDATION.md`, `docs/COORDINATES_UNITS.md`,
  `docs/M6_VALIDATION.md`, `docs/M0-M6_REPORT.md` aggiornati a rc.3.
- Nessun merge, push, tag, pubblicazione o release finale `0.46.0`.
