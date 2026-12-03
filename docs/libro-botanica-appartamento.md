# «Botanica da appartamento» e fitosim: che cosa c'è, che cosa manca, dove divergono

*3 dicembre 2026. fitosim 0.49.0 (`efa7435`). Il libro è in
`the-pot/docs/library/`, 271 pagine; le pagine citate sono quelle del
PDF. È sotto diritto d'autore: qui c'è solo parafrasi.*

## 0. In breve

- **Il libro conferma la struttura del modello e non lo contraddice con
  nessun numero.** Dà quasi sempre il verso di un effetto, quasi mai una
  proporzione. Ha una bibliografia di 39 voci, ma non le lega al testo.
- **Le divergenze vere sono fra fitosim e la FAO-56**, non fra fitosim e
  il libro. Leggere il libro ha portato a rileggere la fonte.
- **Tre cose sono già fatte**: le citazioni sbagliate della FAO-56, il
  fattore salino sul sale e non sul secco (0.48.0), le allerte sull'EC
  nello stesso modo (0.49.0).
- **Il concetto mancante che conta di più** è la capacità di contenitore:
  i vasi bassi tengono il 10–20 % d'acqua in più di quanto il catalogo
  dice. Aspetta le pesate dei lisimetri.

## 1. Come è stato fatto

- **Il libro**: letto per intero da cinque lettori, una parte ciascuno,
  ogni pagina, con il confronto contro le note precedenti
  (`botanica-da-appartamento-note/`). Le note sono risultate fedeli nei
  numeri; una quarantina di correzioni minori, quasi tutte deduzioni
  attribuite al libro.
- **La FAO-56**: letti i capitoli 5–9 e 11 sul testo in
  `docs/pdf/FAO-56.pdf`; controllate una per una le 94 righe del codice
  che citano un'equazione.
- **Il motore**: ogni misura è fatta con script fuori dal repository, sul
  motore così com'è.
- **I vasi veri**: sei conteggi sul database di produzione di The Pot,
  lanciati da Andrew in sola lettura.

**Che cosa è verificato di persona** sul testo FAO e sul codice: le
equazioni 19, 54, 71, 75, 76, 77, 80, 83, 84, 89, 91, 98; la regola di p
con i limiti 0,1–0,8; le pp. 201–203 sulla salinità; i valori di tab. 23
per pomodoro e lattuga. **Il resto** viene dai resoconti dei lettori, letti
ma non ricontrollati riga per riga.

## 2. Concetto per concetto

Stato: **c'è**, **in parte**, **manca**, **diverge**.

### Acqua e consumo

| Concetto del libro (pagina) | Modulo di fitosim | Stato |
|---|---|---|
| Dal vaso l'acqua esce per gravità, evaporazione o assorbimento (20) | `science/balance.py` | c'è |
| I fattori del consumo: luce, aria, vento, caldo, foglie, radici, vaso, substrato, sali (106) | `Kp × Ks × Kc × Kn × ET₀` | c'è, tranne la salute delle radici |
| L'acqua trattenuta dipende da substrato e volume, non dai litri versati (102–103) | il secchio, `water_balance_step_mm` | c'è |
| Annaffiatura parziale: bagna a chiazze (102–103) | strato unico | manca |
| Torba e sfagno secchi sono idrofobi: la ricarica resta incompleta (102, 118–119) | l'annaffiatura a fondo riporta a θ_FC | manca |
| Quattro classi di asciutto per tipo di pianta (95–97) | `depletion_fraction` per specie | c'è; il libro non dà numeri |
| Lo stesso secco fa più danni d'estate (95, 143) | p costante | diverge dalla FAO, non dal libro: §3.4 |
| Il materiale del vaso: la terracotta traspira (106) | `science/pot_physics.py`, Kp | c'è; nessun numero dal libro |
| Vaso piccolo e scuro al sole si scalda (95, 175–177) | Kp, colore ed esposizione | in parte: manca la temperatura del substrato |
| Frequenze dell'autore: ogni 10 giorni d'inverno, 6–7 d'estate (75, 107) | — | scenario di controllo |
| Monstera A e B, molta e poca luce (108–111) | — | scenario di controllo, solo per il verso |

### Il contenitore

