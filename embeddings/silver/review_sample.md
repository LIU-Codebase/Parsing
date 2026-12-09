# Campione per la revisione del silver degli embeddings

**Etichette**: 5 unità a caso per PDF (seme fisso). Segna l'etichetta principale/secondaria sbagliata o mancante.
**Domande**: tutte le 80, con le unità-risposta. Segna domande ambigue, risposte sbagliate o incomplete, domande troppo vicine alle parole del titolo.
Convenzioni: `silver/README.md`. Etichette possibili: Oggetto_Garanzia, Estensioni, Esclusioni, Limiti_Franchigie, Definizioni, Durata_Recesso, Validita_Temporale, Denuncia_Sinistro, Liquidazione_Danno, Dichiarazioni_Rischio, Premio, Territorialita, Persone_Assicurate, Assistenza, Rivalsa_Surrogazione, Norme_Legali, Vita_Investimento, Altro.

## groupama_protezione_fabbricati (dev) — `input/unseen2/groupama_protezione_fabbricati.pdf`

### Etichette

| unità | p. | titolo | inizio del testo | principale | secondaria |
|---|---|---|---|---|---|
| a3 | 18 | ART. 3 DIMINUZIONE DEL RISCHIO | Nel caso di diminuzione del rischio la Società è tenuta a ridurre il p | Dichiarazioni_Rischio |  |
| a10 | 19 | ART. 10 OBBLIGHI DEL CONTRAENTE NEI CONFRONTI DEGLI ASSICURA | Il Contraente si impegna a consegnare copia delle Condizioni di Assicu | Norme_Legali |  |
| a11 | 19 | ART. 11 ADEGUAMENTO AUTOMATICO DELLE SOMME ASSICURATE E DEI  | L’adeguamento automatico delle somme assicurate e dei premi di cui al  | Premio | Limiti_Franchigie |
| a45 | 41 | ART. 45 MANDATO DEI PERITI | I Periti devono: 1)	 indagare su circostanze, natura, causa e modalità | Liquidazione_Danno |  |
| cc1897 | 56 | ART. 1897 DIMINUZIONE DEL RISCHIO | Se il Contraente comunica all’assicuratore mutamenti che producono una | Dichiarazioni_Rischio | Premio |

### Domande

| id | domanda | risposta (unità, pagina, titolo) |
|---|---|---|
| q1 | Se quando firmo non dico una cosa importante sull'edificio, cosa rischio? | a1 p18 ART. 1 DICHIARAZIONI RELATIVE ALLE CIRCOSTANZE DEL RISC; cc1893 p56 ART. 1893 DICHIARAZIONI INESATTE E RETICENZE SENZA DOLO |
| q2 | Entro quando devo mandare la lettera per non far rinnovare il contratto? | a7 p18 ART. 7 PROROGA E PERIODO DI ASSICURAZIONE |
| q3 | Le tasse sul contratto chi le paga? | a9 p19 ART. 9 ONERI FISCALI |
| q4 | Se un fulmine colpisce il palazzo, il danno viene pagato? | a14 p21 ART. 14 OGGETTO DELL’ASSICURAZIONE |
| q5 | I danni causati durante una guerra o un attentato sono rimborsati? | a15 p22 ART. 15 ESCLUSIONI |
| q6 | Se è la prima volta che mi assicuro, da quando sono coperto? | c16a p23 a) Soggetti che non sono mai stati assicurati:; a16 p22 ART. 16 TERMINI DI CARENZA |
| q7 | Il peso della neve che sfonda il tetto è rimborsato? | cA4 p24 A.4) Sovraccarico di neve |
| q8 | Cosa devo fare appena succede un danno? | a42 p40 ART. 42 OBBLIGHI IN CASO DI SINISTRO |
| q9 | Se non siamo d'accordo sull'importo del danno, chi decide? | a43 p40 ART. 43 PROCEDURA PER LA VALUTAZIONE DEL DANNO |
| q10 | Come calcolate quanto vale l'edificio per il rimborso? | a46 p41 ART. 46 VALORE DELLE COSE ASSICURATE E DETERMINAZIONE D |

