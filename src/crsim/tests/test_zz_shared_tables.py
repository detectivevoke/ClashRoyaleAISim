"""Guard: nothing leaves the shared card tables changed (crsim/shared_tables.py).

The tables in card_data_all / card_data are module-level dicts every module holds by
reference. A row added at run time (an evolution's derived *_EV1 row, a test's
temporary SPAWN_ALL entry) used to stay for every later test in the process, so a
single-process ``python -m unittest discover`` failed whole-table pins
(test_data_conformance RageDamage, test_projectile_matrix GoblinBarrelSpell_EV1_Decoy,
test_spell_tower_damage, ...) that pass alone.

The module is named ``test_zz_`` so discover runs it last: it compares the tables as
the suite left them with the pristine tables of a fresh interpreter, and names every
row that differs. Run by itself (tools/run_suite.py runs each module alone) it checks
that importing every engine module leaves the tables as generated.
"""

import os
import pickle
import subprocess
import sys
import unittest

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, SRC)

from crsim import shared_tables  # noqa: E402

# Imports every engine module (not tests, not tools) and prints the pickled
# snapshot of the shared tables taken before and after those imports.
_PRISTINE_SCRIPT = r"""
import importlib, pickle, pkgutil, sys
sys.path.insert(0, sys.argv[1])
import crsim
from crsim import shared_tables
before = shared_tables.snapshot()
for info in pkgutil.walk_packages(crsim.__path__, "crsim."):
    name = info.name
    if ".tests" in name or ".tools" in name:
        continue
    try:
        importlib.import_module(name)
    except Exception:
        pass   # an optional dependency (gymnasium, torch) missing
after = shared_tables.snapshot()
sys.stdout.buffer.write(pickle.dumps((before, after)))
"""


def _pristine():
    out = subprocess.run([sys.executable, "-c", _PRISTINE_SCRIPT, SRC], capture_output=True,
                         timeout=600, check=True).stdout
    return pickle.loads(out)


class SharedTablesTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.generated, cls.imported = _pristine()

    def test_importing_the_engine_leaves_the_tables_as_generated(self):
        self.assertEqual(shared_tables.changes(self.generated, self.imported), [],
                         "an engine module changes a shared table at import: put the "
                         "row in the generator (tools/generate_card_data.py)")

    def test_no_test_left_a_shared_table_changed(self):
        leaked = shared_tables.changes(self.generated)
        self.assertEqual(leaked, [],
                         "a test (or code it ran) left rows in the shared tables; wrap "
                         "the change in shared_tables.isolated() or restore on teardown")

    def test_isolated_restores_added_removed_and_edited_rows(self):
        from crsim.card_data_all import CARDS, SPAWN_ALL
        knight = CARDS["Knight"]
        goblins = SPAWN_ALL["Goblins"]
        before = shared_tables.snapshot()
        with shared_tables.isolated():
            shared_tables.install_row(CARDS, "Knight_TEST_ROW", dict(knight))
            knight["hitpoints"] = -1
            del SPAWN_ALL["Goblins"]
        self.assertEqual(shared_tables.changes(before), [])
        self.assertIs(CARDS["Knight"], knight, "an edited row keeps its identity")
        self.assertEqual(SPAWN_ALL["Goblins"], goblins)
        self.assertEqual(shared_tables.installed(), [])

    def test_remove_installed_takes_out_only_what_install_row_added(self):
        from crsim.card_data_all import PROJECTILES
        with shared_tables.isolated():
            self.assertTrue(shared_tables.install_row(PROJECTILES, "TEST_ROW", {}))
            self.assertFalse(shared_tables.install_row(PROJECTILES, "ArcherArrow", {}))
            shared_tables.remove_installed(PROJECTILES, {"TEST_ROW", "ArcherArrow"})
            self.assertNotIn("TEST_ROW", PROJECTILES)
            self.assertIn("ArcherArrow", PROJECTILES)


if __name__ == "__main__":
    unittest.main()
