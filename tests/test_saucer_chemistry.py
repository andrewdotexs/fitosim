"""
Il sottovaso come secondo serbatoio (0.47.0): il drenaggio degli eventi
ci entra, i sali e i nutrienti con lui, e il giorno si può dare a tratti.

Tre famiglie, una per criterio di `docs/proposta_sottovaso.md`:
  1. il drenaggio di un evento e quello del bilancio lasciano lo stesso
     sottovaso;
  2. la massa di sali di vaso più sottovaso si conserva, e l'EC sale più
     che senza sottovaso;
  3. il giorno intero e lo stesso giorno a tratti danno lo stesso vaso.
"""
import unittest
from dataclasses import replace
from datetime import date

from fitosim.domain.blocks import BalanceBlock, BlockFertigation, validate_block_tiling
from fitosim.domain.pot import Location, Pot
from fitosim.domain.species import LETTUCE
from fitosim.science.nutrients import NutrientAmounts
from fitosim.science.substrate import UNIVERSAL_POTTING_SOIL

DAY = date(2026, 7, 10)
SPECIES = replace(
    LETTUCE, ec_optimal_min_mscm=0.8, ec_optimal_max_mscm=1.8,
    ph_optimal_min=5.8, ph_optimal_max=6.8,
)


def make_pot(**kwargs) -> Pot:
    base = dict(
        label="prova", species=SPECIES, substrate=UNIVERSAL_POTTING_SOIL,
        pot_volume_l=5.15, pot_diameter_cm=22.0, location=Location.OUTDOOR,
        planting_date=date(2026, 5, 1), state_mm=45.0,
    )
    base.update(kwargs)
    return Pot(**base)


def hourly(et_0_day: float, start: int = 7, end: int = 18) -> list[BalanceBlock]:
    per_hour = et_0_day / (end - start)
    return [
        BalanceBlock(h, 1, per_hour if start <= h < end else 0.0, 0.0) for h in range(24)
    ]


class TestEventDrainageReachesTheSaucer(unittest.TestCase):
    def test_event_and_balance_leave_the_same_saucer(self):
        event = make_pot(saucer_capacity_mm=14.6)
        event.apply_fertigation_step(volume_l=1.0, ec_mscm=0.0, ph=7.0, current_date=DAY)
        balance = make_pot(saucer_capacity_mm=14.6)
        balance.apply_balance_step(
            et_0_mm=0.0, water_input_mm=1.0 / balance.surface_area_m2, current_date=DAY,
        )
        self.assertGreater(event.saucer_state_mm, 0.0)
        self.assertAlmostEqual(event.saucer_state_mm, balance.saucer_state_mm, places=9)
        self.assertAlmostEqual(event.state_mm, balance.state_mm, places=9)

    def test_result_splits_drainage_between_saucer_and_overflow(self):
        pot = make_pot(saucer_capacity_mm=14.6)
        result = pot.apply_fertigation_step(volume_l=1.5, ec_mscm=0.5, ph=7.5, current_date=DAY)
        self.assertAlmostEqual(result.saucer_in_mm, 14.6, places=9)
        self.assertAlmostEqual(
            result.saucer_in_mm + result.saucer_overflow_mm, result.water_drained_mm, places=9,
        )
        self.assertAlmostEqual(pot.saucer_state_mm, 14.6, places=9)

    def test_rain_drains_into_the_saucer_too(self):
        pot = make_pot(saucer_capacity_mm=14.6)
        result = pot.apply_rainfall_step(volume_l=1.0, current_date=DAY)
        self.assertGreater(result.saucer_in_mm, 0.0)
        self.assertAlmostEqual(pot.saucer_state_mm, result.saucer_in_mm, places=9)

    def test_without_saucer_nothing_changes(self):
        pot = make_pot()
        result = pot.apply_fertigation_step(volume_l=1.5, ec_mscm=0.5, ph=7.5, current_date=DAY)
        self.assertEqual(
            (result.saucer_in_mm, result.saucer_overflow_mm,
             result.saucer_salt_in_meq, result.saucer_salt_overflow_meq),
            (0.0, 0.0, 0.0, 0.0),
        )
        self.assertEqual(pot.saucer_state_mm, 0.0)
        self.assertEqual(pot.saucer_salt_mass_meq, 0.0)


