# Measured regression pins for two rows whose published columns the engine
# ignored at 602eda3.
#
#   JumpEnabled  MegaKnight (3000 @ 250, False) and SuperHogRider_Terry
#                (30000 @ 100, False) publish a non-zero JumpHeight with
#                JumpEnabled False.  Unit.__init__ used to call
#                with_jump(True, jump_height) whenever the height was non-zero,
#                so both rows jumped.  The gate is now the row's own
#                JumpEnabled column; the height and speed are still loaded.
#                Prince (4000 @ 160, True) still jumps at the river.
#                Source: crforge UnitRecords.load (JumpEnabled -> UnitData)
#                @ 1f4243c4aec474199ba83edc329b651686c350c6.
#
#   BuffWhenNotAttacking
#                Ghost (Royal Ghost) publishes BuffWhenNotAttacking=Invisibility
#                with BuffWhenNotAttackingTime=1800 (card_data_all, generated
#                from src/crsim/data/tables/csv_logic__characters__ghost.toml),
#                HidesWhenNotAttacking absent (false) and
#                AllowAreaDmgWhenInvisible = true (that file, line 3).
#                crforge's Invisibility is a buff, not the HIDDEN tag:
#                CharacterEntity.accepts refuses a character or a building with
#                hit points as a direct asker, lets a projectile, an area effect
#                and no asker through, and lets an area's damage through when
#                the row sets AllowAreaDamageWhenInvisible
#                (core/src/main/java/org/crforge/core/battle/unit/
#                CharacterEntity.java:3123-3154 and BuffComponent.java:75-79
#                @ 1f4243c4aec474199ba83edc329b651686c350c6; held by
#                BattleHoveringTest.anInvisibleGhostAnswersByItsAsker, which
#                asserts the Ghost's area answer true and a row with the column
#                false refuses it).  So a hidden Ghost is untargetable by troops
#                and towers yet still takes a spell's area; it becomes
#                targetable direct on the tick its own hit lands (hitAllowed,
#                CharacterEntity.java:872-882), and the buff returns after the
#                row's 1800 ms runs down while it is not attacking and out of
#                its attack range (notAttackingSection, CharacterEntity.java:
#                826-870; startNotAttacking at :809-824).
#
# Every number below is measured on this tree, at 50 ms ticks.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle
from crsim.card_data_all import CARDS, resolve
from crsim.entity import has_flag

TICK_MS = 50


def _spawn(battle, side, card, x, y):
    battle._spawn(side, card, x, y, deploy_ms=0)
    return [u for u in battle.units if u.card == card and u.side == side][-1]


