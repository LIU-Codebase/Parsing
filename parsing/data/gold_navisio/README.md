# Gold set sui 5 PDF Navisio

Un file per PDF in `data/gold_navisio/<doc_id>.json`, con gli stessi `doc_id` e lo stesso formato di `data/silver/gold/` (branch `silver-standard-glossary`). Si possono usare direttamente con `evaluate.py`.

| doc_id | Pagine | Blocchi |
|---|---|---|
| allianz_periodical4life | 15, 51 | 63 |
| generali_immagina_adesso | 3, 27 | 55 |
| italiana_risparmio | 3, 66 | 50 |
| zurich_impresa | 3, 61, 72, 144, 155 | 170 |
| zurich_salute | 2, 3, 4, 11, 45 | 136 |

Tutte le pagine fanno parte del silver standard e sono scelte tra le più articolate:

- DIP a riquadri e a due colonne
- indice
- glossari, uno dei quali in tabella con riquadro di esempi
- elenchi a più livelli

## Accordo con il silver

Confronto fatto con `evaluate.py`, usando questo gold come riferimento e il silver come output, sulle stesse pagine:

| doc_id | Blocchi F1 | Tipi | Titoli F1 | Definizioni F1 | Testo |
|---|---|---|---|---|---|
| allianz_periodical4life | 1,000 | 0,968 | 0,933 | – | 0,993 |
| generali_immagina_adesso | 0,973 | 0,982 | 1,000 | 1,000 | 1,000 |
| italiana_risparmio | 0,990 | 0,980 | 0,947 | – | 0,999 |
| zurich_impresa | 1,000 | 1,000 | 1,000 | 1,000 | 1,000 |
| zurich_salute | 0,974 | 1,000 | 1,000 | 0,919 | 0,957 |

L'accordo è quasi totale. Questo però non dimostra che il silver sia corretto, perché le due annotazioni sono fatte dallo stesso modello con le stesse regole e tendono a fare gli stessi errori. Le differenze, poche, sono:

- **Generali p.27:** il riquadro di esempi ha confini e tipi diversi (`example` / `notice`).
- **Zurich Salute p.11:** cambia il trattamento dei paragrafi della voce di glossario che arriva dalla pagina precedente.
- **Allianz p.15 e Italiana p.3:** alcuni titoli e sottotitoli dentro i riquadri sono classificati diversamente.

Per una validazione davvero indipendente del silver serve il controllo di una persona, anche solo su queste pagine.
