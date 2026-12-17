# Moving targets against projectiles: what a shot does when the world moves
# under it. Measurements only; every assertion is this tree's behaviour (Battle
# default card level 11, King level 11, 50 ms ticks, 1,000 arena units a tile,
# default seed 0x12345678). The moving target is displaced once on the launch
# tick (a 3,000-unit sidestep) or by 120 units a tick, which is the HogRider's
# own speed column. The stationary witness stands 1,000 units from the aim and
# answers "did the landing point still get its area damage?".
#
# Measured on this tree:
#
#   card          projectile              launch impact target witness landing
#   ------------- ----------------------- ------ ------ ------ ------- -----------------
#   Musketeer     MusketeerProjectile     34     39     217    0       (6000, 20000)
#   Archer        ArcherArrow             30     38     112    0       (6000, 20000)
#   Bomber        BombSkeletonProjectile  24     30     0      212     (9000, 19000)
#   BabyDragon    BabyDragonProjectile    26     34     168    0       (6000, 19000)
#   Wizard        chr_wizardProjectile    30     37     304    0       (6000, 19000)
#   Fireball      FireballSpell           1      27     0      688     (9000, 19000)
#   Rocket        RocketSpell             1      46     0      1484    (9000, 19000)
#   Log           LogProjectileRolling    1      51     0      268     rolls to 10,100
#
# Re-pinned 2026-12 (real game > crforge): Musketeer load 300 ms (shipped
# table; the curated 2023 row had 200) moves its shot two ticks earlier;
# FireballSpell and LogProjectileRolling read the shipped Common rows (688 and
# 268, were 689 and 290).
#
# A 3,000-unit sidestep is inside the direct-hit rows' reach (they home) and
# outside the bomb's fixed aim point. The bomb, Fireball and Rocket land on the
# old aim and still deal their area damage there; the sidestepped target takes
# nothing. The Log's body is a 1,950 x 600 box (radius across, radius_y along),
# so a target 3,000 units across the roll is outside the band while a witness
# 1,000 across it is hit on the first step.
#
# A fast troop crossing a slow projectile's path: RocketSpell (350 a tick) is
# aimed at (9000, 19000); a HogRider (120 a tick) starts at (6200, 19000) and
# crosses the flight line at tick 24. The rocket lands at tick 46, by which time
# the rider is at (11720, 19000): 2,720 units from the aim, beyond 2,000 radius
# + 600 collision radius, so it takes 0. The frozen Knight on the aim point
# still takes 1,484. A homing row re-aims every step; a non-homing row does not,
# which is the whole difference. Static vs sidestepped: the bomb is 24/30 both
# times, the Archer arrow moves from 30/36 to 30/38 because its last two steps
# chase the new point.
#
# Mid-flight death: killing a Musketeer target on its launch tick (34) keeps the
# arrow's normal impact tick (39) and deals no second damage to anyone; a Bomber
# target killed on tick 24 still gets a bomb that lands on tick 30 and deals 212
# to the witness at the aim point. Leaving range: a Bomber shot at 4,400 units is
# launched on tick 24, the target walks out to 5,720 units by tick 34, the bomb
# still deals 212 at the old aim, and the target outruns the Bomber for the next
# 200 ticks so no second bomb is launched.
#
# crforge rule (core/src/main/java/org/crforge/core/battle/projectile/
# ProjectileFlight.java @ 1f4243c4aec474199ba83edc329b651686c350c6):
#   fly() 151-271        each step pins a homing aim, measures the distance left
#                        to the aim, and on remaining <= speed calls arrive()
#                        (the impact) instead of advance().
#   snapToTarget 348-357 a homing row sets its aim to the target's position.
#   advance 400-412      otherwise it moves speed units along the line to the
#                        fixed aim.
#   impact 494-530       a radius >= 1 row takes the area branch at its aim; a
#                        radius 0 row takes the one target it was fired at.
#   areaImpact 612-696   everything in the circle around the aim takes the
#                        damage, with aoe_to_air/aoe_to_ground gating.
# The port's _tick_projectiles (battle.py:1553-1575), _impact (1577-1610) and
# _tick_rolling (1487-1551) implement the same step/arrival rule: the measured
# launch/impact ticks above match "arrive when remaining <= speed" and the
# homing/non-homing split. There is no disagreement in the rule. The damage
# numbers are the tree's, not crforge's battle-table numbers: the port reads the
# curated/client projectile rows for damage and rarity (the row-source divergence
# recorded as BUG 2 in test_projectile_matrix.py), and this file pins those
# measured numbers. crforge's area impact refuses a RadiusY box that deals
# damage (ProjectileFlight.java:558-580); the port models the Log's box itself
# (_tick_rolling), which is why the Log is measured separately here.

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data import PROJECTILES as CURATED_PROJECTILES
from crsim.card_data_all import PROJECTILES as ALL_PROJECTILES
from crsim.card_data_all import SPELLS

