"""Bridge.fork is exact: a fork stepped N ticks equals its source stepped N ticks.

Counterfactual search and RL fork a battle and trust that the copy plays the same game
from there. Fuzz finding F2 (docs/FUZZ.md on the fuzz branch) showed it did not: the old
fork deep-copied the battle and then rebuilt every unit's SelectionChain and movement /
hit queries (``Unit._setup_queries``), which dropped every piece of wiring installed after
construction. A forked BattleRam, Prince, DarkPrince or PrinceBuff charged differently
from tick 1 (the charge closures movement.apply_row_columns installs reverted to the
class defaults), and a tower's chain state was reset (with a Ghost on the board the
fork's Princess tower attacked where the original stood). The fork is now one deep copy
with closures copied through the memo (bridge._deepcopy_closures) and the id-keyed maps
re-keyed; nothing is rebuilt. Since battle_snapshot that deep copy is the reference
(Bridge._fork_by_deepcopy) and `fork` is a pickled image restored in C.

The checks, strongest last:
* the two fuzz reproducers (data/fuzz_repros/fork_*.json), replayed with the fuzzer's
  lockstep rule: the original's actions go to both, BoardHasher must agree every tick;
* every shipped card (and every hero form, with its ability activated after the fork),
  played by both sides with each tower troop in turn, forked at two ticks: BoardHasher
  agrees every tick until the end;
* for every card, the whole object graph of the fork equals its source's after the run
  (every attribute, closure cell and aliasing), the fork shares no mutable object with
  the source, and it copies no module-level object except the arena's tile map.
"""

import copy
import json
import os
import sys
import types
import unittest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_TESTS)))
sys.path.insert(0, os.path.join(_ROOT, "src"))
sys.path.insert(0, os.path.join(_ROOT, "tools"))
sys.path.insert(0, _TESTS)

from bench_engine import BoardHasher  # noqa: E402
from crsim import bridge as B  # noqa: E402
from crsim import tower_troops as TT  # noqa: E402
from crsim.card_aliases import hero_card  # noqa: E402
from test_smoke_all_cards import shipped_cards  # noqa: E402

REPROS = os.path.join(_TESTS, "data", "fuzz_repros")

TICKS = 220
FORK_TICKS = (25, 110)            # deploying or charging; first contact before the replay
REPLAY_TICK = 120                 # a second play after the first fork: inputs after a fork
ABILITY_TICK = 130
TOWER_TROOPS = (TT.PRINCESS, TT.CANNONEER, TT.DAGGER_DUCHESS, TT.ROYAL_CHEF)
TROOP_POINTS = ((3500, 14000), (3500, 18000))
SPELL_POINTS = ((3500, 24500), (3500, 7500))


def _tick_hash(battle):
    hasher = BoardHasher()
    hasher(battle)
    return hasher.digest.digest()


# -- the whole object graph -------------------------------------------------------

_PRIMITIVE = (int, float, str, bool, type(None), bytes, complex)
_SHARED_OK = (types.ModuleType, type, types.BuiltinFunctionType, types.CodeType)


