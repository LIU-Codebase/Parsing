# Benchmark: unseen2 (8 PDF)

Generato da `tools/benchmark.py` il 01/12/2026 (commit 2f3d2ee più modifiche locali). Docling con le sole regole comuni; PyMuPDF lavora dentro la pipeline (strato di testo, testo recuperato, page check).


## Qualità senza gold (PDF interi, media sui 8)

| Sistema | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR |
|---|---|---|---|---|---|---|---|
| Docling + regole | 0,999 | 0,992 | 0,000 | 0,088 | 0,891 | 0,007 | 0,003 |

## Qualità per PDF

| PDF | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR | Blocchi | Titoli | Definizioni | Tabelle | Avvisi | Avvisi su |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| groupama_protezione_fabbricati | 0,999 | 0,993 | 0,000 | 0,061 | – | 0,019 | 0,002 | 1306 | 323 | 49 | 14 | 2 | verbatim_rate definitions_suspect_share |
| helvetia_hidrive_box | 1,000 | 0,990 | 0,000 | 0,000 | – | 0,004 | 0,001 | 1454 | 275 | 68 | 31 | 1 | verbatim_rate |
| helvetia_infortuni_cumulativa | 1,000 | 0,997 | 0,000 | 0,045 | – | 0,000 | 0,000 | 276 | 65 | 22 | 0 | 0 | – |
| itas_active | 0,998 | 1,000 | 0,000 | 0,000 | – | 0,000 | 0,009 | 463 | 98 | 28 | 7 | 0 | – |
| itas_impresa_difesa | 0,999 | 0,985 | 0,000 | 0,075 | 0,875 | 0,004 | 0,003 | 1701 | 279 | 67 | 12 | 3 | verbatim_rate clause_sequence_ok definitions_suspect_share |
| linear_auto | 0,999 | 0,977 | 0,001 | 0,205 | 0,912 | 0,011 | 0,001 | 2274 | 465 | 166 | 39 | 3 | verbatim_rate clause_sequence_ok definitions_suspect_share |
| verti_multisettore | 0,998 | 0,990 | 0,000 | 0,318 | 0,778 | 0,021 | 0,003 | 981 | 193 | 22 | 12 | 3 | verbatim_rate clause_sequence_ok definitions_suspect_share |
| vittoria_touring_assistenza | 1,000 | 1,000 | 0,000 | 0,000 | 1,000 | 0,000 | 0,005 | 434 | 57 | 19 | 3 | 0 | – |

## Etichette strutturali (somma sui 8 PDF interi)

| Sistema | key_value | example | notice | toc_entry | form_field | formula | legal_emphasis | alias | figli | con section_path |
|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | 29 | 4 | 14 | 516 | 0 | 0 | 225 | 8 | 85 | 0,917 |

## Costo del parsing (8 PDF, 400 pagine, RTX 5070 Ti 16 GB)

| Sistema | Secondi per pagina | Memoria GPU (picco) | RAM (picco) |
|---|---|---|---|
| Docling + regole | 0,495 | 1,9 GB | 5,4 GB |

Conversioni e costo da `output/runs/05_text_bbox/unseen2`. Le regole aggiungono circa 0,01 s per pagina. Il costo è misurato con `tools/parser_cost.py`, un processo per PDF (avvio a freddo incluso).
