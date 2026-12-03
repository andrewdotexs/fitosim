# Il fattore salino Kn: su quale EC, e su quanta ET

*3 dicembre 2026. fitosim 0.47.0 (`83f90bd`). Niente di quello che segue è
nel codice: aspetta una decisione.*

**Deciso e fatto il 3 dicembre 2026 (0.48.0).** Andrew ha scelto K1 e K2
dopo il conto dei Kn sui vasi veri (§4-bis). K3 resta fuori. Il testo
sotto è la proposta com'era.

Il Kn riduce l'ET quando l'EC del substrato supera il massimo della
specie. La forma viene dalla FAO-56, eq. 91. Rileggendo la fonte sono
emerse quattro condizioni che fitosim non rispetta. Questo documento dice
quali, quanto pesano sui vasi veri e che cosa propongo.

Non riapre le decisioni di settembre: il pH resta fuori dal Kn (A3), la
pendenza resta per specie o per gruppo (A4), l'EC bassa non penalizza.

## 1. Che cosa fa il motore oggi

`Pot._current_kn` passa a `nutritional_factor` l'EC della soluzione al
contenuto d'acqua del momento: i sali del vaso divisi per l'acqua che c'è
adesso. Il fattore vale 1 fino al massimo della specie, poi scende della
pendenza per ogni mS/cm, fino a un pavimento di 0,3.

Nel coefficiente singolo moltiplica tutto:

    ET = Kp × Ks × Kc × Kn × ET₀

Nella forma duale sta solo sul Kcb, come nella FAO. Ma la forma duale in
produzione non si accende mai (`docs/proposta_few.md`, §0): tutti i vasi
veri usano il coefficiente singolo.

## 2. Che cosa dice la FAO-56

Letto sul testo, capitolo 8, pp. 201–203.

| Condizione della FAO-56 | fitosim |
|---|---|
| Il fattore salino va applicato **solo con la forma duale**. Con irrigazioni frequenti l'evaporazione dalla superficie compensa la traspirazione ridotta, e l'ET totale cambia poco | Lo applica a tutto il Kc singolo, evaporazione compresa |
| Le eq. 91 e 92 descrivono un effetto **su settimane o mesi**, e non sono fatte per i singoli giorni | Lo calcola a ogni passo |
| La **variazione dell'EC fra due irrigazioni** di norma non risulta un fattore di riduzione dell'ET | Usa l'EC che sale mentre il vaso si asciuga |
| Validità fino a **soglia + 50/b**, cioè un fattore di circa 0,5 | Pavimento a 0,3 |
| L'EC è quella dell'**estratto di saturazione**, media sulla zona radicale | Soglie PourThru del catalogo, divise per 1,5 nella pendenza |

Sull'ultima riga fitosim ha una traduzione dichiarata e con fonte
(e-GRO). Le altre quattro sono deviazioni.

## 3. Il punto che pesa: due EC prese in condizioni diverse

Le soglie del catalogo sono EC PourThru. Il metodo PourThru misura il
percolato di un vaso annaffiato a fondo e lasciato sgocciolare, cioè a
capacità di contenitore (Cavins e colleghi, North Carolina State
University, 2000: fonte citata a memoria, da rileggere prima di metterla
nel codice).

Il Kn confronta quelle soglie con l'EC del momento. A vaso mezzo asciutto
la stessa massa di sali sta in meno acqua, e l'EC è più alta. Il fattore
scende senza che nel vaso sia entrato un grammo di sale in più. È proprio
la variazione fra due irrigazioni che la FAO dice di non contare.

## 4. I vasi veri

Contati da Andrew sul database di produzione, 3 dicembre, in sola
lettura. `EC a CC` sono i sali del vaso nell'acqua a capacità di campo;
`EC ora` è quella che il Kn usa oggi.

