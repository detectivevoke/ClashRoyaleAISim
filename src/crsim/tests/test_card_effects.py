"""Void, Vines, Goblin Curse, Spirit Empress, Ronin, Minion Giant, Mirror and event-only
cards against the real game.

The rules live in crsim/card_effects.py and battle.py calls them through the hooks in
the development notes, so every battle here is a plain Battle. Levels are 11; every expected number
is the shipped 16.635.8 row scaled by the engine's rule and is the number the wiki shows.
"""

import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import card_effects
from crsim.battle import Battle
from crsim.card_data_all import CARDS, cost, resolve
from crsim.battle import _omitted_from_opening
from crsim.match_side import MatchCard
from crsim.deck_shuffle import order as deck_order
from crsim.match_side import SCALE

PINNED = 10 ** 9


def _battle(deck0, deck1=("Knight",) * 8):
    battle = Battle(decks=(tuple(deck0), tuple(deck1)), levels=(11, 11), king_levels=(11, 11))
    return battle, battle.card_effects


def _put(battle, side, card, x, y, pin=False):
    battle._spawn(side, card, x, y, level=11, deploy_ms=0)
    unit = battle.units[-1]
    if pin:
        unit.stun_until_ms = PINNED
    return unit


def _cast(battle, card, x, y, elixir=10):
    side = battle.sides[0]
    side.elixir = elixir * SCALE
    side.hand.slots[0] = battle._deck_index(0, card)
    assert battle.play_card(0, card, x, y), card
    return battle.time_ms


def _run_until(battle, ms, watch=()):
    """Steps to ``ms``; returns each watched unit's (time, hp lost) drops."""
    drops = {unit.id: [] for unit in watch}
    last = {unit.id: unit.hp.hit_points for unit in watch}
    while battle.time_ms < ms:
        now = battle.time_ms
        battle.step()
        for unit in watch:
            hp = unit.hp.hit_points
            if hp != last[unit.id]:
                drops[unit.id].append((now, last[unit.id] - hp))
                last[unit.id] = hp
    return drops


class VoidTest(unittest.TestCase):
    """Wiki Void level 11: 696 / 307 / 153 a hit by target count, crown 97 / 51 / 35, 3 hits."""

    def test_a_lone_troop_takes_three_696_strikes(self):
        battle, _ = _battle(("DarkMagic",) * 8)
        golem = _put(battle, 1, "Golem", 9000, 21000, pin=True)
        start = _cast(battle, "DarkMagic", 9000, 21000)
        self.assertEqual(battle.sides[0].whole_elixir(), 10 - 5)
        drops = _run_until(battle, start + 5000, [golem])[golem.id]
        self.assertEqual([amount for _, amount in drops], [696, 696, 696])
        # The cast is taken on the next tick; strikes at +1500/2500/3500, each hit 100 ms on.
        cast = start
        self.assertEqual([t - cast for t, _ in drops], [1600, 2600, 3600])

    def test_two_to_four_targets_take_307_each(self):
        battle, _ = _battle(("DarkMagic",) * 8)
        knights = [_put(battle, 1, "Knight", 9000 + dx, 21000, pin=True)
                   for dx in (-1200, 0, 1200)]
        start = _cast(battle, "DarkMagic", 9000, 21000)
        drops = _run_until(battle, start + 5000, knights)
        for knight in knights:
            self.assertEqual([a for _, a in drops[knight.id]], [307, 307, 307])

    def test_five_or_more_targets_take_153_each(self):
        battle, _ = _battle(("DarkMagic",) * 8)
        knights = [_put(battle, 1, "Knight", 9000 + dx, 21000 + dy, pin=True)
                   for dx, dy in ((-1200, 0), (0, 0), (1200, 0), (0, 1200), (0, -1200))]
        start = _cast(battle, "DarkMagic", 9000, 21000)
        drops = _run_until(battle, start + 5000, knights)
        for knight in knights:
            self.assertEqual([a for _, a in drops[knight.id]], [153, 153, 153])

    def test_a_lone_princess_tower_takes_97_a_strike(self):
        battle, _ = _battle(("DarkMagic",) * 8)
        tower = next(u for u in battle.units if u.side == 1 and u.slot == "left")
        start = _cast(battle, "DarkMagic", 3500, 25500)
        drops = _run_until(battle, start + 5000, [tower])[tower.id]
        # Wiki Cards table: Void crown damage 291 at level 11.
        self.assertEqual([a for _, a in drops], [97, 97, 97])

    def test_tiers(self):
        self.assertEqual([card_effects.void_tier(n) for n in (1, 2, 4, 5, 9)],
                         [(272, 38), (120, 20), (120, 20), (60, 14), (60, 14)])


