"""The twelve hero abilities of hero_abilities_more.py, pinned at level 11.

Each claim is a real-game number (docs/REAL_ABILITIES.md: Supercell's August
and October 2026 notes, the wiki hero pages, the live 16.635.8 rows) asserted
through the public surface: ``play_card``, ``activate_ability``, ``step``,
``units``. The battle is the plain ``Battle`` (through ``AbilityBattle``): the
ability system is native since 76e387c and battle.py carries the Tombstone /
Goblins death entry, the command redirect and the hero Goblins summon
.

Run: ``cd src/crsim/tests && python -m unittest test_hero_abilities_more``.
"""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import abilities
from crsim import hero_abilities_more as M
from crsim.entity import has_flag

from ability_harness import AbilityBattle, install_damage_hook, remove_damage_hook


ELIXIR = abilities.SCALE
FROZEN_MS = 200000


def setUpModule():
    install_damage_hook()


def tearDownModule():
    remove_damage_hook()


def _battle(base):
    deck = (base,) + ("Knight",) * 7
    return AbilityBattle(decks=(deck, ("Knight",) * 8), heroes={base})


def _step(battle, ticks):
    for _ in range(ticks):
        battle.step()


def _hero(base, x=9000, y=11000):
    battle = _battle(base)
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, base)
    before = {u.id for u in battle.units}
    assert battle.play_card(0, base, x, y), base
    _step(battle, 45)
    made = [u for u in battle.units if u.id not in before and u.side == 0 and u.hero_form]
    assert made, base
    return battle, made[0]


def _frozen(battle, side, row, x, y):
    battle._spawn(side, row, x, y, wait_ms=FROZEN_MS)
    return [u for u in battle.units if u.side == side and u.kind not in ("king", "princess")][-1]


def _active(battle, side, row, x, y):
    battle._spawn(side, row, x, y)
    return [u for u in battle.units if u.side == side and u.kind not in ("king", "princess")][-1]


def _activate(battle, unit, elixir=5):
    battle.sides[unit.side].elixir = elixir * ELIXIR
    ok = battle.activate_ability(unit.id)
    return ok, (elixir * ELIXIR - battle.sides[unit.side].elixir) // ELIXIR


