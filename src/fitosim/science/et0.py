"""
Evapotraspirazione di riferimento ET₀ con due formule complementari:
Hargreaves-Samani (formula di backup) e Penman-Monteith FAO-56 (formula
di riferimento internazionale, in versione standard e in versione fisica
con resistenza stomatica della specie).

ET₀ è l'evapotraspirazione giornaliera di una coltura di riferimento
ipotetica e standardizzata (prato verde, 12 cm di altezza, resistenza
stomatica 70 s/m, albedo 0.23, ben irrigato, vasta estensione). Dipende
soltanto dalle condizioni meteorologiche del sito ed è la "domanda
atmosferica" comune a tutte le piante in quel luogo. L'evapotraspirazione
effettiva di una specie specifica si ottiene moltiplicando ET₀ per il
coefficiente colturale Kc di quella specie nel suo stadio fenologico
corrente: ET_c = Kc × ET₀.

Le due formule che il modulo implementa servono casi d'uso diversi e si
completano a vicenda. Hargreaves-Samani (1985) è la via d'ingresso più
semplice: richiede soltanto temperature min/max del giorno e la radiazione
extra-atmosferica R_a (che calcoliamo in `fitosim.science.radiation`).
È meno accurata di Penman-Monteith in climi ventilati, ma ha l'enorme
vantaggio di non richiedere dati di vento e umidità, che nelle stazioni
domestiche sono spesso mancanti, rumorosi o di qualità non chiara. FAO-56
stessa la raccomanda come fallback quando non si dispone di dati meteo
completi.

Penman-Monteith FAO-56 è invece il riferimento internazionale per il
calcolo accurato di ET₀ quando hai a disposizione i quattro ingredienti
meteo completi: temperatura, umidità relativa, velocità del vento e
radiazione netta. Combina un termine "radiativo" (l'energia disponibile)
e un termine "aerodinamico" (la capacità dell'aria di trasportare via il
vapore) modulati dalla pendenza della curva di pressione di vapore e dalla
costante psicrometrica. Il modulo espone due varianti: la versione
standard FAO-56 che assume i parametri della coltura di riferimento (rs=70
s/m, h=12 cm), e la versione fisica che applica direttamente la formula
alla specie reale usando la sua resistenza stomatica e altezza colturale.
Quest'ultima è più accurata in condizioni anomale e per specie che
deviano dalla coltura di riferimento (succulente, perenni legnose).

Il trucco intellettuale di Hargreaves-Samani è usare l'escursione termica
giornaliera (T_max − T_min) come proxy di tre variabili normalmente
misurate separatamente — radiazione netta, nuvolosità e umidità
atmosferica — sfruttando il fatto che giornate limpide e secche hanno
grande escursione mentre giornate nuvolose e umide ne hanno poca.
Penman-Monteith fa l'opposto: misura tutto esplicitamente e arriva a una
stima fisicamente fondata.

Riferimenti:
    Hargreaves, G. H., & Samani, Z. A. (1985). Reference crop
    evapotranspiration from temperature. Applied Engineering in
    Agriculture, 1(2), 96-99.

    Allen, R. G., Pereira, L. S., Raes, D., & Smith, M. (1998). Crop
    evapotranspiration: Guidelines for computing crop water requirements.
    FAO Irrigation and Drainage Paper 56. Food and Agriculture
    Organization of the United Nations, Rome.
"""

import math
from dataclasses import dataclass
from enum import Enum

from fitosim.science.radiation import extraterrestrial_radiation

# Calore latente di vaporizzazione dell'acqua, riferito a circa 20 °C,
# in MJ/kg. Poiché 1 kg di acqua distribuita come film uniforme su 1 m²
# di superficie corrisponde a uno spessore di 1 mm (l'acqua ha densità
# 1000 kg/m³), questa costante si legge equivalentemente come
# MJ/(m² · mm): l'energia necessaria a evaporare uno strato di 1 mm
# d'acqua da 1 m². È la "chiave di conversione" tra linguaggio energetico
# (MJ/m²) e linguaggio idrologico (mm), in cui il bilancio idrico si
# esprime naturalmente.
LATENT_HEAT_VAPORIZATION = 2.45  # MJ / kg  (≡ MJ / (m² × mm))


def mj_per_m2_to_mm_water(radiation_mj: float) -> float:
    """
    Converte un flusso di energia in MJ/m²/giorno nel suo "equivalente
    in acqua" espresso in mm/giorno.

    Significato fisico: "se tutta questa energia fosse spesa per
    vaporizzare acqua, quanta ne evaporerebbe, misurata come spessore
    uniforme del film evaporato?". È una conversione lineare attraverso
    il calore latente di vaporizzazione, e permette di sommare
    direttamente radiazione, precipitazione e irrigazione nel bilancio
    idrico giornaliero.

    Esempio: 24.5 MJ/m² ↔ 10 mm d'acqua evaporabili.
    """
    return radiation_mj / LATENT_HEAT_VAPORIZATION


# =====================================================================
#  Helper di base del Penman-Monteith (FAO-56 capitoli 3 e 4).
#
#  Le sei funzioni che seguono sono i mattoni elementari che la formula
#  di Penman-Monteith compone insieme. Le esponiamo come funzioni
#  pubbliche perché sono utili anche fuori dal contesto di Penman-Monteith
#  (per esempio per fare diagnostica del modello, o per confrontare i
#  numeri della tua stazione meteo coi valori di letteratura), e perché
#  testarle separatamente è il modo più solido di assicurare la
#  correttezza della formula complessiva.
# =====================================================================


def saturation_vapor_pressure(temperature_c: float) -> float:
    """
    Pressione di vapore saturo es alla temperatura specificata, in kPa.

    Significato fisico: la quantità massima di vapore acqueo che l'aria
    può contenere a quella temperatura prima che il vapore in eccesso
    cominci a condensare. Cresce esponenzialmente con la temperatura
    (raddoppia ogni circa 10 °C) ed è il riferimento contro cui si
    misurano umidità relativa e umidità attuale: l'aria al 50% di
    umidità relativa contiene metà del vapore saturo possibile a quella
    temperatura.

    Formula (FAO-56 equazione 11), correlazione di Tetens-Murray:

        es = 0.6108 × exp(17.27 × T / (T + 237.3))

    dove T è in °C ed es esce in kPa. La forma esponenziale riflette la
    relazione di Clausius-Clapeyron tra temperatura e tensione di vapore.

    Valori tipici: a 0 °C, es ≈ 0.611 kPa; a 20 °C, es ≈ 2.339 kPa; a
    40 °C, es ≈ 7.384 kPa. La crescita molto rapida con la temperatura
    è la ragione fisica per cui le piante traspirano molto più
    intensamente in giornate calde anche se l'umidità relativa è la
    stessa: il deficit di pressione di vapore (es − ea) è molto più
    grande perché es cresce esponenzialmente.
    """
    return 0.6108 * math.exp(17.27 * temperature_c / (temperature_c + 237.3))


