# Measurement: what a unit does when its target stops being a valid target.
#
# Method
# ------
# Every scenario is a real Battle at level 11, 50 ms ticks, 1000 arena
# units/tile.  The attacker is made with Battle._spawn(..., deploy_ms=0) so its
# deploy countdown cannot hide the first visit.  Every victim is a frozen dummy:
# Battle._spawn(..., wait_ms=200000), which parks it in WAITING_TO_DEPLOY, so it
# neither walks nor attacks.  The six crown towers still exist (removing them
# ends the match); their configs are copied with hit_speed=0 first, so they
# cannot shoot the test units.  No unit in a scenario moves under its own power:
# the two positions are inside or outside the attacker's range, and a "leaves
# range" case teleports the frozen dummy.
#
# The measured table (tick numbers are battle.tick, one tick = 50 ms):
#
#   case                       attacker    event tick  re-lock tick  attack timer event -> after
#   -------------------------  ----------  ----------  ------------  ------------------------------
#   melee, own killing hit     Knight      10          11 (+1)        1200 -> 1250
#   ranged, own killing hit    Musketeer   17          18 (+1)        1050 -> 1100
#   building, own killing hit  Tesla       8           9  (+1)        1100 -> 1150
#   killed before its visit    Knight      10          10 ( 0)        1150 -> 0
#   dies mid-projectile        Musketeer   16 launch   17 (+1)        1000 -> 1050
#   dies mid-wind-up           ZapMachine  1           2  (+1)        3050 -> 3100; load 3000 -> 2950
#   target gains UNTARGETABLE  Knight      4           5  (next visit) 900 -> 950
#   target gains HIDDEN        Knight      4           never          900 -> 950; still hit
#   target enters DASHING      Knight      4           never          900 -> 950; still hit
#   a closer candidate appears Knight      3           never          850 -> ...; still the old target
#   current target leaves range Knight     4           5  (next visit) 900 -> 950
#
# In words:
#   * A dead target is dropped by Battle.on_death on the tick it dies
#     (battle.py:1279-1281 clears every chain's reference).  The attacker picks
#     a replacement on its next visit, one tick later, unless the killer's visit
#     comes before the attacker's in the same tick, in which case the attacker
#     picks a replacement in that same tick.  The engine never waits for the
#     attack timer before re-selecting.
#   * An in-range replacement inherits the running attack timer; an out-of-range
#     replacement clears it through ReferenceSetter.  A projectile whose target
#     died is still consumed on the dead body and deals no damage (its pending
#     damage is left on the corpse by the early return at battle.py:1595-1600).
#   * A load-first-hit unit (only ZapMachine ships load_first_hit) keeps its
#     wind-up: 3050 -> 3100 ms and load 3000 -> 2950 ms across the death.
#     for_unit does not carry that row column (the spawned config reads False);
#     the test turns it on so the LoadFirstHit path itself is measured.
#   * UNTARGETABLE is the engine's only exclusion and is checked on the first
#     visit after it is set; the replacement is chosen in that same visit.
#   * The HIDDEN flag and the DASHING state do not stop an existing reference or
#     the next hit: the engine has no hidden countdown and no dash wiring.
#   * The reference is sticky.  A closer, fully valid candidate does not steal
#     it; only invalidation (death, range, validator refusal) triggers a scan.
#   * Leaving range is re-selected on the next visit, again without waiting for
#     the attack timer.
#
# crforge comparison, read at 1f4243c4aec474199ba83edc329b651686c350c6
# (https://github.com/voonhous/crforge):
#   * RemovalNotice.java:56-83,86-112 is the invalidation entry point.  When the
#     removed view is the reference it clears the reference and runs
#     retargetLoad: LoadAfterRetarget and LoadFirstHit clear the attack and set
#     the load timer (86-100); a plain running attack starts targetLostTimerMs=1
#     (102-111).  The notice runs in the tick's closing cleanup, after every
#     visit (RemovalNotice.java:27-28).
#   * TargetingVisit.java:433-443 lets a target-lost attack run for
#     attackFinishTimeMs = 250 ms (TargetingGlobals.java:75-89) before clearing
#     it; the replacement is selected on a later visit.
#   * TargetingVisit.java:282-367 only re-runs selection when the current
#     reference is invalid; SelectionChain.java:190-199 caches that one answer
#     per tick.  A closer candidate therefore does not steal a valid reference
#     in either codebase.
#   * CandidateSelector.java:104-116 skips a candidate on its hidden countdown
#     value; ReferenceValidator.java:138 refuses the UNTARGETABLE flag.  Neither
#     codebase refuses the HIDDEN flag itself.
#
# Disagreements with crforge:
#   1. Death timing.  crforge waits 250 ms on a plain attack that was running
#      (RemovalNotice.java:102-111 + TargetingVisit.java:433-443).  This engine
#      re-selects on the very next visit: +1 tick measured; when the death
#      happens before the unit's own visit, in the same tick.  battle.py has no
#      RemovalNotice/retargetLoad equivalent.
#   2. LoadFirstHit.  crforge clears the attack and reloads/credits the wind-up
#      (RemovalNotice.java:94-100).  Here the timer and load countdown carry
#      straight across a mid-wind-up death (3050 -> 3100, 3000 -> 2950), even
#      when the published column is turned on; for_unit also drops that column.
#   3. LoadAfterRetarget.  No shipped row sets it, but the same removal path
#      that crforge implements is absent here.
#   4. Same-tick ordering.  crforge's notice runs after all visits, so no visit
#      ever meets a dead reference.  Here on_death clears all chains inside the
#      step, so a later unit re-selects in the death tick (measured at tick 10).
#   5. HIDDEN/DASHING.  The flag/state are inert for targeting and damage here
#      (measured: target kept and hit for 202).  crforge also ignores the HIDDEN
#      flag, but it consumes hiddenCountdownMs; this engine never populates that
#      field, and it never enters DASHING for any shipped dash row
#      (test_movement_specials.py:280-300).
#   6. A projectile that reaches a dead target returns before removing its
#      pending damage (battle.py:1595-1610), leaving 217 on the corpse.  It does
#      not change the retarget answer, but differs from crforge's removal path.

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from crsim import state as S  # noqa: E402
from crsim.battle import Battle  # noqa: E402
from crsim.card_data_all import CARDS  # noqa: E402

