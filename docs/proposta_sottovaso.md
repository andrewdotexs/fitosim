# Il sottovaso: proposta

*1 dicembre 2026. fitosim 0.46.0 (`dde8ae7`). Risponde alla richiesta di
The Pot dello stesso giorno (`the-pot/docs/sottovaso-e-profondita-attiva.md`).
Niente di quello che segue è nel codice: aspetta una decisione.*

**Deciso e fatto il 1° dicembre 2026 (0.47.0).** Andrew ha scelto S1 (il
serbatoio mescolato) e T1 (il giorno parziale); la richiesta 1 non aveva
alternative. Il testo sotto è la proposta com'era. Quello che serve a The
Pot per usarla è nel §8, in fondo.

The Pot vuole accendere il sottovaso per i vasi in cui l'acqua resta, e
chiede tre cose al motore. Le ho verificate sul codice e misurate con un
prototipo fuori dal repository: sono vere tutte e tre. Questo documento
dice che cosa cambierebbe, con quali alternative, e che cosa resta aperto.

## 1. Lo stato di oggi, verificato

**Il drenaggio degli eventi non arriva al sottovaso.** Il sottovaso lo
riempie solo `_balance_substep`, con il drenaggio del secchio.
`apply_fertigation_step` calcola il drenaggio, lo toglie dal vaso e non
lo consegna a nessuno; `apply_rainfall_step`, `apply_step` e
`apply_step_blocks` passano da lì. Un vaso da 5,15 L a 45 mm, sottovaso da
14,6 mm, 1,5 L d'acqua:

| Strada | Drenati | Nel sottovaso |
|---|---:|---:|
| `apply_fertigation_step` | 30,27 mm | 0,00 mm |
| `apply_balance_step(water_input_mm=…)` | 30,27 mm | 14,60 mm |

La stessa acqua, due sottovasi diversi. The Pot usa la prima strada per
l'app e la seconda per la console di calibrazione.

**I sali del drenaggio spariscono, e la risalita è acqua pura.** Il
drenaggio di un evento porta via sali e nutrienti in proporzione; quello
che risale dal sottovaso non ne riporta. Con la sola richiesta 1, un vaso
col sottovaso si dilava più di uno senza (§3).

**I blocchi di riempimento non sono neutri.** `apply_step_blocks` vuole
il giorno intero, e The Pot riempie le ore fuori dal tratto con blocchi a
ET₀ zero. La risalita però conta le ore, non l'ET₀. Stesso vaso, 10 mm
nel sottovaso, 2,75 mm di ET₀ fra le 7 e le 18:

| | Vaso | Sottovaso |
|---|---:|---:|
| Giorno intero | 46,60 mm | 4,68 mm |
| Spezzato alle 8 | 48,88 mm | 2,41 mm |
| Spezzato alle 12 | 49,16 mm | 2,12 mm |
| Spezzato alle 20 | 49,64 mm | 1,65 mm |

I numeri non sono quelli di The Pot perché il vaso di prova è un altro,
ma l'effetto è lo stesso: ogni tratto in più fa risalire un giorno
d'acqua in più.

## 2. Richiesta 1: il drenaggio degli eventi nel sottovaso

Qui non vedo alternative: è una dimenticanza, non una scelta. Con
`saucer_capacity_mm` non `None`, il drenaggio di un evento entra in
`saucer_state_mm` fino all'orlo e il resto trabocca, con la stessa regola
del bilancio. Una funzione sola fa il lavoro per le due strade.

`FertigationResult` guadagna due campi: `saucer_in_mm` e
`saucer_overflow_mm`, a zero quando il sottovaso non c'è.

**Il criterio di The Pot vale esattamente solo a ET₀ zero.** Le due
strade hanno un ordine diverso da sempre, anche senza sottovaso: l'evento
entra prima dell'ET, mentre il bilancio fa `ingresso − ET` in un colpo
solo e drena di meno. Col prototipo, 1 L d'acqua:

| ET₀ del passo | Evento: vaso / sottovaso | Bilancio: vaso / sottovaso |
|---|---|---|
| 0 mm | 54,19 / 14,60 | 54,19 / 14,60 |
| 4 mm, giorno intero | 50,39 / 13,00 | 54,19 / 13,32 |

Lo scarto è al più l'ET del passo. In un blocco di un'ora è un decimo di
millimetro. Non propongo di toccare l'ordine: è il comportamento di
sempre e cambiarlo sposterebbe tutti i vasi, non solo quelli col
sottovaso.

## 3. Richiesta 2: sali e nutrienti nel sottovaso

