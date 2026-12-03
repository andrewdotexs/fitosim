"""
Vaso reale come entità unificata di dominio.

Il modulo introduce la dataclass `Pot`, che incapsula tutte le
informazioni necessarie a simulare il bilancio idrico di un singolo
vaso del tuo inventario. È il punto di sintesi dei concetti finora
sparsi: una specie, un substrato, una geometria fisica, un'ubicazione
(indoor/outdoor), una data di impianto, uno stato idrico corrente.

Perché serve un'astrazione `Pot`
--------------------------------

Le funzioni del livello scientifico hanno firme con molti parametri
indipendenti — `actual_et_c(species, stage, et_0, theta, substrate)`.
Per un singolo calcolo ad-hoc va bene, ma in un sistema reale dove
gestiamo dieci o venti vasi sul balcone, ricalcolare ogni volta
"qual è la specie? qual è il substrato? qual è il volume?" diventa
una fonte costante di errori (il classico "ho confuso il substrato di
A con la specie di B"). `Pot` risolve questo legando insieme tutto.

L'oggetto `Pot` non è completamente immutabile. La differenza dai
moduli scientifici nasce dalla natura del concetto: lo *stato idrico*
del vaso evolve nel tempo, ed è una caratteristica intrinseca del vaso
non del modello che lo simula. Per questo `Pot` ha un campo `state_mm`
mutabile, mentre tutti gli altri attributi sono immutabili. Le
operazioni di aggiornamento sono esplicite: `apply_balance_step`
restituisce un risultato e modifica `state_mm` in-place, in modo che
il flusso di simulazione sia leggibile dal codice cliente.

Il giorno fenologico viene calcolato dinamicamente dalla data
corrente meno la data di impianto, attraverso il metodo
`current_stage`: questo evita di dover memorizzare lo stadio come
campo redundant e gli permette di evolvere automaticamente nel tempo.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from enum import Enum
from typing import Any, Optional, Protocol

from fitosim.domain.blocks import (
    BalanceBlock,
    BlockFertigation,
    BlocksStepResult,
    BlockTrace,
    FullBlocksStepResult,
    et0_for_blocks,
    validate_block_tiling,
)
from fitosim.domain.room import (
    IndoorMicroclimate,
    LightExposure,
    MicroclimateKind,
    Room,
)
from fitosim.domain.species import (
    KC_BARE_SOIL_FLOOR,
    GrowthStage,
    PhenologicalStage,
    PhenologyMethod,
    Species,
    effective_kc,
    effective_kcb,
    kc_for_stage,
    light_requirement_of,
)
from fitosim.domain.weather import (
    WeatherBlock,
    WeatherDay,
    validate_day_blocks,
    weather_day_from_blocks,
)
from fitosim.science.balance import (
    BalanceStepResult,
    water_balance_step_mm,
)
from fitosim.science.canopy import (
    cover_fraction,
    kc_from_cover,
    kcb_from_cover,
)
from fitosim.science.dual_kc import (
    evaporation_reduction_coefficient,
    soil_evaporation_coefficient,
    update_de,
)
from fitosim.science.et0 import (
    EtMethod,
    compute_et,
    daily_vapor_pressures,
)
from fitosim.science.indoor import IndoorRadiation, light_fraction, resolve_indoor_radiation
from fitosim.science.light import (
    LightSufficiency,
    dli_at_pot,
    dli_from_shortwave,
    light_sufficiency,
)
from fitosim.science.nutrients import (
    TRANSPIRATION_SHARE_SINGLE_KC,
    ZERO,
    NutrientAmounts,
    NutrientReserve,
    clamp_to_salts,
    daily_uptake,
    full_charge_mg,
    leached,
    light_factor,
    reserve,
    temperature_gate,
)
from fitosim.science.phenology import growing_degree_days
from fitosim.science.pot_physics import (
    PotColor,
    PotMaterial,
    ShelterLevel,
    SunExposure,
    exposure_correction_factor,
    pot_correction_factor,
    shelter_wind_factor,
)
from fitosim.science.radiation import (
    day_of_year,
    extraterrestrial_radiation,
    net_radiation,
)
from fitosim.science.saucer import (
    capillary_transfer,
    saucer_evaporation,
)
from fitosim.science.soil_ec import EcUpdateResult, pore_water_ec
from fitosim.science.substrate import (
    Substrate,
    circular_pot_surface_area_m2,
    mm_to_theta,
    oval_pot_surface_area_m2,
    pot_substrate_depth_mm,
    rectangular_pot_surface_area_m2,
    truncated_cone_pot_surface_area_m2,
)


class SoilReading(Protocol):
    """
    Una lettura della sonda nel substrato, per `Pot.update_from_sensor`:
    quello che il vaso ne legge, e niente di più. Chi ha la lettura —
    The Pot, un ponte verso un gateway — passa un oggetto suo con questi
    attributi; lo strato dei sensori che ne dava uno pronto è stato
    tolto il 2026-11-25.
    """

    @property
    def theta_volumetric(self) -> float:
        """L'umidità volumetrica del substrato, frazione fra 0 e 1."""

    @property
    def temperature_c(self) -> float | None:
        """La temperatura del substrato in °C, se la sonda la dà."""

    @property
    def ec_mscm(self) -> float | None:
        """L'EC letta dalla sonda in mS/cm, se la sonda la dà."""

    @property
    def ph(self) -> float | None:
        """Il pH letto dalla sonda, se la sonda lo dà."""

    @property
    def provider_specific(self) -> dict[str, Any]:
        """I campi del fornitore, portati nel risultato così come sono."""


class Location(Enum):
    """
    Posizione del vaso rispetto al microclima a cui è esposto.

    Outdoor: il vaso vive il meteo esterno completo (radiazione solare
    diretta, vento, escursioni termiche, eventi piovosi). I dati meteo
    da cui calcolare ET₀ sono quelli della stazione esterna.

    Indoor: il vaso vive un microclima domestico stabilizzato dalla
    climatizzazione, senza pioggia e con radiazione attenuata dal
    vetro. I dati di temperatura/umidità da usare devono provenire da
    un sensore interno (es. WN31 CH1); l'uso di temperature esterne
    produrrebbe stime di ET₀ sistematicamente sbagliate.

    Il livello `io/`, in tappe future, gestirà queste distinzioni
    instradando i sensori giusti verso ogni vaso. Per ora la presenza
    del campo `location` nel `Pot` è un segnale del dominio che
    "qualcosa va trattato diversamente", e gli esempi outdoor restano
    quelli pienamente sviluppati.
    """

    OUTDOOR = "outdoor"
    INDOOR = "indoor"


class PotShape(Enum):
    """
    Forma del vaso, da cui dipende la geometria della superficie
    evaporante. La forma non altera direttamente il consumo idrico
    per unità di superficie (questo è compito di material/color/
    exposure), ma determina **quanta** superficie c'è per evaporare a
    parità di volume.

    Per vasi cilindrici e tronco-conici (la maggior parte dei vasi
    rotondi del giardinaggio) usiamo il diametro alla sommità: nei
    tronco-conici la superficie superiore è ciò che conta per il
    bilancio idrico, e il diametro alla base è solo un parametro
    estetico/strutturale.
    """

    CYLINDRICAL = "cylindrical"
    """Cilindrico classico (lati paralleli)."""

    TRUNCATED_CONE = "truncated_cone"
    """
    Tronco-conico con base più stretta dell'apertura. Tipico dei vasi
    in plastica e terracotta da vivaio. Geometricamente equivale al
    cilindro per il bilancio idrico (la superficie evaporante è
    quella superiore), ma viene tenuto come categoria a parte per
    chiarezza descrittiva.
    """

    RECTANGULAR = "rectangular"
    """Cassetta o fioriera a base rettangolare/quadrata."""

    OVAL = "oval"
    """Vaso a base ellittica (planter ovali, terrine)."""


@dataclass(frozen=True)
class SensorUpdateResult:
    """
    Risultato strutturato dell'aggiornamento del vaso da una lettura
    del sensore di umidità.

    Quando si chiama `Pot.update_from_sensor(theta_observed)`, il vaso
    confronta la propria previsione corrente con l'osservazione del
    sensore, calcola la discrepanza, e si aggiorna per allinearsi alla
    realtà. Questo oggetto raccoglie tutti i dati prodotti durante
    quell'operazione, in modo che il chiamante possa fare logging,
    detezione di drift, allerta automatica, o qualunque altra azione.

    Convenzione del segno della discrepanza
    ----------------------------------------
    `discrepancy_theta = observed - predicted` (e analogamente per mm).

      Valore POSITIVO: il sensore vede più acqua del previsto. Possibili
        cause: il modello ha sovrastimato il consumo, c'è stato un
        evento di bagnatura non registrato (pioggia improvvisa, vicino
        che ha innaffiato, etc.), oppure il θ_FC effettivo è superiore
        a quello che il modello sta usando.

      Valore NEGATIVO: il sensore vede meno acqua del previsto. Possibili
        cause: il modello ha sottostimato il consumo (giornata più
        calda/ventosa di quanto ET₀ catturasse), oppure il θ_FC
        effettivo è inferiore a quello che il modello sta usando.

    Una serie storica di queste discrepanze è il segnale principale
    per detectare la necessità di una ricalibrazione dei parametri
    del substrato.

    Attributi
    ---------
    predicted_theta : float
        Stato θ del vaso secondo il modello, prima dell'aggiornamento.
    observed_theta : float
        Lettura del sensore, in θ.
    predicted_mm : float
        Stesso predicted_theta ma espresso in mm di colonna d'acqua.
    observed_mm : float
        Stesso observed_theta ma espresso in mm di colonna d'acqua.
    discrepancy_theta : float
        observed_theta - predicted_theta (con segno).
    discrepancy_mm : float
        observed_mm - predicted_mm (con segno).
    relative_error_pct : float
        (discrepancy_mm / predicted_mm) × 100, con segno. Vale 0 se
        predicted_mm è zero.
    observed_temperature_c : float | None
        Temperatura del substrato letta dal sensore, in °C. Aggiunto in
        tappa 2 della fascia 2: valorizzato solo quando l'aggiornamento
        viene fatto con una lettura completa (un `SoilReading`, per
        esempio da una sonda 7-in-1); None per gli aggiornamenti via float
        legacy o per sensori che non misurano la temperatura
        (es. WH51).
    observed_ec_mscm : float | None
        Conducibilità elettrica del substrato letta dal sensore, in
        mS/cm a 25°C. Per ora puramente informativa (logging
        diagnostico): la fertirrigazione della tappa 3 userà questo
        campo per aggiornare lo stato `ec_mm` del vaso.
    observed_ph : float | None
        Acidità del substrato letta dal sensore, scala 0..14. Per ora
        informativa; tappa 3 la userà per il coefficiente Kn.
    provider_specific : dict
        Dati di "secondo livello" del provider (es. NPK derivati
        dall'ATO 7-in-1) preservati opachi per logging diagnostico
        e presentazione nel dashboard. Default dict vuoto.
    predicted_ec_mscm : float | None
        EC del substrato secondo il modello, prima dell'aggiornamento
        dal sensore. Aggiunto in sotto-tappa E della tappa 3 fascia 2.
        Valorizzato solo quando il SoilReading porta un valore
        observed_ec_mscm e quando lo state_mm finale del Pot è > 0
        (altrimenti l'EC predetta sarebbe indefinita). Permette al
        chiamante di calcolare la discrepanza chimica ec → modello vs
        sensore per il logging e la detezione di drift chimico.
    predicted_ph : float | None
        pH del substrato secondo il modello, prima dell'aggiornamento.
        Valorizzato quando il SoilReading porta un valore observed_ph.
        Stessa logica diagnostica del predicted_ec_mscm.
    discrepancy_ec_mscm : float | None
        observed_ec_mscm - predicted_ec_mscm, con segno. Valorizzato
        quando entrambi i campi sono disponibili. Positivo = sensore
        vede più sali del modello (concentrazione progressiva non
        catturata, fertirrigazione misurata dal sensore prima del
        modello, ecc.). Negativo = sensore vede meno sali del modello.
    discrepancy_ph : float | None
        observed_ph - predicted_ph, con segno. Valorizzato quando
        entrambi i campi sono disponibili.
    """

    predicted_theta: float
    observed_theta: float
    predicted_mm: float
    observed_mm: float
    discrepancy_theta: float
    discrepancy_mm: float
    relative_error_pct: float
    # Campi aggiunti in tappa 2 fascia 2: dati extra dei sensori "ricchi"
    # come l'ATO 7-in-1. Tutti opzionali con default per retrocompat
    # totale: chi costruisce SensorUpdateResult senza passarli (es. il
    # codice della fascia 1) continua a funzionare senza modifiche.
    observed_temperature_c: float | None = None
    observed_ec_mscm: float | None = None
    observed_ph: float | None = None
    provider_specific: dict = field(default_factory=dict)
    # Campi aggiunti in sotto-tappa E della tappa 3 fascia 2: stato
    # chimico predetto dal modello prima dell'aggiornamento, e
    # discrepanze rispetto al sensore. Permettono al chiamante di
    # detectare drift chimico nel tempo, esattamente come per il
    # drift idrico.
    predicted_ec_mscm: float | None = None
    predicted_ph: float | None = None
    discrepancy_ec_mscm: float | None = None
    discrepancy_ph: float | None = None

    @property
    def absolute_error_mm(self) -> float:
        """Errore assoluto in mm, sempre non-negativo."""
        return abs(self.discrepancy_mm)

    @property
    def is_significant(self) -> bool:
        """
        True se la discrepanza supera la soglia tipica del rumore del
        sensore. Usa una soglia di 0.02 in θ (corrisponde a ~2 deviazioni
        standard del rumore tipico del WH51 dopo aggregazione giornaliera).
        Discrepanze inferiori sono compatibili col rumore e non vanno
        considerate "vere" deviazioni.
        """
        return abs(self.discrepancy_theta) > 0.02


# =======================================================================
#  Risultati strutturati per la fertirrigazione (sotto-tappa C tappa 3)
# =======================================================================

@dataclass(frozen=True)
class FertigationResult:
    """
    Esito di un singolo evento di fertirrigazione applicato al vaso.

    Restituito da `Pot.apply_fertigation_step` e `Pot.apply_rainfall_step`.
    Contiene tutti i dati prodotti dal calcolo chimico, in formato adatto
    al logging diagnostico, alla detezione di anomalie, e alla
    presentazione nel dashboard del giardiniere.

    Attributi
    ---------
    event_date : date
        Data dell'evento, propagata per il logging.
    volume_input_l : float
        Volume di soluzione in arrivo, in litri.
    volume_input_mm : float
        Stessa quantità espressa in mm di colonna d'acqua sul vaso.
    ec_input_mscm : float
        Conducibilità elettrica della soluzione in arrivo, in mS/cm.
    ph_input : float
        pH della soluzione in arrivo, scala 0-14.
    salt_mass_before_meq, salt_mass_after_meq : float
        Massa salina del vaso prima e dopo l'evento, in
        milli-equivalenti.
    salt_mass_added_meq : float
        Massa salina entrata con la soluzione (= EC × V × 10).
    salt_mass_drained_meq : float
        Massa salina uscita col drenaggio (zero se non c'è stato
        drenaggio).
    water_drained_l, water_drained_mm : float
        Volume di acqua drenato, in litri e in mm rispettivamente.
    ph_before, ph_after : float
        pH del substrato prima e dopo l'evento.
    ph_delta : float
        ph_after - ph_before, con segno. Positivo = pH è salito,
        negativo = pH è sceso.
    volume_intercepted_l, volume_intercepted_mm : float | None
        Volume di pioggia che NON è entrato nel vaso a causa della
        sua copertura (tetto, alberi, ringhiera). Aggiunti in
        sotto-tappa F della tappa 3 fascia 2. Valorizzati solo per
        gli eventi di pioggia naturale tramite `apply_rainfall_step`,
        dove il rainfall_exposure del Pot < 1.0 produce intercezione.
        Per gli eventi di fertirrigazione manuale tramite
        `apply_fertigation_step` restano None, perché il giardiniere
        innaffia direttamente sul vaso e non c'è intercezione.
    saucer_in_mm, saucer_overflow_mm : float
        Del drenaggio dell'evento, quanto è rimasto nel sottovaso e
        quanto è traboccato oltre l'orlo, in mm sulla bocca del vaso.
        Zero tutti e due senza sottovaso.
    saucer_salt_in_meq, saucer_salt_overflow_meq : float
        I sali che il drenaggio ha portato nel sottovaso, e quelli che
        il trabocco ha portato via (alla concentrazione del sottovaso
        dopo il mescolamento).
    """

    event_date: date
    volume_input_l: float
    volume_input_mm: float
    ec_input_mscm: float
    ph_input: float
    salt_mass_before_meq: float
    salt_mass_after_meq: float
    salt_mass_added_meq: float
    salt_mass_drained_meq: float
    water_drained_l: float
    water_drained_mm: float
    ph_before: float
    ph_after: float
    ph_delta: float
    # Campi aggiunti in sotto-tappa F: documentano la frazione di
    # pioggia intercettata da strutture sopra il vaso (tetti, alberi).
    # Solo per eventi di pioggia naturale; None per fertirrigazioni.
    volume_intercepted_l: float | None = None
    volume_intercepted_mm: float | None = None
    # Il destino del drenaggio quando c'è il sottovaso (0.47.0).
    saucer_in_mm: float = 0.0
    saucer_overflow_mm: float = 0.0
    saucer_salt_in_meq: float = 0.0
    saucer_salt_overflow_meq: float = 0.0


@dataclass(frozen=True)
class NutrientStepResult:
    """
    Quello che i serbatoi nutritivi hanno fatto in un passo di bilancio
    (il colore dei sali, 2026-09-22): la traspirazione della pianta del
    giorno in litri, quanto ha mangiato di N, P₂O₅ e K₂O in
    milligrammi, il cancello della temperatura applicato (0–1), e i
    serbatoi dopo. `uptake` è zero, e i serbatoi restano, quando la
    specie non ha un piano. Dal 2026-11-24 anche la luce: il DLI al
    vaso del giorno, quando chi chiama lo conosce, e il fattore di luce
    applicato (1 senza DLI o senza il fabbisogno della specie).
    """

    event_date: date
    transpiration_l: float
    uptake: NutrientAmounts
    temperature_gate: float
    pools_after: NutrientAmounts
    light_factor: float = 1.0
    dli_mol_m2_day: float | None = None


@dataclass(frozen=True)
class FullStepResult:
    """
    Esito aggregato di un passo completo del vaso (sotto-tappa C tappa 3).

    Restituito da `Pot.apply_step`. Aggrega i risultati di tutti gli
    eventi possibili di un giorno: bilancio idrico (sempre presente),
    pioggia naturale (opzionale), fertirrigazione (opzionale).

    Attributi
    ---------
    event_date : date
        Data del passo.
    balance_result : BalanceStepResult
        Risultato del bilancio idrico giornaliero (ET, drenaggio,
        nuovo stato). Sempre presente.
    rainfall_result : FertigationResult | None
        Risultato dell'evento pioggia, se presente. None altrimenti.
    fertigation_result : FertigationResult | None
        Risultato dell'evento fertirrigazione, se presente. None
        altrimenti.
    """

    event_date: date
    balance_result: "BalanceStepResult"
    rainfall_result: FertigationResult | None = None
    fertigation_result: FertigationResult | None = None
    # I serbatoi nutritivi (2026-09-22): sempre presente, anche senza
    # piano (allora l'assorbimento è zero).
    nutrient_result: NutrientStepResult | None = None


