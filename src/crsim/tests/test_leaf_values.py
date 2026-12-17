"""The unit prices behind the leaf scores ``cost`` and ``pro`` (crsim.rl.leaf_values)."""

import json
import math
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from crsim import evolution  # noqa: E402
from crsim.battle import COST, Battle  # noqa: E402
from crsim.card_data_all import HERO_CARDS, cost as shipped_cost  # noqa: E402
from crsim.match_side import EVOLUTION_SLOT, HERO_SLOT  # noqa: E402
from crsim.rl import bots as B  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import leaf_values as V  # noqa: E402
from crsim.rl import search as S  # noqa: E402

with open(os.path.join(ROOT, "src", "crsim", "rl", "data", "pro_counts.json"), encoding="utf-8") as _f:
    LADDER = sorted(json.load(_f)["place"])
FILL = ("Knight", "Archers", "Giant", "Zap", "Cannon", "Minions", "Bomber", "Valkyrie")
SLACK = 1.0           # the first Barbarian of a hut, the Witch's first four skeletons


def forms():
    for name in LADDER:
        yield name, 0
        if evolution.evolved_spell(name) is not None:
            yield name, EVOLUTION_SLOT
        if name in HERO_CARDS:
            yield name, HERO_SLOT


def played(name, flag):
    """A battle in which side 0 has just played the card, or None (Mirror)."""
    deck = [name] + [c for c in FILL if c != name][:7]
    battle = Battle(decks=(deck, list(FILL)), slot_flags=([flag] + [0] * 7, None),
                    heroes={name} if flag == HERO_SLOT else None)
    side = battle.sides[0]
    if flag == EVOLUTION_SLOT:
        side.evolution_counts[0] = 9
    side.hand.slots, side.hand.queue, side.hand.cooldown_ms = [0, 1, 2, 3], [4, 5, 6, 7], 0
    for _ in range(5):
        battle.step()
    side.elixir = 100000
    return battle if any(battle.play_card(0, name, *at) for at in ((9000, 12000), (4500, 12500))) else None


def ours(battle):
    return [u for u in battle.units
            if u.side == 0 and u.kind not in ("king", "princess") and u.hp is not None and not u.dead]


class PriceRulesTest(unittest.TestCase):
    """Over every ladder card as it is, evolved and as a hero."""

    def test_no_card_is_worth_more_than_it_costs_nor_its_remains_more_than_half(self):
        seen, over, remains, unknown = 0, {}, {}, set()
        for name, flag in forms():
            battle = played(name, flag)
            if battle is None:
                continue
            price = COST.get(name) or shipped_cost(name)
            known = set()
            for _ in range(120):                            # a spell's flight
                battle.step()
                if ours(battle):
                    break
            else:
                continue                                    # a spell that leaves nobody
            seen += 1
            for _ in range(22):                             # the whole group, deployed
                battle.step()
            most = V.units(battle, "cost")[0]
            if most > price + SLACK:
                over[name, flag] = (round(most, 2), price)
            for k in range(160):                            # later spawns and the ability
                battle.sides[0].elixir = 100000
                for u in ours(battle) if k % 40 == 0 else ():
                    if u.ability_charges:
                        battle.activate_ability(u.id)
                battle.step()
                known |= {(u.row, u.card) for u in ours(battle)}
            while ours(battle):                             # each generation dies
                before = {u.id for u in battle.units}
                for u in ours(battle):
                    u.hp.hit_points = 0
                made = {}
                for _ in range(25):
                    battle.step()
                    made.update({u.id: u for u in ours(battle) if u.id not in before})
                known |= {(u.row, u.card) for u in made.values()}
                worth = sum(V.unit_worth(u, "cost") for u in made.values())
                if worth > price / 2 + 1e-6:
                    remains[name, flag] = (round(worth, 2), price)
                if len(known) > 40:
                    break
            for row, card in known:
                if card not in V.PRICES and row not in V.PRICES and B._card_cost(card) > 20 \
                        and B.unit_value(card) == 3.0:
                    unknown.add((name, row, card))
        self.assertGreater(seen, 150)
        self.assertEqual((over, remains, unknown), ({}, {}, set()))

    def test_known_mistakes_of_the_old_prices(self):
        for card, old, new in (("LavaPups", 7, 0.5), ("Golemite", 8, 1), ("IceWizard", 7, 3),
                               ("GoblinDummy", 3, 0), ("GiantSkeletonBomb", 6, 0)):
            self.assertEqual((B.unit_value(card), V.cost(card, card)), (old, new), card)
        for card in ("Knight", "HogRider", "Skeleton", "Golem", "Cannon"):      # right already
            self.assertEqual(V.cost(card, card), B.unit_value(card))