class VinesTest(unittest.TestCase):
    """Vines: the 3 biggest enemies at 900/1150/1400 ms, 2.0 s hold, 153 x 2 (crown 35 x 2)."""

    def test_picks_by_hit_points_at_the_three_pick_times(self):
        battle, effects = _battle(("Vines",) * 8)
        # Listed lowest hit points first, so the order is the score's, not the ids'.
        skeleton = _put(battle, 1, "Skeleton", 10000, 21000, pin=True)
        knight = _put(battle, 1, "Knight", 9000, 21000, pin=True)
        golem = _put(battle, 1, "Golem", 8000, 21000, pin=True)
        picked = []
        snare = effects.snare

        def record(unit, level, attacker):
            picked.append((unit.id, battle.time_ms))
            return snare(unit, level, attacker)

        effects.snare = record
        start = _cast(battle, "Vines", 9000, 21000)
        self.assertEqual(battle.sides[0].whole_elixir(), 10 - 3)
        _run_until(battle, start + 1600)
        self.assertEqual([(i, t - start) for i, t in picked],
                         [(golem.id, 900), (knight.id, 1150), (skeleton.id, 1400)])

    def test_a_held_troop_neither_moves_nor_attacks_and_takes_two_hits(self):
        battle, _ = _battle(("Vines",) * 8)
        # On the caster's side of the river, out of the enemy towers' reach.
        golem = _put(battle, 0, "Golem", 9000, 12000, pin=True)
        knight = _put(battle, 1, "Knight", 9000, 13600)
        _run_until(battle, 3000)
        self.assertLess(golem.hp.hit_points, golem.hp.maximum, "the Knight fights the Golem")
        start = _cast(battle, "Vines", knight.entity.x, knight.entity.y)
        _run_until(battle, start + 900 + 50)
        position = (knight.entity.x, knight.entity.y)
        golem_hp = golem.hp.hit_points
        knight_hp = knight.hp.hit_points
        _run_until(battle, start + 900 + 1950)
        self.assertEqual((knight.entity.x, knight.entity.y), position)
        self.assertEqual(golem.hp.hit_points, golem_hp)
        _run_until(battle, start + 900 + 2050)
        self.assertEqual(knight_hp - knight.hp.hit_points, 2 * 153)
        _run_until(battle, start + 900 + 4000)
        self.assertLess(golem.hp.hit_points, golem_hp, "the Knight attacks again after 2 s")

    def test_a_held_baby_dragon_can_be_hit_by_a_knight(self):
        battle, effects = _battle(("Vines",) * 8)
        dragon = _put(battle, 1, "BabyDragon", 9000, 21000, pin=True)
        self.assertTrue(dragon.entity.air)
        start = _cast(battle, "Vines", 9000, 21000)
        _run_until(battle, start + 950)
        self.assertFalse(dragon.entity.air)
        knight = _put(battle, 0, "Knight", 9000, 19900)
        drops = _run_until(battle, start + 900 + 1950, [dragon])[dragon.id]
        self.assertIn(202, [a for _, a in drops], "a Knight hit (202) lands on the held dragon")
        _run_until(battle, start + 900 + 2100)
        self.assertTrue(dragon.entity.air)
        self.assertEqual(dragon.entity.z, CARDS["BabyDragon"]["flying_height"])
        del knight

    def test_a_lone_princess_tower_takes_35_twice(self):
        battle, _ = _battle(("Vines",) * 8)
        tower = next(u for u in battle.units if u.side == 1 and u.slot == "left")
        start = _cast(battle, "Vines", 3500, 25500)
        drops = _run_until(battle, start + 4000, [tower])[tower.id]
        self.assertEqual([a for _, a in drops], [35, 35])
        self.assertEqual([t - start for t, _ in drops], [1900, 2900])


