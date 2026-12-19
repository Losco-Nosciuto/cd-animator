> **Superata da `0.46.0-rc.2`.** Questa build conteneva il soft lock
> multi-clip corretto in `0.46.0-rc.2` (`docs/RELEASE_0.46.0-rc.2.md`). Conservata
> come riferimento storico; usare `cd_animator-0.46.0-rc.2.zip` per il collaudo.

# Build di collaudo 0.46.0-rc.1

Data: 19 dicembre 2026.

## Identità della build

- Implementazione M0–M6 **congelata** al commit `aa93be0`
  (`Record consolidated M0-M6 validation report`), a sua volta basata su
  `261e862` (M6 implementativo) e sui commit M0–M5.
- Identificativo di release candidate: **`0.46.0-rc.1`**.
- Manifest Blender (`cd_animator/blender_manifest.toml`):
  - `version = "0.46.0"` — versione numerica semver compatibile con Blender;
  - `release_tag = "0.46.0-rc.1"` — identificativo della build di collaudo.
- `bl_info["version"]` in `cd_animator/__init__.py`: `(0, 46, 0)` (tupla
  numerica richiesta dal caricatore add-on).
- `CHANGELOG.md`: sezione `# CD Animator 0.46.0-rc.1` con l'indicazione della
  versione manifest numerica e il riepilogo M2–M6.
- I file applicativi Python dell'implementazione M0–M6 non sono stati
  modificati in questa fase di packaging: sono cambiati solo manifest,
  `bl_info` di versione, changelog e documentazione.

## ZIP installabile per il collaudo

- File temporaneo di build:
  `/tmp/opencode/m6-rc1-build-final/cd_animator-0.46.0-rc.1.zip`
- Copia persistente:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-0.46.0-rc.1-20261219-230819.zip`
  (con `.sha256` verificabile).
- Dimensione: **301526 byte**, 51 file.
- SHA-256:
  `5467cb060dbe3d949a04c005494ec474b1671f8b51ffda8429cad69282ce35a6`
- Il comando `blender --command extension build` produce
  `cd_animator-0.46.0.zip` perché il manifest usa la versione numerica
  `0.46.0`; la copia byte-identica per il collaudo è denominata
  `cd_animator-0.46.0-rc.1.zip`.
- Validazione manifest: `blender --command extension validate --valid-tags=""
  cd_animator` → `Success parsing TOML`.
- Contenuti confrontati byte per byte con i 51 file di `cd_animator/`
  (esclusi `__pycache__`/`.pyc`): tutti identici.
- Il ZIP contiene il manifest con `version = "0.46.0"` e
  `release_tag = "0.46.0-rc.1"`; la versione mostrata da Blender nelle
  preferenze è quindi quella numerica `0.46.0`, mentre l'identità di release
  candidate è data da `release_tag`, nome dello ZIP, changelog e documenti.

## Backup della versione installata 0.45.1

Prima della rimozione della vecchia installazione è stata creata una copia
ripristinabile completa (inclusi metadati, `__pycache__` originali e
`userpref.blend`):

- Directory:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-installed-0.45.1-20261219-230819/`
  - `cd_animator/` — copia esatta della vecchia installazione (86 file);
  - `blender_manifest.toml` — copia del manifest 0.45.1 (SHA-256
    `3f275105042d17380e512e05f7ca8e89968d999075e7b940df30db794335fb55`);
  - `pre-install-userpref.blend` — preferenze Blender 5.3 prima
    dell'operazione;
  - `SHA256SUMS.tsv` e `SHA256SUMS.tsv.sha256` — integrità di tutti i file
    della copia directory (verificata con `sha256sum -c`).
- Archivio:
  `/run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-installed-0.45.1-20261219-230819.tar.gz`
  - SHA-256:
    `e5205e853274f5ed5b95100f0c8ff0ea383440b98ace8ad6cd0684d33c503a36`.
- Ripristino verificato in un profilo temporaneo: estrazione dell'archivio in
  `<profilo>/extensions/user_default/` e riconoscimento di `cd_animator` da
  `blender --command extension list`; l'archivio edizione directory sono stati
  verificati con i manifest SHA-256.
- Il backup M0 originale non è stato modificato.

Procedura di rollback (solo se necessaria, da eseguire esplicitamente in
seguito a decisione dell'operatore):

```bash
blender --command extension remove cd_animator
tar -xzf /run/media/losco_nosciuto/AC5E62CD5E62903E/Programming/Backups/CDAnimator-installed-0.45.1-20261219-230819.tar.gz \
  -C ~/.config/blender/5.3/extensions/user_default
```

In caso di ripristino completo delle preferenze, usare
`pre-install-userpref.blend` solo dopo aver salvato le preferenze correnti;
per il solo add-on è sufficiente la directory `cd_animator/` del backup.

## Installazione nella Blender 5.3 di produzione

La vecchia installazione 0.45.1 è stata rimossa con
`blender --command extension remove cd_animator` e la nuova build è stata
installata con:

```bash
blender --command extension install-file -r user_default -e \
  /tmp/opencode/m6-rc1-build-final/cd_animator-0.46.0-rc.1.zip
```

Verifiche eseguite dopo l'installazione:

- `~/.config/blender/5.3/extensions/user_default/cd_animator/` contiene la
  nuova build; tutti i 51 file sorgente del manifest/ZIP coincidono byte per
  byte con l'installazione;
- `blender_manifest.toml` installato: `version = "0.46.0"`,
  `release_tag = "0.46.0-rc.1"`, SHA-256
  `9a037f4572ba096ebfe29a6e061a72e6024cff939fc69c457831ab1127fe546f`;
- `blender --command extension list` vede `cd_animator [installed]`;
- avvio headless con il profilo utente: estensione caricata e operatori
  `cd_animator.creature_browser`, `cd_animator.inspect_action`,
  `cd_animator.preview_isolated` registrati;
- la vecchia directory 0.45.1 non è più presente, ma è ripristinabile dal
  backup sopra.

## Stato freeze e vincoli

- Implementazione M0–M6 congelata: nessuna correzione funzionale o al debito
  tecnico baseline in questa fase (i 10 fallimenti preesistenti restano
  invariati e separati in `docs/TECH_DEBT_BASELINE.md`).
- Nessuna installazione di una release finale, nessun incremento a una
  versione definitiva `0.46.0`, nessun merge, push, tag o pubblicazione.
- La build `0.46.0-rc.1` è destinata esclusivamente al collaudo manuale
  descritto in `docs/MANUAL_VALIDATION.md`; l'esito del collaudo e
  l'approvazione esplicita restano necessari prima di qualunque release.
