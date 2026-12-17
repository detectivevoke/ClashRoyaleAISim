"""Attacks that used to land nothing: Princess, Firecracker, Berserker, Super Archers.

Each card is played on its own half against a stunned enemy Knight 4.5 tiles
ahead (towers silenced); the Knight's hit-point drops are the measurement.

* Princess: each hit's first shot is the row's CustomFirstProjectile
  PrincessProjectile (168 at level 11, radius 2000), not PrincessProjectileDeco
  (crforge ProjectileLauncher.launch; real: clashroyale.fandom.com/wiki/Princess).
* Firecracker: FirecrackerProjectile has no damage of its own; its impact spawns
  five FirecrackerExplosion sparks (64 each at level 11) fanned from the aim point,
  each widened by ProjectileStartExtraRadius 650 on its first pass
  (BattleWorld.impactProjectile / registrationPass), so a Knight on the aim point
  takes all five.
* Berserker: its Damage lives in AttackSequenceList ([40, 40, 40]); 102 a hit
  at level 11.
* Super Archers: SuperArcherChargeArrow (Damage 0) carries SuperArcherChargePull,
  whose SuperArcherTornado buff burns on a 500 ms frequency.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle  # noqa: E402

X, Y_PLAY, Y_TARGET = 3500, 10500, 15000


def _drops(card, ticks=200):
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
    for unit in battle.units:
        if unit.kind in ("king", "princess"):
            unit.hold_fire = True
            unit.activation_delay_ms = -1
            unit.target.targeting_component_active = False
    battle.sides[0].elixir = 100000
    battle._spawn(1, "Knight", X, Y_TARGET)
    knight = [u for u in battle.units if u.card == "Knight"][0]
    knight.stun_until_ms = 10 ** 9
    assert battle.play_card(0, card, X, Y_PLAY)
    drops = []
    last = knight.hp.hit_points
    for _ in range(ticks):
        battle.step(continue_after_end=True)
        now = knight.hp.hit_points
        if now < last:
            drops.append(last - now)
        last = now
    return drops, battle


class AttackLandingTest(unittest.TestCase):

    def test_princess_hits_for_168(self):
        drops, _ = _drops("Princess")
        self.assertTrue(drops)
        self.assertEqual(set(drops), {168})

    def test_firecracker_five_sparks_of_64(self):
        drops, _ = _drops("Firecracker", 80)
        self.assertTrue(drops)
        # All five sparks start on the Knight and hit it on the impact tick.
        self.assertEqual(drops[0], 5 * 64)

    def test_berserker_hits_for_102(self):
        drops, _ = _drops("Berserker")
        self.assertTrue(drops)
        self.assertEqual(set(drops), {102})

    def test_super_archers_arrow_carries_a_damaging_pull(self):
        drops, battle = _drops("Super Archers", 60)
        self.assertTrue(drops)
        self.assertGreater(sum(drops), 0)


if __name__ == "__main__":
    unittest.main()