| Concetto del libro (pagina) | Modulo di fitosim | Stato |
|---|---|---|
| Zona satura sul fondo, che dipende dal substrato più che dal vaso (76, 80) | `science/retention.py`, non collegato | in parte: §4.1 |
| Porosità totale almeno 75–80 %, micropori e macropori (67) | θ_FC, θ_PWP del catalogo | in parte: manca θ a saturazione |
| Strato drenante: effetto percepibile da 10–15 cm (80–81) | `active_depth_fraction`, `retention.py` | in parte: §4.1 |
| Il marciume è mancanza d'ossigeno, non troppa acqua (76–77, 111–112) | Ks ha solo il secco | manca: §4.2 |
| Il substrato invecchia: meno pori nel tempo (68–71) | substrato fisso fino al rinvaso | manca |
| Il terriccio non colonizzato asciuga solo per evaporazione (126) | un secchio solo | manca: §4.3 |
| Più radici, più consumo, nel tempo (106, 111) | Kc per stadio, chioma misurata | manca |
| Vaso senza foro: l'acqua non esce, i sali si accumulano (81, 128) | — | manca; il modello non vale |

### Sottovaso

| Concetto del libro (pagina) | Modulo di fitosim | Stato |
|---|---|---|
| 1–2 cm nel sottovaso d'estate, riassorbiti in poco tempo (97, 107, 144) | `science/saucer.py`, 0.47.0 | c'è; nessuna durata dal libro |
| Mai acqua stagnante come norma (97, 144) | — | manca un avviso di durata |
| Sottovaso tenuto pieno apposta: Dicksonia, Welwitschia (228, 258) | sottovaso con risalita | c'è |
| Subirrigazione: i sali si accumulano nei primi 2–4 cm (104) | i sali risaliti vanno nel vaso intero | diverge: §3.6 |
| Shock osmotico alla prima annaffiatura dall'alto (104–105) | — | manca |

### Sali, EC, pH, concime

| Concetto del libro (pagina) | Modulo di fitosim | Stato |
|---|---|---|
| Troppi sali alzano la pressione osmotica e frenano l'assorbimento (79, 159) | `science/nutrition.py`, Kn | c'è |
| Acqua sotto 0,75 mS/cm gestibile, oltre 2 rischiosa (100) | EC dell'acqua nell'evento | in parte: nessuna soglia sull'acqua |
| EC misurate dall'autore: rubinetto 0,3–0,4; concime 0,5–0,6 (162) | — | dato di controllo |
| Un'annaffiatura abbondante porta via i sali (104) | drenaggio e lisciviazione, `science/fertigation.py` | c'è |
| pH del mix 5,5–6,5; l'alcalinità dell'acqua lo sposta (82, 99–101) | `ph_substrate`, allerta | c'è, come allerta e non nel consumo |
| CSC: trattiene e rilascia (68, 74) | `cec_meq_per_100g` nel tampone del pH | in parte |
| I nutrienti viaggiano con la traspirazione (168) | `daily_uptake` | c'è |
| Microconcimazione: dose sotto l'etichetta, 1–2 volte al mese (161) | piano di concimazione | c'è; il libro non dà EC di bersaglio |
| Lenta cessione: rilascio in 2–6 mesi (73, 161) | `apply_starter_charge` | in parte |

### Luce, temperatura, umidità

| Concetto del libro (pagina) | Modulo di fitosim | Stato |
|---|---|---|
| La luce apre gli stomi e decide il consumo (19, 39–40, 55) | radiazione in Penman-Monteith, in casa dalla 0.43.0 | c'è; non sulla strada con le sole temperature |
| Zone di luce in µmol/m²/s e lux (43) | `science/light.py`, DLI | c'è; scale coerenti: §5 |
| Lux per µmol diverso fra sole e lampada (43, 63) | `LUX_PER_UMOL_DAYLIGHT`, fattore passabile | c'è, dichiarato |
| La luce cala col quadrato della distanza; il diretto no (44–45) | frazione di luce al vaso | in parte: è un dato di The Pot |
| La pianta risponde alla luce con settimane di ritardo (15–16, 54–55) | `light_factor` sul giorno | manca: §4.4 |
| La luce decide quante foglie la pianta mantiene (60) | chioma misurata dall'utente | manca |
| Meno ore di lampada, meno acqua (143) | luce misurata, 0.44.0 | c'è |
| L'umidità regola la perdita, non dà acqua (167–171) | deficit di vapore in Penman-Monteith | c'è |
| Al freddo le radici assorbono meno (175–177) | cancello del freddo solo sui nutrienti | in parte |
| Soglie termiche legate alla durata (175–177) | — | manca |
| Dormienza e riposo delle succulente (95, 239–240) | dormienza = suolo nudo | c'è |

