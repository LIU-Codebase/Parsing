# Benchmark: unseen (15 PDF)

Generato da `tools/benchmark.py` il 09/12/2026 (commit 744e840 più modifiche locali). Docling con le sole regole comuni; PyMuPDF lavora dentro la pipeline (strato di testo, testo recuperato, page check).

## Accuratezza sul silver standard (media sui 11 PDF che hanno pagine annotate)

| Sistema | Blocchi F1 | Tipi | Titoli F1 | Definizioni F1 | Termini | Ordine | Testo | Celle tabelle |
|---|---|---|---|---|---|---|---|---|
| Docling + regole | 0,897 | 0,883 | 0,639 | 0,981 | 1,000 | 0,999 | 0,930 | – |

## Per PDF: blocchi F1 / titoli F1 / definizioni F1

| Sistema | argo_easy_office | axa_protezione_auto | axa_valore_azienda | ca_protezione_piccola_impresa | nobis_artigiano_impresa | piuvera_multirischi_impresa | poste_protezione_piccola_impresa | poste_welfare_infortuni | quixa_auto | reale_casamia | reale_realmente_in_salute | reale_realmente_protetti | sara_professionista | unisalute_pmi_bronzo | zurich_professioni_sanitarie |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | – / – / – | 1,000 / 0,909 / 1,000 | – / – / – | 0,698 / 0,733 / – | 0,881 / 0,966 / – | 0,983 / 0,000 / 0,964 | – / – / – | – / – / – | 0,890 / 0,615 / – | 0,833 / 0,000 / 1,000 | 0,933 / 0,000 / 0,960 | 0,957 / 1,000 / – | 0,756 / 1,000 / – | 0,966 / 0,889 / – | 0,975 / 0,917 / – |

## Qualità senza gold (PDF interi, media sui 15)

| Sistema | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR | Titoli dell'indice trovati |
|---|---|---|---|---|---|---|---|---|
| Docling + regole | 0,999 | 0,988 | 0,000 | 0,021 | 0,917 | 0,015 | 0,008 | 0,769 |

## Qualità per PDF

| PDF | Testo conservato | Verbatim | Margini residui | Definizioni sospette | Numerazione | Titoli incerti | Solo OCR | Titoli dell'indice trovati | Blocchi | Titoli | Definizioni | Tabelle | Avvisi | Avvisi su | Stato |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| argo_easy_office | 0,999 | 0,994 | 0,000 | 0,000 | – | 0,000 | 0,115 | – | 883 | 172 | 39 | 7 | 1 | verbatim_rate | uncertain |
| axa_protezione_auto | 0,998 | 0,996 | 0,000 | 0,000 | – | 0,035 | 0,000 | 0,893 | 1480 | 231 | 78 | 49 | 0 | – | safe |
| axa_valore_azienda | 1,000 | 0,992 | 0,000 | 0,000 | 0,861 | 0,000 | 0,000 | 0,667 | 377 | 65 | 17 | 3 | 2 | verbatim_rate clause_sequence_ok | uncertain |
| ca_protezione_piccola_impresa | 0,997 | 0,995 | 0,000 | 0,151 | 0,998 | 0,017 | 0,000 | 0,871 | 3068 | 665 | 33 | 84 | 1 | definitions_suspect_share | uncertain |
| nobis_artigiano_impresa | 1,000 | 0,969 | 0,000 | 0,000 | 1,000 | 0,000 | 0,001 | 0,625 | 2157 | 347 | 67 | 13 | 1 | verbatim_rate | uncertain |
| piuvera_multirischi_impresa | 1,000 | 0,989 | 0,000 | 0,164 | – | 0,008 | 0,000 | 0,886 | 2875 | 364 | 165 | 32 | 2 | verbatim_rate definitions_suspect_share | uncertain |
| poste_protezione_piccola_impresa | 1,000 | 0,956 | 0,000 | 0,000 | 1,000 | 0,009 | 0,000 | – | 637 | 113 | 35 | 4 | 1 | verbatim_rate | uncertain |
| poste_welfare_infortuni | 0,998 | 1,000 | 0,006 | 0,000 | 1,000 | 0,009 | 0,000 | 0,961 | 517 | 106 | 24 | 4 | 0 | – | safe |
| quixa_auto | 0,999 | 0,987 | 0,000 | 0,000 | – | 0,135 | 0,001 | 0,929 | 1504 | 238 | 45 | 8 | 1 | verbatim_rate | uncertain |
| reale_casamia | 0,998 | 1,000 | 0,000 | 0,000 | 1,000 | 0,003 | 0,000 | – | 1983 | 334 | 8 | 16 | 0 | – | safe |
| reale_realmente_in_salute | 0,999 | 0,997 | 0,000 | 0,000 | 1,000 | 0,000 | 0,000 | 0,577 | 686 | 123 | 12 | 16 | 0 | – | safe |
| reale_realmente_protetti | 0,999 | 0,999 | 0,000 | 0,000 | 1,000 | 0,000 | 0,003 | 0,451 | 1641 | 331 | 74 | 16 | 0 | – | safe |
| sara_professionista | 1,000 | 0,961 | 0,000 | 0,000 | 0,250 | 0,002 | 0,001 | 0,625 | 4394 | 688 | 186 | 31 | 2 | verbatim_rate clause_sequence_ok | uncertain |
| unisalute_pmi_bronzo | 1,000 | 0,999 | 0,000 | 0,000 | 1,000 | 0,000 | 0,000 | 0,972 | 915 | 149 | 53 | 10 | 0 | – | safe |
| zurich_professioni_sanitarie | 1,000 | 0,993 | 0,000 | 0,000 | 0,976 | 0,009 | 0,000 | – | 1371 | 232 | 60 | 7 | 2 | verbatim_rate clause_sequence_ok | safe |

## Etichette strutturali sul silver standard (media sui PDF che le contengono)

Nel gold (dopo la revisione umana di 5 pagine): key_value 21 (4 PDF), toc_entry 26 e form_field 129 (Allianz), notice 9, example 4, formula 1, collegamenti definizione → riquadro 9 (Generali). Le voci di elenco e i paragrafi di una voce di glossario fanno parte della definizione.

| Sistema | key_value F1 | Chiavi | toc_entry F1 | form_field F1 | notice F1 | example F1 | formula F1 | Figli (richiamo) |
|---|---|---|---|---|---|---|---|---|
| Docling + regole | – | – | 0,957 | – | 0,000 | – | – | – |

## Etichette strutturali (somma sui 15 PDF interi)

| Sistema | key_value | example | notice | toc_entry | form_field | formula | legal_emphasis | alias | figli | con section_path |
|---|---|---|---|---|---|---|---|---|---|---|
| Docling + regole | 41 | 62 | 14 | 1717 | 75 | 2 | 471 | 25 | 18 | 0,957 |