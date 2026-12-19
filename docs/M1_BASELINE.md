# M1 — Baseline e regressioni

Data: 19 dicembre 2026.

Branch di sviluppo M1–M6: `feature/m1-m6`, creato da
`import/0.45.1-baseline` (commit `4dcba4b`). Il branch
`import/0.45.1-baseline` resta invariato come riferimento stabile 0.45.1.

## Verifiche preliminari

- Working tree pulito prima dell'esecuzione della suite.
- `origin` = `https://github.com/Losco-Nosciuto/cd-animator.git`;
  `upstream` = `https://github.com/shin2344234/cd-animator.git`.
- `main`, `origin/main` e `upstream/main` fermi a `d3c6652`; tag `v0.42.0`
  risolto al commit `d3c6652f9ed07deb45c387df3c7d2623fc94610d`.
- Nessun aggiornamento upstream, nessun push, nessuna release, nessuna
  installazione definitiva.
- Parità con la directory precedente
  `CDAnimator-Blender-0.43.0-Creature-Browser`: 46 file package contro 46,
  stessi nomi; nessuna differenza dopo normalizzazione CRLF/LF tranne
  `CHANGELOG.md` e `BATCH_IMPORT_README.txt`, aggiornamenti documentali
  intenzionali. `tests/validate_creature_browser.py` differisce per il solo
  path `ROOT = ... / "cd_animator"`.
- Backup M0: archivio SHA-256
  `b03dc6a03acc250268d012e3c1bcdc86a013fdec2b56fb0f8c3b4ccc5e1911bd`;
  `SHA256SUMS.tsv` (148 file) verificato con `sha256sum -c`.
- Installazione Blender esistente non modificata:
  `~/.config/blender/5.3/extensions/user_default/cd_animator/blender_manifest.toml`
  resta al timestamp `2026-12-19 11:18:35` (SHA-256
  `3f275105042d17380e512e05f7ca8e89968d999075e7b940df30db794335fb55`).
- Directory precedenti e backup non rimossi né modificati.

## Ambiente dei test

- Blender headless `5.3.0` (build `02f0899d78e3`, 2026-11-10).
- Profilo Blender isolato in `/tmp/opencode/m1-baseline/profile` con
  `BLENDER_USER_CONFIG`, `BLENDER_USER_SCRIPTS`, `BLENDER_USER_EXTENSIONS`,
  `BLENDER_USER_DATAFILES`; `TMPDIR=/tmp/opencode/m1-baseline/tmp`;
  `PYTHONDONTWRITEBYTECODE=1`; `--factory-startup`. Nessun addon installato
  usato; i test caricano il package dal repository.
- Gioco letto in sola lettura da
  `/mnt/nvme_games_apps/SteamLibrary/steamapps/common/Crimson Desert`.
- La directory `samples/` non è presente nel repository (esclusa da Git).
  Per eseguire i test che la richiedono sono state create copie temporanee
  fuori repository in `/tmp/opencode/m1-baseline/samples` dai pack del gioco
  corrente (gruppi 0009 e 0010): 57 file in `character` (2 `.pab`, 28 clip
  complete, 27 LOD) e 28 `.paa_metabin` in `actionchart`. Nessun asset è
  stato aggiunto al repository.
- Log completi in `/tmp/opencode/m1-baseline/logs/`.

## Risultati suite baseline 0.45.1

Comando base per ogni test:

```bash
blender -b --factory-startup --python-exit-code 1 --python tests/<test>.py -- <argomenti>
```

I quattro test basati sui campioni ricevono `samples/character`; `check_packs.py`
riceve cartella gioco e cartella `samples`; gli altri ricevono la cartella del
gioco. `validate_creature_browser.py` non riceve argomenti.