## 3. Le divergenze

Per ciascuna: che cosa dice la fonte, che cosa fa fitosim, il verdetto.

### 3.1 Le citazioni della FAO-56 col numero sbagliato — FATTO

- **Fonte.** Lo scalamento del Kcb con la copertura è l'eq. 98 (cap. 9);
  la 76 stima la copertura dal Kcb. Lo stress salino è la 91; la 83 è
  `RAW = p × TAW`. Il Ks sul Kcb è la 80; la 84 è lo stress idrico.
- **fitosim.** 11 righe su 94 col numero sbagliato, più tre descrizioni
  diverse dal codice.
- **Verdetto.** Errore di documentazione, certo. Corretto in `83f90bd`.
  Nessun calcolo toccato.

### 3.2 Il fattore salino guardava il secco, non il sale — FATTO

- **Fonte.** FAO-56 cap. 8, pp. 201–203: la variazione dell'EC fra due
  irrigazioni non è un fattore di riduzione dell'ET; le eq. 91–92 valgono
  su settimane o mesi; valide fino a soglia + 50/b. Le soglie del
  catalogo sono PourThru, misurate a vaso pieno.
- **fitosim.** Confrontava le soglie con l'EC del momento, che sale
  mentre il vaso si asciuga; pavimento a 0,3.
- **Verdetto.** Aveva ragione la fonte. Sui vasi veri il Kn valeva 1 per
  diciassette su diciotto, quindi l'effetto di oggi era piccolo. Corretto
  con K1 e K2 (0.48.0) e portato alle allerte (0.49.0). Dettagli in
  `docs/proposta_salinita.md`.
- **Resta dichiarato.** Il Kn si applica a ogni passo e a tutto il Kc
  singolo; la FAO lo vuole stagionale e solo sul Kcb.

### 3.3 La superficie esposta nella forma duale — DECISA, NON FATTA

- **Fonte.** FAO-56 eq. 75: `few = min(1 − fc, fw)`; eq. 77:
  l'evaporazione entra nel bilancio come `E / few`.
- **fitosim.** `few = 1` fisso. Con la superficie bagnata il consumo è lo
  stesso per qualunque pianta: 1,20 × ET₀.
- **Verdetto, meno netto di come sembrava.** Con la copertura stimata
  dall'eq. 76 la FAO stessa satura al tetto energetico dopo ogni
  bagnatura. La differenza nasce solo con una copertura misurata alta:
  lì l'ET scende fino al 27 %.
- **Perché aspetta.** In produzione la forma duale non si accende mai: 0
  specie su 370 hanno i Kcb, 0 substrati su 21 hanno REW e TEW. Dettagli
  in `docs/proposta_few.md`.

### 3.4 La frazione di esaurimento non segue la domanda

- **Fonte.** FAO-56 p. 188: `p = p_tabella + 0,04 × (5 − ETc)`, fra 0,1 e
  0,8. La stessa pagina ammette un p costante.
- **Libro.** Lo stesso secco fa più danni d'estate che d'inverno (95,
  143): va nello stesso verso, senza numeri.
- **fitosim.** p costante, dichiarato in `science/substrate.py`.
- **Misurato il 3 dicembre**, vaso da 5,15 L, acqua all'allerta, 120
  giorni. Giorni fra due annaffiature, con p costante e con la regola:

| Caso | ETc | p 0,30 | p 0,50 | p 0,65 |
|---|---:|---|---|---|
| Casa d'inverno, ET₀ 1 mm | 0,9 | 13 → 20 (+50 %) | 20 → 30 (+50 %) | 30 → 40 (+33 %) |
| Casa in primavera, ET₀ 2 mm | 1,8 | 6 → 9 (+46 %) | 11 → 13 (+22 %) | 13 → 17 (+29 %) |
| Balcone mite, ET₀ 4 mm | 3,6 | 3 → 4 (+34 %) | 5 → 6 (+21 %) | 7 → 7 |
| Balcone d'estate, ET₀ 6 mm | 6,0 | 2 → 2 | 3 → 3 | 4 → 4 |
| Estate, chioma larga | 9,6 | 2 → 1 (−50 %) | 2 → 2 | 3 → 2 (−34 %) |