LEVEL = 11
FREEZE_MS = 200000            # a dummy that neither walks nor attacks for 200 s
GROUND = (9000, 16000)        # a mid-arena point outside both Kings' range
SEED = 0x12345678
SPAWN_OFFSET = 300            # launch_projectile starts this far along the shot
HOG_SPEED = 120               # HogRider's speed column, units per 50 ms tick
SIDESTEP = (-3000, 0)         # one-time displacement on the launch tick
WITNESS_OFFSET = 1000         # the frozen witness sits this far from the aim

# card, projectile, distance, launch, impact, target damage, witness damage,
# landing point. A target moved 3,000 units on the launch tick.
MOVING_ATTACK_MATRIX = (
    ('Musketeer', 'MusketeerProjectile', 4000, 34, 39, 217, 0, (6000, 20000)),
    ('Archer', 'ArcherArrow', 4000, 30, 38, 112, 0, (6000, 20000)),
    ('Bomber', 'BombSkeletonProjectile', 3000, 24, 30, 0, 212, (9000, 19000)),
    ('BabyDragon', 'BabyDragonProjectile', 3000, 26, 34, 168, 0, (6000, 19000)),
    ('Wizard', 'chr_wizardProjectile', 3000, 30, 37, 304, 0, (6000, 19000)),
)

# card, projectile, aim, launch, impact, target damage, witness damage, landing.
# Fireball is played as its own row, FireballSpell; Rocket resolves to
# RocketSpell through the SPELLS table.
#
# Re-aimed 2026-12-01 (deploy mask): Battle.play_card places through
# deploy_mask, which lands a spell on its tile centre, so the old (9000, 19000)
# aim landed on (9500, 19500).  The aim is now that tile centre; the King's
# shot is ~508 units longer, so the impacts moved 27 -> 28 (Fireball) and
# 46 -> 48 (Rocket, ceil(hypot(500, 16500) / 350)).
MOVING_SPELL_MATRIX = (
    # Witness damage 689 -> 688: the shipped Common FireballSpell row (269).
    ('FireballSpell', 'FireballSpell', (9500, 19500), 1, 28, 0, 688, (9500, 19500)),
    ('Rocket', 'RocketSpell', (9500, 19500), 1, 48, 0, 1484, (9500, 19500)),
)

# The rolling Log: cast at (3500, 16500), target at (3500, 17000) displaced to
# (500, 17000) before the first step, witness at (4500, 17000).  (The cast was
# (3500, 16000), which the deploy mask lands on this tile centre anyway.)
LOG_CAST = (3500, 16500)
LOG_TARGET = (3500, 17000)
LOG_WITNESS = (4500, 17000)
LOG_EXPECTED = {
    'launch': 1,
    'death': 51,
    'target_damage': 0,
    'witness_damage': 268,
    'travelled': 10100,
}


def _new_battle(card, deck_card=None, king_level=LEVEL, card_level=LEVEL):
    deck_card = deck_card or card
    return Battle(decks=((card,) * 8, (deck_card,) * 8),
                  king_levels=(king_level, king_level),
                  card_levels=({card: card_level}, {deck_card: LEVEL}),
                  seed=SEED)


