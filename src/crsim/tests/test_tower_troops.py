"""Tower troops: selection, tower level, Cannoneer,
Dagger Duchess and Royal Chef.

Authority: the real game's documented stats first (the wiki tables
CONTENT_PLAN §3.1 cites), then the shipped 16.635.8 tables, then crforge @ 1f4243c4. The
crforge numbers below were measured with tools/crforge_oracle.py's driver on scenarios that set
the side's support card (``deck.sc``), and agree with the wiki wherever the wiki has a number.

The Princess HP question (CONTENT_PLAN §3.1 "Possible engine bug to settle first"): the
engine's level-11 Princess has 3052 HP, on the tower curve, not 3584. 3584 is only the
CARD_FIDELITY generator's card-curve rendering of the row base 1400 (1400 x 2.56); the
engine builds the tower with ``_stat(..., mode 6)`` = TOWER_HITPOINTS. Evidence:
- real game (wiki): Tower Princess 3052 at 11, 4858 at 16 (CONTENT_PLAN §3.1 table);
- crforge: a battle with ``King_PrincessTowers`` at support level index 10 (level 11) starts
  its princess towers at 3052/3052, at index 15 (level 16) at 4858 (oracle, this session);
- the real_ladder recording (crforge output) is level 16 and holds 4858 (REAL_GAME_MECHANICS
  T1). So crforge's streams, the wiki and the engine agree; no pin moves.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import tower_troops as TT
from crsim.battle import Battle


def _princesses(battle, side):
    return [u for u in battle.units if u.side == side and u.kind == "princess"]


def _king(battle, side):
    return [u for u in battle.units if u.side == side and u.kind == "king"][0]


class SelectionTest(unittest.TestCase):
    """Per-player selection, defaulting to the Tower Princess, and its levels."""

    def test_default_is_the_princess_at_the_king_level(self):
        self.assertEqual(TT.resolve(), ((TT.TOWER_TROOPS[TT.PRINCESS], 11),
                                        (TT.TOWER_TROOPS[TT.PRINCESS], 11)))
        self.assertEqual(TT.tower_slot(None, None, (13, 9), 1, "princess"), ("PrincessTower", 9))
        self.assertEqual(TT.tower_slot(None, None, (13, 9), 0, "king"), ("KingTower", 13))

    def test_selection_rows_follow_support_cards(self):
        # support_cards.StatCharacter: PrincessTower, Cannoneer, DaggerDuchess, ChefTower.
        rows = {name: TT.tower_slot((name, name), (11, 11), (11, 11), 0, "princess")[0]
                for name in TT.TOWER_TROOPS}
        self.assertEqual(rows, {TT.PRINCESS: "PrincessTower", TT.CANNONEER: "Cannoneer",
                                TT.DAGGER_DUCHESS: "DaggerDuchess", TT.ROYAL_CHEF: "ChefTower"})

    def test_levels_follow_support_rarities(self):
        # Common 1..16, Epic 6..16, Legendary 9..16 (RelativeLevel + 1 .. + LevelCount).
        ranges = {n: (t.min_level, t.max_level) for n, t in TT.TOWER_TROOPS.items()}
        self.assertEqual(ranges, {TT.PRINCESS: (1, 16), TT.CANNONEER: (6, 16),
                                  TT.DAGGER_DUCHESS: (9, 16), TT.ROYAL_CHEF: (9, 16)})
        with self.assertRaises(ValueError):
            TT.check_level(TT.DAGGER_DUCHESS, 8)
        with self.assertRaises(ValueError):
            TT.check_level(TT.CANNONEER, 17)

    def test_unknown_and_not_in_use_selections_are_refused(self):
        with self.assertRaises(ValueError):
            TT.tower_troop("GoblinQueen_SpawnAbility")
        with self.assertRaises(ValueError):
            TT.tower_troop("PrincessTower")


class PrincessCurveTest(unittest.TestCase):
    """The Princess HP decision: the tower curve (wiki 3052 at 11), not the card curve 3584."""

    def test_princess_stats_on_the_tower_curve(self):
        # Wiki (CONTENT_PLAN §3.1) == crforge oracle at support level 11/14/15/16.
        expected = {11: (3052, 109), 14: (4032, 144), 15: (4424, 158), 16: (4858, 173)}
        for level, stats in expected.items():
            self.assertEqual(TT.princess_stats(TT.PRINCESS, level), stats, level)

    def test_battle_princess_is_3052_not_3584(self):
        battle = Battle()
        for side in range(2):
            for unit in _princesses(battle, side):
                self.assertEqual(unit.hp.maximum, 3052)


class TowerLevelTest(unittest.TestCase):
    """The princess slots take the tower level; the king keeps the king level."""

    def test_default_battle_is_unchanged(self):
        battle = Battle()
        for side in range(2):
            self.assertEqual([u.card for u in _princesses(battle, side)],
                             ["PrincessTower", "PrincessTower"])
            self.assertEqual(_king(battle, side).card, "KingTower")
            self.assertEqual(_king(battle, side).hp.maximum, 4824)

    def test_tower_level_is_separate_from_the_king_level(self):
        battle = Battle(king_levels=(11, 11), tower_levels=(16, 14))
        self.assertEqual([u.hp.maximum for u in _princesses(battle, 0)], [4858, 4858])
        self.assertEqual([u.hp.maximum for u in _princesses(battle, 1)], [4032, 4032])
        self.assertEqual(_king(battle, 0).hp.maximum, 4824)
        self.assertEqual(_king(battle, 1).hp.maximum, 4824)

    def test_selection_reaches_the_battle(self):
        battle = Battle(tower_troops=(TT.PRINCESS, TT.PRINCESS), tower_levels=(15, 11))
        self.assertEqual([u.tower_troop for u in _princesses(battle, 0)],
                         [TT.PRINCESS, TT.PRINCESS])
        self.assertEqual(_princesses(battle, 0)[0].hp.maximum, 4424)

    def test_out_of_range_tower_level_is_refused(self):
        with self.assertRaises(ValueError):
            Battle(tower_troops=(TT.DAGGER_DUCHESS, TT.PRINCESS), tower_levels=(8, 11))


def _hits(battle, unit, ticks):
    """``[(tick, damage)]`` the unit takes over the next ``ticks`` steps."""
    hits = []
    previous = unit.hp.hit_points
    for _ in range(ticks):
        battle.step()
        current = unit.hp.hit_points
        if current != previous:
            hits.append((battle.tick, previous - current))
        previous = current
    return hits


def _gaps(hits):
    return [b[0] - a[0] for a, b in zip(hits, hits[1:])]


def _golem_at_left_tower(battle, side=1):
    """A level-11 Golem walking into side 0's left princess slot, deployed at once."""
    battle._spawn(side, "Golem", 3500, 16500, deploy_ms=0)
    return [u for u in battle.units if u.card == "Golem"][0]


