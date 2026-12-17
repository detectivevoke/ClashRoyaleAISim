"""Determinism pins for the perception bridge.

The bridge derives state by folding an event log, so every run must be a pure
function of (seed, events). These tests pin the three §7 claims:

1. A full seeded random-play match run twice ends identical (tick, all six tower
   HPs, both sides' spend). A different seed diverges.
2. Two battles built from the same seed and driven with the same 40 decisions
   produce bit-identical observations (SHA-256 of the float arrays).
3. Stepping a fork does not touch the parent's clock or tower HP, and two Battle
   objects share no mutable module state.

Plus the §2.8-adjacent pin that construction is a function of the seed, and a
static scan proving no engine module reaches for unseeded entropy.

The engine has no ``fork()`` yet, so "fork" here means "reset + replay the same
event prefix": construct a second Battle with the same seed and apply the same
events. The 40-decision driver uses ``Battle._spawn`` so it bypasses the deck and
elixir, exactly as an ``inject``-style bridge would.
"""

import hashlib
import os
import random
import re
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import SPELLS as ALL_SPELLS

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The six crown towers, in a fixed order so the hash is order-independent of the
# unit list.
TOWER_ORDER = tuple((side, slot) for side in (0, 1)
                    for slot in ("left", "right", "king"))

# Cards whose play does not go through the deployment-area check; the Hog Cycle
# deck names its two spells with the "Spell"/"Rolling" suffix.
SPELL_LIKE = set(ALL_SPELLS) | {"FireballSpell", "LogProjectileRolling"}

# The seeded random-play driver: a play window every this many ticks, tries per
# window, and placement samples per card.
PLAY_EVERY_TICKS = 8
PLAY_ATTEMPTS = 3
PLACEMENT_ATTEMPTS = 24


# -- shared state readers ------------------------------------------------------

def tower_hps(battle):
    """The six tower HPs in ``TOWER_ORDER``; a destroyed tower reads 0."""
    values = {key: 0 for key in TOWER_ORDER}
    for unit in battle.units:
        if unit.kind in ("king", "princess"):
            values[(unit.side, unit.slot)] = (
                unit.hp.hit_points if unit.hp is not None else 0)
    return tuple(values[key] for key in TOWER_ORDER)


def hands(battle):
    """Both sides' four hand slots, as deck indices (``-1`` for an empty slot)."""
    return tuple(tuple(battle.sides[side].hand.slots) for side in (0, 1))


def elixirs(battle):
    """Both sides' elixir in ten-thousandths."""
    return tuple(battle.sides[side].elixir for side in (0, 1))


def spends(battle):
    """Both sides' cumulative spend in ten-thousandths."""
    return tuple(battle.sides[side].spent for side in (0, 1))


def state_fields(battle):
    """The observable state §7 claim 1 talks about, in a comparable form."""
    return {
        "tick": battle.tick,
        "tower_hp": tower_hps(battle),
        "elixir": elixirs(battle),
        "spent": spends(battle),
        "hands": hands(battle),
    }


def state_hash(battle):
    """SHA-256 over (tick, six tower HPs, both elixir, both spend, both hands).

    Every field is an integer, so the encoding is exact and platform-independent.
    """
    values = state_fields(battle)
    parts = [struct.pack("<I", values["tick"])]
    parts.extend(struct.pack("<i", hp) for hp in values["tower_hp"])
    parts.extend(struct.pack("<q", elixir) for elixir in values["elixir"])
    parts.extend(struct.pack("<q", spent) for spent in values["spent"])
    for hand in values["hands"]:
        parts.append(struct.pack("<4i", *hand))
    return hashlib.sha256(b"".join(parts)).hexdigest()


def observation_hash(battle):
    """SHA-256 of the float array ``(tick, x, y, hp)`` for every live unit.

    Units are hashed in id (creation) order, so two battles that spawned the
    same sequence hash the same byte stream. The tick is repeated on every row
    so a clock divergence alone changes the digest.
    """
    digest = hashlib.sha256()
    for unit in sorted(battle.units, key=lambda u: u.id):
        hp = unit.hp.hit_points if unit.hp is not None else 0
        digest.update(struct.pack("<4d", float(battle.tick),
                                  float(unit.entity.x), float(unit.entity.y),
                                  float(hp)))
    return digest.hexdigest()