def _hp(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points


def _drops(battle, unit, ticks):
    out = []
    last = _hp(unit)
    for tick in range(ticks):
        battle.step()
        now = _hp(unit)
        if now < last:
            out.append((tick, last - now))
        last = now
    return out


def _new(battle, before, side=0):
    return [u for u in battle.units if u.id not in before and u.side == side
            and not u.dead and u.kind not in ("king", "princess")]


class RegistryTest(unittest.TestCase):

    def test_all_twelve_rows_are_registered(self):
        for row in ("IceGolemiteHero_Ability", "IceWizardHero_ability",
                    "ElectroWizardHero_Ability", "BerserkerHeroAbility", "WizardHeroAbility",
                    "BalloonHero_Ability", "BarbLogHeroAbility", "BowlerHeroAbility",
                    "DarkPrinceHero_Ability", "EliteArcherHero_Ability",
                    "Tombstone_hero_Ability", "GoblinHero_Ability"):
            self.assertTrue(abilities.registered(row), row)

    def test_real_number_scaling_keeps_level_11(self):
        self.assertEqual(M._real(508, 11), 508)
        self.assertLess(M._real(508, 9), 508)


class CostTest(unittest.TestCase):
    """WIKI Heroes list: the ability elixir of each hero (single use, AUG)."""

    def _cost(self, base, cost):
        battle, unit = _hero(base)
        ok, paid = _activate(battle, unit)
        self.assertTrue(ok, battle.abilities.last_refusal)
        self.assertEqual(paid, cost)
        _step(battle, 200)
        ok, paid = _activate(battle, unit) if not unit.dead else (False, 0)
        self.assertFalse(ok)
        self.assertEqual(paid, 0)

    def test_ice_golem_2(self):
        self._cost("IceGolemite", 2)

    def test_ice_wizard_2(self):
        self._cost("IceWizard", 2)

    def test_electro_wizard_2(self):
        self._cost("ElectroWizard", 2)

    def test_berserker_3(self):
        self._cost("Berserker", 3)

    def test_wizard_1(self):
        self._cost("Wizard", 1)

    def test_balloon_2(self):
        self._cost("Balloon", 2)

    def test_bowler_2(self):
        self._cost("Bowler", 2)

    def test_dark_prince_3(self):
        self._cost("DarkPrince", 3)

    def test_magic_archer_2(self):
        self._cost("EliteArcher", 2)


class IceGolemTest(unittest.TestCase):

    def test_three_blasts_of_69_1500_ms_apart(self):
        # AUG: 69 per blast; WIKI: 3 blasts over the 3 s storm.
        battle, golem = _hero("IceGolemite", y=12000)
        dummy = _frozen(battle, 1, "Golem", 9000, 13800)
        self.assertTrue(battle.activate_ability(golem.id))
        drops = [d for d in _drops(battle, dummy, 100) if d[1] == 69]
        self.assertEqual([t for t, _ in drops], [0, 30, 60])

    def test_slow_is_30_percent_for_2_s(self):
        battle, golem = _hero("IceGolemite", y=12000)
        dummy = _frozen(battle, 1, "Golem", 9000, 13800)
        self.assertTrue(battle.activate_ability(golem.id))
        _step(battle, 2)
        self.assertAlmostEqual(dummy.status_multiplier(), 0.7)
        self.assertNotEqual(dummy.stun_until_ms > battle.time_ms, True)  # a slow, not a freeze
        _step(battle, 60 + 40 + 2)
        self.assertAlmostEqual(dummy.status_multiplier(), 1.0)

    def test_storm_radius_is_4_tiles(self):
        battle, golem = _hero("IceGolemite", y=12000)
        gy = golem.entity.y
        near = _frozen(battle, 1, "Knight", 9000, gy + 3800)
        far = _frozen(battle, 1, "Knight", 9000, gy + 5200)
        self.assertTrue(battle.activate_ability(golem.id))
        _step(battle, 1)
        self.assertEqual(near.hp.maximum - _hp(near), 69)
        self.assertEqual(_hp(far), far.hp.maximum)


class IceWizardTest(unittest.TestCase):

    def test_pending_until_a_chilled_enemy_then_a_266_hp_cube(self):
        battle, wiz = _hero("IceWizard", y=9000)
        before = {u.id for u in battle.units}
        self.assertTrue(battle.activate_ability(wiz.id))
        _step(battle, 5)
        self.assertTrue(wiz.ability_pending)          # no chilled enemy yet
        self.assertEqual(_new(battle, before), [])
        golem = _frozen(battle, 1, "Golem", 9000, 13500)   # inside his 5.5-tile reach
        _step(battle, 80)
        cubes = [u for u in _new(battle, before) if u.row == M.IW_CUBE]
        self.assertEqual([c.hp.maximum for c in cubes], [266])
        self.assertFalse(wiz.ability_pending)
        self.assertTrue(golem.hp.hit_points < golem.hp.maximum)

    def test_freeze_deals_46_and_holds_then_slows(self):
        # OCT: freeze damage 89 -> 46.
        battle, wiz = _hero("IceWizard", y=9000)
        golem = _frozen(battle, 1, "Golem", 9000, 13500)
        self.assertTrue(battle.activate_ability(wiz.id))
        drops = _drops(battle, golem, 40)
        self.assertIn(46, [d for _, d in drops])
        cube = [u for u in battle.units if u.row == M.IW_CUBE][0]
        self.assertGreater(golem.stun_until_ms, battle.time_ms - 50)
        cube.hp.hit_points = 0
        _step(battle, 2)
        self.assertLessEqual(golem.stun_until_ms, battle.time_ms)
        until, speed, hit_speed = golem.status_buffs["IceWizardHero_SlowBuff"]
        self.assertEqual((until - battle.time_ms + 100, speed, hit_speed), (2000, 0.7, 0.7))

    def test_plays_with_its_floating_cube_rider(self):
        # [EXT.IceWizardHero] SpawnAttach, SpawnCharacter IceWizardHeroFloatingCube.
        battle, wiz = _hero("IceWizard", y=9000)
        cubes = [u for u in battle.units if u.row == "IceWizardHeroFloatingCube"]
        self.assertEqual(len(cubes), 1)
        self.assertIs(cubes[0].rider_parent, wiz)
        self.assertFalse(cubes[0].hero_form)
        self.assertEqual(cubes[0].damage, 0)
        self.assertTrue(has_flag(cubes[0].entity, "UNTARGETABLE"))
        self.assertTrue(battle.activate_ability(wiz.id))

    def test_death_while_pending_with_no_target_refunds(self):
        battle, wiz = _hero("IceWizard", y=9000)
        ok, paid = _activate(battle, wiz)
        self.assertTrue(ok)
        self.assertEqual(paid, 2)
        wiz.hp.hit_points = 0
        _step(battle, 2)
        self.assertEqual(battle.sides[0].elixir // ELIXIR, 5)


class ElectroWizardTest(unittest.TestCase):

    def test_surge_is_128_at_3_6x_for_3_s(self):
        battle, ewiz = _hero("ElectroWizard", y=11000)
        dummy = _frozen(battle, 1, "Golem", 9000, 14500)
        _step(battle, 40)
        self.assertTrue(battle.activate_ability(ewiz.id))
        drops = _drops(battle, dummy, 100)
        # Re-pinned 2026-12-01 (projectile-mech): MultipleTargets 2 /
        # AllTargetsHit now reach the unit config, so both bolts land on a
        # lone target: 2 x 128 a surge hit (and 2 x 117 = 234 after it), as
        # the real Electro Wizard's two bolts both hit a lone target.
        surge = [t for t, d in drops if d == 2 * 128]
        self.assertGreaterEqual(len(surge), 5)
        gaps = [b - a for a, b in zip(surge, surge[1:])]
        self.assertTrue(all(g == 10 for g in gaps), gaps)   # 1800 / 3.6 = 500 ms
        self.assertLessEqual(surge[-1] - surge[0], 60)      # within the 3 s buff
        self.assertEqual(ewiz.damage, 117)                  # back to normal

    def test_no_recovery_after_the_surge(self):
        # OCT 10-19: the attack delay after the ability was removed.
        battle, ewiz = _hero("ElectroWizard", y=11000)
        _step(battle, 40)
        self.assertTrue(battle.activate_ability(ewiz.id))
        for _ in range(80):
            battle.step()
            self.assertFalse(has_flag(ewiz.entity, "NO_ATTACK"))


class BerserkerTest(unittest.TestCase):

    def test_bear_form_lasts_3_5_s_with_167_hits_and_3x_speed(self):
        battle, bers = _hero("Berserker", y=12500)
        dummy = _frozen(battle, 1, "Golem", 9000, 14500)
        _step(battle, 10)
        self.assertTrue(battle.activate_ability(bers.id))
        self.assertTrue(bers.config is not None)
        _step(battle, 3)
        self.assertTrue(getattr(bers, "bear_form", False))
        self.assertTrue(has_flag(bers.entity, "UNKILLABLE"))
        self.assertAlmostEqual(bers.status_multiplier(), 1.5)
        self.assertAlmostEqual(bers.attack_multiplier(), 3.0)
        self.assertIn(167, [d for _, d in _drops(battle, dummy, 60)])
        _step(battle, 10)
        self.assertFalse(bers.bear_form)
        self.assertFalse(has_flag(bers.entity, "UNKILLABLE"))

    def test_unkillable_in_bear_form(self):
        battle, bers = _hero("Berserker", y=9000)
        self.assertTrue(battle.activate_ability(bers.id))
        _step(battle, 3)
        battle._spawn(1, "Pekka", bers.entity.x, bers.entity.y + 1200)
        _step(battle, 60)
        self.assertFalse(bers.dead)


class WizardTest(unittest.TestCase):

    def test_flies_for_3_5_s(self):
        battle, wiz = _hero("Wizard", y=10000)
        self.assertFalse(wiz.entity.air)
        self.assertTrue(battle.activate_ability(wiz.id))
        _step(battle, 3)            # 200 ms trigger + 200 ms climb
        self.assertFalse(wiz.entity.air)
        _step(battle, 6)
        self.assertTrue(wiz.entity.air)
        self.assertAlmostEqual(wiz.status_multiplier(), 1.5)
        _step(battle, 70)
        self.assertFalse(wiz.entity.air)

    def test_airborne_bolt_261_and_tornado_43(self):
        battle, wiz = _hero("Wizard", y=10500)
        dummy = _frozen(battle, 1, "Golem", 9000, 14500)
        _step(battle, 5)
        self.assertTrue(battle.activate_ability(wiz.id))
        drops = [d for _, d in _drops(battle, dummy, 80)]
        self.assertIn(261, drops)
        self.assertIn(43, drops)


class BalloonTest(unittest.TestCase):

    def test_skeletrooper_473_hp_lands_on_the_closest_ground_enemy(self):
        battle, balloon = _hero("Balloon", y=11000)
        knight = _frozen(battle, 1, "Knight", 9000, 15500)
        _frozen(battle, 1, "Golem", 12000, 17000)
        before = {u.id for u in battle.units}
        self.assertTrue(battle.activate_ability(balloon.id))
        drops = _drops(battle, knight, 60)
        troopers = [u for u in _new(battle, before) if u.row == "SkeletonTrooper"]
        self.assertEqual([t.hp.maximum for t in troopers], [473])
        self.assertLess(math.hypot(troopers[0].entity.x - knight.entity.x,
                                   troopers[0].entity.y - knight.entity.y), 1500)
        self.assertEqual(drops[0][1], 263)   # WIKI landing damage

    def test_with_no_target_it_drops_under_the_balloon(self):
        battle, balloon = _hero("Balloon", y=9000)
        before = {u.id for u in battle.units}
        self.assertTrue(battle.activate_ability(balloon.id))
        _step(battle, 5)
        troopers = [u for u in _new(battle, before) if u.row == "SkeletonTrooper"]
        self.assertEqual(len(troopers), 1)
        self.assertLess(abs(troopers[0].entity.y - balloon.entity.y), 1500)


class BarbarianBarrelTest(unittest.TestCase):

    def test_played_hero_barrel_leaves_the_hero_barbarian(self):
        # R4-5: SPELL_HERO.BarbLog_hero throws BarbLogHeroProjectile, whose roll
        # (BarbLogHeroProjectileRolling, SpawnCharacter BarbLogBarbarianHero)
        # leaves the hero barbarian at its end. The engine used to roll the
        # plain log and leave a plain Barbarian with no ability.
        battle = _battle("Barbarian Barrel")
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Barbarian Barrel")
        before = {u.id for u in battle.units}
        self.assertTrue(battle.play_card(0, "Barbarian Barrel", 9000, 9000))
        rolls = set()
        for _ in range(45):
            battle.step()
            rolls |= {p.name for p in battle.projectiles}
        self.assertEqual(rolls, {"BarbLogHeroProjectileRolling"})
        made = [u for u in _new(battle, before) if u.kind == "troop"]
        self.assertEqual([u.row for u in made], ["BarbLogBarbarianHero"])
        barb = made[0]
        self.assertTrue(barb.hero_form)
        self.assertEqual(barb.ability_charges, 1)
        # The roll is 4500 (BarbLogHeroProjectileRolling range) from the snapped
        # play point; he has walked a little since he stood.
        self.assertGreater(barb.entity.y - 9000, 4500)
        self.assertEqual(_activate(battle, barb), (True, 1))

    def test_plain_barrel_still_leaves_a_barbarian(self):
        battle = AbilityBattle(decks=(("BarbLog",) + ("Knight",) * 7, ("Knight",) * 8))
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "BarbLog")
        before = {u.id for u in battle.units}
        self.assertTrue(battle.play_card(0, "BarbLog", 9000, 9000))
        _step(battle, 45)
        made = [u for u in _new(battle, before) if u.kind == "troop"]
        self.assertEqual([(u.row, u.hero_form) for u in made], [("Barbarian", False)])

    def _barbarian(self):
        # The hero barbarian made directly (the roll's SpawnCharacter, as above)
        # so the re-roll is measured from a fixed point.
        battle = _battle("BarbLog")
        battle._spawn(0, "BarbLogBarbarianHero", 9000, 9000, deploy_ms=0)
        barb = [u for u in battle.units if u.row == "BarbLogBarbarianHero"][0]
        barb.hero_form = True
        _step(battle, 2)
        return battle, barb

    def test_reroll_heals_half_the_missing_hp_and_hits_116(self):
        battle, barb = self._barbarian()
        knight = _frozen(battle, 1, "Golem", barb.entity.x + 1500, barb.entity.y + 2500)
        barb.hp.hit_points = barb.hp.maximum - 200
        ok, paid = _activate(battle, barb)
        self.assertTrue(ok, battle.abilities.last_refusal)
        self.assertEqual(paid, 1)
        start_y = barb.entity.y
        drops = _drops(battle, knight, 25)
        self.assertEqual(barb.hp.maximum - barb.hp.hit_points, 100)   # 50% of 200
        self.assertIn(116, [d for _, d in drops])
        self.assertAlmostEqual(barb.entity.y - start_y, 2000, delta=250)  # 1 back, 3 rolled


class BowlerTest(unittest.TestCase):

    def test_three_siege_shots_of_508_from_11_tiles(self):
        battle, bowler = _hero("Bowler", y=7000)
        golem = _frozen(battle, 1, "Golem", 9000, 17500)   # 10.5 tiles away
        self.assertTrue(battle.activate_ability(bowler.id))
        _step(battle, 4)
        start = (bowler.entity.x, bowler.entity.y)
        drops = [d for _, d in _drops(battle, golem, 135)]
        # rooted for the 7.3 s of the siege
        self.assertEqual((bowler.entity.x, bowler.entity.y), start)
        drops += [d for _, d in _drops(battle, golem, 40)]
        self.assertEqual(drops.count(508), 3)

    def test_siege_shot_is_halved_on_a_crown_tower(self):
        battle, bowler = _hero("Bowler", x=3500, y=15000)
        tower = [u for u in battle.units if u.side == 1 and u.kind == "princess"
                 and u.entity.x < 9000][0]
        before = _hp(tower)
        self.assertTrue(battle.activate_ability(bowler.id))
        drops = [d for _, d in _drops(battle, tower, 100)]
        self.assertIn(254, drops)
        self.assertLess(_hp(tower), before)


class DarkPrinceTest(unittest.TestCase):

    def test_dismount_makes_a_1356_hp_rhino_and_a_307_blast(self):
        battle, dp = _hero("DarkPrince", y=10000)
        knight = _frozen(battle, 1, "Golem", 9000, 12500)
        before = {u.id for u in battle.units}
        y0 = dp.entity.y
        ok, paid = _activate(battle, dp)
        self.assertEqual((ok, paid), (True, 3))
        drops = [d for _, d in _drops(battle, knight, 30)]
        rhinos = [u for u in _new(battle, before) if u.row == M.DP_MOUNT]
        self.assertEqual([r.hp.maximum for r in rhinos], [1356])
        self.assertIn(307, drops)
        self.assertAlmostEqual(y0 - dp.entity.y, 2000, delta=300)

    def test_blast_spares_crown_towers(self):
        battle, dp = _hero("DarkPrince", x=3500, y=12500)
        tower = [u for u in battle.units if u.side == 1 and u.kind == "princess"
                 and u.entity.x < 9000][0]
        dp.entity.y = tower.entity.y - 2000
        before = _hp(tower)
        self.assertTrue(battle.activate_ability(dp.id))
        _step(battle, 12)
        self.assertEqual(_hp(tower), before)


class MagicArcherTest(unittest.TestCase):

    def test_decoy_271_hp_and_3_5_tiles_back(self):
        battle, ma = _hero("EliteArcher", y=10000)
        before = {u.id for u in battle.units}
        y0 = ma.entity.y
        self.assertTrue(battle.activate_ability(ma.id))
        _step(battle, 10)
        decoys = [u for u in _new(battle, before) if u.row == M.MA_DECOY]
        self.assertEqual([d.hp.maximum for d in decoys], [271])
        self.assertAlmostEqual(y0 - ma.entity.y, 3500, delta=600)
        _step(battle, 140)
        self.assertTrue(decoys[0].dead or decoys[0].removed)

    def test_triple_shot_48_each_piercing(self):
        battle, ma = _hero("EliteArcher", y=9000)
        a = _frozen(battle, 1, "Knight", 9000, 13500)
        b = _frozen(battle, 1, "Knight", 9000, 15000)
        self.assertTrue(battle.activate_ability(ma.id))
        hits_a, hits_b = [], []
        last_a, last_b = _hp(a), _hp(b)
        for _ in range(120):
            battle.step()
            if _hp(a) < last_a:
                hits_a.append(last_a - _hp(a))
            if _hp(b) < last_b:
                hits_b.append(last_b - _hp(b))
            last_a, last_b = _hp(a), _hp(b)
        self.assertIn(48, hits_a)
        self.assertIn(48, hits_b)      # the arrow went through the first knight


class TombstoneTest(unittest.TestCase):

    def _tomb(self):
        battle, tomb = _hero("Tombstone")
        passive = [u for u in battle.units if u.row == M.TB_PASSIVE][0]
        return battle, tomb, passive

    def test_button_works_while_the_tomb_stands(self):
        # Tombstone_hero_kill_check destroys the tombstone of an active Queen; recorded
        # real games use the ability from a second after the play (PRO_REPLAY_CHECK.md).
        battle, tomb, passive = self._tomb()
        self.assertEqual(_activate(battle, passive), (True, 5))
        _step(battle, 4)
        self.assertTrue(tomb.dead)
        self.assertEqual(len([u for u in battle.units if u.row == M.TB_ACTIVE]), 1)

    def test_button_after_the_tomb_falls(self):
        battle, tomb, passive = self._tomb()
        tomb.hp.hit_points = 0
        _step(battle, 2)
        ok, paid = _activate(battle, passive)
        self.assertEqual((ok, paid), (True, 5))

    def test_command_on_the_tombstone_goes_to_the_monster(self):
        battle, tomb, passive = self._tomb()
        self.assertEqual(M.ability_body_id(battle, tomb.id), passive.id)

    def test_tomb_queen_4224_hp_422_damage(self):
        # AUG: Tomb Queen 4224 HP, 422 damage, 7-tile sight.
        battle, tomb, passive = self._tomb()
        tomb.hp.hit_points = 0
        _step(battle, 2)
        before = {u.id for u in battle.units}
        self.assertTrue(_activate(battle, passive)[0])
        _step(battle, 1)
        queens = [u for u in _new(battle, before) if u.row == M.TB_ACTIVE]
        self.assertEqual(len(queens), 1)
        queen = queens[0]
        self.assertEqual(queen.hp.maximum, 4224)
        self.assertEqual(queen.damage, 422)
        self.assertTrue(passive.dead or passive.removed)
        x, y = queen.entity.x, queen.entity.y
        _step(battle, 30)
        # Stands 2 s: it never walks (state STANDING throughout), but the
        # skeletons walking out of its body push it (the push pass runs for a
        # STANDING unit too, as crforge), +40/-36 in all.
        self.assertEqual(queen.entity.state, 0)
        self.assertEqual((queen.entity.x, queen.entity.y), (x + 40, y - 36))

    def test_window_closes_after_1_5_s(self):
        battle, tomb, passive = self._tomb()
        tomb.hp.hit_points = 0
        _step(battle, 32)
        ok, paid = _activate(battle, passive)
        self.assertEqual((ok, paid), (False, 0))

    def test_queen_leaves_4_skeletons(self):
        battle, tomb, passive = self._tomb()
        tomb.hp.hit_points = 0
        _step(battle, 2)
        self.assertTrue(_activate(battle, passive)[0])
        _step(battle, 1)
        queen = [u for u in battle.units if u.row == M.TB_ACTIVE][0]
        before = {u.id for u in battle.units}
        queen.hp.hit_points = 0
        _step(battle, 3)
        self.assertEqual(len([u for u in _new(battle, before) if u.row == M.TB_SKELETON]), 4)


class GoblinsTest(unittest.TestCase):

    def _banner(self):
        battle = _battle("Knight")
        battle._spawn(0, "GoblinHero", 9000, 10000)
        goblins = [u for u in battle.units if u.row == M.GB_GOBLIN]
        _step(battle, 25)
        for goblin in goblins:
            goblin.hp.hit_points = 0
        _step(battle, 2)
        flags = [u for u in battle.units if u.row == M.GB_FLAG and not u.dead]
        return battle, flags

    def test_last_goblin_leaves_a_banner_that_summons_2_goblins(self):
        battle, flags = self._banner()
        self.assertEqual(len(flags), 1)
        before = {u.id for u in battle.units}
        ok, paid = _activate(battle, flags[0])
        self.assertEqual((ok, paid), (True, 1))
        _step(battle, 25)          # 500 ms trigger, 200 ms apart, banner gone at 950 ms
        made = [u for u in _new(battle, before) if u.row == M.GB_DUMMY]
        self.assertEqual(len(made), 2)                       # AUG: 3 -> 2
        self.assertEqual([u.hp.maximum for u in made], [202, 202])
        self.assertTrue(flags[0].dead or flags[0].removed)

    def _played(self):
        battle = _battle("Goblins")
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Goblins")
        self.assertTrue(battle.play_card(0, "Goblins", 9000, 11000))
        _step(battle, 45)
        return battle, [u for u in battle.units if u.side == 0 and u.played_card == "Goblins"]

    def test_hero_goblins_play_summons_four_goblin_heroes(self):
        # ROW SPELL_HERO.Goblins_hero: SummonCharacter GoblinHero, SummonNumber 4.
        battle, goblins = self._played()
        self.assertEqual([u.row for u in goblins], [M.GB_GOBLIN] * 4)

    def test_goblins_falling_on_one_tick_leave_one_banner(self):
        # GoblinHero_Check_Last_Goblin_To_Fall: one last goblin, so one banner
        # even when one hit (a Fireball) kills the four on the same tick.
        battle, goblins = self._played()
        for goblin in goblins:
            goblin.hp.hit_points = 0
        _step(battle, 2)
        self.assertEqual(len([u for u in battle.units if u.row == M.GB_FLAG]), 1)

    def test_live_goblin_has_no_free_cast(self):
        # GoblinHero_Show_Disabled_Button: the button is disabled until the
        # banner stands, so a command on a live goblin neither casts nor pays
        # (the legacy path used to cast it for free).
        battle, goblins = self._played()
        self.assertEqual(_activate(battle, goblins[0]), (False, 0))

    def test_command_on_a_goblin_goes_to_the_banner(self):
        battle, goblins = self._played()
        other = _active(battle, 0, M.GB_GOBLIN, 3500, 10000)
        for goblin in goblins:
            goblin.hp.hit_points = 0
        other.hp.hit_points = 0
        _step(battle, 2)
        flag = [u for u in battle.units if u.row == M.GB_FLAG][0]
        late = _active(battle, 0, M.GB_GOBLIN, 3500, 10000)
        self.assertEqual(M.ability_body_id(battle, late.id), flag.id)
        self.assertEqual(_activate(battle, late), (True, 1))

    def test_hero_goblins_leave_other_goblin_cards_plain(self):
        # R4-5: declaring hero Goblins names the Goblins card, not its Goblin
        # body row, so Goblin Gang's goblins stay Goblin (the HERO_BY_BASE row
        # chain maps Goblin -> Goblin_dummy, which the old lookup used).
        battle = AbilityBattle(decks=(("Goblins", "GoblinGang") + ("Knight",) * 6,
                                      ("Knight",) * 8), heroes={"Goblin"})
        self.assertIsNone(battle._hero_key("Goblins", 0))
        battle = AbilityBattle(decks=(("Goblins", "GoblinGang") + ("Knight",) * 6,
                                      ("Knight",) * 8), heroes={"goblins"})
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "GoblinGang")
        before = {u.id for u in battle.units}
        self.assertTrue(battle.play_card(0, "GoblinGang", 9000, 11000))
        _step(battle, 45)
        rows = sorted({u.row for u in _new(battle, before)})
        self.assertNotIn(M.GB_GOBLIN, rows)
        self.assertNotIn("Goblin_dummy", rows)
        self.assertIn("Goblin", rows)

    def test_a_side_pair_declares_the_hero_for_that_side_only(self):
        battle = AbilityBattle(decks=(("Goblins",) + ("Knight",) * 7,
                                      ("Goblins",) + ("Knight",) * 7),
                               heroes={(1, "Goblins")})
        self.assertIsNone(battle._hero_key("Goblins", 0))
        self.assertEqual(battle._hero_key("Goblins", 1), "Goblins")

    def test_banner_button_lasts_5_s(self):
        battle, flags = self._banner()
        _step(battle, 101)
        ok, paid = _activate(battle, flags[0]) if not flags[0].dead else (False, 0)
        self.assertEqual((ok, paid), (False, 0))


