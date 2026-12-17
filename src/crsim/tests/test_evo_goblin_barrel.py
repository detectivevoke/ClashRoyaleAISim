# Evolved Goblin Barrel: the mirrored decoy barrel.
#
# Real game: the evolved barrel also throws a decoy to the point mirrored across the arena
# width, which drops 3 GoblinDummy of 81 HP / 66 damage at level 11 (RoyaleAPI June 2024
# evolution post; Theria Games). Rows: data/tables/csv_logic__characters__goblinbarrelspell_ev1.toml.
#
# The battle is the real Battle: the GoblinBarrel slot carries the evolution flag and its count
# has reached its cost, so the play is evolved and Battle._spawn's cast hands the barrel to
# on_cast in the same tick.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import PROJECTILES
from crsim import shared_tables
from crsim.evolutions import goblin_barrel as evo
from crsim.match_side import EVOLUTION_SLOT

# The evolved rows are added to the shared generated tables at run time
# (crsim/shared_tables.install_row); leave them as this module found them.
setUpModule, tearDownModule = shared_tables.module_fixture()

TILE = (3500, 22500)          # the enemy left lane
MIRRORED = (14500, 22500)     # 18000 - 3500


def new_battle(evolved, side=0):
    decks = ((("GoblinBarrel",) * 8, ("Skeleton",) * 8) if side == 0
             else (("Skeleton",) * 8, ("GoblinBarrel",) * 8))
    flags = [None, None]
    if evolved:
        flags[side] = [EVOLUTION_SLOT] + [0] * 7
    battle = Battle(decks=decks, slot_flags=tuple(flags))
    battle.sides[side].elixir = 100000
    index = battle._deck_index(side, "GoblinBarrel")
    battle.sides[side].hand.slots[0] = index
    if evolved:
        # The count has reached the cost: this play is the evolved one.
        battle.sides[side].evolution_counts[index] = evo.CYCLES
    return battle


def run(battle, side, tile, ticks=60):
    """Plays the barrel and records each projectile's landing tick and every new body."""
    assert battle.play_card(side, "GoblinBarrel", *tile)
    known = {u.id for u in battle.units}
    seen = {}
    landed = {}
    made = []
    for _ in range(ticks):
        tick = battle.tick
        battle.step()
        live = {p.id for p in battle.projectiles}
        for pid, p in list(seen.items()):
            if pid not in live and pid not in landed:
                landed[pid] = (tick, p)
        for p in battle.projectiles:
            seen.setdefault(p.id, p)
        for unit in battle.units:
            if unit.id not in known:
                known.add(unit.id)
                made.append((tick, unit, unit.deploy_countdown))
    return seen, landed, made


class DecoyRowTest(unittest.TestCase):
    def test_the_decoy_row_is_the_barrel_with_goblin_dummies(self):
        row = evo.decoy_row()
        base = PROJECTILES["GoblinBarrelSpell"]
        self.assertEqual(row["spawn_character"], "GoblinDummy")
        self.assertEqual(row["spawn_character_count"], 3)
        self.assertEqual(row["spawn_character_deploy_time"], 1100)
        self.assertEqual(row["speed"], base["speed"])
        self.assertEqual(evo.CYCLES, 2)
        self.assertEqual(evo.EVOLVED_ROW, "GoblinBarrelSpell_EV1")

    def test_the_aim_turns_over_across_the_18000_width(self):
        self.assertEqual(evo.ARENA_WIDTH, 18000)
        self.assertEqual(evo.mirrored_aim(3500, 22500), (14500, 22500))
        self.assertEqual(evo.mirrored_aim(9000, 20000), (9000, 20000))


class DecoyCastTest(unittest.TestCase):
    def test_gb1_both_barrels_leave_the_king_and_land_on_the_same_tick(self):
        battle = new_battle(True)
        seen, landed, _ = run(battle, 0, TILE)
        self.assertEqual(len(seen), 2)
        real, decoy = sorted(seen.values(), key=lambda p: p.id)
        self.assertEqual(real.name, "GoblinBarrelSpell")
        self.assertEqual(decoy.name, "GoblinBarrelSpell_EV1_Decoy")
        # The deploy mask (merged) applies crforge's
        # symmetric snap to the barrel's aim: a left-half point lands 1 unit
        # left of the tile centre, so (3500, 22500) is placed at (3499, 22500).
        self.assertEqual((real.target_x, real.target_y), (TILE[0] - 1, TILE[1]))
        # The decoy mirrors the PLACED point: 18000 - 3499 = 14501.
        self.assertEqual((decoy.target_x, decoy.target_y), (MIRRORED[0] + 1, MIRRORED[1]))
        self.assertEqual(decoy.id, real.id + 1)
        self.assertEqual(decoy.speed, real.speed)
        self.assertEqual(landed[real.id][0], landed[decoy.id][0])

    def test_gb2_the_decoy_drops_three_goblin_dummies_of_81_hp(self):
        battle = new_battle(True)
        _, _, made = run(battle, 0, TILE)
        goblins = [m for m in made if m[1].card == "Goblin"]
        dummies = [m for m in made if m[1].card == "GoblinDummy"]
        self.assertEqual(len(goblins), 3)
        self.assertEqual(len(dummies), 3)
        for tick, dummy, deploy in dummies:
            self.assertEqual(dummy.side, 0)
            self.assertEqual(dummy.hp.hit_points, 81)
            self.assertEqual(dummy.damage, 66)
            self.assertEqual(deploy, 1050)  # 1100 - one tick
            self.assertLessEqual(abs(dummy.entity.x - MIRRORED[0]), 1000)
            self.assertLessEqual(abs(dummy.entity.y - MIRRORED[1]), 1000)
        self.assertEqual({t for t, _, _ in goblins}, {t for t, _, _ in dummies})

    def test_the_top_side_decoy_mirrors_too(self):
        battle = new_battle(True, side=1)
        tile = (14500, 9500)
        seen, _, made = run(battle, 1, tile)
        decoy = [p for p in seen.values() if p.name == evo.DECOY_PROJECTILE][0]
        # Same symmetric snap for the top side (side 1): the mirrored point
        # (3500, 9500) is placed at (3500, 9499).
        self.assertEqual((decoy.target_x, decoy.target_y), (3500, 9499))
        dummies = [u for _, u, _ in made if u.card == "GoblinDummy"]
        self.assertEqual(len(dummies), 3)
        self.assertTrue(all(u.side == 1 for u in dummies))

    def test_a_plain_barrel_throws_no_decoy(self):
        battle = new_battle(False)
        seen, _, made = run(battle, 0, TILE)
        self.assertEqual([p.name for p in seen.values()], ["GoblinBarrelSpell"])
        self.assertEqual([u for _, u, _ in made if u.card == "GoblinDummy"], [])


class RegisterTest(unittest.TestCase):
    def test_register_names_the_card_row_cycles_and_cast_hook(self):
        calls = []

        class Registry:
            def register(self, card, **fields):
                calls.append((card, fields))

        evo.register(Registry())
        self.assertEqual(calls, [("GoblinBarrel", {"evolved_row": "GoblinBarrelSpell_EV1",
                                                   "cycles": 2, "on_cast": evo.on_cast})])


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
