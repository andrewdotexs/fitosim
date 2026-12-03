# La superficie esposta nella forma duale: proposta

*3 dicembre 2026. fitosim 0.47.0 (`83f90bd`). Niente di quello che segue è
nel codice: aspetta una decisione.*

Nella forma duale di fitosim, finché la superficie del substrato è
bagnata, la pianta quasi non conta: il consumo è lo stesso con un Kcb
alto o basso. È emerso scrivendo il paper. Questo documento dice perché
succede, che cosa prescrive la FAO-56, quanto cambia e per quali vasi.

Le scelte di Andrew del 3 dicembre sono già segnate: variante **C**, e la
stima dell'eq. 76 quando la chioma non è misurata. Su questa seconda
scelta la misura dice una cosa che non avevo previsto: vedi il §4.

## 0. Il conteggio in produzione (3 dicembre, dopo la prima stesura)

Andrew ha contato sul database di produzione di The Pot, in sola lettura.

| | Quanti |
|---|---:|
| Vasi attivi | 18 |
| Vasi duali | 0 |
| Specie del catalogo con i tre Kcb | 0 su 370 |
| Substrati del catalogo con REW e TEW | 0 su 21 |

**La forma duale in produzione non si accende mai.** Si accende solo se
la specie ha i tre Kcb e il substrato ha REW e TEW, e il catalogo non ha
né gli uni né gli altri. Tutti i vasi veri girano con il coefficiente
singolo, dove la pianta conta già.

Quindi questa proposta corregge un ramo che oggi nessun vaso percorre.
Resta giusta rispetto alla FAO-56, e non sposta nessun risultato
dell'app. Riempire il catalogo non è un passo ovvio: la tab. 17 della
FAO-56 dà i Kcb delle colture di campo, non delle piante d'appartamento,
e la tab. 19 dà REW e TEW dei suoli minerali, non dei substrati. Senza
una fonte quei valori non entrano.

## 1. Che cosa fa il motore oggi

Il coefficiente di evaporazione è (FAO-56 eq. 71):

    Ke = min( Kr × (Kc max − Kcb),  few × Kc max )

`few` è la frazione di superficie che è insieme esposta e bagnata. In
`science/dual_kc.py` vale `DEFAULT_FEW = 1.0`, e `Pot` non lo passa mai
(`domain/pot.py`, `_current_et_c_dual_kc`). Con la superficie bagnata
`Kr = 1`, quindi `Ke = Kc max − Kcb` e

    Kcb + Ke = Kc max = 1,20

per qualunque pianta. Il motivo scritto nel modulo è che «tutta la
superficie è omogenea ed esposta a ogni irrigazione». Vale per la parte
bagnata (in vaso si bagna tutto, `fw = 1`), non per la parte esposta: una
chioma che copre il vaso fa ombra al substrato.

Anche il bilancio dello strato che evapora è ridotto. La FAO-56 (eq. 77)
divide l'evaporazione per `few`, perché quell'acqua esce solo dalla parte
esposta, che così si asciuga più in fretta. fitosim somma l'evaporazione
tale e quale.

## 2. Che cosa prescrive la FAO-56

Letto sul testo, capitolo 7:

- **eq. 75:** `few = min(1 − fc, fw)`, con `fc` la frazione di suolo
  coperta dalla vegetazione e `fw` quella bagnata.
- **eq. 76:** quando `fc` non è osservata, si stima dal Kcb:
  `fc = [(Kcb − Kc min) / (Kc max − Kc min)]^(1 + 0,5 h)`, con
  `Kc min` = 0,15–0,20 e `h` l'altezza in metri.
- **eq. 77:** nel bilancio di `De` l'evaporazione entra come `E / few`.
- `fc` è limitata fra 0,01 e 1, quindi `few` non scende sotto 0,01.

L'esempio svolto accanto all'eq. 75 è un cotone con `fc = 0,53` irrigato a
pioggia: `few = 0,47`.

## 3. Le tre varianti, misurate

Un vaso da 5,15 L, diametro 22 cm, plastica, pieno sole. Novanta giorni a
ET₀ 5 mm, stadio di fine stagione, REW 9 mm e TEW 22 mm. Il numero è il
rapporto ET/ET₀ della stagione. Lo script è fuori dal repository e usa il
motore così com'è.

- **A:** oggi, `few = 1`.
- **B:** `few` nel tetto di Ke (eq. 71 e 75).
- **C:** B, più `E / few` nel bilancio di De (eq. 77).

**La pianta conta?** Acqua ogni due giorni, Kcb a −20 %, normale e +20 %:

| Copertura misurata | Variante | Kcb −20 % | Normale | Kcb +20 % |
|---|---|---:|---:|---:|
| 0,3 | A | 1,20 | 1,20 | 1,20 |
| 0,3 | C | 0,93 | 1,12 | 1,20 |
| 0,6 | A | 1,20 | 1,20 | 1,20 |
| 0,6 | B | 0,94 | 1,05 | 1,17 |
| 0,6 | C | 0,78 | 0,97 | 1,15 |
| 0,9 | A | 1,20 | 1,20 | 1,20 |
| 0,9 | B | 0,75 | 0,90 | 1,06 |
| 0,9 | C | 0,70 | 0,87 | 1,05 |
| 1,3 | A | 1,20 | 1,20 | 1,38 |
| 1,3 | C | 0,89 | 1,12 | 1,34 |