class HeroReadsTest(unittest.TestCase):
    """The reads hero_abilities.py's effects need,
    played by hero_abilities_more._hero_reads before the unit pass."""

    def test_no_attack_timer_holds_the_attack(self):
        battle, knight = _hero("Knight", y=12500)
        dummy = _frozen(battle, 1, "Golem", 9000, 13800)
        _step(battle, 30)
        knight.no_attack_until_ms = battle.time_ms + 2000
        towers = (109, 218)    # the princess towers' shots on the Golem
        drops = [d for _, d in _drops(battle, dummy, 40) if d not in towers]
        self.assertEqual(drops, [])
        self.assertTrue(has_flag(knight.entity, "NO_ATTACK"))
        _step(battle, 2)
        self.assertFalse(has_flag(knight.entity, "NO_ATTACK"))
        self.assertTrue([d for _, d in _drops(battle, dummy, 40) if d not in towers])

    def test_no_move_timer_stops_the_walk_without_a_stun(self):
        battle, knight = _hero("Knight", y=8000)
        _step(battle, 2)
        knight.no_move_until_ms = battle.time_ms + 800
        _step(battle, 2)
        y = knight.entity.y
        _step(battle, 12)
        self.assertEqual(knight.entity.y, y)
        self.assertLessEqual(knight.stun_until_ms, battle.time_ms)
        _step(battle, 10)
        self.assertNotEqual(knight.entity.y, y)

    def test_mini_pekka_hit_speeds_the_pancake_timer(self):
        from crsim import hero_abilities as H
        battle, mp = _hero("MiniPekka", y=12500)
        _frozen(battle, 1, "Golem", 9000, 13800)
        timer = H.find_run(mp, H.PancakeTimer)
        _step(battle, 60)
        # without a hit, 60 steps add 60 * 50 = 3000 at most
        self.assertGreater(timer.progress + timer.stacks * H.PANCAKE_INTERVAL_MS, 8000)

    def test_hurled_victim_is_airborne_for_the_flight(self):
        battle, giant = _hero("Giant", y=11000)
        knight = _active(battle, 1, "Knight", 9000, 13000)
        _step(battle, 30)
        self.assertTrue(battle.activate_ability(giant.id))
        airborne = []
        for _ in range(80):
            battle.step()
            airborne.append(knight.entity.air)
        self.assertIn(True, airborne)
        self.assertFalse(airborne[-1])
        self.assertLessEqual(airborne.count(True), 31)


if __name__ == "__main__":
    unittest.main()