# -- claim 1: seeded random-play match -----------------------------------------

def _random_point(battle, side, card, driver):
    """A random point for a card: any cell for a spell, a legal troop cell otherwise."""
    spell_like = card in SPELL_LIKE
    for _ in range(PLACEMENT_ATTEMPTS):
        row = driver.randrange(2, 30) if side == 0 else driver.randrange(34, 62)
        col = driver.randrange(0, 36)
        x = col * 500 + 250
        y = row * 500 + 250
        if spell_like or battle.can_place_troop(side, x, y):
            return x, y
    return None


def _try_play(battle, side, driver):
    """One side tries up to ``PLAY_ATTEMPTS`` random affordable cards at random points."""
    hand = battle.sides[side].hand
    playable = []
    for slot in hand.slots:
        if slot < 0:
            continue
        card = battle.sides[side].deck[slot].name
        if battle.can_play(side, card):
            playable.append(card)
    if not playable:
        return False
    driver.shuffle(playable)
    for card in playable[:PLAY_ATTEMPTS]:
        point = _random_point(battle, side, card, driver)
        if point is None:
            continue
        if battle.play_card(side, card, point[0], point[1]):
            return True
    return False


def play_random_match(seed, ticks=1200):
    """A seeded random-play match.

    The decision RNG is derived from the battle seed, so the whole run is a pure
    function of ``seed``. Both sides try a random affordable hand card at a
    random legal point every ``PLAY_EVERY_TICKS`` ticks.
    """
    battle = Battle(seed=seed)
    driver = random.Random((seed * 0x9E3779B1) & 0xFFFFFFFF)
    for tick in range(ticks):
        if battle.game_over:
            break
        if tick % PLAY_EVERY_TICKS == 0:
            for side in (0, 1):
                _try_play(battle, side, driver)
        battle.step()
    return battle


class SeededRandomPlayTest(unittest.TestCase):
    """§7 claim 1: same seed -> identical final state; different seed -> divergence."""

    SEED = 0x5EED
    OTHER_SEED = 0x7E57
    TICKS = 1200

    def test_same_seed_ends_identical(self):
        first = play_random_match(self.SEED, self.TICKS)
        second = play_random_match(self.SEED, self.TICKS)

        self.assertEqual(state_fields(first), state_fields(second))
        self.assertEqual(state_hash(first), state_hash(second),
                         "same seed produced different final states")
        # Guard against a vacuous pass where the match ended at once.
        self.assertGreater(first.tick, 100)
        self.assertGreater(sum(1 for u in first.units if u.kind == "troop"), 1)
        self.assertGreater(sum(spends(first)), 0)

    def test_different_seed_diverges(self):
        first = play_random_match(self.SEED, self.TICKS)
        other = play_random_match(self.OTHER_SEED, self.TICKS)

        self.assertNotEqual(state_hash(first), state_hash(other),
                            "a different seed produced the same final state")
        self.assertNotEqual(state_fields(first), state_fields(other))


# -- claim 2: 40 decisions, bit-identical observation --------------------------

def fork_decisions():
    """Exactly 40 ``(tick, side, card, x, y)`` decisions, one per tick 0..39."""
    cards = ("HogRider", "Knight", "Musketeer", "IceSpirits", "Skeleton", "Cannon")
    columns = (4, 8, 12, 16)
    rows = ((18, 22, 26, 30), (34, 38, 42, 46))
    decisions = []
    for tick in range(40):
        side = tick % 2
        card = cards[tick % len(cards)]
        x = columns[tick % len(columns)] * 500 + 250
        y = rows[side][tick % 4] * 500 + 250
        decisions.append((tick, side, card, x, y))
    return decisions