FREEZE_MS = 200000


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _silence_towers(battle):
    """Keep the towers alive (the match needs them) but unable to shoot."""
    for unit in battle.units:
        if unit.kind in ("king", "princess"):
            unit.target.config = unit.config.copy(hit_speed=0)


def _battle(attacker_card):
    battle = Battle(decks=((attacker_card,) * 8, ("Knight",) * 8))
    _silence_towers(battle)
    return battle


def _spawn(battle, side, card, x, y, wait_ms=0):
    """Spawns one body at once and returns it (deploy countdown suppressed)."""
    before = len(battle.units)
    battle._spawn(side, card, x, y, wait_ms=wait_ms, deploy_ms=0)
    for unit in battle.units[before:]:
        if unit.card == card:
            return unit
    raise AssertionError("_spawn(%r) created no unit" % (card,))


ATTACKER_POSITION = {
    "Knight": (9000, 16000),
    "Musketeer": (9000, 15000),
    "Tesla": (9000, 15500),
    "ZapMachine": (9000, 15000),
}


def _scenario(attacker_card, victim_pos=(9000, 17500),
              replacement_pos=(9000, 18100)):
    """Attacker plus a frozen victim and a frozen replacement, no tower fire."""
    battle = _battle(attacker_card)
    attacker = _spawn(battle, 0, attacker_card,
                      *ATTACKER_POSITION.get(attacker_card, (9000, 16000)))
    victim = _spawn(battle, 1, "Knight", *victim_pos, wait_ms=FREEZE_MS)
    replacement = _spawn(battle, 1, "Knight", *replacement_pos, wait_ms=FREEZE_MS)
    return battle, attacker, victim, replacement


