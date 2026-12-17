# Audit: The Log's knockback and its hit shape, measured against crforge.
#
# Engine: the Log row / _spawn / _tick_rolling fixes (SPELLS["Log"] ->
# LogProjectileRolling, the cast point as the roll's start, the crown share only
# for Crown Towers, the 0-HP skip, the surface-to-surface corridor and the
# mass-independent pushback). Battle default level 11, 50 ms ticks, 1,000 game
# units per arena tile.
#
# The Log carries the LogProjectileRolling row, so at the default card level 11
# it deals 268 to a troop and 35 (its 13% crown share, -87) to a Crown Tower.
# Re-pinned 2026-12 (real game > crforge): the curated row was the 2023
# Legendary 240 / -80 (290 / 58); it now reads the shipped Common 105 / -87
# (Supercell June 2026: 268 / 35).
#
# Measured on this tree:
#
#   claim                            current engine            crforge
#   -------------------------------  ------------------------  -----------------
#   Knight takes the row's pushback  (0, +700): 700 units,     the row's
#                                    0.700 tiles, one tick     Pushback, capped
#                                                              only by 40,000
#   pushback scales with mass        no: Giant (18) 700,      the mass is not
#                                    Golem (20) 700,           read; 700 for
#                                    Knight (6) 700            every character
#   Princess (3500,25500), cast      hit at |dx| <= 2,950     box half-width
#     from (3500+off,16000):         (1,950 + her radius)     1,950 + the
#                                                              victim's radius
#   Knight (r 500), same cast        |dx| <= 2,450            1,950 + 500
#   corridor across the lane         3,900 wide (1,950 half)  3,900 wide (1,950)
#   corridor along the roll          1,200 thick (600 half)   1,200 thick (600)
#   a Knight 2,000 across the lane   hit (1,950 + 500)        hit
#   a Knight 1,500 behind the cast   missed (600 + 500)       missed
#
# crforge is authoritative here:
#   * a projectile flying to a point runs cellPass after every step over a box
#     with radius = ProjectileRadius (across) and halfHeight =
#     ProjectileRadiusY (along) - ProjectileFlight.java:261-265,
#     BattleWorld.java:2222-2238;
#   * boxOverlap adds the entity's own collision radius on both axes and tests
#     the entity as a square - ShapeTests.java:117-134;
#   * a travelling hit pushes each victim the row's Pushback away from the pass
#     centre - HitQueue.java:1320-1322, CharacterEntity.java:2631-2648 - and
#     PushbackRequest moves it exactly that far, capped at 40,000, with no mass
#     term - PushbackRequest.java:117-165, crforge's docs/battle-core-assumptions.md:809.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data import PROJECTILES

LOG = "LogProjectileRolling"
ROW = PROJECTILES[LOG]
PRINCESS = (3500, 25500)          # enemy (side 1) left Princess Tower
BRIDGE = (3500, 16000)            # a cast point on the bridge line
TILE = 1000                       # game units per arena tile
FREEZE_MS = 200000


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _battle_for(card=LOG):
    """A battle whose side 0 can play `card`, with a real MatchCard cost."""
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    side = battle.sides[0]
    index = battle._deck_index(0, card)
    side.elixir = 100000
    side.hand.slots[0] = index
    side.deck[index].cost = battle._cost(card)
    return battle


def _frozen(battle, card, x, y):
    """Spawns a side-1 unit that cannot walk, so its displacement is the push."""
    battle._spawn(1, card, x, y, wait_ms=FREEZE_MS)
    return [u for u in battle.units if u.side == 1 and u.card == card][-1]


def _roll(battle, x, y):
    """Casts the Log at (x, y) and steps until the roll has finished."""
    accepted = battle.play_card(0, LOG, x, y)
    for _ in range(300):
        battle.step()
        if not battle.projectiles:
            break
    return accepted


def _princess(battle):
    return next(u for u in battle.units
                if u.side == 1 and u.kind == "princess" and u.slot == "left")


