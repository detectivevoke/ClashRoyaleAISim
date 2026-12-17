"""An injected tunnelling body (Miner) is surfaced on its observed tile.

Bridge.inject places what the camera saw. A Miner seen on a tile has already
tunnelled there, so it must not start underground: Unit.__init__ puts every
spawn-pathfinding troop in SPAWN_PATHFIND (untargetable, travelling from its
king), and with no explicit destination the injected body never surfaced
(real_ladder: a Miner stuck underground at (1263, 27211) to the match end).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from crsim import bridge as B  # noqa: E402
from crsim import state as S  # noqa: E402
from crsim.entity import has_flag  # noqa: E402


class InjectedMinerTest(unittest.TestCase):
    def _unit(self, bridge, uid):
        return [u for u in bridge.battle.units if u.id == uid][0]

    def test_fresh_injection_deploys_on_its_tile(self):
        bridge = B.Bridge()
        uid = bridge.inject(0, "Miner", 1500, 26500)
        miner = self._unit(bridge, uid)
        self.assertFalse(miner.underground)
        self.assertFalse(has_flag(miner.entity, "UNTARGETABLE"))
        self.assertEqual(miner.entity.state, S.DEPLOYING)
        self.assertEqual((miner.entity.x, miner.entity.y), (1500, 26500))

    def test_injected_miner_surfaces_and_acts(self):
        bridge = B.Bridge()
        uid = bridge.inject(0, "Miner", 1500, 26500)
        miner = self._unit(bridge, uid)
        bridge.step(60)
        self.assertFalse(miner.underground)
        self.assertNotEqual(miner.entity.state, S.SPAWN_PATHFIND)
        self.assertFalse(has_flag(miner.entity, "UNTARGETABLE"))

    def test_fully_deployed_injection_moves_at_once(self):
        bridge = B.Bridge()
        uid = bridge.inject(0, "Miner", 1500, 26500, deploy_ticks=1000)
        miner = self._unit(bridge, uid)
        self.assertFalse(miner.underground)
        self.assertEqual(miner.entity.state, S.MOVING)


if __name__ == "__main__":
    unittest.main()
