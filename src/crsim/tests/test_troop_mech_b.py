"""Troop mechanics measured against the REAL game (level 11): Miner, Magic Archer,
Monk, Mother Witch and the other troop gaps of docs/card_audit/s4-s6.

Each test plays the card through the public Battle API and checks a real-game
number. Sources (snapshot src/crsim/data/real_game/real_game_stats.json, wiki
revisions recorded there, retrieved 2026-11-30):

* Miner: wiki Miner page (rev 2026-11-08) - Fast (90), deploy 1 s, dmg_11 194,
  crown_11 48, "can be deployed anywhere in the Arena".
* Magic Archer: wiki Cards table (rev 2026-11-29) dmg 135, range 7; wiki Magic
  Archer page - the arrow pierces and travels 11 tiles ("Projectile Range 11").
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle

FROZEN_MS = 10 ** 7
BIG_HP = 10 ** 6
FILLER = ("Knight", "Golem", "Skeletons", "Cannon", "Archers", "Giant", "Zap", "Arrows")


def battle(card0, card1="Golem"):
    deck0 = (card0,) + tuple(c for c in FILLER if c != card0)[:7]
    deck1 = (card1,) + tuple(c for c in FILLER if c != card1)[:7]
    return Battle(decks=(deck0, deck1))


def play(b, side, card, x, y):
    b.sides[side].elixir = 100000
    b.sides[side].hand.slots[0] = b._deck_index(side, card)
    return b.play_card(side, card, x, y)


def bodies(b, side, row=None):
    return [u for u in b.units if u.side == side and u.kind not in ("king", "princess")
            and not u.dead and (row is None or u.row == row)]


def frozen(b, side, card, x, y, hp=BIG_HP):
    b._spawn(side, card, x, y, wait_ms=FROZEN_MS)
    unit = bodies(b, side)[-1]
    if hp is not None:
        unit.hp.hit_points = unit.hp.maximum = hp
        unit.hp.team_pools = [hp, hp]
    return unit


def tower(b, side, slot):
    return [u for u in b.units if u.side == side and getattr(u, "slot", None) == slot][0]


def hp_of(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points


def drops_of(b, target, ticks):
    out, last = [], hp_of(target)
    for _ in range(ticks):
        b.step()
        now = hp_of(target)
        if now != last:
            out.append((b.time_ms, last - now))
        last = now
    return out


class MinerTest(unittest.TestCase):

    def test_walks_on_at_fast_after_surfacing(self):
        """Real game: the Miner surfaces and walks on at Fast (90). The engine
        spends the speed number as units per tick (90 -> 1.8 tiles/s, the same
        convention as every walker; docs/REAL_GAME_MECHANICS.md U6). Before the
        fix the surfaced Miner rocked in place: its explicit tunnel destination
        was never cleared, so the route kept steering it back."""
        b = battle("Miner")
        self.assertTrue(play(b, 0, "Miner", 3500, 9000))
        for _ in range(45):
            b.step()
        miner = bodies(b, 0, "Miner")[0]
        y0, t0 = miner.entity.y, b.time_ms
        while b.time_ms - t0 < 2000:
            b.step()
        tiles_per_s = (miner.entity.y - y0) / (b.time_ms - t0)
        self.assertAlmostEqual(tiles_per_s, 90 / 50, delta=0.1)

    def test_is_untargetable_while_it_tunnels(self):
        """Real game: the Miner travels underground and cannot be hit until it
        surfaces at the played tile."""
        b = battle("Miner")
        self.assertTrue(play(b, 0, "Miner", 3500, 20000))
        b.step()
        miner = bodies(b, 0, "Miner")[0]
        self.assertTrue(miner.underground)
        for _ in range(80):
            b.step()
            if not miner.underground:
                break
        self.assertFalse(miner.underground)
        # It surfaces on the played tile (the deploy grid snaps to a tile centre).
        self.assertLessEqual(abs(miner.entity.x - 3500), 500)
        self.assertLessEqual(abs(miner.entity.y - 20000), 500)

    def test_can_be_played_on_the_enemy_side(self):
        for x, y in ((3500, 23000), (9000, 22000), (5000, 20000)):
            b = battle("Miner")
            self.assertTrue(play(b, 0, "Miner", x, y), (x, y))

    def test_crown_tower_hit_is_39(self):
        """Recorded real games: 62 at level 16, the shipped -80% (docs/AI.md),
        so 39 at level 11. The wiki's 48 is an older version."""
        b = battle("Miner")
        target = tower(b, 1, "left")
        self.assertTrue(play(b, 0, "Miner", 3500, 23700))
        drops = drops_of(b, target, 160)
        self.assertTrue(drops)
        self.assertEqual(drops[0][1], 39)

    def test_troop_hit_stays_194(self):
        b = battle("Miner")
        b._spawn(0, "Miner", 9000, 13000)
        dummy = frozen(b, 1, "Golem", 9000, 14500)
        drops = drops_of(b, dummy, 80)
        self.assertTrue(drops)
        self.assertEqual(drops[0][1], 194)