def _flatten(root):
    """{path: value} over every object reachable from ``root``; a repeated object is
    ("ref", path of its first visit), so aliasing is compared too. Integers that are
    object ids (dict keys of the id-keyed maps) compare as a placeholder; the route
    search's scratch buffers and the bridge's event log (reset by a fork) are skipped."""
    out = {}
    seen = {}
    stack = [("", root)]
    while stack:
        path, obj = stack.pop()
        if "search_buffers" in path or path.startswith((".events", "._log")):
            continue
        if isinstance(obj, _PRIMITIVE):
            if type(obj) is int and obj > 1 << 40:
                obj = "<id>"
            out[path] = obj
            continue
        if isinstance(obj, _SHARED_OK):
            out[path] = ("atom", getattr(obj, "__qualname__", repr(obj)))
            continue
        if id(obj) in seen:
            out[path] = ("ref", seen[id(obj)])
            continue
        seen[id(obj)] = path
        if isinstance(obj, types.FunctionType):
            out[path] = ("fn", obj.__qualname__)
            for i, cell in enumerate(obj.__closure__ or ()):
                try:
                    stack.append(("%s.<cell%d>" % (path, i), cell.cell_contents))
                except ValueError:
                    pass
            for i, value in enumerate(obj.__defaults__ or ()):
                stack.append(("%s.<default%d>" % (path, i), value))
        elif isinstance(obj, types.MethodType):
            out[path] = ("method", obj.__func__.__qualname__)
            stack.append((path + ".<self>", obj.__self__))
        elif isinstance(obj, dict):
            out[path] = ("dict", len(obj))
            for i, (key, value) in enumerate(obj.items()):
                if isinstance(key, _PRIMITIVE) and not (type(key) is int and key > 1 << 40):
                    label = repr(key)
                else:
                    label = "#%d" % i
                    if not isinstance(key, _PRIMITIVE):
                        stack.append(("%s{%s}" % (path, label), key))
                stack.append(("%s[%s]" % (path, label), value))
        elif isinstance(obj, (list, tuple)):
            out[path] = (type(obj).__name__, len(obj))
            stack.extend(("%s[%d]" % (path, i), value) for i, value in enumerate(obj))
        elif isinstance(obj, (set, frozenset)):
            items = sorted(obj, key=repr)
            out[path] = (type(obj).__name__, len(items))
            stack.extend(("%s{%d}" % (path, i), value) for i, value in enumerate(items))
        elif isinstance(obj, (bytearray, memoryview)) or type(obj).__name__ == "array":
            out[path] = bytes(obj)
        else:
            out[path] = ("object", type(obj).__qualname__)
            attributes = getattr(obj, "__dict__", None)
            if attributes is not None:
                stack.extend((path + "." + key, value) for key, value in attributes.items())
            for cls in type(obj).__mro__:
                for slot in getattr(cls, "__slots__", ()):
                    if slot != "__dict__" and hasattr(obj, slot):
                        stack.append((path + "." + slot, getattr(obj, slot)))
    return out


def _graph_differences(a, b, limit=8):
    flat_a, flat_b = _flatten(a), _flatten(b)
    missing = "<missing>"
    return [(path, flat_a.get(path, missing), flat_b.get(path, missing))
            for path in sorted(set(flat_a) | set(flat_b))
            if flat_a.get(path, missing) != flat_b.get(path, missing)][:limit]


def _mutable_objects(root):
    """{id: object} for every non-atomic object reachable from ``root`` (an object a
    deep copy would copy); tuples are left out, a deep copy shares an immutable one."""
    found = {}
    stack = [root]
    while stack:
        obj = stack.pop()
        if isinstance(obj, _PRIMITIVE) or isinstance(obj, _SHARED_OK) or isinstance(obj, tuple):
            if isinstance(obj, tuple):
                stack.extend(obj)
            continue
        if isinstance(obj, types.FunctionType) and not (
                "<locals>" in obj.__qualname__ and (obj.__closure__ or obj.__defaults__)):
            continue    # binds nothing: shared, as a deep copy shares any function
        if id(obj) in found:
            continue
        found[id(obj)] = obj
        if isinstance(obj, types.FunctionType):
            for cell in obj.__closure__ or ():
                try:
                    stack.append(cell.cell_contents)
                except ValueError:
                    pass
            stack.extend(obj.__defaults__ or ())
        elif isinstance(obj, types.MethodType):
            stack.append(obj.__self__)
        elif isinstance(obj, dict):
            stack.extend(obj.keys())
            stack.extend(obj.values())
        elif isinstance(obj, (list, set, frozenset)):
            stack.extend(obj)
        else:
            attributes = getattr(obj, "__dict__", None)
            if isinstance(attributes, dict):
                stack.extend(attributes.values())
            for cls in type(obj).__mro__:
                for slot in getattr(cls, "__slots__", ()):
                    if slot != "__dict__" and hasattr(obj, slot):
                        stack.append(getattr(obj, slot))
    return found


