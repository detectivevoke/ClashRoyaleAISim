# The evolution system and the cheap evolutions
# (section 1.2): Knight, Barbarians, Bats, Skeletons, Mortar, Bomber, Archers, Royal Giant
# and Mirror.
#
# Sources: the counting rule is crforge MatchSide/LadderMatch (match_side.py) and the
# community guides cited in CONTENT_PLAN 1.0 ("if a card has two cycles, the third
# deployment ... will be a Card Evolution"); cycles, costs and summoned rows are the
# 16.635.8 spells_evolved table (evolutions/table.py); every effect number is the shipped
# [EXT.*_EV1] / [BUFF.*] / [AEO.*] / [PROJECTILE.*] rows under src/crsim/data/tables scaled to
# level 11 by crsim.scaling, with the crforge class each behaviour ports named in
# evolutions/behaviours.py.
#
# The battle is the real Battle with slot_flags: its evolution hooks are the ones
# the development notes lists.

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from crsim import evolution as E
from crsim import state as S
from crsim.battle import UnitDamageQueries
from crsim.card_data_all import cost as card_cost
from crsim.combat import DamageApplication
from crsim.fixedmath import guarded_sum_of_squares, isqrt
from crsim.match_side import EVOLUTION_SLOT, EVOLVED, HERO, HERO_SLOT, MatchSide
from crsim.evolutions.table import EVOLVED_SPELL_ROWS, TABLE_SHA
from crsim.battle import Battle

def _hand(battle, side=0, slots=(0, 1, 2, 3)):
    """The named deck indices in the hand, the rest queued, no refill wait."""
    match_side = battle.sides[side]
    match_side.hand.slots = list(slots)
    match_side.hand.queue = [i for i in range(len(match_side.deck)) if i not in slots]
    match_side.hand.cooldown_ms = 0


def _play(battle, card, x, y, side=0, slots=(0, 1, 2, 3), elixir=10):
    _hand(battle, side, slots)
    battle.sides[side].elixir = elixir * 10000
    placed = battle.play_card(side, card, x, y)
    battle.step()
    return placed


def _made(battle, before):
    """The bodies made since ``before`` (a set of ids)."""
    return [u for u in battle.units if u.id not in before]


def _ids(battle):
    return {u.id for u in battle.units}


def _units(battle, row, side=None):
    return [u for u in battle.units
            if u.row == row and not u.removed and (side is None or u.side == side)]


def _steps(battle, ticks):
    for _ in range(ticks):
        battle.step()


def _passive(unit, hit_points=None):
    """A body that stands still and never attacks (stunned for good), with no lifetime
    decay and, when given, that many hit points, so the hits it takes can be read off."""
    unit.stun_until_ms = 10 ** 9
    unit.decay_step = 0
    unit.hp.decay_step = 0
    if hit_points is not None:
        unit.hp.maximum = hit_points
        unit.hp.hit_points = hit_points
    return unit


def _spawn(battle, side, row, x, y):
    before = _ids(battle)
    battle._spawn(side, row, x, y)
    return _made(battle, before)[0]


def _distance(a, b):
    return isqrt(guarded_sum_of_squares(a.entity.x - b.entity.x, a.entity.y - b.entity.y))


# -- the table ----------------------------------------------------------------------