class TestSaltsInTheSaucer(unittest.TestCase):
    def run_days(self, pot: Pot, days: int = 60) -> tuple[float, float]:
        """Ritorna (sali entrati, sali traboccati)."""
        entered = overflowed = 0.0
        for day in range(days):
            events = (BlockFertigation(8, 0.6, ec_mscm=1.5, ph=6.5),) if day % 3 == 0 else ()
            result = pot.apply_step_blocks(hourly(4.0), DAY, fertigations=events)
            for event in result.fertigation_results:
                entered += event.salt_mass_added_meq
                overflowed += event.saucer_salt_overflow_meq
        return entered, overflowed

    def test_salt_mass_is_conserved(self):
        pot = make_pot(saucer_capacity_mm=14.6, salt_mass_meq=20.0, ph_substrate=6.3)
        entered, overflowed = self.run_days(pot)
        self.assertGreater(overflowed, 0.0)
        self.assertGreater(pot.saucer_salt_mass_meq, 0.0)
        self.assertAlmostEqual(
            pot.salt_mass_meq + pot.saucer_salt_mass_meq + overflowed, 20.0 + entered, places=6,
        )

    def test_ec_rises_more_than_without_saucer(self):
        bare = make_pot(salt_mass_meq=20.0, ph_substrate=6.3)
        saucer = make_pot(saucer_capacity_mm=14.6, salt_mass_meq=20.0, ph_substrate=6.3)
        self.run_days(bare)
        self.run_days(saucer)
        self.assertGreater(saucer.ec_substrate_mscm, bare.ec_substrate_mscm)
        self.assertGreater(saucer.salt_mass_meq, bare.salt_mass_meq)

    def test_rise_carries_salts_and_nutrients_in_proportion(self):
        pot = make_pot(
            saucer_capacity_mm=20.0, saucer_state_mm=10.0, saucer_salt_mass_meq=8.0,
            saucer_nutrient_n_mg=40.0, saucer_nutrient_p_mg=10.0, saucer_nutrient_k_mg=20.0,
            salt_mass_meq=20.0, state_mm=30.0,
        )
        pot.apply_balance_step(et_0_mm=0.0, water_input_mm=0.0, current_date=DAY)
        risen = 10.0 - pot.saucer_state_mm
        self.assertGreater(risen, 0.0)
        fraction = risen / 10.0
        self.assertAlmostEqual(pot.saucer_salt_mass_meq, 8.0 * (1 - fraction), places=9)
        self.assertAlmostEqual(pot.salt_mass_meq, 20.0 + 8.0 * fraction, places=9)
        self.assertAlmostEqual(pot.saucer_nutrient_n_mg, 40.0 * (1 - fraction), places=9)
        self.assertAlmostEqual(pot.nutrient_n_mg, 40.0 * fraction, places=9)

    def test_evaporation_concentrates_and_a_dry_saucer_keeps_its_salts(self):
        pot = make_pot(
            saucer_capacity_mm=20.0, saucer_state_mm=1.0, saucer_salt_mass_meq=5.0,
        )
        pot.state_mm = pot.fc_mm  # a capacità di campo non risale niente
        pot.apply_balance_step(et_0_mm=6.0, water_input_mm=0.0, current_date=DAY)
        self.assertEqual(pot.saucer_state_mm, 0.0)
        self.assertAlmostEqual(pot.saucer_salt_mass_meq, 5.0, places=9)

    def test_overflow_takes_salts_at_the_mixed_concentration(self):
        pot = make_pot(
            saucer_capacity_mm=10.0, saucer_state_mm=10.0, saucer_salt_mass_meq=6.0,
        )
        pot.state_mm = pot.fc_mm
        # 10 mm d'acqua pulita drenano tutti: 20 mm di miscela, metà fuori.
        pot.apply_balance_step(et_0_mm=0.0, water_input_mm=10.0, current_date=DAY)
        self.assertAlmostEqual(pot.saucer_state_mm, 10.0, places=9)
        self.assertAlmostEqual(pot.saucer_salt_mass_meq, 3.0, places=9)

    def test_drained_nutrients_land_in_the_saucer(self):
        pot = make_pot(saucer_capacity_mm=40.0, salt_mass_meq=20.0)
        pot.apply_fertigation_step(
            volume_l=1.0, ec_mscm=1.5, ph=6.5, current_date=DAY,
            nutrients_mg_per_l=NutrientAmounts(100.0, 40.0, 120.0),
        )
        self.assertGreater(pot.saucer_nutrient_n_mg, 0.0)
        self.assertAlmostEqual(pot.nutrient_n_mg + pot.saucer_nutrient_n_mg, 100.0, places=6)

    def test_negative_saucer_chemistry_is_refused(self):
        for name in (
            "saucer_salt_mass_meq", "saucer_nutrient_n_mg",
            "saucer_nutrient_p_mg", "saucer_nutrient_k_mg",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                make_pot(saucer_capacity_mm=10.0, **{name: -0.1})


class TestPartialDay(unittest.TestCase):
    def state(self, pot: Pot) -> tuple[float, float, float, float]:
        return (pot.state_mm, pot.saucer_state_mm, pot.salt_mass_meq, pot.saucer_salt_mass_meq)

    def test_whole_day_equals_the_same_day_in_tracts(self):
        blocks = hourly(2.75)
        start = dict(
            saucer_capacity_mm=14.6, saucer_state_mm=10.0,
            saucer_salt_mass_meq=4.0, salt_mass_meq=20.0,
        )
        whole = make_pot(**start)
        whole.apply_step_blocks(blocks, DAY)
        for cuts in ((12,), (8,), (20,), (6, 13, 19)):
            with self.subTest(cuts=cuts):
                split = make_pot(**start)
                edges = (0, *cuts, 24)
                for a, b in zip(edges, edges[1:], strict=False):
                    split.apply_step_blocks(blocks[a:b], DAY, whole_day=False)
                for got, want in zip(self.state(split), self.state(whole), strict=True):
                    self.assertAlmostEqual(got, want, places=9)

    def test_events_enter_once_across_tracts(self):
        blocks = hourly(4.0)
        events = (BlockFertigation(9, 1.0, ec_mscm=1.5, ph=6.5),)
        rain = {15: 0.3}
        whole = make_pot(saucer_capacity_mm=14.6, salt_mass_meq=20.0)
        whole.apply_step_blocks(blocks, DAY, rainfall_l_by_hour=rain, fertigations=events)
        split = make_pot(saucer_capacity_mm=14.6, salt_mass_meq=20.0)
        applied = 0
        for a, b in ((0, 12), (12, 24)):
            result = split.apply_step_blocks(
                blocks[a:b], DAY, rainfall_l_by_hour=rain, fertigations=events, whole_day=False,
            )
            applied += len(result.fertigation_results) + len(result.rainfall_results)
        self.assertEqual(applied, 2)
        for got, want in zip(self.state(split), self.state(whole), strict=True):
            self.assertAlmostEqual(got, want, places=9)

    def test_alert_hour_of_a_tract_starting_under_the_threshold(self):
        pot = make_pot(state_mm=1.0)
        pot.state_mm = pot.alert_mm - 0.5
        result = pot.apply_balance_blocks(hourly(2.0)[12:18], DAY, whole_day=False)
        self.assertEqual(result.alert_hour, 12)

    def test_whole_day_is_still_required_by_default(self):
        blocks = hourly(2.0)
        with self.assertRaises(ValueError):
            make_pot().apply_step_blocks(blocks[:12], DAY)
        with self.assertRaises(ValueError):
            validate_block_tiling(blocks[6:])
        validate_block_tiling(blocks[6:18], whole_day=False)

    def test_a_tract_must_be_contiguous(self):
        blocks = hourly(2.0)
        with self.assertRaises(ValueError):
            validate_block_tiling([blocks[3], blocks[5]], whole_day=False)


if __name__ == "__main__":
    unittest.main()