def slope_vapor_pressure(temperature_c: float) -> float:
    """
    Pendenza Δ della curva di pressione di vapore saturo alla temperatura
    specificata, in kPa/°C.

    Significato fisico: di quanto aumenta la pressione di vapore saturo
    se la temperatura sale di un grado. È la derivata di es rispetto a T
    e compare nel Penman-Monteith come "peso" del termine radiativo:
    quando Δ è grande (cioè quando es cambia rapidamente con T) anche
    una piccola variazione di temperatura indotta dalla radiazione
    solare produce una grande variazione del deficit di vapore, e quindi
    favorisce un'evaporazione più rapida.

    Formula (FAO-56 equazione 13):

        Δ = 4098 × es / (T + 237.3)²

    derivata analiticamente dall'espressione di Tetens-Murray per es.

    Valori tipici: a 0 °C, Δ ≈ 0.044 kPa/°C; a 20 °C, Δ ≈ 0.145 kPa/°C;
    a 40 °C, Δ ≈ 0.358 kPa/°C. Cresce con la temperatura per la stessa
    ragione esponenziale di es.
    """
    es = saturation_vapor_pressure(temperature_c)
    return 4098.0 * es / (temperature_c + 237.3) ** 2


def actual_vapor_pressure(
    temperature_c: float, humidity_relative: float,
) -> float:
    """
    Pressione di vapore attuale ea dell'aria, in kPa.

    Significato fisico: la quantità di vapore acqueo effettivamente
    presente nell'aria. È sempre minore o uguale alla pressione di
    vapore saturo es alla stessa temperatura (uguale solo a saturazione,
    100% di umidità relativa). Il deficit es − ea è il "motore" del
    termine aerodinamico del Penman-Monteith: aria secca (deficit
    grande) tira via vapore dalla foglia rapidamente; aria satura
    (deficit zero) blocca l'evaporazione.

    Formula (FAO-56 equazione 54, la forma a una temperatura sola
    che la FAO dà per i passi orari; la 19, giornaliera sugli
    estremi, è `actual_vapor_pressure_from_mean`): per un'umidità
    relativa e una temperatura dello stesso momento,

        ea = (RH / 100) × es(T)

    Per simulazioni più accurate la pubblicazione FAO-56 raccomanda di
    usare l'umidità relativa massima e minima della giornata, ma per
    fitosim — che lavora con dati medi forniti dalla stazione domestica
    — questa formulazione è sufficiente.

    Parametri
    ---------
    humidity_relative : float
        Umidità relativa come frazione tra 0 e 1 (NON percentuale).
        Esempio: 65% di umidità si esprime come 0.65.

    Solleva
    -------
    ValueError
        Se humidity_relative è fuori dall'intervallo [0, 1].
    """
    if not 0.0 <= humidity_relative <= 1.0:
        raise ValueError(
            f"humidity_relative ({humidity_relative}) deve essere una "
            f"frazione tra 0 e 1 (per il 65% passa 0.65, non 65)."
        )
    return humidity_relative * saturation_vapor_pressure(temperature_c)


def mean_saturation_vapor_pressure(t_min: float, t_max: float) -> float:
    """
    Pressione di vapore a saturazione media del giorno e_s, in kPa: la
    media di e°(T_max) ed e°(T_min) (FAO-56 eq. 12).

    Perché non e°(T_media): e° cresce in modo esponenziale con la
    temperatura, quindi la media delle due e° sta sopra la e° della
    temperatura media, e FAO-56 (cap. 3) avverte che usare T_media
    sottostima e_s, il deficit di vapore e l'ET₀. Fino ad A9 (2026-10-21)
    le due Penman-Monteith giornaliere usavano e°(T_media): misurato
    sulle settimane dell'esempio delle stagioni valeva l'1–3 % di ET₀ in
    meno, e la differenza cresce con l'escursione termica del giorno.
    """
    if t_min > t_max:
        raise ValueError(f"t_min ({t_min}) non può superare t_max ({t_max}).")
    return (saturation_vapor_pressure(t_max) + saturation_vapor_pressure(t_min)) / 2.0


def actual_vapor_pressure_from_extremes(
    t_min: float, t_max: float, humidity_min: float, humidity_max: float,
) -> float:
    """
    Pressione di vapore attuale e_a dalle umidità estreme del giorno
    (FAO-56 eq. 17): e_a = [e°(T_min)·UR_max + e°(T_max)·UR_min] / 2.

    L'umidità relativa massima si ha all'alba, con la temperatura
    minima; la minima nel primo pomeriggio, con la massima. Le due
    coppie danno la stessa e_a vista da due momenti diversi, e la media
    è la stima che FAO-56 preferisce quando una stazione registra gli
    estremi. Le umidità sono frazioni 0..1.
    """
    if t_min > t_max:
        raise ValueError(f"t_min ({t_min}) non può superare t_max ({t_max}).")
    for nome, valore in (("humidity_min", humidity_min), ("humidity_max", humidity_max)):
        if not 0.0 <= valore <= 1.0:
            raise ValueError(f"{nome} ({valore}) deve essere una frazione tra 0 e 1.")
    if humidity_min > humidity_max:
        raise ValueError(
            f"humidity_min ({humidity_min}) non può superare humidity_max ({humidity_max})."
        )
    return (
        saturation_vapor_pressure(t_min) * humidity_max
        + saturation_vapor_pressure(t_max) * humidity_min
    ) / 2.0


def actual_vapor_pressure_from_mean(
    t_min: float, t_max: float, humidity_relative: float,
) -> float:
    """
    Pressione di vapore attuale e_a dall'umidità relativa media del
    giorno (FAO-56 eq. 19): e_a = UR_media · e_s, con e_s dall'eq. 12.
    È la strada quando la stazione dà una sola umidità per il giorno.
    """
    if not 0.0 <= humidity_relative <= 1.0:
        raise ValueError(
            f"humidity_relative ({humidity_relative}) deve essere una "
            f"frazione tra 0 e 1 (per il 65% passa 0.65, non 65)."
        )
    return humidity_relative * mean_saturation_vapor_pressure(t_min, t_max)


def daily_vapor_pressures(
    t_min: float,
    t_max: float,
    humidity_relative: float,
    humidity_min: float | None = None,
    humidity_max: float | None = None,
) -> tuple[float, float]:
    """
    (e_s, e_a) di un giorno dai suoi estremi (A9): e_s dall'eq. 12;
    e_a dall'eq. 17 quando ci sono le due umidità estreme, altrimenti
    dall'eq. 19 con la media. È la coppia che entra nel Penman-Monteith
    giornaliero e nella radiazione netta: chi calcola R_n prima del
    selettore la prende da qui, così le due parlano la stessa lingua.
    Le umidità estreme vanno insieme: una sola è un errore.
    """
    if (humidity_min is None) != (humidity_max is None):
        raise ValueError("humidity_min e humidity_max vanno date insieme, o nessuna delle due.")
    e_s = mean_saturation_vapor_pressure(t_min, t_max)
    if humidity_min is not None and humidity_max is not None:
        return e_s, actual_vapor_pressure_from_extremes(t_min, t_max, humidity_min, humidity_max)
    return e_s, actual_vapor_pressure_from_mean(t_min, t_max, humidity_relative)