class JumpEnabledTest(unittest.TestCase):
    """JumpEnabled is its own column; JumpHeight alone does not enable a jump."""

    def test_rows_publish_the_flag_and_the_height_separately(self):
        self.assertEqual((CARDS["Prince"]["jump_height"], CARDS["Prince"]["jump_speed"],
                          CARDS["Prince"]["jump_enabled"]), (4000, 160, True))
        self.assertEqual((CARDS["MegaKnight"]["jump_height"],
                          CARDS["MegaKnight"]["jump_speed"],
                          CARDS["MegaKnight"]["jump_enabled"]), (3000, 250, False))
        self.assertEqual((CARDS["SuperHogRider_Terry"]["jump_height"],
                          CARDS["SuperHogRider_Terry"]["jump_enabled"]), (30000, False))

    def test_mega_knight_keeps_its_height_but_never_enters_jumping(self):
        battle = Battle(decks=(("MegaKnight",) * 8, ("Knight",) * 8))
        unit = _spawn(battle, 0, "MegaKnight", 9000, 14000)
        # The published height and speed are loaded; only the gate is off.
        self.assertEqual((unit.movement_config.jump_enabled,
                          unit.movement_config.jump_height), (False, 3000))
        states = set()
        for _ in range(20):
            battle.step()
            states.add(unit.entity.state)
            self.assertEqual(unit.entity.z, 0)
        self.assertNotIn(S.JUMPING, states)
        self.assertEqual(unit.movement.jump_heights, [])
        self.assertEqual(unit.movement.jump_total_distance, 0)

    def test_super_hog_rider_terry_never_enters_jumping(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        unit = _spawn(battle, 0, "SuperHogRider_Terry", 9000, 14000)
        self.assertEqual((unit.movement_config.jump_enabled,
                          unit.movement_config.jump_height), (False, 30000))
        states = set()
        for _ in range(20):
            battle.step()
            states.add(unit.entity.state)
        self.assertNotIn(S.JUMPING, states)
        self.assertEqual(unit.movement.jump_heights, [])

    def test_prince_still_jumps_at_the_river(self):
        battle = Battle(decks=(("Prince",) * 8, ("Knight",) * 8))
        unit = _spawn(battle, 0, "Prince", 9000, 14000)
        self.assertEqual((unit.movement_config.jump_enabled,
                          unit.movement_config.jump_height), (True, 4000))
        states = set()
        first = None
        for tick in range(1, 61):
            battle.step()
            states.add(unit.entity.state)
            if first is None and unit.entity.state == S.JUMPING:
                first = (tick, unit.entity.y)
        self.assertIn(S.JUMPING, states)
        # Measured on this tree: the arc starts at the river bank (y 15008).
        self.assertIsNotNone(first)
        self.assertGreater(len(unit.movement.jump_heights), 0)
        self.assertGreater(unit.movement.jump_total_distance, 0)


class InvisibilityTest(unittest.TestCase):
    """Ghost carries Invisibility out of combat and loses it on its own hit."""

    def _battle(self):
        battle = Battle(decks=(("Ghost",) * 8, ("Knight",) * 8))
        ghost = _spawn(battle, 0, "Ghost", 9000, 16000)
        knight = _spawn(battle, 1, "Knight", 9000, 17000)
        return battle, ghost, knight

    @staticmethod
    def _direct_targetable(battle, ghost, knight):
        return ghost.view.accepts_attacker(knight.entity, False)

    def _attack_once(self, battle, knight):
        """Step until the Ghost's hit lands; return the tick number."""
        for tick in range(1, 80):
            before = knight.hp.hit_points
            battle.step()
            if before - knight.hp.hit_points > 5:
                return tick
        self.fail("the Ghost never hit the Knight")

    def test_row_publishes_invisibility_and_allows_area_damage(self):
        self.assertEqual(resolve("Royal Ghost"), "Ghost")
        row = CARDS["Ghost"]
        self.assertEqual((row["buff_when_not_attacking"],
                          row["buff_when_not_attacking_time"]), ("Invisibility", 1800))
        # src/crsim/data/tables/csv_logic__characters__ghost.toml:3,13,16.
        self.assertTrue(row.get("allow_area_dmg_when_invisible"))
        self.assertFalse(row.get("hides_when_not_attacking"))
        self.assertEqual(row["area_damage_radius"], 1000)

    def test_ghost_is_untargetable_by_a_unit_while_it_walks(self):
        battle, ghost, knight = self._battle()
        hit_points = ghost.hp.hit_points
        for _ in range(10):
            battle.step()
            self.assertEqual(ghost.invisibility_timer_ms, 0)
            self.assertFalse(self._direct_targetable(battle, ghost, knight))
            # A spell's area is a different asker: the row lets it through.
            self.assertTrue(ghost.view.accepts_attacker(knight.entity, True))
            # Invisibility is a buff, not the HIDDEN or UNTARGETABLE tag.
            self.assertFalse(has_flag(ghost.entity, "HIDDEN"))
            self.assertFalse(has_flag(ghost.entity, "UNTARGETABLE"))
        self.assertEqual(ghost.hp.hit_points, hit_points)

    def test_its_hit_clears_invisibility_and_starts_the_1800_ms_clock(self):
        battle, ghost, knight = self._battle()
        tick = self._attack_once(battle, knight)
        self.assertEqual(tick, 12)
        self.assertTrue(self._direct_targetable(battle, ghost, knight))
        self.assertEqual(ghost.entity.state, S.ATTACKING)
        self.assertEqual(ghost.invisibility_timer_ms, 1800)
        # Targetable from that tick: the Knight's next hit reaches it.
        hit_points = ghost.hp.hit_points
        for _ in range(40):
            battle.step()
            self.assertTrue(self._direct_targetable(battle, ghost, knight))
        self.assertLess(ghost.hp.hit_points, hit_points)

    def test_it_is_invisible_again_1800_ms_after_the_attack_stops(self):
        battle, ghost, knight = self._battle()
        self._attack_once(battle, knight)
        battle.on_death(knight)
        started = None
        for tick in range(1, 80):
            battle.step()
            if started is None:
                if ghost.entity.state != S.ATTACKING:
                    started = tick
                    self.assertTrue(self._direct_targetable(battle, ghost, knight))
                    continue
            after = tick - started
            if after == 35:  # 1750 ms: not yet
                self.assertTrue(self._direct_targetable(battle, ghost, knight))
                self.assertEqual(ghost.invisibility_timer_ms, 50)
            elif after == 36:  # 1800 ms: the buff is back
                self.assertFalse(self._direct_targetable(battle, ghost, knight))
                self.assertEqual(ghost.invisibility_timer_ms, 0)
                return
        self.fail("the Ghost never became invisible again")

    def test_a_spells_area_still_hits_the_invisible_ghost(self):
        battle, ghost, knight = self._battle()
        battle.step()                      # the first visit marks it invisible
        self.assertFalse(self._direct_targetable(battle, ghost, knight))
        hit_points = ghost.hp.hit_points
        battle.pending_spells.append((battle.time_ms, 1, "Fireball",
                                      ghost.entity.x, ghost.entity.y))
        battle.step()
        # The Ghost row sets AllowAreaDmgWhenInvisible, so an area effect (a
        # projectile or a spell) is accepted: measured 688 from a level-11
        # Fireball for the 2500-radius hit.
        self.assertGreater(hit_points - ghost.hp.hit_points, 0)
        self.assertEqual(ghost.invisibility_timer_ms, 0)

    def test_the_same_spell_hits_once_the_ghost_is_visible(self):
        battle, ghost, knight = self._battle()
        self._attack_once(battle, knight)
        self.assertTrue(self._direct_targetable(battle, ghost, knight))
        hit_points = ghost.hp.hit_points
        battle.pending_spells.append((battle.time_ms, 1, "Fireball",
                                      ghost.entity.x, ghost.entity.y))
        battle.step()
        self.assertGreater(hit_points - ghost.hp.hit_points, 0)


if __name__ == "__main__":
    unittest.main()
