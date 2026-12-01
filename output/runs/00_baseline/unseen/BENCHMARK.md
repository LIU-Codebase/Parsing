# Benchmark: unseen (15 PDF)

Generato da `tools/benchmark.py` il 01/12/2026 (commit 818bf02 più modifiche locali). Docling con le sole regole comuni; PyMuPDF lavora dentro la pipeline (strato di testo, testo recuperato, page check).


## Qualità senza gold (PDF interi, media sui 15)

| Sistema | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti |
|---|---|---|---|---|---|---|
| Docling + regole | 0,993 | 0,957 | 0,002 | 0,141 | 0,777 | 0,017 |

## Qualità per PDF

| PDF | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Blocchi | Titoli | Definizioni | Tabelle | Avvisi | Avvisi su |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| argo_easy_office | 0,996 | 0,877 | 0,000 | 0,049 | 0,000 | 0,000 | 891 | 200 | 41 | 7 | 2 | verbatim_rate clause_sequence_ok |
| axa_protezione_auto | 0,999 | 0,993 | 0,000 | 0,500 | – | 0,034 | 1503 | 233 | 2 | 64 | 2 | verbatim_rate definitions_suspect_share |
| axa_valore_azienda | 0,998 | 0,904 | 0,000 | – | 1,000 | 0,000 | 361 | 51 | 0 | 5 | 1 | verbatim_rate |
| ca_protezione_piccola_impresa | 0,996 | 0,994 | 0,000 | – | 0,974 | 0,016 | 3113 | 697 | 0 | 84 | 2 | verbatim_rate clause_sequence_ok |
| nobis_artigiano_impresa | 0,999 | 0,950 | 0,000 | 0,263 | 0,958 | 0,000 | 2140 | 325 | 38 | 12 | 3 | verbatim_rate clause_sequence_ok definitions_suspect_share |
| piuvera_multirischi_impresa | 0,984 | 0,944 | 0,000 | – | – | 0,028 | 3076 | 579 | 0 | 32 | 2 | text_kept verbatim_rate |
| poste_protezione_piccola_impresa | 0,971 | 0,928 | 0,000 | 0,075 | 0,889 | 0,010 | 640 | 104 | 40 | 4 | 4 | text_kept verbatim_rate clause_sequence_ok definitions_suspect_share |
| poste_welfare_infortuni | 0,998 | 0,992 | 0,006 | 0,000 | 0,667 | 0,009 | 523 | 107 | 24 | 4 | 2 | verbatim_rate clause_sequence_ok |
| quixa_auto | 0,999 | 0,986 | 0,000 | 0,044 | – | 0,139 | 1507 | 230 | 45 | 8 | 1 | verbatim_rate |
| reale_casamia | 0,998 | 0,982 | 0,000 | – | 0,986 | 0,003 | 2026 | 346 | 0 | 16 | 2 | verbatim_rate clause_sequence_ok |
| reale_realmente_in_salute | 0,988 | 0,970 | 0,000 | – | 0,973 | 0,000 | 709 | 134 | 0 | 16 | 3 | text_kept verbatim_rate clause_sequence_ok |
| reale_realmente_protetti | 0,989 | 0,950 | 0,000 | 0,145 | 0,905 | 0,000 | 1654 | 346 | 62 | 16 | 4 | text_kept verbatim_rate clause_sequence_ok definitions_suspect_share |
| sara_professionista | 0,998 | 0,938 | 0,020 | 0,225 | 0,000 | 0,003 | 4298 | 405 | 565 | 31 | 4 | verbatim_rate clause_sequence_ok definitions_suspect_share margin_residue_share |
| unisalute_pmi_bronzo | 0,998 | 0,994 | 0,000 | 0,109 | 1,000 | 0,000 | 898 | 142 | 64 | 10 | 2 | verbatim_rate definitions_suspect_share |
| zurich_professioni_sanitarie | 0,979 | 0,946 | 0,000 | 0,000 | 0,976 | 0,009 | 1387 | 228 | 60 | 7 | 3 | text_kept verbatim_rate clause_sequence_ok |

## Etichette strutturali (somma sui 15 PDF interi)

| Sistema | key_value | example | notice | toc_entry | form_field | formula | legal_emphasis | alias | figli | con section_path |
|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | 35 | 62 | 14 | 1719 | 75 | 2 | 491 | 38 | 22 | 0,941 |

## Costo del parsing (15 PDF, 1168 pagine, RTX 5070 Ti 16 GB)

| Sistema | Secondi per pagina | Memoria GPU (picco) | RAM (picco) |
|---|---|---|---|
| Docling + regole | 0,291 | 1,9 GB | 6,0 GB |

Conversioni e costo da `output/unseen/baseline`. Le regole aggiungono circa 0,01 s per pagina. Il costo è misurato con `tools/parser_cost.py`, un processo per PDF (avvio a freddo incluso).
