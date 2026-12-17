"""Zero-cost hooks: a battle without special content never calls into the
special-content modules while it steps.

Hooks for champions/heroes (abilities, champion_abilities, hero_abilities*),
evolutions, tower troops, riders, card effects and special attacks are added
to ``Battle.step`` by many hands, each claiming "zero cost when the content is
absent". This test checks the claim mechanically: a profiler hook counts every
Python-level call whose code lives in one of those modules while a plain
battle (Princess towers, no champion, hero, rider or evolution in either deck)
is stepped with random plays, through ``Battle.step``, ``Bridge.step`` +
``Bridge.observation`` and ``CrsimEnv.step``. The count must be zero: guard the
hook in battle.py with an inline attribute test (a slot/flag read, as
``Battle.step`` does for ``tower_troop_runs`` and the ability system) instead
of calling a function that returns at once. Per-deploy work (an ``lru_cache``
hit is a C call, not counted) is fine; per-tick or per-hit calls are not.

The positive controls prove the probe sees calls when the content is present.
See the development notes ("Zero-cost hooks") and tools/perf_guard.py.
"""

import collections
import os
import random
import sys
import unittest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_TESTS))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from crsim.battle import Battle  # noqa: E402
from crsim.bridge import Bridge  # noqa: E402
from crsim.card_data_all import SPELLS as ALL_SPELLS  # noqa: E402

# Path fragments of the special-content modules (future modules named
# card_effects*/special_attacks* are covered as soon as they exist).
WATCHED = ("abilities.py", "champion_abilities.py", "hero_abilities", "evolutions",
           "crsim/evolution.py",
           "tower_troops.py", "riders.py", "card_effects", "special_attacks")

HOG = ("HogRider", "Knight", "Musketeer", "IceSpirits", "Skeleton", "Cannon",
       "FireballSpell", "LogProjectileRolling")
BUSY = ("Graveyard", "SkeletonArmy", "Witch", "Tombstone", "LavaHound", "Poison",
        "Valkyrie", "BabyDragon")
BEATDOWN = ("Giant", "Witch", "BabyDragon", "MiniPekka", "Musketeer", "Valkyrie",
            "Knight", "Tombstone")
SPELL_LIKE = set(ALL_SPELLS) | {"FireballSpell", "LogProjectileRolling"}
TICKS = 900


def _watched(filename):
    filename = filename.replace("\\", "/")
    return any(part in filename for part in WATCHED)


class CallCounter:
    """``sys.setprofile`` hook counting Python calls into the watched modules."""

    def __init__(self):
        self.calls = collections.Counter()

    def _hook(self, frame, event, _arg):
        if event == "call" and _watched(frame.f_code.co_filename):
            code = frame.f_code
            self.calls["%s:%s" % (os.path.basename(code.co_filename), code.co_name)] += 1

    def __enter__(self):
        sys.setprofile(self._hook)
        return self

    def __exit__(self, *exc):
        sys.setprofile(None)
        return False


def _play(battle, side, driver):
    """bench_engine's random driver: a playable card at a random legal point."""
    playable = [battle.sides[side].deck[slot].name
                for slot in battle.sides[side].hand.slots if slot >= 0]
    playable = [card for card in playable if battle.can_play(side, card)]
    driver.shuffle(playable)
    for card in playable[:3]:
        for _ in range(24):
            row = driver.randrange(2, 30) if side == 0 else driver.randrange(34, 62)
            x, y = driver.randrange(0, 36) * 500 + 250, row * 500 + 250
            if card in SPELL_LIKE:
                if battle.play_card(side, card, x, 32000 - y):
                    return
                break
            if battle.can_place_troop(side, x, y):
                if battle.play_card(side, card, x, y):
                    return
                break


def _drive_battle(decks, seed, counter, ticks=TICKS, **kwargs):
    battle = Battle(decks=decks, seed=seed, **kwargs)
    driver = random.Random(seed)
    for tick in range(ticks):
        if battle.game_over:
            break
        if tick % 8 == 0:
            for side in (0, 1):
                _play(battle, side, driver)
        if counter is None:
            battle.step()
        else:
            with counter:
                battle.step()
    return battle


