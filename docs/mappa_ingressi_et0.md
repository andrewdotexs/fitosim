# Gli ingressi dell'evapotraspirazione, da The Pot a fitosim

*1 dicembre 2026. fitosim 0.46.0 (`a287cfb`), The Pot al commit `452f34b4`.
Il lato The Pot è letto dal codice, non modificato.*

Questo documento risponde a tre domande: che cosa entra nelle due formule
dell'evapotraspirazione di fitosim, come ogni ingresso sposta il risultato,
e da quale campo di The Pot arriva, con le unità e le conversioni lungo la
strada. Il §4 fa lo stesso per quello che viene dopo la formula: i
parametri del vaso, della pianta e del substrato.

## 1. Le due formule

**Hargreaves-Samani** (`science/et0.et0_hargreaves_samani`): tre ingressi.

    ET₀ = 0,0023 × (T_media + 17,8) × √(T_max − T_min) × R_a

con R_a, la radiazione extra-atmosferica, calcolata da latitudine e giorno
dell'anno e portata in millimetri d'acqua.

**Penman-Monteith** (`science/et0.compute_et_penman_monteith_physical`):

    ET = [ Δ (R_n − G) + ρc_p (e_s − e_a) / r_a ] / [ Δ + γ (1 + r_s / r_a) ]

Due motori sommati al numeratore — la radiazione netta e l'aria secca mossa
dal vento — e un freno al denominatore. Ha due versioni: quella **standard**
di FAO-56 (`compute_et0_penman_monteith`) usa il prato di riferimento,
r_s = 70 s/m e h = 0,12 m, e dà l'ET₀; quella **fisica** usa la resistenza
stomatica e l'altezza della specie, e dà direttamente l'ET della pianta.

**Chi sceglie.** `science/et0.compute_et`: con umidità, vento e radiazione
netta tutti presenti è Penman-Monteith, fisico se la specie ha r_s e h,
standard altrimenti; se manca anche uno solo dei tre è Hargreaves-Samani.

## 2. Come ogni ingresso sposta il risultato

| Ingresso | In Hargreaves-Samani | In Penman-Monteith |
|---|---|---|
| Temperatura minima e massima | La media entra lineare con uno scarto di 17,8; l'escursione sotto radice, come segnale di cielo sereno | In e_s (esponenziale, media dei due estremi), in Δ, nella densità dell'aria, nell'onda lunga (quarta potenza). Più che lineare |
| Radiazione extra-atmosferica R_a | Proporzionale. È l'unica radiazione della formula | Solo dentro l'onda lunga, per stimare il cielo sereno |
| Radiazione solare misurata R_s | Non entra | Quasi proporzionale nel termine radiativo: R_n = (1 − 0,23) R_s − onda lunga |
| Umidità relativa | Non entra | Inversa: alza e_a e chiude il deficit (e_s − e_a). Con le umidità estreme del giorno e_a segue FAO-56 eq. 17, altrimenti la 19 |
| Vento a 2 m | Non entra | Saturante: abbassa r_a, che sta sia sotto il termine dell'aria sia nel freno |
| Quota | Non entra | Debole: pressione, quindi γ e ρ; e il cielo sereno |
| Resistenza stomatica r_s | Non entra | Inversa, nel freno. Senza il dato, 70 s/m |
| Altezza della coltura h | Non entra | Diretta e debole, attraverso r_a. Senza il dato, 0,12 m |
| Flusso nel suolo G | Non entra | Si sottrae a R_n. Zero sul giorno; calcolato nei blocchi orari |
| Passo di tempo | Solo il giorno | Il giorno o blocchi di ore (FAO-56 eq. 53) |

### Quanto pesa ciascuno

Misurato col motore su un giorno di luglio a Milano (20–31 °C, umidità 55 %,
vento 1,5 m/s a 2 m, radiazione 25 MJ/m², quota 120 m). Le due formule
partono vicine: 5,47 mm Hargreaves-Samani, 5,56 mm Penman-Monteith.