Sessanta giorni, 0,6 L a EC 1,5 ogni tre giorni, ET₀ 4 mm, sottovaso da
14,6 mm. Entrano 180 meq di sali, più i 20 iniziali.

| Variante | EC finale | Sali nel vaso | Nel sottovaso | Usciti | Kn | Giorni in allerta |
|---|---:|---:|---:|---:|---:|---:|
| Senza sottovaso | 3,98 | 68,9 | — | 131,1 | 0,74 | 9 |
| Sottovaso, motore di oggi | 3,98 | 68,9 | 0 | 131,1 | 0,74 | 9 |
| Solo richiesta 1: acqua pura | 2,42 | 44,9 | 0 | 155,1 | 0,93 | 0 |
| Richieste 1 e 2: coi sali | 5,22 | 100,2 | 22,9 | 76,9 | 0,59 | 0 |
| Coi sali, sottovaso da 40 mm | 4,92 | 94,1 | 84,2 | 21,7 | 0,63 | 0 |

La terza riga è il motivo per cui la richiesta 2 è bloccante: con l'acqua
che torna e i sali no, il sottovaso diventa una macchina per dilavare.
L'EC scende a 2,42 e il Kn sale, il contrario di quello che succede
davvero. La quarta riga conserva la massa: 100,2 + 22,9 + 76,9 = 200.

### Le due varianti

**S1, serbatoio mescolato (la consiglio).** Il sottovaso è un secondo
serbatoio con la sua massa di sali e i suoi tre pool di nutrienti.

- Il drenaggio di un evento ci porta i sali e i nutrienti che ha tolto
  al vaso.
- Il trabocco porta via sali in proporzione all'acqua che esce, alla
  concentrazione del sottovaso dopo il mescolamento.
- L'evaporazione toglie solo acqua, quindi concentra.
- La risalita porta nel vaso sali e nutrienti in proporzione all'acqua
  che sale.
- Un sottovaso asciutto tiene i sali come crosta: tornano in soluzione
  alla prima acqua che arriva.

**S0, solo acqua.** Si fa la richiesta 1 e si dichiara che il sottovaso
dilava. Costa meno e dà il risultato sbagliato nella direzione sbagliata:
la escluderei.

### I campi nuovi di S1

Stato del vaso, come `saucer_state_mm`, validati nel costruttore (mai
negativi):

- `saucer_salt_mass_meq`
- `saucer_nutrient_n_mg`, `saucer_nutrient_p_mg`, `saucer_nutrient_k_mg`

`FertigationResult` guadagna anche `saucer_salt_in_meq` e
`saucer_salt_overflow_meq`.

### Le semplificazioni, dichiarate

- **Mescolamento completo.** Il trabocco esce alla concentrazione media.
  In realtà esce prima l'acqua vecchia o prima la nuova, a seconda di
  come è fatto il piattino. Non ho una fonte per scegliere.
- **Il pH non si muove con la risalita.** L'acqua che sale era soluzione
  del substrato poco prima.
- **Il nitrato sale come gli altri.** Il di più del nitrato nel
  dilavamento resta dov'è, sulla discesa.
- **Il drenaggio del bilancio non porta sali.** La strada
  `apply_balance_step(water_input_mm=…)` non ha chimica oggi, con o senza
  sottovaso: l'acqua drenata esce pulita. Resta così. Vuol dire che la
  console di calibrazione e l'app danno lo stesso sottovaso d'acqua ma
  non gli stessi sali. Se serve allinearle è un punto a parte.

## 4. Richiesta 3: i blocchi di un tratto

**T1, il giorno parziale (la consiglio).** `apply_balance_blocks` e
`apply_step_blocks` accettano `whole_day=False`: i blocchi devono essere
contigui e stare fra 0 e 24, ma non coprire tutto il giorno. The Pot
passa solo le ore del tratto e toglie i blocchi di riempimento. Il
default resta il giorno intero, quindi nessun chiamante di oggi cambia.

**T2, il blocco fermo.** `BalanceBlock` guadagna un segnale «fermo» che
salta risalita ed evaporazione del sottovaso. The Pot tiene i suoi
riempimenti e li marca. Funziona, ma lascia nel motore un blocco che
finge di esistere.

Con T1 il criterio di The Pot è esatto, non approssimato: la sequenza dei
sottopassi è la stessa. Misurato chiamando i sottopassi dei soli tratti:
46,60 e 4,68 con il taglio alle 8, alle 12 e alle 20, uguale al giorno
intero.