# The offset probes cast on the tile centre CAST and move the victim by -offset
# instead of casting `offset` off the victim: Battle.play_card places through
# deploy_mask, which lands a spell on the tile centre of its point, so an
# off-tile cast would be snapped.  The victim keeps the same position relative
# to the roll (dx = -offset).
# The Log deploys on its caster's own half only (deploy_mask.SPELL_OWN_SIDE;
# Clash Royale Wiki, The Log: "It can only be deployed on the player's own
# side"), so the casts are on side 0's river bank, row 14 (was (3500, 16500),
# on the river, which the mask now moves here): the 10.1-tile roll still
# reaches the Knights at y 17000 and the Princess (ends at y 24600, 600 + her
# 1000 short of her centre at 25500).
OWN_BANK = (3500, 14500)
CAST = OWN_BANK


def _princess_loss(offset):
    """HP the left Princess loses to a Log cast `offset` units off her centre."""
    battle = _battle_for()
    tower = _princess(battle)
    tower.entity.x = CAST[0] - offset
    before = tower.hp.hit_points
    _roll(battle, *CAST)
    return before - tower.hp.hit_points


def _knight_loss(offset):
    """HP a frozen Knight in the lane loses to a Log cast `offset` across."""
    battle = _battle_for()
    knight = _frozen(battle, "Knight", CAST[0] - offset, 17000)
    before = knight.hp.hit_points
    _roll(battle, *CAST)
    return before - knight.hp.hit_points


# ---------------------------------------------------------------------------
# Claim 1 - knockback
# ---------------------------------------------------------------------------

class KnockbackTest(unittest.TestCase):
    """The row's 700 pushback reaches a victim, along the roll."""

    def test_the_row_publishes_700(self):
        self.assertEqual(ROW["pushback"], 700)
        # The game row: Pushback = 700, PushbackAll = true
        # (data/tables/csv_logic__characters__logprojectile.toml:36-37).
        self.assertEqual(ROW["radius"], 1950)
        self.assertEqual(ROW["radius_y"], 600)

    def test_the_log_starts_at_the_cast_point_and_rolls_up_the_lane(self):
        # Premise for "the roll direction": side 0 rolls toward +y, from the
        # cast point, for the row's 10100 units.
        battle = _battle_for()
        battle._spawn(0, LOG, *BRIDGE)
        projectile = battle.projectiles[-1]
        self.assertTrue(projectile.rolling)
        self.assertEqual((projectile.x, projectile.y), BRIDGE)
        self.assertEqual(projectile.target_x, BRIDGE[0])
        self.assertEqual(projectile.target_y, BRIDGE[1] + ROW["range"])
        for _ in range(300):
            if projectile.dead:
                break
            battle.step()
        self.assertTrue(projectile.dead)
        self.assertEqual(projectile.travelled, 10100)

    def test_the_knight_is_pushed_700_units_up_the_lane(self):
        battle = _battle_for()
        knight = _frozen(battle, "Knight", 3500, 17000)
        self.assertEqual(knight.entity.mass, 6)
        before = knight.hp.hit_points
        self.assertTrue(_roll(battle, *OWN_BANK))
        # A pass damages once and pushes once; the push is the whole 700. The
        # LogProjectileRolling row is the shipped Common 105, so at the default
        # level 11 it deals 268 (the 2023 Legendary row gave 290).
        self.assertEqual(before - knight.hp.hit_points, 268)
        self.assertEqual((knight.entity.x, knight.entity.y), (3500, 17700))
        self.assertEqual(knight.entity.y - 17000, 700)
        self.assertEqual(knight.entity.x - 3500, 0)      # with the roll, not across
        self.assertAlmostEqual(700 / TILE, 0.700, places=3)

    def test_the_push_lands_on_the_tick_of_the_hit(self):
        # Not held in a movement component for later ticks: one step after the
        # cast the deploying Knight (its own step is 0) is already 700 away.
        # The Log deploys on its caster's own half only (deploy_mask.SPELL_OWN_SIDE;
        # Clash Royale Wiki, The Log), so it is cast on the river bank
        # (3500, 14500) with the Knight on the bridge 500 ahead, the same
        # 500 as the old (3500, 16000) cast (landing (3500, 16500)) and the
        # Knight at 17000.
        battle = _battle_for()
        battle._spawn(1, "Knight", 3500, 15000, wait_ms=0)
        knight = [u for u in battle.units if u.side == 1 and u.card == "Knight"][-1]
        before = (knight.entity.x, knight.entity.y)
        self.assertTrue(battle.play_card(0, LOG, 3500, 14500))
        self.assertEqual(tuple(battle.pending_spawns[-1][3:5]), (3500, 14500))
        battle.step()
        self.assertEqual((knight.entity.x, knight.entity.y), (before[0], before[1] + 700))