| Variazione | Hargreaves-Samani | Penman-Monteith |
|---|---:|---:|
| Minima e massima +1 °C | +2,3 % | +2,4 % |
| Escursione +2 °C (19–32 invece di 20–31) | +8,7 % | +0,7 % |
| Radiazione solare +10 % | — | +6,2 % |
| Umidità +10 punti | — | −3,8 % |
| Vento +10 % | — | +1,6 % |
| Vento raddoppiato | — | +14,9 % |
| Vento al riparo (× 0,30) | — | −12,6 % |
| Quota +500 m | — | +0,8 % |
| r_s +10 % (versione fisica, 100 s/m e 30 cm) | — | −2,1 % |
| Altezza +10 % (versione fisica) | — | +0,7 % |

La riga dell'escursione dice dove le due formule si separano: per
Hargreaves-Samani due gradi in più fra minima e massima sono quasi il 9 %
d'acqua, per Penman-Monteith meno dell'1 %. È il motivo per cui la prima
sbaglia dove l'escursione non segue il cielo — un balcone riparato, una
stanza.

## 3. Da dove arriva ogni ingresso

The Pot calcola l'evapotraspirazione di un giorno dal dato migliore che ha.
Le strade sono cinque, e ogni giorno ne prende una; la fonte usata è
scritta accanto al numero (`serie_vasi.FONTI_ET0`).

| Strada | Fonte scritta | Quando | Formula | Chi fa il conto |
|---|---|---|---|---|
| A. Le ore della stazione | `stazione` | il giardino ha una stazione Ecowitt e le sue ore hanno umidità, vento e radiazione | Penman-Monteith orario | fitosim, `domain.blocks.et0_for_blocks` |
| B. Le ore di Open-Meteo | `open-meteo:ore` | niente stazione per quel giorno, ma le ore previste sono complete | Penman-Monteith orario | fitosim, come sopra |
| C. La stanza | `stanza` | vaso in casa con un sensore d'aria | Penman-Monteith giornaliero | fitosim, `compute_et`, chiamato da `idrica_service.et0_della_stanza` |
| D. Il giorno di Open-Meteo | `open-meteo`, o `stima` dal giorno più vicino | niente ore complete | Penman-Monteith FAO-56 | **Open-Meteo**: `et0_fao_evapotranspiration`, ripartita sulle ore col profilo del sole |
| E. Le sole temperature | — | non c'è nessuna ET₀, ma ci sono minima e massima | **Hargreaves-Samani** | fitosim, `Pot.apply_step_from_weather` |

Con l'aria misurata nella zona del vaso (`zona`), temperatura e umidità di
A e B vengono da quel sensore e il resto dalla stazione o dalla previsione.

**Hargreaves-Samani in The Pot è l'ultima spiaggia.** Sulla strada E il
`WeatherDay` porta anche umidità e vento, ma senza radiazione il selettore
li ignora. La usa anche il lettore della calibrazione, quando alla stazione
manca un sensore, e lo dice.

### 3.1 La mappa campo per campo

`sensori` sono le righe di `measurements` col nome del parametro; `Giorno` e
`Ora` sono le strutture di `services/previsione.py`; `Giornata` (aria) è di
`services/aria.py`.

