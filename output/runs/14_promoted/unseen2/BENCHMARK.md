# Benchmark: unseen2 (8 PDF)

Generato da `tools/benchmark.py` il 03/12/2026 (commit 744e840 più modifiche locali). Docling con le sole regole comuni; PyMuPDF lavora dentro la pipeline (strato di testo, testo recuperato, page check).

## Accuratezza sul silver standard (media sui 1 PDF che hanno pagine annotate)

| Sistema | Blocchi F1 | Tipi | Titoli F1 | Definizioni F1 | Termini | Ordine | Testo | Celle tabelle |
|---|---|---|---|---|---|---|---|---|
| Docling + regole | 0,893 | 0,860 | 0,875 | 0,000 | – | 1,000 | 0,988 | – |

## Per PDF: blocchi F1 / titoli F1 / definizioni F1

| Sistema | groupama_protezione_fabbricati | helvetia_hidrive_box | helvetia_infortuni_cumulativa | itas_active | itas_impresa_difesa | linear_auto | verti_multisettore | vittoria_touring_assistenza |
|---|---|---|---|---|---|---|---|---|
| Docling + regole | – / – / – | – / – / – | – / – / – | – / – / – | – / – / – | – / – / – | 0,893 / 0,875 / 0,000 | – / – / – |

## Qualità senza gold (PDF interi, media sui 8)

| Sistema | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR |
|---|---|---|---|---|---|---|---|
| Docling + regole | 0,999 | 0,994 | 0,001 | 0,080 | 0,891 | 0,010 | 0,001 |

## Qualità per PDF

| PDF | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR | Blocchi | Titoli | Definizioni | Tabelle | Avvisi | Avvisi su | Stato |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| groupama_protezione_fabbricati | 0,999 | 0,994 | 0,000 | 0,061 | – | 0,019 | 0,002 | 1302 | 323 | 49 | 14 | 2 | verbatim_rate definitions_suspect_share | uncertain |
| helvetia_hidrive_box | 1,000 | 0,990 | 0,000 | 0,000 | – | 0,004 | 0,000 | 1453 | 275 | 68 | 31 | 1 | verbatim_rate | safe |
| helvetia_infortuni_cumulativa | 1,000 | 0,997 | 0,000 | 0,045 | – | 0,000 | 0,000 | 276 | 65 | 22 | 0 | 0 | – | uncertain |
| itas_active | 0,998 | 1,000 | 0,000 | 0,000 | – | 0,000 | 0,000 | 458 | 98 | 28 | 7 | 0 | – | safe |
| itas_impresa_difesa | 0,999 | 0,986 | 0,000 | 0,075 | 0,875 | 0,004 | 0,000 | 1696 | 279 | 67 | 12 | 3 | verbatim_rate clause_sequence_ok definitions_suspect_share | uncertain |
| linear_auto | 0,998 | 0,999 | 0,004 | 0,158 | 0,912 | 0,010 | 0,000 | 2366 | 508 | 101 | 40 | 2 | clause_sequence_ok definitions_suspect_share | uncertain |
| verti_multisettore | 0,998 | 0,991 | 0,000 | 0,297 | 0,778 | 0,043 | 0,001 | 985 | 188 | 37 | 11 | 3 | verbatim_rate clause_sequence_ok definitions_suspect_share | uncertain |
| vittoria_touring_assistenza | 1,000 | 1,000 | 0,000 | 0,000 | 1,000 | 0,000 | 0,005 | 434 | 57 | 19 | 3 | 0 | – | safe |

## Etichette strutturali sul silver standard (media sui PDF che le contengono)

Nel gold (dopo la revisione umana di 5 pagine): key_value 21 (4 PDF), toc_entry 26 e form_field 129 (Allianz), notice 9, example 4, formula 1, collegamenti definizione → riquadro 9 (Generali). Le voci di elenco e i paragrafi di una voce di glossario fanno parte della definizione.

| Sistema | key_value F1 | Chiavi | toc_entry F1 | form_field F1 | notice F1 | example F1 | formula F1 | Figli (richiamo) |
|---|---|---|---|---|---|---|---|---|
| Docling + regole | 0,000 | – | – | – | – | – | – | – |

## Etichette strutturali (somma sui 8 PDF interi)

| Sistema | key_value | example | notice | toc_entry | form_field | formula | legal_emphasis | alias | figli | con section_path |
|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | 32 | 4 | 12 | 516 | 0 | 0 | 228 | 7 | 68 | 0,928 |