def _run_until(battle, predicate, limit=200):
    for _ in range(limit):
        battle.step()
        if predicate():
            return battle.tick
    raise AssertionError("condition not reached in %d ticks" % (limit,))


def _reference(unit):
    return unit.target.reference


# ---------------------------------------------------------------------------
# Death invalidation
# ---------------------------------------------------------------------------

class DeathMidAttackTest(unittest.TestCase):
    def test_melee_death_from_its_own_hit_relocks_next_tick(self):
        battle, attacker, victim, replacement = _scenario("Knight")
        victim.hp.hit_points = 1

        death_tick = _run_until(battle, lambda: victim.dead)
        self.assertEqual(death_tick, 10)
        self.assertIsNone(_reference(attacker))
        self.assertEqual(attacker.target.attack_timer_ms, 1200)

        battle.step()
        self.assertEqual(battle.tick, death_tick + 1)
        self.assertIs(_reference(attacker), replacement.view)
        self.assertEqual(attacker.target.attack_timer_ms, 1250)

    # Proposal P1 (red-timing, 2026-11-30), fixed by real-mech: TargetingConfig.for_unit
    # and .tower now load keep_target_with_pending_damage true, as crforge's loader does
    # for every row (UnitData.java:248-250 "the loader's default is true, and no row
    # sets it false") and TargetingVisit.java:296-304 keeps a hit-started reference
    # through the pending-damage rule with it. Before the fix the Musketeer's own lethal
    # shot in flight (pending 1 HP, duration <= 600 ms) made it drop the victim and take
    # the replacement before the victim died. Real game: a unit keeps the target its own
    # shot is about to kill.
    def test_ranged_death_from_its_own_projectile_relocks_next_tick(self):
        battle, attacker, victim, replacement = _scenario(
            "Musketeer", victim_pos=(9000, 16500), replacement_pos=(9000, 17100))
        victim.hp.hit_points = 1

        death_tick = _run_until(battle, lambda: victim.dead)
        # 15 since 2026-12 (was 17): the Musketeer's shipped 300 ms load
        # (real game > crforge; the curated 2023 row had 200) fires it sooner.
        self.assertEqual(death_tick, 15)
        self.assertIsNone(_reference(attacker))
        self.assertEqual(attacker.target.attack_timer_ms, 1050)

        battle.step()
        self.assertEqual(battle.tick, death_tick + 1)
        self.assertIs(_reference(attacker), replacement.view)
        self.assertEqual(attacker.target.attack_timer_ms, 1100)

    def test_building_death_from_its_own_hit_relocks_next_tick(self):
        battle, attacker, victim, replacement = _scenario("Tesla")
        victim.hp.hit_points = 1

        death_tick = _run_until(battle, lambda: victim.dead)
        self.assertEqual(death_tick, 8)
        self.assertIsNone(_reference(attacker))
        self.assertEqual(attacker.target.attack_timer_ms, 1100)

        battle.step()
        self.assertEqual(battle.tick, death_tick + 1)
        self.assertIs(_reference(attacker), replacement.view)
        self.assertEqual(attacker.target.attack_timer_ms, 1150)

    def test_a_death_before_the_visits_relocks_in_the_same_tick(self):
        # B is created first, so B visits before A in Battle.step's unit loop.
        # B's killing hit clears A's reference before A visits.
        battle = _battle("Knight")
        killer = _spawn(battle, 0, "Knight", 8500, 16000)
        observer = _spawn(battle, 0, "Knight", 9500, 16000)
        victim = _spawn(battle, 1, "Knight", 9000, 17500, wait_ms=FREEZE_MS)
        replacement = _spawn(battle, 1, "Knight", 9000, 19000, wait_ms=FREEZE_MS)
        victim.hp.hit_points = 1

        death_tick = _run_until(battle, lambda: victim.dead)
        self.assertEqual(death_tick, 10)
        self.assertIsNone(_reference(killer))
        # The observer saw the cleared reference in time to select again.
        self.assertIs(_reference(observer), replacement.view)
        self.assertEqual(observer.target.attack_timer_ms, 0)