| Ingresso del motore | Unità nel motore | Strada | Campo di The Pot | Unità all'origine | Conversione |
|---|---|---|---|---|---|
| Temperatura del blocco | °C | A | sensori `air_temperature_c` | °C | i campioni del blocco, `weather_blocks_from_samples` |
| | | B | `Ora.temperatura_c` ← `temperature_2m` | °C | media dei due istantanei agli estremi dell'ora |
| Minima e massima del giorno | °C | C | `Giornata.t_min`, `.t_max` | °C | estremi delle letture del sensore d'aria |
| | | E | `Giorno.minima_c`, `.massima_c` ← `temperature_2m_min`, `_max` | °C | nessuna |
| Umidità relativa | frazione 0–1 | A | sensori `air_humidity` | frazione | stretta fra 0 e 1 |
| | | B | `Ora.umidita_pct` ← `relative_humidity_2m` | % | ÷ 100, media dei due estremi |
| | | C | `Giornata.umidita` | frazione | media del giorno |
| Umidità minima e massima | frazione | lettore | sensori `air_humidity` | frazione | minimo e massimo del giorno |
| | | storico | `Giorno.umidita_min_pct`, `_max_pct` ← `relative_humidity_2m_min`, `_max` | % | ÷ 100 |
| Vento a 2 m | m/s | A | sensori `wind_speed_m_s` | m/s | altezza della stazione presa per 2 m: nessuna correzione; × riparo del vaso |
| | | B | `Ora.vento_m_s` ← `wind_speed_10m` | m/s a 10 m (chiesto con `wind_speed_unit=ms`) | FAO-56 eq. 47, × 0,748; × riparo del vaso |
| | | C | costante `DEFAULT_INDOOR_WIND_M_S` | 0,5 m/s | nessuna; il riparo non si applica |
| Radiazione solare del blocco | MJ/m² nel blocco | A | sensori `custom:solar_w_m2` | W/m² | integrata nel blocco |
| | | B | `Ora.radiazione_w_m2` ← `shortwave_radiation` | W/m², media dell'ora che finisce a quell'istante | × 3600 ÷ 10⁶, presa dall'ora dopo |
| Radiazione netta del giorno in casa | MJ/m²/giorno | C | `Giorno.radiazione_mj` ← `shortwave_radiation_sum`, o la stazione | MJ/m²/giorno, fuori casa | × frazione della luce del vaso (0,40 / 0,15 / 0,05) × 0,77; senza, il numero fisso del livello |
| Latitudine | gradi | tutte | `Garden.location_lat` | gradi | in casa, 45° se manca |
| Longitudine e fuso | gradi, ore | A, B | `Garden.location_lon`, il fuso del giardino | gradi | ora civile standard, senza l'ora legale |
| Quota | m | tutte | `Garden.location_altitude_m` | m | se manca: 0 nei blocchi, 100 in casa |
| Giorno dell'anno | 1–366 | tutte | la data del passo | — | `day_of_year` |
| Resistenza stomatica | s/m | A, B, C | `Species.stomatal_resistance_s_m` | s/m | nessuna |
| Altezza della coltura | m | A, B, C | `Species.canopy_height_m`, o l'altezza misurata della pianta nel vaso | m, cm | la misura del vaso vince; cm ÷ 100 |
| Riparo dal vento | fattore | A, B | `Pot.shelter_level` | riparato / normale / esposto | 0,30 / 1,00 / 1,20 sul vento |
| ET₀ già fatta | mm/giorno | D | `Giorno.et0_mm` ← `et0_fao_evapotranspiration` | mm/giorno | nessuna; le ore col profilo del sole |

### 3.2 Dopo la formula

Il numero che esce non è ancora il consumo del vaso.

- **La versione fisica si riporta a ET₀.** Se la specie ha r_s e altezza,
  Penman-Monteith dà già l'ET della pianta; il bilancio la moltiplicherebbe
  ancora per il coefficiente colturale, quindi The Pot la divide per il Kc
  dello stadio (strade A, B, C).
- **In casa la luce si conta una volta.** Sulla strada C l'ET₀ si divide
  anche per il fattore di esposizione del vaso, perché la luce è già nella
  radiazione della stanza.
- **Poi il vaso.** ET del vaso = Kp × Ks × Kc × Kn × ET₀: il contenitore e
  l'esposizione, lo stress idrico, la coltura con la sua chioma, la
  nutrizione. I parametri di ciascuno sono nel §4.

## 4. Dopo la formula: i parametri del vaso

Il consumo del vaso è `ET_vaso = Kp × Ks × Kc × Kn × ET₀`, e il bilancio lo
applica alla riserva. I quattro coefficienti si moltiplicano, quindi ogni
parametro di Kp, Kc e Kn agisce in modo proporzionale sul consumo. Ks è il
solo che dipende dallo stato del vaso, e crea una retroazione: meno acqua,
meno consumo.

### 4.1 Kp, il vaso come oggetto

`Kp = materiale × colore × esposizione`.

| Parametro | Come agisce | Valori | Campo di The Pot |
|---|---|---|---|
| Materiale | Proporzionale | plastica 1,00; ceramica smaltata 0,98; terracotta 1,30; legno 1,10; metallo 1,05 | `pot_material` (slug); uno slug sconosciuto si decide con `breathable`: terracotta o plastica |
| Fattore del materiale | Proporzionale; quando c'è, sostituisce la riga sopra | numero libero | `material_factor` del catalogo dei materiali |
| Colore | Proporzionale | chiaro 0,95; medio 1,00; scuro 1,10 | `pot_color` |
| Esposizione al sole | Proporzionale | pieno sole 1,00; mezz'ombra 0,70; ombra 0,45 | `light_exposure` del vaso, altrimenti `light_level` della specie |
| Riparo dal vento | Non entra in Kp: scala il vento dentro Penman-Monteith | riparato 0,30; normale 1,00; esposto 1,20 | `shelter_level` |