def _arm(battle, side, card):
    index = battle._deck_index(side, card)
    state = battle.sides[side]
    state.elixir = 100000
    state.hand.slots[0] = index
    state.deck[index].cost = battle._cost(card)


def _find(battle, card, side):
    matches = [u for u in battle.units if u.card == card and u.side == side]
    if not matches:
        raise AssertionError('no %r on side %d' % (card, side))
    return matches[-1]


def _frozen(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    return _find(battle, card, side)


def _projectile_name(card):
    row = CURATED_PROJECTILES.get(card) or ALL_PROJECTILES.get(card) or SPELLS.get(card, {})
    return row.get('projectile') or card


def _attack(card, target_card, distance, sidestep=None, drift=None,
            witness_offset=WITNESS_OFFSET, kill_at_launch=False):
    """A real attack whose target moves after the shot is launched.

    sidestep is applied once, on the launch tick. drift is applied every tick
    after the launch tick. kill_at_launch kills the target with a radius-100
    blast that cannot reach the witness.
    """
    battle = _new_battle(card, target_card)
    battle._spawn(0, card, GROUND[0], GROUND[1])
    target = _frozen(battle, 1, target_card, GROUND[0], GROUND[1] + distance)
    witness = _frozen(battle, 1, 'Knight',
                      GROUND[0] + witness_offset, GROUND[1] + distance)
    attacker = _find(battle, card, 0)
    projectile_name = attacker.projectile
    target_hp = target.hp.hit_points
    witness_hp = witness.hp.hit_points

    launch = impact = None
    landing = None
    shot = None
    target_at_impact = None
    for _ in range(400):
        battle.step()
        live = [p for p in battle.projectiles if p.name == projectile_name]
        if launch is None and live:
            launch = battle.tick
            shot = live[0]
            if kill_at_launch:
                battle.deal_area_damage(attacker, target.entity.x, target.entity.y,
                                        100, 100000, 0, battle._new_id())
            if sidestep is not None:
                target.entity.x += sidestep[0]
                target.entity.y += sidestep[1]
        if launch is not None and drift is not None:
            target.entity.x += drift[0]
            target.entity.y += drift[1]
        if launch is not None and not live:
            impact = battle.tick
            landing = (shot.x, shot.y)
            target_at_impact = (target.entity.x, target.entity.y)
            break
    if launch is None or impact is None:
        raise AssertionError('%s never launched or never landed' % (card,))
    return {
        'battle': battle,
        'attacker': attacker,
        'target': target,
        'witness': witness,
        'projectile': projectile_name,
        'launch': launch,
        'impact': impact,
        'landing': landing,
        'target_at_impact': target_at_impact,
        'target_damage': target_hp - target.hp.hit_points,
        'witness_damage': witness_hp - witness.hp.hit_points,
        'shot': shot,
    }


def _spell(card, aim, sidestep=None, witness_offset=WITNESS_OFFSET):
    """A King-fired spell whose target at the aim point sidesteps once."""
    battle = _new_battle(card)
    _arm(battle, 0, card)
    target = _frozen(battle, 1, 'Knight', aim[0], aim[1])
    witness = _frozen(battle, 1, 'Knight', aim[0] + witness_offset, aim[1])
    target_hp = target.hp.hit_points
    witness_hp = witness.hp.hit_points
    projectile_name = _projectile_name(card)
    if not battle.play_card(0, card, aim[0], aim[1]):
        raise AssertionError('play_card refused %r' % (card,))

    launch = impact = None
    landing = None
    shot = None
    target_at_impact = None
    for _ in range(400):
        battle.step()
        live = [p for p in battle.projectiles if p.name == projectile_name]
        if launch is None and live:
            launch = battle.tick
            shot = live[0]
            if sidestep is not None:
                target.entity.x += sidestep[0]
                target.entity.y += sidestep[1]
        if launch is not None and not live:
            impact = battle.tick
            landing = (shot.x, shot.y)
            target_at_impact = (target.entity.x, target.entity.y)
            break
    if launch is None or impact is None:
        raise AssertionError('%r never launched or never landed' % (card,))
    return {
        'battle': battle,
        'target': target,
        'witness': witness,
        'projectile': projectile_name,
        'launch': launch,
        'impact': impact,
        'landing': landing,
        'target_at_impact': target_at_impact,
        'target_damage': target_hp - target.hp.hit_points,
        'witness_damage': witness_hp - witness.hp.hit_points,
        'shot': shot,
    }


class MovingTargetMatrixTest(unittest.TestCase):
    """Every required projectile against a target that leaves the aim point."""

    def test_the_attack_rows_against_a_3000_unit_sidestep(self):
        for (card, projectile, distance, launch, impact, target_damage,
             witness_damage, landing) in MOVING_ATTACK_MATRIX:
            measured = _attack(card, 'Knight', distance, sidestep=SIDESTEP)
            self.assertEqual(measured['projectile'], projectile, card)
            self.assertEqual(measured['launch'], launch, card)
            self.assertEqual(measured['impact'], impact, card)
            self.assertEqual(measured['target_damage'], target_damage, card)
            self.assertEqual(measured['witness_damage'], witness_damage, card)
            self.assertEqual(measured['landing'], landing, card)
            if target_damage:
                self.assertEqual(measured['target_at_impact'], landing, card)
            else:
                self.assertEqual(measured['target_at_impact'],
                                 (GROUND[0] + SIDESTEP[0], GROUND[1] + distance), card)
            if target_damage:
                self.assertTrue(measured['shot'].homing, card)
            else:
                self.assertFalse(measured['shot'].homing, card)

    def test_the_spells_against_a_3000_unit_sidestep(self):
        for (card, projectile, aim, launch, impact, target_damage,
             witness_damage, landing) in MOVING_SPELL_MATRIX:
            measured = _spell(card, aim, sidestep=SIDESTEP)
            self.assertEqual(measured['projectile'], projectile, card)
            self.assertEqual(measured['launch'], launch, card)
            self.assertEqual(measured['impact'], impact, card)
            self.assertEqual(measured['target_damage'], target_damage, card)
            self.assertEqual(measured['witness_damage'], witness_damage, card)
            self.assertEqual(measured['landing'], landing, card)
            self.assertEqual(measured['target_at_impact'],
                             (aim[0] + SIDESTEP[0], aim[1] + SIDESTEP[1]), card)
            self.assertFalse(measured['shot'].homing, card)

    def test_the_rolling_log_misses_what_leaves_its_band_but_spares_nothing_inside(self):
        battle = _new_battle('LogProjectileRolling', 'Knight')
        _arm(battle, 0, 'LogProjectileRolling')
        target = _frozen(battle, 1, 'Knight', *LOG_TARGET)
        witness = _frozen(battle, 1, 'Knight', *LOG_WITNESS)
        target_hp = target.hp.hit_points
        witness_hp = witness.hp.hit_points
        self.assertTrue(battle.play_card(0, 'LogProjectileRolling', *LOG_CAST))
        # The roll takes its first 200-unit step on the cast tick, so the
        # sidestep has to happen before the first step to clear the band.
        target.entity.x -= 3000

        launch = death = None
        shot = None
        for _ in range(200):
            battle.step()
            live = [p for p in battle.projectiles
                    if p.name == 'LogProjectileRolling']
            if launch is None and live:
                launch = battle.tick
                shot = live[0]
            if launch is not None and not live:
                death = battle.tick
                break
        self.assertEqual(launch, LOG_EXPECTED['launch'])
        self.assertEqual(death, LOG_EXPECTED['death'])
        self.assertEqual(target_hp - target.hp.hit_points,
                         LOG_EXPECTED['target_damage'])
        self.assertEqual(witness_hp - witness.hp.hit_points,
                         LOG_EXPECTED['witness_damage'])
        self.assertEqual(shot.travelled, LOG_EXPECTED['travelled'])
        self.assertTrue(shot.dead)
        self.assertEqual(shot.radius, 1950)
        self.assertEqual(shot.radius_y, 600)


class HomingVersusFixedAimTest(unittest.TestCase):
    """The same displacement is a hit for a homing row and a miss for a bomb."""

    def test_a_bomb_keeps_its_aim_and_an_arrow_re_aims(self):
        static_bomb = _attack('Bomber', 'Knight', 3000)
        moved_bomb = _attack('Bomber', 'Knight', 3000, sidestep=SIDESTEP)
        static_arrow = _attack('Archer', 'Knight', 4000)
        moved_arrow = _attack('Archer', 'Knight', 4000, sidestep=SIDESTEP)

        # A non-homing row's launch and impact do not move with the target.
        self.assertEqual((static_bomb['launch'], static_bomb['impact']),
                         (moved_bomb['launch'], moved_bomb['impact']))
        self.assertEqual((moved_bomb['launch'], moved_bomb['impact']), (24, 30))
        self.assertEqual(moved_bomb['target_damage'], 0)
        self.assertEqual(moved_bomb['witness_damage'], 212)
        self.assertEqual(moved_bomb['landing'], (9000, 19000))

        # A homing row re-aims: two extra ticks to cross the 3,000-unit gap.
        self.assertEqual((static_arrow['launch'], static_arrow['impact']), (30, 36))
        self.assertEqual((moved_arrow['launch'], moved_arrow['impact']), (30, 38))
        self.assertEqual(moved_arrow['target_damage'], 112)
        self.assertEqual(moved_arrow['witness_damage'], 0)
        self.assertEqual(moved_arrow['landing'], (6000, 20000))

    def test_the_bomb_still_deals_area_damage_at_its_landing_point(self):
        measured = _attack('Bomber', 'Knight', 3000, sidestep=SIDESTEP)
        self.assertEqual(measured['landing'], (9000, 19000))
        self.assertEqual(measured['target_at_impact'], (6000, 19000))
        self.assertEqual(measured['target_damage'], 0)
        # The witness stands 1,000 units from the landing point, inside the
        # 1,500-radius blast, and takes the bomb's full 212.
        self.assertEqual(measured['witness_damage'], 212)


class FastCrossingTest(unittest.TestCase):
    """A HogRider crosses the line of a slower rocket and gets out in time."""

    def test_a_fast_troop_crossing_a_slow_rockets_path_escapes(self):
        battle = _new_battle('Rocket')
        _arm(battle, 0, 'Rocket')
        # Aimed at the tile centre (9500, 19500) where the deploy mask lands a
        # spell (was (9000, 19000), crosser (6200, 19000)); the crosser keeps
        # its 2800 start gap, and the flight is 48 ticks instead of 46.
        crosser = _frozen(battle, 1, 'HogRider', 6700, 19500)
        witness = _frozen(battle, 1, 'Knight', 9500, 19500)
        crosser_hp = crosser.hp.hit_points
        witness_hp = witness.hp.hit_points
        self.assertTrue(battle.play_card(0, 'Rocket', 9500, 19500))

        launch = impact = None
        shot = None
        crossing_tick = None
        for _ in range(200):
            battle.step()
            live = [p for p in battle.projectiles if p.name == 'RocketSpell']
            if launch is None and live:
                launch = battle.tick
                shot = live[0]
            if launch is not None:
                crosser.entity.x += HOG_SPEED
                if crossing_tick is None and crosser.entity.x >= 9500:
                    crossing_tick = battle.tick
            if launch is not None and not live:
                impact = battle.tick
                break
        self.assertEqual(launch, 1)
        self.assertEqual(impact, 48)
        self.assertEqual(crossing_tick, 24)          # crosses the flight line
        self.assertEqual(crosser.entity.x, 12460)    # 2,960 past the aim
        self.assertEqual(crosser_hp - crosser.hp.hit_points, 0)
        self.assertEqual(witness_hp - witness.hp.hit_points, 1484)
        self.assertEqual((shot.x, shot.y), (9500, 19500))
        self.assertEqual(shot.speed, 350)
        self.assertFalse(shot.homing)
        # The rider's 2,960 is beyond the 2,000 radius + its 600 collision
        # radius, so the slow rocket's fixed aim misses it entirely.
        self.assertGreater(crosser.entity.x - 9500, 2000 + 600)


class MidFlightChangeTest(unittest.TestCase):
    """The target dies or leaves range while the shot is already in the air."""

    def test_a_direct_shot_whose_target_dies_mid_flight_expires_cleanly(self):
        measured = _attack('Musketeer', 'Knight', 4000, kill_at_launch=True,
                           witness_offset=2000)
        self.assertTrue(measured['target'].dead)
        self.assertEqual(measured['target'].hp.hit_points, 0)
        self.assertEqual(measured['launch'], 34)     # load 300 (was 36)
        self.assertEqual(measured['impact'], 37)     # its normal impact tick (was 39)
        self.assertEqual(measured['witness_damage'], 0)

    def test_a_bomb_whose_target_dies_mid_flight_still_lands_its_area(self):
        measured = _attack('Bomber', 'Knight', 3000, kill_at_launch=True)
        self.assertTrue(measured['target'].dead)
        self.assertEqual(measured['target'].hp.hit_points, 0)
        self.assertEqual(measured['launch'], 24)
        self.assertEqual(measured['impact'], 30)
        self.assertEqual(measured['landing'], (9000, 19000))
        self.assertEqual(measured['witness_damage'], 212)

    def test_a_target_that_leaves_range_is_still_hit_by_the_shot_in_flight(self):
        measured = _attack('Bomber', 'Knight', 4400, drift=(0, HOG_SPEED),
                           witness_offset=10000)
        self.assertEqual(measured['launch'], 24)
        self.assertEqual(measured['impact'], 34)
        # By impact the target is 5,720 units away, past the Bomber's 4,500
        # range, but the bomb still lands on the old aim point and deals 212.
        self.assertEqual(measured['target_at_impact'], (9000, 21720))
        self.assertEqual(measured['target_damage'], 212)

        # It keeps outrunning the Bomber, so no second bomb is launched.
        launches = []
        previous = 0
        battle = measured['battle']
        for _ in range(200):
            battle.step()
            measured['target'].entity.y += HOG_SPEED
            live = sum(1 for p in battle.projectiles
                       if p.name == 'BombSkeletonProjectile')
            if live and previous == 0:
                launches.append(battle.tick)
            previous = live
        self.assertEqual(launches, [])


class StepRuleTest(unittest.TestCase):
    """The measured ticks answer crforge's step/arrival rule, not a timer."""

    def test_the_bomb_lands_on_ceil_distance_over_speed(self):
        # 3,000 units, 300 spawn offset, speed 400: one step on the launch tick
        # plus ceil(2,700 / 400) - 1 = 6 further ticks.
        measured = _attack('Bomber', 'Knight', 3000)
        self.assertEqual(measured['launch'], 24)
        self.assertEqual(measured['impact'] - measured['launch'],
                         math.ceil((3000 - SPAWN_OFFSET) / 400) - 1)

    def test_the_rocket_lands_on_ceil_distance_over_speed(self):
        # The King fires from (9000, 3000) at the tile centre (9500, 19500)
        # (the deploy mask lands the old (9000, 19000) aim there): hypot(500,
        # 16500) = 16,508 units at 350 a tick, so 48 arrival ticks after the
        # tick-1 spawn (was 16,000 / 46).
        measured = _spell('Rocket', (9500, 19500))
        self.assertEqual(measured['launch'], 1)
        self.assertEqual(measured['impact'],
                         math.ceil(math.hypot(500, 16500) / 350))


if __name__ == '__main__':
    unittest.main()
