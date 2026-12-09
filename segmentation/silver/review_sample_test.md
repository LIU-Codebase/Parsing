# Campione per la revisione del silver di segmentazione — split di test

3 pagine per PDF, scelte a caso (seme fisso). Per ogni pagina: le unità che vi iniziano, con il padre.
Confronta con il PDF (pagina fisica = numero di pagina del file). Segna: unità mancanti, in più, tipo/titolo/padre sbagliati.

Decisioni dubbie da guardare in particolare (fuori dal campione se la pagina non è uscita):

- UniSalute p27-29: le voci con lettera e titolo sulla propria riga ("a) Pre-Ricovero", "c) Prestazioni nel Servizio Sanitario Nazionale") sono **clausole** del 20.1 / 20.6;
- UniSalute p51 (Elenco grandi interventi): una sola parte; le specialità (NEUROCHIRURGIA…) sono sottotitoli in stile corpo, non unità;
- Reale p20-21: i paragrafi A/B/C/D del 6.1 (senza titolo, citati come "6.1.B.3") **non** sono unità; invece "A EVENTI SOCIO-POLITICI", "B EVENTI ATMOSFERICI" e "1 VENTO E GRANDINE" (in grassetto, con titolo) sono clausole;
- Reale p31/p34: la tabella riassuntiva del 9.1 è contata come una tabella per pagina;
- Poste p17 (Garanzie aggiuntive): "1) Rischio Volo" … "5)" sono articoli della parte, non clausole;
- livelli: i titoli grandi di sezione (GLOSSARIO, CONDIZIONI DI ASSICURAZIONE, NORME CHE REGOLANO…, SEZIONE …) sono **parti**, le domande IVASS (QUANDO E COME DEVO PAGARE, COSA ASSICURA) **gruppi**.

## unisalute_pmi_bronzo — `input/unseen/unisalute_pmi_bronzo.pdf`

### pagina 16

| tipo | n. | titolo | inizio del testo | padre |
|---|---|---|---|---|
| definition |  | Indennizzo | La somma dovuta da UniSalute in caso di Sinistro. | part GLOSSARIO |
| definition |  | Infortunio | L’evento dovuto a causa fortuita, violenta ed este | part GLOSSARIO |
| definition |  | Intermediario | Le persone fisiche o le società iscritte nel Regis | part GLOSSARIO |
| definition |  | Intermediari iscritti nell’elenco annesso | Intermediari assicurativi con residenza o sede leg | part GLOSSARIO |
| definition |  | Intervento chirurgico | Qualsiasi atto cruento, manuale o strumentale, ese | part GLOSSARIO |
| definition |  | Istituto di cura | Ospedale, clinica o istituto universitario, casa d | part GLOSSARIO |
| definition |  | Ivass | Istituto per la vigilanza sulle Assicurazioni. | part GLOSSARIO |
| definition |  | Libera professione intramuraria | L’attività che il personale medico alle dipendenze | part GLOSSARIO |
| definition |  | Lite transfrontaliera | La controversia tra un Contraente di uno Stato mem | part GLOSSARIO |
| definition |  | Malattia | Qualunque alterazione clinicamente diagnosticabile | part GLOSSARIO |
| definition |  | Malformazione | Deviazione dal normale assetto morfologico di un o | part GLOSSARIO |

### pagina 21

| tipo | n. | titolo | inizio del testo | padre |
|---|---|---|---|---|
| article | 3 | 3. DURATA DELL’ ASSICURAZIONE1 | La Polizza può avere durata annuale o poliennale e | group QUANDO COMINCIA LA COPERTURA E QUANDO FI |
| article | 4 | 4. FORMA DELLE COMUNICAZIONI | Tutte le comunicazioni alle quali l’Assicurato, il | group QUANDO COMINCIA LA COPERTURA E QUANDO FI |
| article | 5 | 5. DIRITTO DI RECESSO | Non è previsto il diritto di recesso, salvo il cas | group QUANDO COMINCIA LA COPERTURA E QUANDO FI |
| article | 6 | 6. VARIAZIONE DELLE PERSONE ASSICURATE | Le variazioni nel numero e nelle generalità delle  | group QUANDO COMINCIA LA COPERTURA E QUANDO FI |

### pagina 28

| tipo | n. | titolo | inizio del testo | padre |
|---|---|---|---|---|
| clause | f | f) Assistenza infermieristica privata individuale | Assistenza infermieristica privata individuale nel | clause 20.1 RICOVERO IN ISTITUTO DI CURA PER GR |
| clause | g | g) Post Ricovero | Esami e accertamenti diagnostici, medicinali, pres | clause 20.1 RICOVERO IN ISTITUTO DI CURA PER GR |
| clause | 20.2 | 20.2 TRASPORTO SANITARIO | UniSalute rimborsa le spese di trasporto dell’Assi | article 20. RICOVERO PER GRANDE INTERVENTO CHIRU |
| clause | 20.3 | 20.3 TRAPIANTI | Nel caso di trapianto di organi o di parte di essi | article 20. RICOVERO PER GRANDE INTERVENTO CHIRU |
| clause | 20.4 | 20.4 PROTESI ED AUSILI ORTOPEDICI | UniSalute rimborsa le spese per l’acquisto, la man | article 20. RICOVERO PER GRANDE INTERVENTO CHIRU |

