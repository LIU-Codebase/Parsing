# Piano: onboarding dei carrier, nuovi parser, coppie di parser, tipi di blocco, costi

Stato al 10/11/2026. La parte 1 è implementata; le parti 2–5 sono proposte, con le misure già disponibili.

## 1. Struttura standard dei file carrier (implementata)

Ogni nuovo ente assicurativo entra con un file `config/carriers/<carrier>.yaml` copiato da
[`_template.yaml`](../config/carriers/_template.yaml), sempre con le stesse sezioni nello stesso ordine:

| Sezione | Contenuto | Quando serve |
|---|---|---|
| `meta` (obbligatoria) | nome legale, prodotti, PDF usati, strato di testo sì/no, data, minuti spesi, note | sempre |
| 1. Parser | `docling.ocr`, `pymupdf.min_text_share` | PDF scansionati o estrazione difettosa |
| 2. Margini | `margins`, `margin_patterns`, `boilerplate_patterns` | piè di pagina che cambiano lungo il documento |
| 3. Titoli | `heading_patterns` | numerazioni non standard |
| 4. Glossario | `definitions.*` | glossari con aperture/chiusure o forme diverse |
| 5. Raro | `quality`, `hybrid` | quasi mai |

Procedura:

1. Copiare il template, compilare `meta`, cancellare le sezioni che non servono.
2. `python -m navisio_parsing check-carrier <carrier> --pdf <campione.pdf>` valida il file e stampa la scheda
   di qualità del PDF di prova.
3. Aggiungere una sezione alla volta (2 → 3 → 4) finché la scheda non ha avvisi; annotare i minuti in
   `meta.effort_minutes` (è il costo di onboarding per l'analisi economica, insieme alle righe di regole
   che il comando conta escludendo `meta`).

Il controllo trova: chiavi sconosciute (refusi, per esempio `margin_pattern`), tipi sbagliati, regex che non
compilano, pattern di glossario senza il gruppo `term`, marker di titolo inesistenti, voci già presenti in
`common.yaml` (le liste si sommano, quindi girerebbero due volte). I quattro carrier attuali sono stati portati
alla nuova struttura (0 errori); `example_carrier.yaml` è sostituito dal template.

**Passo successivo proposto:** un comando `onboard <pdf>` che scrive una bozza del file: righe ripetute nelle
fasce di margine con le cifre generalizzate (proposta di `margin_patterns`), soglia `repeat_min_ratio` stimata,
presenza dello strato di testo, titolo del glossario e forma delle voci (vedi parte 4). Ridurrebbe
l'onboarding a una revisione della bozza.

## 2. Nuovi parser

| Parser | Tipo | Dimensione | Licenza | GPU | Output utile per noi | Rischi sul nostro sistema |
|---|---|---|---|---|---|---|
| **MinerU** (v4.x) | pipeline (layout + OCR) o VLM 1,2B | modelli 0,8–3 GB (+5 GB per `full`) | "MinerU Open Source License", Apache 2.0 con condizioni aggiuntive (da leggere); le versioni 2.x erano AGPL | 8 GB+ per VLM; pipeline anche su CPU | blocchi con bbox e tipo (content list) | backend VLM via vLLM/lmdeploy: verificare il supporto alla RTX 5070 Ti (Blackwell) |
| **PP-StructureV3** (PaddleOCR 3.7) | pipeline a più modelli | diversi modelli piccoli | Apache 2.0 | fino a ~34 GB in configurazione predefinita su A100 secondo la documentazione; da ridurre | coordinate fini, anche delle celle di tabella | PaddlePaddle GPU per Blackwell/CUDA 12.x: installazione delicata |
| **PaddleOCR-VL** 1.6 | VLM 0,9B | ~2 GB | Apache 2.0 | 2–4 GB (stima non ufficiale) | Markdown/JSON, coordinate meno dettagliate | come sopra |
| **Granite-Docling** 258M | VLM dentro Docling | ~0,5 GB | Apache 2.0 | 1–2 GB (stima) | stesso formato DoclingDocument che usiamo già | il più facile da integrare: è una pipeline di Docling |
| **Mistral OCR** | API cloud | — | proprietaria | nessuna | Markdown con bbox (OCR 4) | invia i PDF a un servizio esterno; serve una chiave API; 4 $ ogni 1.000 pagine (2 $ in batch) |