- **Verdetto: non la propongo.** In casa la regola allunga l'intervallo
  del 20–50 %, cioè ritarda l'allerta. Due motivi per lasciarla fuori.
  La regola è tarata su una riserva che finisce al punto di appassimento,
  mentre in fitosim finisce a −10 kPa: il confronto è formale. E dal 20
  settembre (A2) p è un prior che si misura nell'asciugamento del vaso:
  una p osservata porta già dentro la stagione in cui è stata misurata.
  La regola resta utile come spiegazione, se una p misurata d'inverno
  risulta più alta di una misurata d'estate.

### 3.5 La copertura della chioma: forma della 98, usata in altro modo

- **Fonte.** L'eq. 98 parte dal Kcb a piena copertura, usa la copertura
  efficace nell'esponente e tiene Kc min nella formula.
- **fitosim.** Parte dal Kcb o Kc di catalogo, usa la copertura zenitale,
  mette Kc min a zero nel duale, estende sopra 1 fino a 2,5.
- **Verdetto: incerto, e in parte voluto.** L'estensione sopra 1 non è
  nella FAO; il concetto vicino è l'effetto «clothesline», con un tetto
  di 2,5 sul Kc. Per le specie il cui Kc di tabella incorpora già una
  copertura parziale (olivo, agrumi) la copertura conta due volte. Non
  l'ho misurato.

### 3.6 I sali risaliti dal sottovaso non restano in superficie

- **Libro.** Con la subirrigazione l'acqua sale, evapora in superficie e
  lascia i sali nei primi 2–4 cm (104). Nessuna fonte citata.
- **fitosim.** I sali risaliti entrano nel vaso intero (0.47.0, S1).
- **Verdetto.** Il libro descrive un effetto reale che un vaso a strato
  unico non può riprodurre. Non è un errore: è un limite da dichiarare.
  La fonte da leggere è Ferrarezi 2015, in bibliografia.

### 3.7 Che cosa vuol dire «luce buona»

- **Libro.** Una pianta d'appartamento cresce bene fra 20 e 80 µmol/m²/s
  (43): con 12 ore sono 0,9–3,5 mol/m² al giorno. Le 12 ore sono una mia
  ipotesi.
- **fitosim e The Pot.** Il «buono» viene da Purdue HO-238-W, numeri di
  serra: 6 mol/m² al giorno per la luce indiretta. Deciso il 24 novembre,
  con la dichiarazione scritta.
- **Verdetto: non è un errore, è una scelta.** Le due fonti misurano cose
  diverse. La conseguenza: il fattore di luce sull'assorbimento vale 0,18
  a dicembre per un vaso in luce indiretta intensa. Il libro concima
  d'inverno circa la metà, non un quinto. Sbagliare da questo lato è il
  male minore, perché il concime non assorbito diventa sale.

### 3.8 Altre deviazioni dalla FAO-56, non misurate

| Deviazione | FAO-56 | fitosim |
|---|---|---|
| Kc max | eq. 72 col clima; 1,1 con bagnature ogni 1–2 giorni (da ricontrollare) | fisso a 1,20 |
| Correzione climatica di Kc e Kcb | eq. 62, 65, 70 | assente |
| Curva del Kc | interpolazione fra gli stadi, eq. 66 | a gradini |
| Kc iniziale | dalla frequenza di bagnatura, fig. 29 | costante della specie |
| Dormienza nel duale | Kcb = 0 e Kc min = 0, cap. 11 | Kcb = 0,15 |
| Traspirazione dallo strato superficiale | non trascurabile con radici sotto 0,5–0,6 m | assente |
| Resistenza stomatica | 100 s/m è della foglia; quella di massa è `rl / LAI attivo` | la «stomatica» del catalogo entra come resistenza di massa: da controllare |

## 4. I concetti che mancano e cambierebbero un numero

### 4.1 La capacità di contenitore per altezza

- **Che cos'è.** La θ del catalogo a −1 kPa è la capacità di un vaso alto
  20 cm. Una colonna più bassa resta più bagnata.
- **Sui vasi veri.** Colonna = altezza meno bordo e strato.

| Vaso | Colonna | θ_FC di catalogo | Capacità per altezza | Scarto |
|---|---:|---:|---:|---:|
| Pothos | 9 cm | 0,582 | 0,69–0,71 | +18…22 % |
| Fiore di cera | 9,5 cm | 0,329 | 0,43–0,46 | +30…39 % |
| Lattughe | 12 cm | 0,625 | 0,69–0,71 | +10…13 % |
| Stella di Natale | 16 cm | 0,446 | 0,51–0,52 | +14…16 % |
| Sette vasi da 23–29 cm | | | | da −3 a +7 % |