class GoblinCurseTest(unittest.TestCase):
    """Goblin Curse: 35/s for 6 s (crown 10/s), -15% speed, a cursed troop's death a Goblin."""

    def test_a_troop_under_the_curse_takes_210_and_is_slowed(self):
        battle, effects = _battle(("GoblinCurse",) * 8)
        knight = _put(battle, 1, "Knight", 9000, 21000, pin=True)
        start = _cast(battle, "GoblinCurse", 9000, 21000)
        self.assertEqual(battle.sides[0].whole_elixir(), 10 - 2)
        _run_until(battle, start + 500)
        self.assertAlmostEqual(knight.status_multiplier(), 0.85)
        self.assertTrue(effects.cursed(knight))
        drops = _run_until(battle, start + 8000, [knight])[knight.id]
        self.assertEqual([a for _, a in drops], [35] * 6)
        self.assertEqual(sum(a for _, a in drops), 210)
        self.assertEqual(knight.status_multiplier(), 1.0)
        self.assertFalse(effects.cursed(knight))

    def test_a_cursed_troop_that_dies_becomes_a_caster_goblin(self):
        battle, effects = _battle(("GoblinCurse",) * 8)
        skeleton = _put(battle, 1, "Skeleton", 9000, 21000, pin=True)
        start = _cast(battle, "GoblinCurse", 9000, 21000)
        _run_until(battle, start + 300)
        effects._hit(skeleton, 1000, battle.find_king(0))
        self.assertTrue(skeleton.dead)
        _run_until(battle, start + 500)
        goblins = [u for u in battle.units if u.row == "Goblin" and not u.dead]
        self.assertEqual(len(goblins), 1)
        goblin = goblins[0]
        self.assertEqual(goblin.side, 0)
        self.assertEqual(goblin.hp.maximum, 202)
        self.assertEqual((goblin.entity.x, goblin.entity.y), (9000, 21000))

    def test_an_ignoring_row_and_a_troop_outside_leave_no_goblin(self):
        battle, effects = _battle(("GoblinCurse",) * 8)
        golem = _put(battle, 1, "Golem", 9000, 21000, pin=True)
        outside = _put(battle, 1, "Skeleton", 9000, 25000, pin=True)
        start = _cast(battle, "GoblinCurse", 9000, 21000)
        drops = _run_until(battle, start + 1500, [golem])[golem.id]
        self.assertEqual([a for _, a in drops], [35], "Golem still takes the damage buff")
        self.assertIn("Golem", card_effects.GOBLIN_CURSE_IGNORERS)
        effects._hit(golem, golem.hp.hit_points, battle.find_king(0))
        effects._hit(outside, 1000, battle.find_king(0))
        _run_until(battle, start + 1700)
        self.assertFalse([u for u in battle.units if u.row == "Goblin"])

    def test_a_princess_tower_takes_10_a_second(self):
        battle, _ = _battle(("GoblinCurse",) * 8)
        tower = next(u for u in battle.units if u.side == 1 and u.slot == "left")
        start = _cast(battle, "GoblinCurse", 3500, 25500)
        drops = _run_until(battle, start + 8000, [tower])[tower.id]
        # Wiki Cards table: Goblin Curse crown damage 60 at level 11.
        self.assertEqual([a for _, a in drops], [10] * 6)
        self.assertFalse([u for u in battle.units if u.row == "Goblin"])

    def test_no_damage_amplification_in_the_live_data(self):
        # Neither BUFF.GoblinCurse nor BUFF.GoblinCurseDamage publishes a damage
        # multiplier in 16.635.8, and the wiki lists none: a cursed troop takes a
        # Knight's hit unchanged.
        self.assertEqual(card_effects.GOBLIN_CURSE_AMPLIFICATION_PERCENT, 0)
        battle, effects = _battle(("GoblinCurse",) * 8)
        target = _put(battle, 1, "Knight", 9000, 21000, pin=True)
        attacker = _put(battle, 0, "Knight", 3000, 12000, pin=True)
        start = _cast(battle, "GoblinCurse", 9000, 21000)
        _run_until(battle, start + 200)
        self.assertTrue(effects.cursed(target))
        self.assertEqual(effects.direct_hit(attacker, target, 202), 202)