class MagicArcherTest(unittest.TestCase):
    """Real game: the Magic Archer's arrow (135 at level 11, wiki Cards table) flies
    on through its target and hits every enemy in its line, up to 11 tiles from
    the archer (wiki Magic Archer, "Projectile Range 11"); his range is 7 tiles.
    Before the fix the arrow stopped at its target and only splashed 0.25 tiles."""

    def _shoot(self, others, ticks=50):
        b = battle("EliteArcher")
        self.assertTrue(play(b, 0, "EliteArcher", 9000, 4000 + 9000))
        b.step()
        archer = bodies(b, 0, "EliteArcher")[0]
        ay = archer.entity.y
        front = frozen(b, 1, "Golem", 9000, ay + 6000)
        made = [frozen(b, s, c, x, ay + dy) for s, c, x, dy in others]
        for _ in range(ticks):
            b.step()
        return archer, front, made

    def test_range_is_7_tiles_and_the_arrow_deals_135(self):
        archer, front, _ = self._shoot([])
        self.assertEqual(archer.config.range, 7000)
        self.assertEqual(BIG_HP - hp_of(front), 135)

    def test_the_arrow_pierces_every_enemy_in_its_line(self):
        _, front, (behind, further) = self._shoot(
            [(1, "Knight", 9000, 8000), (1, "Knight", 9000, 9800)])
        self.assertEqual(BIG_HP - hp_of(front), 135)
        self.assertEqual(BIG_HP - hp_of(behind), 135)
        self.assertEqual(BIG_HP - hp_of(further), 135)

    def test_the_arrow_stops_11_tiles_from_the_archer(self):
        # The arrow's tip ends 11 tiles out; its 0.25-tile body reaches a Knight
        # (radius 0.5 tiles) whose centre is at most 11.75 tiles away.
        _, _, (inside, beyond) = self._shoot(
            [(1, "Knight", 9000 - 2000, 11000), (1, "Knight", 9000 + 2000, 12000)])
        # Off the line: neither stands on the arrow's path (2 tiles aside).
        self.assertEqual(hp_of(inside), BIG_HP)
        self.assertEqual(hp_of(beyond), BIG_HP)
        _, _, (edge, past) = self._shoot(
            [(1, "Knight", 9000, 11500), (1, "Knight", 9000, 12500)])
        self.assertEqual(BIG_HP - hp_of(edge), 135)
        self.assertEqual(hp_of(past), BIG_HP)

    def test_the_arrow_spares_his_own_side(self):
        _, front, (friend,) = self._shoot([(0, "Knight", 9000, 3000)])
        self.assertEqual(BIG_HP - hp_of(front), 135)
        self.assertEqual(hp_of(friend), BIG_HP)


class MonkTest(unittest.TestCase):
    """Real game: the Monk's base attack is a three-hit combo, 140, 140, then 422
    with a knockback at level 11 (wiki Monk dmg_11 140, combo_11 422). The push is
    the shipped row's MeleePushback3 1800 with IsMeleePushbackAll3 (it moves even
    a heavy troop). Before the fix every hit was a flat 140 with no push. The
    Pensive Protection ability is tested with the ability system, not here."""

    def test_every_third_hit_is_a_422_combo(self):
        b = battle("Monk")
        b._spawn(0, "Monk", 9000, 13000)
        dummy = frozen(b, 1, "Golem", 9000, 15000)
        hits = [d for _, d in drops_of(b, dummy, 200)]
        self.assertGreaterEqual(len(hits), 6)
        self.assertEqual(hits[:6], [140, 140, 422, 140, 140, 422])

    def test_the_combo_knocks_a_troop_back_1_8_tiles(self):
        b = battle("Monk")
        b._spawn(0, "Monk", 9000, 13000)
        b._spawn(1, "Knight", 9000, 15500)
        knight = bodies(b, 1, "Knight")[0]
        knight.hp.hit_points = knight.hp.maximum = BIG_HP
        knight.hp.team_pools = [BIG_HP, BIG_HP]
        moves, last, y = [], BIG_HP, knight.entity.y
        for _ in range(160):
            b.step()
            if hp_of(knight) != last:
                moves.append((last - hp_of(knight), knight.entity.y - y))
            last, y = hp_of(knight), knight.entity.y
        self.assertEqual([d for d, _ in moves[:3]], [140, 140, 422])
        self.assertEqual([m for _, m in moves[:2]], [0, 0])
        self.assertAlmostEqual(moves[2][1], 1800, delta=10)