- **Un indizio.** Le sonde delle lattughe leggono 0,656 da settimane,
  sopra lo 0,625 del catalogo. Il conto dà 0,69–0,71. Il verso torna, la
  cifra no.
- **Lo strato drenante.** Il terriccio sopra lo strato è una colonna più
  bassa. La perdita d'acqua è un po' minore di quella che fitosim calcola
  (9 % contro 10 % per 2 cm in un vaso da 20). Il libro e il conto
  concordano sul verso.
- **Che cosa serve.** La θ a saturazione per substrato. Forse si ricava
  dalla densità apparente, che il catalogo ha, e dalla densità delle
  particelle: la norma EN 13041 ha le sezioni giuste, ma non ne ho letto
  la formula.
- **Lavoro.** Medio: la matematica è già in `science/retention.py`.
- **Decisione vigente.** Dal 21 ottobre entra nel bilancio solo dopo le
  pesate. Andrew, 3 dicembre: le pesate si fanno coi lisimetri.

### 4.2 Il lato umido

- **Che cos'è.** L'aria nei pori a vaso pieno. Il libro lega il marciume
  al tempo passato con poco ossigeno, più che alla quantità d'acqua.
- **Sui vasi veri.** Pothos e lattughe hanno fra il 9 e il 13 % d'aria a
  vaso pieno; gli altri fra il 17 e il 36 %.
- **Che cosa serve.** La stessa θ a saturazione del §4.1, e una soglia.
  Il «10 %» che gira in letteratura non l'ho trovato in una fonte
  primaria. La voce da leggere è Evans 2009.
- **Verdetto sulla domanda del compito.** È un indicatore, non uno stress
  sull'ET. Una funzione di riduzione dell'assorbimento dal lato umido
  esiste (Feddes e colleghi, 1978, citata a memoria), ma senza una soglia
  tarata sui substrati resterebbe un numero inventato.
- **Lavoro.** Piccolo, dopo il §4.1.

### 4.3 Il volume non colonizzato dopo un rinvaso

- **Che cos'è.** In un vaso troppo grande il terriccio dove non ci sono
  radici asciuga solo per evaporazione (126). fitosim ha un secchio solo:
  tutto il volume cede acqua alla pianta.
- **Che cosa serve.** La data del rinvaso e la differenza di volume, che
  The Pot ha. Manca una legge di colonizzazione nel tempo: il libro dice
  solo «asciuga in 3–4 giorni = radici in gran parte del volume» (124).
- **Quanto sposta.** Non stimato. Dopo un rinvaso in un vaso più grande di
  4–5 cm il volume nuovo è circa metà del totale: l'ordine di grandezza
  è alto, per qualche mese.
- **Lavoro.** Grande, e senza fonte per la legge. Candidato a un prior
  dichiarato, non a un numero.

### 4.4 La memoria della luce

- **Che cos'è.** La pianta risponde alla luce con settimane di ritardo:
  riguarda la chioma, non l'assorbimento del giorno.
- **Che cosa serve.** Una media delle settimane passate per gli avvisi.
  È un lavoro di The Pot, che oggi media i giorni di previsione.
- **Nel motore.** Niente da cambiare.

### 4.5 Più piccoli

| Concetto | Che cosa servirebbe | Lavoro |
|---|---|---|
| Ricarica incompleta di un substrato torboso molto secco | un'efficienza di riumettazione: nessuna fonte nel libro | medio |
| Avviso di durata per l'acqua nel sottovaso | una soglia in giorni: il libro non la dà | piccolo, senza numero |
| Soglie sull'EC dell'acqua (0,75 e 2,0) | sono del libro, non di una fonte primaria | piccolo, da The Pot |
| Assorbimento d'acqua ridotto al freddo | una curva: il libro dà solo il verso | medio |
| Invecchiamento del substrato | una deriva di θ_FC nel tempo: nessuna fonte | grande |

## 5. Dove libro e modello si confermano a vicenda

