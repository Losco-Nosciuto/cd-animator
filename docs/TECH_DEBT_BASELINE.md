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

Stato M4: **debito tecnico aperto e separato**, nessuna modifica di scope per
questi fallimenti.
