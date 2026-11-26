# Benchmark dei parser

Generato da `tools/benchmark.py` il 26/11/2026 (commit ebe44ad più modifiche locali). Tutti i sistemi usano le stesse regole e gli stessi file carrier; cambia solo il parser.

## Accuratezza sul silver standard (media sui 5 PDF, 40 pagine)

| Sistema | Blocchi F1 | Tipi | Titoli F1 | Definizioni F1 | Termini | Ordine | Testo | Celle tabelle |
|---|---|---|---|---|---|---|---|---|
| PyMuPDF + regole | 0,624 | 0,592 | 0,575 | 0,765 | 0,970 | 0,999 | 0,924 | 0,333 |
| Docling + regole | 0,877 | 0,928 | 0,824 | 0,966 | 0,979 | 0,976 | 0,932 | 0,644 |

## Per PDF: blocchi F1 / titoli F1 / definizioni F1

| Sistema | allianz_periodical4life | generali_immagina_adesso | italiana_risparmio | zurich_impresa | zurich_salute |
|---|---|---|---|---|---|
| PyMuPDF + regole | 0,485 / 0,392 / 0,000 | 0,429 / 0,447 / 1,000 | 0,507 / 0,609 / 0,933 | 0,889 / 0,667 / 0,970 | 0,811 / 0,762 / 0,921 |
| Docling + regole | 0,801 / 0,727 / 0,976 | 0,892 / 0,820 / 1,000 | 0,842 / 0,839 / 0,966 | 0,961 / 0,857 / 0,970 | 0,889 / 0,879 / 0,921 |

## Qualità senza gold (PDF interi, media sui 5)

| Sistema | Testo conservato | Verbatim | Margini residui | Definizioni sospette |
|---|---|---|---|---|
| PyMuPDF + regole | 0,999 | 0,998 | 0,002 | 0,004 |
| Docling + regole | 0,992 | 0,981 | 0,001 | 0,190 |

## Etichette strutturali sul silver standard (media sui PDF che le contengono)

Nel gold (dopo la revisione umana di 5 pagine): key_value 21 (4 PDF), toc_entry 26 e form_field 129 (Allianz), notice 9, example 4, formula 1, collegamenti definizione → riquadro 9 (Generali). Le voci di elenco e i paragrafi di una voce di glossario fanno parte della definizione.

| Sistema | key_value F1 | Chiavi | toc_entry F1 | form_field F1 | notice F1 | example F1 | formula F1 | Figli (richiamo) |
|---|---|---|---|---|---|---|---|---|
| PyMuPDF + regole | 0,333 | 0,750 | 0,585 | 0,106 | 0,356 | 1,000 | 1,000 | 0,667 |
| Docling + regole | 0,589 | 0,889 | 0,929 | 0,673 | 0,600 | 1,000 | 1,000 | 0,667 |

## Etichette strutturali (somma sui 5 PDF interi)

| Sistema | key_value | example | notice | toc_entry | form_field | formula | legal_emphasis | alias | figli | con section_path |
|---|---|---|---|---|---|---|---|---|---|---|
| PyMuPDF + regole | 29 | 26 | 18 | 151 | 41 | 2 | 321 | 32 | 20 | 0,909 |
| Docling + regole | 110 | 29 | 23 | 484 | 79 | 2 | 228 | 32 | 208 | 0,955 |

## Costo del parsing (5 PDF, 560 pagine, RTX 5070 Ti 16 GB)

| Sistema | Secondi per pagina | Memoria GPU (picco) | RAM (picco) |
|---|---|---|---|
| PyMuPDF + regole | 0,141 | 0,0 GB | 0,6 GB |
| Docling + regole | 0,285 | 1,8 GB | 6,2 GB |

Le regole aggiungono circa 0,01 s per pagina. Il costo è misurato con `tools/parser_cost.py`, un processo per PDF (avvio a freddo incluso). Dettagli per PDF in `results.csv`.