def atmospheric_pressure(elevation_m: float) -> float:
    """
    Pressione atmosferica P alla quota specificata, in kPa.

    Significato fisico: la pressione esercitata dall'aria sopra la
    superficie. Cala con la quota perché c'è meno aria sopra. Compare
    nel Penman-Monteith attraverso la costante psicrometrica γ, che è
    proporzionale a P: a quote più alte la stessa quantità di vapore
    produce un effetto psicrometrico minore, perché l'aria è più rarefatta.

    Formula (FAO-56 equazione 7), modello atmosferico standard
    semplificato:

        P = 101.3 × ((293 - 0.0065 × z) / 293)^5.26

    dove z è la quota in metri sul livello del mare. È una buona
    approssimazione fino a circa 3000 m.

    Valori tipici: P ≈ 101.3 kPa al livello del mare; P ≈ 99.4 kPa a
    150 m (Milano); P ≈ 89.9 kPa a 1000 m; P ≈ 79.5 kPa a 2000 m. Per
    il giardinaggio domestico italiano la variazione di P è piccola
    (qualche percento) ma vale la pena modellarla per accuratezza.
    """
    return 101.3 * ((293.0 - 0.0065 * elevation_m) / 293.0) ** 5.26


def psychrometric_constant(atmospheric_pressure_kpa: float) -> float:
    """
    Costante psicrometrica γ alla pressione atmosferica specificata, in
    kPa/°C.

    Significato fisico: il "tasso di scambio" tra il termine radiativo
    e il termine aerodinamico nel Penman-Monteith. Combina il calore
    specifico dell'aria, la pressione atmosferica, il rapporto dei pesi
    molecolari di vapore e aria secca, e il calore latente di
    vaporizzazione. Il nome "psicrometrica" deriva dallo psicrometro,
    lo strumento storicamente usato per misurare l'umidità dell'aria
    per via termica (un termometro a bulbo bagnato + uno secco).

    Formula (FAO-56 equazione 8):

        γ = (cp × P) / (ε × λ)

    dove cp = 1.013 × 10⁻³ MJ/(kg·°C) è il calore specifico dell'aria
    a pressione costante, ε = 0.622 è il rapporto dei pesi molecolari
    H₂O/aria, λ = 2.45 MJ/kg è il calore latente di vaporizzazione.
    Sostituendo le costanti la formula si semplifica a γ ≈ 0.000665 × P.

    Valori tipici: γ ≈ 0.0673 kPa/°C al livello del mare; γ ≈ 0.0661
    kPa/°C a 150 m. Varia poco perché P stessa varia poco a quote
    domestiche. Storicamente si usava un valore "tabulato" fisso, ma
    qui ricalcoliamo per coerenza con la quota dichiarata dal chiamante.
    """
    return 0.000665 * atmospheric_pressure_kpa


def aerodynamic_resistance(
    wind_speed_m_s: float, crop_height_m: float = 0.12,
) -> float:
    """
    Resistenza aerodinamica ra al trasporto di vapore, in s/m.

    Significato fisico: quanto l'aria "resiste" al trasporto del vapore
    acqueo dalla superficie evaporante (le foglie) verso l'atmosfera
    libera. È bassa quando c'è vento (l'aria è ben mescolata, il vapore
    viene portato via rapidamente) e alta quando l'aria è ferma. Compare
    al denominatore del termine aerodinamico del Penman-Monteith:
    resistenza alta significa termine aerodinamico piccolo, cioè poca
    evaporazione "tirata via dal vento".

    Formula (FAO-56 equazione 4), per coltura standardizzata con vento
    misurato a 2 m di altezza:

        ra = ln((zm - d)/zom) × ln((zh - d)/zoh) / (k² × u₂)

    dove zm = zh = 2 m è l'altezza di misura, d = 0.667·h è
    l'altezza di "displacement zero" (lo strato di aria stagnante
    sopra la coltura), zom = 0.123·h è la rugosità per momentum,
    zoh = 0.0123·h è la rugosità per il calore, k = 0.41 è la costante
    di von Kármán, u₂ è il vento a 2 m di altezza.

    Per la coltura di riferimento standard FAO-56 (h = 0.12 m), questa
    espressione si semplifica a:

        ra ≈ 208 / u₂

    che è la versione "abbreviata" che troverai nelle implementazioni
    rapide. Qui la calcoliamo nella forma generale perché ci serve
    parametrizzata su h diversi (la versione fisica del Penman-Monteith
    la userà con l'altezza colturale reale della specie).

    Parametri
    ---------
    wind_speed_m_s : float
        Velocità del vento a 2 m di altezza, in m/s. Per dati misurati
        a 10 m (stazioni meteo standard) si dovrebbe convertire prima
        a 2 m via la formula del profilo logaritmico, ma la conversione
        è un'operazione separata che non facciamo qui.
    crop_height_m : float, default 0.12
        Altezza colturale in metri. Il default 0.12 m corrisponde alla
        coltura di riferimento standard FAO-56 (erba bassa).

    Solleva
    -------
    ValueError
        Se wind_speed_m_s ≤ 0 o crop_height_m ≤ 0. Vento nullo
        produrrebbe ra infinita, vanificando il termine aerodinamico
        della formula; il chiamante che voglia "vento ferma" deve
        passare un valore minimo simbolico (la pratica agronomica usa
        0.5 m/s come "vento minimo convettivo" indoor).
    """
    if wind_speed_m_s <= 0:
        raise ValueError(
            f"wind_speed_m_s ({wind_speed_m_s}) deve essere positivo. "
            f"Per condizioni di calma assoluta usa un valore minimo "
            f"simbolico tipo 0.5 m/s (vento minimo convettivo)."
        )
    if crop_height_m <= 0:
        raise ValueError(
            f"crop_height_m ({crop_height_m}) deve essere positivo."
        )

    # Costante di von Kármán
    k = 0.41
    # Altezza di misura del vento e dell'umidità (standard FAO-56).
    z_m = 2.0
    z_h = 2.0
    # Spostamento del piano zero, parametri di rugosità per momentum
    # e per il trasferimento di calore. Le proporzioni 2/3, 0.123 e
    # 0.0123 rispetto all'altezza colturale sono valori empirici
    # consolidati per coperture vegetali uniformi.
    d = 0.667 * crop_height_m
    z_om = 0.123 * crop_height_m
    z_oh = 0.0123 * crop_height_m

    return (
        math.log((z_m - d) / z_om) * math.log((z_h - d) / z_oh)
        / (k ** 2 * wind_speed_m_s)
    )


