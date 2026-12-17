# Audit: the King's 3300 ms wake on every path, and The Log's spared victims.
#
# Engine: Battle default level 11, 50 ms ticks.
#
# Defect A: on_death arms a princess's King at 3300 ms and _tick_unit spends one
# 50 ms decrement per tick. _tick_spells runs before the unit loop, so a
# Zap-killed princess used to wake the King one tick early (3250 ms), while a
# direct hit (in the loop) and a projectile (after the loop) left 3300. crforge
# queues the 3300 ms activating run from the tick that sees the condition and
# first runs it on the next pending pass, so the arming tick never counts
# (TowerEntity.java:64-71 and :201-245).
#
# Measured on this tree (damage tick -> first awake tick, 66 ticks = 3300 ms):
#
#   hit on ...                    before   after
#   ----------------------------  -------  -----
#   Princess by Zap               3250     3300
#   Princess by Fireball          3300     3300
#   Princess by direct melee      3300     3300
#   King by Zap                   3250     3300
#   King by Fireball              3300     3300
#   King by direct melee          3300     3300
#
# The first shot follows the wake by the King's 500 ms load time, so every path
# is 3800 ms from the hit to the first shot (the tower audit's table).
#
# Defect B: The Log's rolling band hit a Knight carrying UNTARGETABLE for the
# full hit. crforge's travelling hit spares an untouchable victim that is not
# tunnelling and lists it as hit (HitQueue.java:1270-1275); a tunnelling one is
# listed but its queued hit is refused at the damage drain
# (WorldEntity.java:1265-1271); a hidden one is refused by the drain and a
# jumping ground victim is passed over before the damage (HitQueue.java:1282-1284).
# The port therefore spares UNTARGETABLE, HIDDEN and JUMPING victims, while an
# ordinary ground Knight still takes the row's 268.
#
# crforge commit read: 1f4243c4aec474199ba83edc329b651686c350c6

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle

LOG = "LogProjectileRolling"
# 268: the shipped Common row at the default level 11 (real game > crforge,
# 2026-12; the 2023 Legendary row gave 290).
LOG_DAMAGE = 268
FREEZE_MS = 200000               # spawns a body that waits and cannot walk
TICK_MS = 50


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _battle_for(card):
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
    side = battle.sides[0]
    index = battle._deck_index(0, card)
    side.elixir = 100000
    side.hand.slots[0] = index
    side.deck[index].cost = battle._cost(card)
    return battle


def _wake_delta(card):
    """Death tick and first awake tick for a princess killed by `card`."""
    battle = _battle_for(card)
    princess = next(u for u in battle.units
                    if u.side == 1 and u.kind == "princess" and u.slot == "left")
    king = battle.find_king(1)
    princess.hp.hit_points = 5       # one cast is enough to fell her
    assert battle.play_card(0, card, princess.entity.x, princess.entity.y)

    death_tick = None
    wake_tick = None
    for _ in range(400):
        battle.step()
        if death_tick is None and princess.dead:
            death_tick = battle.tick
        if death_tick is not None and wake_tick is None:
            if not king.hold_fire:
                wake_tick = battle.tick
        if wake_tick is not None:
            break
    assert death_tick is not None and wake_tick is not None
    return death_tick, wake_tick


def _direct_princess_wake_delta():
    """Death tick and first awake tick for a melee kill of a princess."""
    battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
    princess = next(u for u in battle.units
                    if u.side == 1 and u.kind == "princess" and u.slot == "left")
    king = battle.find_king(1)
    princess.hp.hit_points = 1
    battle._spawn(0, "Knight", princess.entity.x, princess.entity.y + 900, wait_ms=0)

    death_tick = None
    wake_tick = None
    for _ in range(600):
        battle.step()
        if death_tick is None and princess.dead:
            death_tick = battle.tick
        if death_tick is not None and wake_tick is None and not king.hold_fire:
            wake_tick = battle.tick
        if wake_tick is not None:
            break
    assert death_tick is not None and wake_tick is not None
    return death_tick, wake_tick


def _king_probe(mode):
    """Damage -> wake -> first-shot windows for one hit on the enemy King."""
    card = "Fireball" if mode == "projectile" else "Zap"
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    side = battle.sides[0]
    index = battle._deck_index(0, card)
    side.elixir = 100000
    side.hand.slots[0] = index
    side.deck[index].cost = battle._cost(card)
    # A frozen target deep in the King's range keeps him able to fire the tick
    # after his load time.
    battle._spawn(0, "Knight", 9000, 27000, wait_ms=FREEZE_MS)
    target = [u for u in battle.units if u.side == 0 and u.card == "Knight"][-1]
    target.hp.hit_points = 10 ** 9
    king = battle.find_king(1)
    event_hp = king.hp.hit_points
    if mode in ("instant", "projectile"):
        assert battle.play_card(0, card, 9000, 29000)
    else:
        battle._spawn(0, "Knight", 9000, 27400, deploy_ms=0)

    event = wake = shot = None
    for _ in range(400):
        battle.step()
        if event is None and king.hp.hit_points < event_hp:
            event = battle.tick
        if wake is None and not king.hold_fire:
            wake = battle.tick
        if shot is None and any(p.owner is king for p in battle.projectiles):
            shot = battle.tick
        if event is not None and shot is not None:
            break
    assert event is not None and wake is not None and shot is not None
    return ((wake - event) * TICK_MS,
            (shot - wake) * TICK_MS,
            (shot - event) * TICK_MS)