class SpiritEmpressTest(unittest.TestCase):
    """At 6+ elixir the flying form for 6, otherwise the ground form for 3."""

    def _play(self, elixir, card="MergeMaiden"):
        battle, _ = _battle((card,) * 8)
        side = battle.sides[0]
        side.elixir = elixir * SCALE
        hand = list(side.hand.slots)
        played = battle.play_card(0, card, 9000, 8000)
        for _ in range(3):
            battle.step()
        bodies = [u for u in battle.units if u.side == 0 and u.kind == "troop"]
        return battle, played, bodies, hand

    def test_seven_elixir_plays_the_flying_form(self):
        battle, played, bodies, _ = self._play(7)
        self.assertTrue(played)
        self.assertEqual([u.row for u in bodies], ["MergeMaiden_Mounted"])
        self.assertTrue(bodies[0].entity.air)
        self.assertEqual(battle.sides[0].whole_elixir(), 1)

    def test_four_elixir_plays_the_ground_form(self):
        for card in ("MergeMaiden", "Spirit Empress"):
            battle, played, bodies, _ = self._play(4, card)
            self.assertTrue(played, card)
            self.assertEqual([u.row for u in bodies], ["MergeMaiden_Normal"], card)
            self.assertFalse(bodies[0].entity.air)
            self.assertEqual(battle.sides[0].whole_elixir(), 1)

    def test_two_elixir_is_refused(self):
        battle, played, bodies, hand = self._play(2)
        self.assertFalse(played)
        self.assertEqual(bodies, [])
        self.assertEqual(battle.sides[0].whole_elixir(), 2)

    def test_both_forms_have_1121_hit_points(self):
        for elixir in (7, 4):
            _, _, bodies, _ = self._play(elixir)
            self.assertEqual(bodies[0].hp.maximum, 1121)

    def test_option_order(self):
        self.assertEqual(card_effects.spirit_empress_option(10)[2], "MergeMaiden_Mounted")
        self.assertEqual(card_effects.spirit_empress_option(6)[2], "MergeMaiden_Mounted")
        self.assertEqual(card_effects.spirit_empress_option(5)[2], "MergeMaiden_Normal")
        self.assertEqual(card_effects.spirit_empress_option(1)[2], "MergeMaiden_Normal")


class RoninTest(unittest.TestCase):
    """Parry: once every 3.5 s an enemy melee hit deals 0, the attacker is stunned 500 ms at
    +50 ms and takes 2x the hit at +300 ms."""

    def _pair(self):
        battle, effects = _battle(("Ronin",) * 8)
        ronin = _put(battle, 0, "Ronin", 3000, 10000)
        knight = _put(battle, 1, "Knight", 15000, 22000)
        return battle, effects, ronin, knight

    def test_stats_and_cost(self):
        battle, _, ronin, _ = self._pair()
        self.assertEqual((ronin.hp.maximum, ronin.damage), (1779, 371))
        self.assertEqual(cost("Ronin"), 5)

    def test_a_knight_hit_is_parried_and_reflected(self):
        battle, effects, ronin, knight = self._pair()
        now = battle.time_ms
        self.assertEqual(effects.direct_hit(knight, ronin, 202), 0)
        drops = _run_until(battle, now + 600, [knight])[knight.id]
        self.assertEqual(drops, [(now + 300, 404)])
        self.assertEqual(knight.stun_until_ms, now + 50 + 500)
        self.assertEqual(ronin.hp.hit_points, ronin.hp.maximum)

    def test_a_second_hit_within_the_cooldown_lands(self):
        battle, effects, ronin, knight = self._pair()
        start = battle.time_ms
        self.assertEqual(effects.direct_hit(knight, ronin, 202), 0)
        _run_until(battle, start + 3450)
        self.assertEqual(effects.direct_hit(knight, ronin, 202), 202)
        _run_until(battle, start + 3500)
        self.assertEqual(effects.direct_hit(knight, ronin, 202), 0)

    def test_ranged_and_air_attackers_are_never_parried(self):
        battle, effects, ronin, _ = self._pair()
        musketeer = _put(battle, 1, "Musketeer", 15000, 24000)
        minion = _put(battle, 1, "Minion", 3000, 24000)
        self.assertEqual(effects.direct_hit(musketeer, ronin, 100), 100)
        self.assertEqual(effects.direct_hit(minion, ronin, 100), 100)
        self.assertEqual(effects.parry_ready_ms.get(ronin.id, 0), 0)

    def test_a_stunned_ronin_does_not_parry(self):
        battle, effects, ronin, knight = self._pair()
        ronin.stun_until_ms = battle.time_ms + 1000
        self.assertEqual(effects.direct_hit(knight, ronin, 202), 202)

    def test_in_a_real_fight_the_first_knight_hit_is_parried(self):
        battle, effects = _battle(("Ronin",) * 8)
        ronin = _put(battle, 0, "Ronin", 9000, 12000)
        knight = _put(battle, 1, "Knight", 9000, 13600)
        drops = _run_until(battle, 4000, [ronin, knight])
        reflected = [t for t, a in drops[knight.id] if a == 404]
        self.assertTrue(reflected, drops[knight.id])
        first_ronin_loss = drops[ronin.id][0][0] if drops[ronin.id] else 10 ** 9
        self.assertGreater(first_ronin_loss, reflected[0])