def et0_hargreaves_samani(
    t_min: float,
    t_max: float,
    latitude_deg: float,
    j: int,
) -> float:
    """
    Evapotraspirazione di riferimento ET₀ secondo Hargreaves-Samani, in
    mm/giorno.

    Formula applicata:

        ET₀ = 0.0023 × (T_med + 17.8) × √(T_max − T_min) × R_a

    con T_med = (T_min + T_max) / 2, tutte le temperature in °C, e R_a
    espressa in mm/giorno di acqua equivalente (calcolata internamente
    da latitudine e giorno dell'anno).

    Significato dei termini:
      - 0.0023 è il coefficiente empirico globale calibrato su lisimetri
        da Hargreaves e Samani nel 1985.
      - (T_med + 17.8) è il fattore termico: l'offset 17.8 sposta il
        punto in cui la formula si annullerebbe al di sotto dello zero
        (a −17.8 °C), riflettendo il fatto che ET₀ si riduce ma non
        sparisce del tutto in clima freddo.
      - √(T_max − T_min) è il proxy "tre in uno" di radiazione netta,
        nuvolosità e umidità atmosferica. La radice quadrata attenua
        l'effetto di escursioni molto grandi, dove la relazione con la
        radiazione reale non è più lineare.
      - R_a è l'ingrediente astronomico già calcolato nel nostro modulo
        `radiation` e qui ottenuto automaticamente.

    Parametri
    ---------
    t_min : float
        Temperatura minima giornaliera in °C (tipicamente misurata
        poco prima dell'alba).
    t_max : float
        Temperatura massima giornaliera in °C (tipicamente misurata
        nel primo pomeriggio).
    latitude_deg : float
        Latitudine del sito in gradi decimali, positiva a nord.
    j : int
        Giorno progressivo dell'anno (1-366).

    Ritorna
    -------
    float
        ET₀ in mm/giorno. Valori tipici:
          - 0.5-2 mm/giorno in inverno temperato;
          - 4-7 mm/giorno in estate temperata;
          - fino a 10-12 mm/giorno in estate desertica ventilata.

    Solleva
    -------
    ValueError
        Se t_max < t_min: segnala dati corrotti o invertiti.

    Limiti noti: Hargreaves-Samani tende a sovrastimare ET₀ in climi
    umidi ventilati (fino a +15% sulla costa mediterranea d'estate) e a
    sottostimarlo in climi aridi molto ventilati, perché il vento non
    entra esplicitamente nella formula. Per giardinaggio a latitudini
    medie gli errori restano generalmente nell'intervallo ±10%, più che
    accettabili per decisioni di irrigazione su scala settimanale.
    """
    if t_max < t_min:
        raise ValueError(
            f"t_max ({t_max} °C) non può essere minore di t_min "
            f"({t_min} °C). Verifica i dati di input."
        )

    t_mean = (t_min + t_max) / 2.0

    # Ingrediente astronomico: R_a per questa latitudine e giorno.
    # Scelta architetturale: la funzione è "tutto incluso" — basta
    # fornire lat e giorno, R_a viene calcolata internamente. In futuro,
    # quando orchestreremo simulazioni multi-giorno, introdurremo una
    # variante che accetta R_a pre-calcolata per evitare ricalcoli
    # ridondanti.
    ra_mj = extraterrestrial_radiation(latitude_deg, j)
    ra_mm = mj_per_m2_to_mm_water(ra_mj)

    delta_t = t_max - t_min
    return 0.0023 * (t_mean + 17.8) * math.sqrt(delta_t) * ra_mm


# =====================================================================
#  Penman-Monteith FAO-56: la formula di riferimento internazionale.
#
#  Le due funzioni che seguono implementano Penman-Monteith in due
#  varianti che condividono la stessa matematica di fondo. La versione
#  fisica applica l'equazione completa alla specie reale usando la sua
#  resistenza stomatica e altezza colturale; la versione standard FAO-56
#  è un caso particolare della fisica con i parametri della coltura di
#  riferimento (resistenza stomatica 70 s/m, altezza 12 cm), e produce
#  ET₀ "puro" che poi va moltiplicato per il Kc della specie.
#
#  Implementiamo prima la versione fisica come funzione canonica, e poi
#  la versione standard come thin wrapper sulla fisica. Questo riflette
#  esplicitamente nel codice la relazione gerarchica tra le due
#  formulazioni e ci consente di provare numericamente la loro
#  consistenza nei test.
# =====================================================================