| Vaso | Sali (meq) | EC a CC | EC ora | Rapporto |
|---|---:|---:|---:|---:|
| Stella di Natale (grande) | 71,9 | 1,29 | 2,02 | 1,6 |
| Tradescanzia | 31,7 | 1,23 | 1,81 | 1,5 |
| Ficus Elastica | 225,9 | 1,09 | 1,51 | 1,4 |
| Ficus Benjamina (grande) | 232,2 | 1,04 | 1,41 | 1,4 |
| Fiore di cera | 6,8 | 0,95 | 2,13 | 2,2 |
| Pothos | 6,6 | 0,93 | 0,96 | 1,0 |
| Ficus Benjamina 3 | 42,4 | 0,74 | 0,94 | 1,3 |
| Corona di spine | 24,4 | 0,72 | 1,03 | 1,4 |
| Stella di Natale | 10,0 | 0,69 | 0,78 | 1,1 |
| Sansevieria 1 e 2 | 74,5 | 0,65 | 0,86 | 1,3 |
| Oleandro | 44,2 | 0,38 | 0,45 | 1,2 |
| Basilico, lattughe, rosmarini | 0–12 | 0,00–0,34 | 0,00–0,43 | |

Gli intervalli del catalogo hanno massimi fra 0,8 e 3,0 mS/cm secondo il
profilo; per le tropicali il gruppo dà 2,0.

Che cosa si legge:

- **A capacità di campo nessun vaso supera 1,3 mS/cm.** Di sale ce n'è
  poco. I vasi sono giovani nel modello, o ben gestiti.
- **L'EC del momento arriva a 2,0–2,1** su due vasi: la Stella di Natale
  grande e il Fiore di cera. Sono al limite o sopra un massimo di 2,0.
- **Il Fiore di cera è il caso che spiega tutto.** Ha 6,8 meq di sali, il
  meno salato fra i vasi in casa, e l'EC più alta del momento: è solo
  molto asciutto. Se il suo massimo è sotto 2,1, oggi il Kn gli toglie ET
  per un sale che non c'è.

Il massimo di ogni vaso viene dal profilo nutritivo, che The Pot calcola
in Python: dalla query non lo vedo. Il conto esatto di quanti vasi hanno
oggi Kn sotto 1 va fatto di là.

## 4-bis. Il Kn dei vasi veri, prima e dopo

Calcolato sul database di produzione con il massimo e la pendenza che The
Pot passa al motore (dalla scheda, o dal profilo nutritivo).

| | Vasi |
|---|---:|
| Kn = 1,00 oggi | 17 su 18 |
| Kn sotto 1 oggi | 1: il Fiore di cera, 0,98 |
| Kn sotto 1 con K1 e K2 | 0 |

Il Fiore di cera ha un massimo di 2,0 mS/cm, un'EC del momento di 2,13 e
un'EC a capacità di campo di 0,95. Con K1 torna a 1,00.

Quindi oggi la correzione non sposta quasi nulla. Serve a far scattare il
Kn per il sale e non per il secco quando i vasi avranno accumulato sali.

## 5. Una misura sintetica, con i suoi limiti

Un vaso da 5,15 L, 180 giorni, acqua all'allerta, concime una bagnatura
su tre, con l'acqua misurata dall'autore di «Botanica da appartamento»
(rubinetto 0,35, concime 0,6 mS/cm), senza lisciviazione.

| Massimo della specie | Oggi | Con l'EC a CC | Kn spento |
|---|---:|---:|---:|
| 1,5 mS/cm | 0,71 | 0,75 | 0,90 |
| 2,6 mS/cm | 0,78 | 0,82 | 0,90 |
| 3,5 mS/cm | 0,82 | 0,86 | 0,90 |

I numeri sono il rapporto ET/ET₀ della stagione. **Lo scenario esagera:**
non ha un piano di concimazione, quindi la pianta non assorbe sali, e
senza drenaggio non ne esce nessuno. In sei mesi l'EC a capacità di campo
arriva a 5 mS/cm, quattro volte quella dei vasi veri. Serve a vedere il
verso e l'ordine di grandezza delle varianti, non a predire.

## 6. Le varianti

**K1, l'EC riportata alla capacità di campo (la consiglio).** Il Kn usa i
sali del vaso divisi per l'acqua a θ_FC. Confronta due grandezze prese
nella stessa condizione, toglie la variazione fra due irrigazioni e rende
il Kn un segnale lento, che cambia solo quando i sali entrano o escono.
Nella misura sintetica vale da 4 a 6 punti di ET. Sui vasi veri di oggi
porta il Kn a 1 quasi dappertutto.

**K2, K1 più il pavimento a 0,5.** Rispetta il limite di validità della
FAO. Oggi non toccherebbe nessun vaso vero: nessuno è così salato.

