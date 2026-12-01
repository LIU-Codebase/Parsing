# Benchmark: unseen (15 PDF)

Generato da `tools/benchmark.py` il 01/12/2026 (commit 8464983 più modifiche locali). Docling con le sole regole comuni; PyMuPDF lavora dentro la pipeline (strato di testo, testo recuperato, page check).

## Accuratezza sul silver standard (media sui 11 PDF che hanno pagine annotate)

| Sistema | Blocchi F1 | Tipi | Titoli F1 | Definizioni F1 | Termini | Ordine | Testo | Celle tabelle |
|---|---|---|---|---|---|---|---|---|
| Docling + regole | 0,713 | 0,636 | 0,551 | 0,000 | – | 0,997 | 0,866 | – |

## Per PDF: blocchi F1 / titoli F1 / definizioni F1

| Sistema | argo_easy_office | axa_protezione_auto | axa_valore_azienda | ca_protezione_piccola_impresa | nobis_artigiano_impresa | piuvera_multirischi_impresa | poste_protezione_piccola_impresa | poste_welfare_infortuni | quixa_auto | reale_casamia | reale_realmente_in_salute | reale_realmente_protetti | sara_professionista | unisalute_pmi_bronzo | zurich_professioni_sanitarie |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | – / – / – | 0,769 / 0,800 / 0,000 | – / – / – | 0,698 / 0,733 / – | 0,815 / 0,929 / 0,000 | 0,614 / 0,000 / 0,000 | – / – / – | – / – / – | 0,885 / 0,500 / – | 0,359 / 0,000 / 0,000 | 0,667 / 0,000 / 0,000 | 0,548 / 0,615 / 0,000 | 0,688 / 0,625 / 0,000 | 0,828 / 0,941 / 0,000 | 0,975 / 0,917 / – |

## Qualità senza gold (PDF interi, media sui 15)

| Sistema | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR |
|---|---|---|---|---|---|---|---|
| Docling + regole | 0,993 | 0,967 | 0,002 | 0,132 | 0,830 | 0,017 | 0,010 |

## Qualità per PDF

| PDF | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR | Blocchi | Titoli | Definizioni | Tabelle | Avvisi | Avvisi su |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| argo_easy_office | 0,996 | 0,994 | 0,000 | 0,049 | 0,000 | 0,000 | 0,114 | 891 | 200 | 41 | 7 | 2 | verbatim_rate clause_sequence_ok |
| axa_protezione_auto | 0,999 | 0,996 | 0,000 | 0,500 | – | 0,034 | 0,003 | 1503 | 233 | 2 | 64 | 1 | definitions_suspect_share |
| axa_valore_azienda | 0,998 | 0,904 | 0,000 | – | 1,000 | 0,000 | 0,000 | 361 | 51 | 0 | 5 | 1 | verbatim_rate |
| ca_protezione_piccola_impresa | 0,996 | 0,995 | 0,000 | – | 0,998 | 0,016 | 0,000 | 3113 | 697 | 0 | 84 | 0 | – |
| nobis_artigiano_impresa | 0,999 | 0,954 | 0,000 | 0,263 | 1,000 | 0,000 | 0,003 | 2140 | 325 | 38 | 12 | 2 | verbatim_rate definitions_suspect_share |
| piuvera_multirischi_impresa | 0,984 | 0,945 | 0,000 | – | – | 0,028 | 0,001 | 3076 | 579 | 0 | 32 | 2 | text_kept verbatim_rate |
| poste_protezione_piccola_impresa | 0,971 | 0,928 | 0,000 | 0,075 | 1,000 | 0,010 | 0,000 | 640 | 104 | 40 | 4 | 3 | text_kept verbatim_rate definitions_suspect_share |
| poste_welfare_infortuni | 0,998 | 0,992 | 0,006 | 0,000 | 1,000 | 0,009 | 0,000 | 523 | 107 | 24 | 4 | 1 | verbatim_rate |
| quixa_auto | 0,999 | 0,987 | 0,000 | 0,000 | – | 0,139 | 0,001 | 1507 | 230 | 45 | 8 | 1 | verbatim_rate |
| reale_casamia | 0,998 | 0,986 | 0,000 | – | 0,986 | 0,003 | 0,004 | 2026 | 346 | 0 | 16 | 2 | verbatim_rate clause_sequence_ok |
| reale_realmente_in_salute | 0,988 | 0,975 | 0,000 | – | 1,000 | 0,000 | 0,005 | 709 | 134 | 0 | 16 | 2 | text_kept verbatim_rate |
| reale_realmente_protetti | 0,989 | 0,958 | 0,000 | 0,145 | 1,000 | 0,000 | 0,004 | 1654 | 346 | 62 | 16 | 3 | text_kept verbatim_rate definitions_suspect_share |
| sara_professionista | 0,998 | 0,949 | 0,020 | 0,180 | 0,000 | 0,003 | 0,004 | 4298 | 405 | 565 | 31 | 4 | verbatim_rate clause_sequence_ok definitions_suspect_share margin_residue_share |
| unisalute_pmi_bronzo | 0,998 | 0,999 | 0,000 | 0,109 | 1,000 | 0,000 | 0,005 | 898 | 142 | 64 | 10 | 1 | definitions_suspect_share |
| zurich_professioni_sanitarie | 0,979 | 0,947 | 0,000 | 0,000 | 0,976 | 0,009 | 0,002 | 1387 | 228 | 60 | 7 | 3 | text_kept verbatim_rate clause_sequence_ok |

## Etichette strutturali sul silver standard (media sui PDF che le contengono)

Nel gold (dopo la revisione umana di 5 pagine): key_value 21 (4 PDF), toc_entry 26 e form_field 129 (Allianz), notice 9, example 4, formula 1, collegamenti definizione → riquadro 9 (Generali). Le voci di elenco e i paragrafi di una voce di glossario fanno parte della definizione.

| Sistema | key_value F1 | Chiavi | toc_entry F1 | form_field F1 | notice F1 | example F1 | formula F1 | Figli (richiamo) |
|---|---|---|---|---|---|---|---|---|
| Docling + regole | – | – | 0,957 | – | 0,000 | – | – | – |

## Etichette strutturali (somma sui 15 PDF interi)

| Sistema | key_value | example | notice | toc_entry | form_field | formula | legal_emphasis | alias | figli | con section_path |
|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | 35 | 62 | 14 | 1719 | 75 | 2 | 491 | 38 | 22 | 0,941 |