def compute_et_penman_monteith_physical(
    temperature_c: float,
    humidity_relative: float,
    wind_speed_m_s: float,
    net_radiation_mj_m2_day: float,
    stomatal_resistance_s_m: float,
    crop_height_m: float,
    elevation_m: float = 0.0,
    soil_heat_flux_mj_m2_day: float = 0.0,
    hours: float = 24.0,
    t_min: float | None = None,
    t_max: float | None = None,
    humidity_min: float | None = None,
    humidity_max: float | None = None,
) -> float:
    """
    Evapotraspirazione ET secondo l'equazione fisica di Penman-Monteith,
    in mm per il passo (mm/giorno con il default `hours=24`).

    Significato fisico: l'evapotraspirazione effettiva di una specie
    specifica calcolata applicando direttamente l'equazione di
    Penman-Monteith alla coltura reale, usando la sua resistenza
    stomatica e altezza colturale invece di quelle standardizzate
    della coltura di riferimento. Il risultato è già ET (non ET₀): non
    va moltiplicato per il Kc, perché la specificità della specie è
    già stata incorporata nei suoi parametri fisiologici.

    Quando si preferisce questa versione: per specie che deviano
    significativamente dalla coltura di riferimento erbosa (succulente
    con alta resistenza stomatica, perenni legnose con grande altezza,
    erbe aromatiche con stomi piccoli), o per condizioni anomale dove
    il Kc empirico di letteratura potrebbe non essere ben calibrato.
    Per le colture standard a latitudini medie la versione FAO-56
    standard moltiplicata per Kc è perfettamente adeguata.

    Equazione (FAO-56 equazione 3, "Penman-Monteith form"):

        λ × ET = (Δ × (R_n - G) + ρ_a × c_p × (e_s - e_a) / r_a) /
                 (Δ + γ × (1 + r_s / r_a))

    dove:
      - λ = 2.45 MJ/kg è il calore latente di vaporizzazione, e divide
        per convertire da energia (MJ/m²/d) a millimetri d'acqua;
      - Δ è la pendenza della curva di pressione di vapore saturo;
      - R_n è la radiazione netta a onde corte e lunghe;
      - G è il flusso termico nel suolo (a scala giornaliera ≈ 0);
      - ρ_a × c_p è la capacità termica volumetrica dell'aria;
      - e_s − e_a è il deficit di pressione di vapore;
      - r_a è la resistenza aerodinamica al trasporto di vapore;
      - γ è la costante psicrometrica;
      - r_s è la resistenza stomatica della specie.

    L'equazione esprime un bilancio: il numeratore somma il termine
    "radiativo" (Δ·(R_n−G), l'energia disponibile pesata dalla
    sensibilità termica del vapor d'acqua) e il termine "aerodinamico"
    (ρ_a·c_p·(e_s−e_a)/r_a, il deficit di vapore pesato dalla
    capacità di trasporto dell'aria). Il denominatore "frena" il
    risultato attraverso la resistenza stomatica della specie:
    piante con stomi più chiusi (r_s grande) traspirano meno a parità
    di tutto il resto. Quando r_s → 0 si recupera la formula di
    Penman originale per superficie d'acqua libera; quando r_s = 70
    s/m e h = 0.12 m si recupera la versione FAO-56 standard.

    La versione "operativa" che effettivamente calcoliamo, dove le
    costanti fisiche sono incorporate nei coefficienti numerici
    (FAO-56 equazione 6, "form for daily timestep"):

        ET = (0.408·Δ·(R_n − G) + γ·(900/(T+273))·u₂·(e_s − e_a)·k_r) /
             (Δ + γ·(1 + k_s·u₂))

    con k_r e k_s coefficienti che dipendono da r_s e h secondo la loro
    relazione con la resistenza aerodinamica (FAO-56 box 6).

    Per la versione fisica generale derivata di nuovo dall'equazione
    base, evitiamo i coefficienti specializzati alla coltura di
    riferimento e calcoliamo esplicitamente ρ_a·c_p e r_a usando i
    parametri della specie reale. È leggermente più costosa in termini
    di operazioni floating point ma molto più trasparente.

    Parametri
    ---------
    temperature_c : float
        Temperatura media giornaliera, in °C. Per simulazioni più
        accurate FAO-56 raccomanda di usare T_mean = (T_max + T_min)/2.
    humidity_relative : float
        Umidità relativa media giornaliera come frazione 0..1.
    wind_speed_m_s : float
        Velocità del vento a 2 m di altezza, in m/s. Deve essere > 0
        (per condizioni di calma assoluta passare 0.5 m/s come vento
        minimo convettivo).
    net_radiation_mj_m2_day : float
        Radiazione netta R_n, in MJ/m²/giorno. Si calcola via
        `fitosim.science.radiation.net_radiation` dalla radiazione
        globale Rs misurata e dai dati meteo.
    stomatal_resistance_s_m : float
        Resistenza stomatica della specie, in s/m. Valori tipici:
        70 per coltura di riferimento erbosa, 100 per basilico,
        200 per rosmarino, 500+ per succulente CAM. Deve essere > 0.
    crop_height_m : float
        Altezza colturale in metri. Influenza la resistenza
        aerodinamica. Deve essere > 0.
    elevation_m : float, default 0.0
        Quota del sito sul livello del mare. Influenza la pressione
        atmosferica e quindi la costante psicrometrica.
    soil_heat_flux_mj_m2_day : float, default 0.0
        Flusso termico G nel suolo, in MJ/m² nel passo. A scala
        giornaliera e per coperture vegetali ben sviluppate è quasi
        sempre trascurabile, e il default 0 è la scelta raccomandata da
        FAO-56 (eq. 42). Nei passi sub-giornalieri non lo è:
        `soil_heat_flux_interval` dà la regola oraria (eq. 45–46).
    hours : float, default 24.0
        Durata del passo in ore (A7, 2026-09-29). Radiazione netta e G
        vanno espressi in MJ/m² *su quel passo*, e il termine
        aerodinamico integra il flusso su `hours × 3600` secondi invece
        che su 86 400. Con 24 la funzione è quella di sempre; con 1 è
        la forma oraria di FAO-56 (eq. 53), a meno degli arrotondamenti
        dei coefficienti 900 → 37 che la versione fisica non fa.

    Ritorna
    -------
    float
        ET in mm nel passo. Valori tipici giornalieri per coltura ben
        irrigata a latitudini medie: 1-3 in inverno, 4-7 in estate,
        fino a 10+ in condizioni desertiche ventilate.

    Solleva
    -------
    t_min, t_max : float, opzionali
        Gli estremi del giorno (A9, 2026-10-21). Con loro e_s è la media
        di e°(T_max) ed e°(T_min) (FAO-56 eq. 12) e non e°(T_media), che
        la sottostima; `temperature_c` resta la media del giorno, per Δ
        (eq. 13) e per la densità dell'aria. Vanno insieme, o nessuno:
        la forma oraria dei blocchi non li passa, e usa e°(T_ora).
    humidity_min, humidity_max : float, opzionali
        Le umidità relative estreme del giorno, frazioni 0..1, insieme
        o nessuna, e solo con gli estremi di temperatura: con loro e_a
        segue l'eq. 17; senza, l'eq. 19 dalla media `humidity_relative`.

    Solleva
    -------
    ValueError
        Se i parametri di input violano i loro vincoli fisici
        (umidità fuori da [0,1], vento o resistenze non positive,
        durata non positiva, estremi spaiati).
    """
    if hours <= 0:
        raise ValueError(f"hours ({hours}) deve essere positivo.")
    # I sei helper introdotti sopra fanno il grosso del lavoro.
    # Ognuno è testato indipendentemente, e qui li componiamo nella
    # forma finale dell'equazione di Penman-Monteith.

    # Termodinamica del vapore d'acqua. Con gli estremi del giorno (A9,
    # 2026-10-21) e_s ed e_a seguono FAO-56 eq. 12 e 17/19; senza — la
    # forma oraria dei blocchi, o chi ha una temperatura sola — valgono
    # e°(T) e UR·e°(T) a questa temperatura (eq. 53 per l'ora). Δ resta
    # alla temperatura media (eq. 13), come la densità dell'aria.
    if (t_min is None) != (t_max is None):
        raise ValueError("t_min e t_max vanno dati insieme, o nessuno dei due.")
    if t_min is not None and t_max is not None:
        e_s, e_a = daily_vapor_pressures(
            t_min, t_max, humidity_relative, humidity_min, humidity_max,
        )
    else:
        if humidity_min is not None or humidity_max is not None:
            raise ValueError(
                "Le umidità estreme (eq. 17) vogliono anche t_min e t_max."
            )
        e_s = saturation_vapor_pressure(temperature_c)
        e_a = actual_vapor_pressure(temperature_c, humidity_relative)
    delta = slope_vapor_pressure(temperature_c)

    # Pressione atmosferica e costante psicrometrica per questa quota.
    p = atmospheric_pressure(elevation_m)
    gamma = psychrometric_constant(p)

    # Resistenza aerodinamica per questo vento e altezza colturale.
    r_a = aerodynamic_resistance(wind_speed_m_s, crop_height_m)

    if stomatal_resistance_s_m <= 0:
        raise ValueError(
            f"stomatal_resistance_s_m ({stomatal_resistance_s_m}) "
            f"deve essere positiva. Per acqua libera o superfici "
            f"completamente bagnate considera la formula di Penman "
            f"originale, non Penman-Monteith."
        )

    # Capacità termica volumetrica dell'aria a 20°C e pressione standard.
    # ρ_a × c_p ≈ 1.013 × 10⁻³ × P / (T_v · R_specifica). Per la
    # formulazione semplificata FAO-56 questo prodotto è incorporato
    # nei coefficienti finali: lavorando a temperature ambientali
    # tipiche (±20°C dalla standard) la variazione di ρ_a×c_p è di
    # pochi percento e si compensa con la presenza di altri parametri.
    # Qui usiamo la forma esplicita per coerenza didattica.
    rho_cp = 1.013e-3 * p / (1.01 * (temperature_c + 273.0) * 0.287)
    # Nota: 0.287 kJ/(kg·K) è la costante specifica dell'aria secca,
    # 1.01 è il fattore di correzione per aria umida (FAO-56 box 6).

    # Numeratore dell'equazione di Penman-Monteith.
    radiative_term = delta * (
        net_radiation_mj_m2_day - soil_heat_flux_mj_m2_day
    )
    aerodynamic_term = (hours * 3600.0 * rho_cp * (e_s - e_a) / r_a)
    # Il fattore hours·3600 (86 400 per il giorno) converte secondi →
    # passo: r_a è in s/m, mentre R_n è in MJ/m² sul passo, e dobbiamo
    # riportare le due quantità sulla stessa base temporale. Il prodotto
    # rho_cp·hours·3600/r_a ha unità di MJ/(m²·passo·kPa) che,
    # moltiplicato per (e_s−e_a) in kPa, dà MJ/m² sul passo come il
    # termine radiativo.
    numerator = radiative_term + aerodynamic_term

    # Denominatore: somma di Δ e del fattore psicrometrico modificato
    # dalla resistenza stomatica. Il rapporto r_s/r_a esprime quanto la
    # pianta "trattiene" il vapore rispetto a quanto l'aria lo
    # trasporta via.
    denominator = delta + gamma * (1.0 + stomatal_resistance_s_m / r_a)

    # Il risultato è in MJ/m²/giorno (energia equivalente all'ET).
    et_energy = numerator / denominator

    # Conversione finale in mm/giorno via il calore latente.
    return mj_per_m2_to_mm_water(et_energy)