class CannoneerTest(unittest.TestCase):
    """King_CannonTowers: tower-curve HP, card-curve shot (the projectile sets no mode)."""

    def test_stats_match_the_wiki(self):
        # Wiki (CONTENT_PLAN §3.1): 2616 / 320 at 11, 3456 / 423 at 14, 3792 / 465 at 15,
        # 4164 / 511 at 16. On the tower curve the shot would be 272 at 11.
        expected = {11: (2616, 320), 14: (3456, 423), 15: (3792, 465), 16: (4164, 511)}
        for level, stats in expected.items():
            self.assertEqual(TT.princess_stats(TT.CANNONEER, level), stats, level)

    def test_battle_builds_cannoneers_on_both_princess_slots(self):
        battle = Battle(tower_troops=(TT.CANNONEER, TT.PRINCESS), tower_levels=(16, 11))
        cannoneers = _princesses(battle, 0)
        self.assertEqual([u.card for u in cannoneers], ["Cannoneer", "Cannoneer"])
        self.assertEqual([u.hp.maximum for u in cannoneers], [4164, 4164])
        # crforge oracle: King_CannonTowers at support index 0/2/5/10 (levels 6/8/11/16)
        # starts at 1740/2016/2616/4164 HP; the king is untouched at 4824.
        self.assertEqual(_king(battle, 0).hp.maximum, 4824)
        self.assertEqual([u.card for u in _princesses(battle, 1)],
                         ["PrincessTower", "PrincessTower"])

    def test_cannoneer_shoots_320_every_2200_ms(self):
        battle = Battle(tower_troops=(TT.CANNONEER, TT.PRINCESS))
        golem = _golem_at_left_tower(battle)
        hits = _hits(battle, golem, 500)
        self.assertGreaterEqual(len(hits), 10)
        self.assertEqual({d for _, d in hits}, {320})
        # Steady cadence 2200 ms = 44 ticks. crforge (a Giant walking in): gaps 42, 42, 43,
        # then 44; the engine's first three differ by one tick in where the 1000-speed shot
        # lands on a walking target, the same gap for both engines' Princess shots is exact.
        self.assertEqual(_gaps(hits)[3:], [44] * (len(hits) - 4))


class FakeBurstHost:
    """A tower as the charge counter sees it: targeting on, attacking or not, no buffs."""

    def __init__(self):
        self.active = True
        self.attack_timer = 0
        self.index = None
        self.no_attack = False

    def targeting_active(self):
        return self.active

    def attack_timer_ms(self):
        return self.attack_timer

    def time_step(self, step_ms):
        return step_ms

    def set_attack_sequence_index(self, index):
        self.index = index

    def set_no_attack(self, flag):
        self.no_attack = flag


