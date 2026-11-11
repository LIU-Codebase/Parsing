# Convenzioni del silver standard

Gold parziale su 40 pagine (8 per PDF), annotato da Claude guardando l'immagine di ogni pagina e copiando il
testo dallo strato di testo del PDF. Non è un gold umano: va verificato a campione da una persona.

## Pagine scelte

Per ogni PDF: 3 pagine dove PyMuPDF+regole, Docling+regole e Docling+hybrid sono più in disaccordo, 4 pagine a
caso (seme 42) e una pagina di glossario.

| PDF | Disaccordo | A caso | Glossario |
|---|---|---|---|
| allianz_periodical4life | 51, 86, 87 | 4, 15, 36, 83 | 53 |
| generali_immagina_adesso | 3, 44, 64 | 8, 30, 66, 74 | 27 |
| italiana_risparmio | 3, 62, 66 | 5, 16, 33, 37 | 44 |
| zurich_impresa | 3, 144, 155 | 8, 30, 72, 167 | 61 |
| zurich_salute | 2, 3, 45 | 4, 10, 43, 51 | 11 |

## Regole

1. **Esclusi**: intestazioni e piè di pagina ripetuti, numeri di pagina, codici di edizione, loghi, figure senza testo.
2. **Un blocco = un paragrafo visivo.** Le righe si uniscono con uno spazio, il testo è copiato dal PDF senza correzioni.
3. **Titoli** (`heading`): righe visivamente separate e marcate (più grandi, in grassetto, su riga propria), comprese
   le domande del DIP ("Che cosa è assicurato?") e i titoli di documento. `heading_hint.marker` è `section`,
   `article` o `clause` quando il titolo inizia con "Sezione", "Art." o una numerazione tipo "1.2"; altrimenti
   `other`. `number` è il numero che segue il marker.
4. **Elenchi** (`list_item`): ogni voce puntata, con spunta, trattino o lettera è un blocco a sé.
5. **Definizioni** (`definition`): ogni voce di glossario, con `term` (il termine) e `text` (la definizione senza
   il separatore ":" o "–").
6. **Tabelle** (`table`): `rows` con una lista per riga, intestazione compresa; celle copiate dal PDF.
7. **Ordine di lettura**: come lo legge una persona; le colonne dall'alto in basso, da sinistra a destra.
8. **Paragrafo spezzato tra pagine**: se entrambe le pagine sono nel campione è un solo blocco con due pagine;
   altrimenti si annota solo la parte presente nella pagina.
9. `bbox` non è annotato: la valutazione (`evaluate.py`) usa solo il numero di pagina.
10. **Schede a riquadri del DIP aggiuntivo** (etichetta a sinistra, contenuto a destra): la barra di sezione e
    l'etichetta sono titoli, il contenuto è testo o elenco. Non sono annotate come tabelle.
11. **Indici**: ogni voce è un `list_item`.
12. **Moduli di proposta**: le barre di sezione sono titoli, ogni etichetta di campo è un blocco di testo; le
    caselle "M"/"F", la filigrana "FAC-SIMILE" e la nota a margine "Copia per Allianz" sono escluse.