Due dettagli di T1:

- **I nutrienti.** Il passo dei nutrienti gira una volta per chiamata.
  L'assorbimento è proporzionale alla traspirazione, quindi la somma sui
  tratti dà quella del giorno. Fa eccezione il caso in cui il serbatoio
  si svuota a metà, dove conta l'ordine.
- **`alert_hour`.** Oggi vale 0 se il giorno comincia già sotto la
  soglia. Con un tratto diventa l'ora d'inizio del primo blocco.

## 5. I punti non bloccanti

**4. I coefficienti 0,4.** Vero: `saucer_capillary_rate` e
`saucer_evap_coef` non hanno una fonte, e gli intervalli nel modulo
(0,2–0,6 e 0,3–0,5) nemmeno. Con l'implementazione scrivo nel docstring
che sono valori di partenza non misurati. La quarta cella del lisimetro è
il posto giusto per misurarli. Fino ad allora ogni numero che esce da un
vaso col sottovaso porta questa incertezza.

**5. La mappa.** Avevate ragione voi: `active_depth_fraction` è lo strato
drenante, non le radici. Ho corretto §4.5 e §4.6 della mappa. Lasciarla a
1,0 in The Pot è giusto, perché `terriccio_del_vaso` toglie già il
drenaggio dai litri.

**6. Il fondo saturo.** Una θ di 0,656 sopra una capacità di campo di
0,625 per 35 giorni non è un errore della sonda: è un vaso che sta con i
piedi nell'acqua. La capacità di campo di un contenitore dipende
dall'altezza della colonna sopra il piano dell'acqua libera, e il
sottovaso pieno alza quel piano. La matematica è in `science/retention.py`,
che per decisione del 21 ottobre non è collegata al bilancio finché non
ci sono le pesate. Il secchio si ferma a θ_FC per costruzione. Farlo
salire fino alla saturazione col sottovaso pieno vuol dire scegliere θ_s
e la forma della curva: è la stessa decisione rimandata, e la terrei
insieme a quella. Lo segno fra i punti aperti.

## 6. Che cosa cambia per chi usa il motore

- **The Pot oggi:** niente, finché passa `saucer_capacity_mm=None`. Lo ha
  misurato: 0,0000 mm.
- **I test di fitosim:** quelli che mettono insieme sottovaso ed eventi
  cambieranno numero. Li conto e li riporto con l'implementazione.
- **The Pot dopo:** salva all'alba i quattro campi nuovi con
  `saucer_state_mm`, e chiama i blocchi con `whole_day=False` al posto
  dei riempimenti.

La versione sarebbe la 0.47.0.

## 7. Che cosa resta aperto

- I due coefficienti 0,4, da misurare.
- Il fondo saturo, con `retention.py`.
- I sali sul drenaggio della strada senza chimica.
- Il mescolamento del trabocco.

## 8. Com'è fatta, per chi la usa (0.47.0)

**Lo stato da salvare.** Con `saucer_state_mm`, quattro campi nuovi di
`Pot`, tutti a zero per default e mai negativi:

| Campo | Unità |
|---|---|
| `saucer_salt_mass_meq` | meq |
| `saucer_nutrient_n_mg`, `saucer_nutrient_p_mg`, `saucer_nutrient_k_mg` | mg |

`Pot.saucer_nutrient_pools` li dà insieme come `NutrientAmounts`.

**L'esito di un evento.** `FertigationResult` (irrigazione e pioggia) ha
`saucer_in_mm`, `saucer_overflow_mm`, `saucer_salt_in_meq` e
`saucer_salt_overflow_meq`. Valgono zero senza sottovaso.
`saucer_in_mm + saucer_overflow_mm` è `water_drained_mm`.

**Il tratto.** `apply_step_blocks(..., whole_day=False)` e
`apply_balance_blocks(..., whole_day=False)` accettano blocchi contigui
dentro 0–24 che non coprono il giorno. Tre cose da sapere:

- gli eventi di un'ora fuori dal tratto non si applicano: si possono
  passare gli eventi del giorno a ogni tratto, entrano una volta sola;
- `alert_hour` è l'ora d'inizio del tratto se si parte già sotto la
  soglia;
- il passo dei nutrienti gira a ogni chiamata, con la traspirazione del
  tratto.

**Che cosa non è cambiato.** Senza sottovaso (`saucer_capacity_mm=None`)
nessun numero si muove: i 1 150 test di prima passano tutti senza una
modifica. I test nuovi sono 16, in `tests/test_saucer_chemistry.py`, uno
per criterio.
