# Benchmark: unseen (15 PDF)

Generato da `tools/benchmark.py` il 01/12/2026 (commit 8464983 più modifiche locali). Docling con le sole regole comuni; PyMuPDF lavora dentro la pipeline (strato di testo, testo recuperato, page check).

## Accuratezza sul silver standard (media sui 11 PDF che hanno pagine annotate)

| Sistema | Blocchi F1 | Tipi | Titoli F1 | Definizioni F1 | Termini | Ordine | Testo | Celle tabelle |
|---|---|---|---|---|---|---|---|---|
| Docling + regole | 0,868 | 0,869 | 0,604 | 0,487 | 1,000 | 0,997 | 0,889 | – |

## Per PDF: blocchi F1 / titoli F1 / definizioni F1

| Sistema | argo_easy_office | axa_protezione_auto | axa_valore_azienda | ca_protezione_piccola_impresa | nobis_artigiano_impresa | piuvera_multirischi_impresa | poste_protezione_piccola_impresa | poste_welfare_infortuni | quixa_auto | reale_casamia | reale_realmente_in_salute | reale_realmente_protetti | sara_professionista | unisalute_pmi_bronzo | zurich_professioni_sanitarie |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | – / – / – | 0,825 / 0,909 / 0,000 | – / – / – | 0,698 / 0,733 / – | 0,815 / 0,929 / 0,000 | 0,983 / 0,000 / 0,964 | – / – / – | – / – / – | 0,901 / 0,600 / – | 0,833 / 0,000 / 1,000 | 0,933 / 0,000 / 0,960 | 0,938 / 1,000 / – | 0,688 / 0,625 / 0,000 | 0,944 / 0,889 / – | 0,992 / 0,960 / – |

## Qualità senza gold (PDF interi, media sui 15)

| Sistema | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR |
|---|---|---|---|---|---|---|---|
| Docling + regole | 0,999 | 0,987 | 0,000 | 0,052 | 0,983 | 0,016 | 0,009 |

## Qualità per PDF

| PDF | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR | Blocchi | Titoli | Definizioni | Tabelle | Avvisi | Avvisi su |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| argo_easy_office | 0,999 | 0,994 | 0,000 | 0,000 | – | 0,000 | 0,115 | 884 | 171 | 39 | 7 | 1 | verbatim_rate |
| axa_protezione_auto | 0,999 | 0,995 | 0,000 | – | – | 0,034 | 0,003 | 1412 | 237 | 0 | 53 | 0 | – |
| axa_valore_azienda | 1,000 | 0,991 | 0,000 | – | 0,861 | 0,000 | 0,000 | 362 | 65 | 0 | 5 | 2 | verbatim_rate clause_sequence_ok |
| ca_protezione_piccola_impresa | 0,997 | 0,995 | 0,000 | 0,206 | 0,998 | 0,017 | 0,000 | 3071 | 662 | 34 | 84 | 2 | verbatim_rate definitions_suspect_share |
| nobis_artigiano_impresa | 1,000 | 0,968 | 0,000 | 0,092 | 1,000 | 0,000 | 0,001 | 2110 | 325 | 109 | 12 | 2 | verbatim_rate definitions_suspect_share |
| piuvera_multirischi_impresa | 1,000 | 0,989 | 0,000 | 0,168 | – | 0,008 | 0,000 | 2888 | 372 | 155 | 32 | 2 | verbatim_rate definitions_suspect_share |
| poste_protezione_piccola_impresa | 1,000 | 0,952 | 0,000 | 0,075 | 1,000 | 0,010 | 0,000 | 640 | 104 | 40 | 4 | 2 | verbatim_rate definitions_suspect_share |
| poste_welfare_infortuni | 0,998 | 0,996 | 0,006 | 0,000 | 1,000 | 0,009 | 0,000 | 522 | 107 | 24 | 4 | 0 | – |
| quixa_auto | 0,999 | 0,987 | 0,000 | 0,000 | – | 0,142 | 0,001 | 1501 | 225 | 45 | 8 | 1 | verbatim_rate |
| reale_casamia | 0,998 | 0,997 | 0,000 | 0,000 | 1,000 | 0,003 | 0,004 | 1999 | 334 | 8 | 16 | 0 | – |
| reale_realmente_in_salute | 0,999 | 0,994 | 0,000 | 0,000 | 1,000 | 0,000 | 0,005 | 693 | 122 | 12 | 16 | 1 | verbatim_rate |
| reale_realmente_protetti | 0,999 | 0,998 | 0,000 | 0,000 | 1,000 | 0,000 | 0,004 | 1696 | 367 | 37 | 16 | 0 | – |
| sara_professionista | 1,000 | 0,963 | 0,000 | 0,133 | – | 0,003 | 0,001 | 4213 | 393 | 535 | 31 | 2 | verbatim_rate definitions_suspect_share |
| unisalute_pmi_bronzo | 1,000 | 0,999 | 0,000 | 0,000 | 1,000 | 0,000 | 0,003 | 923 | 145 | 53 | 10 | 0 | – |
| zurich_professioni_sanitarie | 1,000 | 0,993 | 0,000 | 0,000 | 0,976 | 0,009 | 0,001 | 1385 | 229 | 60 | 7 | 2 | verbatim_rate clause_sequence_ok |

## Etichette strutturali sul silver standard (media sui PDF che le contengono)

Nel gold (dopo la revisione umana di 5 pagine): key_value 21 (4 PDF), toc_entry 26 e form_field 129 (Allianz), notice 9, example 4, formula 1, collegamenti definizione → riquadro 9 (Generali). Le voci di elenco e i paragrafi di una voce di glossario fanno parte della definizione.

| Sistema | key_value F1 | Chiavi | toc_entry F1 | form_field F1 | notice F1 | example F1 | formula F1 | Figli (richiamo) |
|---|---|---|---|---|---|---|---|---|
| Docling + regole | – | – | 0,957 | – | 0,000 | – | – | – |

## Etichette strutturali (somma sui 15 PDF interi)

| Sistema | key_value | example | notice | toc_entry | form_field | formula | legal_emphasis | alias | figli | con section_path |
|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | 37 | 62 | 14 | 1717 | 75 | 2 | 491 | 54 | 22 | 0,937 |

## Costo del parsing (15 PDF, 1168 pagine, RTX 5070 Ti 16 GB)

| Sistema | Secondi per pagina | Memoria GPU (picco) | RAM (picco) |
|---|---|---|---|
| Docling + regole | 0,291 | 1,9 GB | 6,0 GB |

Conversioni e costo da `output/unseen/baseline`. Le regole aggiungono circa 0,01 s per pagina. Il costo è misurato con `tools/parser_cost.py`, un processo per PDF (avvio a freddo incluso).