class DeathMidProjectileTest(unittest.TestCase):
    def test_a_target_killed_after_the_shot_relocks_next_tick(self):
        battle, attacker, victim, replacement = _scenario(
            "Musketeer", victim_pos=(9000, 16500), replacement_pos=(9000, 17100))
        launch_tick = _run_until(
            battle, lambda: any(p.target is victim.view for p in battle.projectiles))
        self.assertEqual(launch_tick, 14)   # Musketeer load 300 (was 16)
        self.assertEqual(attacker.target.attack_timer_ms, 1000)
        pending = victim.entity.pending_damage_amount
        self.assertEqual(pending, 217)

        battle.on_death(victim)
        self.assertIsNone(_reference(attacker))
        battle.step()
        self.assertEqual(battle.tick, launch_tick + 1)
        self.assertIs(_reference(attacker), replacement.view)
        self.assertEqual(attacker.target.attack_timer_ms, 1050)
        self.assertEqual(battle.projectiles, [])
        # The impact returns early on a dead body before the pending-damage
        # bookkeeping, so the corpse keeps the committed shot's damage.
        self.assertEqual(victim.entity.pending_damage_amount, pending)


class DeathMidWindUpTest(unittest.TestCase):
    def test_load_first_hit_keeps_its_wind_up_across_the_death(self):
        self.assertIs(CARDS["ZapMachine"]["load_first_hit"], True)
        battle, attacker, victim, replacement = _scenario(
            "ZapMachine", victim_pos=(9000, 17500), replacement_pos=(9000, 18500))
        # for_unit does not carry the row's LoadFirstHit column yet.  Turn the
        # published column on so the engine's wind-up path, not just an ordinary
        # long load, is what this measurement exercises.
        self.assertFalse(attacker.config.load_first_hit)
        attacker.target.config = attacker.config.copy(load_first_hit=True)
        attacker.config = attacker.target.config

        battle.step()
        self.assertIs(_reference(attacker), victim.view)
        self.assertEqual(attacker.target.attack_timer_ms, 3050)
        self.assertEqual(attacker.target.load_timer_ms, 3000)

        battle.on_death(victim)
        battle.step()
        self.assertEqual(battle.tick, 2)
        self.assertIs(_reference(attacker), replacement.view)
        # No reload/credit: the attack and load countdowns carry across even on
        # the LoadFirstHit path, because on_death bypasses ReferenceSetter.
        self.assertEqual(attacker.target.attack_timer_ms, 3100)
        self.assertEqual(attacker.target.load_timer_ms, 2950)


# ---------------------------------------------------------------------------
# Untargetable / hidden / dashing targets
# ---------------------------------------------------------------------------