## sara_professionista (dev) — `input/unseen/sara_professionista.pdf`

### Etichette

| unità | p. | titolo | inizio del testo | principale | secondaria |
|---|---|---|---|---|---|
| rcl3_asseverazione | 65 | RILASCIO DI ASSEVERAZIONE E VISTO DI CONFORMITÀ | La Polizza è operante anche per la responsabilità civile derivante all | Estensioni | Oggetto_Garanzia |
| rcl5 | 66 | RCL. 5 - Rischi esclusi dall’assicurazione | La garanzia non vale per: Copia per il Cliente (da conservare insieme  | Esclusioni |  |
| rcl6 | 67 | RCL. 6 - Persone non considerate terzi | Non sono considerate terzi: a. il coniuge, i genitori, i figli dell’As | Persone_Assicurate |  |
| sxrc2 | 140 | SXRC. 2 - Obblighi di Sara Assicurazioni in caso di sinistro | Ricevuta la denuncia di sinistro e/o la richiesta di risarcimento del  | Liquidazione_Danno | Denuncia_Sinistro |
| sxinc5 | 141 | SXINC. 5 - Valore delle cose assicurate e determinazione del | 1. La determinazione del danno viene effettuata, separatamente per ogn | Liquidazione_Danno | Limiti_Franchigie |

### Domande

| id | domanda | risposta (unità, pagina, titolo) |
|---|---|---|
| q1 | Se ho un'altra polizza per gli stessi rischi devo dirvelo? | nc2 p59 NC. 2 - Altre assicurazioni |
| q2 | Se la mia attività diventa meno rischiosa pago meno? | nc4 p60 NC. 4 - Diminuzione del rischio |
| q3 | Se pago in ritardo, da quando parte la copertura? | nc5 p60 NC. 5 - Pagamento del premio e decorrenza della garanzi |
| q4 | Come viene ricalcolato a fine anno il premio legato al mio fatturato? | nc7a p61 a. Determinazione del premio; nc7 p61 NC. 7 - Regolazione del premio (valida solo per la gara |
| q5 | La polizza copre gli errori professionali che fanno perdere soldi ai miei clienti? | rcl1 p64 RCL. 1 - Che cosa si assicura; rcl2.1 p64 RCL. 2.1 - Assicurazione responsabilità civile professi |
| q6 | Sono coperto quando faccio il sindaco in una società? | rcl3_sindacale p65 ATTIVITÀ SINDACALE |
| q7 | Le multe date ai miei clienti per colpa mia vengono pagate? | rcl3_sanzioni p66 SANZIONI, MULTE E AMMENDE |
| q8 | Mia moglie o mio figlio possono chiedermi un risarcimento coperto dalla polizza? | rcl6 p67 RCL. 6 - Persone non considerate terzi |
| q9 | Una richiesta di danni per un errore di anni fa è coperta? | rcl7 p67 RCL. 7 - Inizio e termine della garanzia; rcl3_retro p64 INIZIO E TERMINE DELLA GARANZIA (retroattività della ga |
| q10 | Entro quanti giorni devo avvisare l'agenzia se un cliente mi chiede i danni? | sxrc1.1 p140 SXRC. 1.1 - Obblighi dell’Assicurato in caso di sinistr; sxrc1.2 p140 SXRC. 1.2 - Obblighi dell’Assicurato in caso di sinistr |

## verti_multisettore (dev) — `input/unseen2/verti_multisettore.pdf`

### Etichette

| unità | p. | titolo | inizio del testo | principale | secondaria |
|---|---|---|---|---|---|
| a1.13 | 14 | 1.13. Obbligo distruzione di Certificato e Carta Verde | In caso di modifiche al Contratto, la Compagnia può chiedere al Contra | Altro |  |
| c2.2_trasportati | 19 | » Responsabilità civile trasportati | La Polizza copre la Responsabilità civile dei trasportati se procurano | Estensioni | Oggetto_Garanzia |
| a2.7 | 20 | 2.7. Norme per la liquidazione dei danni | Procedura per il Risarcimento del danno Per i Sinistri avvenuti a part | Liquidazione_Danno |  |
| c2.3_gatti | 20 | » Gatti delle nevi con traino | Sono esclusi dalla garanzia i danni derivanti dal traino di barelle co | Estensioni | Esclusioni |
| c2.3_locazione | 20 | » Locazione senza Conducente | Il Contraente dichiara e Verti ne prende atto, che il locatore del Vei | Estensioni | Dichiarazioni_Rischio |

### Domande

| id | domanda | risposta (unità, pagina, titolo) |
|---|---|---|
| q1 | Alla scadenza il contratto si rinnova da solo? | a1.2 p12 1.2. Durata contrattuale |
| q2 | Posso pagare con PayPal o con un bonifico? | a1.3 p12 1.3. Modalità di pagamento del Premio |
| q3 | Se compro un'altra macchina mi tengo la classe bonus malus? | a1.4 p12 1.4. Conservazione della Classe di merito maturata |
| q4 | Cosa succede se non mando i documenti che mi chiedete? | a1.7 p13 1.7. Mancata consegna dei documenti; a1.6 p12 1.6. Consegna e controllo documenti |
| q5 | Posso fermare l'assicurazione per qualche mese se non uso il veicolo? | a1.17 p15 1.17. Sospensione delle garanzie in corso di Polizza |
| q6 | Se vendo l'auto cosa succede al contratto? | a1.19 p15 1.19. Trasferimento di proprietà del Veicolo assicurato; a1.20 p15 1.20. Risoluzione del Contratto |
| q7 | Se chi guida ha bevuto, l'assicurazione poi chiede i soldi a me? | c2.2_ebbrezza p19 » Parziale rinuncia alla Rivalsa in caso di ebbrezza; a2.6 p20 2.6. Esclusioni e Rivalse |
| q8 | In quali Paesi fuori dall'Italia vale l'RC auto? | a2.4 p20 2.4. Estensione territoriale |
| q9 | Per evitare il malus posso restituire io la somma pagata per un incidente? | a2.8 p21 2.8. Facoltà del Contraente di rimborsare l’importo liq |
| q10 | Se il conducente ha la patente scaduta l'assicurazione paga? | c2.2_patente p19 » Guida con patente scaduta o con patente estera non co |

## allianz_periodical4life (dev) — `input/Allianz Periodical4Life.pdf`

### Etichette

| unità | p. | titolo | inizio del testo | principale | secondaria |
|---|---|---|---|---|---|
| a1 | 61 | Art. 1 – Qual è l’Oggetto del tuo Contratto? | 1.1 Allianz Periodical4Life è un Contratto | Vita_Investimento | Oggetto_Garanzia |
| a17 | 65 | Art. 17 – Cosa ottengo in caso di Riscatto totale? | 17.1 La Società paga il Controvalore | Vita_Investimento |  |
| a19 | 65 | Art. 19 – Sono previsti costi in caso di riscatto? | 19.1 E’ prevista una commissione | Vita_Investimento |  |
| a21 | 66 | Art. 21 – Quando termina il Piano? | 21.1 Il Piano ha termine quando | Vita_Investimento | Durata_Recesso |
| a22 | 66 | Art. 22 – Posso richiedere il trasferimento tra Comparti sot | 22.1 Trascorso un mese dalla Data di decorrenza | Vita_Investimento |  |

### Domande

| id | domanda | risposta (unità, pagina, titolo) |
|---|---|---|
| q1 | Dopo aver firmato posso ripensarci e uscire dal contratto? | a10 p62 Art. 10 – Posso recedere dal Contratto? In che modo?; a9 p62 Art. 9 – Posso revocare la Proposta? In che modo? |
| q2 | Posso versare altri soldi dopo il primo versamento? | a12 p63 Art. 12 – Posso versare Premi aggiuntivi? |
| q3 | Come vengono investiti i soldi che verso? | a13 p63 Art. 13 – Come viene investito il Premio? |
| q4 | Posso ritirare tutto il capitale prima della fine e cosa ricevo? | a16 p65 Art. 16 – Posso chiedere il Riscatto? A quali condizion; a17 p65 Art. 17 – Cosa ottengo in caso di Riscatto totale? |
| q5 | Ci sono penali se chiedo indietro i soldi? | a19 p65 Art. 19 – Sono previsti costi in caso di riscatto? |
| q6 | Posso spostare l'investimento da un comparto a un altro? | a22 p66 Art. 22 – Posso richiedere il trasferimento tra Compart; a23 p66 Art. 23 – Come avviene il trasferimento tra Fondi dispo |
| q7 | Le somme della polizza possono essere pignorate dai creditori? | a33 p73 Art. 33 – Possono essere esercitate azioni esecutive su |
| q8 | Quali tasse si pagano su questo contratto? | a36 p73 Art. 36 – A carico di chi sono le tasse e le imposte? |
| q9 | Dopo quanto tempo perdo il diritto di chiedere le somme? | a38 p73 Art. 38 – Entro quanto tempo si prescrivono i diritti d |
| q10 | Quali documenti servono per farsi pagare? | a43 p75 Art. 43 – Quali sono i Documenti richiesti dalla Societ |

## axa_valore_azienda (dev) — `input/unseen/axa_valore_azienda.pdf`

### Etichette

| unità | p. | titolo | inizio del testo | principale | secondaria |
|---|---|---|---|---|---|
| a1.2 | 5 | 1.2 Diritto di recesso | La Contraente ha diritto di recedere dal Contratto entro trenta giorni | Durata_Recesso |  |
| a1.5 | 5 | 1.5 Foro Competente | Per le controversie relative al contratto di assicurazione è competent | Norme_Legali |  |
| a1.6 | 5 | 1.6 Controversie | Le controversie di natura medica sull’indennizzabilità del sinistro, s | Norme_Legali | Liquidazione_Danno |
| a1.7 | 5 | 1.7 Valuta | Gli impegni contrattuali, versamenti e capitale, sono regolati in Euro | Norme_Legali |  |
| a1.9 | 6 | 1.9 Antiriciclaggio | Il Contraente è tenuto a fornire alla Compagnia tutte le informazioni  | Norme_Legali | Altro |

### Domande

| id | domanda | risposta (unità, pagina, titolo) |
|---|---|---|
| q1 | Posso annullare il contratto subito dopo averlo firmato? | a1.2 p5 1.2 Diritto di recesso |
| q2 | Si possono chiedere prestiti sulla polizza? | a1.3 p5 1.3 Riscatto e prestiti |
| q3 | Se c'è una lite sulle conseguenze mediche come si risolve? | a1.6 p5 1.6 Controversie |
| q4 | I premi versati sono tassati? | a1.8 p6 1.8 Regime fiscale |
| q5 | Cosa paga la polizza se un dipendente muore? | a2.1 p7 2.1 Prestazioni assicurate e garanzie offerte |
| q6 | Fino a che età si può restare coperti? | a2.3 p7 2.3 Limiti di Età |
| q7 | Cosa succede se l'azienda non paga in tempo? | c2.5.1 p8 2.5.1 Mancato pagamento del Premio (Risoluzione) |
| q8 | Servono visite mediche per essere coperti? | a3.2 p9 3.2 Accertamenti sanitari degli Assicurati |
| q9 | Se un nuovo dipendente entra a metà anno quanto si paga per lui? | a3.3 p10 3.3 Inclusioni nel corso del periodo assicurativo |
| q10 | Se un solo incidente uccide più dipendenti c'è un tetto al pagamento? | a4.4 p12 4.4 Sinistro che colpisca più teste |

## unisalute_pmi_bronzo (test) — `input/unseen/unisalute_pmi_bronzo.pdf`

### Etichette

| unità | p. | titolo | inizio del testo | principale | secondaria |
|---|---|---|---|---|---|
| a9 | 22 | 9. AGGRAVAMENTO E DIMINUZIONE DEL RISCHIO E VARIAZIONI DELLA | Le circostanze legate al trasferimento della sede operativa o della se | Dichiarazioni_Rischio |  |
| c20.1f | 28 | f) Assistenza infermieristica privata individuale | Assistenza infermieristica privata individuale nel limite di 55 (cinqu | Oggetto_Garanzia | Limiti_Franchigie |
| c20.2 | 28 | 20.2 TRASPORTO SANITARIO | UniSalute rimborsa le spese di trasporto dell’Assicurato in ambulanza, | Oggetto_Garanzia | Limiti_Franchigie |
| c20.4 | 28 | 20.4 PROTESI ED AUSILI ORTOPEDICI | UniSalute rimborsa le spese per l’acquisto, la manutenzione e la ripar | Oggetto_Garanzia | Limiti_Franchigie |
| c20.5 | 29 | 20.5 RIMPATRIO DELLA SALMA | In caso di decesso all’estero durante un Ricovero, UniSalute rimborsa  | Oggetto_Garanzia | Limiti_Franchigie |

### Domande

| id | domanda | risposta (unità, pagina, titolo) |
|---|---|---|
| q1 | Dopo quanto tempo dalla firma sono coperto per una malattia? | a2 p20 2. PERIODI DI CARENZA CONTRATTUALI |
| q2 | Il contratto si rinnova automaticamente? | a3 p21 3. DURATA DELL’ ASSICURAZIONE1 |
| q3 | Come chiedo il rimborso se vado in una clinica non convenzionata? | a34 p46 34. SINISTRI IN STRUTTURE NON CONVENZIONATE CON UNISALU |
| q4 | Devo compilare un questionario sulla mia salute? | a8 p22 8. DICHIARAZIONI RELATIVE ALLE CIRCOSTANZE DEL RISCHIO |
| q5 | Sono rimborsati gli esami fatti prima del ricovero? | c20.1a p27 a) Pre- Ricovero |
| q6 | Le spese di chi mi accompagna in ospedale sono coperte? | c20.1e p27 e) Accompagnatore |
| q7 | L'ambulanza che mi porta in clinica è pagata? | c20.2 p28 20.2 TRASPORTO SANITARIO |
| q8 | Se muoio all'estero durante un ricovero, chi paga il rientro? | c20.5 p29 20.5 RIMPATRIO DELLA SALMA |
| q9 | Se non chiedo rimborsi per il ricovero ricevo una somma al giorno? | c20.7 p30 20.7 INDENNITA’ SOSTITUTIVA CON PRE E POST RICOVERO |
| q10 | Qual è la cifra massima all'anno che mi rimborsate? | c20.8 p30 20.8 MASSIMALE ASSICURATO |

## poste_welfare_infortuni (test) — `input/unseen/poste_welfare_infortuni.pdf`

### Etichette

| unità | p. | titolo | inizio del testo | principale | secondaria |
|---|---|---|---|---|---|
| a11 | 8 | Art. 11. L’assicurazione è stipulata per obbligo di legge? | No. La presente Polizza è stipulata indipendentemente da ogni obbligo  | Norme_Legali |  |
| c20.2 | 11 | 20.2. Rischio ExtraProfessionale | La Società paga un indennizzo all’Assicurato in caso di Infortunio che | Oggetto_Garanzia |  |
| ga1 | 17 | 1) Rischio Volo | L’assicurazione è estesa agli infortuni avvenuti durante i viaggi aere | Estensioni | Oggetto_Garanzia |
| ga2 | 17 | 2) Rischio Guerra | L’assicurazione è estesa agli infortuni derivanti da guerra, dichiarat | Estensioni | Oggetto_Garanzia |
| ga3 | 17 | 3) Anticipo indennizzo | Trascorsi 60 giorni dal termine delle cure mediche relative ad un Info | Estensioni | Liquidazione_Danno |