# La coltura di riferimento di FAO-56: un prato d'erba alto 12 cm con una
# resistenza superficiale di 70 s/m (FAO-56 cap. 2, «reference surface»).
REFERENCE_STOMATAL_RESISTANCE_S_M = 70.0
REFERENCE_CROP_HEIGHT_M = 0.12


def compute_et0_penman_monteith(
    temperature_c: float,
    humidity_relative: float,
    wind_speed_m_s: float,
    net_radiation_mj_m2_day: float,
    elevation_m: float = 0.0,
    soil_heat_flux_mj_m2_day: float = 0.0,
    hours: float = 24.0,
    t_min: float | None = None,
    t_max: float | None = None,
    humidity_min: float | None = None,
    humidity_max: float | None = None,
) -> float:
    """
    Evapotraspirazione di riferimento ET₀ secondo Penman-Monteith FAO-56,
    in mm per il passo (mm/giorno con il default `hours=24`; con
    `hours=1` è la forma oraria, eq. 53).

    Significato fisico: la versione "standard" del Penman-Monteith che
    assume la coltura di riferimento ipotetica di FAO-56 (erba bassa
    di 12 cm, resistenza stomatica 70 s/m, ben irrigata, copertura
    completa). Il risultato è ET₀, non l'ET effettiva: per ottenere
    l'ET di una specie specifica moltiplica per il Kc del catalogo,
    esattamente come fai con Hargreaves-Samani.

    Quando si preferisce questa versione rispetto a Hargreaves-Samani:
    quando hai dati meteo completi (temperatura, umidità, vento,
    radiazione netta) e vuoi sfruttarli per una stima più accurata.
    FAO-56 raccomanda Penman-Monteith come formula di prima scelta;
    Hargreaves resta il fallback per quando mancano dati.

    Quando si preferisce questa versione rispetto al Penman-Monteith
    fisico: quando lavori con specie standard a latitudini medie e i
    Kc di letteratura sono ben calibrati per le tue condizioni. La
    versione fisica diventa preferibile quando deviazioni significative
    della specie dalla coltura di riferimento (succulente, perenni
    legnose, erbe aromatiche di pieno sole) potrebbero rendere il Kc
    empirico inadeguato.

    Implementazione: chiamiamo internamente la versione fisica passando
    i parametri della coltura di riferimento standard FAO-56. Questo
    evita duplicazione di codice e rende esplicita nel codice la
    relazione gerarchica "la versione standard è un caso particolare
    della fisica". I parametri della coltura di riferimento sono
    fissati dalla pubblicazione FAO-56:

      - resistenza stomatica r_s = 70 s/m
      - altezza colturale h = 0.12 m

    Parametri
    ---------
    temperature_c, humidity_relative, wind_speed_m_s,
    net_radiation_mj_m2_day, elevation_m, soil_heat_flux_mj_m2_day,
    hours :
        Vedi `compute_et_penman_monteith_physical`. Stessi significati,
        stessi vincoli, stesse unità.

    Ritorna
    -------
    float
        ET₀ in mm/giorno. Da moltiplicare per il Kc della specie per
        ottenere l'ET effettiva.

    Solleva
    -------
    ValueError
        Se i parametri di input violano i loro vincoli fisici.
    """
    return compute_et_penman_monteith_physical(
        temperature_c=temperature_c,
        humidity_relative=humidity_relative,
        wind_speed_m_s=wind_speed_m_s,
        net_radiation_mj_m2_day=net_radiation_mj_m2_day,
        stomatal_resistance_s_m=REFERENCE_STOMATAL_RESISTANCE_S_M,
        crop_height_m=REFERENCE_CROP_HEIGHT_M,
        elevation_m=elevation_m,
        soil_heat_flux_mj_m2_day=soil_heat_flux_mj_m2_day,
        hours=hours,
        t_min=t_min,
        t_max=t_max,
        humidity_min=humidity_min,
        humidity_max=humidity_max,
    )


# =====================================================================
#  Selettore "best available" tra le tre formule di evapotraspirazione.
#
#  Le tre formule che la libreria implementa (Penman-Monteith fisico,
#  Penman-Monteith FAO-56 standard, Hargreaves-Samani) hanno requisiti
#  di input diversi e producono stime di accuratezza diversa. Il
#  selettore introdotto in questa sezione orchestra la scelta della
#  formula migliore disponibile in funzione dei dati che il chiamante
#  riesce a fornire, e traccia esplicitamente quale formula è stata
#  usata in modo che il chiamante possa fare diagnostica.
# =====================================================================


class EtMethod(Enum):
    """
    Enumerazione delle tre formule di evapotraspirazione che il
    selettore può scegliere.

    Distinzione cruciale ET₀ vs ET: i tre valori di questa enum si
    dividono in due categorie semantiche distinte che il chiamante
    deve interpretare correttamente per evitare errori grossolani.

    HARGREAVES_SAMANI e PENMAN_MONTEITH_STANDARD producono ET₀
    (evapotraspirazione di riferimento), che è la "domanda atmosferica"
    comune a tutte le piante in quel sito. Per ottenere l'ET effettiva
    della tua specie, ET₀ va moltiplicata per il coefficiente colturale
    Kc del catalogo, esattamente come si fa con la formula di
    Hargreaves storica della libreria.

    PENMAN_MONTEITH_PHYSICAL produce direttamente ET (evapotraspirazione
    effettiva della specie), perché la specificità della specie è già
    stata incorporata attraverso la sua resistenza stomatica e altezza
    colturale. NON va moltiplicata per il Kc, altrimenti si introdurrebbe
    un errore del 100-200%.

    Il chiamante che consuma il risultato del selettore deve guardare
    il metodo restituito per decidere se moltiplicare per Kc o no.
    L'integrazione col Pot della sotto-tappa C gestirà questa logica
    automaticamente, ma per il consumo diretto delle funzioni del
    layer scientifico è una distinzione che il chiamante deve
    conoscere.
    """

    PENMAN_MONTEITH_PHYSICAL = "penman_monteith_physical"
    """
    Penman-Monteith applicato direttamente alla specie con resistenza
    stomatica e altezza colturale reali. Produce ET, non ET₀: NON
    moltiplicare per Kc.
    """

    PENMAN_MONTEITH_STANDARD = "penman_monteith_standard"
    """
    Penman-Monteith con i parametri della coltura di riferimento
    standard FAO-56 (rs=70 s/m, h=0.12 m). Produce ET₀: moltiplica
    per Kc per ottenere l'ET effettiva della specie.
    """

    HARGREAVES_SAMANI = "hargreaves_samani"
    """
    Formula di Hargreaves-Samani 1985, fallback di emergenza quando
    mancano dati meteo per Penman-Monteith. Produce ET₀: moltiplica
    per Kc per ottenere l'ET effettiva della specie.
    """