_GLOBALS = None


def _module_objects():
    """{id: (where, object)} for every mutable object reachable from a crsim module's
    globals or class attributes (computed once; the objects stay alive)."""
    global _GLOBALS
    if _GLOBALS is None:
        from crsim import abilities
        abilities._load()       # the ability rows load lazily; walk them too
        _GLOBALS = {}
        for name, module in list(sys.modules.items()):
            if not name.startswith("crsim") or module is None:
                continue
            for key, value in vars(module).items():
                roots = [value]
                if isinstance(value, type) and value.__module__ == name:
                    roots.extend(vars(value).values())
                for root in roots:
                    for oid, obj in _mutable_objects(root).items():
                        _GLOBALS.setdefault(oid, ("%s.%s" % (name, key), obj))
    return _GLOBALS


def _module_objects_reached(bridge):
    """Ids of the module-level objects ``bridge`` points into, tile map left out: a fork
    that copied one instead of sharing it reaches fewer than its source."""
    terrain = _mutable_objects(bridge.battle.tile_map)
    return {key for key in _mutable_objects(bridge)
            if key in _module_objects() and key not in terrain}


# -- one card, both sides ------------------------------------------------------------

def _play(battle, side, card):
    battle.sides[side].elixir = 100000
    hand = battle.sides[side].hand
    hand.slots = [0, 1, 2, 3]
    hand.queue = [4, 5, 6, 7]
    hand.cooldown_ms = 0
    # A troop's point is legal for its side; a spell takes either, so a card the
    # troop point refuses is tried on the spell point (on the enemy's side).
    for x, y in (TROOP_POINTS[side], SPELL_POINTS[side]):
        try:
            if battle.play_card(side, card, x, y):
                return (x, y)
        except Exception as error:  # pylint: disable=broad-except
            return repr(error)
    return None


def _new(card, index, hero):
    troop = TOWER_TROOPS[index % len(TOWER_TROOPS)]
    return B.Bridge(decks=((card,) * 8, (card,) * 8), seed=0xF0CC + index,
                    heroes={card} if hero else None, tower_troops=(troop, troop),
                    start_cooldown=False)


def _inputs(bridge, tick, card):
    """The scripted inputs of a tick; their outcome is part of what must match."""
    battle = bridge.battle
    outcome = []
    if tick == 0:
        outcome.append(_play(battle, 0, card))
        outcome.append(_play(battle, 1, card))
    elif tick == REPLAY_TICK:
        outcome.append(_play(battle, 1, card))
    elif tick == ABILITY_TICK:
        for unit in list(battle.units):
            if unit.side == 0 and not unit.dead and unit.kind == "troop":
                try:
                    outcome.append(battle.activate_ability(unit.id))
                except Exception as error:  # pylint: disable=broad-except
                    outcome.append(type(error).__name__)
    return outcome


def _cases():
    names = [card["name"] for card in shipped_cards() if card.get("name")]
    cases = [(name, False) for name in names]
    for name in names:
        try:
            if hero_card(name) is not None:
                cases.append((name, True))
        except Exception:  # pylint: disable=broad-except
            pass
    return cases