class EvolvedSpellTableTest(unittest.TestCase):
    """The 45 live rows of spells_evolved 16.635.8, as the match reads them."""

    def test_the_table_holds_the_45_live_evolutions(self):
        self.assertEqual(len(EVOLVED_SPELL_ROWS), 45)
        self.assertEqual(len(E.EVOLVED_SPELLS), 45)

    def test_the_cheap_evolutions_cycles(self):
        # DarkElixirCost: the plain plays before an evolved one. Guides that give Evo Knight
        # 1 cycle are stale; the table says 2 (CONTENT_PLAN 1.0).
        cycles = {"Knight": 2, "Barbarians": 1, "Bats": 2, "Skeletons": 2, "Mortar": 2,
                  "Bomber": 2, "Archer": 2, "RoyalGiant": 1, "Mirror": 2, "MegaKnight": 1}
        for card, expected in cycles.items():
            self.assertEqual(E.EVOLVED_SPELLS[card].dark_elixir_cost, expected, card)

    def test_every_evolved_play_costs_the_base_card(self):
        for row in EVOLVED_SPELL_ROWS:
            self.assertEqual(row.mana_cost, card_cost(row.card), row.card)

    def test_a_card_is_found_by_spell_display_spelling_or_summoned_row(self):
        self.assertEqual(E.evolved_spell("Bats").spell, "Bats_EV1")
        self.assertEqual(E.evolved_spell("Bat").spell, "Bats_EV1")
        self.assertEqual(E.evolved_spell("Archers").spell, "Archer_EV1")
        self.assertEqual(E.evolved_spell("Royal Giant").spell, "RoyalGiant_EV1")
        # The Hog Cycle deck names Skeletons by its row; Skeleton Army keeps its own row.
        self.assertEqual(E.evolved_spell("Skeleton").spell, "Skeletons_EV1")
        self.assertEqual(E.evolved_spell("SkeletonArmy").spell, "SkeletonArmy_EV1")
        # Minions has no live evolution; its row is not Minion Horde's.
        self.assertIsNone(E.evolved_spell("Minions"))
        self.assertIsNone(E.evolved_spell("Minion"))
        self.assertIsNone(E.evolved_spell("HogRider"))

    @unittest.skipUnless(os.path.exists(os.path.expanduser(
        "~/.crforge/tables/16.635.8/spells_evolved.json")), "the 16.635.8 json tables are absent")
    def test_the_table_matches_the_games_spells_evolved(self):
        path = os.path.expanduser("~/.crforge/tables/16.635.8/spells_evolved.json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["content_sha"], TABLE_SHA)
        live = {name: row["columns"] for name, row in data["rows"].items()
                if not row["columns"]["NotInUse"]}
        self.assertEqual(set(live), {row.spell for row in EVOLVED_SPELL_ROWS})
        for row in EVOLVED_SPELL_ROWS:
            columns = live[row.spell]
            self.assertEqual(row.dark_elixir_cost, columns["DarkElixirCost"], row.spell)
            self.assertEqual(row.mana_cost, columns["ManaCost"], row.spell)
            self.assertEqual(row.summon_character, columns["SummonCharacter"] or None, row.spell)


class EvolvedRowTest(unittest.TestCase):
    """Evolved rows resolved from the shipped [EXT.*] rows onto their Base."""

    def test_the_cheap_evolutions_resolve_onto_their_base(self):
        for row, base in (("Knight_EV1", "Knight"), ("Barbarian_EV1", "Barbarian"),
                          ("Bat_EV1", "Bat"), ("Skeleton_EV1", "Skeleton"),
                          ("Mortar_EV1", "Mortar"), ("Bomber_EV1", "Bomber"),
                          ("Archer_EV1", "Archer"), ("RoyalGiant_EV1", "RoyalGiant")):
            self.assertEqual(E.base_row_of(row), base)

    def test_ext_percent_and_set_columns(self):
        # Bat_EV1 Hitpoints ["%", 150]: 32 -> 48 base; Archer_EV1 Range/SightRange ["%", 120];
        # Mortar_EV1 HitSpeed ["=", 4700].
        self.assertEqual(E.evolved_row("Bat_EV1")["hitpoints"], 48)
        self.assertNotIn("hitpoints_per_level", E.evolved_row("Bat_EV1"))
        self.assertEqual(E.evolved_row("Archer_EV1")["range"], 6000)
        self.assertEqual(E.evolved_row("Archer_EV1")["sight_range"], 6600)
        self.assertEqual(E.evolved_row("Mortar_EV1")["hit_speed"], 4700)
        self.assertEqual(E.evolved_projectile("Archer_EV1_ArrowDoubleDamage")["damage"], 55)
        self.assertEqual(E.evolved_projectile("BombSkeletonProjectile_2_EV1")["projectile_range"],
                         3000)

    def test_every_live_summoned_row_resolves(self):
        missing = [row.summon_character for row in EVOLVED_SPELL_ROWS
                   if row.summon_character and E.evolved_row(row.summon_character) is None]
        self.assertEqual(missing, [])


# -- the count and the decision -------------------------------------------------------

class DecisionTest(unittest.TestCase):
    """MatchSide's count, read through evolution.decide, on a bare deck."""

    def _side(self, names, flags):
        side = MatchSide([E.match_card(n, card_cost(n)) for n in names], 10)
        E.evolve_side(side, flags)
        side.hand.slots = list(range(min(4, len(names))))
        side.hand.queue = list(range(4, len(names)))
        return side

    def _plays(self, side, count):
        fields = []
        for _ in range(count):
            decision = E.decide(side, 0)
            fields.append((decision.field, side.evolution_count(0)))
            side.elixir = 100000
            side.play(0)
            side.hand.slots = [0, 1, 2, 3]
            side.hand.queue = [4, 5, 6, 7]
        return fields, side.evolution_count(0)

    def test_two_cycles_evolve_every_third_play(self):
        side = self._side(["Knight"] * 8, [EVOLUTION_SLOT] + [0] * 7)
        fields, _ = self._plays(side, 6)
        self.assertEqual(fields, [(0, 0), (0, 1), (EVOLVED, 2), (0, 0), (0, 1), (EVOLVED, 2)])

    def test_one_cycle_evolves_every_second_play(self):
        side = self._side(["MegaKnight"] * 8, [EVOLUTION_SLOT] + [0] * 7)
        fields, _ = self._plays(side, 4)
        self.assertEqual([f for f, _ in fields], [0, EVOLVED, 0, EVOLVED])

    def test_without_the_flag_the_count_never_moves(self):
        side = self._side(["Knight"] * 8, [0] * 8)
        fields, count = self._plays(side, 10)
        self.assertEqual({f for f, _ in fields}, {0})
        self.assertEqual(count, 0)

    def test_evolution_and_hero_slot_plays_the_hero_form_and_never_evolves(self):
        side = self._side(["Knight"] * 8, [EVOLUTION_SLOT | HERO_SLOT] + [0] * 7)
        fields, count = self._plays(side, 10)
        self.assertEqual({f for f, _ in fields}, {HERO})
        self.assertEqual(count, 0)

    def test_a_deck_has_at_most_two_evolution_slots(self):
        self.assertEqual(E.check_slot_flags([1, 1, 0, 2, 0, 0, 0, 0]), [1, 1, 0, 2, 0, 0, 0, 0])
        with self.assertRaises(ValueError):
            E.check_slot_flags([1, 1, 1, 0, 0, 0, 0, 0])
        with self.assertRaises(ValueError):
            E.check_slot_flags([4, 0, 0, 0, 0, 0, 0, 0])
        with self.assertRaises(ValueError):
            E.check_slot_flags([1, 0], deck_size=8)

    def test_the_registry_holds_the_cheap_evolutions(self):
        cards = set(E.registry())
        self.assertLessEqual({"Knight", "Barbarians", "Bats", "Skeletons", "Mortar", "Bomber",
                              "Archer", "RoyalGiant", "Mirror"}, cards)
        self.assertIs(E.registered("Skeleton_EV1"), E.registered("Skeletons"))
        with self.assertRaises(KeyError):
            E.register(type("Nope", (E.Evolution,), {"card": "HogRider"}))


class RegistryFormsTest(unittest.TestCase):
    """The function and module forms other evolution modules register with, and the
    canonical hook dispatch."""

    def setUp(self):
        self.kept = {card: E.registry().get(card) for card in ("Valkyrie", "GoblinBarrel")}

    def tearDown(self):
        for card, kept in self.kept.items():
            E.unregister(card)
            if kept is not None:
                E.register(kept)

    def test_the_function_form_dispatches_every_canonical_hook(self):
        calls = []
        E.REGISTRY.register(
            "Valkyrie", evolved_row="Valkyrie_EV1", cycles=2,
            on_deploy=lambda battle, unit: calls.append(("deploy", unit.row)),
            on_tick=lambda battle: calls.append(("battle_tick", battle.tick)),
            on_attack=lambda battle, unit, target: calls.append(("attack", unit.row)),
            on_hit=lambda battle, unit, target: calls.append(("hit", unit.row)),
            on_death=lambda battle, unit: calls.append(("death", unit.row)) or True)
        battle = Battle()
        _spawn(battle, 1, "Knight", 9000, 14500)
        valkyrie = _spawn(battle, 0, "Valkyrie_EV1", 9000, 13500)
        self.assertEqual(calls, [("deploy", "Valkyrie_EV1")])
        for _ in range(200):
            battle.step()
            if ("hit", "Valkyrie_EV1") in calls:
                break
        kinds = {kind for kind, _ in calls}
        self.assertLessEqual({"battle_tick", "attack", "hit"}, kinds)
        battle.on_death(valkyrie)
        self.assertIn(("death", "Valkyrie_EV1"), calls)
        self.assertTrue(valkyrie.dead)

    def test_a_per_body_tick_takes_the_unit_and_cycles_are_checked(self):
        seen = []
        E.register("Valkyrie", on_tick=lambda battle, unit: seen.append(unit.row))
        battle = Battle()
        _spawn(battle, 0, "Valkyrie_EV1", 9000, 10000)
        _steps(battle, 3)
        self.assertEqual(seen, ["Valkyrie_EV1"] * 3)
        with self.assertRaises(ValueError):
            E.register("Valkyrie", cycles=1)
        with self.assertRaises(KeyError):
            E.register("Valkyrie", on_spin=print)

    def test_the_module_form_and_on_cast(self):
        casts = []
        hooks = type(sys)("fake_goblin_barrel")
        hooks.CYCLES = 2
        hooks.on_cast = lambda battle, projectile: casts.append(projectile.name)
        E.REGISTRY.register("GoblinBarrel", hooks)
        deck = ("GoblinBarrel",) * 8
        battle = Battle(decks=(deck, deck), slot_flags=(FLAG_0, None))
        battle.sides[0].evolution_counts[0] = 2
        _play(battle, "GoblinBarrel", 9000, 20000)
        self.assertEqual(len(casts), 1)
        _play(battle, "GoblinBarrel", 9000, 20000)
        self.assertEqual(len(casts), 1)


# -- plays in a battle ----------------------------------------------------------------

KNIGHTS = ("Knight",) * 8
FLAG_0 = [EVOLUTION_SLOT] + [0] * 7


class EvolvedPlayTest(unittest.TestCase):
    """CONTENT_PLAN 1.1 tests E1-E5 through the battle."""

    def test_e1_the_third_knight_play_is_the_evolved_knight(self):
        battle = Battle(decks=(KNIGHTS, KNIGHTS), slot_flags=(FLAG_0, None))
        rows, counts = [], []
        for _ in range(4):
            before = _ids(battle)
            self.assertTrue(_play(battle, "Knight", 9000, 10000))
            body = _made(battle, before)[0]
            rows.append(body.row)
            counts.append(battle.sides[0].evolution_count(0))
            if body.row == "Knight_EV1":
                self.assertEqual(body.card, "Knight")
                self.assertTrue(body.evolved)
                self.assertEqual(body.hp.maximum, 1766)
        self.assertEqual(rows, ["Knight", "Knight", "Knight_EV1", "Knight"])
        self.assertEqual(counts, [1, 2, 0, 1])
        self.assertEqual([(p.card, p.evolved, p.spell) for p in battle.evolution.plays],
                         [("Knight", True, "Knight_EV1")])

    def test_e2_the_evolved_play_costs_the_cards_cost(self):
        battle = Battle(decks=(KNIGHTS, KNIGHTS), slot_flags=(FLAG_0, None))
        battle.sides[0].evolution_counts[0] = 2
        _hand(battle)
        battle.sides[0].elixir = 100000
        self.assertTrue(battle.play_card(0, "Knight", 9000, 10000))
        self.assertEqual(battle.sides[0].elixir, 70000)

    def test_e3_mega_knight_alternates(self):
        deck = ("MegaKnight",) * 8
        battle = Battle(decks=(deck, deck), slot_flags=(FLAG_0, None))
        rows = []
        for _ in range(4):
            before = _ids(battle)
            _play(battle, "MegaKnight", 9000, 10000)
            rows.append(_made(battle, before)[0].row)
        self.assertEqual(rows, ["MegaKnight", "MegaKnight_EV1", "MegaKnight", "MegaKnight_EV1"])

    def test_e4_no_flag_never_evolves_and_a_hero_slot_is_always_the_hero(self):
        battle = Battle(decks=(KNIGHTS, KNIGHTS))
        for _ in range(10):
            before = _ids(battle)
            _play(battle, "Knight", 9000, 10000)
            self.assertEqual(_made(battle, before)[0].row, "Knight")
        self.assertEqual(battle.sides[0].evolution_count(0), 0)
        battle = Battle(decks=(KNIGHTS, KNIGHTS), heroes=("Knight",),
                                 slot_flags=([EVOLUTION_SLOT | HERO_SLOT] + [0] * 7, None))
        for _ in range(10):
            before = _ids(battle)
            _play(battle, "Knight", 9000, 10000)
            self.assertEqual(_made(battle, before)[0].row, "KnightHero")
        self.assertEqual(battle.sides[0].evolution_count(0), 0)
        self.assertEqual(battle.evolution.plays, [])

    def test_e5_evolved_skeletons_stand_on_the_plain_ring(self):
        deck = ("Skeletons",) * 8
        plain = Battle(decks=(deck, deck))
        before = _ids(plain)
        _play(plain, "Skeletons", 9000, 10000)
        ring = sorted((u.entity.x, u.entity.y) for u in _made(plain, before))
        battle = Battle(decks=(deck, deck), slot_flags=(FLAG_0, None))
        battle.sides[0].evolution_counts[0] = 2
        before = _ids(battle)
        _play(battle, "Skeletons", 9000, 10000)
        bodies = _made(battle, before)
        self.assertEqual([u.row for u in bodies], ["Skeleton_EV1"] * 3)
        self.assertEqual(sorted((u.entity.x, u.entity.y) for u in bodies), ring)
        self.assertEqual({u.card for u in bodies}, {"Skeleton"})

    def test_evolved_barbarians_and_bats_make_their_whole_formation(self):
        for card, row, count in (("Barbarians", "Barbarian_EV1", 5), ("Bats", "Bat_EV1", 5),
                                 ("Archer", "Archer_EV1", 2)):
            deck = (card,) * 8
            battle = Battle(decks=(deck, deck), slot_flags=(FLAG_0, None))
            battle.sides[0].evolution_counts[0] = E.evolved_spell(card).dark_elixir_cost
            before = _ids(battle)
            _play(battle, card, 9000, 10000)
            _steps(battle, 10)
            self.assertEqual([u.row for u in _made(battle, before)], [row] * count, card)

    def test_a_battle_without_flags_plays_as_before(self):
        plain = Battle(decks=(KNIGHTS, KNIGHTS))
        evolving = Battle(decks=(KNIGHTS, KNIGHTS), slot_flags=([0] * 8, [0] * 8))
        for battle in (plain, evolving):
            for _ in range(3):
                _play(battle, "Knight", 9000, 10000)
            _steps(battle, 60)
        self.assertEqual([(u.row, u.entity.x, u.entity.y, u.hp.hit_points if u.hp else 0)
                          for u in plain.units],
                         [(u.row, u.entity.x, u.entity.y, u.hp.hit_points if u.hp else 0)
                          for u in evolving.units])


class EvolvedMirrorTest(unittest.TestCase):
    """The evolved Mirror (Mirror_EV1, 2 cycles; MIRROR_EVO_LEVEL_OFFSET 1)."""

    DECK = ("Knight", "Mirror") * 4

    def _knight_then_mirror(self, battle):
        _play(battle, "Knight", 9000, 10000, slots=(0, 1, 2, 3))
        before = _ids(battle)
        _hand(battle)
        battle.sides[0].elixir = 100000
        self.assertTrue(battle.play_card(0, "Mirror", 9000, 10000))
        spent = 100000 - battle.sides[0].elixir
        battle.step()
        return _made(battle, before)[0], spent

    def test_the_third_mirror_repeats_the_knight_evolved_one_level_up(self):
        battle = Battle(decks=(self.DECK, self.DECK),
                                 slot_flags=([0, EVOLUTION_SLOT] + [0] * 6, None))
        seen = []
        for _ in range(3):
            body, spent = self._knight_then_mirror(battle)
            seen.append((body.row, body.level, body.hp.maximum, spent,
                         battle.sides[0].evolution_count(1)))
        self.assertEqual(seen, [("Knight", 12, 1938, 40000, 1),
                                ("Knight", 12, 1938, 40000, 2),
                                ("Knight_EV1", 12, 1938, 40000, 0)])
        self.assertEqual(battle.evolution.plays[-1].spell, "Mirror_EV1")

    def test_a_plain_mirror_after_an_evolved_play_repeats_the_plain_card(self):
        battle = Battle(decks=(self.DECK, self.DECK),
                                 slot_flags=([EVOLUTION_SLOT] + [0] * 7, None))
        battle.sides[0].evolution_counts[0] = 2
        before = _ids(battle)
        _play(battle, "Knight", 9000, 10000)
        self.assertEqual(_made(battle, before)[0].row, "Knight_EV1")
        before = _ids(battle)
        _play(battle, "Mirror", 9000, 10000)
        self.assertEqual(_made(battle, before)[0].row, "Knight")

    def test_an_evolved_mirror_of_a_card_without_an_evolution_plays_it_plainly(self):
        deck = ("Fireball", "Mirror") * 4
        battle = Battle(decks=(deck, deck),
                                 slot_flags=([0, EVOLUTION_SLOT] + [0] * 6, None))
        battle.sides[0].evolution_counts[1] = 2
        _play(battle, "Fireball", 9000, 20000)
        _hand(battle)
        battle.sides[0].elixir = 100000
        self.assertTrue(battle.play_card(0, "Mirror", 9000, 20000))
        self.assertEqual(100000 - battle.sides[0].elixir, 50000)
        self.assertEqual(battle.sides[0].evolution_count(1), 0)


# -- the cheap evolutions' effects ------------------------------------------------------

class EvoKnightTest(unittest.TestCase):
    """Knight_EV1: Knight_Fortify_EV1 (DamageReduction 60) while not attacking."""

    def _hit(self, unit, amount):
        before = unit.hp.hit_points
        DamageApplication.damage(unit.hp, amount, 0, 0, 0, UnitDamageQueries(unit, None, 0))
        return before - unit.hp.hit_points

    def test_a_fresh_evolved_knight_takes_40_percent(self):
        battle = Battle()
        evolved = _spawn(battle, 0, "Knight_EV1", 9000, 10000)
        plain = _spawn(battle, 0, "Knight", 6000, 10000)
        self.assertEqual(self._hit(evolved, 202), 80)   # 202 * 40 // 100
        self.assertEqual(self._hit(plain, 202), 202)
        self.assertEqual(self._hit(evolved, 1), 1)      # floored at 1

    def test_the_first_landed_hit_drops_the_reduction_and_leaving_combat_restores_it(self):
        battle = Battle()
        enemy = _spawn(battle, 1, "Knight", 9000, 14500)   # the lower id hits first
        evolved = _spawn(battle, 0, "Knight_EV1", 9000, 13000)
        losses = []
        last = evolved.hp.hit_points
        for _ in range(600):
            battle.step()
            if evolved.hp.hit_points != last:
                losses.append(last - evolved.hp.hit_points)
                last = evolved.hp.hit_points
            if enemy.dead:
                break
        # The two knights' first hits land on one tick; the enemy's, visited first, still
        # meets the reduction (the wind-up is not an attack that removes it). From then on
        # the evolved knight is attacking and takes the full 202.
        self.assertEqual(losses[0], 80)
        self.assertEqual(set(losses[1:]), {202})
        self.assertTrue(enemy.dead)
        self.assertFalse(battle.evolution.state(evolved)["nab_on"])
        _steps(battle, 2)
        self.assertNotEqual(evolved.entity.state, S.ATTACKING)
        self.assertTrue(battle.evolution.state(evolved)["nab_on"])


class EvoBarbariansTest(unittest.TestCase):
    """Barbarian_EV1: each hit applies Barbarian_EVO_Rage (130% speed and hit speed, 5 s)."""

    def test_a_hit_gives_30_percent_speed_for_5_seconds(self):
        battle = Battle()
        victim = _spawn(battle, 1, "Skeleton", 9000, 14500)
        barbarian = _spawn(battle, 0, "Barbarian_EV1", 9000, 13500)
        for _ in range(200):
            battle.step()
            if victim.dead:
                break
        hit_ms = battle.time_ms - 50     # the tick that just ran
        self.assertIn("Barbarian_EVO_Rage", barbarian.status_buffs)
        self.assertEqual(barbarian.status_buffs["Barbarian_EVO_Rage"],
                         (hit_ms + 5000, 1.3, 1.3))
        self.assertEqual(barbarian.status_multiplier(), 1.3)
        self.assertEqual(barbarian.attack_multiplier(), 1.3)
        while battle.time_ms < hit_ms + 5000:
            battle.step()
        self.assertEqual(barbarian.status_multiplier(), 1.0)

    def test_a_plain_barbarian_gets_nothing(self):
        battle = Battle()
        victim = _spawn(battle, 1, "Skeleton", 9000, 14500)
        barbarian = _spawn(battle, 0, "Barbarian", 9000, 13500)
        for _ in range(200):
            battle.step()
            if victim.dead:
                break
        self.assertTrue(victim.dead)
        self.assertEqual(barbarian.status_buffs, {})


class EvoBatsTest(unittest.TestCase):
    """Bat_EV1: HP 150% (122 at L11); each hit heals 38 at +500 and +1000 ms (BatsEV1_Heal
    HealPerSecond 30 base -> 76 at L11, HitFrequency 500, 1000 ms), overheal to 200%."""

    def test_the_evolved_bat_has_150_percent_hit_points(self):
        battle = Battle()
        self.assertEqual(_spawn(battle, 0, "Bat_EV1", 9000, 10000).hp.maximum, 122)
        self.assertEqual(_spawn(battle, 0, "Bat", 9000, 11000).hp.maximum, 81)

    def test_a_hit_heals_twice_over_the_maximum(self):
        battle = Battle()
        enemy = _spawn(battle, 1, "Knight", 9000, 14500)     # cannot hit a flyer
        bat = _spawn(battle, 0, "Bat_EV1", 9000, 13500)
        last = enemy.hp.hit_points
        for _ in range(200):
            battle.step()
            if enemy.hp.hit_points != last:
                break
        self.assertEqual(last - enemy.hp.hit_points, 81)
        seen = []
        for _ in range(23):
            battle.step()
            seen.append(bat.hp.hit_points)
        # Ticks +1..+23 after the hit: the heal lands on the 10th and 20th buff visit.
        self.assertEqual(seen[:9], [122] * 9)
        self.assertEqual(seen[9:19], [160] * 10)
        self.assertEqual(seen[19:], [198] * 4)
        _steps(battle, 100)
        self.assertEqual(bat.hp.hit_points, 244)      # 122 * 200 // 100
        self.assertEqual(bat.hp.maximum, 122)


class EvoSkeletonsTest(unittest.TestCase):
    """Skeleton_EV1: each hit spawns one more Skeleton_EV1 in front (SkeletonDuplication_EV1,
    SpawnLimit 1), the play's group capped at GroupMaxSize 8."""

    def _target(self, battle):
        cannon = _spawn(battle, 1, "Cannon", 9000, 15500)
        return _passive(cannon, 1000000)

    def test_the_group_grows_to_eight_and_no_further(self):
        battle = Battle()
        self._target(battle)
        for x in (8500, 9000, 9500):
            battle._spawn(0, "Skeleton_EV1", x, 13500)
        counts = []
        for _ in range(300):
            battle.step()
            counts.append(len(_units(battle, "Skeleton_EV1", 0)))
        self.assertEqual(counts[0], 3)
        self.assertEqual(max(counts), 8)
        self.assertEqual(counts[-1], 8)

    def test_the_child_stands_in_front_on_the_tick_after_the_hit(self):
        battle = Battle()
        cannon = self._target(battle)
        skeleton = _spawn(battle, 0, "Skeleton_EV1", 9000, 13500)
        last = cannon.hp.hit_points
        for _ in range(200):
            battle.step()
            if cannon.hp.hit_points != last:
                break
        self.assertEqual(len(_units(battle, "Skeleton_EV1")), 1)
        at = (skeleton.entity.x, skeleton.entity.y)
        battle.step()
        children = [u for u in _units(battle, "Skeleton_EV1") if u is not skeleton]
        self.assertEqual(len(children), 1)
        self.assertEqual((children[0].entity.x, children[0].entity.y), (at[0], at[1] + 1000))
        self.assertEqual(children[0].card, "Skeleton")
        self.assertEqual(children[0].hp.maximum, 81)

    def test_plain_skeletons_do_not_multiply(self):
        battle = Battle()
        self._target(battle)
        for x in (8500, 9000, 9500):
            battle._spawn(0, "Skeleton", x, 13500)
        _steps(battle, 200)
        self.assertEqual(len([u for u in battle.units if u.card == "Skeleton"]), 3)


class EvoMortarTest(unittest.TestCase):
    """Mortar_EV1: MortarProjectile_EV1 spawns a Goblin at its impact (deploy 500 ms)."""

    def _goblins(self, row):
        battle = Battle()
        target = _passive(_spawn(battle, 1, "Cannon", 9000, 21500), 1000000)
        _spawn(battle, 0, row, 9000, 12500)
        impacts = []
        original = battle._impact

        def spy(projectile):
            queued = len(battle.pending_spawns)
            original(projectile)
            impacts.append((battle.tick, projectile.name, projectile.x, projectile.y,
                            battle.pending_spawns[queued:]))

        battle._impact = spy
        first = None
        for _ in range(400):
            battle.step()
            goblins = [u for u in battle.units if u.card == "Goblin" and u.side == 0]
            if goblins and first is None:
                goblin = goblins[0]
                first = (battle.tick, goblin.hp.maximum, goblin.deploy_countdown,
                         goblin.entity.state)
        return battle, target, impacts, first

    def test_each_shell_leaves_a_goblin_where_it_lands(self):
        battle, _, impacts, first = self._goblins("Mortar_EV1")
        shells = [i for i in impacts if i[1] == "MortarProjectile_EV1"]
        self.assertGreaterEqual(len(shells), 2)
        tick, name, x, y, queued = shells[0]
        # One Goblin on the landing point, at the mortar's level, deploying 500 ms.
        self.assertEqual(queued, [(tick * 50, 0, "Goblin", x, y, 11, 0, 500)])
        for shell in shells:
            self.assertEqual([entry[2] for entry in shell[4]], ["Goblin"])
        # Made by the next tick's spawn pass (the first visit after it is one deploy step).
        self.assertEqual(first, (tick + 2, 202, 450, S.DEPLOYING))

    def test_a_plain_mortar_leaves_none(self):
        _, _, impacts, first = self._goblins("Mortar")
        self.assertTrue([i for i in impacts if i[1] == "MortarProjectile"])
        self.assertIsNone(first)


class EvoBomberTest(unittest.TestCase):
    """Bomber_EV1: BombSkeletonProjectile_EV1 (SpawnChain 2) bounces twice, 3000 further along
    the line it came each time; every landing deals 212 (83 base) in radius 1500."""

    def _run(self, row):
        battle = Battle()
        first = _passive(_spawn(battle, 1, "Cannon", 9000, 16500), 1000000)
        second = _passive(_spawn(battle, 1, "Cannon", 9000, 19500), 1000000)
        third = _passive(_spawn(battle, 1, "Cannon", 9000, 22500), 1000000)
        _spawn(battle, 0, row, 9000, 13000)
        landings = []
        original = battle._impact

        def spy(projectile):
            hit = [c.hp.hit_points for c in (first, second, third)]
            original(projectile)
            lost = [h - c.hp.hit_points for h, c in zip(hit, (first, second, third))]
            if projectile.owner is not None and projectile.owner.card == "Bomber":
                landings.append((projectile.name, projectile.x, projectile.y,
                                 projectile.damage, lost))

        battle._impact = spy
        for _ in range(200):
            battle.step()
            if len(landings) >= 3:
                break
        return landings

    def test_the_bomb_lands_three_times_3000_apart(self):
        landings = self._run("Bomber_EV1")[:3]
        self.assertEqual([name for name, *_ in landings],
                         ["BombSkeletonProjectile_EV1", "BombSkeletonProjectile_2_EV1",
                          "BombSkeletonProjectile_2_EV1"])
        x0, y0 = landings[0][1], landings[0][2]
        self.assertEqual([(x, y) for _, x, y, _, _ in landings],
                         [(x0, y0), (x0, y0 + 3000), (x0, y0 + 6000)])
        self.assertEqual([damage for *_, damage, _ in landings], [212, 212, 212])
        self.assertEqual([lost for *_, lost in landings],
                         [[212, 0, 0], [0, 212, 0], [0, 0, 212]])

    def test_a_plain_bomb_does_not_bounce(self):
        landings = self._run("Bomber")
        self.assertEqual({name for name, *_ in landings}, {"BombSkeletonProjectile"})


class EvoArchersTest(unittest.TestCase):
    """Archer_EV1: range 6000; a target beyond 4500 (edge to edge) takes the power shot,
    Archer_EV1_ArrowDoubleDamage at 125% (140 at L11 against 112)."""

    def _first_hits(self, row, target_y, count=2):
        battle = Battle()
        cannon = _passive(_spawn(battle, 1, "Cannon", 9000, target_y), 1000000)
        archer = _spawn(battle, 0, row, 9000, 12000)
        hits = []
        last = cannon.hp.hit_points
        for _ in range(400):
            battle.step()
            if cannon.hp.hit_points != last:
                hits.append((last - cannon.hp.hit_points, _distance(archer, cannon)))
                last = cannon.hp.hit_points
                if len(hits) == count:
                    break
        return archer, hits

    def test_the_evolved_archer_reaches_6000(self):
        battle = Battle()
        evolved = _spawn(battle, 0, "Archer_EV1", 9000, 12000)
        plain = _spawn(battle, 0, "Archer", 6000, 12000)
        self.assertEqual((evolved.config.range, evolved.config.sight_range), (6000, 6600))
        self.assertEqual((plain.config.range, plain.config.sight_range), (5000, 5500))
        self.assertEqual(evolved.hp.maximum, plain.hp.maximum)

    def test_a_far_target_takes_power_shots(self):
        _, hits = self._first_hits("Archer_EV1", 19000)
        for damage, distance in hits:
            self.assertGreater(distance, 4500 + 500 + 600)
            self.assertEqual(damage, 140)

    def test_a_near_target_takes_normal_shots(self):
        _, hits = self._first_hits("Archer_EV1", 14500)
        self.assertEqual([damage for damage, _ in hits], [112, 112])

    def test_a_plain_archer_never_power_shots(self):
        _, hits = self._first_hits("Archer", 19000)
        self.assertEqual([damage for damage, _ in hits], [112, 112])


class EvoRoyalGiantTest(unittest.TestCase):
    """RoyalGiant_EV1: each shot spawns EvoRoyalGiantPush_EV1 at the giant: on the next tick
    enemy ground troops within 3000 take 81 (32 base) and are pushed 1000 away."""

    def _run(self, row, shots=2):
        """A giant in range of a passive cannon and a stunned enemy Knight 1500 to its
        side; per giant shot: (launch tick, the Knight's HP and distance before the shot's
        tick, and after the tick that follows it, the cannon's HP lost)."""
        battle = Battle()
        # Out of the princess towers' reach, so only the giant touches the Knight.
        cannon = _passive(_spawn(battle, 1, "Cannon", 9000, 19500), 1000000)
        giant = _spawn(battle, 0, row, 9000, 13800)
        knight = _passive(_spawn(battle, 1, "Knight", 10500, 13800))
        launched = []
        original = battle.launch_projectile

        def spy(unit, target):
            if unit is giant:
                launched.append(battle.tick)
            return original(unit, target)

        battle.launch_projectile = spy
        seen = []
        for _ in range(400):
            count = len(launched)
            before = (knight.hp.hit_points, _distance(giant, knight))
            battle.step()
            if len(launched) > count:
                battle.step()
                after = (knight.hp.hit_points, _distance(giant, knight))
                seen.append((launched[-1], before, after))
                if len(seen) == shots:
                    break
        return seen, cannon

    def test_a_shot_pushes_and_damages_a_nearby_enemy_troop(self):
        seen, cannon = self._run("RoyalGiant_EV1")
        self.assertEqual(len(seen), 2)
        for _, before, after in seen:
            self.assertEqual(before[0] - after[0], 81)       # 32 base at level 11
            self.assertEqual(after[1] - before[1], 1000)     # Pushback 1000 from the giant
        # The cannon, a building, takes the shot (RoyalGiantProjectile_EV1, 120 base -> 307)
        # and nothing of the push.
        lost = cannon.hp.maximum - cannon.hp.hit_points
        self.assertTrue(lost >= 307 and lost % 307 == 0, lost)

    def test_a_plain_royal_giant_pushes_nothing(self):
        seen, _ = self._run("RoyalGiant")
        self.assertEqual(len(seen), 2)
        for _, before, after in seen:
            self.assertEqual(before, after)


# -- the bridge: play lines carry evolved: true (docs/CONTRACT.md) ---------------------

class LiveEvolutionsTest(unittest.TestCase):
    """Every live evolution, played from a flagged deck slot in a plain Battle, is the
    registered evolution's play: its bodies carry it (their hooks are dispatched by the
    battle) or, for an evolved spell, its cast does more than the plain one."""

    SPELLS = ("GoblinBarrel", "Snowball", "Zap")

    def _play(self, card, evolved, ticks=200):
        spell = E.EVOLVED_SPELLS[card]
        if card == "Mirror":
            deck, index = ("Knight", "Mirror") * 4, 1
        else:
            deck, index = (card,) * 8, 0
        flags = [0] * 8
        flags[index] = EVOLUTION_SLOT
        battle = Battle(decks=(deck, KNIGHTS), slot_flags=(flags, None))
        side = battle.sides[0]
        if card == "Mirror":
            _play(battle, "Knight", 9000, 10000)
        if evolved:
            side.evolution_counts[index] = spell.dark_elixir_cost
        knights = []
        for dx in (-2500, 0, 2500):
            knights.append(_spawn(battle, 1, "Knight", 9000 + dx, 20000))
            knights[-1].wait_countdown = 10 ** 6
            knights[-1].entity.state = S.WAITING_TO_DEPLOY
        point = (9000, 20000) if card in self.SPELLS else (9000, 10000)
        _hand(battle)
        side.elixir = 100000
        self.assertTrue(battle.play_card(0, card, *point), card)
        bodies = set()
        for _ in range(ticks):
            battle.step()
            bodies.update(u.row for u in battle.units if u.evolution is not None)
        lost = sum(k.hp.maximum - (0 if k.dead else k.hp.hit_points) for k in knights)
        return battle, bodies, lost

    def test_every_evolution_is_live_in_a_plain_battle(self):
        for card in sorted(E.EVOLVED_SPELLS):
            with self.subTest(card=card):
                battle, bodies, lost = self._play(card, True)
                self.assertEqual([(p.evolved, p.modelled) for p in battle.evolution.plays][-1:],
                                 [(True, True)])
                if card in self.SPELLS:
                    _, _, plain = self._play(card, False)
                    self.assertGreater(lost, plain)
                else:
                    self.assertTrue(bodies, card)

    def _musketeer_shots(self, enemy_at, x=9000, ticks=240):
        """An evolved Musketeer played at (x, 8000); the shots she launches, as
        (time, projectile, damage, speed, her distance to its target, -, target view)."""
        deck = ("Musketeer",) * 8
        battle = Battle(decks=(deck, KNIGHTS), slot_flags=(FLAG_0, None))
        battle.sides[0].evolution_counts[0] = 2
        enemy = _spawn(battle, 1, "Knight", *enemy_at) if enemy_at else None
        _hand(battle)
        battle.sides[0].elixir = 100000
        self.assertTrue(battle.play_card(0, "Musketeer", x, 8000))
        seen, shots, musketeer = set(), [], None
        for _ in range(ticks):
            battle.step()
            if musketeer is None:
                musketeer = next((u for u in battle.units if u.evolution is not None), None)
            for p in battle.projectiles:
                if p.owner is musketeer and p.id not in seen:
                    seen.add(p.id)
                    view = p.target
                    shots.append((battle.time_ms, p.name, p.damage, p.speed,
                                  isqrt(guarded_sum_of_squares(view.x() - musketeer.entity.x,
                                                                view.y() - musketeer.entity.y)),
                                  view.entity.kind if hasattr(view.entity, "kind") else None,
                                  view))
        return battle, musketeer, enemy, shots

    def test_the_evolved_musketeer_snipes_three_rounds_at_180_percent(self):
        # Real game (16.635.8 Musketeer_EV1 rows; fandom "Long Shot", S Nov 2024): three
        # shots at an enemy in her lane up to 30 tiles away, 392 at level 11 (180% of the
        # 218 shot), then her normal 218 shots at her 6-tile range.
        from crsim.evolutions import musketeer as evo
        battle, musketeer, knight, shots = self._musketeer_shots((9000, 20000))
        snipes = [s for s in shots if s[1] == evo.SNIPE_PROJECTILE]
        self.assertEqual(len(snipes), 3)
        # 180% of the shipped 85 is 153 on the Common curve: 391 (Supercell's note of
        # Nov 2024 says 392; recorded games of Nov 2026 show the 85, PRO_REPLAY_CHECK.md).
        self.assertEqual({(s[2], s[3]) for s in snipes}, {(391, 2650)})
        self.assertTrue(all(s[6] is knight.view for s in snipes))
        # Far beyond her 6000 row range (+ radii): the snipe entry's range made the shot.
        self.assertGreater(min(s[4] for s in snipes), 6000 + 500 + 500)
        self.assertEqual(shots[0][1], evo.SNIPE_PROJECTILE)
        normal = shots[len(snipes):]
        self.assertTrue(normal)
        self.assertEqual({(s[1], s[2]) for s in normal}, {("MusketeerProjectile", 217)})
        state = evo._state(musketeer)
        self.assertEqual((state["rounds"], state["shots"], state["finished"]), (0, 3, True))
        self.assertEqual(musketeer.target.attack_sequence_index, evo.NORMAL)
        from crsim.targeting import AttackRange
        self.assertEqual(AttackRange.attack_range(musketeer.target), 6000 + 500)

    def test_the_snipe_never_targets_a_crown_tower(self):
        # SnipeTargetFilter default_targets_no_towers: in the left lane under side 1's
        # princess tower (3500, 25500), 17500 away, with no troop to snipe, she walks and
        # shoots the tower with her normal shot only.
        from crsim.evolutions import musketeer as evo
        battle, musketeer, _, shots = self._musketeer_shots(None, x=3500, ticks=400)
        self.assertTrue(shots)
        self.assertEqual({s[1] for s in shots}, {"MusketeerProjectile"})
        self.assertTrue(all(s[4] <= 6000 + 500 + 1000 for s in shots))
        self.assertEqual(evo._state(musketeer)["shots"], 0)

    def test_a_plain_musketeer_keeps_its_one_entry_config(self):
        # Zero cost: only the evolved body carries the two-entry attack sequence.
        battle = Battle(decks=(("Musketeer",) * 8, KNIGHTS))
        plain = _spawn(battle, 0, "Musketeer", 9000, 8000)
        self.assertEqual(plain.target.config.attack_sequence_length, 1)
        battle, musketeer, _, _ = self._musketeer_shots(None, ticks=2)
        self.assertEqual(musketeer.target.config.attack_sequence_length, 2)


class BridgeEvolvedPlayTest(unittest.TestCase):

    def test_note_played_card_marks_the_evolved_play(self):
        from crsim.bridge import Bridge
        bridge = Bridge(decks=(KNIGHTS, KNIGHTS), slot_flags=(FLAG_0, None))
        flags = []
        for _ in range(4):
            _hand(bridge.battle)
            bridge.battle.sides[0].elixir = 100000
            self.assertTrue(bridge.note_played_card(0, "Knight"))
            flags.append(bridge._log[-1].get("evolved", False))
        # Two cycles: the third play is the evolved one; the others carry no key.
        self.assertEqual(flags, [False, False, True, False])
        self.assertEqual(bridge._log[2]["card"], "Knight")

    def test_the_fold_injects_the_evolved_row_and_refuses_a_non_bool(self):
        from crsim.bridge import replay_from_seed
        line = {"tick": 0, "team": 0, "card": "Knight", "tile": (9000, 10000), "evolved": True}
        bridge = replay_from_seed([line], decks=(KNIGHTS, KNIGHTS))
        knight = [u for u in bridge.battle.units if u.card == "Knight"][0]
        self.assertEqual((knight.row, knight.evolved), ("Knight_EV1", True))
        self.assertIs(knight.evolution, E.registered("Knight"))
        self.assertEqual(knight.hp.maximum, 1766)
        plain = replay_from_seed([dict(line, evolved=False)], decks=(KNIGHTS, KNIGHTS))
        self.assertEqual([u.row for u in plain.battle.units if u.card == "Knight"], ["Knight"])
        with self.assertRaises(ValueError):
            replay_from_seed([dict(line, evolved="yes")], decks=(KNIGHTS, KNIGHTS))
        # A fork keeps the registered evolution, not a copy of it.
        clone = bridge.fork()
        twin = [u for u in clone.battle.units if u.card == "Knight"][0]
        self.assertIs(twin.evolution, E.registered("Knight"))
        self.assertIs(clone.battle.evolution.battle, clone.battle)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