class DaggerDuchessRunTest(unittest.TestCase):
    """The charge counter alone (crforge BurstAttack.Run, dagger_duchess.toml columns)."""

    def test_eight_charges_walk_the_sequence_then_deplete(self):
        host = FakeBurstHost()
        run = TT.BurstAttack(host)
        indices = []
        for _ in range(8):
            host.attack_timer = 50  # attacking: no recharge
            run.update()
            indices.append(host.index)
            run.attack_ended()
        # Entries 0/1 step the attack timer at 100 %, entry 2 (the last dagger) at 70 %.
        self.assertEqual(indices, [0, 1, 0, 1, 0, 1, 0, 2])
        self.assertEqual(run.charges, 0)
        self.assertTrue(run.depleted)
        run.update()
        self.assertTrue(host.no_attack)
        self.assertEqual(host.index, 3)  # the depleted entry, 90 %

    def test_recharge_runs_only_while_not_attacking(self):
        host = FakeBurstHost()
        run = TT.BurstAttack(host)
        for _ in range(8):
            run.attack_ended()
        host.attack_timer = 50
        for _ in range(40):
            run.update()
        self.assertEqual(run.charges, 0)
        host.attack_timer = 0
        steps = 0
        while run.charges == 0:
            run.update()
            steps += 1
        # RechargeTime 900: the timer must pass 900, so the 19th 50 ms step (950) adds one.
        self.assertEqual(steps, 19)
        self.assertFalse(host.no_attack)
        self.assertTrue(run.depleted)  # one charge does not clear the mark
        self.assertEqual(host.index, 3)
        while run.charges < 2:
            run.update()
        self.assertFalse(run.depleted)
        self.assertEqual(host.index, 0)  # indices[1]
        while run.charges < 8:
            run.update()
        run.update()
        self.assertEqual((run.charges, run.recharge_ms), (8, 0))

    def test_index_untouched_while_targeting_is_off(self):
        host = FakeBurstHost()
        host.active = False
        run = TT.BurstAttack(host)
        run.update()
        self.assertIsNone(host.index)


class DaggerDuchessBattleTest(unittest.TestCase):
    """King_KnifeTowers in a battle (Battle.step updates the charge counter)."""

    def test_stats_match_the_wiki(self):
        # Wiki (CONTENT_PLAN §3.1): 2768 / 107 at 11, 3657 / 142 at 14, 4013 / 156 at 15,
        # 4406 / 171 at 16; crforge oracle 2768 at support index 2 and 3657 at 5.
        expected = {11: (2768, 107), 14: (3657, 142), 15: (4013, 156), 16: (4406, 171)}
        for level, stats in expected.items():
            self.assertEqual(TT.princess_stats(TT.DAGGER_DUCHESS, level), stats, level)

    def test_burst_then_depleted_cadence(self):
        battle = Battle(tower_troops=(TT.DAGGER_DUCHESS, TT.PRINCESS))
        golem = _golem_at_left_tower(battle)
        hits = []
        previous = golem.hp.hit_points
        for _ in range(500):
            battle.step()
            current = golem.hp.hit_points
            if current != previous:
                hits.append((battle.tick, previous - current))
            previous = current
        self.assertEqual({d for _, d in hits[:19]}, {107})
        # The eight daggers: 500 ms entries land 9-10 ticks apart (the shot's flight shortens
        # as the Golem walks in), the eighth on the 70 % entry 14 ticks later. Then one dagger
        # per recharge: 950 ms to the next charge plus the 90 % wind-up, 30-31 ticks.
        # crforge, a Giant walking in (oracle): 9, 10, 9, 10, 9, 10, 14, 30, 30, 31 x 9.
        # The wiki's 76 empty-dagger DPS (about 1.41 s) is a derived figure; both engines
        # give about 1.54 s, recorded in the development notes §3.1 as an open conflict.
        self.assertEqual(_gaps(hits[:19]),
                         [9, 10, 9, 10, 9, 10, 14, 30, 30] + [31] * 9)
        duchess = _princesses(battle, 0)[0]
        self.assertEqual(duchess.card, "DaggerDuchess")

    def test_battle_step_runs_the_duchess_dry(self):
        # The hook is in Battle.step (CONTENT_PLAN §3.1.1): stepping the battle alone
        # spends the eight daggers and then recharges, so the 14-tick gap appears.
        battle = Battle(tower_troops=(TT.DAGGER_DUCHESS, TT.PRINCESS))
        golem = _golem_at_left_tower(battle)
        hits = _hits(battle, golem, 300)
        self.assertIn(14, _gaps(hits))
        self.assertLess(len(hits), 20)

    def test_fork_keeps_the_charge_counter(self):
        # Bridge.fork rebuilds every unit's hit queries; the Duchess listener is re-attached,
        # so a fork stepped alongside the original lands the same hits.
        from crsim.bridge import Bridge
        bridge = Bridge(tower_troops=(TT.DAGGER_DUCHESS, TT.PRINCESS))
        golem = _golem_at_left_tower(bridge.battle)
        for _ in range(100):
            bridge.battle.step()
        clone = bridge.fork()
        twin = [u for u in clone.battle.units if u.id == golem.id][0]
        trace, twin_trace = [], []
        for _ in range(200):
            bridge.battle.step()
            clone.battle.step()
            trace.append(golem.hp.hit_points)
            twin_trace.append(twin.hp.hit_points)
        self.assertEqual(trace, twin_trace)
        self.assertEqual([u.burst_run.charges for u in _princesses(bridge.battle, 0)],
                         [u.burst_run.charges for u in _princesses(clone.battle, 0)])