@dataclass(frozen=True)
class EtResult:
    """
    Risultato del selettore di evapotraspirazione con tracciabilità
    del metodo usato.

    La tracciabilità è il pezzo concettualmente importante di questa
    struttura. Senza di essa il chiamante riceverebbe un numero
    "magico" senza sapere se è una stima accurata Penman-Monteith o
    un fallback Hargreaves di emergenza, e questo è inaccettabile
    perché Penman-Monteith e Hargreaves possono differire del 10-20%
    sullo stesso scenario meteo. Avere il metodo nel risultato permette
    al chiamante di fare diagnostica, di calibrare il modello, e di
    decidere se la stima è abbastanza affidabile per le decisioni
    operative del momento.

    La struttura è una dataclass frozen perché un risultato di calcolo
    non deve essere mutabile dopo la sua produzione. Se il chiamante
    vuole un risultato diverso deve chiamare di nuovo il selettore
    con parametri diversi, non modificare il risultato precedente.

    Campi
    -----
    value_mm : float
        Valore numerico dell'evapotraspirazione in mm/giorno. La
        semantica del valore (ET₀ vs ET) dipende dal metodo: vedi la
        docstring di `EtMethod` per la distinzione e per le sue
        conseguenze sulla moltiplicazione per Kc.
    method : EtMethod
        Quale formula è stata effettivamente usata per produrre il
        valore. Permette al chiamante di interpretare correttamente
        il valore e di fare diagnostica del modello.
    """

    value_mm: float
    method: EtMethod


def compute_et(
    t_min: float,
    t_max: float,
    latitude_deg: float,
    j: int,
    humidity_relative: float | None = None,
    wind_speed_m_s: float | None = None,
    net_radiation_mj_m2_day: float | None = None,
    stomatal_resistance_s_m: float | None = None,
    crop_height_m: float | None = None,
    elevation_m: float = 0.0,
    humidity_min: float | None = None,
    humidity_max: float | None = None,
) -> EtResult:
    """
    Selettore "best available" tra le tre formule di evapotraspirazione
    della libreria. Sceglie automaticamente la formula migliore
    applicabile in base ai parametri forniti, e traccia esplicitamente
    quale formula è stata usata.

    Logica di selezione, applicata in ordine di priorità decrescente:

    1. PENMAN_MONTEITH_PHYSICAL: usato quando il chiamante fornisce
       tutti e tre i dati meteo aggiuntivi (humidity_relative,
       wind_speed_m_s, net_radiation_mj_m2_day) E entrambi i parametri
       fisiologici della specie (stomatal_resistance_s_m, crop_height_m).
       Produce direttamente ET (non ET₀): non va moltiplicato per Kc.
       È la stima più accurata quando tutti i dati sono disponibili.

    2. PENMAN_MONTEITH_STANDARD: usato quando i tre dati meteo aggiuntivi
       sono presenti ma mancano i parametri fisiologici della specie
       (uno dei due o entrambi). Applica Penman-Monteith con i parametri
       della coltura di riferimento standard FAO-56 (rs=70 s/m, h=0.12 m).
       Produce ET₀: moltiplica per Kc per ottenere l'ET effettiva.

    3. HARGREAVES_SAMANI: fallback usato quando manca anche solo uno
       dei tre dati meteo aggiuntivi. Richiede solo le temperature
       minima e massima e calcola tutto il resto dalla geometria
       astronomica. Produce ET₀: moltiplica per Kc per ottenere l'ET.

    La logica di selezione è "tutto o niente" sui gruppi di parametri
    correlati. Se il chiamante fornisce solo due dei tre dati meteo
    aggiuntivi (per esempio umidità e vento ma non radiazione netta)
    questo viene trattato come "dati meteo incompleti" e si ricade
    su Hargreaves, perché Penman-Monteith ha bisogno di tutti e tre
    per funzionare correttamente. Lo stesso vale per i parametri della
    specie: se manca anche solo uno tra resistenza stomatica e altezza
    colturale, si tratta come "parametri specie incompleti" e si usa
    Penman-Monteith standard.

    Parametri
    ---------
    t_min, t_max : float
        Temperatura minima e massima giornaliera, in °C. Obbligatori
        perché servono come fallback Hargreaves quando le altre
        formule non sono applicabili.
    latitude_deg : float
        Latitudine del sito in gradi decimali. Positiva a nord.
        Obbligatoria perché serve per il calcolo della radiazione
        extra-atmosferica usata da Hargreaves.
    j : int
        Giorno dell'anno (1-366). Obbligatorio per la stessa ragione
        della latitudine.
    humidity_relative : float, opzionale
        Umidità relativa media giornaliera, frazione 0..1. Necessaria
        per Penman-Monteith.
    humidity_min, humidity_max : float, opzionali
        Le umidità relative minima e massima del giorno, frazioni 0..1,
        insieme o nessuna (A9, 2026-10-21): con loro e_a segue FAO-56
        eq. 17, senza l'eq. 19 dalla media. Gli estremi di temperatura
        entrano sempre: e_s è la media di e°(T_max) ed e°(T_min), eq. 12.
    wind_speed_m_s : float, opzionale
        Velocità del vento a 2 metri di altezza, in m/s. Necessaria
        per Penman-Monteith.
    net_radiation_mj_m2_day : float, opzionale
        Radiazione netta giornaliera, in MJ/m²/giorno. Necessaria per
        Penman-Monteith. Si calcola via
        `fitosim.science.radiation.net_radiation` dalla radiazione
        globale Rs misurata e dai dati meteo.
    stomatal_resistance_s_m : float, opzionale
        Resistenza stomatica della specie, in s/m. Necessaria per la
        versione fisica di Penman-Monteith. Per la coltura di
        riferimento è 70 s/m; per il basilico circa 100; per il
        rosmarino circa 200; per le succulente CAM 500+.
    crop_height_m : float, opzionale
        Altezza colturale della specie, in metri. Necessaria per la
        versione fisica di Penman-Monteith. Influenza la resistenza
        aerodinamica.
    elevation_m : float, default 0.0
        Quota del sito sul livello del mare, in metri. Influenza la
        pressione atmosferica e la costante psicrometrica per
        Penman-Monteith. Non usata da Hargreaves.

    Ritorna
    -------
    EtResult
        Dataclass frozen con `value_mm` (il valore numerico in
        mm/giorno) e `method` (l'enum `EtMethod` che identifica quale
        formula è stata effettivamente usata). La semantica del valore
        (ET₀ vs ET) dipende dal metodo: vedi la docstring di
        `EtMethod`.

    Solleva
    -------
    ValueError
        Se uno dei quattro parametri obbligatori (t_min, t_max,
        latitude_deg, j) è None. Il messaggio dell'eccezione identifica
        esplicitamente il parametro mancante per facilitare il debug
        del codice chiamante.

    Esempi
    ------
    Tutti i dati disponibili: usa Penman-Monteith fisico.

        >>> result = compute_et(
        ...     t_min=20, t_max=32, latitude_deg=45.47, j=200,
        ...     humidity_relative=0.6, wind_speed_m_s=1.5,
        ...     net_radiation_mj_m2_day=14.5,
        ...     stomatal_resistance_s_m=100, crop_height_m=0.30,
        ...     elevation_m=150,
        ... )
        >>> result.method == EtMethod.PENMAN_MONTEITH_PHYSICAL
        True

    Solo dati meteo, no parametri specie: usa Penman-Monteith standard.

        >>> result = compute_et(
        ...     t_min=20, t_max=32, latitude_deg=45.47, j=200,
        ...     humidity_relative=0.6, wind_speed_m_s=1.5,
        ...     net_radiation_mj_m2_day=14.5, elevation_m=150,
        ... )
        >>> result.method == EtMethod.PENMAN_MONTEITH_STANDARD
        True

    Solo temperature: ricade su Hargreaves.

        >>> result = compute_et(
        ...     t_min=20, t_max=32, latitude_deg=45.47, j=200,
        ... )
        >>> result.method == EtMethod.HARGREAVES_SAMANI
        True
    """
    # Validazione dei parametri minimi obbligatori. Identifichiamo
    # esplicitamente quale parametro manca per facilitare il debug
    # del codice chiamante: ricevere "ValueError: t_min is None" è
    # molto più utile di un generico "dati insufficienti".
    if t_min is None:
        raise ValueError("t_min è obbligatorio ma è stato passato None")
    if t_max is None:
        raise ValueError("t_max è obbligatorio ma è stato passato None")
    if latitude_deg is None:
        raise ValueError(
            "latitude_deg è obbligatorio ma è stato passato None"
        )
    if j is None:
        raise ValueError("j (giorno dell'anno) è obbligatorio ma è stato passato None")

    # Determina la disponibilità dei due gruppi di parametri opzionali.
    # I gruppi sono "tutto o niente": Penman-Monteith ha bisogno di
    # tutti e tre i dati meteo aggiuntivi per funzionare; la versione
    # fisica ha bisogno di entrambi i parametri della specie.
    # Applica la logica di selezione in ordine di priorità decrescente:
    # prima i dati meteo (tutti e tre, o niente Penman-Monteith), poi i
    # parametri della specie (tutti e due, o la coltura di riferimento).
    if (
        humidity_relative is not None
        and wind_speed_m_s is not None
        and net_radiation_mj_m2_day is not None
    ):
        t_mean = (t_min + t_max) / 2.0
        if stomatal_resistance_s_m is not None and crop_height_m is not None:
            # Caso migliore: Penman-Monteith fisico con tutti i parametri.
            # La temperatura media per Δ e per l'aria; gli estremi per e_s
            # ed e_a (A9: FAO-56 eq. 12 e 17/19), che con T_media sola
            # verrebbero sottostimati.
            value = compute_et_penman_monteith_physical(
                temperature_c=t_mean,
                humidity_relative=humidity_relative,
                wind_speed_m_s=wind_speed_m_s,
                net_radiation_mj_m2_day=net_radiation_mj_m2_day,
                stomatal_resistance_s_m=stomatal_resistance_s_m,
                crop_height_m=crop_height_m,
                elevation_m=elevation_m,
                t_min=t_min,
                t_max=t_max,
                humidity_min=humidity_min,
                humidity_max=humidity_max,
            )
            return EtResult(
                value_mm=value, method=EtMethod.PENMAN_MONTEITH_PHYSICAL,
            )

        # Dati meteo completi ma parametri specie mancanti o incompleti:
        # Penman-Monteith FAO-56 standard.
        value = compute_et0_penman_monteith(
            temperature_c=t_mean,
            humidity_relative=humidity_relative,
            wind_speed_m_s=wind_speed_m_s,
            net_radiation_mj_m2_day=net_radiation_mj_m2_day,
            elevation_m=elevation_m,
            t_min=t_min,
            t_max=t_max,
            humidity_min=humidity_min,
            humidity_max=humidity_max,
        )
        return EtResult(
            value_mm=value, method=EtMethod.PENMAN_MONTEITH_STANDARD,
        )

    # Fallback: dati meteo aggiuntivi assenti o incompleti, usiamo
    # Hargreaves-Samani che richiede solo temperature e dati astronomici.
    value = et0_hargreaves_samani(
        t_min=t_min, t_max=t_max,
        latitude_deg=latitude_deg, j=j,
    )
    return EtResult(value_mm=value, method=EtMethod.HARGREAVES_SAMANI)