### Domande

| id | domanda | risposta (unità, pagina, titolo) |
|---|---|---|
| q1 | Chi risulta coperto dalla polizza collettiva al momento dell'incidente? | a2 p7 Art. 2. L’identificazione degli assicurati |
| q2 | Il contratto si rinnova da solo ogni anno? | a3 p7 Art. 3. Quando comincia il contratto e quanto dura la c |
| q3 | Il costo cambia se aumenta il numero dei dipendenti? | a5 p7 Art.5. Regolazione del premio |
| q4 | Dopo aver denunciato un incidente posso disdire? | a8 p8 Art. 8. Dopo un sinistro, si può recedere dal contratto |
| q5 | Se il corpo dell'assicurato non viene ritrovato, la polizza paga? | a19 p11 Art. 19. Morte presunta |
| q6 | Ricevo sia la somma per invalidità sia quella per morte? | a22 p12 Art. 22. È possibile cumulare l’indennizzo in caso di  |
| q7 | Sotto quanti punti di invalidità non viene pagato niente? | c23.2 p13 23.2. Franchigie |
| q8 | Gli infortuni durante una guerra sono coperti? | a25 p14 Art. 25. Che cosa non è assicurato?; ga2 p17 2) Rischio Guerra |
| q9 | Entro quanti giorni devo comunicare l'incidente? | a27 p15 Art. 27. Cosa fare in caso di sinistro? Quali obblighi  |
| q10 | Mi rimborsate le cicatrici che restano dopo un incidente? | ga4 p17 4) Danni estetici |