class ScoreTest(unittest.TestCase):
    def _board(self, *plays):
        battle = Battle()
        for side, card, x, y in plays:
            battle._spawn(side, card, x, y, deploy_ms=0)
        return battle

    def test_only_the_units_differ_between_basic_and_cost(self):
        for enemy, gap in (("Knight", 0.0), ("IceWizard", 4.0)):
            battle = Battle()
            root = S.score_state(battle, 0)
            battle._spawn(1, enemy, 9000, 25000, deploy_ms=0)
            v = {s: 6 * math.atanh(S.leaf_value(battle, 0, root, S.SearchConfig(score=s)))
                 for s in ("basic", "cost")}
            self.assertAlmostEqual(v["cost"] - v["basic"], gap, places=6)

    def test_pro_reads_the_table_and_counts_both_sides_elixir(self):
        table = V.pro_table()
        battle = Battle()
        root = {**S.score_state(battle, 0), "their_elixir": 5.0}
        battle._spawn(0, "Giant", 9000, 8000, deploy_ms=0)
        model = type("M", (), {"elixir": 7.0})()
        v = 6 * math.atanh(S.leaf_value(battle, 0, root, S.SearchConfig(score="pro"), model))
        self.assertAlmostEqual(v, table["worth"]["Giant"] - 2 * table["elixir"], places=6)

    def test_a_clone_is_worth_a_quarter(self):
        battle = self._board((0, "Giant", 9000, 8000))
        giant = ours(battle)[0]
        whole = V.unit_worth(giant, "cost")
        battle._mark_clone(giant)
        self.assertEqual(V.unit_worth(giant, "cost"), whole / 4)


class PlayerTest(unittest.TestCase):
    """The settings reach every way of simulating, and leave the default as it was."""

    def test_they_work_with_the_plain_look_siege_and_deep(self):
        import test_decision_siege as T
        obs, ctx, _ = T.board("Xbow")
        for extra in ("", ",siege=160", ",deep=120", ",quiet=100,tail=0.5"):
            found = {}
            for score in ("basic", "cost", "pro"):
                found[score] = T.decide(T.BASE + extra + ",score=" + score, obs, ctx)[1]
            self.assertEqual(found["basic"], T.decide(T.BASE + extra, obs, ctx)[1], extra)
            towers = [{k: (o["our_tower_damage"], o["enemy_tower_damage"]) for k, o in f.items()}
                      for f in found.values()]
            if "deep" not in extra:                          # deep picks its best few by the score
                self.assertEqual(towers[0], towers[1], extra)
                self.assertEqual(towers[0], towers[2], extra)
            self.assertNotEqual(found["basic"], found["pro"], extra)
        with self.assertRaises(ValueError):
            D.make_player(T.BASE + ",score=costs")

    def test_the_pool_scores_the_same(self):
        import test_decision_siege as T
        from crsim.rl.lookahead_pool import LookaheadPool
        obs, ctx, view = T.board("Xbow")
        me = D.make_player(T.BASE)
        me.reset(5)
        me.expert._track(ctx)
        for score in ("cost", "pro"):
            out = []
            pool = LookaheadPool(2)
            self.addCleanup(pool.close)
            for p in (None, pool):
                options = D.offer(me.expert, obs, ctx, view, me.cfg)
                D.add_lookahead(ctx._env, 0, me.expert, options, 60, 7, 2, 5, p, score=score)
                out.append([o.outcome for o in options])
            self.assertEqual(*out)


if __name__ == "__main__":
    unittest.main()