# =====================================================================
#  Il giorno fatto di blocchi (A7, 2026-09-29): i due mattoni che il
#  passo sub-giornaliero aggiunge alla formula. La forma oraria di
#  FAO-56 (eq. 53) è `compute_et0_penman_monteith(..., hours=1)`; qui
#  stanno la regola per G nei passi orari e la ripartizione di un'ET₀
#  giornaliera sui blocchi, per quando i dati orari non bastano a
#  Penman-Monteith (Hargreaves non ha una forma oraria).
# =====================================================================

# Frazioni della radiazione netta che finiscono nel suolo nei passi
# orari (FAO-56 eq. 45 e 46): 0.1 R_n di giorno, 0.5 R_n di notte. Sul
# giorno intero le due si compensano e G ≈ 0 (eq. 42).
SOIL_HEAT_FLUX_DAYTIME_FRACTION = 0.1
SOIL_HEAT_FLUX_NIGHTTIME_FRACTION = 0.5


def soil_heat_flux_interval(net_radiation_mj: float, daytime: bool) -> float:
    """
    Flusso di calore nel suolo G di un blocco sub-giornaliero, in MJ/m²
    (FAO-56 eq. 45–46).

    Di giorno il suolo sotto un prato assorbe circa un decimo della
    radiazione netta; di notte, con R_n negativa, ne restituisce la
    metà. La regola è FAO-56 eq. 45–46 per i passi orari «o più brevi»;
    qui la usiamo per qualunque blocco, classificato diurno o notturno
    da chi lo chiama (di norma: il sole sopra l'orizzonte per almeno
    metà del blocco, vedi `radiation.daylight_fraction`).
    """
    fraction = (
        SOIL_HEAT_FLUX_DAYTIME_FRACTION if daytime
        else SOIL_HEAT_FLUX_NIGHTTIME_FRACTION
    )
    return fraction * net_radiation_mj


def distribute_daily_et0(et_0_day_mm: float, weights: list[float]) -> list[float]:
    """
    Ripartisce l'ET₀ di un giorno sui blocchi in proporzione ai pesi
    (di norma la R_a di ciascun blocco,
    `radiation.extraterrestrial_radiation_interval`): il profilo del
    sole, che di notte è zero.

    Non è un'ET₀ nuova: la somma dei blocchi è esattamente `et_0_day_mm`.
    Serve quando ai dati orari mancano vento, umidità o radiazione e
    l'ET₀ del giorno viene da Hargreaves-Samani o dalla Penman-Monteith
    giornaliera; il bilancio a blocchi ha comunque bisogno di sapere
    *quando* nel giorno quell'acqua se ne va. Se tutti i pesi sono zero
    (notte polare) la ripartizione è uniforme.

    Solleva ValueError per ET₀ negativa, pesi negativi o lista vuota.
    """
    if et_0_day_mm < 0:
        raise ValueError(f"et_0_day_mm ({et_0_day_mm}) deve essere ≥ 0.")
    if not weights:
        raise ValueError("distribute_daily_et0 richiede almeno un blocco.")
    if any(w < 0 for w in weights):
        raise ValueError(f"I pesi devono essere ≥ 0 (ricevuti {weights}).")
    total = sum(weights)
    if total <= 0:
        return [et_0_day_mm / len(weights)] * len(weights)
    return [et_0_day_mm * w / total for w in weights]
