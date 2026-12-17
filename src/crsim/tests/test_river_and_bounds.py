"""Ground units stay off the river and every unit stays on the arena (docs/FUZZ.md F4, F5, F8).

Real game: a ground troop is never seen standing in the river, a Goblin Barrel, Royal Delivery
or Graveyard aimed at the water makes its troops on the banks, and nothing is ever pushed or
pulled off the arena. crforge agrees on each point covered here:

* F4: BuffPush.push (the Tornado's pull) sets pushStuck on a ground victim, so the victim's next
  displacement, its walk and the crowd's pushes included, is kept off the water by GridMove.
* F5: CharacterSpawns.impactSpawn relocates a ground child off the water
  (CharacterSpawns.java:505-522), and an area effect's spawn point is relocated the same way
  (CharacterSpawns.spawnPoint, :1440-1455).
* F8: GridMove stops each axis at the arena's edge cell; the port's direct displacements tested
  the target's cell with a truncating division, so a point in (-500, 0) read as cell 0.

F3 (a crowd's own pushes putting a ground unit on the river with no Tornado) is
crforge-faithful and is documented in docs/FUZZ.md, not changed here.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.movement import S

ARENA_W = 18000
ARENA_H = 32000


def _battle(cards0, cards1):
    battle = Battle(decks=((cards0,) * 8, (cards1,) * 8))
    battle.start_cooldown = False
    for side in (0, 1):
        battle.sides[side].elixir = 100000
    return battle


def _play(battle, side, card, x, y):
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    assert battle.play_card(side, card, x, y), (side, card, x, y)


def _water(battle, x, y):
    return (0 <= x < ARENA_W and 0 <= y < ARENA_H
            and bool(battle.grid.water(x // 500, y // 500) & 1))


def _deep_in_water(battle, unit):
    """The fuzzer's ground_unit_in_water test: a walking ground body whose centre and the four
    points a quarter tile away are all water."""
    entity = unit.entity
    if (unit.kind != "troop" or entity.air or entity.z or unit.movement_config.jump_enabled
            or entity.state in (S.JUMPING, S.DASHING)):
        return False
    x, y = entity.x, entity.y
    return all(_water(battle, px, py)
               for px, py in ((x, y), (x - 250, y), (x + 250, y), (x, y - 250), (x, y + 250)))


class TornadoKeepsGroundOffWaterTest(unittest.TestCase):
    """F4: a Tornado on the river packs Barbarians against the bank; its pull's stuck mark keeps
    their own steps off the water. Before the fix a Barbarian walked from (9672, 14999) to
    (9674, 15819) in five ticks, mid-river, while the Tornado held it."""

    def test_barbarians_packed_against_the_bank_stay_on_it(self):
        battle = _battle("Barbarians", "Tornado")
        _play(battle, 0, "Barbarians", 9000, 14500)
        wet = []
        for tick in range(40):
            if tick == 10:
                _play(battle, 1, "Tornado", 9000, 16000)
            battle.step()
            wet += [(tick, u.id, u.entity.x, u.entity.y) for u in battle.units
                    if _deep_in_water(battle, u)]
        self.assertEqual(wet, [])

    def test_a_pull_marks_a_ground_victim_stuck_and_a_flyer_not(self):
        battle = _battle("Knight", "Tornado")
        battle._spawn(0, "Knight", 9000, 12000)
        battle._spawn(0, "Minions", 9000, 12000)
        _play(battle, 1, "Tornado", 9000, 13000)
        marks = {}
        original = Battle._zone_pull_tick

        def spy(self, zone):
            original(self, zone)
            for unit in self._zone_targets(zone):
                if unit.kind == "troop":
                    marks.setdefault(unit.entity.air, set()).add(unit.movement.push_stuck)

        battle._zone_pull_tick = spy.__get__(battle)
        for _ in range(30):
            battle.step()
        self.assertEqual(marks.get(False), {1})
        self.assertEqual(marks.get(True), {0})


class ImpactAndAreaSpawnsLandOffWaterTest(unittest.TestCase):
    """F5: children made by a spell's impact or an area effect start on land."""

    def _made_on_water(self, card, x, y, ticks):
        battle = _battle(card, "Knight")
        known = {u.id for u in battle.units}
        _play(battle, 0, card, x, y)
        made = []
        for _ in range(ticks):
            battle.step()
            for unit in battle.units:
                if unit.id not in known:
                    known.add(unit.id)
                    made.append((unit.row, unit.entity.x, unit.entity.y,
                                 _water(battle, unit.entity.x, unit.entity.y)))
        self.assertTrue(made, card)
        return [entry for entry in made if entry[3]]

    def test_goblin_barrel_on_the_river_lands_its_goblins_on_a_bank(self):
        # Before: two of the three Goblins were made at y = 16212, mid-river.
        self.assertEqual(self._made_on_water("GoblinBarrel", 9000, 16000, 60), [])

    def test_goblin_barrel_beside_a_bridge_lands_its_goblins_off_the_water(self):
        # Before: all three Goblins were made on river cells beside the left bridge.
        self.assertEqual(self._made_on_water("GoblinBarrel", 1000, 15500, 60), [])

    def test_little_princes_guard_is_called_onto_land(self):
        # Fuzz smoke seed 95: a top-side Little Prince at (16284, 14775) called his guard
        # 2000 behind him, at (16284, 16775), a river cell. crforge's spawnGuard relocates
        # the point behind off the water.
        from crsim import champion_abilities
        battle = _battle("Knight", "LittlePrince")
        battle._spawn(1, "LittlePrince", 16284, 14775)
        prince = battle.units[-1]
        champion_abilities._lp_spawn_guard(battle.abilities, prince, (16284, 14775))
        guard = battle.units[-1]
        self.assertEqual(guard.row, "ChampionGuard")
        self.assertFalse(_water(battle, guard.entity.x, guard.entity.y),
                         (guard.entity.x, guard.entity.y))

    def test_graveyard_on_the_river_raises_no_skeleton_in_it(self):
        # Before: 3 of 15 Skeletons rose on river cells (e.g. 6193, 16494).
        self.assertEqual(self._made_on_water("Graveyard", 9000, 16000, 260), [])