In casa l'esposizione non si conta due volte: l'ET₀ della stanza è già
divisa per questo fattore (§3.2).

### 4.2 Ks, lo stress idrico

| Parametro | Come agisce | Valori | Campo di The Pot |
|---|---|---|---|
| Stato della riserva θ | A soglia: 1 sopra `θ_FC − RAW`, poi lineare fino a 0 a θ_PWP | `Ks = (θ − θ_PWP) / (TAW − RAW)` | `state_mm`, o la lettura della sonda |
| Capacità di campo θ_FC | Fissa il pieno e l'acqua disponibile `TAW = θ_FC − θ_PWP` | dal substrato | `theta_fc` |
| Punto di appassimento θ_PWP | Fissa il fondo; sotto, Ks = 0 | dal substrato, a −10 kPa | `theta_pwp` |
| Frazione di esaurimento p | Sposta la soglia: `RAW = p × TAW`. Con p alta lo stress parte più tardi | 0,5 quando manca | `depletion_fraction` della specie, corretta dalla tipologia (`cure_della_tipologia.esaurimento`) |

### 4.3 Kc, la pianta

| Parametro | Come agisce | Valori | Campo di The Pot |
|---|---|---|---|
| Kc di stadio | Proporzionale | limite di plausibilità 2,50 | `kc_initial`, `kc_mid`, `kc_late` |
| Data di impianto | Sceglie lo stadio | | `planting_date` |
| Dormienza | Sostituisce il Kc con quello del suolo nudo | Kc 0,20; Kcb 0,15 | lo stato della pianta |
| Larghezza della chioma | Copertura `fc = π(w/2)² / area della bocca`: quadratica nella larghezza, inversa nell'area | sotto 1 riduce il Kc, sopra 1 lo amplifica fino a 2,5 | `canopy_width_cm` ÷ 100 |
| Altezza della chioma | Esponente della copertura parziale: `min(1, 2fc, fc^(1/(1+h)))`. Con una pianta alta la copertura parziale pesa meno | la chioma, altrimenti la pianta, altrimenti la specie | `canopy_height_cm`, `plant_height_cm`, `canopy_height_m` della specie |
| Kcb di stadio | Proporzionale sulla sola traspirazione, nel Kc duale | facoltativi | `kcb_initial`, `kcb_mid`, `kcb_late` |
| REW e TEW | A soglia sull'evaporazione dalla superficie: piena fino a REW, poi cala fino a zero a TEW | mm | `rew_mm`, `tew_mm` del substrato |
| Resistenza stomatica | Solo nella versione fisica: inversa, dentro la formula (§2) | s/m | `stomatal_resistance_s_m` |

Una chioma non misurata (`fc` assente) lascia il Kc di stadio com'è.

### 4.4 Kn, la salinità

| Parametro | Come agisce | Valori | Campo di The Pot |
|---|---|---|---|
| EC del substrato | A soglia: 1 fino al massimo ottimale, poi rampa lineare in discesa | pavimento 0,3 | da `salt_mass_meq` e dall'acqua nel vaso |
| EC massima ottimale | Il punto dove parte la rampa | | `ec_optimal_max` della specie |
| Pendenza | La ripidità della rampa | 12 % per mS/cm, o quella della specie | `ec_stress_slope_pct_per_mscm` |
| EC minima, pH | Non entrano in Kn: danno solo allerte | tolleranza del pH 0,3 | `ec_optimal_min`, `ph_optimal_min`/`max`, `ph_substrate` |

Sotto l'EC minima non c'è penalità sull'acqua, per scelta: la carenza è un
segnale per concimare, non un freno alla traspirazione. Una specie senza
intervallo di EC ha Kn = 1.

### 4.5 La geometria e il bilancio

I millimetri sono litri divisi per l'area della bocca. Diametro e volume
non cambiano l'ET in millimetri: cambiano quanti litri vale e quanti giorni
dura la riserva.

