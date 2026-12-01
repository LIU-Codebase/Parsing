# Benchmark: unseen (15 PDF)

Generato da `tools/benchmark.py` il 01/12/2026 (commit 2f3d2ee più modifiche locali). Docling con le sole regole comuni; PyMuPDF lavora dentro la pipeline (strato di testo, testo recuperato, page check).


## Qualità senza gold (PDF interi, media sui 15)

| Sistema | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR |
|---|---|---|---|---|---|---|---|
| Docling + regole | 0,998 | 0,987 | 0,000 | 0,048 | 0,976 | 0,017 | 0,009 |

## Qualità per PDF

| PDF | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR | Blocchi | Titoli | Definizioni | Tabelle | Avvisi | Avvisi su |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| argo_easy_office | 0,998 | 0,994 | 0,000 | 0,049 | – | 0,000 | 0,114 | 891 | 172 | 41 | 7 | 1 | verbatim_rate |
| axa_protezione_auto | 0,998 | 0,996 | 0,000 | 0,000 | – | 0,034 | 0,003 | 1503 | 234 | 1 | 64 | 0 | – |
| axa_valore_azienda | 0,998 | 0,991 | 0,000 | – | 1,000 | 0,000 | 0,000 | 361 | 51 | 0 | 5 | 1 | verbatim_rate |
| ca_protezione_piccola_impresa | 0,997 | 0,995 | 0,000 | 0,176 | 0,998 | 0,017 | 0,000 | 3071 | 662 | 34 | 84 | 2 | verbatim_rate definitions_suspect_share |
| nobis_artigiano_impresa | 0,999 | 0,968 | 0,000 | 0,092 | 0,942 | 0,000 | 0,001 | 2110 | 325 | 109 | 12 | 3 | verbatim_rate clause_sequence_ok definitions_suspect_share |
| piuvera_multirischi_impresa | 0,999 | 0,988 | 0,000 | 0,173 | – | 0,037 | 0,000 | 2898 | 427 | 156 | 32 | 2 | verbatim_rate definitions_suspect_share |
| poste_protezione_piccola_impresa | 0,998 | 0,949 | 0,000 | 0,075 | 1,000 | 0,010 | 0,000 | 640 | 104 | 40 | 4 | 2 | verbatim_rate definitions_suspect_share |
| poste_welfare_infortuni | 0,998 | 0,996 | 0,000 | 0,000 | 0,889 | 0,009 | 0,000 | 517 | 107 | 24 | 4 | 1 | clause_sequence_ok |
| quixa_auto | 0,999 | 0,987 | 0,000 | 0,000 | – | 0,139 | 0,001 | 1506 | 230 | 45 | 8 | 1 | verbatim_rate |
| reale_casamia | 0,998 | 0,997 | 0,000 | 0,000 | 0,989 | 0,000 | 0,004 | 1999 | 338 | 8 | 16 | 1 | clause_sequence_ok |
| reale_realmente_in_salute | 0,999 | 0,994 | 0,000 | 0,000 | 1,000 | 0,000 | 0,005 | 693 | 122 | 12 | 16 | 1 | verbatim_rate |
| reale_realmente_protetti | 0,999 | 0,997 | 0,000 | 0,000 | 1,000 | 0,000 | 0,004 | 1696 | 368 | 37 | 16 | 0 | – |
| sara_professionista | 0,998 | 0,961 | 0,000 | 0,015 | – | 0,002 | 0,001 | 4393 | 666 | 206 | 31 | 1 | verbatim_rate |
| unisalute_pmi_bronzo | 0,998 | 0,999 | 0,000 | 0,095 | 0,965 | 0,000 | 0,004 | 898 | 148 | 63 | 10 | 2 | clause_sequence_ok definitions_suspect_share |
| zurich_professioni_sanitarie | 0,998 | 0,989 | 0,000 | 0,000 | 0,976 | 0,009 | 0,002 | 1383 | 228 | 60 | 7 | 2 | verbatim_rate clause_sequence_ok |

## Etichette strutturali (somma sui 15 PDF interi)

| Sistema | key_value | example | notice | toc_entry | form_field | formula | legal_emphasis | alias | figli | con section_path |
|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | 39 | 62 | 14 | 1717 | 75 | 2 | 480 | 24 | 18 | 0,948 |

## Costo del parsing (15 PDF, 1168 pagine, RTX 5070 Ti 16 GB)

| Sistema | Secondi per pagina | Memoria GPU (picco) | RAM (picco) |
|---|---|---|---|
| Docling + regole | 0,291 | 1,9 GB | 6,0 GB |

Conversioni e costo da `output/unseen/baseline`. Le regole aggiungono circa 0,01 s per pagina. Il costo è misurato con `tools/parser_cost.py`, un processo per PDF (avvio a freddo incluso).
