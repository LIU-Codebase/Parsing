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

## Etichette strutturali: cosa risulta (10/11/2026, gold dopo la revisione umana)

- **Docling** è il migliore su quasi tutto: toc_entry 0,93, form_field 0,67, key_value 0,59 (chiavi giuste 89%),
  notice 0,60, example e formula 1,0, collegamenti definizione → riquadro trovati al 67%. Definizioni 0,966.
- **toc_entry**: PyMuPDF 0,59 perché spezza ogni voce dell'indice di Allianz in due frammenti ("Art. 1" /
  "-Qual è l'Oggetto…").
- **form_field**: Granite con testo dal PDF 0,79; PyMuPDF 0,11 perché unisce in un solo blocco le etichette di una
  riga del modulo ("COGNOME E NOME / RAGIONE SOCIALE CODICE …").
- **key_value**: Granite separa male etichetta e contenuto (0,08–0,15).
- example e formula sono solo 5 casi nel gold (Generali): il valore 1,0 dice che il caso è risolto, non che la
  regola è generale.

## Coppie di parser: perché non le abbiamo costruite (11/11/2026)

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
riga e colonna). Controllo senza gold con `tools/term_refs_check.py`, sui carrier che stampano i termini in corsivo:
Zurich Impresa precisione 0,81 / richiamo 0,85, Zurich Salute 0,96 / 0,83, Italiana precisione 0,99 (il richiamo
non è misurabile: tutto il testo è in corsivo). Allianz e Generali non usano il corsivo per i termini.