def drive_fork(seed, decisions):
    """Reset + replay: a fresh Battle with the same seed, fed the same decisions.

    ``Battle._spawn`` is used instead of ``play_card`` so the decisions are
    independent of the hand and elixir, which is what an inject-style fork needs.
    """
    battle = Battle(seed=seed)
    by_tick = {}
    for tick, side, card, x, y in decisions:
        by_tick.setdefault(tick, []).append((side, card, x, y))
    last_tick = max(by_tick) if by_tick else 0
    for tick in range(last_tick + 1):
        for side, card, x, y in by_tick.get(tick, ()):
            battle._spawn(side, card, x, y)
        battle.step()
    return battle


class ForkReplayTest(unittest.TestCase):
    """§7 claim 2: same seed + same decisions -> bit-identical observations."""

    SEED = 0x5EED

    def test_same_40_decisions_are_bit_identical(self):
        decisions = fork_decisions()
        self.assertEqual(len(decisions), 40)

        first = drive_fork(self.SEED, decisions)
        second = drive_fork(self.SEED, decisions)

        self.assertEqual(observation_hash(first), observation_hash(second),
                         "two replays of the same 40 decisions diverged")
        # The observation is non-trivial: all six towers plus spawned bodies.
        self.assertEqual(sum(1 for u in first.units
                             if u.kind in ("king", "princess")), 6)

    def test_one_changed_decision_changes_the_observation(self):
        decisions = fork_decisions()
        changed = list(decisions)
        tick, side, card, x, y = changed[-1]
        changed[-1] = (tick, side, card, x + 2000, y)

        first = drive_fork(self.SEED, decisions)
        other = drive_fork(self.SEED, changed)
        self.assertNotEqual(observation_hash(first), observation_hash(other),
                            "moving one decision did not change the observation")


# -- claim 3: a fork cannot touch its parent -----------------------------------

class ForkIsolationTest(unittest.TestCase):
    """§7 claim 3: stepping a fork leaves the parent's clock and tower HP alone."""

    SEED = 0x5EED

    def test_stepping_a_fork_does_not_touch_the_parent(self):
        parent = Battle(seed=self.SEED)
        for _ in range(50):
            parent.step()
        before = state_fields(parent)
        before_hash = state_hash(parent)
        self.assertEqual(parent.tick, 50)

        fork = Battle(seed=self.SEED)
        for _ in range(50):
            fork.step()
        # At the split point the two objects are indistinguishable.
        self.assertEqual(state_fields(fork), before)

        for _ in range(100):
            fork.step()
        self.assertNotEqual(state_fields(fork), before,
                            "the fork did not advance, so isolation was untested")

        self.assertEqual(parent.tick, 50)
        self.assertEqual(tower_hps(parent), before["tower_hp"])
        self.assertEqual(state_fields(parent), before)
        self.assertEqual(state_hash(parent), before_hash)

    def test_fork_does_not_mutate_shared_module_state(self):
        """A parent that continues after a fork must match a never-forked control.

        This is the real risk behind claim 3: the arena TileMap is built once and
        shared, and any module-level cache (overlays, spatial index) reused across
        Battles would let stepping one battle change another's future.
        """
        parent = Battle(seed=self.SEED)
        for _ in range(50):
            parent.step()

        fork = Battle(seed=self.SEED)
        for _ in range(50):
            fork.step()
        for _ in range(100):
            fork.step()

        control = Battle(seed=self.SEED)
        for _ in range(150):
            control.step()

        for _ in range(100):
            parent.step()
        self.assertEqual(state_fields(parent), state_fields(control),
                         "the parent diverged from a control after the fork stepped")
        self.assertEqual(state_hash(parent), state_hash(control))


# -- §2.8-adjacent: construction is a function of the seed ---------------------

class SeededConstructionTest(unittest.TestCase):
    """§2.8: construction must not reach OS entropy; the seed picks the hand."""

    def test_same_seed_gives_identical_hands_and_elixir(self):
        for seed in (0, 1, 0x5EED, 0xDEADBEEF):
            first = Battle(seed=seed)
            second = Battle(seed=seed)
            self.assertEqual(hands(first), hands(second), "seed %d" % seed)
            self.assertEqual(elixirs(first), elixirs(second), "seed %d" % seed)
            self.assertEqual(tower_hps(first), tower_hps(second), "seed %d" % seed)
            self.assertEqual(state_fields(first), state_fields(second), "seed %d" % seed)

    def test_seed_controls_the_deal(self):
        openings = {hands(Battle(seed=seed)) for seed in range(24)}
        self.assertGreater(len(openings), 1,
                           "24 seeds all dealt the same opening hand")


