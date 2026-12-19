# Debito tecnico baseline 0.45.1

Registro separato dei fallimenti preesistenti rilevati in M1 con Blender 5.3.0
e il gioco/ambiente corrente. Questo documento non fa parte dello scope
funzionale di M4 e non autorizza correzioni arbitrarie: i test restano
registrati come debito tecnico finché una milestone dedicata non li affronterà
con evidenze e autorizzazione.

Riferimento dettagliato: [M1_BASELINE.md](M1_BASELINE.md).

| Test | Stato | Causa baseline registrata |
|---|---|---|
| `check_import` | FAIL | LOD del gioco corrente con bit header `0x400`; `paa_codec.read_track_data` fallisce sul lead/LOD |
| `check_export` | FAIL | stesso LOD `0x400` nella decodifica dei companion |
| `check_new_clip` | FAIL | stesso LOD `0x400` sul template LOD |
| `check_packs` | FAIL | stesso LOD `0x400` nella verifica dei companion |
| `check_new_name` | FAIL | stesso LOD `0x400` durante l'invio/decodifica template |
| `check_retarget` | FAIL | stesso LOD `0x400` in export |
| `check_send` | FAIL | stesso LOD `0x400` sul secondo invio |
| `check_skeletons` | FAIL | stesso LOD `0x400` nella verifica layout LOD |
| `check_gear` | FAIL | 3 controlli di tabella: test upstream usa `idx.table`+`record_name` sul body, mentre i dati correnti hanno layout named-header; `iteminfo` 7073 contro 7064 attesi dal test |
| `check_mocap` | FAIL | fixture esterna `out/mocap/90_32.bvh` assente; primi 3 controlli passano |

I 15 test baseline verdi restano il riferimento di non-regressione:
`validate_creature_browser`, `check_bake`, `check_build_list`, `check_chains`,
`check_character`, `check_cloth`, `check_face`, `check_ik`, `check_mesh`,
`check_props`, `check_seen`, `check_sway`, `check_tags`, `check_textures`,
`check_voice`.

Stato M4–M5: **debito tecnico aperto e separato**, nessuna modifica di scope
per questi fallimenti.

## Valutazione M6 per una release

I dieci fallimenti restano invariati nella suite M6 (**26 PASS / 10 FAIL** su
36 esecuzioni: 24 PASS / 10 FAIL erano i 34 test M1–M5, più i due nuovi test
M6). La valutazione seguente è separata e non autorizza correzioni in M6:

| Test / causa | Impatto reale | Bloccante per release? |
|---|---|---|
| `check_import`, `check_export`, `check_new_clip`, `check_packs`, `check_new_name`, `check_retarget`, `check_send`, `check_skeletons` — flag LOD header `0x400` | Il parser 0.45.1 decodifica male i clip LOD del gioco corrente; falliscono i percorsi che importano/decodificano LOD o li rigenerano (export companion, nuovo clip da template con LOD, invio/confronto LOD, retarget con export). | **Sì per una release che dichiari compatibilità completa con LOD/export/invio sul gioco corrente.** No per il solo sottoinsieme full-clip Browser/preview/metadati/Inspector/M5, che è validato dai test verdi; il limite va dichiarato nelle note di release. |
| `check_gear` — aspettative test su layout named-header e conteggio `iteminfo` 7073 vs 7064 | I controlli funzionali del gear passano (`check_character`, `check_props`, utilizzo reale del gear); falliscono solo 3 asserzioni di tabella obsolete rispetto al formato/dati correnti. | **No per la funzionalità**; **sì per una release con suite di test dichiarata completamente verde**: va aggiornato il test o motivata l'eccezione. |
| `check_mocap` — fixture esterna `out/mocap/90_32.bvh` assente | I primi 3 controlli passano; la parte di copia/retarget del test non viene esercitata per assenza del file pubblico CMU, non per un errore di codice. | **No per il core**; **sì per dichiarare verificato il flusso mocap** finché la fixture non viene fornita e il test eseguito. |

Raccomandazione M6: prima di una release pubblica del fork, trattare gli 8
fallimenti LOD come blocco se il perimetro include export/LOD/invio; aggiornare
`check_gear` e fornire la fixture `check_mocap` per ottenere una suite verde
senza debito tecnico. Nessuno di questi fallimenti è stato corretto o
ampliato in M6.
