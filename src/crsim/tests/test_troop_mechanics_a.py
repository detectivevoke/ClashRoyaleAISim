"""Troop mechanics against the real game (L11): Executioner, Electro Giant, Battle
Healer, Clone, Little Prince, Goblin Machine, Three Musketeers.

The real game is the benchmark. Real values are the
level-11 figures in src/crsim/data/real_game/real_game_stats.json (Fandom wiki
card pages and Cards table, retrieved 2026-11-30); each test names its source.
crforge (commit 1f4243c4) is cited only for implementation detail.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, Unit
from crsim.card_data_all import SPELLS

LEVEL = 11
POINT = (9000, 14500)
TOWERS = ("king", "princess")


def _silent_battle(decks=None):
    battle = Battle(decks=decks or (("Knight",) * 8, ("Knight",) * 8),
                    levels=(LEVEL, LEVEL))
    battle.sides[0].elixir = battle.sides[1].elixir = 10 ** 6
    for unit in list(battle.units):
        unit.hold_fire = True
        unit.activation_delay_ms = 10 ** 9
        unit.target.targeting_component_active = False
    return battle


def _place(battle, card, x=POINT[0], y=POINT[1], side=0, still=True):
    unit = Unit(battle, battle._new_id(), side, "troop", x, y, card, level=LEVEL)
    battle._register(unit)
    unit.deploy_countdown = 0
    if still:
        unit.target.targeting_component_active = False
        unit.wait_countdown = 200000
        unit.entity.state = S.WAITING_TO_DEPLOY
    else:
        unit.wait_countdown = 0
        unit.entity.state = S.MOVING
    return unit


def _steps(battle, n):
    for _ in range(n):
        battle.step()


class CloneShieldTest(unittest.TestCase):
    """Clone card page: "Clone Hitpoints 1", "Clone Shield Hitpoints 1"."""

    def _clone_of(self, original):
        battle = original.battle
        battle._clone_zone(0, POINT[0], POINT[1], SPELLS["Clone"], LEVEL, "Common")
        clones = [u for u in battle.units if u.is_clone]
        self.assertEqual(len(clones), 1)
        return clones[0]

    def test_a_shielded_troop_clone_keeps_a_shield_of_one(self):
        battle = _silent_battle()
        prince = _place(battle, "DarkPrince")
        self.assertGreater(prince.hp.shield, 1)
        clone = self._clone_of(prince)
        self.assertEqual((clone.hp.hit_points, clone.hp.maximum), (1, 1))
        self.assertEqual((clone.hp.shield, clone.hp.shield_maximum), (1, 1))

    def test_the_clone_shield_takes_one_hit_before_the_body(self):
        battle = _silent_battle()
        prince = _place(battle, "DarkPrince")
        clone = self._clone_of(prince)
        from crsim.combat import DamageApplication
        from crsim.battle import UnitDamageQueries
        DamageApplication.damage(clone.hp, 500, None, 0, 0,
                                 UnitDamageQueries(clone, None, 1))
        self.assertEqual((clone.hp.shield, clone.hp.hit_points), (0, 1))

    def test_a_broken_shield_is_not_restored_on_the_clone(self):
        battle = _silent_battle()
        prince = _place(battle, "DarkPrince")
        prince.hp.shield = 0
        clone = self._clone_of(prince)
        self.assertEqual(clone.hp.shield, 0)

    def test_an_unshielded_troop_clone_has_no_shield(self):
        battle = _silent_battle()
        knight = _place(battle, "Knight")
        clone = self._clone_of(knight)
        self.assertEqual((clone.hp.shield, clone.hp.shield_maximum), (0, 0))


def _total(unit):
    if unit.dead or unit.hp is None:
        return 0
    return unit.hp.hit_points + (unit.hp.shield or 0)


def _duel_battle(card):
    battle = Battle(decks=((card,) * 8, ("Golem",) * 8), levels=(LEVEL, LEVEL))
    battle.sides[0].elixir = battle.sides[1].elixir = 10 ** 6
    return battle


def _spawn(battle, side, card, x, y):
    before = {u.id for u in battle.units}
    battle._spawn(side, card, x, y)
    battle.step()
    return [u for u in battle.units if u.id not in before and u.kind not in TOWERS]


def _freeze(units):
    for unit in units:
        unit.speed_config.speed = 0
        unit.attack_forbidden = True


def _losses(battle, units, ticks):
    """(time_ms, row, hp lost, stun_until_ms) for every loss of any of ``units``."""
    last = {u.id: _total(u) for u in units}
    out = []
    for _ in range(ticks):
        battle.step()
        for unit in units:
            now = _total(unit)
            if now != last[unit.id]:
                out.append((battle.time_ms, unit.row, last[unit.id] - now, unit.stun_until_ms))
                last[unit.id] = now
    return out


class ElectroGiantReflectTest(unittest.TestCase):
    """Electro Giant card page (rev 2026-11-07): Reflection 192 damage (97 to
    towers) at level 11, Zap Pack stun 0.5 s on the attacker."""

    def _reflect_on(self, attacker, dy=2000, ticks=120):
        battle = _duel_battle("ElectroGiant")
        giant = _spawn(battle, 1, "ElectroGiant", 9000, 13500 + dy)
        _freeze(giant)
        bodies = _spawn(battle, 0, attacker, 9000, 13500)
        return _losses(battle, bodies, ticks)

    def test_a_melee_attacker_takes_192_and_a_half_second_stun_per_hit(self):
        losses = self._reflect_on("Knight")
        self.assertGreaterEqual(len(losses), 2, losses)
        for time_ms, _, lost, stun_until in losses:
            self.assertEqual(lost, 192)
            # The loss is read after the step, whose clock has moved one tick
            # past the tick the hit (and its stun) landed on.
            self.assertEqual(stun_until - (time_ms - 50), 500)

    def test_a_ranged_attacker_in_reach_is_struck_back(self):
        # Musketeer shooting from 2 tiles: inside 2000 + both radii.
        losses = self._reflect_on("Musketeer")
        self.assertTrue(losses)
        self.assertEqual({lost for _, _, lost, _ in losses}, {192})

    def test_a_ranged_attacker_out_of_reach_is_not_struck_back(self):
        # From 5.5 tiles the Musketeer stands outside 2000 + 750 + 500.
        battle = _duel_battle("ElectroGiant")
        giant = _spawn(battle, 1, "ElectroGiant", 9000, 19000)
        _freeze(giant)
        musketeer = _spawn(battle, 0, "Musketeer", 9000, 13500)
        _freeze(musketeer)
        musketeer[0].attack_forbidden = False
        hp_before = _total(giant[0])
        losses = _losses(battle, musketeer, 120)
        self.assertLess(_total(giant[0]), hp_before)
        self.assertEqual(losses, [])

    def test_a_crown_tower_takes_97(self):
        battle = _duel_battle("ElectroGiant")
        tower = next(u for u in battle.units
                     if u.side == 1 and getattr(u, "slot", None) == "right")
        battle.sides[0].elixir = 10 ** 6
        giant = _spawn(battle, 0, "ElectroGiant", tower.entity.x, tower.entity.y - 3000)
        losses = _losses(battle, [tower], 200)
        # The tower loses the Giant's own hits too; every shot of the tower at
        # the Giant is struck back for 97.
        self.assertIn(97, {lost for _, _, lost, _ in losses})
        self.assertLessEqual({lost for _, _, lost, _ in losses}, {97, giant[0].damage})

    def test_a_spell_is_not_struck_back(self):
        battle = _duel_battle("ElectroGiant")
        giant = _spawn(battle, 1, "ElectroGiant", 9000, 15500)
        _freeze(giant)
        king = battle.find_king(0)
        before = _total(king)
        battle.pending_spells.append((battle.time_ms, 0, "Zap", 9000, 15500))
        _steps(battle, 20)
        self.assertLess(_total(giant[0]), giant[0].hp.maximum)
        self.assertEqual(_total(king), before)


def _duel(card, dummy="Golem", dy=5000, ticks=300, extra=()):
    """One side-0 ``card`` against frozen side-1 dummies; losses of every dummy."""
    battle = _duel_battle(card)
    ok = battle.play_card(0, card, 9000, 13000)
    assert ok, card
    battle.step()
    dummies = _spawn(battle, 1, dummy, 9000, 13000 + dy)
    for ex, ey, row in extra:
        dummies += _spawn(battle, 1, row, ex, ey)
    _freeze(dummies)
    return dummies, _losses(battle, dummies, ticks)


def _gaps(times):
    return [b - a for a, b in zip(times, times[1:])]


class ExecutionerAxeTest(unittest.TestCase):
    """Executioner card page (rev 2026-11-08): Hit Speed 0.9 s, Axe Time 1.5 s,
    atk_speed 2.4 s, dmg_hits 2 (the axe hits on the way out and back),
    Projectile Range 7 tiles."""

    def test_one_throw_every_2400_hitting_out_and_back(self):
        _, losses = _duel("Executioner")
        times = [t for t, _, _, _ in losses]
        self.assertGreaterEqual(len(times), 6, losses)
        # Pairs: out-hit and back-hit of one throw, then the next throw.
        outs = times[0::2]
        self.assertEqual(_gaps(outs[:3]), [2400, 2400])
        self.assertEqual(_gaps(times[1::2][:3]), [2400, 2400])
        for out, back in zip(times[0::2], times[1::2]):
            self.assertLess(back - out, 1500)

    def test_the_axe_hits_everything_in_its_line(self):
        # A second dummy 2 tiles behind the target, in the same line: the axe
        # flies 7 tiles from the Executioner, so it is hit out and back too.
        dummies, _ = _duel("Executioner", dy=4000, ticks=60,
                           extra=((9000, 19000, "Golem"),))
        # Within one throw (first hit at ~1.7 s, back by ~3.2 s) each body
        # takes the axe twice.
        damage = 179
        self.assertEqual([u.hp.maximum - _total(u) for u in dummies], [2 * damage] * 2)

    def test_the_axe_hits_air(self):
        _, losses = _duel("Executioner", dummy="LavaHound")
        self.assertGreaterEqual(len(losses), 2)

    @unittest.expectedFailure
    def test_axe_damage_168(self):
        """real-game mismatch: axe damage per hit, real 168 (dmg_11, card page
        rev 2026-11-08) vs engine 179 (AxeManProjectile Damage 70 in both the
        client row and the 16.635.8 table, scaled to level 11). The sources
        disagree: test_card_audit_s2.ExecutionerTest reads 179 off the Cards
        table, so this stays a recorded open question, not a fix."""
        _, losses = _duel("Executioner")
        self.assertEqual(losses[0][2], 168)


class LittlePrinceRampTest(unittest.TestCase):
    """Little Prince card page (rev 2026-08-14): Hit Speed (Stage 1) 1.2 s,
    (Stage 2) 0.6 s, (Stage 3) 0.4 s; the table ramps after 3 and 6 attacks
    and resets once he walks 0.3 s without attacking."""

    def test_hit_speed_ramps_1200_600_400(self):
        _, losses = _duel("LittlePrince", dy=4000, ticks=300)
        gaps = _gaps([t for t, _, _, _ in losses])
        self.assertEqual(gaps[:9], [1200, 1200, 600, 600, 600, 400, 400, 400, 400])

    def test_the_ramp_resets_after_walking(self):
        battle = _duel_battle("LittlePrince")
        battle.play_card(0, "LittlePrince", 9000, 13000)
        battle.step()
        first = _spawn(battle, 1, "Knight", 9000, 17000)
        _freeze(first)
        first[0].hp.hit_points = first[0].hp.maximum = 10 ** 6
        _losses(battle, first, 200)
        prince = next(u for u in battle.units if u.row == "LittlePrince")
        self.assertGreaterEqual(prince.ramp_count, 6)
        # Kill the target (no death spawn); he walks on, and the grace runs out.
        first[0].hp.hit_points = 0
        battle.on_death(first[0])
        _steps(battle, 40)
        self.assertEqual(prince.ramp_count, 0)
        self.assertNotIn("LittlePrinceRamp", prince.status_buffs)
        second = _spawn(battle, 1, "Golem", prince.entity.x, prince.entity.y + 4000)
        _freeze(second)
        gaps = _gaps([t for t, _, _, _ in _losses(battle, second, 120)])
        self.assertEqual(gaps[:3], [1200, 1200, 600])


def _still_machine(battle, x=9000, y=13000):
    machine = _spawn(battle, 0, "GoblinMachine", x, y)[0]
    machine.speed_config.speed = 0
    return machine


class GoblinMachineRocketTest(unittest.TestCase):
    """Goblin Machine card page (rev 2026-11-01): Rocket Launcher 304 damage
    (152 to crown towers), radius 1.5 tiles, range 2.5-5 tiles, air & ground."""

    def _rocket_losses(self, dy, ticks=400):
        battle = _duel_battle("GoblinMachine")
        _still_machine(battle)
        dummies = _spawn(battle, 1, "Golem", 9000, 13000 + dy)
        dummies += _spawn(battle, 1, "Knight", 9000, 13000 + dy + 1000)
        _freeze(dummies)
        return _losses(battle, dummies, ticks)

    def test_a_rocket_in_the_ring_deals_304_in_a_1500_radius(self):
        losses = self._rocket_losses(4500)
        self.assertTrue(losses)
        # Both the marked Golem and the Knight 1 tile behind it take the splash.
        self.assertEqual({(row, lost) for _, row, lost, _ in losses},
                         {("Golem", 304), ("Knight", 304)})

    def test_rockets_repeat_every_shot_plus_cooldown(self):
        # Table cadence: AttackCooldown 4000 from the shot, then the mark and
        # AttackDelay 1000: one rocket every 5 s on a still target.
        losses = [t for t, row, _, _ in self._rocket_losses(4500) if row == "Golem"]
        self.assertEqual(_gaps(losses[:3]), [5000, 5000])

    def test_nothing_beyond_five_tiles(self):
        self.assertEqual(self._rocket_losses(7500, ticks=200), [])

    def test_a_crown_tower_takes_152(self):
        battle = _duel_battle("GoblinMachine")
        tower = next(u for u in battle.units
                     if u.side == 1 and getattr(u, "slot", None) == "right")
        tower.attack_forbidden = True
        _still_machine(battle, tower.entity.x, tower.entity.y - 5000)
        losses = _losses(battle, [tower], 200)
        self.assertTrue(losses)
        self.assertEqual({lost for _, _, lost, _ in losses}, {152})

    @unittest.expectedFailure
    def test_rocket_hit_speed_3500(self):
        """real-game mismatch: rocket cadence, real 3.5 s (card page Rocket
        Launcher Hit Speed) vs engine 5.0 s (16.635.8 table AttackCooldown 4000
        from the shot plus AttackDelay 1000, as crforge's TargetIndicatorAttack
        runs it)."""
        losses = [t for t, row, _, _ in self._rocket_losses(4500) if row == "Golem"]
        self.assertEqual(_gaps(losses[:2]), [3500])


class ThreeMusketeersReworkTest(unittest.TestCase):
    """Three Musketeers card page (rev 2026-11-30) and Version History
    2026-10-05: 906 hit points, ranged 204 (air & ground, range 6), melee 314
    (ground), hit speed 1.3 s."""

    def test_the_card_plays_three_reworked_musketeers(self):
        battle = _duel_battle("ThreeMusketeers")
        before = {u.id for u in battle.units}
        self.assertTrue(battle.play_card(0, "ThreeMusketeers", 9000, 10000))
        battle.step()
        bodies = [u for u in battle.units if u.id not in before]
        self.assertEqual([u.row for u in bodies], ["ThreeMusketeer_Rework"] * 3)
        self.assertEqual({u.hp.maximum for u in bodies}, {906})

    def test_a_ground_target_in_reach_takes_the_314_bayonet_every_1300(self):
        _, losses = _duel("ThreeMusketeers", dy=1500, ticks=120)
        self.assertEqual({lost for _, _, lost, _ in losses}, {314})
        first_body = [t for t, _, _, _ in losses][0::3]
        self.assertEqual(_gaps(first_body[:3]), [1300, 1300])

    def test_a_far_ground_target_takes_the_204_shot(self):
        battle = _duel_battle("ThreeMusketeers")
        battle.play_card(0, "ThreeMusketeers", 9000, 10000)
        battle.step()
        dummy = _spawn(battle, 1, "Golem", 9000, 15500)
        _freeze(dummy)
        for unit in battle.units:
            if unit.row == "ThreeMusketeer_Rework":
                unit.speed_config.speed = 0
        losses = _losses(battle, dummy, 120)
        self.assertTrue(losses)
        self.assertEqual({lost for _, _, lost, _ in losses}, {204})

    def test_an_air_target_in_reach_takes_the_shot_not_the_bayonet(self):
        _, losses = _duel("ThreeMusketeers", dummy="LavaHound", dy=1500, ticks=80)
        self.assertTrue(losses)
        self.assertEqual({lost for _, _, lost, _ in losses}, {204})


class BattleHealerSpawnHealTest(unittest.TestCase):
    """Battle Healer card page (rev 2026-08-20): "200 (Spawn Healing) 100
    (Healing per hit)", spawn_heal_11 50, heal_11 25, four pulses 0.25 s apart.
    The hit heal's 4 x 25 is pinned in test_heal_on_hit."""

    def _gains(self, unit, battle, ticks):
        gains, last = [], unit.hp.hit_points
        for _ in range(ticks):
            battle.step()
            if unit.hp.hit_points != last:
                gains.append(unit.hp.hit_points - last)
                last = unit.hp.hit_points
        return gains

    def test_deploying_heals_friendly_troops_four_pulses_of_50(self):
        battle = _silent_battle(decks=(("BattleHealer",) * 8, ("Knight",) * 8))
        knight = _place(battle, "Knight", 9000, 12000)
        knight.hp.hit_points -= 1000
        self.assertTrue(battle.play_card(0, "BattleHealer", 9000, 10000))
        self.assertEqual(self._gains(knight, battle, 60), [50, 50, 50, 50])

    def test_the_healer_does_not_heal_herself_and_enemies_are_not_healed(self):
        battle = _silent_battle(decks=(("BattleHealer",) * 8, ("Knight",) * 8))
        enemy = _place(battle, "Knight", 9000, 11000, side=1)
        enemy.hp.hit_points -= 1000
        self.assertTrue(battle.play_card(0, "BattleHealer", 9000, 10000))
        battle.step()
        healer = next(u for u in battle.units if u.row == "BattleHealer")
        healer.hp.hit_points -= 500
        healer.attack_forbidden = True
        before = healer.hp.hit_points
        enemy_seen = [enemy.hp.hit_points]
        for _ in range(30):
            battle.step()
            enemy_seen.append(enemy.hp.hit_points)
        self.assertEqual(healer.hp.hit_points, before)
        # The enemy never gains (it may take the healer's hits).
        self.assertEqual(enemy_seen, sorted(enemy_seen, reverse=True))

    def test_a_cloned_healer_makes_no_spawn_heal(self):
        battle = _silent_battle()
        healer = _place(battle, "BattleHealer")
        battle.zones = []
        knight = _place(battle, "Knight", POINT[0] + 1500, POINT[1])
        knight.hp.hit_points -= 1000
        battle._clone_zone(0, POINT[0], POINT[1], SPELLS["Clone"], LEVEL, "Common")
        self.assertTrue(any(u.is_clone and u.row == "BattleHealer" for u in battle.units))
        self.assertEqual([z.card for z in battle.zones], [])
        self.assertIsNotNone(healer)


if __name__ == "__main__":
    unittest.main()