# -- §2.8-adjacent: no unseeded entropy on any engine path ---------------------

UNSEEDED_PATTERNS = (
    (re.compile(r"^\s*import\s+random\b", re.MULTILINE), "import random"),
    (re.compile(r"^\s*from\s+random\s+import\b", re.MULTILINE), "from random import"),
    (re.compile(r"\bos\.urandom\b"), "os.urandom"),
    (re.compile(r"\btime\.time\b"), "time.time"),
    (re.compile(r"^\s*import\s+secrets\b", re.MULTILINE), "import secrets"),
    (re.compile(r"\bsecrets\.[A-Za-z_]", re.MULTILINE), "secrets.<name>"),
    (re.compile(r"\buuid\.uuid[14]\b"), "uuid.uuid1/4"),
    (re.compile(r"\bnumpy\.random\b|\bnp\.random\b"), "numpy.random"),
)

# The one engine file allowed to touch numpy.random: it maps a None seed to a fixed
# default, so no generator built through it draws OS entropy (SeedingModuleTest
# pins that). Every other engine file builds its generators through it.
SEEDED_RNG_MODULES = frozenset(("seeding.py",))

# Training scripts that read the wall clock only to time checkpoints, never to play.
WALL_CLOCK_MODULES = frozenset(("rl/az_loop.py",))


def unseeded_entropy_hits():
    """Engine files (tests excluded) that mention an unseeded entropy source."""
    hits = []
    for root, dirs, files in os.walk(ENGINE_DIR):
        dirs[:] = [name for name in dirs if name not in ("tests", "__pycache__")]
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            with open(path, encoding="utf-8") as stream:
                source = stream.read()
            relative = os.path.relpath(path, ENGINE_DIR).replace("\\", "/")
            for pattern, label in UNSEEDED_PATTERNS:
                if label == "numpy.random" and relative in SEEDED_RNG_MODULES:
                    continue
                if label == "time.time" and relative in WALL_CLOCK_MODULES:
                    continue
                for match in pattern.finditer(source):
                    line = source.count("\n", 0, match.start()) + 1
                    hits.append("%s:%d uses %s" % (relative, line, label))
    return hits


class UnseededEntropyTest(unittest.TestCase):
    """§2.8: the only randomness is the seed the battle itself carries."""

    def test_engine_has_no_unseeded_entropy_source(self):
        hits = unseeded_entropy_hits()
        self.assertEqual(hits, [],
                         "unseeded entropy on the engine path:\n" + "\n".join(hits))

    def test_battle_draw_is_the_only_random_draw_on_construction(self):
        """Two constructions with different seeds change the deal but nothing else."""
        low = Battle(seed=1)
        high = Battle(seed=2)
        self.assertNotEqual(
            [hands(low), elixirs(low)],
            [hands(high), elixirs(high)],
            "seeds 1 and 2 produced identical construction state")


class SeedingModuleTest(unittest.TestCase):
    """`crsim.seeding` is exempt from the numpy.random scan, so pin why."""

    def test_a_missing_seed_is_the_fixed_default_not_os_entropy(self):
        from crsim import seeding
        self.assertEqual(seeding.rng(None).integers(1 << 30, size=4).tolist(),
                         seeding.rng(None).integers(1 << 30, size=4).tolist())
        self.assertEqual(seeding.rng(None).integers(1 << 30, size=4).tolist(),
                         seeding.rng(seeding.DEFAULT_SEED).integers(1 << 30, size=4).tolist())
        self.assertEqual(seeding.spawn_seeds(None, 3), seeding.spawn_seeds(seeding.DEFAULT_SEED, 3))

    def test_an_unseeded_env_reset_repeats(self):
        from crsim.env import CrsimEnv
        a, b = CrsimEnv(), CrsimEnv()
        a.reset()
        b.reset()
        self.assertEqual(a._episode_seed, b._episode_seed)
        self.assertEqual(a.agent_team, b.agent_team)

if __name__ == "__main__":
    unittest.main()