## reale_casamia (test) — `input/unseen/reale_casamia.pdf`

### Etichette

| unità | p. | titolo | inizio del testo | principale | secondaria |
|---|---|---|---|---|---|
| a6 | 20 | 6. CHE COSA POSSO ASSICURARE |  | Oggetto_Garanzia |  |
| c6.3 | 22 | 6.3 CONDIZIONI FACOLTATIVE | Le Condizioni facoltative della presente Sezione sono operanti solo se | Estensioni |  |
| c6.3A | 22 | A EVENTI SOCIO-POLITICI | Reale Mutua indennizza, nei limiti delle somme assicurate, i danni mat | Estensioni | Oggetto_Garanzia |
| a9 | 31 | 9. TABELLA RIASSUNTIVA DI LIMITI, FRANCHIGIE E/O SCOPERTI |  | Limiti_Franchigie |  |
| a10 | 34 | 10. CHE COSA FARE IN CASO DI SINISTRO |  | Denuncia_Sinistro | Liquidazione_Danno |

### Domande

| id | domanda | risposta (unità, pagina, titolo) |
|---|---|---|
| q1 | Se la mia casa diventa meno rischiosa pagherò meno? | c1.2 p16 1.2 DIMINUZIONE E AGGRAVAMENTO DEL RISCHIO |
| q2 | Da che ora parte la copertura? | c2.1 p16 2.1 DURATA DELLA COPERTURA |
| q3 | Come faccio a non far rinnovare la polizza? | c3.1 p17 3.1 DISDETTA DELL’ASSICURAZIONE |
| q4 | Se la polizza è legata al mutuo e lo chiudo prima, mi restituite una parte dei soldi? | c3.2 p17 3.2 ASSICURAZIONE CONNESSA A MUTUO O ALTRO CONTRATTO DI |
| q5 | Posso pagare a rate? | c4.1 p18 4.1 INFORMAZIONI SUL PREMIO |
| q6 | Sono coperto se un incendio danneggia la casa? | c6.1 p20 6.1 RISCHIO ASSICURATO |
| q7 | Sono in affitto: se provoco un incendio, i danni al proprietario sono coperti? | c6.2 p22 6.2 RISCHIO LOCATIVO DEL FABBRICATO |
| q8 | I danni dei vandali sono coperti? | c6.3A p22 A EVENTI SOCIO-POLITICI |
| q9 | La grandine che rompe le finestre è coperta? | c6.3B1 p23 1 VENTO E GRANDINE |
| q10 | Chi stabilisce quanto vale il danno? | c10.3 p35 10.3 PROCEDURA PER LA VALUTAZIONE DEL DANNO; c10.4 p35 10.4 MANDATO DEI PERITI |