def _log_battle():
    battle = Battle(decks=((LOG,) * 8, (LOG,) * 8))
    side = battle.sides[0]
    index = battle._deck_index(0, LOG)
    side.elixir = 100000
    side.hand.slots[0] = index
    side.deck[index].cost = battle._cost(LOG)
    return battle


def _frozen(battle, card, x, y):
    battle._spawn(1, card, x, y, wait_ms=FREEZE_MS)
    return [u for u in battle.units if u.side == 1 and u.card == card][-1]


def _roll(battle, x, y):
    assert battle.play_card(0, LOG, x, y)
    for _ in range(300):
        battle.step()
        if not battle.projectiles:
            break


def _log_damage(mutate):
    battle = _log_battle()
    knight = _frozen(battle, "Knight", 3500, 17000)
    before_hp = knight.hp.hit_points
    before_pos = (knight.entity.x, knight.entity.y)
    mutate(knight)
    _roll(battle, 3500, 16000)
    return before_hp - knight.hp.hit_points, before_pos, (knight.entity.x, knight.entity.y)


# ---------------------------------------------------------------------------
# Defect A - every path wakes the King exactly 3300 ms after the death tick
# ---------------------------------------------------------------------------

class KingWakeTest(unittest.TestCase):
    """The arming tick is never spent as a decrement, on any path."""

    def test_a_zap_killed_princess_wakes_the_king_3300_ms_later(self):
        death, wake = _wake_delta("Zap")
        self.assertEqual((wake - death) * TICK_MS, 3300)

    def test_a_projectile_killed_princess_wakes_the_king_3300_ms_later(self):
        death, wake = _wake_delta("FireballSpell")
        self.assertEqual((wake - death) * TICK_MS, 3300)

    def test_a_direct_kill_of_a_princess_wakes_the_king_3300_ms_later(self):
        death, wake = _direct_princess_wake_delta()
        self.assertEqual((wake - death) * TICK_MS, 3300)

    def _assert_king_hit(self, mode):
        to_wake, wake_to_shot, to_shot = _king_probe(mode)
        self.assertEqual(to_wake, 3300)
        self.assertEqual(wake_to_shot, 500)      # the King's load time
        self.assertEqual(to_shot, 3800)

    def test_a_direct_hit_on_the_king_wakes_him_3300_ms_later(self):
        self._assert_king_hit("direct")

    def test_a_projectile_on_the_king_wakes_him_3300_ms_later(self):
        self._assert_king_hit("projectile")

    def test_an_instant_spell_on_the_king_wakes_him_3300_ms_later(self):
        self._assert_king_hit("instant")


# ---------------------------------------------------------------------------
# Defect B - The Log spares the same victims crforge spares
# ---------------------------------------------------------------------------

class LogSparesTest(unittest.TestCase):
    """UNTARGETABLE and HIDDEN are spared; an ordinary ground body is not."""

    @staticmethod
    def _untargetable(knight):
        knight.entity.flags |= knight.entity.flag_bits.untargetable

    @staticmethod
    def _hidden(knight):
        knight.entity.flags |= knight.entity.flag_bits.hidden

    @staticmethod
    def _jumping(knight):
        knight.entity.state = S.JUMPING

    def test_an_untargetable_knight_takes_nothing_and_is_not_pushed(self):
        damage, before, after = _log_damage(self._untargetable)
        self.assertEqual(damage, 0)
        self.assertEqual(before, after)

    def test_a_hidden_knight_takes_nothing(self):
        damage, _, _ = _log_damage(self._hidden)
        self.assertEqual(damage, 0)

    def test_a_jumping_knight_takes_nothing_from_a_ground_body(self):
        damage, _, _ = _log_damage(self._jumping)
        self.assertEqual(damage, 0)

    def test_an_ordinary_knight_still_takes_the_rows_full_hit(self):
        damage, before, after = _log_damage(lambda knight: None)
        self.assertEqual(damage, LOG_DAMAGE)
        self.assertNotEqual(before, after)


if __name__ == "__main__":
    unittest.main()
