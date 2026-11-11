# Risultati sul silver standard

40 pagine, 5 PDF, 1.252 blocchi annotati da Claude (vedi `CONVENZIONI.md`). Non verificato da una persona:
i numeri valgono come stima finché la revisione a campione non ne misura l'affidabilità.
Hybrid = Llama 3.1 8B su Ollama per i blocchi con confidenza < 0.8. Media semplice sui 5 PDF.

| Sistema | Block F1 | Tipo (stretto) | Tipo (elenco = testo) | Titoli F1 | Titoli P / R | Definizioni F1 | Testo simile |
|---|---|---|---|---|---|---|---|
| PyMuPDF + regole | 0,575 | 0,509 | 0,865 | 0,516 | 0,649 / 0,463 | 0,349 | 0,886 |
| PyMuPDF + hybrid | 0,574 | 0,498 | 0,848 | 0,472 | 0,605 / 0,425 | 0,349 | 0,887 |
| Docling + regole | **0,836** | **0,926** | **0,942** | **0,803** | 0,777 / 0,841 | 0,377 | **0,927** |
| Docling + hybrid | 0,834 | 0,919 | 0,934 | 0,768 | 0,766 / 0,778 | 0,377 | 0,926 |

## Cosa dicono

- **Docling come primo passo è nettamente migliore** sulla segmentazione in blocchi e sui titoli (richiamo
  0,84 contro 0,46). Parte del distacco sui tipi viene dagli elenchi puntati, che PyMuPDF + regole non produce
  mai: contando gli elenchi come testo il distacco scende da 0,42 a 0,08, ma resta.
- **L'SLM in hybrid non migliora nessun parser**: i titoli peggiorano in 6 combinazioni PDF/parser su 10,
  restano uguali in 3 e migliorano di 0,003 in una. Le altre metriche cambiano di meno di 0,02.
- **Le definizioni sono il punto debole di tutti i sistemi**: F1 = 0 su Allianz, Generali e Italiana, che hanno
  glossari con impaginazioni diverse (termine su una riga a parte, termine in colonna a sinistra, testo frammentato).
- L'ordine di lettura è quasi perfetto per tutti (Kendall ≥ 0,97); Docling scende su Allianz (0,89).

## Dopo la correzione del glossario (solo regole)

Tre forme di glossario in più (tabella termine | definizione, termine sulla prima riga, termine sopra la
definizione), accettate solo se i termini sono in ordine alfabetico (vedi README, "Definitions").
Gli output aggiornati di ogni sistema sono in `out/bench/` (`tools/benchmark.py`).

| Sistema | Block F1 | Tipo | Titoli F1 | Definizioni F1 | Testo simile |
|---|---|---|---|---|---|
| PyMuPDF + regole, prima | 0,575 | 0,509 | 0,516 | 0,349 | 0,886 |
| PyMuPDF + regole, dopo | 0,602 | 0,566 | 0,516 | 0,723 | 0,932 |
| Docling + regole, prima | 0,836 | 0,926 | 0,803 | 0,377 | 0,927 |
| Docling + regole, dopo | **0,872** | 0,921 | 0,783 | **0,923** | 0,932 |

Definizioni F1 per PDF (PyMuPDF / Docling): Generali da 0 a 0,94 / 0,79, Italiana da 0 a 0,93 / 0,97,
Zurich Impresa 0,88 / 0,94 e Zurich Salute 0,87 / 0,95 invariati, Allianz 0 / 0,98. Il PDF di prova Zurich
(7 pagine) dà un output identico a prima.

Allianz con Docling usa l'OCR per la struttura delle pp. 50–84 (testo disegnato come immagini su uno strato di
testo invisibile) e prende il testo dallo strato del PDF (`docling.text_from_layer`, README). Su Allianz ogni
pagina annotata migliora o resta uguale; la media di tipi e titoli di Docling scende di 0,005 e 0,02 solo
perché le pp. 51 e 53, prima senza alcun blocco abbinato e quindi fuori dalla media, ora entrano nel calcolo:
l'indice di p. 51 ha le voci etichettate come titoli (nel gold sono voci di elenco).

## Limiti

- Annotato dallo stesso modello che ha scritto le regole; le convenzioni (un blocco per voce di elenco, un
  blocco per paragrafo visivo) sono vicine a quelle con cui è addestrato Docling (DocLayNet).
- 8 pagine per PDF: le differenze piccole (meno di 0,02) non sono significative.
- Solo `rules` e `hybrid`: `slm` puro sui PDF interi richiederebbe ore (19–23 s per pagina).