Con A il risultato è 1,20 dappertutto: è il difetto del paper, riprodotto.
Con C la pianta torna a contare.

**Quanto cambia**, Kcb normale, C rispetto ad A:

| Acqua | Copertura 0,3 | 0,6 | 0,9 | 1,3 |
|---|---:|---:|---:|---:|
| Ogni giorno | −5 % | −19 % | −27 % | −7 % |
| Ogni 2 giorni | −7 % | −19 % | −27 % | −7 % |
| Ogni 5 giorni | −12 % | −18 % | −21 % | −5 % |
| All'allerta | −11 % | −22 % | −27 % | −11 % |

L'effetto più grande è sulla chioma che copre quasi tutto il vaso senza
sporgere. Sopra 1 l'effetto cala, perché lì fitosim amplifica già il Kcb
con il rapporto fra le aree.

## 4. La chioma non misurata: l'eq. 76 cambia poco

Avevo scritto che con l'eq. 76 «ogni vaso duale cambia, anche senza
misura». **La misura dice di no.**

| Acqua | Variante | Kcb −20 % | Normale | Kcb +20 % |
|---|---|---:|---:|---:|
| Ogni 2 giorni | A | 1,20 | 1,20 | 1,20 |
| Ogni 2 giorni | C con eq. 76 | 1,20 | 1,20 | 1,20 |
| Ogni 5 giorni | A | 1,07 | 1,06 | 1,04 |
| Ogni 5 giorni | C con eq. 76 | 1,00 | 1,01 | 1,02 |
| All'allerta | A | 1,19 | 1,19 | 1,18 |
| All'allerta | C con eq. 76 | 1,10 | 1,18 | 1,18 |

Il motivo è nella costruzione dell'eq. 76. Ricava la copertura dal Kcb in
modo che `(1 − fc) × Kc max` resti sopra `Kc max − Kcb`: per Kcb 0,85 dà
`fc = 0,63`, quindi un tetto di 0,44 contro un margine di 0,35. Il tetto
non morde mai. Resta solo l'effetto di `E / few` sulla durata dello stadio
bagnato, che vale qualche punto.

**Questo ridimensiona anche il difetto.** Nell'esempio del cotone la
FAO-56 stessa arriva a `Kcb + Ke = 0,90 + 0,40 = 1,30 = Kc max`. Subito
dopo una bagnatura, per una coltura di campo a copertura media, il
consumo al tetto energetico è il comportamento voluto dalla fonte, non un
errore di fitosim. La differenza nasce quando la copertura **osservata**
è più alta di quella che il Kcb lascerebbe supporre: una pianta in vaso
che copre il suo substrato. È il caso tipico in casa, e la FAO-56 lo
tratta con `fc` misurata.

Conseguenze:

- La correzione agisce sui vasi con la chioma misurata.
- Per gli altri, l'eq. 76 è la scelta coerente con la fonte e costa poco,
  ma non risolve l'insensibilità al Kcb. Per quei vasi il rimedio è
  misurare la chioma, cioè un campo che The Pot ha già.
- Nel paper la frase giusta non è «fitosim sbaglia la forma duale», ma
  «senza la copertura osservata la forma duale, per costruzione, satura al
  tetto energetico dopo ogni bagnatura».

## 5. Che cosa cambierebbe nel codice

- `soil_evaporation_coefficient` riceve `few` dal vaso.
- `update_de` divide l'evaporazione per `few`.
- `Pot` calcola `few = max(0,01, min(1 − fc, 1))`, con `fc` misurata o,
  se manca, dall'eq. 76 con il Kcb del giorno e l'altezza.
- In dormienza il Kcb è quello del suolo nudo, l'eq. 76 dà `fc = 0` e
  `few = 1`: nessun cambiamento.
- La forma a coefficiente singolo non è toccata.

## 6. Che cosa non so ancora

- **Quanti vasi di The Pot sono duali e hanno la chioma misurata.** Sono
  quelli che cambiano. Va contato di là, con l'effetto sui giorni alla
  sete.
- **Il confronto con le sonde.** Un −27 % di ET è grande. Va visto su un
  vaso vero con chioma misurata prima di crederci: se le sonde davano
  ragione al modello di oggi, il difetto è altrove.
- **I test di fitosim** che cambiano numero: li conto con
  l'implementazione.

## 7. Che cosa resta fuori, dichiarato

- **La traspirazione dallo strato superficiale** (`Tew` nell'eq. 77). La
  FAO-56 dice che non è trascurabile con radici sotto 0,5–0,6 m, cioè in
  ogni vaso. Non è in questa proposta.
- **Kc max fisso a 1,20**, senza il termine climatico dell'eq. 72.
- **La copertura efficace** (`fc eff`) al posto di quella zenitale
  nell'eq. 98.
- **Le pareti del vaso:** l'evaporazione laterale della terracotta sta in
  Kp, fuori dalla forma duale.

## 8. Fonti

- Allen, Pereira, Raes, Smith (1998), *Crop evapotranspiration*, FAO
  Irrigation and Drainage Paper 56, capitolo 7: eq. 71, 72, 75, 76, 77,
  lette sul testo in `docs/pdf/FAO-56.pdf`.
- Le misure: script fuori dal repository, sul motore 0.47.0.
