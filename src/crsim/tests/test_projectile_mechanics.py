"""Projectile mechanics against the real game (level 11, CR wiki numbers).

Each test is a real-game number or behaviour: the CR wiki values are in
src/crsim/data/real_game/real_game_stats.json (wiki_vars_11). Where the
shipped data differs from the wiki in a stat value (the data-shipped owner's
area), the test pins the mechanic and the note beside it names the delta.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.combat import projectile_freezes

FREEZE_MS = 200000


def _battle(cards0, cards1=None):
    cards1 = cards1 or cards0
    deck0 = tuple(cards0) + ("Knight",) * (8 - len(cards0))
    deck1 = tuple(cards1) + ("Knight",) * (8 - len(cards1))
    return Battle(decks=(deck0, deck1))


def _new(battle, side, card, x, y, **kw):
    before = set(id(u) for u in battle.units)
    battle._spawn(side, card, x, y, **kw)
    return [u for u in battle.units if id(u) not in before]


def _frozen(battle, side, card, x, y, hp=None):
    unit = _new(battle, side, card, x, y, wait_ms=FREEZE_MS)[0]
    if hp is not None:
        unit.hp.hit_points = hp
    return unit


def _hp(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points


class ProjectileBuffIsNotAStunTest(unittest.TestCase):
    """Only a freeze TargetBuff (-100) stuns; a slow slows; a curse does neither."""

    def test_freeze_rows(self):
        for name in ("ElectroDragonProjectile", "ElectroSpiritProjectile",
                     "ZapSpiritProjectile", "IceSpiritsProjectile",
                     "IceSpiritsProjectile_EV1", "LighningSpell",
                     "electro_dragon_ev1_lightning_1", "prj_goblinstein_doctor"):
            self.assertTrue(projectile_freezes(name), name)
        for name in ("ice_wizardProjectile", "SnowballSpell", "FishermanProjectile",
                     "RamRiderBola", "VoodooProjectile", "SuperMiniPekkaHit",
                     "SuperEliteArcherArrow", "IceWizardHeroProjectile"):
            self.assertFalse(projectile_freezes(name), name)

    def test_witch_mother_curse_does_not_stun(self):
        """Real game: Mother Witch curses (the target turns into a Cursed Hog), no stun.

        VoodooProjectile's VoodooCurse (BuffTime 5000) used to fall back to the
        stun path: every hit froze the target for 5 s.
        """
        battle = _battle(["WitchMother"])
        knight = _frozen(battle, 1, "Knight", 9000, 15000)
        _new(battle, 0, "WitchMother", 9000, 11000)
        hit = False
        for _ in range(120):
            before = _hp(knight)
            battle.step()
            if _hp(knight) < before:
                hit = True
                break
        self.assertTrue(hit)
        self.assertLessEqual(knight.stun_until_ms, battle.time_ms)

    def test_ice_wizard_hit_slows_and_does_not_reset_inferno(self):
        """Real game: Ice Wizard slows (not stuns); a slowed Inferno keeps its ramp."""
        battle = _battle(["IceWizard"], ["InfernoTower"])
        inferno = _new(battle, 1, "InfernoTower", 9000, 19000, deploy_ms=0)[0]
        _new(battle, 0, "IceWizard", 9000, 14500, wait_ms=0)
        slowed = stunned = False
        for _ in range(120):
            battle.step()
            slowed = slowed or inferno.attack_multiplier() < 1.0
            stunned = stunned or inferno.stun_until_ms > battle.time_ms
        self.assertTrue(slowed)
        self.assertFalse(stunned)

    def test_electro_spirit_still_stuns(self):
        battle = _battle(["ElectroSpirit"])
        knight = _frozen(battle, 1, "Knight", 9000, 15000)
        _new(battle, 0, "ElectroSpirit", 9000, 13500, deploy_ms=0)
        stunned = False
        for _ in range(60):
            battle.step()
            stunned = stunned or knight.stun_until_ms > battle.time_ms
        self.assertTrue(stunned)


def _drops(battle, units, ticks):
    """(time_ms, [drop per unit]) for every tick on which any of ``units`` lost HP."""
    out = []
    last = [_hp(u) for u in units]
    for _ in range(ticks):
        battle.step()
        now = [_hp(u) for u in units]
        if now != last:
            out.append((battle.time_ms, [a - b for a, b in zip(last, now)]))
        last = now
    return out


class FirecrackerSparksTest(unittest.TestCase):
    """Real game (CR wiki, level 11): the shot bursts into 5 sparks of 64 each."""

    def test_target_at_the_burst_takes_all_five_sparks(self):
        battle = _battle(["Firecracker"], ["Golem"])
        golem = _frozen(battle, 1, "Golem", 9000, 16000, hp=100000)
        _new(battle, 0, "Firecracker", 9000, 11000)
        drops = _drops(battle, [golem], 60)
        self.assertEqual(drops[0][1], [5 * 64])

    def test_sparks_fly_on_behind_the_target(self):
        """A troop 3 tiles behind the target, on the line, takes sparks; one off the cone none."""
        battle = _battle(["Firecracker"])
        front = _frozen(battle, 1, "Knight", 9000, 16000, hp=100000)
        behind = _frozen(battle, 1, "Knight", 9000, 19000, hp=100000)
        aside = _frozen(battle, 1, "Knight", 14000, 19000, hp=100000)
        _new(battle, 0, "Firecracker", 9000, 11000)
        drops = _drops(battle, [front, behind, aside], 60)
        totals = [sum(d[i] for _, d in drops) for i in range(3)]
        self.assertEqual(totals[0], 320)
        self.assertGreater(totals[1], 0)
        self.assertEqual(totals[1] % 64, 0)
        self.assertEqual(totals[2], 0)


class ChainLightningTest(unittest.TestCase):
    """ChainedHitCount / ChainedHitRadius: the bolt hops to the nearest unhit enemy."""

    def test_electro_dragon_hits_three_targets(self):
        """Real game: 192 to each of 3 targets (CR wiki dmg_11 192, dmg_hits 3)."""
        battle = _battle(["ElectroDragon"])
        knights = [_frozen(battle, 1, "Knight", 6000 + i * 1200, 17000, hp=100000)
                   for i in range(4)]
        _new(battle, 0, "ElectroDragon", 6000, 14500)
        drops = _drops(battle, knights, 45)
        totals = [sum(d[i] for _, d in drops) for i in range(4)]
        self.assertEqual(sorted(totals), [0, 192, 192, 192])
        # Each hop waits 150 ms and then flies: the hits land on different ticks.
        self.assertEqual(len(drops), 3)

    def test_electro_spirit_zap_jumps_on(self):
        """Real game: the Electro Spirit's zap chains on to nearby enemies (99 each)."""
        battle = _battle(["ElectroSpirit"])
        knights = [_frozen(battle, 1, "Knight", 6000 + i * 1000, 17000, hp=100000)
                   for i in range(3)]
        _new(battle, 0, "ElectroSpirit", 6000, 15500, deploy_ms=0)
        drops = _drops(battle, knights, 60)
        totals = [sum(d[i] for _, d in drops) for i in range(3)]
        self.assertEqual(totals, [99, 99, 99])

    def test_no_hop_beyond_the_radius(self):
        """ElectroSpiritProjectile's hop radius is 3000, strictly inside."""
        battle = _battle(["ElectroSpirit"])
        near = _frozen(battle, 1, "Knight", 6000, 17000, hp=100000)
        far = _frozen(battle, 1, "Knight", 9000, 17000, hp=100000)
        _new(battle, 0, "ElectroSpirit", 6000, 15500, deploy_ms=0)
        drops = _drops(battle, [near, far], 60)
        self.assertEqual([sum(d[i] for _, d in drops) for i in range(2)], [99, 0])