class MinionGiantTest(unittest.TestCase):
    """Minion Giant: 4 elixir, 1817 HP, flying, buildings only, 153 a shot every 1.7 s."""

    def test_row_cost_and_stats(self):
        self.assertEqual(cost("MinionGiant"), 4)
        row = CARDS["MinionGiant"]
        self.assertTrue(row["target_only_buildings"])
        self.assertEqual(row["flying_height"], 3000)
        self.assertEqual(row["hit_speed"], 1700)
        battle, _ = _battle(("MinionGiant",) * 8)
        giant = _put(battle, 0, "MinionGiant", 3500, 20000)
        self.assertEqual(giant.hp.maximum, 1817)
        self.assertTrue(giant.entity.air)

    def test_plays_for_four_and_shoots_the_tower_for_153(self):
        battle, _ = _battle(("MinionGiant",) * 8)
        start = _cast(battle, "MinionGiant", 3500, 14000)
        self.assertEqual(battle.sides[0].whole_elixir(), 10 - 4)
        # Enemy troops nearby are ignored: TargetOnlyBuildings.
        _put(battle, 1, "Knight", 3500, 17500, pin=True)
        tower = next(u for u in battle.units if u.side == 1 and u.slot == "left")
        drops = _run_until(battle, start + 25000, [tower])[tower.id]
        shots = [(t, a) for t, a in drops if a == 153]
        self.assertGreaterEqual(len(shots), 3, drops)
        gaps = {b[0] - a[0] for a, b in zip(shots, shots[1:])}
        self.assertEqual(gaps, {1700})

    def test_the_display_spelling_resolves_to_the_row(self):
        # Was an expected failure: the catalogue had no "Minion Giant" alias. The
        # generator now points the normalized spelling at the row (as for Ronin, Vines).
        self.assertEqual(resolve("Minion Giant"), "MinionGiant")
        self.assertEqual(resolve("ronin"), "Ronin")
        self.assertEqual(resolve("vines"), "Vines")


class MirrorStartingHandTest(unittest.TestCase):
    """spells_other.Mirror OmitFromStartingHand: never among the first four cards."""

    DECK = ("Mirror", "Knight", "Archer", "Fireball", "Zap", "Giant", "Musketeer", "Valkyrie")

    def test_never_in_the_opening_hand_over_1000_seeds(self):
        # battle.py's own OmitFromStartingHand rule (Mirror, Elixir Collector).
        cards = [MatchCard(name, 3, omit_from_starting_hand=_omitted_from_opening(name))
                 for name in self.DECK]
        self.assertTrue(cards[0].omit_from_starting_hand)
        for seed in range(1000):
            self.assertNotIn(0, deck_order(cards, seed)[:4], seed)

    def test_the_unflagged_deck_deals_it_sometimes(self):
        cards = [MatchCard(name, 3) for name in self.DECK]
        self.assertTrue(any(0 in deck_order(cards, seed)[:4] for seed in range(100)))

    def test_a_battle_built_with_the_flag_never_deals_it(self):
        # A plain Battle flags its deck through _omitted_from_opening.
        for seed in range(60):
            battle = Battle(decks=(self.DECK, self.DECK), seed=seed)
            for side in battle.sides:
                names = [side.deck[i].name for i in side.hand.slots if i >= 0]
                self.assertNotIn("Mirror", names, seed)


