# Benchmark: unseen2 (8 PDF)

Generato da `tools/benchmark.py` il 01/12/2026 (commit 2f3d2ee più modifiche locali). Docling con le sole regole comuni; PyMuPDF lavora dentro la pipeline (strato di testo, testo recuperato, page check).


## Qualità senza gold (PDF interi, media sui 8)

| Sistema | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR |
|---|---|---|---|---|---|---|---|
| Docling + regole | 0,997 | 0,971 | 0,000 | 0,085 | 0,895 | 0,040 | 0,003 |

## Qualità per PDF

| PDF | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR | Blocchi | Titoli | Definizioni | Tabelle | Avvisi | Avvisi su |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| groupama_protezione_fabbricati | 0,998 | 0,971 | 0,000 | 0,061 | – | 0,018 | 0,002 | 1310 | 333 | 49 | 14 | 2 | verbatim_rate definitions_suspect_share |
| helvetia_hidrive_box | 0,999 | 0,960 | 0,000 | 0,000 | – | 0,004 | 0,005 | 1459 | 275 | 68 | 31 | 1 | verbatim_rate |
| helvetia_infortuni_cumulativa | 1,000 | 0,996 | 0,000 | – | – | 0,000 | 0,000 | 276 | 66 | 0 | 0 | 0 | – |
| itas_active | 0,997 | 0,974 | 0,000 | 0,000 | – | 0,000 | 0,009 | 463 | 98 | 28 | 7 | 1 | verbatim_rate |
| itas_impresa_difesa | 0,988 | 0,951 | 0,000 | 0,075 | 0,875 | 0,004 | 0,003 | 1701 | 279 | 67 | 12 | 4 | text_kept verbatim_rate clause_sequence_ok definitions_suspect_share |
| linear_auto | 0,997 | 0,947 | 0,003 | 0,145 | 0,912 | 0,011 | 0,001 | 2283 | 464 | 172 | 39 | 3 | verbatim_rate clause_sequence_ok definitions_suspect_share |
| verti_multisettore | 0,997 | 0,981 | 0,000 | 0,317 | 0,793 | 0,048 | 0,003 | 987 | 188 | 60 | 11 | 3 | verbatim_rate clause_sequence_ok definitions_suspect_share |
| vittoria_touring_assistenza | 0,998 | 0,988 | 0,000 | 0,000 | 1,000 | 0,240 | 0,005 | 430 | 75 | 20 | 3 | 1 | verbatim_rate |

## Etichette strutturali (somma sui 8 PDF interi)

| Sistema | key_value | example | notice | toc_entry | form_field | formula | legal_emphasis | alias | figli | con section_path |
|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | 25 | 4 | 12 | 517 | 0 | 0 | 227 | 8 | 56 | 0,913 |