## poste_welfare_infortuni — `input/unseen/poste_welfare_infortuni.pdf`

### pagina 7

| tipo | n. | titolo | inizio del testo | padre |
|---|---|---|---|---|
| article | 2 | Art. 2. L’identificazione degli assicurati | Sono assicurati coloro che al momento del sinistro | part CONDIZIONI DI ASSICURAZIONE |
| article | 3 | Art. 3. Quando comincia il contratto e quanto dura la copertura | La copertura comincia dalle ore 24:00 del giorno i | part CONDIZIONI DI ASSICURAZIONE |
| article | 4 | Art. 4. come e quando si paga il premio? | Il pagamento del premio è annuale. Il premio verrà | part CONDIZIONI DI ASSICURAZIONE |
| article | 5 | Art.5. Regolazione del premio | L’assicurazione vale per le categorie di persone i | part CONDIZIONI DI ASSICURAZIONE |

### pagina 13

| tipo | n. | titolo | inizio del testo | padre |
|---|---|---|---|---|
| article | 23 | Art. 23. Capitali Assicurati, Franchigie |  | part GARANZIE ASSICURATE |
| clause | 23.1 | 23.1. Somme assicurate | Le opzioni indicate corrispondono alle alternative | article Art. 23. Capitali Assicurati, Franchigie |
| table |  | OPZIONE |  | clause 23.1. Somme assicurate |
| clause | 23.2 | 23.2. Franchigie | In caso di Invalidità Permanente da Infortunio son | article Art. 23. Capitali Assicurati, Franchigie |
| article | 24 | Art. 24. Rischio comune | La presente Polizza può formare rischio comune con | part GARANZIE ASSICURATE |

### pagina 15

| tipo | n. | titolo | inizio del testo | padre |
|---|---|---|---|---|
| part |  | NORME IN CASO DI SINISTRO |  | — |
| article | 27 | Art. 27. Cosa fare in caso di sinistro? Quali obblighi ha l’Assicurato? | Entro 15 giorni dalla data del sinistro o dal mome | part NORME IN CASO DI SINISTRO |
| article | 28 | Art. 28. Come ed entro quando avviene il pagamento dell’indennizzo? | Ricevuta la necessaria documentazione (cartelle cl | part NORME IN CASO DI SINISTRO |
| article | 29 | Art. 29. Cosa succede se una controversia è di carattere medico? | Invece di ricorrere al Giudice, di comune accordo  | part NORME IN CASO DI SINISTRO |

## reale_casamia — `input/unseen/reale_casamia.pdf`

### pagina 7

| tipo | n. | titolo | inizio del testo | padre |
|---|---|---|---|---|
| part |  | GLOSSARIO | I termini, il cui significato è riportato di segui | — |
| definition |  | ALBERI AD ALTO FUSTO | Alberi caratterizzati da almeno uno dei seguenti r | part GLOSSARIO |
| definition |  | ANIMALI DOMESTICI | Tutti gli animali posseduti a scopo di affezione e | part GLOSSARIO |
| definition |  | ANNO/PERIODO DI COSTRUZIONE/RISTRUTTURAZIONE INTEGRALE | Anno oppure periodo (es. “dal 1960 al 1969”) in cu | part GLOSSARIO |
| definition |  | ANNUALITÀ ASSICURATIVA | Il periodo compreso tra la data di effetto dell’as | part GLOSSARIO |
| definition |  | APPARECCHIATURE ELETTRONICHE | Personal computer, notebook, tablet, smartphone, f | part GLOSSARIO |
| definition |  | ASSICURATO | La persona protetta dall’assicurazione. Resta inte | part GLOSSARIO |
| definition |  | ASSICURAZIONE | Il presente contratto di assicurazione che si conc | part GLOSSARIO |
| definition |  | ASSISTENZA | Le prestazioni di immediato aiuto che Reale Mutua  | part GLOSSARIO |

### pagina 17

| tipo | n. | titolo | inizio del testo | padre |
|---|---|---|---|---|
| clause | 2.2 | 2.2 PROROGA DELL’ASSICURAZIONE | Qualora nella casella “tacito rinnovo” del modulo  | article 2. DURATA DELLA COPERTURA |
| article | 3 | 3. DISDETTA E RECESSO |  | part NORME COMUNI A TUTTE LE GARANZIE |
| clause | 3.1 | 3.1 DISDETTA DELL’ASSICURAZIONE | È possibile disdire l’assicurazione inviando una l | article 3. DISDETTA E RECESSO |
| clause | 3.2 | 3.2 ASSICURAZIONE CONNESSA A MUTUO O ALTRO CONTRATTO DI FINANZIAMENTO - PREMIO UNICO | Qualora l’assicurazione possegga le seguenti carat | article 3. DISDETTA E RECESSO |

### pagina 23

| tipo | n. | titolo | inizio del testo | padre |
|---|---|---|---|---|
| clause | B | B EVENTI ATMOSFERICI |  | clause 6.3 CONDIZIONI FACOLTATIVE |
| clause | 1 | 1 VENTO E GRANDINE | Reale Mutua indennizza, nei limiti delle somme ass | clause B EVENTI ATMOSFERICI |