class GeneratedRowsTest(unittest.TestCase):
    """The tower-troop columns tools/generate_card_data.py emits from the tables."""

    def test_chef_projectiles(self):
        from crsim.card_data_all import PROJECTILES
        spatula = PROJECTILES[TT.SPATULA]
        self.assertEqual((spatula["damage"], spatula["damage_mode"], spatula["speed"]),
                         (50, TT.TOWER_DAMAGE, 600))
        pancake = PROJECTILES[TT.PANCAKE]
        self.assertEqual((pancake["speed"], pancake["target_buff"], pancake["damage"]),
                         (600, TT.LEVEL_BUFF, 0))

    def test_tower_troop_slots_block_deploys_like_the_princess(self):
        # Every tower-troop row ships NoDeploySizeW/H 11/21 and IsSummonerTower; without
        # them a Cannoneer slot had a 0x0 no-deploy box.
        from crsim import deploy_mask as DM
        princess = DM.board_from_battle(Battle()).entities
        for troop in (TT.CANNONEER, TT.DAGGER_DUCHESS, TT.ROYAL_CHEF):
            board = DM.board_from_battle(Battle(tower_troops=(troop, troop))).entities
            self.assertEqual([(e.summoner_tower, e.no_deploy_w, e.no_deploy_h) for e in board],
                             [(e.summoner_tower, e.no_deploy_w, e.no_deploy_h) for e in princess],
                             troop)


class RunHookTest(unittest.TestCase):
    """Battle builds the per-step runs only when a tower carries one."""

    def test_no_runs_without_duchess_or_chef(self):
        for troops in (None, (TT.PRINCESS, TT.PRINCESS), (TT.CANNONEER, TT.PRINCESS)):
            self.assertIsNone(Battle(tower_troops=troops).tower_troop_runs, troops)

    def test_runs_with_duchess_or_chef(self):
        duchess = Battle(tower_troops=(TT.PRINCESS, TT.DAGGER_DUCHESS)).tower_troop_runs
        self.assertEqual(len(duchess.hosts), 2)
        chef = Battle(tower_troops=(TT.ROYAL_CHEF, TT.PRINCESS)).tower_troop_runs
        self.assertEqual([u.kind for u in chef.hosts], ["king"])

    def test_env_passes_the_selection(self):
        try:
            from crsim.env import CrsimEnv
        except ImportError as exc:  # numpy is optional for the engine
            self.skipTest(str(exc))
        env = CrsimEnv(tower_troops=(TT.PRINCESS, TT.ROYAL_CHEF), tower_levels=(11, 14))
        env.reset(seed=3)
        chef = _princesses(env.bridge.battle, 1)
        self.assertEqual([(u.card, u.hp.maximum) for u in chef], [("ChefTower", 3571)] * 2)

    def test_bridge_passes_the_selection(self):
        from crsim.bridge import Bridge
        bridge = Bridge(tower_troops=(TT.CANNONEER, TT.PRINCESS), tower_levels=(16, 11))
        self.assertEqual([u.card for u in _princesses(bridge.battle, 0)],
                         ["Cannoneer", "Cannoneer"])
        bridge.seed(7)  # a re-seed rebuilds the battle with the same selection
        self.assertEqual([u.hp.maximum for u in _princesses(bridge.battle, 0)], [4164, 4164])


class FakeCookingHost:
    """Two princess towers, attacking or idle, and a candidate list of (current, maximum)."""

    def __init__(self, attacking=False, candidates=None):
        self.attacking_ = attacking
        self.units = dict(candidates or {})
        self.pancakes = {}
        self.throws = []

    def towers(self):
        return [101, 102]

    def attacking(self, tower):
        return self.attacking_

    def scaled(self, tower, contribution):
        return contribution

    def candidates(self):
        return list(self.units)

    def found(self, id_):
        return True

    def state(self, id_):
        return 1

    def has_hit_points(self, id_):
        return True

    def maximum(self, id_):
        return self.units[id_][1]

    def current(self, id_):
        return self.units[id_][0]

    def scaled_threshold(self, id_, base):
        return base * 256 // 100

    def buff_count(self, id_):
        return self.pancakes.get(id_, 0)

    def squared_distance(self, tower, id_):
        return 1 if tower == 101 else 2

    def throw_allowed(self, tower, wait_ms, threshold_ms):
        return True

    def throw_at(self, tower, target, offset):
        self.throws.append((tower, target))
        self.pancakes[target] = self.pancakes.get(target, 0) + 1
        return (tower, target)


def _first_throw_step(host):
    run = TT.ChefCooking(host)
    for step in range(1, 2000):
        run.update()
        if host.throws:
            return step
    return None