Punti di progetto:

- **I parser VLM leggono l'immagine, non lo strato di testo**: possono normalizzare o inventare testo. Il
  controllo verbatim e il recupero del testo mancante coprono già il caso, ma la soluzione robusta è prendere da
  loro solo struttura e tipi e il testo dallo strato del PDF (strategia A della parte 3).
- **Un ambiente Python per parser**: Paddle, vLLM e Docling hanno dipendenze in conflitto. Ogni parser gira nel
  suo ambiente e salva il suo JSON nativo; un adattatore per parser lo converte nei nostri blocchi (pagina, bbox,
  tipo, testo), come facciamo già con il JSON di Docling. Le regole restano identiche per tutti.
- **Mistral OCR**: i set informativi sono documenti pubblici, quindi un test su di essi non espone dati di
  clienti; in produzione invece contrasta con l'obiettivo di elaborazione privata (lo stesso punto sollevato da
  Orbis e CHAOS). La chiave API va impostata da voi come variabile d'ambiente.
- **Ordine consigliato**: Granite-Docling (minimo sforzo), MinerU, PaddleOCR-VL, PP-StructureV3, Mistral OCR.
- **Granite-Docling — fatto (10/11/2026)**: parser `granite`, testo preso dal PDF su ogni pagina
  (`granite.text_from_layer: all`). Sul silver standard resta sotto Docling (definizioni 0,84 contro 0,92,
  titoli 0,71 contro 0,78) ed è circa 19 volte più lento (5 s per pagina, 3,3 GB di memoria GPU). Confronto
  completo in [`benchmarks/BENCHMARK.md`](../benchmarks/BENCHMARK.md), generato da `tools/benchmark.py`.

## 3. Coppie di parser

Con PyMuPDF, Docling e i 5 nuovi i parser sono 7: 21 coppie, 42 se conta chi è il primario. Il costo
combinatorio è basso se ogni PDF è letto **una volta per parser** e i JSON restano in cache: la fusione e le
regole lavorano offline in pochi secondi.

Tre strategie di fusione, da provare per ogni coppia ordinata (primario, secondario):

| Strategia | Come funziona | Problema misurato che risolve |
|---|---|---|
| **A. Struttura + testo** | blocchi, tipi e ordine dal primario; il testo di ogni blocco preso dal secondario dentro la stessa bbox | testo dei VLM non verbatim; già fatto per Docling+OCR con lo strato di testo del PDF (`docling.text_from_layer`, Allianz pp. 50–84) |
| **B. Voto** | blocchi su cui i due concordano (tipo e confini) a confidenza alta; i disaccordi vanno all'SLM o alla revisione umana | triage: oggi l'hybrid manda all'SLM blocchi scelti solo dalle regole |
| **C. Ripiego per pagina** | il primario ovunque, il secondario sulle pagine dove il primario fallisce i controlli (testo conservato, verbatim) | Docling perde il 2,6% del testo su Allianz (KID), PyMuPDF perde l'80% sulle pp. 50–84 |

**Esito (11/11/2026)**: le strategie B e C non valgono lo sforzo con i parser attuali: il voto non migliora nulla e anche un oracolo guadagna circa 0,02 (tabella in `benchmarks/NOTE.md`). Resta in uso solo la strategia A. Da rivalutare se un nuovo parser risultasse complementare a Docling.

Valutazione: per ogni coppia e strategia, le metriche sul silver standard (blocchi, tipi, titoli, definizioni,
ordine) e il costo (somma dei tempi; memoria GPU sommata se girano insieme, con il limite di 16 GB della
RTX 5070 Ti). La prima prova sensata, già possibile con i parser che abbiamo, è **Docling primario + PyMuPDF**
con le strategie A e C.

## 4. Tipi di blocco e glossario