| Parametro | Come agisce | Valori | Campo di The Pot |
|---|---|---|---|
| Volume di terriccio | Proporzionale sulla riserva in litri, non sull'ET | | `geometria_vaso.terriccio_del_vaso()`, altrimenti `pot_volume_l` |
| Diametro, larghezza, forma | L'area della bocca, quadratica nel diametro: converte i millimetri in litri e fa da denominatore alla copertura | | `pot_diameter_cm`, `pot_width_cm`, `pot_shape` |
| Profondità attiva | La parte del substrato non occupata dallo strato drenante: proporzionale sulla riserva utile | 1,0 | non passato, ed è giusto: `terriccio_del_vaso()` toglie già il drenaggio dai litri |
| Esposizione alla pioggia | Proporzionale sulla pioggia che entra | 0 in casa; altrimenti il campo, o 1,0 | `rainfall_exposure`, `location` |
| Sottovaso | Una seconda riserva, con risalita capillare ed evaporazione propria | spento | sempre `None` |
| Limiti del bilancio | Sopra `θ_FC × profondità` l'acqua drena; a `θ_PWP × profondità` il flusso si ferma | allerta a `(θ_FC − RAW) × profondità` | derivati da substrato e specie |

### 4.6 Tre cose che questa tabella fa notare

- **La larghezza della chioma è il parametro più sensibile.** Entra al
  quadrato, e in un vaso piccolo una pianta larga porta `fc` sopra 1: un
  errore del 10 % sulla misura vale circa il 20 % sul consumo.
- **Il sottovaso è modellato in fitosim e spento in The Pot.** Un vaso che
  lo ha davvero tiene una riserva che il modello non vede.
- **La profondità attiva resta al default, a ragione.** È lo strato
  drenante, non la profondità delle radici, e The Pot lo toglie già dai
  litri di terriccio. Passarla lo conterebbe due volte. (Corretto il 1°
  dicembre: la prima stesura parlava di radici.)

La forma esatta della riduzione dell'evaporazione nel Kc duale e i fattori
di tipologia sulla `p` non sono riportati qui con i loro numeri: stanno in
`science/dual_kc.py` e in `cure_della_tipologia` di The Pot.

## 5. Tre cose notate leggendo

Non sono difetti accertati: sono punti dove la mappa mostra una differenza
fra le strade, da guardare quando serve.

1. **La quota mancante vale 0 nei blocchi e 100 m in casa.** L'effetto è
   piccolo (+0,8 % per 500 m), ma le due strade non partono dallo stesso
   numero.
2. **Il vento giornaliero di Open-Meteo è la massima a 10 m**
   (`wind_speed_10m_max`). Oggi non entra in nessuna formula, perché sulla
   strada E manca la radiazione e si usa Hargreaves-Samani. Se un giorno
   quella strada ricevesse la radiazione, il selettore passerebbe a
   Penman-Monteith con una raffica a dieci metri al posto di una media a
   due.
3. **L'altezza dell'anemometro della stazione è presa per 2 m.** Va bene
   per una stazione su un balcone; il lettore della calibrazione ha
   l'opzione per dirne un'altra, il passo dell'app no.

## 6. Dove guardare nel codice

| Cosa | Dove |
|---|---|
| Le due formule e il selettore | fitosim `science/et0.py` |
| La radiazione netta, giornaliera e oraria | fitosim `science/radiation.py` |
| L'ET₀ dei blocchi orari | fitosim `domain/blocks.py`, `et0_for_blocks` |
| La radiazione in casa | fitosim `science/indoor.py` |
| Il riparo e l'esposizione del vaso | fitosim `science/pot_physics.py` |
| Lo stress idrico e i limiti del bilancio | fitosim `science/balance.py` |
| La copertura della chioma e il Kc duale | fitosim `science/canopy.py`, `science/dual_kc.py` |
| La salinità | fitosim `science/nutrition.py`, `salinity_factor` |
| Le ore di un giorno e la scelta della fonte | The Pot `services/blocchi.py`, `Orario.giornata` |
| La cascata del consumo di un giorno | The Pot `services/idrica_service.py`, `_consumo`, `_ore_del_posto`, `_un_giorno` |
| L'ET₀ della stanza | The Pot `services/idrica_service.py`, `et0_della_stanza` |
| Che cosa si chiede a Open-Meteo | The Pot `services/previsione.py` |
| La stazione | The Pot `services/stazione.py` |
| Il vaso, la specie e il giardino verso il motore | The Pot `services/fitosim_adapter.py` |
