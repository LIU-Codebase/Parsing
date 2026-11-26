# Benchmark dei parser

Generato da `tools/benchmark.py` il 26/11/2026 (commit e963932 più modifiche locali). Tutti i sistemi usano le stesse regole e gli stessi file carrier; cambia solo il parser.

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
| PyMuPDF + regole | 0,145 | 0,0 GB | 0,6 GB |
| Docling + regole | 0,263 | 1,8 GB | 6,2 GB |

Le regole aggiungono circa 0,01 s per pagina. Il costo è misurato con `tools/parser_cost.py`, un processo per PDF (avvio a freddo incluso). Dettagli per PDF in `results.csv`.

## Come leggere le tabelle

- **Silver standard**: 40 pagine (8 per PDF) annotate da Claude e da verificare a campione (`silver/CONVENZIONI.md`, al tag `wp2`).
  Le differenze sotto 0,02 non sono significative.
- **Blocchi F1**: blocchi abbinati al gold per testo simile (soglia 80); dipende dalla segmentazione in paragrafi.
  **Tipi**: tipo corretto sui blocchi abbinati. **Titoli F1**, **Definizioni F1**: essere o no un titolo / una
  voce di glossario. **Termini**: termine esatto sulle definizioni abbinate. **Ordine**: Kendall tau dei blocchi
  abbinati. **Testo**: 1 − distanza di edit del testo di pagina. **Celle tabelle**: celle identiche, solo sulle
  tabelle abbinate (poche: il valore è instabile).
- **Qualità senza gold**: sui PDF interi. *Testo conservato* = parole del PDF presenti nell'output; *Verbatim* =
  blocchi il cui testo esiste identico nello strato di testo del PDF; *Margini residui* = intestazioni/piè di
  pagina rimasti; *Definizioni sospette* = termini ripetuti o definizioni senza parole (su Allianz è alto per
  costruzione: il PDF contiene due glossari con gli stessi termini).
- **Costo**: solo il passo di parsing; le regole sono trascurabili.
- Granite-Docling e gli SLM (hybrid, SLM only) non sono più in questo branch: risultati e codice al tag `wp2`.

## Varianti

- **Docling** usa l'OCR solo per Allianz (pagine con testo disegnato come immagini) e su quelle pagine prende il
  testo dallo strato del PDF (`docling.text_from_layer: failing`).

## Etichette strutturali: cosa risulta (10/11/2026, gold dopo la revisione umana)

- **Docling** è il migliore su quasi tutto: toc_entry 0,93, form_field 0,67, key_value 0,59 (chiavi giuste 89%),
  notice 0,60, example e formula 1,0, collegamenti definizione → riquadro trovati al 67%. Definizioni 0,966.
- **toc_entry**: PyMuPDF 0,59 perché spezza ogni voce dell'indice di Allianz in due frammenti ("Art. 1" /
  "-Qual è l'Oggetto…").
- **form_field**: PyMuPDF 0,11 perché unisce in un solo blocco le etichette di una riga del modulo
  ("COGNOME E NOME / RAGIONE SOCIALE CODICE …").
- example e formula sono solo 5 casi nel gold (Generali): il valore 1,0 dice che il caso è risolto, non che la
  regola è generale.

## Coppie di parser: perché non le abbiamo costruite (11/11/2026, Granite al tag `wp2`)

Misura offline sugli output salvati, con Docling come primario:

| Combinazione | Tipi | Titoli F1 |
|---|---|---|
| Docling da solo | 0,926 | 0,824 |
| + Granite, titolo se lo dice almeno uno | 0,925 | 0,823 |
| + Granite, titolo solo se concordano | 0,922 | 0,781 |
| + Granite, oracolo (sceglie sempre il tipo giusto tra i due) | 0,948 | 0,868 |
| + PyMuPDF, titolo se lo dice almeno uno | 0,921 | 0,809 |
| + PyMuPDF, oracolo | 0,934 | 0,846 |

Ripiego per pagina sulla segmentazione (Blocchi F1 medio per pagina): Docling 0,872; scegliendo con un oracolo la
pagina migliore tra Docling e Granite 0,889, tra Docling e PyMuPDF 0,892.

Il voto semplice non migliora nulla e il tetto teorico è di circa +0,02 sui tipi e sui blocchi e +0,04 sui titoli,
irraggiungibile senza sapere quale parser ha ragione; con Granite costa 19 volte il tempo di Docling. L'unica
combinazione che dà un guadagno vero è già nella pipeline: struttura da un parser e testo dallo strato del PDF
(`text_from_layer`), che ha portato le definizioni di Allianz da 0 a 0,98 e il verbatim di Granite da 0,89 a 1,00.

## Riferimenti ai termini del glossario (11/11/2026)

Campi nuovi: `glossary` sulle definizioni (titolo del glossario: Zurich Impresa ne ha 4, Allianz 2, Generali 5) e
`term_refs` su ogni blocco (termini definiti usati nel testo, con span e id della definizione; nelle tabelle con
riga e colonna). Controllo senza gold con `code/tools/term_refs_check.py`, sui carrier che stampano i termini in corsivo:
Zurich Impresa precisione 0,81 / richiamo 0,85, Zurich Salute 0,96 / 0,83, Italiana precisione 0,99 (il richiamo
non è misurabile: tutto il testo è in corsivo). Allianz e Generali non usano il corsivo per i termini.