### Cosa mostra il silver standard

Le definizioni hanno F1 = 0 su Allianz, Generali e Italiana con tutti i sistemi, perché i glossari hanno quattro
forme e le regole ne riconoscono una sola:

| Forma | Esempio | Oggi |
|---|---|---|
| "Termine: definizione" / "Termine - definizione" | Zurich | riconosciuta (F1 0,87–0,95) |
| termine su una riga a sé, definizione sotto | Allianz ("Appendice"), Italiana ("ADEGUATEZZA") | non riconosciuta |
| due colonne: termine a sinistra, definizione a destra | Generali | non riconosciuta (le due colonne finiscono nella stessa riga) |
| voce con sotto-elenco, esempi, note | Zurich "Cyberterrorismo", Generali "Franchigia" + riquadro "Esempio" | la voce si spezza |

In più, sulle pagine di Allianz lette senza informazioni di font il termine è incollato alla definizione
("AppendiceDocumento").

### Proposta

1. **Riconoscimento per forma — fatto (10/11/2026).** `definitions.layouts` prova, dopo i pattern, la tabella
   termine | definizione (Generali, entrambi i parser), il termine sulla prima riga (Italiana con PyMuPDF) e il
   termine sopra la definizione (Italiana con Docling); le voci sono accettate solo dentro una sequenza
   alfabetica di almeno 3 termini. F1 delle definizioni sul silver standard: Generali 0 → 0,94 / 0,79,
   Italiana 0 → 0,93 / 0,97, Zurich invariato. **Allianz 0 → 0,98 con Docling** grazie alla strategia A della
   parte 3, già implementata per questo caso (`docling.text_from_layer`): struttura da Docling con OCR, testo
   dallo strato invisibile del PDF, allineato ai blocchi riga per riga. Media delle definizioni con Docling:
   0,38 → 0,92.
2. **La voce di glossario come struttura, non come singolo blocco**: `definition` resta il tipo del blocco
   principale, con campi nuovi: `aliases` ("Carenza - Termini di Carenza", "Assicurato/a"), `glossary`
   (quale glossario: Zurich Impresa ne ha tre, con validità per sezione) e `children` (id degli elenchi, note ed
   esempi che appartengono alla voce).
3. **Tipi nuovi**, utili alla segmentazione a valle e tutti visti nelle 40 pagine annotate:

| Tipo | Cosa è | Dove |
|---|---|---|
| `key_value` | riquadro etichetta → contenuto | DIP aggiuntivo ("Premio", "IVASS o CONSOB", "Rischi esclusi") |
| `example` | riquadro di esempio numerico | Generali ("Come si applica la Franchigia?") |
| `notice` | avvertenza o riquadro evidenziato | KID ("L'indicatore sintetico di rischio presuppone…"), "Avvertenza:" |
| `toc_entry` | voce di indice | Allianz, Zurich |
| `form_field` | etichetta di un campo da compilare | moduli di proposta Allianz |

4. **Un flag `legal_emphasis`** sui blocchi in grassetto che indicano decadenze, nullità o limitazioni: la norma
   impone di evidenziarli (lo dichiarano i documenti stessi, per esempio Zurich Salute p. 8) e sono le clausole
   più importanti per chi analizza la copertura.
5. **Un `section_path`** per blocco (es. "Sezione 4 > 4.1 Oggetto dell'Assicurazione"), costruito dall'albero
   dei titoli: è il "breadcrumb" che Orbis aggiunge a mano ai chunk.

**Fatto (10/11/2026)**: tipi `key_value`, `example`, `notice`, `toc_entry`, `form_field`, campi `aliases`, `children`, `section_path` e flag `legal_emphasis` (passo `rules.structure`, README "Structure labels"). Sul silver standard, visto con i tipi di prima, Docling resta invariato e PyMuPDF e Granite migliorano su tipi e titoli; i conteggi per parser sono in `benchmarks/BENCHMARK.md`. Aggiunti anche al silver standard: con Docling toc_entry F1 0,98, form_field 0,67, key_value 0,59 (chiavi giuste 89%), notice 0,47, example 0,29 (`benchmarks/BENCHMARK.md`). I tipi nuovi sono facoltativi: chi legge lo schema vecchio può mapparli su `text`/`table`. Obiettivo misurabile:
F1 delle definizioni da 0 a più di 0,8 su Allianz, Generali e Italiana nel silver standard.