def _play(battle, side, card, x, y):
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    return battle.play_card(side, card, x, y)


class ElectroWizardTest(unittest.TestCase):
    """Real game (CR wiki, level 11): 2 bolts of 117 (115 on the wiki: a data delta),
    both on a lone target; a 192 spawn zap that stuns in a 3-tile radius."""

    def test_lone_target_takes_both_bolts(self):
        battle = _battle(["ElectroWizard"])
        knight = _frozen(battle, 1, "Knight", 9000, 15000, hp=100000)
        _new(battle, 0, "ElectroWizard", 9000, 11000)
        drops = _drops(battle, [knight], 80)
        self.assertEqual(drops[0][1], [2 * 117])

    def test_two_targets_one_bolt_each(self):
        battle = _battle(["ElectroWizard"])
        knights = [_frozen(battle, 1, "Knight", 9000 + i * 1500, 15000, hp=100000)
                   for i in range(2)]
        _new(battle, 0, "ElectroWizard", 9000, 11000)
        drops = _drops(battle, knights, 80)
        self.assertEqual(drops[0][1], [117, 117])
        # Both bolts stun (BuffOnDamage ZapFreeze 500 ms).
        for knight in knights:
            self.assertGreater(knight.stun_until_ms, battle.time_ms - 2000)

    def test_deploy_zap_192_and_stun(self):
        battle = _battle(["ElectroWizard"])
        near = _frozen(battle, 1, "Knight", 9000, 15000, hp=100000)
        far = _frozen(battle, 1, "Knight", 9000, 18500, hp=100000)
        _play(battle, 0, "ElectroWizard", 9000, 13000)
        drops = _drops(battle, [near, far], 15)
        self.assertEqual([d for _, d in drops], [[192, 0]])
        self.assertGreater(near.stun_until_ms, battle.time_ms - 1000)
        self.assertLessEqual(far.stun_until_ms, 0)

    def test_ice_wizard_deploy_damage_and_slow(self):
        """Real 84 (wiki spawn_11): the shipped AEO.IceWizardCold 33 (Common-rebased)
        at the body's level 11 (data-shipped 2026-12; was the legacy 69 at level 3 = 83)."""
        battle = _battle(["IceWizard"])
        knight = _frozen(battle, 1, "Knight", 9000, 15000, hp=100000)
        _play(battle, 0, "IceWizard", 9000, 13000)
        drops = _drops(battle, [knight], 4)
        self.assertEqual([d for _, d in drops], [[84]])
        self.assertLess(knight.status_multiplier(), 1.0)
        self.assertLessEqual(knight.stun_until_ms, battle.time_ms)


