# Benchmark dei parser

Generato da `tools/benchmark.py` il 10/11/2026 (commit a5856a9 più modifiche locali). Tutti i sistemi usano le stesse regole e gli stessi file carrier; cambia solo il parser.

## Accuratezza sul silver standard (media sui 5 PDF, 40 pagine)

| Sistema | Blocchi F1 | Tipi | Titoli F1 | Definizioni F1 | Termini | Ordine | Testo | Celle tabelle |
|---|---|---|---|---|---|---|---|---|
| PyMuPDF + regole | 0,602 | 0,566 | 0,516 | 0,723 | 0,985 | 0,999 | 0,932 | 0,472 |
| Docling + regole | 0,872 | 0,921 | 0,783 | 0,923 | 0,979 | 0,977 | 0,932 | 0,644 |
| Granite-Docling, testo del modello + regole | 0,773 | 0,816 | 0,729 | 0,410 | 0,914 | 0,983 | 0,916 | – |
| Granite-Docling, testo dal PDF + regole | 0,819 | 0,867 | 0,709 | 0,839 | 0,934 | 0,991 | 0,946 | – |

## Per PDF: blocchi F1 / titoli F1 / definizioni F1

| Sistema | allianz_periodical4life | generali_immagina_adesso | italiana_risparmio | zurich_impresa | zurich_salute |
|---|---|---|---|---|---|
| PyMuPDF + regole | 0,482 / 0,279 / 0,000 | 0,403 / 0,417 / 0,938 | 0,510 / 0,528 / 0,933 | 0,841 / 0,593 / 0,875 | 0,772 / 0,762 / 0,868 |
| Docling + regole | 0,804 / 0,521 / 0,976 | 0,801 / 0,752 / 0,788 | 0,888 / 0,877 / 0,966 | 0,947 / 0,885 / 0,938 | 0,922 / 0,879 / 0,947 |
| Granite-Docling, testo del modello + regole | 0,516 / 0,333 / 0,688 | 0,784 / 0,819 / 0,429 | 0,803 / 0,758 / 0,933 | 0,909 / 0,889 / 0,000 | 0,852 / 0,849 / 0,000 |
| Granite-Docling, testo dal PDF + regole | 0,833 / 0,282 / 0,950 | 0,734 / 0,762 / 0,429 | 0,772 / 0,762 / 0,933 | 0,920 / 0,889 / 0,938 | 0,837 / 0,849 / 0,947 |

## Qualità senza gold (PDF interi, media sui 5)

| Sistema | Testo conservato | Verbatim | Margini residui | Definizioni sospette |
|---|---|---|---|---|
| PyMuPDF + regole | 0,999 | 1,000 | 0,002 | 0,007 |
| Docling + regole | 0,992 | 0,984 | 0,001 | 0,194 |
| Granite-Docling, testo del modello + regole | 0,978 | 0,886 | 0,008 | 0,042 |
| Granite-Docling, testo dal PDF + regole | 0,997 | 0,996 | 0,001 | 0,199 |

## Costo del parsing (5 PDF, 560 pagine, RTX 5070 Ti 16 GB)

| Sistema | Secondi per pagina | Memoria GPU (picco) | RAM (picco) |
|---|---|---|---|
| PyMuPDF + regole | 0,145 | 0,0 GB | 0,6 GB |
| Docling + regole | 0,263 | 1,8 GB | 6,2 GB |
| Granite-Docling, testo del modello + regole | 4,981 | 3,3 GB | 4,6 GB |
| Granite-Docling, testo dal PDF + regole | 4,981 | 3,3 GB | 4,6 GB |

Le regole aggiungono circa 0,01 s per pagina. Il costo è misurato con `tools/parser_cost.py`, un processo per PDF (avvio a freddo incluso). Dettagli per PDF in `results.csv`.

## Come leggere le tabelle

- **Silver standard**: 40 pagine (8 per PDF) annotate da Claude e da verificare a campione (`silver/CONVENZIONI.md`).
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
- **Costo**: solo il passo di parsing; le regole sono trascurabili. L'hybrid con un SLM aggiunge 1,6–2,5 s per
  pagina (misurato in precedenza, `silver/RISULTATI.md`).

## Varianti

- **Docling** usa l'OCR solo per Allianz (pagine con testo disegnato come immagini) e su quelle pagine prende il
  testo dallo strato del PDF (`docling.text_from_layer: failing`).
- **Granite-Docling** (VLM da 258M, una passata per immagine di pagina) rigenera il testo dall'immagine:
  - *testo del modello*: l'output così com'è (`granite.text_from_layer: off`);
  - *testo dal PDF*: blocchi, tipi e ordine del modello, testo preso dallo strato del PDF riga per riga
    (`granite.text_from_layer: all`, impostazione predefinita). Una figura che contiene testo diventa testo:
    Granite legge come immagine i titoli molto grandi ("Glossario"), che aprono le zone del glossario.

## Granite-Docling: cosa risulta (10/11/2026)

- Con il **testo dal PDF** Granite migliora su tutto rispetto al testo del modello: definizioni 0,41 → 0,84,
  tipi 0,82 → 0,87, verbatim 0,886 → 0,996 (il testo del modello normalizza apostrofi e sbaglia qualche lettera,
  e legge come figura il titolo "Glossario", quindi la zona del glossario non si apriva).
- **Resta sotto Docling** su blocchi (0,82 contro 0,87), tipi (0,87 contro 0,92), titoli (0,71 contro 0,78) e
  definizioni (0,84 contro 0,92), ed è **circa 19 volte più lento** (5 s per pagina contro 0,26 con l'OCR di
  Allianz incluso) con quasi il doppio di memoria GPU.
- Dove fa meglio: titoli di Generali (0,76–0,82 contro 0,75) e blocchi di Allianz (0,83 contro 0,80).
- Dove fa peggio: il glossario a due colonne di Generali, letto come una tabella con celle irregolari che le
  regole non riconoscono come glossario (definizioni 0,43 contro 0,79).
- Conclusione: con le regole attuali Granite-Docling non sostituisce Docling. Può servire come secondo parser in
  una coppia (parte 3 di `docs/PIANO_ESTENSIONI.md`), per esempio come voto sui titoli.