class MotherWitchTest(unittest.TestCase):
    """Real game (wiki Mother Witch, snapshot rev 2026-11-08): her shot (133 at level
    11) curses its target for 5 s; a cursed troop that dies becomes a Cursed Hog for
    her side: 629 HP, 53 damage every 1.2 s, buildings only, Very Fast (120). The
    curse is no stun. Before the fix no hog appeared and the curse's 5 s BuffTime
    froze the target as a stun."""

    def _witch_and_victim(self, card="Knight", hp=BIG_HP):
        b = battle("WitchMother", "Skeletons")
        b._spawn(0, "WitchMother", 9000, 13000)
        witch = bodies(b, 0, "WitchMother")[0]
        victim = frozen(b, 1, card, 9000, 18000, hp=hp)
        return b, witch, victim

    def _first_curse(self, b, victim):
        for _ in range(80):
            b.step()
            if victim.curse is not None:
                return
        self.fail("the victim was never cursed")

    @staticmethod
    def _kill(b, unit):
        unit.hp.hit_points = 0
        b.on_death(unit)
        b.step()

    def test_a_cursed_troop_that_dies_becomes_a_cursed_hog_for_her_side(self):
        b, _, victim = self._witch_and_victim("Skeleton", hp=None)
        before = {u.id for u in bodies(b, 0)}
        for _ in range(80):
            b.step()
            if victim.dead:
                break
        self.assertTrue(victim.dead)
        b.step()
        made = [u for u in bodies(b, 0) if u.id not in before]
        self.assertEqual([u.row for u in made], ["VoodooHog"])
        hog = made[0]
        self.assertEqual(hog.hp.maximum, 629)
        self.assertEqual(hog.damage, 53)
        self.assertEqual(hog.config.hit_speed, 1200)
        self.assertTrue(hog.config.target_only_buildings)
        self.assertEqual(hog.speed_config.speed, 120)
        self.assertLessEqual(abs(hog.entity.x - 9000), 100)
        self.assertLessEqual(abs(hog.entity.y - 18000), 1200)

    def test_her_shot_deals_133_and_curses_for_5_seconds(self):
        b, witch, victim = self._witch_and_victim()
        self._first_curse(b, victim)
        self.assertEqual(BIG_HP - hp_of(victim), 133)
        # Set on the impact's tick, read after that tick's clock advance.
        self.assertAlmostEqual(victim.curse[0] - b.time_ms, 5000, delta=50)

    def test_the_curse_is_not_a_stun(self):
        b, _, victim = self._witch_and_victim()
        self._first_curse(b, victim)
        self.assertLessEqual(getattr(victim, "stun_until_ms", 0), b.time_ms)

    def test_a_troop_that_dies_after_the_curse_ran_out_leaves_no_hog(self):
        b, witch, victim = self._witch_and_victim()
        self._first_curse(b, victim)
        self._kill(b, witch)
        for _ in range(110):  # 5.5 s
            b.step()
        before = {u.id for u in bodies(b, 0)}
        self._kill(b, victim)
        self.assertEqual([u for u in bodies(b, 0) if u.id not in before], [])

    def test_a_cursed_troop_killed_by_another_card_still_turns(self):
        b, witch, victim = self._witch_and_victim()
        self._first_curse(b, victim)
        self._kill(b, witch)
        for _ in range(40):  # 2 s, inside the curse
            b.step()
        before = {u.id for u in bodies(b, 0)}
        self._kill(b, victim)
        self.assertEqual([u.row for u in bodies(b, 0) if u.id not in before], ["VoodooHog"])

    def test_an_uncursed_troop_leaves_no_hog(self):
        b = battle("Knight", "Skeletons")
        victim = frozen(b, 1, "Knight", 9000, 18000)
        before = {u.id for u in bodies(b, 0)}
        self._kill(b, victim)
        self.assertEqual([u for u in bodies(b, 0) if u.id not in before], [])


def _first_drops(card, start_y, dummy_y, ticks):
    b = battle(card)
    b._spawn(0, card, 9000, start_y)
    dummy = frozen(b, 1, "Golem", 9000, dummy_y)
    return [d for _, d in drops_of(b, dummy, ticks)]


class SpecialDamageColumnsTest(unittest.TestCase):
    """The special/ramp damage columns now come from the shipped tables'
    level-one values (generate_card_data FIELD_MAP); the client JSON's stale
    values were levelled a second time. Real level-11 numbers: wiki snapshot
    (rev 2026-11-29 Cards table "Special Damage" / card-page vars)."""

    def test_mega_knight_jump_is_537(self):
        # Was 1136 (444 levelled).
        self.assertEqual(_first_drops("MegaKnight", 9000, 14500, 120)[0], 537)

    def test_prince_charge_is_783(self):
        # Was 1254 (490 levelled).
        self.assertEqual(_first_drops("Prince", 8000, 15000, 160)[0], 783)

    def test_mighty_miner_stages_are_43_204_409(self):
        # Was 43 / 512 / 1024 with 2.25 s stages; real 2 s per stage.
        hits = _first_drops("MightyMiner", 13000, 14800, 200)
        self.assertEqual(hits[0], 43)
        self.assertIn(204, hits)
        self.assertIn(409, hits)
        self.assertEqual(max(hits), 409)

    def test_inferno_dragon_stages_are_35_120_422(self):
        # Was 35 / 254 / 890.
        hits = _first_drops("InfernoDragon", 13000, 16500, 260)
        self.assertEqual(sorted(set(hits)), [35, 120, 422])


if __name__ == "__main__":
    unittest.main()