class RoyalChefRunTest(unittest.TestCase):
    """The cooking run alone (crforge ChefCooking.Run, chef_tower.toml columns)."""

    def test_idle_towers_cook_in_23_s(self):
        # 140 steps of StartCookingDelay 7000, 460 steps of 600 + 2 x 200 to fill 23000 x 20,
        # the full-bar step that starts the throw, 5 steps of PancakeThrowDelay 250:
        # 606 steps = 30.3 s. crforge oracle (Chef side, a Giant walking out): thrown on
        # tick 606.
        self.assertEqual(_first_throw_step(FakeCookingHost(False, {1: (1766, 1766)})), 606)

    def test_attacking_towers_cook_in_38_35_s(self):
        # 600 a step only: 767 steps (38.35 s) to fill, so the throw goes on step 913.
        self.assertEqual(_first_throw_step(FakeCookingHost(True, {1: (1766, 1766)})), 913)

    def test_target_is_fewest_pancakes_then_most_hit_points(self):
        host = FakeCookingHost(False, {1: (3968, 3968), 2: (720, 720)})  # Giant, Musketeer
        run = TT.ChefCooking(host)
        self.assertEqual(run.choose_target(), 1)
        host.pancakes[1] = 1
        self.assertEqual(run.choose_target(), 2)

    def test_a_troop_under_33_percent_is_skipped(self):
        host = FakeCookingHost(False, {1: (1300, 3968), 2: (720, 720)})
        self.assertEqual(TT.ChefCooking(host).choose_target(), 2)
        host = FakeCookingHost(False, {1: (1310, 3968)})  # 33.01 %
        self.assertEqual(TT.ChefCooking(host).choose_target(), 1)

    def test_no_candidate_no_throw_and_no_towers_finishes(self):
        self.assertIsNone(_first_throw_step(FakeCookingHost(False, {})))
        host = FakeCookingHost(False, {1: (1766, 1766)})
        host.towers = lambda: []
        run = TT.ChefCooking(host)
        for _ in range(141):
            run.update()
        self.assertTrue(run.finished)


class RoyalChefBattleTest(unittest.TestCase):
    """King_ChefTowers in a battle (Battle.step updates the cooking)."""

    def test_stats_match_the_wiki(self):
        # Wiki (CONTENT_PLAN §3.1): 2703 / 109 at 11, 3571 / 144 at 14, 3918 / 158 at 15,
        # 4302 / 173 at 16. The spatula is an EXT row the generator drops; without it the
        # Chef tower's shot is 0.
        expected = {11: (2703, 109), 14: (3571, 144), 15: (3918, 158), 16: (4302, 173)}
        for level, stats in expected.items():
            self.assertEqual(TT.princess_stats(TT.ROYAL_CHEF, level), stats, level)

    def test_pancakes_level_up_friendly_troops(self):
        battle = Battle(tower_troops=(TT.ROYAL_CHEF, TT.PRINCESS))
        self.assertEqual([u.card for u in _princesses(battle, 0)], ["ChefTower", "ChefTower"])
        self.assertEqual([u.hp.maximum for u in _princesses(battle, 0)], [2703, 2703])
        for card, x in (("Giant", 3500), ("Musketeer", 14500), ("Knight", 9000)):
            battle._spawn(0, card, x, 9000, deploy_ms=0)
        troops = {u.card: u for u in battle.units if u.kind == "troop"}
        for unit in troops.values():
            unit.speed_config.speed = 0  # they stand: no tower fights, both Chef towers idle
        runs = battle.tower_troop_runs
        for _ in range(1100):
            battle.step()
        thrown = [(p.thrown_tick, p.target.card) for p in runs.landed]
        # Idle towers: thrown on tick 606 (crforge 606), the next a full bar later (1072).
        # The first goes to the most hit points (Giant), the second to the most hit points
        # among those with fewer pancakes (Knight 1766 over Musketeer 720).
        self.assertEqual(thrown, [(606, "Giant"), (1072, "Knight")])
        knight, giant = troops["Knight"], troops["Giant"]
        # Level 11 -> 12: Knight 1766 -> 1938 HP and 202 -> 221 damage (the shipped
        # per-level curve has 221 at 12; CONTENT_PLAN's "222" is not in any table).
        self.assertEqual((knight.level, knight.hp.maximum, knight.hp.hit_points, knight.damage),
                         (12, 1938, 1938, 221))
        self.assertEqual((giant.level, giant.hp.maximum), (12, 4355))
        self.assertEqual(troops["Musketeer"].level, 11)

    def test_level_up_keeps_the_hit_point_share(self):
        # crforge WorldEntity.changeLevel: share = hp * 100000 / old max, kept on the new max,
        # never lowered on a rise. crforge oracle: a Giant at 1243 / 3968 lands a pancake and
        # reads 1364 / 4355.
        battle = Battle()
        battle._spawn(0, "Giant", 3500, 9000, deploy_ms=0)
        giant = [u for u in battle.units if u.card == "Giant"][0]
        giant.hp.hit_points = 1243
        TT.set_level(giant, 12)
        self.assertEqual((giant.hp.hit_points, giant.hp.maximum), (1364, 4355))


class PancakeOnAnEvolvedUnitTest(unittest.TestCase):
    def test_every_evolved_body_gains_a_level_and_keeps_its_stats(self):
        # The evolved row is not in the generated tables: maximum and damage became 0
        # (seen in recorded pro games: Evo P.E.K.K.A and Evo Electro Dragon beside a Chef).
        from crsim.match_side import EVOLUTION_SLOT
        for card in ("Pekka", "ElectroDragon", "Witch", "Knight"):
            with self.subTest(card=card):
                bodies = []
                for level in (11, 12):
                    battle = Battle(decks=((card,) * 8, ("Knight",) * 8), levels=(level, level),
                                    slot_flags=([EVOLUTION_SLOT] + [0] * 7, None))
                    side = battle.sides[0]
                    side.evolution_counts[0] = 2
                    side.hand.slots, side.hand.queue = [0, 1, 2, 3], [4, 5, 6, 7]
                    side.hand.cooldown_ms, side.elixir = 0, 100000
                    self.assertTrue(battle.play_card(0, card, 9000, 8000))
                    for _ in range(40):
                        battle.step()
                    bodies.append(next(u for u in battle.units if u.evolved))
                raised, twelve = bodies
                TT.set_level(raised, 12)
                self.assertGreater(twelve.hp.maximum, 1)
                self.assertEqual((raised.hp.maximum, raised.damage),
                                 (twelve.hp.maximum, twelve.damage))