class ReproducerTest(unittest.TestCase):
    """The fuzzer's F2 reproducers, replayed with its lockstep rule."""

    def _replay(self, name):
        with open(os.path.join(REPROS, name), encoding="utf-8") as stream:
            case = json.load(stream)
        source = B.Bridge(decks=tuple(tuple(d) for d in case["decks"]),
                          levels=tuple(case["levels"]),
                          king_levels=tuple(case["king_levels"]),
                          seed=case["engine_seed"], heroes=set(case["heroes"]) or None,
                          start_cooldown=False)   # recorded before the battle-start lock
        actions = {}
        for entry in case["actions"]:
            actions.setdefault(entry[0], []).append(entry[1:])
        fork = None
        fork_tick = case["fork"]["tick"]
        for tick in range(case["ticks"]):
            if tick == fork_tick:
                fork = source.fork()
            for bridge in (source, fork):
                if bridge is None:
                    continue
                for action in actions.get(tick, []):
                    if action[0] == "ability":
                        bridge.battle.activate_ability(action[2])
                    else:
                        _, side, card, x, y = action
                        self.assertTrue(bridge.battle.play_card(side, card, x, y), action)
            source.step(1)
            if fork is not None:
                fork.step(1)
                self.assertEqual(_tick_hash(source.battle), _tick_hash(fork.battle),
                                 "%s: fork made at tick %d diverged at tick %d"
                                 % (name, fork_tick, source.battle.tick))
        self.assertIsNotNone(fork)
        self.assertEqual(_graph_differences(source, fork), [])

    def test_fork_keeps_the_battle_rams_charge(self):
        self._replay("fork_drops_charge_wiring.json")

    def test_fork_keeps_the_towers_targeting(self):
        self._replay("fork_resets_tower_targeting.json")


class EveryCardTest(unittest.TestCase):
    """Every card (and hero form), both sides, forked twice, compared every tick."""

    def test_every_card_forks_exactly(self):
        cases = _cases()
        self.assertGreater(len(cases), 140)
        module_objects = _module_objects()
        failures = []
        played = 0
        for index, (card, hero) in enumerate(cases):
            label = "%s%s" % (card, " (hero)" if hero else "")
            source = _new(card, index, hero)
            forks = []
            first = None
            diverged = None
            for tick in range(TICKS):
                if tick in FORK_TICKS:
                    fork = source.fork()
                    if first is None:
                        first = fork
                        copied = _module_objects_reached(source) - _module_objects_reached(fork)
                        if copied:
                            failures.append("%s: the fork copied module objects %s" % (
                                label, sorted({module_objects[key][0] for key in copied})))
                        reference = source._fork_by_deepcopy()
                        # The per-column view is a cache; a fork rebuilds it on its first query.
                        reference.battle.index._columns = None
                        differences = _graph_differences(reference, fork)
                        if differences:
                            failures.append("%s: not the graph of the deep copy: %s"
                                            % (label, differences))
                    forks.append((tick, fork))
                outcome = _inputs(source, tick, card)
                if tick == 0 and outcome and outcome[0] is not None:
                    played += 1
                for fork_tick, fork in forks:
                    if _inputs(fork, tick, card) != outcome:
                        diverged = "inputs at tick %d (fork from %d)" % (tick, fork_tick)
                source.step(1)
                expected = _tick_hash(source.battle)
                for fork_tick, fork in forks:
                    fork.step(1)
                    if diverged is None and _tick_hash(fork.battle) != expected:
                        diverged = "fork made at tick %d diverged at tick %d" % (
                            fork_tick, source.battle.tick)
                if diverged is not None:
                    break
            if diverged is not None:
                failures.append("%s: %s" % (label, diverged))
                continue
            differences = _graph_differences(source, first)
            if differences:
                failures.append("%s: object graphs differ after the run: %s"
                                % (label, differences))
            in_source = _mutable_objects(source)
            shared = [type(obj).__qualname__
                      for key, obj in _mutable_objects(first).items()
                      if key in in_source and key not in module_objects]
            if shared:
                failures.append("%s: the fork shares %s with its source"
                                % (label, sorted(set(shared))))
        self.assertGreater(played, 140)
        self.assertEqual(failures, [], "\n".join(failures))


class SnapshotTest(unittest.TestCase):

    def test_one_snapshot_gives_independent_bridges(self):
        source = _new("Knight", 0, False)
        _inputs(source, 0, "Knight")
        source.step(40)
        at_40 = _tick_hash(source.battle)
        snapshot = source.snapshot_state()
        first = B.Bridge.from_state(snapshot)
        first.step(60)
        source.step(60)
        late = B.Bridge.from_state(snapshot)     # after both others moved on
        self.assertEqual(_tick_hash(late.battle), at_40)
        late.step(60)
        self.assertEqual(_tick_hash(late.battle), _tick_hash(source.battle))
        self.assertEqual(_tick_hash(first.battle), _tick_hash(source.battle))
        module_objects = _module_objects()
        graphs = [set(_mutable_objects(b)) - set(module_objects) for b in (source, first, late)]
        self.assertFalse(graphs[0] & graphs[1] | graphs[0] & graphs[2] | graphs[1] & graphs[2])


