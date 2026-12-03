"""
Il Kn guarda l'EC riportata alla capacità di campo (K1, 2026-12-03), e
non scende sotto il limite di validità di FAO-56 (K2).

Le soglie del catalogo sono EC PourThru, misurate a vaso pieno: un vaso
che si asciuga non diventa più salato, e il Kn non deve muoversi.
"""
import unittest
from dataclasses import replace
from datetime import date

from fitosim.domain.pot import Location, Pot
from fitosim.domain.species import LETTUCE
from fitosim.science.nutrition import KN_MIN_DEFAULT, nutritional_factor
from fitosim.science.substrate import UNIVERSAL_POTTING_SOIL

DAY = date(2026, 7, 10)
SPECIES = replace(
    LETTUCE, ec_optimal_min_mscm=1.0, ec_optimal_max_mscm=2.0,
    ph_optimal_min=5.8, ph_optimal_max=6.8,
)


def make_pot(**kwargs) -> Pot:
    base = dict(
        label="prova", species=SPECIES, substrate=UNIVERSAL_POTTING_SOIL,
        pot_volume_l=5.15, pot_diameter_cm=22.0, location=Location.INDOOR,
        planting_date=date(2026, 5, 1),
    )
    base.update(kwargs)
    return Pot(**base)


class TestKnOnFieldCapacityEc(unittest.TestCase):
    def test_ec_at_field_capacity_is_salts_over_fc_water(self):
        pot = make_pot(salt_mass_meq=30.0)
        self.assertAlmostEqual(
            pot.ec_at_field_capacity_mscm, 30.0 / pot.fc_water_volume_l / 10.0, places=12,
        )

    def test_at_field_capacity_the_two_ec_coincide(self):
        pot = make_pot(salt_mass_meq=30.0)
        self.assertAlmostEqual(pot.ec_at_field_capacity_mscm, pot.ec_substrate_mscm, places=12)

    def test_drying_raises_the_ec_of_the_moment_but_not_kn(self):
        # Sali che a vaso pieno stanno sotto il massimo: asciugando, l'EC
        # del momento lo supera, ma di sale non ne è entrato.
        pot = make_pot()
        pot.salt_mass_meq = 1.8 * 10.0 * pot.fc_water_volume_l
        self.assertEqual(pot._current_kn(), 1.0)
        pot.state_mm = pot.pwp_mm + 0.3 * (pot.fc_mm - pot.pwp_mm)
        self.assertGreater(pot.ec_substrate_mscm, 2.0)
        self.assertAlmostEqual(pot.ec_at_field_capacity_mscm, 1.8, places=9)
        self.assertEqual(pot._current_kn(), 1.0)

    def test_kn_does_not_move_along_a_dry_down(self):
        pot = make_pot()
        pot.salt_mass_meq = 3.0 * 10.0 * pot.fc_water_volume_l
        wet = pot._current_kn()
        self.assertLess(wet, 1.0)
        for _ in range(6):
            pot.apply_balance_step(et_0_mm=4.0, water_input_mm=0.0, current_date=DAY)
            self.assertAlmostEqual(pot._current_kn(), wet, places=12)

    def test_kn_follows_the_salts_that_enter(self):
        pot = make_pot()
        pot.salt_mass_meq = 3.0 * 10.0 * pot.fc_water_volume_l
        before = pot._current_kn()
        pot.salt_mass_meq *= 1.5
        self.assertLess(pot._current_kn(), before)
        self.assertAlmostEqual(
            pot._current_kn(),
            nutritional_factor(species=SPECIES, ec_substrate_mscm=4.5), places=12,
        )

    def test_the_floor_is_the_fao_validity_limit(self):
        self.assertEqual(KN_MIN_DEFAULT, 0.5)
        pot = make_pot()
        pot.salt_mass_meq = 40.0 * 10.0 * pot.fc_water_volume_l
        self.assertEqual(pot._current_kn(), 0.5)

    def test_without_a_chemistry_range_kn_stays_one(self):
        pot = make_pot(species=LETTUCE, salt_mass_meq=500.0)
        self.assertEqual(pot._current_kn(), 1.0)


if __name__ == "__main__":
    unittest.main()