- **Le scale della luce.** Le frazioni di luce di fitosim in casa (5 %,
  15 %, 40 % dell'esterno) danno, a Milano, DLI che cadono nelle zone del
  libro: luce indiretta intensa 1,1 a dicembre e 6,8 a giugno, contro
  «benessere» 0,9–3,5 e «crescita sostenuta» 4,3–6,9.
- **L'elenco dei fattori** di p. 106 è, voce per voce, la formula del
  consumo.
- **I nutrienti con la traspirazione** (168): è l'ipotesi di
  `daily_uptake`.
- **L'EC bassa non frena l'acqua**, e il pH agisce sui nutrienti: sono le
  decisioni A3 e A4 di settembre.

## 6. Le proposte

In ordine di utilità. **[D]** = serve un dato o una scelta di Andrew.

| # | Proposta | Stato |
|---|---|---|
| 1 | Citazioni della FAO-56 | fatta, `83f90bd` |
| 2 | Kn sull'EC a capacità di campo, pavimento 0,5 | fatta, 0.48.0 |
| 3 | Allerte sull'EC a capacità di campo | fatta, 0.49.0 |
| 4 | Capacità di contenitore per altezza, con `retention.py` | **[D]** aspetta le pesate dei lisimetri e una fonte per θ a saturazione |
| 5 | Indicatore del lato umido: aria a vaso pieno | dopo la 4; **[D]** la soglia |
| 6 | `few` e `E / few` nella forma duale | decisa (C + eq. 76), in coda: il ramo è spento in produzione |
| 7 | Misurare la regola di p con la domanda | misurata il 3 dicembre: non la propongo (§3.4) |
| 8 | Controllare la resistenza stomatica del catalogo: foglia o massa | da fare, in The Pot |
| 9 | I valori di tab. 23 attribuiti alla FAO: 9,9 e 13 contro 9,0 e 12,0 | **[D]** correggere il commento o le pendenze |
| 10 | Volume non colonizzato dopo il rinvaso | **[D]** serve una legge, o un prior dichiarato |
| 11 | Il refuso per «sottovaso», 16 volte in `science/saucer.py` e 11 nei test | fatta |
| 12 | Un «buono» di luce da casa accanto a quello di serra | ricerca: Sugano 2024 |

Per The Pot, da portare all'altra sessione:

- l'avviso di luce scarsa su una media delle settimane passate;
- `avvisi_sali.py` mostra l'EC del momento accanto a una regola che ora
  guarda l'EC a vaso pieno;
- `soglie_sali.py` cita ancora «eq. 83» per la salinità: è la 91;
- le soglie sull'EC dell'acqua della brocca.

## 7. Che cosa potrebbe entrare nel paper

Solo un elenco: il paper lo scrive un'altra sessione.

- La forma duale satura al tetto energetico dopo ogni bagnatura **per
  costruzione della FAO-56**, quando la copertura è stimata con l'eq. 76.
  Il difetto di fitosim è più stretto: non usa la copertura misurata.
- In produzione la forma duale non si accende: i risultati dei vasi veri
  sono tutti della forma a coefficiente singolo.
- Le equazioni citate: 98 e non 76 per la copertura, 91 e non 83 per la
  salinità, 80 e non 84 per il Ks sul Kcb.
- Il fattore salino usa l'EC a capacità di campo, coerente col metodo
  PourThru; restano dichiarati il passo giornaliero e il coefficiente
  singolo.
- Che cosa la FAO-56 non copre e in un vaso conta: capacità di
  contenitore e falda sospesa, pareti del vaso, sottovaso, interni. Lì il
  modello è fuori dalla fonte per forza, e lo dichiara.
- La capacità di contenitore per altezza come limite noto: +10…20 % sotto
  i 18 cm di colonna.
- Il controllo indipendente sulle scale della luce (§5).

## 8. Fonti

Lette in questa analisi:

- Allen, Pereira, Raes, Smith (1998), *Crop evapotranspiration*, FAO
  Irrigation and Drainage Paper 56.
- «Botanica da appartamento», per intero.
- Il codice di fitosim 0.47.0–0.49.0 e, in sola lettura, quello di The
  Pot.

Citate ma **non lette**, da verificare prima di usarle:

- Dalla bibliografia del libro: Bibbiani e Pardossi 2004, Pardossi 2009,
  Goh e Haynes 1977 (ritenzione); Evans 2009 (ipossia nel contenitore);
  Ferrarezi 2015 (subirrigazione); Sugano 2024 (luce in interni);
  Garcia-Caparros e Lao 2018, Wang 2025, Bernstein 1964 (salinità).
- La norma EN 13041 per la porosità totale.
- Il metodo PourThru (Cavins e colleghi, North Carolina State
  University).
- Feddes e colleghi 1978, per la riduzione dell'assorbimento dal lato
  umido.

Già nel codice, in `science/retention.py`: De Boodt e Verdonck 1972;
Bilderback e Fonteno 1987; Milks, Fonteno e Larson 1989; van Genuchten
1980.
