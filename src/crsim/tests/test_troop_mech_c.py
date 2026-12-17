"""Troop mechanics, batch c: Bandit / Boss Bandit dash.

The real game is the benchmark. Sources:
- Bandit: wiki "Dash Range 3.5-6", dash damage 389 at level 11 (shipped
  assassin.toml DashDamage 152 x the level-11 multiplier), "invulnerable while
  dashing" (wiki; shipped DashImmuneToDamageTime 150 ms after the dash).
- Boss Bandit: wiki "Dash Range 3.5-6", dash damage 491 at level 11 (shipped
  boss_bandit.toml DashMinRange 3500, DashMaxRange 6000, DashCooldown 800,
  DashDamage 192, DashImmuneToDamageTime 150).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.entity import S, has_flag, untouchable

STUNNED = 10 ** 9


def _silence_towers(battle):
    for unit in battle.units:
        if unit.kind in ("king", "princess"):
            unit.hold_fire = True
            unit.activation_delay_ms = -1
            unit.target.targeting_component_active = False


def _new(battle, before):
    return [u for u in battle.units if u.id not in before]


def _spawn(battle, side, card, x, y, **kwargs):
    before = {u.id for u in battle.units}
    battle._spawn(side, card, x, y, **kwargs)
    return _new(battle, before)


def _total(unit):
    return unit.hp.hit_points + (unit.hp.shield or 0)


def _setup(card, dist, played=False):
    """``card`` (side 0) and a stunned Golem ``dist`` units up the arena."""
    battle = Battle(decks=((card,) * 8, ("Zap",) * 8), levels=(11, 11))
    _silence_towers(battle)
    if played:
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
        before = {u.id for u in battle.units}
        assert battle.play_card(0, card, 9000, 9500)
        battle.step()
        body = _new(battle, before)[0]
    else:
        body = _spawn(battle, 0, card, 9000, 9500)[0]
    victim = _spawn(battle, 1, "Golem", 9000, 9500 + dist, deploy_ms=0)[0]
    victim.stun_until_ms = STUNNED
    return battle, body, victim


def _first_hit(card, dist, played=False, ticks=120):
    battle, body, victim = _setup(card, dist, played)
    last = _total(victim)
    dashed = False
    for _ in range(ticks):
        battle.step()
        dashed = dashed or body.entity.state == S.DASHING
        now = _total(victim)
        if last - now >= 5:
            return last - now, dashed
        last = now
    return None, dashed


class BanditDashTest(unittest.TestCase):

    def test_spawned_by_card_name_dashes_from_5_to_7_tiles(self):
        # A body made from the card's display name ("Bandit") stands for the
        # Assassin row; its targeting read its dash columns by the entity's
        # name and found none, so it walked up and hit for an ordinary 194.
        for dist in (5000, 6000, 7000):
            self.assertEqual(_first_hit("Bandit", dist), (389, True), dist)

    def test_played_bandit_dashes(self):
        for dist in (5000, 7000):
            self.assertEqual(_first_hit("Bandit", dist, played=True), (389, True), dist)

    def test_no_dash_inside_the_minimum_range(self):
        # 3 tiles centre to centre: inside DashMinRange 3500 (+ the radii).
        self.assertEqual(_first_hit("Bandit", 3000), (194, False))

    def test_invulnerable_while_dashing(self):
        # A Zap on the Bandit while it dashes (and in the 150 ms after) does
        # nothing; one cast before the dash starts hits for the Zap's 192.
        battle, body, _ = _setup("Bandit", 5000)
        dash_ticks = []
        for _ in range(60):
            battle.step()
            if body.entity.state == S.DASHING:
                dash_ticks.append(battle.tick)
                self.assertTrue(untouchable(body.entity))
        self.assertTrue(dash_ticks)

        def zap_loss(at_tick):
            battle, body, _ = _setup("Bandit", 5000)
            while battle.tick < at_tick:
                battle.step()
            hp = _total(body)
            battle.sides[1].elixir = 100000
            battle.sides[1].hand.slots[0] = battle._deck_index(1, "Zap")
            self.assertTrue(battle.play_card(1, "Zap", body.entity.x, body.entity.y))
            for _ in range(5):
                battle.step()
            return hp - _total(body)

        self.assertGreater(zap_loss(dash_ticks[0] - 3), 0)
        for tick in dash_ticks:
            self.assertEqual(zap_loss(tick), 0, tick)


class BossBanditDashTest(unittest.TestCase):

    def test_dashes_for_491_from_5_to_7_tiles(self):
        for dist in (5000, 6000, 7000):
            self.assertEqual(_first_hit("BossBandit", dist, played=True), (491, True), dist)

    def test_no_dash_inside_the_minimum_range(self):
        self.assertEqual(_first_hit("BossBandit", 3000, played=True), (245, False))


def _charge_distance(card):
    """Tiles of path a played ``card`` walks (free arena, own half) before it charges.

    The path, not the straight line: the body walks round its King Tower."""
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8), levels=(11, 11))
    _silence_towers(battle)
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
    before = {u.id for u in battle.units}
    assert battle.play_card(0, card, 3500, 4500)
    last, walked = {}, {}
    for _ in range(200):
        battle.step()
        for body in _new(battle, before):
            e = body.entity
            if body.id in last:
                x, y = last[body.id]
                walked[body.id] += ((e.x - x) ** 2 + (e.y - y) ** 2) ** 0.5
            elif e.state == S.MOVING:
                walked[body.id] = 0.0
            if body.id in walked:
                last[body.id] = (e.x, e.y)
            if has_flag(e, "CHARGING"):
                # The tick the flag rises moved at the walking speed already counted.
                return walked[body.id] / 1000
    return None


class ChargeRangeTest(unittest.TestCase):
    """Wiki "Charge Range": Prince 2.5, Ram Rider 2.5, Dark Prince 3 tiles; the
    shipped 2026-10 tables publish ChargeRange 250 / 250 / 300 (x10 units of
    run-up). The generated rows held the 2023 300 / 300 / 350."""

    def test_run_up_before_the_charge(self):
        for card, tiles in (("Prince", 2.5), ("RamRider", 2.5), ("DarkPrince", 3.0)):
            walked = _charge_distance(card)
            self.assertIsNotNone(walked, card)
            self.assertAlmostEqual(walked, tiles, delta=0.15, msg=card)

    def test_prince_charges_into_a_target_6_tiles_away(self):
        # 6 tiles centre to centre leaves ~2.6 tiles of run-up before his range:
        # enough for the real 2.5-tile charge (783 at L11), not for 3 tiles.
        battle, body, victim = _setup("Prince", 6000, played=True)
        last = _total(victim)
        for _ in range(120):
            battle.step()
            now = _total(victim)
            if last - now >= 5:
                break
            last = now
        self.assertEqual(last - now, 783)


if __name__ == "__main__":
    unittest.main()