class DisplacementsStayOnTheArenaTest(unittest.TestCase):
    """F8: pushes and pulls end inside [0, 18000) x [0, 32000)."""

    def test_a_pushback_at_the_left_edge_stops_on_the_edge(self):
        battle = _battle("Knight", "Knight")
        battle._spawn(1, "Knight", 300, 22000)
        knight = battle.units[-1]
        knight.entity.x, knight.entity.y = 300, 22000
        # A push of 1800 straight left from a point to the knight's right: before the fix it
        # ended at x = -1500 + 300 when the target cell read as 0, i.e. at x = -389 for the
        # fuzzer's Golden Knight.
        battle._push_unit(knight, 700, 22000, 689)
        self.assertEqual((knight.entity.x, knight.entity.y), (0, 22000))

    def test_a_pushback_toward_the_bottom_edge_keeps_its_sideways_share(self):
        battle = _battle("Knight", "Knight")
        battle._spawn(0, "Knight", 5000, 200)
        knight = battle.units[-1]
        knight.entity.x, knight.entity.y = 5000, 200
        battle._push_unit(knight, 4400, 1000, 1000)
        self.assertEqual((knight.entity.x, knight.entity.y), (5600, 0))

    def test_a_tornado_at_the_arena_edge_never_pulls_below_zero(self):
        # The overshoot clamp's floor division used to leave a victim at y = -1.
        battle = _battle("Knight", "Tornado")
        battle._spawn(0, "Knight", 5000, 1)
        knight = battle.units[-1]
        knight.entity.x, knight.entity.y = 5000, 1
        _play(battle, 1, "Tornado", 9000, 1000)
        low = []
        for _ in range(30):
            for zone in battle.zones:
                zone.x, zone.y = 6000, 0
            battle.step()
            low.append(min(knight.entity.x, knight.entity.y))
        self.assertGreaterEqual(min(low), 0)

    def test_a_tornado_centred_off_the_arena_drags_to_the_edge_only(self):
        battle = _battle("Knight", "Tornado")
        battle._spawn(0, "Knight", 200, 5000)
        knight = battle.units[-1]
        knight.entity.x, knight.entity.y = 200, 5000
        _play(battle, 1, "Tornado", 9000, 5000)
        xs = []
        for _ in range(30):
            for zone in battle.zones:
                zone.x, zone.y = -300, 5000
            battle.step()
            xs.append(knight.entity.x)
        self.assertGreaterEqual(min(xs), 0)

    def test_the_card_blind_placement_rule_refuses_a_point_left_of_the_arena(self):
        battle = _battle("Knight", "Knight")
        self.assertFalse(battle.can_place_troop(0, -1, 5000))
        self.assertFalse(battle.can_place_troop(0, -499, 5000))
        self.assertFalse(battle.can_place_troop(1, 5000, 32000))
        self.assertTrue(battle.can_place_troop(0, 0, 5000))

    def test_the_card_rule_keeps_crforges_map_check_and_lands_on_the_arena(self):
        # MapCheck accepts x >= -499 (the uneven bound crforge reproduces); the placement
        # search then moves the drop onto a legal tile, so no unit is made off the arena.
        battle = _battle("Knight", "Knight")
        self.assertTrue(battle.can_place_troop(0, -1, 5000, "Knight"))
        known = {u.id for u in battle.units}
        _play(battle, 0, "Knight", -1, 5000)
        battle.step()
        made = [u for u in battle.units if u.id not in known]
        self.assertTrue(made)
        for unit in made:
            self.assertTrue(0 <= unit.entity.x < ARENA_W and 0 <= unit.entity.y < ARENA_H)


if __name__ == "__main__":
    unittest.main()