## 5. Costo dei parser

Misure con [`tools/parser_cost.py`](../tools/parser_cost.py) sui 5 PDF (560 pagine), solo il passo di parsing,
un processo per PDF (avvio a freddo incluso). Macchina: RTX 5070 Ti 16 GB, 32 thread, 30 GB RAM.

| Sistema | Secondi per pagina | Memoria GPU (picco) | RAM (picco) | Disco modelli | Note |
|---|---|---|---|---|---|
| PyMuPDF (con rilevamento tabelle) | 0,13–0,18 | 0 | ≤ 0,65 GB | 0 | licenza AGPL |
| Docling, GPU, senza OCR | 0,09–0,16 | 1,7–1,9 GB | 3,5–6 GB | ~0,5 GB | il tempo per pagina scende con i PDF lunghi (avvio ammortizzato) |
| Docling, solo CPU, senza OCR | 0,57 | 0 | 3,3 GB | ~0,5 GB | Zurich Salute, 53 pagine |
| Docling, GPU, con OCR (RapidOCR) | ~0,97 | — | — | +33 MB | Allianz, 97 pagine in 94 s; serve solo per i PDF con testo disegnato come immagini |
| + regole | ~0,01 | 0 | — | — | trascurabile |
| + hybrid (Llama 3.1 8B, Ollama) | 1,6–2,5 in più | ~7 GB | — | 4,9 GB | misurato sui 5 PDF |
| + slm puro (Llama 3.1 8B) | 19–23 in più | ~7 GB | — | 4,9 GB | misurato su Zurich, 7 pagine |
| Mistral OCR (dichiarato) | — | 0 | — | 0 | 0,004 $ a pagina, 0,002 $ in batch |

Per MinerU, PaddleOCR-VL, PP-StructureV3 e Granite-Docling i dati pubblici sono parziali o in configurazioni
diverse: vanno misurati qui con lo stesso script dopo l'installazione. Due cose si possono già dire: il passo
più costoso oggi non è il parser ma l'SLM (10–25 volte Docling in hybrid), e Docling su CPU resta usabile
(circa 1 minuto per 100 pagine) se in produzione non c'è una GPU.

## Cosa serve per procedere

- **Approvazione dei download**: Granite-Docling (~0,5 GB), MinerU (~3 GB, fino a ~8 GB con `full`),
  PaddlePaddle GPU + PaddleOCR-VL (~2–4 GB), modelli di PP-StructureV3, ciascuno in un ambiente separato.
- **Mistral OCR**: una chiave API che imposti tu (`MISTRAL_API_KEY`) e il via libera a inviare i 5 set
  informativi pubblici al servizio.
- **Priorità**: propongo nell'ordine glossario (parte 4, il difetto più grande misurato), coppia
  Docling + PyMuPDF (parte 3), poi i nuovi parser uno alla volta.

## Fonti

- MinerU: [repository](https://github.com/opendatalab/MinerU), [MinerU2.5 (arXiv 2509.22186)](https://arxiv.org/pdf/2509.22186v2)
- PaddleOCR: [repository](https://github.com/PaddlePaddle/PaddleOCR), [PP-StructureV3](https://www.paddleocr.ai/main/en/version3.x/algorithm/PP-StructureV3/PP-StructureV3.html), [PaddleOCR-VL (arXiv 2510.14528)](https://arxiv.org/abs/2510.14528v1)
- Granite-Docling: [annuncio IBM](https://ibm.com/new/announcements/granite-docling-end-to-end-document-conversion), [model card](https://huggingface.co/ibm-granite/granite-docling-258M), [Docling su GPU](https://docling-project.github.io/docling/usage/gpu)
- Mistral OCR: [prezzi API](https://mistral.ai/pricing/api/)