class EventOnlyTest(unittest.TestCase):
    """Warmth, Wizard Trio, Rocket Silo and Party Rocket are NotVisible: refused on the ladder."""

    def test_event_cards_are_refused_and_spend_nothing(self):
        for card in ("Warmth", "WarmSpell", "Wizard Trio", "TriWizards", "Rocket Silo",
                     "GoblinRocketSilo", "Party Rocket", "GoblinPartyRocket"):
            battle, _ = _battle((card,) * 8)
            side = battle.sides[0]
            side.elixir = 10 * SCALE
            hand = list(side.hand.slots)
            self.assertFalse(battle.play_card(0, card, 9000, 8000), card)
            self.assertEqual(side.elixir, 10 * SCALE, card)
            self.assertEqual(side.hand.slots, hand, card)
            self.assertEqual(battle.pending_spells + battle.pending_spawns, [], card)

    def test_an_event_battle_still_plays_them(self):
        battle = Battle(decks=(("Warmth",) * 8, ("Knight",) * 8), event_cards=True)
        battle.sides[0].elixir = 10 * SCALE
        self.assertTrue(battle.play_card(0, "Warmth", 9000, 8000))

    def test_ladder_cards_are_not_event_only(self):
        for card in ("Knight", "Wizard", "ElectroWizard", "IceWizard", "Mirror", "Void",
                     "Vines", "Goblin Curse", "Spirit Empress", "Ronin", "MinionGiant"):
            self.assertFalse(card_effects.is_event_only(card), card)


class EngineHookTest(unittest.TestCase):
    """The battle.py hooks: cheap when idle, and fork-safe while a job is pending."""

    def test_an_idle_battle_never_enters_the_content(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        self.assertFalse(battle._play_hook)
        self.assertFalse(battle._hit_hook)
        with unittest.mock.patch.object(card_effects.CardEffects, "tick",
                                        side_effect=AssertionError("tick ran")), \
                unittest.mock.patch.object(card_effects.CardEffects, "direct_hit",
                                           side_effect=AssertionError("hit hook ran")):
            battle.sides[0].elixir = 10 * SCALE
            battle.play_card(0, "Knight", 9000, 14000)
            for _ in range(200):
                battle.step()

    def test_the_hooks_arm_only_for_their_cards(self):
        self.assertTrue(Battle(decks=(("MergeMaiden",) * 8, ("Knight",) * 8))._play_hook)
        self.assertTrue(Battle(decks=(("Warmth",) * 8, ("Knight",) * 8))._play_hook)
        self.assertFalse(Battle(decks=(("Warmth",) * 8, ("Knight",) * 8),
                                event_cards=True)._play_hook)
        battle, _ = _battle(("Knight",) * 8)
        self.assertFalse(battle._hit_hook)
        _put(battle, 1, "Ronin", 9000, 21000)
        self.assertTrue(battle._hit_hook)

    def test_a_fork_with_pending_void_strikes_is_independent(self):
        from crsim.bridge import Bridge
        bridge = Bridge(decks=(("DarkMagic",) * 8, ("Knight",) * 8), start_cooldown=False)
        battle = bridge.battle
        golem = _put(battle, 1, "Golem", 9000, 21000, pin=True)
        _cast(battle, "DarkMagic", 9000, 21000)
        battle.step()
        self.assertTrue(battle.card_effects.jobs)
        fork = bridge.fork()
        fork_golem = next(u for u in fork.battle.units if u.id == golem.id)
        for _ in range(100):
            fork.battle.step()
        # The fork's strikes hit the fork's Golem; the original is untouched.
        self.assertEqual(fork_golem.hp.maximum - fork_golem.hp.hit_points, 3 * 696)
        self.assertEqual(golem.hp.hit_points, golem.hp.maximum)
        for _ in range(100):
            battle.step()
        self.assertEqual(golem.hp.maximum - golem.hp.hit_points, 3 * 696)


if __name__ == "__main__":
    unittest.main()