| Test | Exit | Secondi | Esito | Note |
|---|---:|---:|---|---|
| `validate_creature_browser` | 0 | 19 | PASS | `Creature Browser validation passed` |
| `check_bake` | 0 | 1 | PASS | |
| `check_build_list` | 0 | 21 | PASS | |
| `check_chains` | 0 | 12 | PASS | |
| `check_character` | 0 | 21 | PASS | |
| `check_cloth` | 0 | 80 | PASS | |
| `check_face` | 0 | 13 | PASS | |
| `check_ik` | 0 | 3 | PASS | |
| `check_mesh` | 0 | 4 | PASS | |
| `check_props` | 0 | 13 | PASS | |
| `check_seen` | 0 | 5 | PASS | |
| `check_sway` | 0 | 12 | PASS | |
| `check_tags` | 0 | 4 | PASS | |
| `check_textures` | 0 | 8 | PASS | |
| `check_voice` | 0 | 11 | PASS | |
| `check_export` | 1 | 0 | FAIL | errore decode LOD `0x400` |
| `check_gear` | 1 | 14 | FAIL | 3 check di tabella; resto PASS |
| `check_import` | 1 | 0 | FAIL | errore decode LOD `0x400` |
| `check_mocap` | 1 | 4 | FAIL | fixture `out/mocap/90_32.bvh` assente; primi 3 check PASS |
| `check_new_clip` | 1 | 1 | FAIL | errore decode template LOD `0x400` |
| `check_new_name` | 1 | 29 | FAIL | check iniziali PASS; errore decode LOD `0x400` in invio |
| `check_packs` | 1 | 3 | FAIL | check indice/skeleton/ricerca/cache PASS; errore decode LOD `0x400` |
| `check_retarget` | 1 | 9 | FAIL | check retarget iniziali PASS; errore decode LOD `0x400` in export |
| `check_send` | 1 | 7 | FAIL | primo invio senza LOD PASS; errore decode LOD `0x400` sul secondo invio |
| `check_skeletons` | 1 | 4 | FAIL | 265 skeleton PASS; errore decode LOD `0x400` |

Totale: 15 PASS (incluso il test fork) e 10 FAIL sul baseline 0.45.1 con il
gioco corrente.

## Analisi dei fallimenti baseline

### LOD con flag `0x400` (8 test)

I file LOD del gioco corrente hanno header con flag `0x59f` (broom) o `0x5df`
(Kliff), cioè il bit aggiuntivo `0x400` rispetto ai flag attesi dal parser
(`LOD_FLAGS = 0x190` più i flag del full clip). Il parser legge il lead con
un offset errato e `read_track_data` fallisce con `struct.error`
(`unpack_from requires a buffer...`). Il problema è già presente nel codice
0.45.1 e non dipende dalle modifiche M1; non è stato corretto in M1 perché
M1 non prevede modifiche funzionali.

Impatto: `check_import`, `check_export`, `check_new_clip`, `check_packs`,
`check_new_name`, `check_retarget`, `check_send`, `check_skeletons`.

### Tabelle StaticInfo in formato named-header (`check_gear`)

I record correnti di `iteminfo` e `characterinfo` usano il layout
named-header: i nomi sono nell'header, non nel body. `check_gear` usa
`idx.table(name)` e poi `staticinfo.record_name(body)`, che sul body del
named-header restituisce stringa vuota. La verifica diretta con
`idx.table_records(name)` conferma nomi non vuoti per tutti i record
(`characterinfo` 7315, con chiave 1 = `Kliff`; `iteminfo` 7073 contro il
valore atteso dal test 7064, cambiato nei dati del gioco corrente). I check
funzionali del gear passano.

### Fixture mocap esterna (`check_mocap`)

Manca il file fixtura pubblica CMU `out/mocap/90_32.bvh` richiesto dal test;
i primi tre check (lettura indice, ricerca `moonwalk`, rifiuto e URL)
passano, poi il test si interrompe copiando il file mancante. Non è stato
scaricato né aggiunto alcun asset al repository.

## Build di verifica

Build temporanea fuori repository con:

```bash
blender --command extension build --source-dir cd_animator --output-dir /tmp/opencode/m1-build
```

- File: `/tmp/opencode/m1-build/cd_animator-0.45.1.zip`
- Dimensione: 243118 byte; 46 file.
- SHA-256: `473877491063a18a69c702701fff6fbe81169de6b6ea271b8cd0879f96414ff5`.
- Contenuti identici byte per byte ai 46 file correnti di `cd_animator` e
  allo ZIP di verifica M0 in `/tmp/opencode/m0-build/CDAnimator-Blender-0.45.1.zip`.
- Nessuna installazione eseguita.

## Riferimento di regressione

Nessuna nuova regressione introdotta da M1 (modifica a codice applicativo:
nessuna; commit M1 solo documentale). Per le milestone successive il
riferimento da preservare è:

- 15 test verdi elencati sopra, incluso `validate_creature_browser`;
- 10 fallimenti baseline noti con cause sopra documentate, da rivalutare
  quando il piano lo richiederà;
- parità package e integrità backup già verificate.