# ---------------------------------------------------------------------------
# Claim 1b - the pushback does not depend on mass
# ---------------------------------------------------------------------------

class MassIndependentKnockbackTest(unittest.TestCase):
    """crforge's pushback: the row's distance for every mass."""

    def test_a_giant_takes_the_rows_700(self):
        battle = _battle_for()
        giant = _frozen(battle, "Giant", 3500, 17000)
        self.assertEqual(giant.entity.mass, 18)
        self.assertTrue(_roll(battle, *OWN_BANK))
        self.assertEqual(giant.entity.y - 17000, ROW["pushback"])

    def test_a_golem_takes_the_rows_700(self):
        battle = _battle_for()
        golem = _frozen(battle, "Golem", 3500, 17000)
        self.assertEqual(golem.entity.mass, 20)
        self.assertTrue(_roll(battle, *OWN_BANK))
        self.assertEqual(golem.entity.y - 17000, ROW["pushback"])

    def test_a_knight_still_takes_the_rows_700(self):
        battle = _battle_for()
        knight = _frozen(battle, "Knight", 3500, 17000)
        self.assertTrue(_roll(battle, *OWN_BANK))
        self.assertEqual(knight.entity.y - 17000, ROW["pushback"])


# ---------------------------------------------------------------------------
# Claim 2 - hit test: the surface-to-surface box
# ---------------------------------------------------------------------------

class HitShapeTest(unittest.TestCase):
    """crforge's boxOverlap: half extents plus the victim's collision radius."""

    def test_princess_offsets_are_surface_to_surface(self):
        # 1950 across + her 1000 radius: every listed offset is inside 2950.
        measured = {off: _princess_loss(off) for off in (0, 600, 601, 1000, 1600)}
        self.assertEqual(measured, {0: 35, 600: 35, 601: 35, 1000: 35, 1600: 35})
        self.assertEqual(_princess_loss(2949), 35)
        self.assertEqual(_princess_loss(2951), 0)

    def test_knight_offsets_are_surface_to_surface(self):
        # 1950 across + his 500 radius: every listed offset is inside 2450.
        measured = {off: _knight_loss(off) for off in (0, 600, 601, 1000, 1600)}
        self.assertEqual(measured, {0: 268, 600: 268, 601: 268, 1000: 268, 1600: 268})
        self.assertEqual(_knight_loss(2449), 268)
        self.assertEqual(_knight_loss(2451), 0)

    def test_the_corridor_is_3900_across_and_1200_along(self):
        # Cast on the caster's own half (was (3500, 20000), landing (3500,
        # 20500), deep in the enemy half: the Log deploys like a troop,
        # deploy_mask.SPELL_OWN_SIDE).  The scene moves back 6000 along the
        # lane with the same offsets: the across Knight 2000 to the side (and
        # ahead, on land past the river), the behind Knight 1500 behind the
        # cast.  The behind Knight now stands in side 0's left princess's
        # reach, so the caster's towers are silenced; only the Log may hurt.
        battle = _battle_for()
        for tower in battle.units:
            if tower.side == 0 and tower.kind in ("king", "princess"):
                tower.hold_fire = True
                tower.activation_delay_ms = 10 ** 9
                tower.target.targeting_component_active = False
        across = _frozen(battle, "Knight", 5500, 18500)   # 2000 across
        behind = _frozen(battle, "Knight", 3500, 13000)   # 1500 behind the cast
        self.assertTrue(_roll(battle, 3500, 14500))
        self.assertEqual(battle.plays[-1][3:5], (3500, 14500))
        self.assertEqual(across.hp.hit_points, 1766 - 268)         # 1950 + 500
        self.assertEqual(behind.hp.hit_points, 1766)               # 600 + 500 < 1500


if __name__ == "__main__":
    unittest.main()