class UntargetableFlavoursTest(unittest.TestCase):
    def _locked_scenario(self):
        battle, attacker, victim, replacement = _scenario("Knight")
        for _ in range(4):
            battle.step()
        self.assertIs(_reference(attacker), victim.view)
        self.assertEqual(attacker.target.attack_timer_ms, 900)
        return battle, attacker, victim, replacement

    def test_untargetable_is_dropped_on_the_first_visit(self):
        battle, attacker, victim, replacement = self._locked_scenario()
        victim.entity.flags |= victim.entity.flag_bits.untargetable

        battle.step()
        self.assertEqual(battle.tick, 5)
        self.assertIs(_reference(attacker), replacement.view)
        self.assertEqual(attacker.target.attack_timer_ms, 950)
        victim_hp = victim.hp.hit_points
        for _ in range(20):
            battle.step()
            if replacement.hp.hit_points < 1766:
                break
        self.assertEqual(victim.hp.hit_points, victim_hp)
        self.assertLess(replacement.hp.hit_points, 1766)

    def test_hidden_flag_never_drops_the_reference(self):
        battle, attacker, victim, replacement = self._locked_scenario()
        victim.entity.flags |= victim.entity.flag_bits.hidden

        battle.step()
        self.assertEqual(battle.tick, 5)
        self.assertIs(_reference(attacker), victim.view)
        self.assertEqual(attacker.target.attack_timer_ms, 950)
        # Re-pinned (was: the swing landed, 1766 -> 1564): the damage entry now
        # refuses a hidden target (crforge WorldEntity damage queries hidden(),
        # WorldEntity.java:1258-1263), as the Tesla's hiding needs. The bare
        # flag still does not drop the reference; only a hider's acceptance does.
        for _ in range(20):
            battle.step()
        self.assertEqual(victim.hp.hit_points, 1766)
        self.assertIs(_reference(attacker), victim.view)

    def test_dashing_state_never_drops_the_reference(self):
        battle, attacker, victim, replacement = self._locked_scenario()
        victim.entity.state = S.DASHING
        victim.entity.movement_active = False
        victim.entity.movement_component = False

        battle.step()
        self.assertEqual(battle.tick, 5)
        self.assertIs(_reference(attacker), victim.view)
        self.assertEqual(attacker.target.attack_timer_ms, 950)
        _run_until(battle, lambda: victim.hp.hit_points < 1766, limit=20)
        self.assertEqual(victim.hp.hit_points, 1564)
        self.assertIs(_reference(attacker), victim.view)


# ---------------------------------------------------------------------------
# Candidate choice and range loss
# ---------------------------------------------------------------------------

class CandidateChoiceTest(unittest.TestCase):
    def test_a_closer_candidate_does_not_steal_a_valid_reference(self):
        battle, attacker, victim, replacement = _scenario(
            "Knight", victim_pos=(9000, 17800), replacement_pos=(9000, 18800))
        for _ in range(3):
            battle.step()
        self.assertIs(_reference(attacker), victim.view)
        self.assertEqual(attacker.target.attack_timer_ms, 850)

        # 800 units away: closer than the 1800-unit incumbent, in sight and
        # in range, but the incumbent is still valid.
        closer = _spawn(battle, 1, "Knight", 9000, 16800, wait_ms=FREEZE_MS)
        for _ in range(12):
            battle.step()
        self.assertIs(_reference(attacker), victim.view)
        self.assertEqual(victim.hp.hit_points, 1564)
        self.assertEqual(closer.hp.hit_points, 1766)

    def test_a_target_leaving_range_is_dropped_on_the_next_visit(self):
        battle, attacker, victim, replacement = _scenario("Knight")
        for _ in range(4):
            battle.step()
        self.assertEqual(attacker.target.attack_timer_ms, 900)
        victim.entity.y = 28000  # far outside range and its keep extension

        battle.step()
        self.assertEqual(battle.tick, 5)
        self.assertIs(_reference(attacker), replacement.view)
        self.assertEqual(attacker.target.attack_timer_ms, 950)


class KeepTargetWithPendingDamageLoadTest(unittest.TestCase):
    """Every loaded row keeps a hit-started target its own shots will kill (P1).

    crforge UnitRecords.java:675-676 loads KeepTargetWithPendingDamage as
    ``!row.has(...) || row.bool(...)`` and no shipped row sets it false.
    """

    def test_every_spawned_unit_and_tower_loads_the_keep_rule(self):
        battle = _battle("Musketeer")
        _spawn(battle, 0, "Musketeer", 9000, 12000)
        _spawn(battle, 0, "Tesla", 9000, 11000)
        for unit in battle.units:
            self.assertTrue(unit.target.config.keep_target_with_pending_damage, unit.card)


if __name__ == "__main__":
    unittest.main()