@dataclass
class Pot:
    """
    Vaso fisico nel tuo inventario.

    Attributi
    ---------
    label : str
        Etichetta libera identificativa (es. "Basilico balcone-1",
        "Limone d'angolo"). Usata in stampe e log.
    species : Species
        Specie coltivata, dal catalogo `domain.species` o creata ad-hoc.
    substrate : Substrate
        Substrato in uso, dal catalogo `science.substrate` o ad-hoc.
    pot_volume_l : float
        Volume in litri di substrato realmente contenuto nel vaso.
        È il volume di riempimento, non quello geometrico esterno.
    pot_diameter_cm : float
        Diametro principale della superficie superiore in cm. Il suo
        ruolo dipende da `pot_shape`: per CYLINDRICAL e TRUNCATED_CONE
        è il diametro circolare; per RECTANGULAR è la lunghezza del
        lato lungo (e va affiancato da `pot_width_cm`); per OVAL è
        l'asse maggiore. Restando questo l'unico parametro
        dimensionale richiesto, vasi non circolari devono fornire
        anche `pot_width_cm`.
    location : Location
        Outdoor o indoor. Determina la fonte dei dati meteorologici.
    planting_date : date
        Data di impianto/semina/trapianto, riferimento per il calcolo
        dello stadio fenologico.
    state_mm : float, opzionale
        Contenuto idrico corrente in mm di colonna equivalente. Se
        non specificato, viene inizializzato a capacità di campo
        (vaso "appena irrigato"). MUTABILE — è l'unico campo che
        evolve durante la simulazione.
    pot_shape : PotShape, opzionale
        Forma del vaso. Default CYLINDRICAL per retrocompatibilità.
    pot_width_cm : float | None, opzionale
        Seconda dimensione lineare richiesta per forme non rotonde
        (RECTANGULAR: larghezza; OVAL: asse minore). Per CYLINDRICAL e
        TRUNCATED_CONE viene ignorato.
    pot_material : PotMaterial, opzionale
        Materiale del contenitore. Default PLASTIC (riferimento neutro).
        Influenza la perdita laterale per evaporazione.
    material_factor : float | None, opzionale
        Quanto asciuga il materiale rispetto alla plastica, se chi usa il
        vaso ne ha un numero suo (The Pot lo tiene nel suo catalogo: dieci
        materiali, non cinque). Prende il posto del fattore di `pot_material`
        in `kp`. None = la tabella delle cinque classi.
    pot_color : PotColor, opzionale
        Colore prevalente. Default MEDIUM (neutro). Modula
        l'assorbimento solare.
    sun_exposure : SunExposure, opzionale
        Esposizione solare effettiva del vaso. Default FULL_SUN
        (ipotesi conservativa = massimo consumo). È il fattore
        correttivo con effetto più grande dei tre. Riduce l'ET
        attraverso Kp, e vale per l'ET₀ di fuori. Quando l'ET₀ è già
        quella al vaso — una stanza, con la radiazione che la luce del
        vaso fa entrare (`light_exposure`) — la luce è già contata una
        volta: `apply_balance_step_from_indoor` la toglie da sé, e chi
        calcola l'ET₀ della stanza per conto suo la divide per
        `exposure_correction_factor(sun_exposure)` prima di passarla.
    active_depth_fraction : float, opzionale
        Frazione di profondità del substrato che è davvero attiva per
        la pianta, ovvero non occupata da uno strato drenante in
        fondo. 1.0 = nessuno strato drenante (default); 0.85 =
        drenaggio standard di pomice/argilla espansa di ~15% del
        volume; 0.70 = drenaggio importante tipico del bonsai.
    latitude_deg : float | None, opzionale
        Latitudine del sito in gradi decimali, positiva a nord. Usata
        dal metodo `apply_balance_step_from_weather` (sotto-tappa C
        della tappa 5) per il calcolo della radiazione extra-atmosferica
        nel selettore di evapotraspirazione. Quando è None il chiamante
        deve passarla esplicitamente in ogni chiamata, oppure usare il
        vecchio `apply_balance_step` che non ne ha bisogno.
    elevation_m : float | None, opzionale
        Quota del sito sul livello del mare, in metri. Usata dal metodo
        `apply_balance_step_from_weather` per la stima di pressione
        atmosferica e radiazione di cielo sereno. Stesso comportamento
        di latitude_deg quando assente.
    room_id : str | None, opzionale
        Identificatore della Room del giardino a cui il vaso indoor
        appartiene (sotto-tappa D fase 1 tappa 5). Per i vasi outdoor
        resta None e il modello indoor non si attiva. Quando è
        valorizzato dice a chi chiama in quale stanza sta il vaso: il
        microclima della stanza si passa comunque al passo in casa.
    light_exposure : LightExposure | None, opzionale
        Livello qualitativo di esposizione luminosa del vaso
        (DARK, INDIRECT_BRIGHT, DIRECT_SUN). Usato dal bilancio idrico
        indoor della fase D2 per stimare la radiazione solare media
        giornaliera ricevuta dal vaso. Per i vasi outdoor resta None
        (la radiazione viene dal piranometro della stazione meteo).
    notes : str, opzionale
        Note libere (es. "trapiantato dal balcone alla veranda
        a settembre", "potatura il 15/3", ecc.).

    Geometria derivata
    ------------------
    Le quantità `surface_area_m2`, `substrate_depth_mm`, `fc_mm`,
    `pwp_mm`, `alert_mm`, e il nuovo coefficiente di vaso `kp`, non
    sono campi ma proprietà calcolate al volo dai campi base. È una
    scelta di progetto: queste quantità sono derivabili in modo
    deterministico, e duplicarle introdurrebbe rischio di incoerenza
    se modificassimo i parametri base in futuro.
    """

    label: str
    species: Species
    substrate: Substrate
    pot_volume_l: float
    pot_diameter_cm: float
    location: Location
    planting_date: date
    state_mm: float = field(default=-1.0)
    pot_shape: PotShape = PotShape.CYLINDRICAL
    pot_width_cm: float | None = None
    pot_material: PotMaterial = PotMaterial.PLASTIC
    pot_color: PotColor = PotColor.MEDIUM
    sun_exposure: SunExposure = SunExposure.FULL_SUN
    shelter_level: ShelterLevel = ShelterLevel.STANDARD
    active_depth_fraction: float = 1.0
    # ----- Esposizione alla pioggia (sotto-tappa F tappa 3 fascia 2) -----
    # Frazione [0, 1] della pioggia che effettivamente raggiunge il vaso
    # rispetto a quanto cade sull'area aperta. È una caratteristica del
    # POSIZIONAMENTO geometrico del vaso rispetto a strutture sopra di
    # esso (tetti, balconi superiori, alberi, tettoie). Valori indicativi:
    #
    #   1.0   vaso completamente esposto al cielo (terrazzo scoperto)
    #   0.7   vaso in posizione semi-aperta (sotto un balcone alto ma
    #         con pioggia obliqua che arriva)
    #   0.5   vaso vicino alla ringhiera di un terrazzo coperto
    #   0.3   vaso sotto la chioma di un albero o sotto sporgenza
    #         significativa
    #   0.0   vaso sotto tettoia chiusa, mai bagnato dalla pioggia
    #
    # IMPORTANTE: questo coefficiente modella SOLO l'esposizione
    # geometrica all'aperto. NON modella l'intercezione della chioma
    # fogliare della pianta stessa, che è un fenomeno dinamico
    # dipendente dallo stadio fenologico e di entità marginale per
    # un balcone domestico (vedi discussione di scope del progetto).
    # Il campo si applica solo agli eventi di pioggia naturale via
    # `apply_rainfall_step`; le bagnature manuali tramite
    # `apply_fertigation_step` ricevono il volume pieno
    # indipendentemente da questo coefficiente, perché il giardiniere
    # punta direttamente sul vaso.
    rainfall_exposure: float = 1.0
    # ----- Sottovaso (opzionale) -----
    # Se saucer_capacity_mm è None, il vaso non ha sottovaso e si
    # comporta esattamente come prima dell'estensione (compatibilità
    # retroattiva totale). Se ha un valore, il sottovaso è attivo e
    # i metodi del bilancio orchestrano il trasferimento capillare e
    # l'evaporazione del piattino.
    saucer_capacity_mm: float | None = None
    saucer_state_mm: float = 0.0
    saucer_capillary_rate: float = 0.4
    saucer_evap_coef: float = 0.4
    # Il sottovaso è un secondo serbatoio anche per la chimica (0.47.0):
    # il drenaggio ci porta i sali e i nutrienti che ha tolto al vaso,
    # la risalita li riporta su con l'acqua, l'evaporazione li
    # concentra, il trabocco li porta via in proporzione. Sono stato
    # del vaso come `saucer_state_mm`: chi salva quello salva questi.
    saucer_salt_mass_meq: float = 0.0
    saucer_nutrient_n_mg: float = 0.0
    saucer_nutrient_p_mg: float = 0.0
    saucer_nutrient_k_mg: float = 0.0
    # ----- Stato del dual-Kc (FAO-56 cap. 7) -----
    # Cumulative depletion dello strato superficiale del substrato in mm.
    # Cresce giorno per giorno con l'evaporazione superficiale e si
    # riduce con gli input idrici. È usato solo quando la specie e il
    # substrato supportano entrambi il dual-Kc; in caso contrario il
    # campo è presente ma inerte. Default 0.0 = "substrato appena
    # bagnato", coerente con l'inizializzazione di state_mm a FC.
    de_mm: float = 0.0
    # ----- Stato fenologico: gradi-giorno accumulati -----
    # Calore accumulato dall'impianto, in °C·giorno. Quando è
    # valorizzato E la specie ha le soglie GDD, lo stadio fenologico
    # viene determinato dal calore invece che dai giorni di
    # calendario, rendendo lo sviluppo trasferibile tra climi e
    # stagioni di semina.
    #
    # Il default è None, non 0.0, e la distinzione è deliberata:
    #   None → "non sto tracciando i GDD", si usa il conteggio dei
    #          giorni (comportamento storico). È anche la degradazione
    #          sicura quando un vaso viene ricaricato da una
    #          persistenza che ancora non salva questo campo.
    #   0.0  → "sto tracciando, e l'accumulo è appena iniziato".
    #
    # Si popola da solo, giorno per giorno, quando si usa il cammino
    # meteo (`apply_balance_step_from_weather`), che è l'unico ad
    # avere le temperature. Il cammino legacy che riceve solo ET₀ non
    # può accumulare nulla e lascia il campo invariato.
    gdd_accumulated: float | None = None
    # ----- Stato chimico del substrato (tappa 3 fascia 2) -----
    # Massa salina totale presente nel vaso, in milli-equivalenti. È
    # lo stato canonico della "salinità" del substrato: cresce con le
    # fertirrigazioni ed è (leggermente) diminuita dal drenaggio quando
    # un'aggiunta idrica supera la capacità di campo. L'EC corrente
    # (in mS/cm) è una grandezza derivata, calcolata come property dal
    # rapporto salt_mass_meq / volume_acqua_corrente, e in questo modo
    # cattura automaticamente il fenomeno della concentrazione per
    # evapotraspirazione.
    #
    # Default 0.0: il vaso "appena rinvasato in terriccio fresco" non
    # ha praticamente sali. Per inizializzare un vaso preesistente con
    # storia di fertilizzazione, il chiamante passa il valore esplicito
    # (può stimarlo dalla lettura di un sensore EC del substrato).
    salt_mass_meq: float = 0.0
    # pH del substrato corrente, scala 0-14. È stato mutabile ed evolve
    # nel tempo per fertirrigazioni e piogge secondo il modello di
    # buffering modulato dalla CEC del substrato (sotto-tappa C).
    #
    # Sentinel -1.0: il campo non è stato specificato dal chiamante e
    # __post_init__ risolverà la gerarchia "esplicito > substrato > 7.0"
    # (vedi sotto). Quando il chiamante passa un valore esplicito (per
    # esempio perché ha appena letto il sensore ATO) quello ha la
    # precedenza; quando lascia il default si usa il ph_typical del
    # Substrate; in ultima istanza si ricade sul neutro 7.0.
    ph_substrate: float = -1.0
    # ----- I serbatoi nutritivi: il colore dei sali (2026-09-22) -----
    # Azoto, fosforo (come P₂O₅) e potassio (come K₂O) presenti nel
    # vaso, in milligrammi: le unità delle etichette. Seguono la massa
    # salina — entrano con le concimazioni, escono col drenaggio nella
    # proporzione dei sali e con la pianta, ogni giorno, alla
    # concentrazione che il piano della specie vuole
    # (`science/nutrients.py`). La loro somma in milliequivalenti non
    # supera mai `salt_mass_meq`. Zero per un vaso senza storia; per
    # uno che ne ha, il chiamante li persiste e li ripassa.
    nutrient_n_mg: float = 0.0
    nutrient_p_mg: float = 0.0
    nutrient_k_mg: float = 0.0
    # I micronutrienti dati, col giorno dell'ultima volta: bandierine,
    # non serbatoi («ferro dato il 12/4»).
    micronutrients_given: dict[str, date] = field(default_factory=dict)
    # La carica iniziale del substrato: fino a questa data il vaso
    # è partito pieno col rinvaso (`apply_starter_charge`), e chi legge
    # la riserva può dirlo. None = nessuna carica in corso.
    starter_charge_until: date | None = None
    # L'ultimo passo nutritivo, per chi vuole i numeri del giorno senza
    # tenersi il risultato: non è stato, non si persiste.
    last_nutrient_step: Optional["NutrientStepResult"] = field(
        default=None, repr=False, compare=False,
    )
    # La radiazione al vaso dell'ultimo passo in casa, e da dove veniva
    # (misurata, da una frazione, dal livello di luce): come sopra, non è
    # stato e non si persiste.
    last_indoor_radiation: IndoorRadiation | None = field(
        default=None, repr=False, compare=False,
    )
    # ----- La sonda EC (2026-09-22) -----
    # Il fattore per vaso che porta la lettura apparente della sonda
    # (Hilhorst su Topp, `science/soil_ec.py`) sull'EC della soluzione:
    # uno finché nessuno lo tara a capacità di campo.
    ec_sensor_factor: float = 1.0
    # ----- Coordinate geografiche per Penman-Monteith (tappa 5 sotto-tappa C) -----
    # Latitudine e quota del sito sul livello del mare. Sono opzionali
    # perché il vecchio metodo apply_balance_step (che riceve ET₀ già
    # calcolata) non ne ha bisogno, mentre il nuovo
    # apply_balance_step_from_weather le richiede per orchestrare le
    # chiamate al selettore science.et0.compute_et e al calcolo della
    # radiazione netta.
    #
    # Valori indicativi:
    #   - Milano: latitude_deg=45.47, elevation_m=150.0 (centro città)
    #   - Roma: latitude_deg=41.90, elevation_m=20.0
    #   - balcone alto in città: aggiungi qualche metro alla quota della
    #     città per il piano dell'edificio (ininfluente sotto i 100 m)
    #
    # Convenzione: positiva a nord, negativa a sud per la latitudine.
    # La quota va espressa in metri sul livello del mare.
    latitude_deg: float | None = None
    elevation_m: float | None = None
    # ----- Modello indoor (sotto-tappa D fase 1 tappa 5) -----
    # Quando il vaso è indoor (Location.INDOOR) viene tipicamente
    # associato a una Room del giardino tramite room_id, e ha un
    # livello di esposizione luminosa che il giardiniere attribuisce
    # in base alla posizione del vaso rispetto alle finestre.
    #
    # Per i vasi outdoor entrambi i campi restano None: il modello
    # indoor non si attiva e il bilancio idrico continua a usare il
    # WeatherDay esterno come prima.
    #
    # Quando un vaso indoor non ha una room_id associata, il bilancio
    # idrico indoor (fase D2) richiederà al chiamante di passare
    # esplicitamente i dati ambientali; quando ha la room_id il
    # giardino fa la mappatura automatica.
    #
    # Quando un vaso indoor non ha light_exposure specificato, la
    # fase D2 userà un default conservativo (probabilmente
    # INDIRECT_BRIGHT, ma la decisione è rimandata alla fase D2).
    room_id: str | None = None
    light_exposure: LightExposure | None = None
    # ----- La pianta dentro il vaso (H.1-c di The Pot) -----
    # Le misure della pianta, quando qualcuno le ha prese col metro.
    # Entrano nel modello in due punti: la larghezza della chioma nel
    # coefficiente colturale, attraverso la copertura della bocca del
    # vaso (science.canopy, FAO-56 cap. 9); l'altezza nell'aerodinamica
    # di Penman-Monteith fisico, al posto dell'altezza colturale della
    # specie. Tutte facoltative: senza, il modello è quello di prima —
    # l'altezza della specie e la copertura «come da tabella».
    #
    # L'altezza della chioma (la sola parte fogliosa) entra
    # nell'esponente della copertura al posto dell'altezza della pianta:
    # su un albero con il tronco nudo è la chioma che traspira. Non c'è
    # un fattore «vela al vento» a parte: Penman-Monteith fisico lo ha
    # già dentro, nella resistenza aerodinamica che dipende dall'altezza.
    plant_height_m: float | None = None
    canopy_width_m: float | None = None
    canopy_height_m: float | None = None
    notes: str = ""
    # Il numero del materiale (0.38.0), dopo `notes` per non spostare chi
    # costruisce il vaso per posizione.
    material_factor: float | None = None

    def __post_init__(self) -> None:
        if self.material_factor is not None and self.material_factor <= 0:
            raise ValueError(
                f"Vaso '{self.label}': material_factor deve essere "
                f"positivo se specificato (ricevuto {self.material_factor})."
            )
        if self.pot_volume_l <= 0:
            raise ValueError(
                f"Vaso '{self.label}': pot_volume_l deve essere "
                f"positivo (ricevuto {self.pot_volume_l})."
            )
        if self.pot_diameter_cm <= 0:
            raise ValueError(
                f"Vaso '{self.label}': pot_diameter_cm deve essere "
                f"positivo (ricevuto {self.pot_diameter_cm})."
            )
        if not 0.0 < self.active_depth_fraction <= 1.0:
            raise ValueError(
                f"Vaso '{self.label}': active_depth_fraction deve "
                f"stare in (0, 1] (ricevuto {self.active_depth_fraction})."
            )
        # Validazione di rainfall_exposure: deve essere una frazione
        # in [0, 1]. Il limite inferiore è chiuso (0 è ammesso, indica
        # un vaso che non vede mai la pioggia, equivalente a indoor);
        # il limite superiore è chiuso (1 è il default, vaso completa-
        # mente esposto). Valori sopra 1 sarebbero non fisici (la
        # pioggia caduta sopra il vaso non può essere "amplificata").
        if not 0.0 <= self.rainfall_exposure <= 1.0:
            raise ValueError(
                f"Vaso '{self.label}': rainfall_exposure deve stare "
                f"in [0, 1] (ricevuto {self.rainfall_exposure}). "
                f"È la frazione di pioggia che effettivamente entra "
                f"nel vaso rispetto a quanto cade sull'area aperta."
            )
        # Le misure della pianta: positive se date, e la chioma non più
        # alta della pianta che la porta.
        for nome, valore in (
            ("plant_height_m", self.plant_height_m),
            ("canopy_width_m", self.canopy_width_m),
            ("canopy_height_m", self.canopy_height_m),
        ):
            if valore is not None and valore <= 0:
                raise ValueError(
                    f"Vaso '{self.label}': {nome} deve essere positivo "
                    f"se specificato (ricevuto {valore})."
                )
        if (
            self.canopy_height_m is not None
            and self.plant_height_m is not None
            and self.canopy_height_m > self.plant_height_m
        ):
            raise ValueError(
                f"Vaso '{self.label}': canopy_height_m "
                f"({self.canopy_height_m}) non può superare plant_height_m "
                f"({self.plant_height_m})."
            )
        # Forme non-rotonde richiedono pot_width_cm.
        if (
            self.pot_shape in (PotShape.RECTANGULAR, PotShape.OVAL)
            and (self.pot_width_cm is None or self.pot_width_cm <= 0)
        ):
            raise ValueError(
                f"Vaso '{self.label}': forma {self.pot_shape.value} "
                f"richiede pot_width_cm positivo "
                f"(ricevuto {self.pot_width_cm})."
            )
        # Validazione del sottovaso: se la capacità è specificata, deve
        # essere positiva, e lo stato iniziale non deve eccederla.
        if self.saucer_capacity_mm is not None:
            if self.saucer_capacity_mm <= 0:
                raise ValueError(
                    f"Vaso '{self.label}': saucer_capacity_mm deve "
                    f"essere positivo se specificato "
                    f"(ricevuto {self.saucer_capacity_mm})."
                )
            if self.saucer_state_mm < 0:
                raise ValueError(
                    f"Vaso '{self.label}': saucer_state_mm non può "
                    f"essere negativo (ricevuto {self.saucer_state_mm})."
                )
            if self.saucer_state_mm > self.saucer_capacity_mm:
                raise ValueError(
                    f"Vaso '{self.label}': saucer_state_mm "
                    f"({self.saucer_state_mm}) eccede "
                    f"saucer_capacity_mm ({self.saucer_capacity_mm})."
                )
            if self.saucer_capillary_rate <= 0:
                raise ValueError(
                    f"Vaso '{self.label}': saucer_capillary_rate deve "
                    f"essere positivo "
                    f"(ricevuto {self.saucer_capillary_rate})."
                )
            if self.saucer_evap_coef < 0:
                raise ValueError(
                    f"Vaso '{self.label}': saucer_evap_coef deve "
                    f"essere ≥ 0 (ricevuto {self.saucer_evap_coef})."
                )
        for name in (
            "saucer_salt_mass_meq", "saucer_nutrient_n_mg",
            "saucer_nutrient_p_mg", "saucer_nutrient_k_mg",
        ):
            if getattr(self, name) < 0:
                raise ValueError(
                    f"Vaso '{self.label}': {name} non può essere "
                    f"negativo (ricevuto {getattr(self, name)})."
                )
        # Inizializzazione automatica dello stato a capacità di campo
        # se l'utente non ha fornito un valore esplicito (sentinella -1).
        # Usiamo questa sentinella invece di Optional[float]/None per
        # mantenere il tipo del campo coerente (sempre float) ed evitare
        # branching su None in tutti i metodi.
        if self.state_mm < 0:
            self.state_mm = self.fc_mm

        # Inizializzazione del pH del substrato secondo la gerarchia
        # "esplicito > substrato.ph_typical > neutro 7.0". La sentinella
        # -1.0 ESATTA indica che il chiamante non ha specificato un
        # valore esplicito, quindi consultiamo il substrato. Stesso
        # pattern di state_mm sopra, ma con check stretto invece che
        # "negativo": questo protegge contro errori del chiamante che
        # passa per sbaglio un pH negativo (per esempio per un bug nel
        # calcolo a monte) — un negativo non-sentinel cadrà nel check
        # di range fisico subito sotto e solleverà ValueError.
        if self.ph_substrate == -1.0:
            self.ph_substrate = self.substrate.effective_ph_typical

        # Validazione dello stato chimico finale. ph_substrate deve
        # essere nella scala chimica [0, 14]; salt_mass_meq deve essere
        # non-negativa (zero è il caso "vaso appena rinvasato" perfetta-
        # mente legittimo).
        if not 0.0 < self.ph_substrate < 14.0:
            raise ValueError(
                f"Vaso '{self.label}': ph_substrate="
                f"{self.ph_substrate} è fuori scala chimica (0, 14). "
                f"Verifica il valore passato al costruttore o il "
                f"ph_typical del substrato '{self.substrate.name}'."
            )
        for nome, valore in (
            ("nutrient_n_mg", self.nutrient_n_mg),
            ("nutrient_p_mg", self.nutrient_p_mg),
            ("nutrient_k_mg", self.nutrient_k_mg),
        ):
            if valore < 0:
                raise ValueError(
                    f"Vaso '{self.label}': {nome}={valore} non può essere "
                    f"negativo: un serbatoio vuoto è zero, non un debito."
                )
        if self.ec_sensor_factor <= 0:
            raise ValueError(
                f"Vaso '{self.label}': ec_sensor_factor={self.ec_sensor_factor} "
                f"deve essere positivo: è quanto moltiplicare la lettura della sonda."
            )
        if self.salt_mass_meq < 0:
            raise ValueError(
                f"Vaso '{self.label}': salt_mass_meq="
                f"{self.salt_mass_meq} non può essere negativo. "
                f"Default 0.0 per vaso appena rinvasato."
            )

    # -------------------------------------------------------------------
    #  Proprietà geometriche derivate
    # -------------------------------------------------------------------

    @property
    def surface_area_m2(self) -> float:
        """
        Area della superficie evaporante (sommità del vaso) in m².

        Dispatch sulla forma: vasi rotondi usano il diametro circolare;
        rettangolari moltiplicano i due lati; ovali usano la formula
        dell'ellisse. Il dispatch è la ragione per cui pot_shape e
        pot_width_cm sono campi separati.
        """
        if self.pot_shape == PotShape.CYLINDRICAL:
            return circular_pot_surface_area_m2(self.pot_diameter_cm)
        if self.pot_shape == PotShape.TRUNCATED_CONE:
            return truncated_cone_pot_surface_area_m2(self.pot_diameter_cm)
        if self.pot_shape == PotShape.RECTANGULAR:
            assert self.pot_width_cm is not None  # garantito da __post_init__
            return rectangular_pot_surface_area_m2(
                self.pot_diameter_cm, self.pot_width_cm,
            )
        if self.pot_shape == PotShape.OVAL:
            assert self.pot_width_cm is not None
            return oval_pot_surface_area_m2(
                self.pot_diameter_cm, self.pot_width_cm,
            )
        # Difensivo: in caso di estensione futura dell'enum senza
        # aggiornamento del dispatch, vogliamo un errore loquace
        # invece di un comportamento silenziosamente sbagliato.
        raise ValueError(
            f"Vaso '{self.label}': forma {self.pot_shape!r} non gestita."
        )

    @property
    def substrate_depth_mm(self) -> float:
        """
        Profondità *attiva* del substrato in mm, ovvero la parte
        effettivamente disponibile per le radici e quindi per il
        bilancio idrico.

        Si ottiene moltiplicando la profondità geometrica
        (volume/area) per `active_depth_fraction`. Per i vasi senza
        strato drenante (default) la frazione è 1.0 e questa quantità
        coincide con la profondità totale; per i vasi con drenaggio in
        fondo il volume "attivo" si riduce, e con esso la riserva
        idrica disponibile.
        """
        nominal_depth = pot_substrate_depth_mm(
            self.pot_volume_l, self.surface_area_m2,
        )
        return nominal_depth * self.active_depth_fraction

    @property
    def canopy_cover_fraction(self) -> float | None:
        """
        La frazione della bocca del vaso coperta dalla chioma (``fc``,
        science.canopy), o None se la larghezza non è misurata. Può
        superare 1: in vaso succede spesso.
        """
        if self.canopy_width_m is None:
            return None
        return cover_fraction(self.canopy_width_m, self.surface_area_m2)

    @property
    def cover_height_m(self) -> float | None:
        """
        L'altezza che entra nell'esponente della copertura (FAO-56 eq.
        98): la chioma se misurata, altrimenti la pianta, altrimenti
        l'altezza colturale della specie.
        """
        if self.canopy_height_m is not None:
            return self.canopy_height_m
        if self.plant_height_m is not None:
            return self.plant_height_m
        return self.species.crop_height_m

    @property
    def effective_crop_height_m(self) -> float | None:
        """
        L'altezza colturale per Penman-Monteith fisico: quella della
        pianta se misurata, altrimenti quella della specie.
        """
        if self.plant_height_m is not None:
            return self.plant_height_m
        return self.species.crop_height_m

    @property
    def fc_mm(self) -> float:
        """Capacità di campo del vaso, in mm."""
        return self.substrate.theta_fc * self.substrate_depth_mm

    @property
    def pwp_mm(self) -> float:
        """Punto di appassimento permanente del vaso, in mm."""
        return self.substrate.theta_pwp * self.substrate_depth_mm

    @property
    def alert_mm(self) -> float:
        """
        Soglia di allerta operativa in mm, calcolata con la frazione
        di deplezione specifica della specie. È sotto questo livello
        che il `apply_balance_step` setta `under_alert=True`.
        """
        taw = self.substrate.theta_fc - self.substrate.theta_pwp
        raw_fraction = self.species.depletion_fraction * taw
        return (self.substrate.theta_fc - raw_fraction) * \
            self.substrate_depth_mm

    @property
    def state_theta(self) -> float:
        """Stato corrente espresso come θ adimensionale."""
        return mm_to_theta(self.state_mm, self.substrate_depth_mm)

    @property
    def water_volume_liters(self) -> float:
        """
        Volume corrente di acqua nel substrato, in litri.

        Aggiunto in tappa 3 della fascia 2: serve come denominatore nel
        calcolo dell'EC e in generale in tutti i bilanci di massa
        chimici dove "concentrazione" significa "massa per unità di
        volume di acqua". Lo state_mm è già una colonna d'acqua espressa
        in millimetri sopra la superficie del vaso, e moltiplicandolo
        per l'area in m² (e convertendo l'unità: mm × m² = L) si ottiene
        direttamente il volume.
        """
        return self.state_mm * self.surface_area_m2

    @property
    def ec_at_field_capacity_mscm(self) -> float:
        """
        L'EC che la soluzione avrebbe con i sali del vaso sciolti
        nell'acqua a capacità di campo, in mS/cm: `salt_mass_meq /
        fc_water_volume_l / 10`.

        È la grandezza che il Kn confronta col massimo della specie
        (K1, 2026-12-03). Le soglie del catalogo sono EC PourThru, cioè
        misurate su un vaso annaffiato a fondo e sgocciolato: a
        capacità di contenitore. `ec_substrate_mscm` è invece l'EC del
        momento, che sale mentre il vaso si asciuga senza che sia
        entrato un grammo di sale: confrontarla con quelle soglie
        faceva scattare lo stress per il secco, non per il sale. Questa
        cambia solo quando i sali entrano o escono, ed è il segnale
        lento che FAO-56 chiede (cap. 8: la variazione dell'EC fra due
        irrigazioni non è un fattore di riduzione dell'ET).
        """
        litres = self.fc_water_volume_l
        if litres <= 0:
            return 0.0
        return self.salt_mass_meq / litres / 10.0

    @property
    def ec_substrate_mscm(self) -> float:
        """
        Conducibilità elettrica della soluzione interstiziale del
        substrato, in mS/cm a 25°C.

        Aggiunto in tappa 3 della fascia 2 come grandezza DERIVATA
        dallo stato canonico (salt_mass_meq, state_mm). NON è un campo
        memorizzato — è ricalcolata ad ogni accesso dalla relazione:

            EC [mS/cm]  =  (salt_mass [meq] / water_volume [L]) / 10

        Il fattore 10 è la costante chimica di conversione tra
        concentrazione equivalente molare e EC, valida per soluzioni
        "tipiche" di terreno con cationi misti (calcio, magnesio,
        potassio dominanti). Ha errore approssimativo del 10-15%
        rispetto al calcolo ionico esatto, completamente accettabile
        per i nostri scopi visto che il sensore ATO ha lui stesso
        errori dello stesso ordine.

        Caso degenere: se water_volume_liters è zero (vaso totalmente
        asciutto secondo il modello, situazione patologica di simulazione
        senza calibrazione da sensore), ritorniamo 0.0 per non sollevare
        ZeroDivisionError. È convenzione, non fisica: se davvero il vaso
        fosse a zero acqua i sali sarebbero cristallizzati e l'EC della
        "soluzione" è indefinita.
        """
        if self.water_volume_liters <= 0:
            return 0.0
        meq_per_liter = self.salt_mass_meq / self.water_volume_liters
        return meq_per_liter / 10.0

    # ----- I serbatoi nutritivi (il colore dei sali) -----

    @property
    def nutrient_pools(self) -> NutrientAmounts:
        """I tre serbatoi come quantità, in milligrammi."""
        return NutrientAmounts(self.nutrient_n_mg, self.nutrient_p_mg, self.nutrient_k_mg)

    def set_nutrient_pools(self, pools: NutrientAmounts) -> None:
        """Scrive i serbatoi, ristretti alla massa salina: la loro somma
        in milliequivalenti non può superarla. È la porta per chi porta uno
        stato da fuori (una partenza stimata, una persistenza)."""
        coherent = clamp_to_salts(pools, self.salt_mass_meq)
        self.nutrient_n_mg = coherent.n_mg
        self.nutrient_p_mg = coherent.p_mg
        self.nutrient_k_mg = coherent.k_mg

    _set_nutrient_pools = set_nutrient_pools

    # ----- Il sottovaso come serbatoio di sali -----

    @property
    def saucer_nutrient_pools(self) -> NutrientAmounts:
        """I tre serbatoi del sottovaso, in milligrammi."""
        return NutrientAmounts(
            self.saucer_nutrient_n_mg, self.saucer_nutrient_p_mg, self.saucer_nutrient_k_mg,
        )

    def _set_saucer_nutrient_pools(self, pools: NutrientAmounts) -> None:
        coherent = clamp_to_salts(pools, self.saucer_salt_mass_meq)
        self.saucer_nutrient_n_mg = coherent.n_mg
        self.saucer_nutrient_p_mg = coherent.p_mg
        self.saucer_nutrient_k_mg = coherent.k_mg

    def _drain_into_saucer(
        self,
        water_mm: float,
        salt_meq: float = 0.0,
        nutrients: NutrientAmounts = ZERO,
    ) -> tuple[float, float, float]:
        """
        Il drenaggio del vaso entra nel sottovaso: fino all'orlo, e il
        resto trabocca ed è perso. È la stessa regola per il drenaggio
        del bilancio e per quello di un evento (irrigazione, pioggia).

        I sali e i nutrienti del drenaggio si mescolano a quelli già
        nel sottovaso; il trabocco esce alla concentrazione della
        miscela (mescolamento completo: una semplificazione dichiarata
        in `docs/proposta_sottovaso.md`). Ritorna (mm rimasti nel
        sottovaso, mm traboccati, sali traboccati in meq); tre zeri
        senza sottovaso.
        """
        capacity_mm = self.saucer_capacity_mm
        if capacity_mm is None:
            return 0.0, 0.0, 0.0
        water = self.saucer_state_mm + water_mm
        salts = self.saucer_salt_mass_meq + salt_meq
        pools = self.saucer_nutrient_pools.plus(nutrients)
        overflow_mm = max(0.0, water - capacity_mm)
        salt_overflow_meq = 0.0
        if overflow_mm > 0:
            fraction = overflow_mm / water
            salt_overflow_meq = salts * fraction
            salts -= salt_overflow_meq
            pools = pools.scaled(1.0 - fraction)
        self.saucer_state_mm = min(capacity_mm, water)
        self.saucer_salt_mass_meq = salts
        self._set_saucer_nutrient_pools(pools)
        return water_mm - overflow_mm, overflow_mm, salt_overflow_meq

    def _rise_from_saucer(self, saucer_water_mm: float, capillary_in_mm: float) -> None:
        """
        La risalita porta nel vaso i sali e i nutrienti del sottovaso,
        nella proporzione dell'acqua che sale: `capillary_in_mm` su
        `saucer_water_mm`, l'acqua che c'era un attimo prima. Il pH non
        si muove: quell'acqua era soluzione del substrato.
        """
        if capillary_in_mm <= 0 or saucer_water_mm <= 0:
            return
        fraction = min(1.0, capillary_in_mm / saucer_water_mm)
        salts_up = self.saucer_salt_mass_meq * fraction
        pools_up = self.saucer_nutrient_pools.scaled(fraction)
        remaining = self.saucer_nutrient_pools.minus(pools_up)
        self.saucer_salt_mass_meq -= salts_up
        self._set_saucer_nutrient_pools(remaining)
        self.salt_mass_meq += salts_up
        self._set_nutrient_pools(self.nutrient_pools.plus(pools_up))

    @property
    def fc_water_volume_l(self) -> float:
        """L'acqua del vaso a capacità di campo, in litri."""
        return self.fc_mm * self.surface_area_m2

    def nutrient_targets(self, current_date: date) -> NutrientAmounts | None:
        """
        La concentrazione che il piano della specie vuole nel mese di
        `current_date`, in mg/L di N, P₂O₅ e K₂O — o None se la specie
        non ha un piano.
        """
        targets = self.species.nutrient_targets_mg_per_l
        if targets is None:
            return None
        return NutrientAmounts.from_tuple(targets[current_date.month - 1])

    def nutrient_reserve(self, current_date: date) -> NutrientReserve | None:
        """
        La riserva nutritiva di oggi: la frazione della carica piena
        occupata dal serbatoio più vuoto fra quelli che il piano oggi
        chiede, e quale. None senza piano, o nei mesi in cui il piano
        non chiede niente (senza un bersaglio non c'è una mancanza).
        """
        targets = self.nutrient_targets(current_date)
        if targets is None:
            return None
        return reserve(self.nutrient_pools, targets, self.fc_water_volume_l)

    def nutrient_days_left(self, current_date: date) -> float | None:
        """
        Fra quanti giorni il serbatoio limitante si svuota al ritmo
        dell'ultimo passo: la riserva in giorni, come quella idrica.
        None senza un piano, senza un passo, o se oggi non si mangia.
        """
        step = self.last_nutrient_step
        found = self.nutrient_reserve(current_date)
        if step is None or found is None:
            return None
        rate = step.uptake.get(found.limiting)
        if rate <= 0:
            return None
        return self.nutrient_pools.get(found.limiting) / rate

    def add_nutrients(
        self,
        amounts: NutrientAmounts,
        *,
        salt_meq: float | None = None,
    ) -> None:
        """
        Versa nel vaso dei nutrienti senza acqua: la quota del giorno
        di un concime secco, o una correzione. `salt_meq` è la massa
        salina che accompagna quei nutrienti (un concime porta anche
        sali che non sono N, P o K); senza, si aggiunge il loro
        equivalente in milliequivalenti, così i serbatoi restano dentro
        i sali.
        """
        added_meq = amounts.total_meq if salt_meq is None else salt_meq
        if added_meq < 0:
            raise ValueError(f"Vaso '{self.label}': salt_meq={salt_meq} non può essere negativo.")
        self.salt_mass_meq += max(added_meq, amounts.total_meq)
        self._set_nutrient_pools(self.nutrient_pools.plus(amounts))

    def record_micronutrients(self, symbols: "tuple[str, ...] | list[str]", when: date) -> None:
        """Segna che questi micronutrienti sono stati dati il giorno `when`."""
        for symbol in symbols:
            self.micronutrients_given[str(symbol)] = when

    def apply_starter_charge(self, weeks: int, current_date: date) -> None:
        """
        La carica iniziale del substrato, col rinvaso: il vaso parte con
        i serbatoi alla carica piena del mese in cui il piano chiede di
        più (il substrato è concimato per quelle settimane, non per la
        stagione del vaso), e i sali corrispondenti. Senza piano non c'è
        una carica da dare: si segna solo fino a quando.
        """
        if weeks <= 0:
            raise ValueError(f"Vaso '{self.label}': weeks={weeks} deve essere positivo.")
        self.starter_charge_until = current_date + timedelta(weeks=weeks)
        targets = self.species.nutrient_targets_mg_per_l
        if targets is None:
            return
        peak = NutrientAmounts(*(max(month[i] for month in targets) for i in range(3)))
        charge = full_charge_mg(peak, self.fc_water_volume_l)
        missing = NutrientAmounts(
            *(max(0.0, charge.get(x) - self.nutrient_pools.get(x)) for x in ("n", "p", "k"))
        )
        self.add_nutrients(missing)

    @property
    def substrate_dry_mass_kg(self) -> float:
        """
        Massa secca del substrato presente nel vaso, in chilogrammi.

        Aggiunto in sotto-tappa C della tappa 3 fascia 2: serve come
        input alla formula del buffering del pH durante la fertirrigazione,
        dove il "peso" del substrato nel mescolamento è proporzionale
        alla sua massa fisica × CEC.

        Calcolo: il volume effettivo di substrato è
        `pot_volume_l × active_depth_fraction` (la frazione attiva
        tiene conto dello strato superficiale eventualmente non popolato
        da radici, modellato in tappa 4 della fascia 1). La massa secca
        si ottiene moltiplicando per la densità apparente del substrato
        (`Substrate.bulk_density_kg_l`) quando la dichiara — il catalogo
        di The Pot la deriva dalla ricetta — e altrimenti per la densità
        tipica dei terricci da giardinaggio domestico (0.4 kg/L). Per un
        vaso da 2 L con active_depth_fraction=1 e senza densità si
        ottiene 0.8 kg, valore di riferimento usato negli esempi della
        docstring del modulo `science/fertigation.py`.

        La differenza non è di dettaglio: un litro di torba pesa 0,2 kg,
        uno di terriccio con sabbia e pomice 0,57, uno di sabbia 1,5. La
        massa entra nel tampone del pH moltiplicata per la CEC, e con
        la densità fissa una torba tamponava la metà del dovuto e una
        sabbia il quadruplo.

        Nota: anche con la densità dichiarata è una stima a partire dal
        volume, non un dato misurato. Per il giardiniere che pesa
        effettivamente il substrato prima di rinvasare, il valore reale
        potrebbe differire di qualche decina di percento dalla stima
        (la densità sfusa varia con l'umidità e il costipamento). È
        un'approssimazione coerente con la filosofia di fitosim di
        "modello semplice ma calibrabile".
        """
        from fitosim.science.fertigation import (
            TYPICAL_SUBSTRATE_DENSITY_KG_PER_L,
        )
        active_volume_l = self.pot_volume_l * self.active_depth_fraction
        density = self.substrate.bulk_density_kg_l
        if density is None:
            density = TYPICAL_SUBSTRATE_DENSITY_KG_PER_L
        return active_volume_l * density

    @property
    def kp(self) -> float:
        """
        Coefficiente di vaso Kp, fattore moltiplicativo che modula
        ET_c in base alle caratteristiche fisiche del contenitore.

        Calcolato come prodotto di tre sotto-fattori indipendenti:
        materiale (porosità laterale), colore (assorbimento solare)
        ed esposizione (carico radiativo effettivo). Per un vaso con
        i default (PLASTIC, MEDIUM, FULL_SUN) Kp = 1.00, e il modello
        si comporta come il FAO-56 base. Il materiale è `material_factor`
        quando c'è, altrimenti la tabella di `pot_material`.

        L'esposizione sta qui per l'ET₀ a cielo aperto. Su un'ET₀ che
        è già quella al vaso (il passo in casa) la luce si conterebbe
        due volte: vedi `sun_exposure`.
        """
        return pot_correction_factor(
            material=self.pot_material,
            color=self.pot_color,
            exposure=self.sun_exposure,
            material_factor=self.material_factor,
        )

    # -------------------------------------------------------------------
    #  Metodi di domain logic
    # -------------------------------------------------------------------

    def days_since_planting(self, current_date: date) -> int:
        """
        Numero di giorni trascorsi dall'impianto fino alla data data.

        Può essere negativo se la data di osservazione precede
        l'impianto: in quel caso il caller deve aspettarsi un comportamento
        di "vaso non ancora attivato" — gestito dolcemente da
        `current_stage` che ritorna INITIAL.
        """
        return (current_date - self.planting_date).days

    def current_stage(self, current_date: date) -> PhenologicalStage:
        """
        Stadio FAO-56 in vigore alla data corrente, usato per il Kc.

        Delega a `Species.stage_at`, che seleziona il metodo migliore
        disponibile: calendario stagionale per le perenni, gradi-giorno
        per le annuali che li tracciano, giorni dall'impianto come
        fallback. È l'unico punto da cui il resto del motore ricava lo
        stadio: cambiando qui, il Kc, il dual-Kc e il pianificatore
        seguono.
        """
        return self.species.stage_at(
            current_date, self.planting_date, self.gdd_accumulated,
        )

    def phenology_method(self) -> PhenologyMethod:
        """
        Con quale metodo viene determinato lo stadio di questo vaso.

        Tracciabilità nello stesso spirito di `EtMethod`: dice se lo
        sviluppo è guidato dal calore accumulato (trasferibile tra
        climi), dal calendario stagionale, o dal conteggio dei giorni.
        """
        return self.species.phenology_method(self.gdd_accumulated)

    def growth_stages(self, current_date: date) -> tuple[GrowthStage, ...]:
        """
        Vista botanica degli stadi attivi alla data corrente.

        È il vocabolario osservabile ("sta fiorendo") condiviso con
        The Pot, distinto dallo stadio FAO-56 che pilota il Kc. Può
        contenere più stadi simultanei. Serve alla UI e al feedback
        fenologico, non al calcolo del bilancio idrico.
        """
        return self.species.growth_stages_at(
            current_date, self.planting_date, self.gdd_accumulated,
        )

    @property
    def supports_dual_kc(self) -> bool:
        """
        True se il vaso ha tutti i parametri necessari per il modello
        dual-Kc di FAO-56 cap. 7, ovvero la specie ha i Kcb valorizzati
        e il substrato ha REW e TEW. Quando questo è vero, current_et_c
        e apply_balance_step usano il dual-Kc; altrimenti ricadono sul
        single Kc tradizionale.
        """
        return (
            self.species.supports_dual_kc
            and self.substrate.rew_mm is not None
            and self.substrate.tew_mm is not None
        )

    def _current_et_c_dual_kc(
        self,
        et_0_mm: float,
        current_date: date,
        kn: float = 1.0,
    ) -> tuple[float, float]:
        """
        Calcolo del dual-Kc per il giorno corrente.

        Restituisce una tupla (et_c_total, soil_evaporation), entrambi
        in mm/giorno. La separazione è utile per chi orchestra
        apply_balance_step, che ha bisogno di sapere quanta acqua è
        evaporata dalla superficie per aggiornare De.

        La formula completa è:

            ET_c,act = Kp × (Ks × Kn × Kcb + Ke) × ET_0
            E_actual = Kp × Ke × ET_0  (quota di evaporazione superf.)

        dove Ks e Kn modulano solo Kcb: sono stress della pianta (idrico
        il primo, salino il secondo) e riducono la sua traspirazione,
        come in FAO-56 eq. 80, dove Ks moltiplica il Kcb (quello salino è
        l'eq. 91). Ke ha
        già Kr, che modula la disponibilità della superficie, e non
        risente dello stato chimico: la pressione di vapore di una
        soluzione a qualche mS/cm è quella dell'acqua pura a meno di
        frazioni di punto. Il limite energetico di Ke usa il Kcb di
        chioma, quindi ridurre il Kcb per Kn non gonfia l'evaporazione.
        Il chiamante passa il Kn (default 1.0, modello chimico inerte).
        """
        from fitosim.science.balance import stress_coefficient_ks
        stage = self.current_stage(current_date)
        # Kcb per lo stadio corrente; in dormienza quello del suolo
        # nudo (KCB_BARE_SOIL): nel dual-Kc l'evaporazione è già
        # contabilizzata separatamente da Ke, quindi Kcb è traspirazione
        # pura, e una pianta senza foglie non traspira.
        kcb = effective_kcb(
            self.species, stage, self.growth_stages(current_date),
        )
        # La chioma misurata (H.1-c): il Kcb scala con la copertura
        # della bocca del vaso. Senza misura resta com'è.
        kcb = kcb_from_cover(
            kcb, self.canopy_cover_fraction, self.cover_height_m,
        )
        # Stress coefficient per la traspirazione (modula solo Kcb).
        ks = stress_coefficient_ks(
            current_theta=self.state_theta,
            substrate=self.substrate,
            depletion_fraction=self.species.depletion_fraction,
        )
        # Coefficiente di riduzione superficiale: dipende da De
        # corrente e dai parametri REW/TEW del substrato.
        # REW e TEW ci sono: è la condizione di `supports_dual_kc`.
        rew_mm, tew_mm = self.substrate.rew_mm, self.substrate.tew_mm
        assert rew_mm is not None and tew_mm is not None
        kr = evaporation_reduction_coefficient(
            de_mm=self.de_mm,
            rew_mm=rew_mm,
            tew_mm=tew_mm,
        )
        # Coefficiente di evaporazione superficiale. Il limite
        # energetico usa il Kcb della CHIOMA (non ridotto dalla
        # dormienza): l'ombreggiatura della superficie dipende dalle
        # foglie, e un sempreverde in riposo le ha ancora tutte. Usare
        # qui il Kcb ridotto gonfierebbe artificiosamente
        # l'evaporazione, come se l'energia non traspirata arrivasse
        # al substrato — vero per una decidua spoglia, falso per un
        # sempreverde quiescente. Le due perenni del catalogo sono
        # entrambe sempreverdi; una specie decidua richiederebbe un
        # trattamento dedicato.
        kcb_canopy = kcb_from_cover(
            effective_kcb(self.species, stage),
            self.canopy_cover_fraction,
            self.cover_height_m,
        )
        ke = soil_evaporation_coefficient(kcb=kcb_canopy, kr=kr)
        # ET totale e sua decomposizione. Kn sta sul termine della
        # pianta, non su Ke (vedi docstring).
        et_c_total = self.kp * (ks * kn * kcb + ke) * et_0_mm
        soil_evap = self.kp * ke * et_0_mm
        return et_c_total, soil_evap

    def _current_kn(self) -> float:
        """
        Coefficiente nutrizionale Kn dello stato chimico corrente.

        Calcolato da `science.nutrition.nutritional_factor` a partire
        dall'EC del substrato riportata alla capacità di campo
        (`ec_at_field_capacity_mscm`, K1) e dal massimo del range della
        specie. Il pH non entra (A3, 2026-09-20): è uno stato
        modellato, non misurato, e agisce sulla crescita in settimane,
        non sulla traspirazione del giorno — resta nelle allerte. Vale
        1.0 silenziosamente quando la specie non ha il modello chimico
        configurato (catalogo legacy della fascia 1): l'estensione è
        inerte e retrocompatibile. Import lazy per evitare cicli a
        livello di package.
        """
        from fitosim.science.nutrition import nutritional_factor
        return nutritional_factor(
            species=self.species,
            ec_substrate_mscm=self.ec_at_field_capacity_mscm,
        )

    def current_et_c(self, et_0_mm: float, current_date: date) -> float:
        """
        Evapotraspirazione reale della coltura nel vaso, in mm/giorno.

        È quanto il vaso chiede oggi. Se è al limite inferiore ne esce
        meno: quello che esce davvero è `BalanceStepResult.et_actual`.

        Combina ET₀ del giorno con tutti i moltiplicatori in cascata,
        scegliendo automaticamente tra modello single Kc (default,
        tradizionale FAO-56 cap. 6) e dual-Kc (FAO-56 cap. 7) in base
        ai parametri disponibili. In sotto-tappa D della tappa 3 fascia 2
        è stato aggiunto il fattore nutrizionale Kn che modula il
        risultato in base allo stato chimico del substrato.

        Single Kc (specie/substrato non supportano dual-Kc):

            ET_c,act = Kp × Ks × Kc × Kn × ET_0

        Dual-Kc (specie ha Kcb e substrato ha REW/TEW):

            ET_c,act = Kp × (Ks × Kn × Kcb + Ke) × ET_0

        dove:
          Kc/Kcb vengono dalla biologia della pianta (Species);
          Ke è dinamico nel tempo (dipende da De e dai parametri del
            substrato, calcolato via il modulo science/dual_kc.py);
          Ks viene dallo stato idrico del bulk substrato;
          Kp è il coefficiente di vaso (materiale/colore/esposizione);
          Kn è il fattore nutrizionale (`_current_kn`), calcolato da
            science.nutrition.nutritional_factor a partire dall'EC
            corrente del substrato e dal massimo del range della
            specie (il pH non entra, dal 2026-09-20: è un'allerta, non
            un termine dell'ET). Vale 1.0 silenziosamente quando la specie non ha
            il modello chimico configurato — retrocompat totale con la
            fascia 1. Nel dual-Kc sta sul termine della pianta e non
            su Ke: lo stress chimico riduce la traspirazione, non
            l'evaporazione dal substrato. Nel single Kc l'evaporazione
            è dentro il Kc e Kn (come Ks) inevitabilmente la tocca: è
            il limite noto del single Kc, lo stesso di FAO-56 cap. 6.
        """
        kn = self._current_kn()

        if self.supports_dual_kc:
            et_c_total, _soil_evap = self._current_et_c_dual_kc(
                et_0_mm=et_0_mm, current_date=current_date, kn=kn,
            )
            return et_c_total
        # Cammino tradizionale single Kc: Ks × Kc × ET₀, come
        # `species.actual_et_c`, ma con il Kc passato dalla copertura
        # della chioma (H.1-c) prima di moltiplicare. Con il pavimento
        # del suolo nudo: nel single Kc l'evaporazione sta dentro il Kc.
        from fitosim.science.balance import stress_coefficient_ks
        stage = self.current_stage(current_date)
        kc = kc_from_cover(
            # Vista botanica: in dormienza il Kc è quello del suolo
            # nudo. Per le annuali non produce mai riduzione, quindi è
            # inerte; il riposo agisce solo tramite lo stadio.
            effective_kc(self.species, stage, self.growth_stages(current_date)),
            self.canopy_cover_fraction,
            self.cover_height_m,
            kc_min=KC_BARE_SOIL_FLOOR,
        )
        ks = stress_coefficient_ks(
            current_theta=self.state_theta,
            substrate=self.substrate,
            depletion_fraction=self.species.depletion_fraction,
        )
        return self.kp * ks * kc * et_0_mm * kn

    def apply_balance_step(
        self,
        et_0_mm: float,
        water_input_mm: float,
        current_date: date,
        t_mean_c: float | None = None,
        dli_mol_m2_day: float | None = None,
    ) -> BalanceStepResult:
        """
        Esegue un passo di bilancio idrico (giornaliero) sul vaso — e,
        se la specie ha un piano nutrizionale, il passo dei serbatoi:
        la pianta mangia alla sua traspirazione (`science/nutrients`),
        e `t_mean_c` — la temperatura media del giorno, facoltativa —
        chiude il cancello col freddo; `dli_mol_m2_day` — la luce
        arrivata al vaso nel giorno, facoltativa — lo socchiude quando
        è meno di quella che la specie vuole. Il risultato del passo
        nutritivo resta in `last_nutrient_step`.

        Aggiorna `state_mm` (e, se il sottovaso è presente,
        `saucer_state_mm`) in-place e restituisce il `BalanceStepResult`
        del passo. La progettazione "side-effect + return" è
        deliberatamente esplicita: il caller vede il risultato (per
        notifiche, log, allerte) e sa che lo stato del vaso è cambiato.

        Sequenza giornaliera con sottovaso
        ----------------------------------

        Se il vaso ha un sottovaso attivo (`saucer_capacity_mm` non None),
        la sequenza dei sottopassi giornalieri è:

          1. Il sottovaso perde acqua per evaporazione del piattino,
             proporzionale a ET₀.
          2. Il vaso riceve acqua per risalita capillare dal sottovaso,
             proporzionale al deficit del substrato rispetto a FC.
          3. Si calcola il bilancio idrico standard del vaso (input
             meteo + irrigazione → ET_c → drenaggio).
          4. Il drenaggio del vaso entra nel sottovaso.
          5. Se il sottovaso eccede la capacità, l'eccesso è overflow
             definitivamente perso.

        Se il vaso non ha sottovaso, la sequenza si riduce al solo
        passo 3 — comportamento identico a prima dell'estensione.

        Parametri
        ---------
        et_0_mm : float
            ET di riferimento del giorno, in mm. Nel mondo reale viene
            da Hargreaves-Samani applicata ai dati meteo del sito.
        water_input_mm : float
            Acqua entrata nel vaso oggi (irrigazione + pioggia
            efficace), in mm. Non negativo.
        current_date : date
            Data corrente, usata per determinare lo stadio fenologico.

        Ritorna
        -------
        BalanceStepResult
            Il risultato del bilancio del *vaso* (substrato). Lo stato
            del sottovaso è disponibile direttamente in
            self.saucer_state_mm dopo la chiamata.
        """
        result, _et_c_mm, _soil_evap_mm, transpiration_mm = self._balance_substep(
            et_0_mm=et_0_mm,
            water_input_mm=water_input_mm,
            current_date=current_date,
            hours=24.0,
        )

        # === Passo 7: la pianta mangia (il colore dei sali) ===
        self.last_nutrient_step = self._apply_nutrient_uptake(
            transpiration_mm=transpiration_mm,
            current_date=current_date,
            t_mean_c=t_mean_c,
            dli_mol_m2_day=dli_mol_m2_day,
        )

        return result

    def _balance_substep(
        self,
        et_0_mm: float,
        water_input_mm: float,
        current_date: date,
        hours: float,
    ) -> tuple[BalanceStepResult, float, float, float]:
        """
        I passi 1–6 del bilancio su un passo di `hours` ore: il giorno
        intero (24, `apply_balance_step`) o un blocco (A7,
        `apply_balance_blocks`). Sottovaso, ET_c con Ks sullo stato
        corrente, secchio, drenaggio nel sottovaso, D_e. Ritorna
        (esito, ET_c, evaporazione dal substrato, traspirazione), tutti
        in mm sul passo e tutti quelli usciti davvero, al netto di ciò che
        il limite inferiore ha fermato; i nutrienti li fa il chiamante,
        una volta al giorno (D5 di `domain/blocks.py`).

        L'unico numero che dipende dalla durata è il tasso capillare
        del sottovaso, definito «per giorno»: su un passo più corto
        diventa 1 − (1 − r)^(hours/24) (D4). L'evaporazione del
        piattino è proporzionale a ET₀ e si riscala da sola.
        """
        has_saucer = self.saucer_capacity_mm is not None
        capillary_rate = self.saucer_capillary_rate
        if hours != 24.0:
            capillary_rate = 1.0 - (1.0 - self.saucer_capillary_rate) ** (hours / 24.0)

        # === Passi 1-2: dinamica del sottovaso PRIMA del bilancio ===
        # L'evaporazione e la risalita capillare avvengono "durante la
        # giornata", e il loro effetto sull'acqua disponibile per la
        # pianta è già visibile al momento del bilancio. Modellando
        # questi due flussi prima del bilancio, la pianta "beneficia"
        # dell'acqua risalita anche nel giorno corrente.
        capillary_in = 0.0
        if has_saucer:
            # Passo 1: il sottovaso evapora.
            evap = saucer_evaporation(
                saucer_water_mm=self.saucer_state_mm,
                et_0_mm=et_0_mm,
                coef=self.saucer_evap_coef,
            )
            self.saucer_state_mm -= evap

            # Passo 2: risalita capillare dal sottovaso al substrato.
            deficit = max(0.0, self.fc_mm - self.state_mm)
            capillary_in = capillary_transfer(
                saucer_water_mm=self.saucer_state_mm,
                deficit_mm=deficit,
                rate=capillary_rate,
            )
            self._rise_from_saucer(self.saucer_state_mm, capillary_in)
            self.saucer_state_mm -= capillary_in

        # === Passo 3: bilancio standard del vaso ===
        # L'input d'acqua del vaso include la pioggia/irrigazione
        # esterna più ciò che è risalito per capillarità dal sottovaso.
        # Per il dual-Kc abbiamo bisogno anche della componente di
        # evaporazione superficiale, che useremo dopo per aggiornare
        # de_mm. Quando il dual-Kc non è attivo questa componente non
        # serve e il cammino è quello tradizionale. Il Kn entra qui
        # come in current_et_c: bilancio e diagnostica devono dare lo
        # stesso ET.
        if self.supports_dual_kc:
            et_c_mm, soil_evap_mm = self._current_et_c_dual_kc(
                et_0_mm=et_0_mm, current_date=current_date,
                kn=self._current_kn(),
            )
            transpiration_mm = max(0.0, et_c_mm - soil_evap_mm)
        else:
            et_c_mm = self.current_et_c(et_0_mm, current_date)
            soil_evap_mm = 0.0  # non usato nel cammino single Kc
            transpiration_mm = et_c_mm * TRANSPIRATION_SHARE_SINGLE_KC

        result = water_balance_step_mm(
            current_mm=self.state_mm,
            water_input_mm=water_input_mm + capillary_in,
            et_c_mm=et_c_mm,
            substrate=self.substrate,
            substrate_depth_mm=self.substrate_depth_mm,
            depletion_fraction=self.species.depletion_fraction,
        )
        self.state_mm = result.new_state

        # Quello che il limite ha negato non esce dal vaso: prima si riduce
        # l'evaporazione, poi la traspirazione. La superficie però continua
        # ad asciugarsi anche col grosso del vaso fermo al limite (FAO-56
        # eq. 73 la porta sotto il punto di appassimento), e D_e segue
        # l'evaporazione chiesta: senza, Kr non arriverebbe mai a zero.
        soil_evap_demand_mm = soil_evap_mm
        # Il passo di bilancio dice sempre quanta ET è uscita davvero; se
        # un giorno non lo dicesse, niente è stato negato.
        et_actual = result.et_actual if result.et_actual is not None else et_c_mm
        if et_actual < et_c_mm:
            shortfall = et_c_mm - et_actual
            cut_e = min(soil_evap_mm, shortfall)
            soil_evap_mm -= cut_e
            if self.supports_dual_kc:
                transpiration_mm = max(0.0, transpiration_mm - (shortfall - cut_e))
            else:
                transpiration_mm = et_actual * TRANSPIRATION_SHARE_SINGLE_KC
            et_c_mm = et_actual

        # === Passi 4-5: il drenaggio finisce nel sottovaso ===
        # Il drenaggio in eccesso entra nel piattino, fino al limite di
        # capacità; l'eccesso trabocca ed è perso, con la sua parte dei
        # sali del sottovaso. Questo drenaggio non porta sali suoi: la
        # strada dell'acqua come semplice input non ha chimica.
        if has_saucer:
            self._drain_into_saucer(result.drainage)

        # === Passo 6: aggiornamento di De per il dual-Kc ===
        # Se il dual-Kc è attivo, aggiorniamo la cumulative depletion
        # dello strato superficiale. Solo l'input esterno (water_input_mm
        # = pioggia + irrigazione) ricarica la superficie; la risalita
        # capillare entra dal basso e va al bulk substrato, non alla
        # superficie. È una semplificazione ragionevole per i vasi
        # domestici.
        if self.supports_dual_kc:
            self.de_mm = update_de(
                de_mm_previous=self.de_mm,
                evaporation_mm=soil_evap_demand_mm,
                water_input_mm=water_input_mm,
                tew_mm=self.substrate.tew_mm,  # type: ignore[arg-type]
            )

        return result, et_c_mm, soil_evap_mm, transpiration_mm

    def _apply_nutrient_uptake(
        self,
        transpiration_mm: float,
        current_date: date,
        t_mean_c: float | None,
        dli_mol_m2_day: float | None = None,
    ) -> "NutrientStepResult":
        """
        L'assorbimento del giorno: la traspirazione della pianta in
        litri alla concentrazione del piano, per la frazione di
        alimentazione della specie, il cancello del freddo e il fattore
        di luce, mai più di quello che c'è. Toglie dai serbatoi e dalla
        massa salina i milliequivalenti corrispondenti: il concime è
        sale, e la pianta se lo mangia — quello che la poca luce non le
        fa mangiare resta nel vaso come sale. Senza piano non toglie
        niente.
        """
        transpiration_l = transpiration_mm * self.surface_area_m2
        targets = self.nutrient_targets(current_date)
        gate = temperature_gate(t_mean_c)
        light = light_factor(dli_mol_m2_day, self.species.dli_good_mol_m2_day)
        if targets is None:
            return NutrientStepResult(
                event_date=current_date,
                transpiration_l=transpiration_l,
                uptake=ZERO,
                temperature_gate=gate,
                pools_after=self.nutrient_pools,
                light_factor=light,
                dli_mol_m2_day=dli_mol_m2_day,
            )
        uptake = daily_uptake(
            transpiration_l,
            targets,
            feed_fraction=self.species.nutrient_feed_fraction,
            t_mean_c=t_mean_c,
            available=self.nutrient_pools,
            light_factor=light,
        )
        self.salt_mass_meq = max(0.0, self.salt_mass_meq - uptake.total_meq)
        self._set_nutrient_pools(self.nutrient_pools.minus(uptake))
        return NutrientStepResult(
            event_date=current_date,
            transpiration_l=transpiration_l,
            uptake=uptake,
            temperature_gate=gate,
            pools_after=self.nutrient_pools,
            light_factor=light,
            dli_mol_m2_day=dli_mol_m2_day,
        )

    # -------------------------------------------------------------------
    #  La luce al vaso (2026-11-24)
    # -------------------------------------------------------------------

    def dli_at_pot(
        self,
        open_sky_radiation_mj_m2_day: float,
        light_fraction_override: float | None = None,
    ) -> float | None:
        """
        Il DLI che arriva a questo vaso (mol/m²/giorno) dalla radiazione
        globale del giorno a cielo aperto. La frazione di luce è quella
        passata (una misura al vaso), o per un vaso in casa quella del
        suo `light_exposure`. Per un vaso all'aperto senza una frazione
        misurata torna None: una frazione di luce per esposizione non
        c'è (i fattori di `pot_physics` sono di traspirazione), e non si
        inventa.
        """
        if light_fraction_override is not None:
            return dli_at_pot(open_sky_radiation_mj_m2_day, light_fraction_override)
        if self.location == Location.INDOOR and self.light_exposure is not None:
            return dli_at_pot(
                open_sky_radiation_mj_m2_day, light_fraction(self.light_exposure),
            )
        return None

    def light_sufficiency(self, dli_mol_m2_day: float) -> LightSufficiency | None:
        """
        Il giudizio della luce al vaso contro quella che la specie
        vuole; None se la specie non dichiara il suo fabbisogno.
        """
        requirement = light_requirement_of(self.species)
        if requirement is None:
            return None
        return light_sufficiency(dli_mol_m2_day, requirement)

    def update_from_ec_sensor(
        self,
        bulk_ec_mscm: float,
        *,
        theta: float | None = None,
        temperature_c: float = 25.0,
    ) -> EcUpdateResult | None:
        """
        Allinea la massa salina a una lettura EC della sonda (2026-09-22),
        come `update_from_sensor` allinea l'acqua a una lettura di θ.

        La sonda legge l'EC **apparente** del substrato; qui diventa l'EC
        della soluzione con Hilhorst su Topp (`science/soil_ec.py`) —
        con il θ misurato insieme, o quello del vaso adesso — e col
        fattore del vaso (`ec_sensor_factor`), e da lei la massa salina:
        `salt = EC × 10 × acqua`, l'inverso di `ec_substrate_mscm`. I
        serbatoi nutritivi la seguono nella stessa proporzione — se la
        sonda dice che i sali sono il doppio, lo è anche quello che il
        modello ha contato dentro, non sapendo altro — e restano dentro i
        sali. None se il substrato è troppo asciutto perché la lettura
        dica qualcosa, o il vaso non ha acqua: allora non si tocca niente.
        """
        from fitosim.science.fertigation import EC_TO_MEQ_PER_LITER

        theta_effettivo = self.state_theta if theta is None else theta
        solution = pore_water_ec(
            bulk_ec_mscm,
            theta_effettivo,
            temperature_c=temperature_c,
            factor=self.ec_sensor_factor,
        )
        water_l = self.water_volume_liters
        if solution is None or water_l <= 0:
            return None
        before = self.salt_mass_meq
        predicted = self.ec_substrate_mscm
        after = solution * EC_TO_MEQ_PER_LITER * water_l
        ratio = after / before if before > 0 else 1.0
        self.salt_mass_meq = after
        pools = self.nutrient_pools
        if before > 0:
            pools = pools.scaled(ratio)
        self.set_nutrient_pools(pools)
        return EcUpdateResult(
            observed_bulk_ec_mscm=bulk_ec_mscm,
            theta=theta_effettivo,
            predicted_solution_ec_mscm=predicted,
            observed_solution_ec_mscm=solution,
            salt_mass_before_meq=before,
            salt_mass_after_meq=after,
            ratio=ratio,
        )

    def update_from_sensor(
        self,
        theta_observed: float | None = None,
        *,
        reading: Optional["SoilReading"] = None,
    ) -> SensorUpdateResult:
        """
        Allinea lo stato del vaso a una lettura del sensore di umidità,
        producendo un report diagnostico della discrepanza.

        Il flusso operativo è il seguente: si registra la previsione
        corrente del modello (state_mm e state_theta), si confronta
        con la lettura del sensore, si calcola la discrepanza con
        segno (observed - predicted), si aggiorna state_mm per
        allinearsi al sensore, e si restituisce un SensorUpdateResult
        con tutti i dati raccolti durante l'operazione.

        Una lettura sotto θ_PWP resta com'è: il passo dopo non la alza,
        perché il limite inferiore ferma il flusso e non lo stato, e
        l'acqua che entra si somma tutta.

        Due modalità d'uso
        -------------------

        Il metodo può essere chiamato in due modi alternativi:

          1. **Modalità classica (legacy)**: passando un singolo float
             come `theta_observed`. È la forma usata dal codice scritto
             a tappa 6 della fascia 1, quando i sensori esponevano solo
             θ. Continua a funzionare senza modifiche::

                 result = pot.update_from_sensor(theta_observed=0.32)

          2. **Modalità ricca (tappa 2 fascia 2)**: passando un
             `SoilReading` completo via il parametro keyword-only
             `reading`. È la forma da preferire quando il sensore
             fornisce anche temperatura del substrato, EC, pH,
             come una sonda 7-in-1::

                 result = pot.update_from_sensor(reading=reading)

        Solo uno dei due parametri va passato. Passare entrambi o
        nessuno solleva ValueError per evitare ambiguità.

        Cosa viene aggiornato e cosa NO
        --------------------------------

        Il sensore misura il contenuto idrico medio del bulk del
        substrato a una certa profondità. Lo state_mm del vaso viene
        sovrascritto con il valore desunto dal θ misurato.

        I campi extra del SoilReading (temperature_c, ec_mscm, ph,
        provider_specific) NON aggiornano stati del modello in tappa 2
        perché il modello fisico della fascia 1 non ha ancora le
        variabili `ec_mm` e `ph_current`. Questi campi vengono
        comunque conservati nel SensorUpdateResult ritornato per
        logging diagnostico, presentazione nel dashboard, e per
        future estensioni.

        Quando arriverà la tappa 3 della fascia 2 (fertirrigazione
        EC+pH+Kn), il metodo verrà esteso internamente per usare
        anche EC e pH per aggiornare i nuovi stati. Il codice del
        chiamante non avrà bisogno di modifiche: continuerà a passare
        un SoilReading, e gli effetti sul modello diventeranno più
        ricchi automaticamente.

        Le variabili latenti del modello (saucer_state_mm, de_mm)
        restano invariate per le ragioni discusse nella fascia 1.

        Parametri
        ---------
        theta_observed : float | None
            Forma legacy: lettura del sensore in θ adimensionale [0, 1].
            Solleva ValueError se passato insieme a `reading`.
        reading : SoilReading | None
            Forma ricca: lettura strutturata da un sensore via Protocol.
            Estraiamo `theta_volumetric` per l'aggiornamento di
            state_mm, e gli altri campi vengono propagati nel
            SensorUpdateResult.

        Ritorna
        -------
        SensorUpdateResult
            Report strutturato della discrepanza prima dell'aggiornamento.
            Quando l'aggiornamento è fatto via SoilReading, sono
            valorizzati anche i campi observed_temperature_c,
            observed_ec_mscm, observed_ph e provider_specific.

        Solleva
        -------
        ValueError
            Se theta_observed è fuori dal range fisico [0, 1], oppure
            se entrambi o nessuno dei due parametri viene passato.

        Esempi
        --------
        Aggiornamento singolo dopo una lettura del sensore (legacy):

            >>> pot = Pot(...)
            >>> result = pot.update_from_sensor(theta_observed=0.32)
            >>> if result.is_significant:
            ...     print(f"Drift di {result.discrepancy_mm:.1f} mm")

        Aggiornamento con una lettura completa (un oggetto con gli
        attributi di `SoilReading`):

            >>> reading = lettura_della_sonda(canale=1)
            >>> result = pot.update_from_sensor(reading=reading)
            >>> # I campi extra sono accessibili nel result:
            >>> if result.observed_ec_mscm is not None:
            ...     print(f"EC misurata: {result.observed_ec_mscm} mS/cm")
        """
        # Validazione mutuamente esclusiva: uno dei due parametri va
        # passato, mai entrambi e mai nessuno. Un errore qui è di
        # programmazione, non di runtime: il chiamante ha sbagliato a
        # invocare il metodo.
        if theta_observed is not None and reading is not None:
            raise ValueError(
                "Passare theta_observed OPPURE reading, non entrambi. "
                "theta_observed è la forma legacy (un singolo float), "
                "reading è la forma ricca (un SoilReading completo)."
            )
        if theta_observed is None and reading is None:
            raise ValueError(
                "Specificare theta_observed (forma legacy) o reading "
                "(una lettura completa della sonda). Uno dei due è "
                "obbligatorio."
            )

        # Estrazione del θ effettivo + dei campi extra dal SoilReading.
        # Tutti i campi extra default a None: per la modalità legacy
        # restano None nel SensorUpdateResult finale.
        observed_temperature_c = None
        observed_ec_mscm = None
        observed_ph = None
        provider_specific_data = {}

        if reading is not None:
            theta_effective = reading.theta_volumetric
            observed_temperature_c = reading.temperature_c
            observed_ec_mscm = reading.ec_mscm
            observed_ph = reading.ph
            provider_specific_data = reading.provider_specific
        else:
            # Uno dei due c'è, l'ha controllato la validazione in testa.
            assert theta_observed is not None
            theta_effective = theta_observed

        # Da qui in poi la logica è identica alla forma legacy: il θ
        # estratto va validato e usato per aggiornare state_mm,
        # esattamente come prima della tappa 2.
        if not 0.0 <= theta_effective <= 1.0:
            raise ValueError(
                f"theta_observed deve essere in [0, 1] "
                f"(ricevuto {theta_effective}). Verifica le unità "
                f"del sensore: WH51 fornisce direttamente θ "
                f"adimensionale, ma alcuni firmware lo restituiscono "
                f"in percentuale (0-100) — in quel caso dividi per 100."
            )

        # Snapshot della previsione del modello, prima dell'aggiornamento.
        predicted_theta = self.state_theta
        predicted_mm = self.state_mm
        # Conversione lettura → mm usando la profondità effettiva del
        # substrato (che già tiene conto di active_depth_fraction).
        observed_mm = theta_effective * self.substrate_depth_mm

        # Discrepanze con la convenzione "observed - predicted":
        # positivo = sensore vede più acqua del previsto.
        discrepancy_theta = theta_effective - predicted_theta
        discrepancy_mm = observed_mm - predicted_mm

        # Errore relativo (con segno). Caso degenere: state_mm=0
        # (vaso completamente asciutto secondo il modello). In quel
        # caso il rapporto non è ben definito; ritorniamo 0% come
        # convenzione, il chiamante può usare absolute_error_mm
        # invece se lo trova più informativo.
        relative_error_pct = discrepancy_mm / predicted_mm * 100.0 if predicted_mm > 0 else 0.0

        # ----- Aggiornamento dello stato chimico (sotto-tappa E tappa 3) -----
        #
        # Snapshot dello stato chimico predetto, PRIMA dell'aggiornamento
        # idrico. Lo facciamo qui perché ec_substrate_mscm è una property
        # derivata che cambia automaticamente quando state_mm si modifica:
        # se calcolassimo predicted_ec dopo l'overwrite di state_mm
        # otterremmo un valore "ibrido" che non è né predetto né osservato.
        predicted_ec_mscm = None
        predicted_ph = None
        discrepancy_ec_mscm_value = None
        discrepancy_ph_value = None

        if observed_ec_mscm is not None:
            predicted_ec_mscm = self.ec_substrate_mscm
            discrepancy_ec_mscm_value = observed_ec_mscm - predicted_ec_mscm
        if observed_ph is not None:
            predicted_ph = self.ph_substrate
            discrepancy_ph_value = observed_ph - predicted_ph

        # Aggiornamento dello state_mm: sovrascritto con il valore
        # desunto dalla lettura del sensore. È un overwrite "duro" non
        # una media pesata: assumiamo che il sensore sia più affidabile
        # della previsione del modello, che è l'ipotesi naturale per
        # un sensore di buona qualità come il WH51 o l'ATO 7-in-1.
        self.state_mm = observed_mm

        # Aggiornamento degli stati chimici. Importante: questo viene
        # DOPO l'aggiornamento di state_mm, perché la conversione
        # EC → salt_mass deve usare il nuovo volume d'acqua che è
        # coerente con il θ osservato. Se invertissimo l'ordine
        # avremmo una salt_mass calcolata su un volume "vecchio" e poi
        # uno state_mm aggiornato, producendo un'EC corrente diversa
        # da quella misurata dal sensore. La stessa filosofia che
        # governa il sequencing in apply_step.
        if observed_ec_mscm is not None and self.water_volume_liters > 0:
            # Inversione della relazione EC = salt/(volume*10):
            # salt = EC × volume × 10. Il fattore 10 è la costante
            # documentata in fertigation.py.
            self.salt_mass_meq = (
                observed_ec_mscm * self.water_volume_liters * 10.0
            )
        # Caso degenere: water_volume_liters == 0 (vaso completamente
        # asciutto secondo il sensore). In questa condizione l'EC è
        # indefinita fisicamente (non c'è soluzione). Lasciamo
        # salt_mass_meq invariata: i sali "cristallizzati" tornano
        # in soluzione alla prossima fertirrigazione.

        if observed_ph is not None:
            # Il pH è una grandezza intensiva, non scala col volume:
            # il sensore fornisce direttamente il valore corrente del
            # substrato. Sovrascrittura diretta.
            self.ph_substrate = observed_ph

        return SensorUpdateResult(
            predicted_theta=predicted_theta,
            observed_theta=theta_effective,
            predicted_mm=predicted_mm,
            observed_mm=observed_mm,
            discrepancy_theta=discrepancy_theta,
            discrepancy_mm=discrepancy_mm,
            relative_error_pct=relative_error_pct,
            # Campi extra dalla modalità ricca (None per la legacy).
            observed_temperature_c=observed_temperature_c,
            observed_ec_mscm=observed_ec_mscm,
            observed_ph=observed_ph,
            provider_specific=provider_specific_data,
            # Campi diagnostici chimici (sotto-tappa E).
            predicted_ec_mscm=predicted_ec_mscm,
            predicted_ph=predicted_ph,
            discrepancy_ec_mscm=discrepancy_ec_mscm_value,
            discrepancy_ph=discrepancy_ph_value,
        )

    def water_to_field_capacity(self) -> float:
        """
        Quantità di acqua in mm necessaria a riportare il vaso a
        capacità di campo dallo stato attuale. È il "consiglio di
        irrigazione" più semplice: se l'algoritmo decide di irrigare,
        questa è la dose suggerita.
        """
        return max(0.0, self.fc_mm - self.state_mm)

    def water_to_field_capacity_liters(self) -> float:
        """Stessa cosa di water_to_field_capacity ma in litri."""
        return self.water_to_field_capacity() * self.surface_area_m2

    # ===================================================================
    #  Sotto-tappa C tappa 5 fascia 2: bilancio idrico dai dati meteo grezzi
    # ===================================================================
    #
    # Il metodo apply_balance_step_from_weather che segue è il punto di
    # incontro tra il layer scientifico raffinato della tappa 5 (selettore
    # "best available" delle tre formule di evapotraspirazione) e il
    # bilancio idrico applicativo costruito nelle tappe precedenti.
    #
    # Il chiamante che oggi calcola ET₀ esternamente (con la formula di
    # sua scelta o dal forecast Open-Meteo) e poi chiama il vecchio
    # apply_balance_step continua a poterlo fare; nessuna API esistente
    # è cambiata. Il nuovo metodo aggiunge la possibilità di delegare al
    # Pot la scelta della formula stessa, passando i dati meteo grezzi
    # del giorno e lasciando che il Pot orchestri internamente la
    # chiamata al selettore science.et0.compute_et.

    def apply_balance_step_from_weather(
        self,
        weather: WeatherDay,
        water_input_mm: float,
        current_date: date,
        latitude_deg: float | None = None,
        elevation_m: float | None = None,
    ) -> BalanceStepResult:
        """
        Esegue un passo di bilancio idrico (giornaliero) sul vaso a
        partire dai dati meteo grezzi del giorno, scegliendo
        automaticamente la formula migliore disponibile per ET.

        È il "fratello" di apply_balance_step che riceve invece ET₀
        già calcolata. Il flusso interno è in cinque passi:

          1. Raccoglie tutti i parametri necessari al selettore: le
             temperature dal WeatherDay, latitudine e quota da self
             (o dai parametri espliciti se passati), parametri della
             specie da self.species.
          2. Se i dati meteo aggiuntivi sono completi (umidità, vento,
             radiazione globale), calcola la radiazione netta Rn
             tramite la funzione net_radiation del modulo radiation.
             Altrimenti passa None al selettore per quel parametro.
          3. Chiama il selettore compute_et che produce un EtResult
             con valore numerico e tracciabilità del metodo.
          4. Applica il Kc dello stadio fenologico corrente se il
             selettore ha usato Hargreaves o Penman-Monteith standard
             (entrambi producono ET₀); lascia il valore inalterato se
             il selettore ha usato Penman-Monteith fisico (che produce
             direttamente ET).
          5. Delega al vecchio apply_balance_step passandogli il valore
             di ET appena calcolato. Il BalanceStepResult ritornato
             viene arricchito col campo et_method valorizzato col
             metodo del selettore.

        La logica della distinzione ET vs ET₀ è incapsulata dentro al
        metodo: il chiamante non deve saperla. Per chi consuma
        direttamente le funzioni del layer scientifico (come visto
        nella demo della sotto-tappa B) la stessa logica va
        implementata manualmente.

        Parametri
        ---------
        weather : WeatherDay
            Dati meteo grezzi del giorno. Le temperature sono sempre
            obbligatorie; gli altri tre dati (umidità, vento, radiazione
            solare globale) sono opzionali. Se sono tutti presenti il
            selettore userà Penman-Monteith; se anche uno manca
            ricadrà su Hargreaves.
        water_input_mm : float
            Acqua entrata nel vaso oggi (irrigazione + pioggia
            efficace), in mm. Non negativo.
        current_date : date
            Data corrente, usata per determinare lo stadio fenologico
            della specie (e quindi il Kc da applicare).
        latitude_deg : float, opzionale
            Latitudine del sito. Se None, viene preso da self.latitude_deg;
            se anche quello è None solleva ValueError esplicativo.
        elevation_m : float, opzionale
            Quota del sito. Se None, viene preso da self.elevation_m;
            se anche quello è None solleva ValueError esplicativo.

        Ritorna
        -------
        BalanceStepResult
            Stesso significato del ritorno di apply_balance_step, con
            il campo et_method valorizzato col metodo che il selettore
            ha effettivamente usato (uno dei tre valori dell'enum
            EtMethod).

        Solleva
        -------
        ValueError
            Se latitude_deg ed elevation_m non sono disponibili (né da
            self né dai parametri espliciti). Il messaggio identifica
            esplicitamente quale parametro manca.
        """
        # Risoluzione di latitude_deg ed elevation_m: il chiamante può
        # passarli esplicitamente, altrimenti il metodo usa quelli del
        # Pot stesso. Se nessuno dei due è disponibile, errore esplicito.
        effective_latitude = (
            latitude_deg if latitude_deg is not None else self.latitude_deg
        )
        if effective_latitude is None:
            raise ValueError(
                f"Vaso '{self.label}': latitude_deg non è disponibile. "
                f"Va passata come parametro esplicito al metodo, oppure "
                f"valorizzata sul Pot al momento della costruzione."
            )

        effective_elevation = (
            elevation_m if elevation_m is not None else self.elevation_m
        )
        if effective_elevation is None:
            raise ValueError(
                f"Vaso '{self.label}': elevation_m non è disponibile. "
                f"Va passata come parametro esplicito al metodo, oppure "
                f"valorizzata sul Pot al momento della costruzione."
            )

        # Calcolo di Rn dalla radiazione globale Rs, se Rs è disponibile.
        # La conversione richiede anche umidità e temperature, quindi è
        # ben definita solo quando il dato meteo è "completo per
        # Penman-Monteith". Nei casi parziali passiamo None e il
        # selettore ricadrà su Hargreaves.
        rn_mj_m2_day: float | None = None
        humidity, solar = weather.humidity_relative, weather.solar_radiation_mj_m2_day
        if weather.has_full_weather and humidity is not None and solar is not None:
            j = day_of_year(weather.date_)
            ra = extraterrestrial_radiation(effective_latitude, j)
            # e_a dagli estremi del giorno (A9, 2026-10-21): la stessa che
            # entra nel Penman-Monteith, così R_n e l'ET parlano la stessa
            # lingua (FAO-56 eq. 17 con le umidità estreme, eq. 19 senza).
            _e_s, ea = daily_vapor_pressures(
                weather.t_min, weather.t_max, humidity,
                weather.humidity_min, weather.humidity_max,
            )
            rn_mj_m2_day = net_radiation(
                solar_radiation_mj=solar,
                extraterrestrial_radiation_mj=ra,
                t_max_c=weather.t_max,
                t_min_c=weather.t_min,
                actual_vapor_pressure_kpa=ea,
                elevation_m=effective_elevation,
            )

        # Modulazione del vento ambientale per il riparo del vaso:
        # `shelter_wind_factor` produce 0.30 per SHELTERED, 1.00 per
        # STANDARD (no-op), 1.20 per EXPOSED. La correzione si applica
        # all'INPUT del selettore ET, non al suo output (Kp resta
        # un'altra cosa, vedi `science.pot_physics`). Se il provider
        # meteo non fornisce il vento, lasciamo None: il selettore
        # ripiegherà su Hargreaves-Samani che non lo usa.
        effective_wind_m_s: float | None = None
        if weather.wind_speed_m_s is not None:
            effective_wind_m_s = (
                weather.wind_speed_m_s
                * shelter_wind_factor(self.shelter_level)
            )

        # Chiamata al selettore "best available". Il selettore decide
        # internamente quale formula usare in base ai parametri
        # presenti/assenti, e restituisce un EtResult con valore
        # numerico e tracciabilità del metodo.
        et_result = compute_et(
            t_min=weather.t_min,
            t_max=weather.t_max,
            latitude_deg=effective_latitude,
            j=day_of_year(weather.date_),
            humidity_relative=weather.humidity_relative,
            humidity_min=weather.humidity_min,
            humidity_max=weather.humidity_max,
            wind_speed_m_s=effective_wind_m_s,
            net_radiation_mj_m2_day=rn_mj_m2_day,
            stomatal_resistance_s_m=self.species.stomatal_resistance_s_m,
            crop_height_m=self.effective_crop_height_m,
            elevation_m=effective_elevation,
        )

        # Se il selettore ha usato Penman-Monteith fisico, il valore è
        # già ET effettiva della specie (perché la versione fisica
        # incorpora resistenza stomatica e altezza colturale specifiche).
        # Se ha usato uno degli altri due metodi, il valore è ET₀ e va
        # moltiplicato per il Kc dello stadio fenologico corrente.
        if et_result.method == EtMethod.PENMAN_MONTEITH_PHYSICAL:
            # Il valore è già ET. Per usare la stessa interfaccia del
            # vecchio apply_balance_step, dobbiamo passargli un "ET₀
            # equivalente" che, moltiplicato per Kc, ridia il valore
            # corretto di ET. Ma il vecchio metodo internamente applica
            # actual_et_c che usa Kc, Ks (stress idrico), Kn (nutrizione)
            # eccetera. Il modo cleanest è di applicare la divisione
            # inversa così che il flusso del vecchio metodo riproduca
            # esattamente il valore ET fisico.
            #
            # Recupero del Kc corrente per la divisione inversa.
            #
            # Qui si usa deliberatamente il Kc NON ridotto dalla
            # dormienza: la divisione inversa avviene con `kc_for_stage`
            # mentre il metodo legacy moltiplicherà per `effective_kc`.
            # La differenza tra i due è esattamente il fattore di
            # dormienza, che quindi sopravvive e corregge il risultato
            # fisico. È voluto: Penman-Monteith fisico usa una
            # resistenza stomatica costante, non sa nulla di dormienza,
            # e senza questa correzione sovrastimerebbe il consumo di
            # una pianta quiescente. Usando `effective_kc` anche qui il
            # fattore si semplificherebbe e la dormienza sparirebbe da
            # questo cammino.
            stage = self.current_stage(current_date)
            kc_current = kc_for_stage(self.species, stage)
            # Difesa contro Kc=0 (improbabile ma possibile): in quel
            # caso il vecchio metodo darebbe sempre ET=0, quindi
            # passare un et_0_mm qualunque produrrebbe il risultato
            # corretto. Usiamo et_0_mm = et_value per semplicità.
            if kc_current > 0:
                et_0_for_legacy_method = et_result.value_mm / kc_current
            else:
                et_0_for_legacy_method = et_result.value_mm
        else:
            # Hargreaves o Penman-Monteith standard: il valore è
            # già ET₀, lo passiamo direttamente.
            et_0_for_legacy_method = et_result.value_mm

        # Delega al vecchio apply_balance_step per il bilancio idrico,
        # con la temperatura media del giorno per il cancello
        # dell'assorbimento nutritivo.
        legacy_result = self.apply_balance_step(
            et_0_mm=et_0_for_legacy_method,
            water_input_mm=water_input_mm,
            current_date=current_date,
            t_mean_c=(weather.t_min + weather.t_max) / 2.0,
        )

        # Accumulo dei gradi-giorno della giornata appena simulata.
        # Avviene DOPO il bilancio, così l'ET del giorno usa lo stadio
        # di inizio giornata — stessa convenzione con cui Ks si calcola
        # sul θ di inizio giornata.
        #
        # Si accumula solo se il tracciamento è attivo (campo non None)
        # e la specie ha le soglie: un vaso che non traccia resta sul
        # conteggio dei giorni, senza sorprese.
        t_base = self.species.t_base_c
        if (
            self.gdd_accumulated is not None
            and self.species.supports_gdd
            and t_base is not None
        ):
            self.gdd_accumulated += growing_degree_days(
                t_min=weather.t_min,
                t_max=weather.t_max,
                t_base=t_base,
                t_cap=self.species.t_cap_c,
            )

        # Arricchisco il risultato col campo et_method. Visto che
        # BalanceStepResult è frozen, costruisco un nuovo BalanceStepResult
        # invece di mutare quello esistente.
        return BalanceStepResult(
            new_state=legacy_result.new_state,
            drainage=legacy_result.drainage,
            under_alert=legacy_result.under_alert,
            deficit=legacy_result.deficit,
            et_method=et_result.method,
            et_actual=legacy_result.et_actual,
        )

    def apply_balance_step_from_indoor(
        self,
        microclimate: IndoorMicroclimate,
        water_input_mm: float,
        current_date: date,
        room: Room | None = None,
        outdoor_solar_radiation_mj_m2_day: float | None = None,
        wind_speed_m_s: float | None = None,
        light_exposure_override: LightExposure | None = None,
        global_radiation_at_pot_mj_m2_day: float | None = None,
        light_fraction_override: float | None = None,
    ) -> BalanceStepResult:
        """
        Esegue un passo di bilancio idrico (giornaliero) sul vaso a
        partire dal microclima della stanza indoor, scegliendo
        automaticamente la formula migliore disponibile per ET.

        È il "fratello indoor" di apply_balance_step_from_weather. Il
        flusso interno è simmetrico al fratello outdoor in cinque
        passi:

          1. Valida che microclimate.kind sia DAILY (servono t_min e
             t_max al selettore). INSTANT non è ammesso perché
             rappresenta una lettura puntuale, non un dato giornaliero.
          2. Risolve il light_exposure dalla cascata: parametro
             esplicito → campo del Pot. Serve solo se manca una misura.
          3. Prende la radiazione al vaso dal dato migliore che c'è
             (`indoor.resolve_indoor_radiation`, 2026-11-24): quella
             misurata al vaso quel giorno; poi la radiazione di fuori
             per la frazione misurata del posto; poi per la frazione
             del livello di luce; infine il numero fisso del livello.
             Da quel numero solo vengono la netta per Penman-Monteith
             e la luce utile alla pianta. Il gradino usato resta in
             `last_indoor_radiation`.
          4. Chiama il selettore compute_et con i parametri risolti.
             Il vento è risolto con cascata: parametro esplicito →
             Room.default_wind_m_s → costante globale 0.5.
          5. Applica il Kc se necessario (caso PM standard) e delega
             al vecchio apply_balance_step. Il BalanceStepResult
             ritornato porta il campo et_method valorizzato col
             metodo del selettore.

        La radiazione al vaso è globale; a Penman-Monteith va la netta,
        cioè la parte non riflessa (albedo 0,23), con l'onda lunga
        netta a zero: in una stanza la chioma scambia con pareti e
        vetri, non col cielo, e quello scambio non si conosce (vedi
        `science/indoor`).

        Parametri
        ---------
        microclimate : IndoorMicroclimate
            Dati ambientali della stanza per il giorno. Deve avere
            kind=DAILY, con t_min e t_max popolati e coerenti.
            Tipicamente costruito dal chiamante a partire dai dati
            storici dell'API Ecowitt history del sensore WN31.
        water_input_mm : float
            Acqua entrata nel vaso oggi (irrigazione manuale), in mm.
            Non negativa. Per i vasi indoor non c'è pioggia naturale.
        current_date : date
            Data corrente, usata per determinare lo stadio fenologico
            della specie.
        room : Room, opzionale
            La Room di appartenenza del vaso, per il suo vento. Se None
            si usa il default globale del vento.
        outdoor_solar_radiation_mj_m2_day : float, opzionale
            Radiazione globale outdoor del giorno, dal piranometro
            della stazione meteo esterna. Se popolata si usa il modo
            continuo della stima della radiazione indoor (più
            accurato); altrimenti si usa il modo categoriale fisso.
        wind_speed_m_s : float, opzionale
            Override del vento. Se None usa room.default_wind_m_s
            (se presente) o la costante globale.
        light_exposure_override : LightExposure, opzionale
            Override del livello di esposizione luminosa del vaso.
            Se None usa self.light_exposure; se anche quello è None
            e non c'è una misura solleva ValueError.
        global_radiation_at_pot_mj_m2_day : float, opzionale
            La radiazione globale **misurata al vaso** nel giorno, in
            MJ/m². Quando c'è sostituisce ogni stima. Da un sensore in
            lux: `light.shortwave_from_illuminance(lux_ora)`.
        light_fraction_override : float, opzionale
            La frazione della luce di fuori che arriva al vaso, misurata
            sul posto (0–1). Vale con la radiazione di fuori, per i
            giorni in cui la misura al vaso manca.

        Ritorna
        -------
        BalanceStepResult
            Stesso significato del ritorno di apply_balance_step,
            con il campo et_method valorizzato col metodo del
            selettore.

        Solleva
        -------
        ValueError
            Se microclimate.kind non è DAILY, se né
            light_exposure_override né self.light_exposure sono
            popolati, o se altri parametri di base sono invalidi.
        """
        # Step 1: validazione del kind del microclimate.
        if microclimate.kind != MicroclimateKind.DAILY:
            raise ValueError(
                f"Vaso '{self.label}': apply_balance_step_from_indoor "
                f"richiede IndoorMicroclimate con kind=DAILY (ricevuto "
                f"{microclimate.kind.value}). Il bilancio giornaliero "
                f"ha bisogno di t_min e t_max della giornata, che il "
                f"caso INSTANT non fornisce. Costruisci il microclimate "
                f"DAILY a partire dai dati storici dell'API Ecowitt "
                f"history del sensore WN31."
            )

        # Step 2: risoluzione del light_exposure con la cascata.
        effective_exposure = (
            light_exposure_override
            if light_exposure_override is not None
            else self.light_exposure
        )
        measured = global_radiation_at_pot_mj_m2_day is not None or (
            light_fraction_override is not None
            and outdoor_solar_radiation_mj_m2_day is not None
        )
        if effective_exposure is None and not measured:
            raise ValueError(
                f"Vaso '{self.label}': light_exposure non disponibile. "
                f"Va specificato come campo del Pot al momento della "
                f"costruzione (consigliato), oppure passato come "
                f"light_exposure_override al metodo — o si passa la "
                f"radiazione misurata al vaso."
            )

        # Step 3: la radiazione al vaso, dal dato migliore che c'è: la
        # misura, la frazione misurata, la frazione del livello di luce,
        # il numero fisso. A Penman-Monteith va la netta, non la globale
        # (N2, 2026-11-24): la parte riflessa via, l'onda lunga a zero.
        radiation = resolve_indoor_radiation(
            exposure=effective_exposure,
            outdoor_radiation_mj_m2_day=outdoor_solar_radiation_mj_m2_day,
            global_radiation_at_pot_mj_m2_day=global_radiation_at_pot_mj_m2_day,
            measured_light_fraction=light_fraction_override,
        )
        self.last_indoor_radiation = radiation
        radiation_mj_m2_day = radiation.net_mj_m2_day

        # Step 4: risoluzione del vento con la cascata.
        # Override esplicito > Room.default_wind_m_s > DEFAULT_INDOOR_WIND_M_S.
        # La costante DEFAULT_INDOOR_WIND_M_S vive in domain.room ed è
        # accessibile attraverso il modulo.
        from fitosim.domain.room import DEFAULT_INDOOR_WIND_M_S
        if wind_speed_m_s is not None:
            effective_wind = wind_speed_m_s
        elif room is not None:
            effective_wind = room.default_wind_m_s
        else:
            effective_wind = DEFAULT_INDOOR_WIND_M_S

        # Step 5: chiamata al selettore "best available" con i
        # parametri risolti. Il selettore decide la formula in base
        # ai parametri della specie (rs e h) e ai dati meteo.
        # Per indoor la latitudine e la quota sono usate solo dal
        # ramo Hargreaves, che indoor è raramente attivato perché
        # abbiamo sempre umidità dal sensore WN31. Usiamo la
        # latitudine del Pot se disponibile, oppure un valore di
        # default che riflette latitudini italiane.
        from fitosim.science.radiation import day_of_year
        latitude_for_selector = (
            self.latitude_deg if self.latitude_deg is not None else 45.0
        )
        elevation_for_selector = (
            self.elevation_m if self.elevation_m is not None else 100.0
        )

        # Un microclima DAILY ha minima e massima: lo valida
        # `IndoorMicroclimate`, e il tipo l'abbiamo controllato in testa.
        room_t_min, room_t_max = microclimate.t_min, microclimate.t_max
        assert room_t_min is not None and room_t_max is not None
        et_result = compute_et(
            t_min=room_t_min,
            t_max=room_t_max,
            latitude_deg=latitude_for_selector,
            j=day_of_year(current_date),
            humidity_relative=microclimate.humidity_relative,
            wind_speed_m_s=effective_wind,
            net_radiation_mj_m2_day=radiation_mj_m2_day,
            stomatal_resistance_s_m=self.species.stomatal_resistance_s_m,
            crop_height_m=self.effective_crop_height_m,
            elevation_m=elevation_for_selector,
        )

        # Stessa logica della sotto-tappa C per gestire la distinzione
        # ET vs ET₀ in base al metodo restituito dal selettore.
        if et_result.method == EtMethod.PENMAN_MONTEITH_PHYSICAL:
            stage = self.current_stage(current_date)
            kc_current = kc_for_stage(self.species, stage)
            if kc_current > 0:
                et_0_for_legacy_method = et_result.value_mm / kc_current
            else:
                et_0_for_legacy_method = et_result.value_mm
        else:
            et_0_for_legacy_method = et_result.value_mm

        # La luce contata una volta (D2, 2026-11-24): la radiazione
        # della stanza è già quella al vaso, e Kp la ridurrebbe ancora
        # col fattore di esposizione. Si divide prima, come per il Kc.
        # Col default (FULL_SUN) il fattore vale 1.
        et_0_for_legacy_method /= exposure_correction_factor(self.sun_exposure)

        # La luce al vaso, per l'assorbimento, dalla stessa radiazione
        # globale — quando è di quel giorno. Il numero fisso del livello
        # è uguale tutto l'anno e darebbe a dicembre la luce di giugno:
        # lì il DLI non si dà.
        dli = (
            dli_from_shortwave(radiation.global_mj_m2_day)
            if radiation.follows_the_day
            else None
        )

        # Delega al vecchio apply_balance_step per il bilancio idrico,
        # esattamente come fa il fratello outdoor.
        legacy_result = self.apply_balance_step(
            et_0_mm=et_0_for_legacy_method,
            water_input_mm=water_input_mm,
            current_date=current_date,
            dli_mol_m2_day=dli,
        )

        # Arricchisco il risultato col campo et_method.
        return BalanceStepResult(
            new_state=legacy_result.new_state,
            drainage=legacy_result.drainage,
            under_alert=legacy_result.under_alert,
            deficit=legacy_result.deficit,
            et_method=et_result.method,
            et_actual=legacy_result.et_actual,
        )

    # ===================================================================
    #  Sotto-tappa C tappa 3 fascia 2: metodi di fertirrigazione
    # ===================================================================

    def apply_fertigation_step(
        self,
        volume_l: float,
        ec_mscm: float,
        ph: float,
        current_date: date,
        nutrients_mg_per_l: NutrientAmounts | None = None,
    ) -> "FertigationResult":
        """
        Applica un evento di fertirrigazione al vaso, aggiornando in-place
        sia lo stato idrico (state_mm, drainage) sia lo stato chimico
        (salt_mass_meq, ph_substrate) — e i serbatoi nutritivi, se la
        soluzione dichiara la sua concentrazione (`nutrients_mg_per_l`,
        in mg/L di N, P₂O₅, K₂O): entrano `volume × concentrazione`, ed
        escono col drenaggio nella proporzione dei sali (il nitrato un
        po' di più). Una soluzione senza concentrazione dichiarata —
        l'acqua, la pioggia — non porta nutrienti, ma dilava lo stesso.

        È il duale chimico di `apply_balance_step` per il bilancio idrico:
        prende un singolo evento (volume di soluzione, EC, pH) e
        produce un'evoluzione coerente di tutti gli stati del vaso.

        Cosa succede in sequenza
        ------------------------

        Il metodo orchestra tre operazioni:

          1. **Calcolo del bilancio chimico** via la funzione
             `fertigation_step` di `science/fertigation.py`. Questa
             determina la massa salina finale, il drenaggio salino,
             il volume drenato, e il nuovo pH.

          2. **Applicazione al stato idrico**: lo state_mm viene
             aggiornato come `state_mm + water_input_mm - drainage_mm`,
             dove water_input_mm è il volume entrante convertito in mm
             di colonna d'acqua, e drainage_mm è il volume drenato
             ottenuto dal calcolo chimico (per coerenza con la
             stessa quantità del bilancio salino).

          3. **Applicazione al stato chimico**: salt_mass_meq e
             ph_substrate vengono aggiornati ai valori finali calcolati.

        Parametri
        ---------
        volume_l : float
            Volume di soluzione in arrivo, in litri. Non-negativo.
        ec_mscm : float
            Conducibilità elettrica della soluzione, in mS/cm a 25°C.
            Non-negativa. Per acqua del rubinetto milanese tipica
            usare 0.5; per BioBizz Bio-Grow al dosaggio raccomandato
            usare 2.0-2.5; per pioggia naturale usare 0 (oppure
            chiama direttamente `apply_rainfall_step`).
        ph : float
            pH della soluzione, scala 0-14. Per acqua del rubinetto
            milanese usare 7.5; per BioBizz al dosaggio standard
            usare 6.0-6.5; per pioggia naturale 5.6.
        current_date : date
            Data dell'evento, propagata al record di risultato per il
            logging. Non influenza il calcolo (la fertirrigazione è
            modellata come istantanea).

        Ritorna
        -------
        FertigationResult
            Record strutturato con tutti i dati prodotti: massa salina
            iniziale e finale, drenaggio idrico e salino, pH iniziale
            e finale, volumi convertiti per il logging, data dell'evento.

        Solleva
        -------
        ValueError
            Per parametri fisicamente impossibili (volume negativo, EC
            negativa, pH fuori scala).
        """
        # Import lazy per evitare ciclicità tra domain e science
        # all'inizializzazione del modulo.
        from fitosim.science.fertigation import fertigation_step

        # Snapshot dello stato pre-evento per il logging del result.
        salt_before = self.salt_mass_meq
        ph_before = self.ph_substrate
        water_volume_before_l = self.water_volume_liters

        # Calcolo del bilancio chimico (delega al modulo science).
        chemistry_result = fertigation_step(
            salt_mass_before_meq=salt_before,
            ph_before=ph_before,
            water_volume_before_l=water_volume_before_l,
            water_input_l=volume_l,
            ec_input_mscm=ec_mscm,
            ph_input=ph,
            fc_water_volume_l=self.fc_mm * self.surface_area_m2,
            cec_meq_per_100g=self.substrate.effective_cec_meq_per_100g,
            substrate_dry_mass_kg=self.substrate_dry_mass_kg,
        )

        # Conversione del volume drenato da L a mm per coerenza con
        # state_mm. Il drainage in litri / area superficie = mm.
        drainage_mm = chemistry_result.water_drained_l / self.surface_area_m2

        # Conversione del volume entrante da L a mm.
        water_input_mm = volume_l / self.surface_area_m2

        # Aggiornamento dello state_mm: input - drainage. Il bilancio
        # idrico per un evento di fertirrigazione è puro: niente ET
        # (modellata in apply_balance_step su scala giornaliera
        # separata), solo input idrico ed eventuale drenaggio.
        self.state_mm = self.state_mm + water_input_mm - drainage_mm

        # Aggiornamento degli stati chimici ai valori finali.
        self.salt_mass_meq = chemistry_result.salt_mass_after_meq
        self.ph_substrate = chemistry_result.ph_after

        # I serbatoi nutritivi: dentro con l'etichetta, fuori col
        # drenaggio nella frazione con cui sono usciti i sali.
        added = nutrients_mg_per_l.scaled(volume_l) if nutrients_mg_per_l is not None else ZERO
        pools = self.nutrient_pools.plus(added)
        total_before_drain = salt_before + chemistry_result.salt_mass_added_meq
        drained_pools = ZERO
        if chemistry_result.salt_mass_drained_meq > 0 and total_before_drain > 0:
            drained_fraction = min(
                1.0, chemistry_result.salt_mass_drained_meq / total_before_drain,
            )
            drained_pools = leached(pools, drained_fraction)
            pools = pools.minus(drained_pools)
        self._set_nutrient_pools(pools)

        # Il drenaggio dell'evento non sparisce: col sottovaso ci entra,
        # con i sali e i nutrienti che ha tolto al vaso.
        has_saucer = self.saucer_capacity_mm is not None
        saucer_in_mm, saucer_overflow_mm, saucer_salt_overflow_meq = self._drain_into_saucer(
            drainage_mm, chemistry_result.salt_mass_drained_meq, drained_pools,
        )

        return FertigationResult(
            event_date=current_date,
            volume_input_l=volume_l,
            volume_input_mm=water_input_mm,
            ec_input_mscm=ec_mscm,
            ph_input=ph,
            salt_mass_before_meq=salt_before,
            salt_mass_after_meq=chemistry_result.salt_mass_after_meq,
            salt_mass_added_meq=chemistry_result.salt_mass_added_meq,
            salt_mass_drained_meq=chemistry_result.salt_mass_drained_meq,
            water_drained_l=chemistry_result.water_drained_l,
            water_drained_mm=drainage_mm,
            ph_before=ph_before,
            ph_after=chemistry_result.ph_after,
            ph_delta=chemistry_result.ph_delta,
            saucer_in_mm=saucer_in_mm,
            saucer_overflow_mm=saucer_overflow_mm,
            saucer_salt_in_meq=(
                chemistry_result.salt_mass_drained_meq if has_saucer else 0.0
            ),
            saucer_salt_overflow_meq=saucer_salt_overflow_meq,
        )

    def apply_rainfall_step(
        self,
        volume_l: float,
        current_date: date,
    ) -> "FertigationResult":
        """
        Applica un evento di pioggia naturale al vaso, internamente
        chiamando `apply_fertigation_step` con i valori canonici della
        pioggia: EC=0 e pH=5.6.

        Il pH 5.6 è il valore "letterario" della pioggia naturale,
        corrispondente all'equilibrio dell'acqua pura con la CO₂
        atmosferica. La pioggia urbana milanese può essere leggermente
        più acida (5.0-5.5) per via degli ossidi di azoto del traffico,
        ma 5.6 è il valore convenzionale dei manuali di chimica del
        suolo. Se vorrai personalizzare il valore per la tua zona
        geografica, puoi usare `apply_fertigation_step` direttamente
        passando il pH che preferisci.

        L'EC della pioggia è praticamente nulla (acqua "distillata"
        dal punto di vista del bilancio salino), quindi la pioggia
        non aggiunge sali al vaso ma può rimuoverne via drenaggio se
        è abbondante. È esattamente il fenomeno della "lisciviazione
        naturale" che lava progressivamente i substrati outdoor.

        Coefficiente di esposizione (sotto-tappa F tappa 3 fascia 2)
        ------------------------------------------------------------

        Il volume di pioggia che effettivamente raggiunge il substrato
        è modulato dal campo `rainfall_exposure` del Pot, che è una
        frazione [0, 1] del volume nominale ricevuto. Vasi sotto un
        balcone superiore, sotto la chioma di un albero, o vicino a
        ringhiere coperte ricevono solo una frazione della pioggia
        caduta sull'area aperta. Il volume "intercettato" (volume
        nominale × (1 - rainfall_exposure)) viene riportato nei due
        campi diagnostici `volume_intercepted_l` e
        `volume_intercepted_mm` del FertigationResult per il logging
        del giardiniere.

        Esempio: se piove 10 mm su un'area di 0.025 m² (vaso da 18 cm
        di diametro) il volume nominale è 0.25 L; con rainfall_exposure
        di 0.5 il vaso riceve 0.125 L di pioggia effettiva e altri
        0.125 L sono intercettati dalla copertura sopra il vaso.

        Parametri
        ---------
        volume_l : float
            Volume di pioggia caduta sull'area del vaso al cielo
            aperto, in litri. È la quantità "nominale" prima
            dell'applicazione del coefficiente di esposizione. Va
            calcolato dal chiamante moltiplicando i mm di pioggia
            caduti per l'area di intercettazione del vaso
            (`surface_area_m2`).
        current_date : date
            Data dell'evento.

        Ritorna
        -------
        FertigationResult
            Stesso tipo di risultato di apply_fertigation_step, con
            in più i campi `volume_intercepted_l` e
            `volume_intercepted_mm` valorizzati che documentano
            l'eventuale frazione di pioggia intercettata.
        """
        from dataclasses import replace

        from fitosim.science.fertigation import RAINFALL_EC_MSCM, RAINFALL_PH

        # Calcolo del volume effettivamente entrato nel vaso e di
        # quello intercettato dalla copertura sopra. Il caso degenere
        # rainfall_exposure = 1.0 (default) produce volume_effective
        # uguale al nominale e volume_intercepted zero — comportamento
        # identico a prima della sotto-tappa F.
        volume_effective_l = volume_l * self.rainfall_exposure
        volume_intercepted_l = volume_l - volume_effective_l
        volume_intercepted_mm = (
            volume_intercepted_l / self.surface_area_m2
            if self.surface_area_m2 > 0 else 0.0
        )

        # Chiamata della logica chimica con il volume effettivo, non
        # con quello nominale. Internamente apply_fertigation_step
        # tratterà volume_effective come il volume entrante "vero"
        # del bilancio chimico.
        result = self.apply_fertigation_step(
            volume_l=volume_effective_l,
            ec_mscm=RAINFALL_EC_MSCM,
            ph=RAINFALL_PH,
            current_date=current_date,
        )

        # Arricchimento del result con i due campi diagnostici della
        # pioggia. dataclasses.replace produce una nuova istanza
        # immutabile con solo i due campi aggiuntivi popolati,
        # preservando tutti gli altri campi del result originale.
        return replace(
            result,
            volume_intercepted_l=volume_intercepted_l,
            volume_intercepted_mm=volume_intercepted_mm,
        )

    def apply_step(
        self,
        et_0_mm: float,
        current_date: date,
        fertigation_volume_l: float = 0.0,
        fertigation_ec_mscm: float = 0.0,
        fertigation_ph: float = 7.0,
        rainfall_volume_l: float = 0.0,
        fertigation_nutrients_mg_per_l: NutrientAmounts | None = None,
        t_mean_c: float | None = None,
        dli_mol_m2_day: float | None = None,
    ) -> "FullStepResult":
        """
        Orchestratore completo del passo giornaliero del vaso: combina
        in sequenza il bilancio idrico (ET, perdite per evapotraspirazione)
        con l'eventuale evento di fertirrigazione e/o l'eventuale
        evento di pioggia naturale.

        È il metodo da preferire quando il chiamante vuole simulazione
        chimica completa, perché orchestra correttamente la sequenza
        degli eventi nella giornata e produce un report unificato.

        Sequenza degli eventi
        ---------------------

        Il metodo applica gli eventi in questo ordine:

          1. **Pioggia naturale** (se rainfall_volume_l > 0): il
             modello la considera "del mattino", quindi viene applicata
             prima che la giornata di evapotraspirazione consumi acqua.
             Questo riproduce il caso pratico della pioggia notturna
             che il giardiniere trova al mattino.

          2. **Fertirrigazione** (se fertigation_volume_l > 0):
             applicata dopo l'eventuale pioggia. Il caso "il
             giardiniere fertirriga di mattina perché ha visto che
             non ha piovuto" è ben rappresentato perché tipicamente
             c'è solo uno dei due in un giorno specifico.

          3. **Evapotraspirazione** giornaliera tramite il bilancio
             idrico standard, applicata sull'eventuale stato già
             modificato dagli eventi 1 e 2.

        Significato della sequenza
        --------------------------

        Quando piove al mattino, il vaso si bagna prima che il sole
        di mezzogiorno faccia evaporare. Quindi i sali in arrivo (zero
        per la pioggia, ma non lo sono per la fertirrigazione) vengono
        applicati al vaso "umido" e l'eventuale drenaggio ne porta via
        una parte. Solo dopo, il bilancio idrico di FAO-56 calcola
        l'evapotraspirazione del giorno sulla base dello stato idrico
        post-eventi.

        Parametri
        ---------
        et_0_mm : float
            Evapotraspirazione di riferimento del giorno, in mm.
        current_date : date
            Data del passo. Usata per il modello fenologico (Kc dello
            stadio corrente), per il logging, e per il dual-Kc.
        fertigation_volume_l : float, opzionale
            Volume di soluzione fertilizzante (default 0 = niente
            fertirrigazione).
        fertigation_ec_mscm : float, opzionale
            EC del fertilizzante (ignorato se volume_l=0).
        fertigation_ph : float, opzionale
            pH del fertilizzante (default 7.0, comunque ignorato se
            volume_l=0).
        rainfall_volume_l : float, opzionale
            Volume di pioggia raccolta (default 0 = niente pioggia).
        fertigation_nutrients_mg_per_l : NutrientAmounts, opzionale
            La concentrazione della soluzione in N, P₂O₅, K₂O (mg/L):
            i serbatoi nutritivi si riempiono di `volume × concentrazione`.
        t_mean_c : float, opzionale
            La temperatura media del giorno, per il cancello del freddo
            sull'assorbimento nutritivo.

        Ritorna
        -------
        FullStepResult
            Record che aggrega il BalanceStepResult del bilancio idrico
            e gli eventuali FertigationResult di pioggia e/o
            fertirrigazione applicati, più il passo dei serbatoi.
        """
        rainfall_result = None
        fertigation_result = None

        # Step 1: pioggia naturale (se presente).
        if rainfall_volume_l > 0:
            rainfall_result = self.apply_rainfall_step(
                volume_l=rainfall_volume_l,
                current_date=current_date,
            )

        # Step 2: fertirrigazione (se presente).
        if fertigation_volume_l > 0:
            fertigation_result = self.apply_fertigation_step(
                volume_l=fertigation_volume_l,
                ec_mscm=fertigation_ec_mscm,
                ph=fertigation_ph,
                current_date=current_date,
                nutrients_mg_per_l=fertigation_nutrients_mg_per_l,
            )

        # Step 3: bilancio idrico giornaliero. Il water_input_mm
        # passato qui è zero perché eventuali input li abbiamo già
        # applicati ai due step precedenti.
        balance_result = self.apply_balance_step(
            et_0_mm=et_0_mm,
            water_input_mm=0.0,
            current_date=current_date,
            t_mean_c=t_mean_c,
            dli_mol_m2_day=dli_mol_m2_day,
        )

        return FullStepResult(
            event_date=current_date,
            balance_result=balance_result,
            rainfall_result=rainfall_result,
            fertigation_result=fertigation_result,
            nutrient_result=self.last_nutrient_step,
        )

    def apply_step_from_weather(
        self,
        weather: WeatherDay,
        current_date: date,
        fertigation_volume_l: float = 0.0,
        fertigation_ec_mscm: float = 0.0,
        fertigation_ph: float = 7.0,
        rainfall_volume_l: float = 0.0,
        latitude_deg: float | None = None,
        elevation_m: float | None = None,
        fertigation_nutrients_mg_per_l: NutrientAmounts | None = None,
    ) -> "FullStepResult":
        """
        Orchestratore completo del passo giornaliero a partire dai dati
        meteo grezzi.

        È il "fratello" di apply_step che riceve invece et_0_mm già
        calcolata. Mantiene identica la sequenza degli eventi (pioggia
        → fertirrigazione → bilancio idrico) ma usa internamente
        apply_balance_step_from_weather per lo step 3, lasciando al
        selettore di evapotraspirazione la scelta della formula
        migliore disponibile.

        La tracciabilità del metodo usato è propagata attraverso il
        BalanceStepResult interno al FullStepResult. Il chiamante che
        vuole sapere quale formula è stata usata può accedervi come
        `result.balance_result.et_method`.

        Parametri
        ---------
        weather : WeatherDay
            Dati meteo grezzi del giorno. Vedi apply_balance_step_from_weather
            per la semantica dei campi e il comportamento del selettore.
        current_date : date
            Data corrente per il calcolo dello stadio fenologico.
        fertigation_volume_l, fertigation_ec_mscm, fertigation_ph : float, opzionali
            Stessa semantica di apply_step.
        rainfall_volume_l : float, opzionale
            Stessa semantica di apply_step.
        latitude_deg, elevation_m : float, opzionali
            Stessa semantica di apply_balance_step_from_weather.

        Ritorna
        -------
        FullStepResult
            Risultato aggregato del passo, con il BalanceStepResult
            interno che porta il campo et_method valorizzato col
            metodo del selettore.
        """
        rainfall_result = None
        fertigation_result = None

        # Step 1: pioggia naturale (se presente). Identico al vecchio
        # apply_step.
        if rainfall_volume_l > 0:
            rainfall_result = self.apply_rainfall_step(
                volume_l=rainfall_volume_l,
                current_date=current_date,
            )

        # Step 2: fertirrigazione (se presente). Identico al vecchio
        # apply_step.
        if fertigation_volume_l > 0:
            fertigation_result = self.apply_fertigation_step(
                volume_l=fertigation_volume_l,
                ec_mscm=fertigation_ec_mscm,
                ph=fertigation_ph,
                current_date=current_date,
                nutrients_mg_per_l=fertigation_nutrients_mg_per_l,
            )

        # Step 3: bilancio idrico tramite il nuovo metodo che orchestra
        # internamente la chiamata al selettore di evapotraspirazione.
        # Qui sta la differenza concettuale rispetto ad apply_step.
        balance_result = self.apply_balance_step_from_weather(
            weather=weather,
            water_input_mm=0.0,
            current_date=current_date,
            latitude_deg=latitude_deg,
            elevation_m=elevation_m,
        )

        return FullStepResult(
            event_date=current_date,
            balance_result=balance_result,
            rainfall_result=rainfall_result,
            fertigation_result=fertigation_result,
            nutrient_result=self.last_nutrient_step,
        )

    # -------------------------------------------------------------------
    #  Il giorno fatto di blocchi (A7, 2026-09-29). Il disegno e le
    #  decisioni sono in `domain/blocks.py`. Il passo giornaliero è il
    #  caso di un solo blocco di 24 ore: i due cammini condividono
    #  `_balance_substep` e danno gli stessi numeri per costruzione.
    # -------------------------------------------------------------------

    def apply_balance_blocks(
        self,
        blocks: Sequence[BalanceBlock],
        current_date: date,
        t_mean_c: float | None = None,
        dli_mol_m2_day: float | None = None,
        *,
        whole_day: bool = True,
    ) -> BlocksStepResult:
        """
        Un giorno di bilancio idrico a blocchi: per ogni blocco il
        sottovaso, ET_c = Kp · Ks(θ del momento) · Kc · Kn · ET₀ del
        blocco, il secchio con l'acqua entrata nel blocco, il drenaggio
        nel sottovaso, D_e; a fine giornata i nutrienti, con la
        traspirazione del giorno e la temperatura media (D5).

        È il fratello a blocchi di `apply_balance_step`, che è il caso
        di un solo blocco di 24 ore: `apply_balance_blocks([BalanceBlock(
        0, 24, et_0_mm, water_input_mm)])` dà esattamente il suo
        risultato. I blocchi devono coprire il giorno, contigui, da 0 a
        24 (`validate_block_tiling`). Con `whole_day=False` basta che
        siano contigui dentro il giorno: è un tratto, per chi spezza il
        giorno a ogni fatto. Il giorno intero e gli stessi blocchi dati
        in più tratti lasciano lo stesso vaso e lo stesso sottovaso.

        Ritorna un `BlocksStepResult`: la traccia per blocco, il
        bilancio del giorno nella forma di sempre, i totali, e
        `alert_hour` — la fine del primo blocco in cui l'acqua è scesa
        sotto la soglia della specie, None se non è successo (D9).
        """
        validate_block_tiling(blocks, whole_day=whole_day)
        result, _rain, _fertigations = self._run_blocks(
            blocks, current_date, t_mean_c=t_mean_c, dli_mol_m2_day=dli_mol_m2_day,
        )
        return result

    def apply_step_blocks(
        self,
        blocks: Sequence[BalanceBlock],
        current_date: date,
        *,
        rainfall_l_by_hour: Mapping[int, float] | None = None,
        fertigations: Sequence[BlockFertigation] = (),
        t_mean_c: float | None = None,
        dli_mol_m2_day: float | None = None,
        whole_day: bool = True,
    ) -> FullBlocksStepResult:
        """
        Il fratello a blocchi di `apply_step`: gli eventi alla loro ora.
        La pioggia (`rainfall_l_by_hour`: litri nominali sulla bocca del
        vaso, per ora d'inizio) e le irrigazioni (`BlockFertigation`,
        con EC, pH e nutrienti) entrano nel blocco in cui accadono,
        prima dell'ET di quel blocco — come nel passo giornaliero gli
        eventi «del mattino» entrano prima dell'ET del giorno —, con la
        chimica di quel momento: un litro alle 20 trova il vaso più
        asciutto che alle 8 e drena meno.

        Con `whole_day=False` i blocchi sono un tratto del giorno
        (contigui, dentro 0–24): gli eventi di un'ora fuori dal tratto
        non si applicano, così chi passa gli eventi del giorno a ogni
        tratto li vede entrare una volta sola.
        """
        validate_block_tiling(blocks, whole_day=whole_day)
        rain = dict(rainfall_l_by_hour or {})
        for hour, litres in rain.items():
            if not 0 <= hour < 24:
                raise ValueError(f"Ora della pioggia fuori dal giorno: {hour}.")
            if litres < 0:
                raise ValueError(f"Pioggia negativa alle {hour}: {litres} L.")
        result, rain_results, fertigation_results = self._run_blocks(
            blocks, current_date, t_mean_c=t_mean_c, dli_mol_m2_day=dli_mol_m2_day,
            rainfall_l_by_hour=rain, fertigations=tuple(fertigations),
        )
        return FullBlocksStepResult(
            event_date=current_date,
            blocks_result=result,
            rainfall_results=tuple(rain_results),
            fertigation_results=tuple(fertigation_results),
        )

    def apply_blocks_from_weather(
        self,
        weather_blocks: Sequence[WeatherBlock],
        current_date: date,
        *,
        longitude_deg: float,
        utc_offset_hours: float,
        latitude_deg: float | None = None,
        elevation_m: float | None = None,
        rainfall_l_by_hour: Mapping[int, float] | None = None,
        fertigations: Sequence[BlockFertigation] = (),
        rs_rso_night_previous: float | None = None,
    ) -> FullBlocksStepResult:
        """
        Il giorno a blocchi a partire dal meteo dei blocchi: il fratello
        di `apply_step_from_weather`.

        L'ET₀ di ogni blocco la fa `domain.blocks.et0_for_blocks`:
        Penman-Monteith per blocco quando umidità, vento e radiazione ci
        sono in tutti (fisico se la specie ha resistenza stomatica e
        altezza, standard altrimenti — la gerarchia del selettore), con
        il vento ridotto dal riparo del vaso come nel cammino
        giornaliero; l'ET₀ del giorno ripartita sul profilo del sole
        quando manca qualcosa. Il Penman-Monteith fisico dà ET, non
        ET₀: la si riporta a «ET₀ equivalente» dividendo per il Kc dello
        stadio, la stessa divisione di `apply_balance_step_from_weather`.
        I blocchi notturni con ET₀ negativa valgono zero (D7).

        Servono la longitudine (positiva a est) e il fuso orario
        standard del sito (1 per l'Italia, senza ora legale), perché la
        geometria del sole ora per ora ne dipende (FAO-56 eq. 31); non
        stanno sul `Pot` perché lo strato di persistenza è congelato.
        Latitudine e quota come nel cammino giornaliero: dal `Pot` o
        espliciti. `rs_rso_night_previous` è il rapporto R_s/R_so
        pre-tramonto del giorno prima (`FullBlocksStepResult.
        rs_rso_pre_sunset`), per le prime ore della notte.

        A fine giornata accumula i gradi-giorno come il cammino
        giornaliero. Il metodo con cui è stata calcolata l'ET₀ è in
        `et_method` del risultato.
        """
        validate_day_blocks(weather_blocks)
        if weather_blocks[0].date_ != current_date:
            raise ValueError(
                f"Vaso '{self.label}': i blocchi sono del "
                f"{weather_blocks[0].date_}, il passo è del {current_date}."
            )
        effective_latitude = (
            latitude_deg if latitude_deg is not None else self.latitude_deg
        )
        if effective_latitude is None:
            raise ValueError(
                f"Vaso '{self.label}': latitude_deg non è disponibile. "
                f"Va passata come parametro esplicito al metodo, oppure "
                f"valorizzata sul Pot al momento della costruzione."
            )
        effective_elevation = (
            elevation_m if elevation_m is not None else self.elevation_m
        )
        if effective_elevation is None:
            raise ValueError(
                f"Vaso '{self.label}': elevation_m non è disponibile. "
                f"Va passata come parametro esplicito al metodo, oppure "
                f"valorizzata sul Pot al momento della costruzione."
            )

        et_blocks, method, rs_rso_pre_sunset = et0_for_blocks(
            weather_blocks,
            latitude_deg=effective_latitude,
            longitude_deg=longitude_deg,
            utc_offset_hours=utc_offset_hours,
            elevation_m=effective_elevation,
            wind_factor=shelter_wind_factor(self.shelter_level),
            stomatal_resistance_s_m=self.species.stomatal_resistance_s_m,
            crop_height_m=self.effective_crop_height_m,
            rs_rso_night_previous=rs_rso_night_previous,
        )

        # Penman-Monteith fisico dà ET della specie: la divisione per il
        # Kc dello stadio (non ridotto dalla dormienza, come nel cammino
        # giornaliero: la dormienza sopravvive nel prodotto) la riporta
        # all'ET₀ equivalente che il secchio moltiplicherà per Kc.
        factor = 1.0
        if method == EtMethod.PENMAN_MONTEITH_PHYSICAL:
            kc_current = kc_for_stage(self.species, self.current_stage(current_date))
            if kc_current > 0:
                factor = 1.0 / kc_current
        balance_blocks = [
            BalanceBlock(start_hour=e.start_hour, hours=e.hours, et_0_mm=e.et_mm * factor)
            for e in et_blocks
        ]

        day = weather_day_from_blocks(weather_blocks)
        full = self.apply_step_blocks(
            balance_blocks, current_date,
            rainfall_l_by_hour=rainfall_l_by_hour, fertigations=fertigations,
            t_mean_c=(day.t_min + day.t_max) / 2.0,
        )

        # I gradi-giorno del giorno appena simulato, dopo il bilancio:
        # l'ET del giorno usa lo stadio con cui il giorno comincia.
        t_base = self.species.t_base_c
        if (
            self.gdd_accumulated is not None
            and self.species.supports_gdd
            and t_base is not None
        ):
            self.gdd_accumulated += growing_degree_days(
                t_min=day.t_min,
                t_max=day.t_max,
                t_base=t_base,
                t_cap=self.species.t_cap_c,
            )

        blocks_result = replace(
            full.blocks_result,
            balance_result=replace(full.blocks_result.balance_result, et_method=method),
        )
        return replace(
            full,
            blocks_result=blocks_result,
            et_method=method,
            rs_rso_pre_sunset=rs_rso_pre_sunset,
        )

    def _run_blocks(
        self,
        blocks: Sequence[BalanceBlock],
        current_date: date,
        *,
        t_mean_c: float | None,
        dli_mol_m2_day: float | None = None,
        rainfall_l_by_hour: Mapping[int, float] | None = None,
        fertigations: Sequence[BlockFertigation] = (),
    ) -> tuple[BlocksStepResult, list[FertigationResult], list[FertigationResult]]:
        """
        Il ciclo del giorno a blocchi: eventi del blocco (pioggia, poi
        irrigazioni), poi `_balance_substep` sulla sua durata; alla fine
        i nutrienti una volta sola. Ritorna l'esito e gli eventi
        applicati, nell'ordine.
        """
        rain = rainfall_l_by_hour or {}
        traces: list[BlockTrace] = []
        rain_results: list[FertigationResult] = []
        fertigation_results: list[FertigationResult] = []
        total_et_c = total_soil_evap = total_transpiration = total_drainage = 0.0
        # L'ora dell'allerta (D9): l'inizio (0, per il giorno intero) se
        # si comincia già sotto la soglia, altrimenti la fine del primo
        # blocco che la passa.
        alert_hour: int | None = (
            blocks[0].start_hour if self.state_mm < self.alert_mm else None
        )

        for block in blocks:
            for hour in sorted(rain):
                if block.start_hour <= hour < block.end_hour and rain[hour] > 0:
                    rain_results.append(
                        self.apply_rainfall_step(volume_l=rain[hour], current_date=current_date)
                    )
            for event in fertigations:
                if block.start_hour <= event.start_hour < block.end_hour:
                    fertigation_results.append(self.apply_fertigation_step(
                        volume_l=event.volume_l, ec_mscm=event.ec_mscm, ph=event.ph,
                        current_date=current_date,
                        nutrients_mg_per_l=event.nutrients_mg_per_l,
                    ))
            result, et_c_mm, soil_evap_mm, transpiration_mm = self._balance_substep(
                et_0_mm=block.et_0_mm,
                water_input_mm=block.water_input_mm,
                current_date=current_date,
                hours=float(block.hours),
            )
            total_et_c += et_c_mm
            total_soil_evap += soil_evap_mm
            total_transpiration += transpiration_mm
            total_drainage += result.drainage
            if result.under_alert and alert_hour is None:
                alert_hour = block.end_hour
            traces.append(BlockTrace(
                start_hour=block.start_hour, hours=block.hours,
                et_0_mm=block.et_0_mm, water_input_mm=block.water_input_mm,
                et_c_mm=et_c_mm, soil_evaporation_mm=soil_evap_mm,
                drainage_mm=result.drainage, state_after_mm=self.state_mm,
                under_alert=result.under_alert,
                saucer_state_after_mm=(
                    self.saucer_state_mm if self.saucer_capacity_mm is not None else None
                ),
            ))

        # === Passo 7, una volta al giorno: la pianta mangia (D5) ===
        self.last_nutrient_step = self._apply_nutrient_uptake(
            transpiration_mm=total_transpiration,
            current_date=current_date,
            t_mean_c=t_mean_c,
            dli_mol_m2_day=dli_mol_m2_day,
        )

        under_alert = self.state_mm < self.alert_mm
        day_result = BalanceStepResult(
            new_state=self.state_mm,
            drainage=total_drainage,
            under_alert=under_alert,
            deficit=max(0.0, self.alert_mm - self.state_mm) if under_alert else 0.0,
            et_actual=total_et_c,
        )
        return (
            BlocksStepResult(
                event_date=current_date,
                blocks=tuple(traces),
                balance_result=day_result,
                et_c_mm=total_et_c,
                soil_evaporation_mm=total_soil_evap,
                transpiration_mm=total_transpiration,
                alert_hour=alert_hour,
                nutrient_result=self.last_nutrient_step,
            ),
            rain_results,
            fertigation_results,
        )