**K3, il Kn solo sulla traspirazione.** Nel coefficiente singolo il
fattore agirebbe su una quota del Kc e non su tutto, per avvicinare la
regola «solo con la forma duale». Serve la quota di traspirazione, che in
`science/nutrients.py` vale 0,85 e non ha una fonte: aggiungerei un
numero senza fonte per correggerne un altro. La sconsiglio per ora.

**K0, resta così.** Si dichiarano le quattro deviazioni nel modulo.

K1 e K2 si sommano. Propongo K1 subito e K2 insieme, perché costa una
riga e chiude una deviazione.

## 7. Che cosa cambierebbe nel codice

- `Pot._current_kn` passa l'EC a capacità di campo. Serve una proprietà
  nuova, `ec_at_field_capacity_mscm`.
- `Pot.ec_substrate_mscm` resta com'è: è l'EC del momento, quella che una
  sonda nel vaso legge e che le allerte usano.
- Con K2, `KN_MIN_DEFAULT` passa da 0,3 a 0,5.
- Il docstring di `science/nutrition.py` dichiara le condizioni della FAO
  che restano non rispettate: il passo giornaliero e il coefficiente
  singolo.

## 8. Che cosa non so

- **Quanti vasi veri hanno oggi il Kn sotto 1**, e di quanto. Serve il
  massimo per profilo, che sta nel codice di The Pot.
- **Le allerte sull'EC.** Usano l'EC del momento o le soglie PourThru
  nello stesso modo? Se sì, hanno lo stesso difetto e avvisano per un
  vaso asciutto. È da guardare in `domain/alerts.py` e in The Pot.
- **La sonda.** Le WH52 misurano l'EC nel vaso al contenuto d'acqua del
  momento. Il confronto fra sonda e modello resta sull'EC del momento:
  K1 non lo tocca.

## 8-bis. Le allerte (deciso e fatto il 3 dicembre, 0.49.0)

La seconda domanda del §8 ha avuto risposta: sì, le tre allerte sull'EC
confrontavano l'EC del momento con le soglie PourThru.

- `check_ec_too_high` poteva scattare per un vaso asciutto.
- `check_ec_too_low` e `check_fertilization_due` potevano sparire mentre
  il vaso si asciugava, e ricomparire dopo l'annaffiatura.

Andrew ha scelto di portarle tutte e tre all'EC a capacità di campo, la
stessa del Kn. Il messaggio dell'allerta ora dice «EC a vaso pieno».

Sui vasi veri del 3 dicembre cambiano due avvisi, salvo quelli che The
Pot già tace per i vasi con un piano di concimazione:

| Vaso | EC ora | EC a CC | Prima | Dopo |
|---|---:|---:|---|---|
| Fiore di cera (min 1,0) | 2,13 | 0,95 | nessuno | da concimare |
| Stella di Natale (min 1,0) | 0,78 | 0,69 | da concimare | EC troppo bassa |

The Pot usa le tre regole in `services/avvisi_sali.py` e accanto mostra
`ec_substrate_mscm`, l'EC del momento: dopo questa modifica il numero
mostrato e la regola guardano due grandezze diverse. Va allineato di là.

## 9. Due cose trovate nello stesso giro

- `science/nutrition.py` attribuisce alla tab. 23 della FAO-56 pomodoro
  9,9 e lattuga 13 %/(dS/m). Nella tabella ho letto 9,0 e 12,0. Da quei
  due numeri vengono le pendenze 6,3 e 8,7 citate per le ortive. Con i
  valori della tabella sarebbero 5,7 e 8,0. La pendenza del gruppo
  «ortive» nel catalogo di The Pot è 9, una mediana: lo scarto è piccolo,
  ma la fonte dichiarata non torna.
- Lo stesso commento sta in `the-pot/src/the_pot/services/soglie_sali.py`,
  dove cita ancora «eq. 83» per la salinità. È l'eq. 91.

## 10. Fonti

- Allen, Pereira, Raes, Smith (1998), FAO Irrigation and Drainage Paper
  56, capitolo 8, pp. 201–203 e tab. 23: lette sul testo.
- Il conteggio sui vasi: database di produzione di The Pot, 3 dicembre
  2026.
- Il metodo PourThru: citato a memoria, da rileggere.