13. **Testo che non è nello strato di testo** (titoli disegnati come immagine, per esempio "Che cosa è
    assicurato?" nel DIP Generali) è escluso: nessun parser senza OCR può estrarlo.
14. Il simbolo di un punto elenco che il PDF scrive su una riga separata non è incluso nel testo del blocco.

## Strumenti

```bash
# righe numerate dello strato di testo di una pagina e immagine PNG in silver/pages/
.venv/bin/python silver/silver_tools.py lines zurich_salute 43
# dalle specifiche silver/specs/<doc>/p<N>.json al file silver/gold/<doc>.json
.venv/bin/python silver/silver_tools.py build zurich_salute
# confronto di tutti i sistemi con il silver standard
PYTHONPATH=. .venv/bin/python silver/eval_silver.py
```

## Revisione umana consigliata

Due pagine per PDF (una di disaccordo e una a caso): allianz 51 e 15, generali 44 e 30, italiana 66 e 5,
zurich_impresa 155 e 72, zurich_salute 45 e 4, in tutto 304 blocchi.

La scheda `silver/revisione/scheda_revisione.xlsx` ha una riga per blocco, il collegamento all'immagine della
pagina (`silver/revisione/pagine/`) e celle gialle da compilare (tipo, confini, testo). Il foglio Riepilogo
calcola la quota di blocchi corretti per PDF e in totale: è l'affidabilità del silver standard. Si rigenera con
`.venv/bin/python silver/make_review_sheet.py` (cancella le risposte già inserite).

## Etichette strutturali (dal 10/11/2026)

Il gold usa anche le etichette strutturali della pipeline (README, "Structure labels"); sostituiscono le regole
10–12 per questi casi:

- **`key_value`**: riquadro del DIP aggiuntivo; `key` = etichetta della colonna sinistra, `text` = il primo blocco
  di contenuto a destra; gli altri blocchi del riquadro restano blocchi propri (testo, elenco). Le barre di sezione
  a tutta larghezza restano titoli. (21 nel gold: Zurich Impresa p. 8, Italiana p. 3, Generali p. 8, Allianz p. 15.)
- **`toc_entry`**: ogni voce di un indice (Allianz p. 51).
- **`form_field`**: etichette dei campi e caselle da spuntare dei moduli, comprese le righe con spazi da compilare;
  istruzioni e domande puntate restano testo / voci di elenco (Allianz pp. 86–87).
- **`notice`**: avvertenze e riquadri evidenziati obbligatori ("Avvertenza: …", l'avviso di comprensione e il
  riquadro sull'indicatore di rischio del KID, "PER QUESTO CONTRATTO L'IMPRESA DISPONE DI UN'AREA INTERNET …").
- **`example`**: titolo di un riquadro di esempio ("Come si applica la Franchigia?", "Esempio", "ESEMPIO:"); il
  contenuto del riquadro resta in blocchi propri.

Alias, figli, `section_path` e `legal_emphasis` non sono annotati. Zurich Salute non contiene questi casi nelle sue
8 pagine. Le specifiche prima di questa modifica sono nella storia git (commit e73f06a).

**Attenzione alla scheda di revisione**: le pagine Allianz 15 e 51 e Generali 30 hanno cambiato tipo in alcuni
blocchi; se la scheda è già stata compilata, per quei blocchi vale il tipo della scheda (il testo e i confini non
sono cambiati, tranne che i `key_value` uniscono etichetta e primo contenuto).

## Revisione umana (10/11/2026): esito e correzioni

Rivisti 152 blocchi su 5 pagine (Allianz 15 e 51, Generali 44 e 30, Italiana 66): **119 corretti, 78%**. Testo
sempre giusto; 22 errori di confini e 16 di tipo. Correzioni applicate al gold, con queste regole nuove:

1. **Le righe consecutive senza spazio tra loro sono un solo paragrafo** (es. "Il Premio unico iniziale minimo…"
   unito al paragrafo sopra; "I costi del materiale…" unito a "I costi di uscita…").
2. **Una voce di glossario comprende i suoi elenchi e paragrafi**: voci puntate e paragrafi della voce sono nel
   testo della definizione (applicato a tutti i glossari del gold: Generali, Zurich Impresa, Zurich Salute).
3. **I riquadri dentro una voce sono blocchi propri e figli della definizione**: la spiegazione ("Come funziona
   la regola proporzionale?" con il suo testo) è `notice`, la formula è `formula` (tipo nuovo), l'esempio con tutte
   le sue righe è un solo `example`. Il gold registra i collegamenti in `children` (indici nella lista dei blocchi).
4. **Nell'indice le righe di sezione sono titoli** ("GLOSSARIO", "SEZIONE I…IV"); gli articoli restano `toc_entry`.
   Nota: nella scheda erano segnate come titolo le righe 17, 23 e 32 (Art. 12, 17, 25), ciascuna due righe dopo una
   riga SEZIONE; la correzione è stata applicata alle righe SEZIONE, ritenendo la scheda sfasata di due righe.
5. "a) Commissione di gestione" (Italiana p. 66) è una voce di elenco, non un titolo; la banda "PRIMA DI RICORRERE
   ALL'AUTORITÀ GIUDIZIARIA…" (Allianz p. 15) è un titolo.

Le 5 pagine ancora da rivedere sono in `silver/revisione/scheda_revisione_2.xlsx` (le risposte vanno nelle celle
gialle del foglio Revisione). Le specifiche precedenti alla revisione sono nella storia git (commit e73f06a).
