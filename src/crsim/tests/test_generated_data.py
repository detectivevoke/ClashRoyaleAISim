"""card_data_all.py is generated-only: a fresh generation must equal the committed file.

Several agents added rows to card_data_all.py by hand (tower troops, Chef
projectiles, spell overrides) and the next regeneration dropped them. Every
change belongs in src/crsim/tools/generate_card_data.py; this test runs the
generator into a temporary file and compares it with the committed module
(line endings normalised: git may check the file out with CRLF).
"""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
GENERATOR = os.path.join(ROOT, "src", "crsim", "tools", "generate_card_data.py")
COMMITTED = os.path.join(ROOT, "src", "crsim", "card_data_all.py")


def _normalised(path):
    with open(path, "rb") as stream:
        return stream.read().replace(b"\r\n", b"\n")


class GeneratedDataTest(unittest.TestCase):

    def test_regeneration_is_byte_identical_to_the_committed_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "card_data_all.py")
            subprocess.run([sys.executable, GENERATOR, target], cwd=ROOT, check=True,
                           stdout=subprocess.DEVNULL)
            fresh = _normalised(target)
        committed = _normalised(COMMITTED)
        if fresh != committed:
            fresh_lines = fresh.split(b"\n")
            committed_lines = committed.split(b"\n")
            first = next((i for i, (a, b) in enumerate(zip(fresh_lines, committed_lines))
                          if a != b), min(len(fresh_lines), len(committed_lines)))
            self.fail("card_data_all.py differs from a fresh generation at line %d "
                      "(edit generate_card_data.py and regenerate; never edit the "
                      "generated file by hand)" % (first + 1))


class CarriedOverRowsTest(unittest.TestCase):
    """The rows that were once hand-added to card_data_all.py now come from the
    generator; a regeneration that drops one fails here by name (the byte test
    above only says the files differ)."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(ROOT, "src"))
        from crsim import card_data_all
        cls.data = card_data_all

    def test_the_suspicious_bush_keys(self):
        # main a9c13ce hand-added these; now FIELD_MAP reads the table row.
        bush = self.data.CARDS["SuspiciousBush"]
        self.assertTrue(bush["target_only_buildings"])
        self.assertTrue(bush["kamikaze"])
        self.assertEqual(bush["buff_when_not_attacking"], "BushInvisibility")
        self.assertTrue(bush["allow_area_dmg_when_invisible"])

    def test_the_goblinstein_monster_flags(self):
        # main 5da884a (TABLE_FLAG_ROWS) and the table's TargetOnlyBuildings.
        monster = self.data.CARDS["Goblinstein"]
        self.assertTrue(monster["target_only_buildings"])
        self.assertTrue(monster["ignore_pushback"])

    def test_the_tower_troop_rows_and_chef_projectiles(self):
        for name in ("Cannoneer", "DaggerDuchess", "ChefTower", "TowerCannoneer"):
            self.assertIn(name, self.data.CARDS)
        for name in ("ChefTower_pancake_projectile", "ChefTower_spatula_projectile"):
            self.assertIn(name, self.data.PROJECTILES)

    def test_the_rage_damage_override(self):
        # RageDamage: 179 at level 11, 45 to a crown tower (Supercell June 2026).
        rage = self.data.SPELLS["RageDamage"]
        self.assertEqual((rage["damage"], rage["crown_tower_damage_percent"]), (70, -75))


if __name__ == "__main__":
    unittest.main()