class ZeroCostHooksTest(unittest.TestCase):
    PLAIN = ((HOG, BUSY, 3), (BEATDOWN, BUSY, 4))

    @classmethod
    def setUpClass(cls):
        # Warm the per-row caches: an lru_cache miss is a Python call (once per
        # row per process, i.e. per deploy, not per tick); a hit is not.
        # rider_projectiles() looks up riders.rider_spec for every card row.
        from crsim import riders
        riders.rider_projectiles()
        for deck0, deck1, seed in cls.PLAIN:
            _drive_battle((deck0, deck1), seed, None)

    def assertNoCalls(self, counter, what):
        self.assertEqual(dict(counter.calls), {},
                         "%s called into special-content modules while no such content is "
                         "in play (guard the hook in battle.py with an inline check; "
                         "the development notes, Zero-cost hooks)" % what)

    def test_battle_step_plain(self):
        for deck0, deck1, seed in self.PLAIN:
            counter = CallCounter()
            battle = _drive_battle((deck0, deck1), seed, counter)
            self.assertGreater(battle.tick, 500)
            self.assertNoCalls(counter, "Battle.step (%s vs %s)" % (deck0[0], deck1[0]))

    def test_cannoneer_tower_step(self):
        # A Cannoneer tower has no per-step run (TowerTroopRuns.for_battle is None).
        from crsim import tower_troops as TT
        counter = CallCounter()
        _drive_battle((HOG, BEATDOWN), 5, counter, ticks=400,
                      tower_troops=(TT.CANNONEER, TT.CANNONEER))
        self.assertNoCalls(counter, "Battle.step with Cannoneer towers")

    def test_bridge_step_and_observation(self):
        bridge = Bridge(decks=(HOG, BEATDOWN), seed=11)
        driver = random.Random(11)
        counter = CallCounter()
        for tick in range(600):
            if tick % 8 == 0:
                for side in (0, 1):
                    _play(bridge.battle, side, driver)
            with counter:
                bridge.step()
                bridge.observation()
        self.assertNoCalls(counter, "Bridge.step/observation")

    def test_env_step(self):
        try:
            import numpy as np
            from crsim.env import CrsimEnv
        except ImportError:  # pragma: no cover - numpy is a training dependency
            self.skipTest("numpy not installed")
        env = CrsimEnv(decks=(HOG, BEATDOWN), opponent="random", frame_skip=5)
        env.reset(seed=5)
        rng = np.random.default_rng(5)
        counter = CallCounter()
        for _ in range(120):
            legal = np.flatnonzero(env.action_masks())
            action = int(legal[rng.integers(len(legal))]) if rng.random() < 0.3 else 0
            with counter:
                _obs, _r, terminated, truncated, _info = env.step(action)
            if terminated or truncated:
                break
        self.assertNoCalls(counter, "CrsimEnv.step")


class ProbeControlTest(unittest.TestCase):
    """The probe does see the hooks once the content is in play."""

    def test_champion_is_seen(self):
        counter = CallCounter()
        battle = Battle(decks=(("GoldenKnight",) * 8, HOG), seed=1)
        self.assertTrue(battle.play_card(0, "GoldenKnight", 9250, 8250))
        with counter:
            for _ in range(60):
                battle.step()
        self.assertTrue(any(k.startswith("abilities.py:") for k in counter.calls),
                        dict(counter.calls))

    def test_duchess_tower_is_seen(self):
        from crsim import tower_troops as TT
        counter = CallCounter()
        battle = Battle(decks=(HOG, HOG), seed=1,
                        tower_troops=(TT.DAGGER_DUCHESS, TT.PRINCESS))
        with counter:
            battle.step()
        self.assertIn("tower_troops.py:update", counter.calls)

    def test_monk_reduction_still_applies(self):
        # The damage entry skips abilities.modify_damage only for units with no
        # modifier: a unit carrying one still has its damage reduced.
        battle = Battle(decks=(HOG, HOG), seed=1)
        self.assertTrue(battle.play_card(0, "Knight", 9250, 8250))
        for _ in range(30):
            battle.step()
        knight = next(u for u in battle.units if u.card == "Knight")
        from crsim.battle import UnitDamageQueries
        probe = UnitDamageQueries.__new__(UnitDamageQueries)
        probe.target_unit = knight
        self.assertEqual(probe.modify_damage(100), 100)
        knight.damage_reduction_percent = 65
        knight.damage_reduction_until_ms = battle.time_ms + 1000
        self.assertEqual(probe.modify_damage(100), 35)
        knight.damage_reduction_until_ms = 0
        self.assertEqual(probe.modify_damage(100), 100)
        knight.damage_reduction_percent = 0
        knight.damage_taken_percent = 85
        self.assertEqual(probe.modify_damage(100), 85)


if __name__ == "__main__":
    unittest.main()