def _rows(battle, side):
    return [u.card for u in _princesses(battle, side)]


class PlainNameTest(unittest.TestCase):
    """Selections by plain name: in-game names, rows and the vision detector's tower classes."""

    def test_plain_names_select_the_support_card(self):
        cases = {
            "Tower Princess": TT.PRINCESS, "Princess": TT.PRINCESS, "queen-tower": TT.PRINCESS,
            "Cannoneer": TT.CANNONEER, "cannoneer-tower": TT.CANNONEER,
            "cannoneer_tower": TT.CANNONEER,
            "Dagger Duchess": TT.DAGGER_DUCHESS, "DaggerDuchess": TT.DAGGER_DUCHESS,
            "dagger-duchess-tower": TT.DAGGER_DUCHESS, "DAGGER_DUCHESS": TT.DAGGER_DUCHESS,
            "Royal Chef": TT.ROYAL_CHEF, "royal-chef": TT.ROYAL_CHEF,
            "ChefTower": TT.ROYAL_CHEF,
        }
        for name, support in cases.items():
            with self.subTest(name=name):
                self.assertIs(TT.tower_troop(name), TT.TOWER_TROOPS[support])

    def test_battle_takes_plain_names(self):
        battle = Battle(tower_troops=("Dagger Duchess", "cannoneer-tower"),
                        tower_levels=(11, 11))
        self.assertEqual(_rows(battle, 0), ["DaggerDuchess", "DaggerDuchess"])
        self.assertEqual(_rows(battle, 1), ["Cannoneer", "Cannoneer"])
        self.assertIsNotNone(battle.tower_troop_runs)
        chef = Battle(tower_troops=("Royal Chef", "Tower Princess"))
        self.assertIsNotNone(getattr(_king(chef, 0), "cooking_run", None))

    def test_other_names_are_still_refused(self):
        for name in ("Musketeer", "Goblin Queen", "GoblinQueen_SpawnAbility", "",
                     "PrincessTower"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    TT.tower_troop(name)


class CarriedSelectionTest(unittest.TestCase):
    """The fold, the counterfactual search and the legacy BattleState keep the selection."""

    def test_replay_from_seed_builds_the_selection(self):
        from crsim import bridge as B
        bridge = B.replay_from_seed([], stop_tick=0,
                                    tower_troops=("Dagger Duchess", TT.CANNONEER))
        self.assertEqual(_rows(bridge.battle, 0), ["DaggerDuchess", "DaggerDuchess"])
        self.assertEqual(_rows(bridge.battle, 1), ["Cannoneer", "Cannoneer"])
        self.assertIsNotNone(bridge.battle.tower_troop_runs)
        # The fold's own re-seed keeps it too.
        self.assertEqual(bridge._init["tower_troops"], ("Dagger Duchess", TT.CANNONEER))
        plain = B.replay_from_seed([], stop_tick=0)
        self.assertEqual(_rows(plain.battle, 0), ["PrincessTower", "PrincessTower"])

    def test_replay_from_seed_takes_tower_levels(self):
        from crsim import bridge as B
        bridge = B.replay_from_seed([], stop_tick=0, tower_troops=("Cannoneer", None),
                                    tower_levels=(16, 11))
        self.assertEqual([u.hp.maximum for u in _princesses(bridge.battle, 0)], [4164, 4164])

    def test_counterfactual_folds_with_the_selection(self):
        from unittest import mock
        from crsim import bridge as B
        seen = []
        real = B.replay_from_seed

        def spy(*args, **kwargs):
            folded = real(*args, **kwargs)
            seen.append(_rows(folded.battle, 0))
            return folded
        observed = real([], stop_tick=4, tower_troops=("Cannoneer", None)).snapshot()
        with mock.patch.object(B, "replay_from_seed", spy):
            best, distance, _ = B.counterfactual(observed, [], [(0, None)],
                                                 tower_troops=("Cannoneer", None))
        self.assertEqual(seen, [["Cannoneer", "Cannoneer"]])
        self.assertEqual(distance, 0.0)

    def test_battle_state_carries_the_selection(self):
        from crsim.battle_state import BattleState
        state = BattleState(tower_troops=("Royal Chef", "Dagger Duchess"))
        self.assertEqual(_rows(state.battle, 0), ["ChefTower", "ChefTower"])
        self.assertEqual(_rows(state.battle, 1), ["DaggerDuchess", "DaggerDuchess"])

        class Player:
            def __init__(self, troop, level):
                self.tower_troop, self.tower_level = troop, level
                self.cycle = ["Knight"] * 8
        state = BattleState(Player("Cannoneer", 16), Player(None, None))
        self.assertEqual(_rows(state.battle, 0), ["Cannoneer", "Cannoneer"])
        self.assertEqual(_princesses(state.battle, 0)[0].hp.maximum, 4164)
        self.assertEqual(_rows(state.battle, 1), ["PrincessTower", "PrincessTower"])
        self.assertEqual(_rows(BattleState().battle, 0), ["PrincessTower", "PrincessTower"])


class PancakeInViewTest(unittest.TestCase):
    """The Royal Chef's pancake is visible to observers while it flies."""

    def test_pancake_in_flight_is_in_view(self):
        from crsim.battle_state import BattleState
        state = BattleState(tower_troops=(TT.ROYAL_CHEF, TT.PRINCESS))
        battle = state.battle
        for card, x in (("Giant", 3500), ("Musketeer", 14500), ("Knight", 9000)):
            battle._spawn(0, card, x, 9000, deploy_ms=0)
        for unit in battle.units:
            if unit.kind == "troop":
                unit.speed_config.speed = 0
        self.assertIs(TT.projectiles_in_view(battle), battle.projectiles)
        seen = []
        while battle.tick < 640:
            battle.step()
            flying = TT.pancakes_in_flight(battle)
            if flying:
                pancake = flying[0]
                self.assertIn(pancake, TT.projectiles_in_view(battle))
                seen.append((battle.tick, pancake.x, pancake.y))
        # Thrown on tick 606 (test_pancakes_level_up_friendly_troops), observed from that tick
        # at its launch point until it lands on the Giant.
        self.assertEqual(seen[0][0], 606)
        self.assertGreater(len(seen), 1)
        self.assertEqual(TT.pancakes_in_flight(battle), [])
        landed = battle.tower_troop_runs.landed[0]
        self.assertLess(landed.id, 0)
        self.assertEqual((landed.owner.kind, landed.owner.side, landed.name, landed.dead),
                         ("king", 0, TT.PANCAKE, True))
        # The legacy view lists it as a projectile entity while it flies.
        state2 = BattleState(tower_troops=(TT.ROYAL_CHEF, TT.PRINCESS))
        for card, x in (("Giant", 3500), ("Musketeer", 14500), ("Knight", 9000)):
            state2.battle._spawn(0, card, x, 9000, deploy_ms=0)
        for unit in state2.battle.units:
            if unit.kind == "troop":
                unit.speed_config.speed = 0
        while state2.battle.tick < 606:
            state2.battle.step()
        state2._sync()
        views = [e for e in state2.entities.values() if getattr(e, "is_projectile", False)]
        self.assertEqual([(v.card_name, v.player) for v in views], [(TT.PANCAKE, 0)])


class CurrentRealGameStats(unittest.TestCase):
    """The live tower stats at every level, settled 2026-12-01 (tower_troops.py docstring).

    Sources: Supercell release notes (the last tower change is the Royal Chef's
    2921 -> 2703 HP cut of 2025-10-24), the wiki / RoyaleAPI tables (level 11 and 15 rows
    re-read this session: Princess 3052/109, 4424/158; Cannoneer 2616/320, 3792/465; Duchess
    2768/107, 4013/156; Chef 2703/109, 3918/158; King 4824 at 11), and the vision footage's
    full-HP reads (vision/tests/fixtures/tower_votes_real.json): Chef 16 = 4302, Duchess
    15/16 = 4013/4406, Cannoneer 14/15/16 = 3456/3792/4164. Every level between follows the
    same tower curve the engine builds from the shipped rows.
    """

    # (hit points, shot damage) by level; hit speed ms; range (game units).
    TABLES = {
        TT.PRINCESS: ({1: (1400, 50), 2: (1512, 54), 3: (1624, 58), 4: (1750, 62),
                       5: (1890, 67), 6: (2030, 72), 7: (2184, 78), 8: (2352, 84),
                       9: (2534, 90), 10: (2786, 99), 11: (3052, 109), 12: (3346, 119),
                       13: (3668, 131), 14: (4032, 144), 15: (4424, 158), 16: (4858, 173)},
                      800, 7500),
        TT.CANNONEER: ({6: (1740, 200), 7: (1872, 220), 8: (2016, 241), 9: (2172, 265),
                        10: (2388, 291), 11: (2616, 320), 12: (2868, 351), 13: (3144, 386),
                        14: (3456, 423), 15: (3792, 465), 16: (4164, 511)},
                       2200, 7500),
        TT.DAGGER_DUCHESS: ({9: (2298, 89), 10: (2527, 97), 11: (2768, 107), 12: (3035, 118),
                             13: (3327, 129), 14: (3657, 142), 15: (4013, 156),
                             16: (4406, 171)},
                            500, 7500),
        TT.ROYAL_CHEF: ({9: (2244, 90), 10: (2467, 99), 11: (2703, 109), 12: (2963, 119),
                         13: (3248, 131), 14: (3571, 144), 15: (3918, 158), 16: (4302, 173)},
                        1000, 7500),
    }
    KING = {1: (2400, 50), 2: (2568, 54), 3: (2736, 58), 4: (2904, 62), 5: (3096, 67),
            6: (3312, 72), 7: (3528, 78), 8: (3768, 84), 9: (4008, 90), 10: (4392, 99),
            11: (4824, 109), 12: (5304, 119), 13: (5832, 131), 14: (6408, 144),
            15: (7032, 158), 16: (7728, 173)}

    def test_tower_troop_tables_at_every_level(self):
        for selection, (table, hit_speed, range_) in self.TABLES.items():
            troop = TT.tower_troop(selection)
            self.assertEqual(sorted(table), list(range(troop.min_level, troop.max_level + 1)))
            for level, stats in table.items():
                self.assertEqual(TT.princess_stats(selection, level), stats, (selection, level))
            battle = Battle(tower_troops=(selection, selection), tower_levels=(16, 16))
            for unit in _princesses(battle, 0):
                self.assertEqual((unit.hp.maximum, unit.config.hit_speed, unit.config.range),
                                 (table[16][0], hit_speed, range_), selection)

    def test_king_table_at_every_level(self):
        self.assertEqual({lv: TT.king_stats(lv) for lv in range(1, 17)}, self.KING)
        for level in (1, 11, 16):
            king = _king(Battle(king_levels=(level, level), tower_levels=(11, 11)), 0)
            self.assertEqual((king.hp.maximum, king.config.hit_speed, king.config.range),
                             (self.KING[level][0], 1000, 7000))

    def test_footage_full_hp_reads(self):
        for selection, level, hp in ((TT.ROYAL_CHEF, 16, 4302), (TT.DAGGER_DUCHESS, 15, 4013),
                                     (TT.DAGGER_DUCHESS, 16, 4406), (TT.CANNONEER, 14, 3456),
                                     (TT.CANNONEER, 15, 3792), (TT.CANNONEER, 16, 4164)):
            self.assertEqual(TT.princess_stats(selection, level)[0], hp)

    def test_footage_chef_2834_is_the_pre_release_build(self):
        # INj52zO7M3A / FugnB1anRc4 (published 2024-12-12, creator previews) show a level-11
        # Chef at 2834: the pre-release value, cut to 2703 before launch (2024-12-12). It is
        # the row base 1300 instead of 1240 on the same curve (2703 x 1300 / 1240 = 2833.7),
        # matches no live level, and is not an event doubling (2 x 2703 = 5406).
        chef = {TT.princess_stats(TT.ROYAL_CHEF, lv)[0] for lv in range(9, 17)}
        self.assertNotIn(2834, chef)
        self.assertEqual(round(2703 * 1300 / 1240), 2834)
        self.assertEqual(TT.princess_stats(TT.ROYAL_CHEF, 11)[0], 2703)
        # Event modes double the towers: Princess 11 = 6104 on the footage.
        self.assertEqual(2 * TT.princess_stats(TT.PRINCESS, 11)[0], 6104)


class KingLevelTest(unittest.TestCase):
    """The King Tower's level is chosen apart from the tower troop's (Battle, Bridge,
    replay_from_seed, CrsimEnv), and refused outside 1..16 even when the princess slots
    do not borrow it."""

    def test_out_of_range_or_non_integer_king_level_is_refused(self):
        for kings in ((0, 11), (11, 17), (11.0, 11), (True, 11), ("11", 11), (11,), (11, 11, 11)):
            with self.assertRaises(ValueError, msg=kings):
                Battle(king_levels=kings, tower_levels=(11, 11))
        with self.assertRaises(ValueError):
            TT.check_king_level(17)

    def test_battle_king_and_tower_levels_are_separate(self):
        battle = Battle(king_levels=(16, 9), tower_troops=(TT.ROYAL_CHEF, TT.CANNONEER),
                        tower_levels=(11, 15))
        self.assertEqual([_king(battle, s).hp.maximum for s in (0, 1)], [7728, 4008])
        self.assertEqual([u.hp.maximum for u in _princesses(battle, 0)], [2703, 2703])
        self.assertEqual([u.hp.maximum for u in _princesses(battle, 1)], [3792, 3792])

    def test_bridge_replay_and_env_take_king_levels(self):
        from crsim.bridge import Bridge, replay_from_seed
        bridge = Bridge(king_levels=(14, 12), tower_levels=(11, 11))
        self.assertEqual([_king(bridge.battle, s).hp.maximum for s in (0, 1)], [6408, 5304])
        bridge.seed(5)  # a re-seed keeps the king levels
        self.assertEqual([_king(bridge.battle, s).hp.maximum for s in (0, 1)], [6408, 5304])
        replayed = replay_from_seed([], king_levels=(15, 13), tower_levels=(11, 11))
        self.assertEqual([_king(replayed.battle, s).hp.maximum for s in (0, 1)], [7032, 5832])
        try:
            from crsim.env import CrsimEnv
        except ImportError as exc:  # numpy is optional for the engine
            self.skipTest(str(exc))
        env = CrsimEnv(king_levels=(16, 10), tower_levels=(11, 11))
        env.reset(seed=3)
        self.assertEqual([_king(env.bridge.battle, s).hp.maximum for s in (0, 1)], [7728, 4392])


if __name__ == "__main__":
    unittest.main()