class ClosureCopyTest(unittest.TestCase):
    """The deep-copy hook itself: scoped, faithful, and restored afterwards."""

    def test_a_closure_is_rebound_and_copy_is_restored(self):
        class Box:
            pass
        box = Box()
        box.value = 1
        box.read = lambda: box.value
        module = json      # a function-local import held by a closure is shared
        box.dump = lambda: module.dumps(box.value)

        def bump(by=box):
            by.value += 1
        box.bump = bump
        with B._deepcopy_closures():
            clone = copy.deepcopy(box)
        clone.bump()
        self.assertEqual((box.value, clone.value, clone.read(), clone.dump()), (1, 2, 2, "2"))
        # Outside the hook functions are atomic again, as copy has them.
        plain = copy.deepcopy(box)
        self.assertIs(plain.read, box.read)


class ForkMidHeroRunTest(unittest.TestCase):
    """A fork made while a hero run is in flight.

    A run's private state survives the deep copy as is; a run that kept the
    ``id()`` of the projectiles it watches saw every one of them as new (or gone)
    in the fork, where each projectile is a new object."""

    def _lockstep(self, source, ticks):
        fork = source.fork()
        for _ in range(ticks):
            source.step(1)
            fork.step(1)
            self.assertEqual(_tick_hash(source.battle), _tick_hash(fork.battle),
                             "fork diverged at tick %d" % source.battle.tick)
        self.assertEqual(_graph_differences(source, fork), [])
        return fork

    def test_fork_during_wizard_fiery_flight(self):
        # R4-2: the fork fired WizardHero_DamageAEO for every watched projectile
        # one tick after the fork (both Golems took 43 the parent never dealt).
        source = B.Bridge(decks=(("Wizard",) * 8, ("Golem",) * 8), heroes={"Wizard"},
                          start_cooldown=False)
        wizard = source.inject_hero(0, "Wizard", 9000, 12000)
        source.inject(1, "Golem", 9000, 16000)
        source.inject(1, "Golem", 9600, 16500)
        source.step(40)
        self.assertTrue(source.activate_ability(0, unit_id=wizard))
        source.step(40)
        from crsim import hero_abilities_more as H
        runs = H.runs_of(source.battle, H.FieryFlight)
        self.assertEqual(len(runs), 1)
        self.assertTrue(runs[0].watch, "no Fiery Flight projectile in flight at the fork")
        self._lockstep(source, 40)

    def test_fork_during_magic_archer_triple_shot(self):
        # R4-3: TripleShot kept the id() of the projectiles already in flight; in
        # the fork those are new objects, so an arrow that left before the
        # ability was turned into a triple shot there and not in the parent.
        from crsim import hero_abilities_more as H
        from crsim.battle import Projectile
        source = B.Bridge(decks=(("EliteArcher",) * 8, ("Golem",) * 8),
                          heroes={"EliteArcher"}, start_cooldown=False)
        archer_id = source.inject_hero(0, "EliteArcher", 9000, 12000)
        source.inject(1, "Golem", 9000, 22000)
        source.step(2)
        battle = source.battle
        archer = next(u for u in battle.units if u.id == archer_id)
        # An arrow of the archer's already in flight when the run starts.
        arrow = Projectile(battle._new_id(), archer, H.MA_ARROW, archer.entity.x,
                           archer.entity.y, archer.entity.x, archer.entity.y + 9000)
        battle.projectiles.append(arrow)
        H.add_run(battle, H.TripleShot(battle, archer))
        fork = self._lockstep(source, 1)
        self.assertEqual(len(H.runs_of(fork.battle, H.TripleShot)), 1)


if __name__ == "__main__":
    unittest.main()