class PrincessTest(unittest.TestCase):
    """Real game (CR wiki, level 11): each volley deals 168 area damage, radius 2 tiles."""

    def test_volley_deals_168_in_a_2_tile_splash(self):
        battle = _battle(["Princess"])
        hit = _frozen(battle, 1, "Knight", 9000, 19000, hp=100000)
        near = _frozen(battle, 1, "Knight", 10000, 19500, hp=100000)
        far = _frozen(battle, 1, "Knight", 13000, 19000, hp=100000)
        _new(battle, 0, "Princess", 9000, 11000)
        drops = _drops(battle, [hit, near, far], 120)
        self.assertEqual(drops[0][1], [168, 168, 0])
        # One volley every 3 s.
        self.assertEqual(drops[1][0] - drops[0][0], 3000)


class LightningTest(unittest.TestCase):
    """Real game (CR wiki, level 11): 3 bolts of 1057 on the 3 highest-HP enemies in
    its radius, 0.5 s apart, 265 to a crown tower, each bolt stunning 0.5 s."""

    def _cast(self, victims, ticks=60):
        battle = _battle(["Lightning"])
        units = [_frozen(battle, 1, card, x, y) for card, x, y in victims]
        _play(battle, 0, "Lightning", 9000, 20000)
        return battle, units, _drops(battle, units, ticks)

    def test_three_biggest_targets_0_5_s_apart(self):
        battle, units, drops = self._cast([("Golem", 9000, 20000), ("Knight", 10000, 21000),
                                           ("Giant", 8000, 21000), ("Knight", 9000, 18500)])
        self.assertEqual(len(drops), 3)
        struck = [d.index(1057) for _, d in drops]
        # Golem, then the Giant, then the nearer of the two equal Knights.
        self.assertEqual(struck[:2], [0, 2])
        self.assertIn(struck[2], (1, 3))
        times = [t for t, _ in drops]
        self.assertEqual([b - a for a, b in zip(times, times[1:])], [500, 500])

    def test_a_lone_target_is_struck_once(self):
        _, _, drops = self._cast([("Golem", 9000, 20000)])
        self.assertEqual([d for _, d in drops], [[1057]])

    def test_crown_tower_takes_265(self):
        battle = _battle(["Lightning"])
        tower = [u for u in battle.units if u.side == 1 and u.kind == "princess"
                 and u.entity.x < 9000][0]
        _play(battle, 0, "Lightning", tower.entity.x, tower.entity.y)
        drops = _drops(battle, [tower], 60)
        self.assertEqual([d for _, d in drops], [[265]])

    def test_bolt_stuns_and_resets_the_inferno(self):
        """The bolt's ZapFreeze stuns 0.5 s: an Inferno Tower's ramp starts over."""
        battle = _battle(["Lightning", "Golem"], ["InfernoTower"])
        inferno = _new(battle, 1, "InfernoTower", 9000, 20000, deploy_ms=0)[0]
        golem = _frozen(battle, 0, "Golem", 9000, 16500, hp=10 ** 6)
        beams = []
        last = _hp(golem)
        for _ in range(140):
            battle.step()
            now = _hp(golem)
            if now != last:
                beams.append(last - now)
            last = now
        top = max(beams)
        _play(battle, 0, "Lightning", 9000, 20000)
        stunned = False
        after = []
        for _ in range(80):
            battle.step()
            stunned = stunned or inferno.stun_until_ms > battle.time_ms
            now = _hp(golem)
            if now != last and stunned:
                after.append(last - now)
            last = now
        self.assertTrue(stunned)
        # The ramp reached its top stage before the cast (its value is the
        # shipped row's, owned by the data side).
        self.assertGreater(top, min(beams))
        # The first beam after the stun is the ramp's first stage again.
        self.assertEqual(after[0], min(beams))


if __name__ == "__main__":
    unittest.main()
