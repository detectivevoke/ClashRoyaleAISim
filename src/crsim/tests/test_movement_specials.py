# Audit of the special movement columns the shipped rows publish, and of what the
# battle actually does with them.
#
# Method: every row is read from card_data_all.CARDS (generated from the shipped
# tables).  Each mechanic then gets a controlled battle: the card is made with
# Battle._spawn (bypassing the deck and the deploy-column rule) and stepped at
# 50 ms ticks.  Numbers below are measured, not derived from the rows.
#
# Mechanic  row(s)                                  published       measured
# --------  --------------------------------------  --------------  -------------------------------
# charge    Prince, DarkPrince, BattleRam, Ram       300/350 range   never; charge_progress keeps -1
#           (+ PrinceBuff/Prince_Chess/... rows)    dmg_special      first hit is base damage
# dash      Assassin, GoldenKnight, MegaKnight       320/310/444     never; no DASHING state
#           (+ SuperHogRider_Terry)                 radius/push      first hit is base damage, no area/push
# jump      Prince, DarkPrince, Ram, HogRider, ...   4000 @ 160      real JUMPING state on a water
#           MegaKnight (flag False, height 3000)   3000 @ 250       route node; arc never written to z
# flying    23 rows                                 1500-4000       z = published height; direct path, layers
# tunnel    Miner, GoblinDrillDig                    650/300         real SPAWN_PATHFIND + UNTARGETABLE
# invis.    Ghost (Royal Ghost)                     Invisibility    never; HIDDEN never set
#
# Flying is no longer a gap: 16ca7f1 creates every air row at its published
# height, the contact passes skip an air/ground pair, and SkeletonBalloon's
# FlyDirectPaths aims at its reference point instead of the next route node.
# The remaining gaps (pinned below, not fixed here):
#   * charge_range / damage_special / charge_speed_multiplier are never read by
#     battle.py; a charge never starts, never speeds the unit up and never pays
#     the special damage.  Prince/DarkPrince/RamRider/BattleRam are ordinary
#     walkers with their base damage.
#   * dash_constant_time / dash_damage / dash_radius / dash_push_back /
#     dash_immune_to_damage_time / dash_min/max_range are never read.  No card
#     ever enters DASHING; Bandit/GoldenKnight/MegaKnight land a normal single
#     target hit for base damage with no dash area, push or untargetability.
#   * (Fixed at 236822a) jumping is gated on the row's jump_enabled, so
#     MegaKnight (False) no longer jumps.  HogRider still does not jump: its
#     curated row lacks jump_enabled (pinned as an expected failure).
#   * (2026-12-01) engine-dash (5b72e79) wired charge bookkeeping and dashes;
#     the charge/dash/jump pins below were re-measured, see each table.
#   * The jump distance is measured in jump_samples, but entity.z is never
#     written (it stays 0), so the arc has no collision/push effect.
#   * Ghost publishes buff_when_not_attacking=Invisibility/1800 ms; the engine
#     has no timer for it, HIDDEN is never set and enemies hit the Ghost while
#     it walks.
#   * Miner's tunnel is implemented: state SPAWN_PATHFIND, UNTARGETABLE, 650
#     pathfind speed, surfacing at the played point, 1000 ms deploy, then damage
#     lands normally.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, _rarity, _stat
from crsim.card_data_all import CARDS, COSTS, SPAWN_ALL, resolve
from crsim.entity import GridEntity, has_flag
from crsim.movement import (
    AlignedStaticCheck, MovementGlobals, MovementState, Route,
    avoidance, push_pass, select_waypoint,
)

TICK_MS = 50
TOWER = (3500, 25500)
OWN_START = (3500, 22000)
CANNON = (9000, 18000)
LOG = "LogProjectileRolling"


def _card_rows():
    """Rows reachable from a shipped card name (the deck surface) or a summon."""
    rows = {resolve(name) for name in COSTS}
    for entry in SPAWN_ALL.values():
        for name, _, _ in entry.get("children", []):
            rows.add(resolve(name))
    return rows


def _published(predicate):
    return {name for name, row in CARDS.items() if predicate(row)}


def _spawn(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, deploy_ms=0, **kwargs)
    return [u for u in battle.units if u.card == card and u.side == side][-1]


def _left_princess(battle):
    return next(u for u in battle.units if u.side == 1 and u.slot == "left")


def _log_battle():
    battle = Battle(decks=((LOG,) * 8, ("Knight",) * 8))
    side = battle.sides[0]
    index = battle._deck_index(0, LOG)
    side.elixir = 100000
    side.hand.slots[0] = index
    side.deck[index].cost = battle._cost(LOG)
    return battle


def _first_tower_hit(card, ticks=120):
    """Walk a card at the left princess and pin the first hit that lands."""
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
    tower = _left_princess(battle)
    unit = _spawn(battle, 0, card, *OWN_START)
    states = set()
    progress = set()
    previous = tower.hp.hit_points
    for tick in range(1, ticks + 1):
        battle.step()
        states.add(unit.entity.state)
        progress.add(unit.movement.charge_progress)
        drop = previous - tower.hp.hit_points
        if drop > 5:
            distance = ((unit.entity.x - tower.entity.x) ** 2
                        + (unit.entity.y - tower.entity.y) ** 2) ** 0.5
            return {
                "tick": tick,
                "drop": drop,
                "x": unit.entity.x,
                "y": unit.entity.y,
                "distance": distance,
                "damage": unit.damage,
                "unit": unit,
                "states": states,
                "progress": progress,
            }
        previous = tower.hp.hit_points
    raise AssertionError("%s never hit the princess tower" % card)


class PublishedRowsTest(unittest.TestCase):
    """The rows that publish each special movement column."""

    def test_charge_rows(self):
        rows = _published(lambda r: (r.get("charge_range") or 0) > 0)
        # Re-pinned 2026-12 (real game > crforge): the charge columns now come
        # from the shipped Common-rebased table rows (13cfed7), not the 2023
        # card-rarity bases; DarkPrinceHero_Mount now carries its shipped
        # ChargeRange. PrinceBuff / Prince_Chess are event rows with no table row.
        self.assertEqual(rows, {
            "BattleRam", "DarkPrince", "DarkPrinceHero", "DarkPrinceHero_Mount",
            "Prince", "PrinceBuff", "Prince_Chess", "Ram",
        })
        # damage_special re-pinned to the shipped tables' level-one values
        # (troop-mech-b); PrinceBuff / Prince_Chess have no table row.
        # The hero mount's shipped ChargeRange 250 / DamageSpecial 140 joined
        # with the shipped-rows landing (2026-12).
        expected = {
            # charge_range re-pinned to the shipped tables (prince.toml 250,
            # dark_prince.toml 300, ram_rider.toml [Ram] 250 = wiki Charge Range
            # 2.5 / 3 / 2.5 tiles; were the 2023 300 / 350 / 300; troop-mech-c).
            "Prince": (250, 306, 200),
            "DarkPrince": (300, 208, 200),
            "BattleRam": (300, 224, 200),
            "Ram": (250, 212, 200),
            "PrinceBuff": (300, 490, 200),
            "Prince_Chess": (300, 490, 200),
            "DarkPrinceHero": (300, 208, 200),
            "DarkPrinceHero_Mount": (250, 140, 200),
        }
        actual = {name: (CARDS[name]["charge_range"], CARDS[name]["damage_special"],
                         CARDS[name]["charge_speed_multiplier"]) for name in rows}
        self.assertEqual(actual, expected)

    def test_dash_rows(self):
        rows = _published(lambda r: (r.get("dash_constant_time") or 0) > 0
                          or (r.get("dash_damage") or 0) > 0)
        # Re-pinned 2026-12 (real game > crforge): dash columns from the
        # shipped Common-rebased rows (Bandit 152 -> 389, GK 131 -> 335, MK
        # 210 -> 537 at level 11); BossBandit now carries its shipped dash.
        self.assertEqual(rows, {"Assassin", "BossBandit", "GoldenKnight", "MegaKnight",
                                "SuperHogRider_Terry"})
        expected = {
            # dash_damage re-pinned to the shipped tables (troop-mech-b).
            # Assassin dash_immune_to_damage_time 100 -> 150 and BossBandit's
            # dash range 3500-6000 / immunity 150 re-pinned to the shipped tables
            # (assassin.toml / boss_bandit.toml DashImmuneToDamageTime 150,
            # DashMinRange 3500, DashMaxRange 6000; wiki: Boss Bandit dashes
            # 3.5-6 tiles like the Bandit; troop-mech-c).
            "Assassin": (0, 152, 0, 0, 3500, 6000, 150),
            "BossBandit": (0, 192, 0, 0, 3500, 6000, 150),
            "GoldenKnight": (0, 131, 0, 2000, 0, 0, 100),
            "MegaKnight": (800, 210, 2200, 1000, 3500, 5000, 0),
            "SuperHogRider_Terry": (1000, 500, 2200, 2000, 0, 0, 100),
        }
        keys = ("dash_constant_time", "dash_damage", "dash_radius", "dash_push_back",
                "dash_min_range", "dash_max_range", "dash_immune_to_damage_time")
        actual = {name: tuple(CARDS[name].get(key, 0) for key in keys) for name in rows}
        self.assertEqual(actual, expected)

    def test_jump_rows(self):
        rows = _published(lambda r: (r.get("jump_height") or 0) > 0
                          or r.get("jump_enabled"))
        self.assertEqual(rows, {
            "DarkPrince", "DarkPrinceHero", "DarkPrinceHero_Mount", "Event_VoodooHog",
            "HogRider", "MegaKnight", "Prince", "PrinceBuff", "Prince_Chess", "Ram",
            "RoyalHog", "SuperHogRider", "SuperHogRider_Terry", "VoodooHog",
        })
        self.assertEqual(CARDS["Prince"]["jump_height"], 4000)
        self.assertEqual(CARDS["Prince"]["jump_speed"], 160)
        self.assertTrue(CARDS["Prince"]["jump_enabled"])
        # The two rows the engine jumps although the row forbids it.
        self.assertEqual((CARDS["MegaKnight"]["jump_height"],
                          CARDS["MegaKnight"]["jump_speed"],
                          CARDS["MegaKnight"]["jump_enabled"]), (3000, 250, False))
        self.assertEqual((CARDS["SuperHogRider_Terry"]["jump_height"],
                          CARDS["SuperHogRider_Terry"]["jump_enabled"]), (30000, False))
        # A charge row with no jump column at all.
        self.assertEqual(CARDS["BattleRam"]["jump_height"], 0)

    def test_flying_rows(self):
        rows = _published(lambda r: (r.get("flying_height") or 0) > 0)
        self.assertEqual(len(rows), 23)
        self.assertEqual({CARDS[name]["flying_height"] for name in rows},
                         {1500, 2000, 2500, 3000, 3100, 3500, 4000})
        self.assertEqual(CARDS["Minion"]["flying_height"], 1500)
        self.assertEqual(CARDS["BabyDragon"]["flying_height"], 3500)
        self.assertEqual(CARDS["Balloon"]["flying_height"], 3000)

    def test_spawn_pathfind_rows(self):
        rows = _published(lambda r: (r.get("spawn_pathfind_speed") or 0) > 0)
        self.assertEqual(rows, {"Miner", "GoblinDrillDig"})
        self.assertEqual(CARDS["Miner"]["spawn_pathfind_speed"], 650)
        self.assertEqual(CARDS["Miner"]["speed"], 90)
        self.assertEqual(CARDS["GoblinDrillDig"]["spawn_pathfind_speed"], 300)

    def test_royal_ghost_publishes_invisibility_not_a_jump(self):
        self.assertEqual(resolve("Royal Ghost"), "Ghost")
        row = CARDS["Ghost"]
        self.assertEqual((row["jump_height"], row["jump_enabled"]), (0, False))
        self.assertEqual((row["dash_damage"], row["charge_range"]), (0, 0))
        self.assertEqual(row["buff_when_not_attacking"], "Invisibility")
        self.assertEqual(row["buff_when_not_attacking_time"], 1800)
        self.assertEqual(row["area_damage_radius"], 1000)

    def test_rows_without_a_playable_card(self):
        cards = _card_rows()
        cases = {
            "charge": (_published(lambda r: (r.get("charge_range") or 0) > 0)
                       - cards, {"DarkPrinceHero", "DarkPrinceHero_Mount", "Prince_Chess"}),
            "dash": (_published(lambda r: (r.get("dash_constant_time") or 0) > 0
                                or (r.get("dash_damage") or 0) > 0) - cards, set()),
            "jump": (_published(lambda r: (r.get("jump_height") or 0) > 0
                                or r.get("jump_enabled")) - cards,
                     {"DarkPrinceHero", "DarkPrinceHero_Mount", "Event_VoodooHog",
                      "Prince_Chess", "VoodooHog"}),
            "flying": (_published(lambda r: (r.get("flying_height") or 0) > 0) - cards,
                       # MinionGiant left 2026-12: a playable card since its
                       # shipped ManaCost 4 is read (9bbec69).
                       {"BalloonHero", "LavaPups", "MegaMinionHero",
                        "PhoenixNoRespawn", "SpearGoblinGiant", "SuperLavaHound2",
                        "WizardHero_air", "YetAnotherBat"}),
            "spawn_pathfind": (_published(
                lambda r: (r.get("spawn_pathfind_speed") or 0) > 0) - cards, set()),
        }
        for label, (actual, expected) in cases.items():
            self.assertEqual(actual, expected, label)


class ChargeTest(unittest.TestCase):
    """The four playable charge rows never charge."""

    # Measured against the left princess: tick, base damage, hit position.
    # Ram re-pinned 2026-12-01 from (1735, 22551): its walk moved with the
    # engine-dash movement wave (5b72e79); tick and base damage are unchanged.
    MEASURED = {
        "Prince": (16, (3576, 22345)),
        "DarkPrince": (21, (3625, 22758)),
        "BattleRam": (23, (3666, 23289)),
        # Ram re-pinned 29 / (1341, 23300) -> 31 / (3651, 23112) after the spawner
        # due gate (B1): Ram no longer fires RamRider as a free spawner child.
        "Ram": (31, (3651, 23112)),
    }

    def test_charge_is_never_wired_into_a_unit(self):
        for card, (published_range, special, multiplier) in (
                # Prince/DarkPrince/Ram ranges re-pinned to the shipped tables
                # (250/300/250, wiki Charge Range 2.5/3/2.5; troop-mech-c).
                ("Prince", (250, 306, 200)),
                ("DarkPrince", (300, 208, 200)),
                ("BattleRam", (300, 224, 200)),
                ("Ram", (250, 212, 200))):
            self.assertEqual((CARDS[card]["charge_range"], CARDS[card]["damage_special"],
                              CARDS[card]["charge_speed_multiplier"]),
                             (published_range, special, multiplier), card)
            battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
            unit = _spawn(battle, 0, card, *OWN_START)
            # with_charge is never called; the row's range does not reach the unit.
            self.assertEqual(unit.movement_config.charge_range, 0, card)
            # SpeedConfig keeps its default 100, not the row's 200.
            self.assertEqual(unit.speed_config.charge_speed_multiplier, 100, card)
            # CHARGE_INACTIVE is -1 and stays there until the first hit.
            self.assertEqual(unit.movement.charge_progress, -1, card)

    def test_each_charge_row_lands_base_damage_at_a_distance_beyond_its_charge_range(self):
        for card, (tick, position) in self.MEASURED.items():
            hit = _first_tower_hit(card)
            self.assertEqual(hit["tick"], tick, card)
            self.assertEqual((hit["x"], hit["y"]), position, card)
            # The tower has no decay, so the drop is exactly the attack damage.
            self.assertEqual(hit["drop"], hit["damage"], card)
            self.assertEqual(hit["damage"], hit["unit"].damage, card)
            # The row publishes a special hit and a 300/350 trigger; neither is used.
            # (damage_special is a level-1 column, so it is not comparable to the
            # level-11 damage; only the fact that it is a different number matters.)
            self.assertNotEqual(CARDS[card]["damage_special"], hit["damage"], card)
            self.assertGreater(hit["distance"], CARDS[card]["charge_range"], card)
            self.assertNotIn(S.DASHING, hit["states"], card)
            # Re-pinned 2026-12-01 (was {-1}): since engine-dash (5b72e79) the
            # charge bookkeeping runs, so charge_progress ramps from 0. None of
            # these short walks reaches crforge's CHARGE_COMPLETE = 10000
            # (MovementState.java:40; ChargeRange is a tenth of the walk,
            # UnitData.java:188), so base damage is the crforge-correct hit.
            self.assertGreater(max(hit["progress"]), 0, card)
            self.assertLess(max(hit["progress"]), 10000, card)

    def test_battle_ram_dies_on_its_own_kamikaze_hit(self):
        hit = _first_tower_hit("BattleRam")
        self.assertTrue(hit["unit"].dead)
        self.assertEqual(hit["drop"], 286)


class DashTest(unittest.TestCase):
    """Bandit, Golden Knight and Mega Knight walk; no dash ever happens."""

    # (tick, tower drop, hit position, distance, dashed).
    # GoldenKnight re-pinned 2026-12-01 from (13, 168, (3597, 22522), 2979.6):
    # since the dash wiring (52aaee9, engine-dash 5b72e79) a row with no
    # published dash range dashes at contact (crforge DashStart; pinned in
    # test_dash.GoldenKnightDashTest), so its first tower hit is the level-11
    # dash landing (793 = scaled dash_damage 310) at tick 2. Assassin and
    # MegaKnight start inside their 3500 min dash range and walk.
    # GoldenKnight re-pinned 2026-12-01 (red on main since
    # 2e61290 "no dash on ordinary attacks": only a DashCooldown row dashes
    # from its attack) back to its walking hit, measured on the merged engine:
    # tick 13, drop 168 (its ordinary hit), (3597, 22522), 2979.6, no dash.
    MEASURED = {
        "Assassin": (22, 194, (3670, 23236), 2270.4, False),
        "GoldenKnight": (13, 168, (3597, 22522), 2979.6, False),
        "MegaKnight": (20, 268, (3604, 22581), 2920.9, False),
    }

    def test_dash_is_never_wired_into_a_unit(self):
        for card in ("Assassin", "GoldenKnight", "MegaKnight"):
            battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
            unit = _spawn(battle, 0, card, *OWN_START)
            self.assertEqual(unit.movement_config.dash_constant_time, 0, card)
            self.assertEqual(unit.speed_config.jump_speed,
                             CARDS[card].get("jump_speed", 0) or 0, card)

    def test_each_dash_row_lands_a_normal_single_target_hit(self):
        for card, (tick, damage, position, distance, dashed) in self.MEASURED.items():
            hit = _first_tower_hit(card)
            self.assertEqual(hit["tick"], tick, card)
            self.assertEqual((hit["x"], hit["y"]), position, card)
            self.assertEqual(hit["drop"], damage, card)
            self.assertAlmostEqual(hit["distance"], distance, places=1)
            self.assertEqual(S.DASHING in hit["states"], dashed, card)
            if dashed:
                # The dash landing pays more than the ordinary hit.
                self.assertGreater(hit["drop"], hit["damage"], card)
            else:
                # A walker's first hit is its ordinary single-target hit.
                self.assertEqual(hit["drop"], hit["damage"], card)
                # Compare at the unit's level: the column is a level-1 base.
                self.assertGreater(_stat(CARDS[card]["dash_damage"], 11,
                                         _rarity(card), 1), hit["damage"], card)
            self.assertFalse(has_flag(hit["unit"].entity, "UNTARGETABLE"), card)

    def test_golden_knight_dash_pushback_is_not_applied_to_its_victim(self):
        battle = Battle(decks=(("GoldenKnight",) * 8, ("Cannon",) * 8))
        cannon = _spawn(battle, 1, "Cannon", *CANNON)
        unit = _spawn(battle, 0, "GoldenKnight", 9000, 15000)
        previous = cannon.hp.hit_points
        for _ in range(40):
            battle.step()
            if previous - cannon.hp.hit_points > 5:
                break
            previous = cannon.hp.hit_points
        self.assertEqual((cannon.entity.x, cannon.entity.y), CANNON)
        self.assertEqual(CARDS["GoldenKnight"]["dash_push_back"], 2000)
        self.assertGreater(previous - cannon.hp.hit_points, 5)

    def test_mega_knight_dash_radius_does_not_damage_a_bystander(self):
        # 1900 units from the target: inside the row's 2200 dash radius, outside
        # MegaKnight's ordinary 1300 area.
        battle = Battle(decks=(("MegaKnight",) * 8, ("Cannon",) * 8))
        target = _spawn(battle, 1, "Cannon", 9000, 18000)
        bystander = _spawn(battle, 1, "Cannon", 9000, 19900)
        unit = _spawn(battle, 0, "MegaKnight", 9000, 15000)
        previous = [target.hp.hit_points, bystander.hp.hit_points]
        for _ in range(40):
            battle.step()
            drops = [previous[i] - (target, bystander)[i].hp.hit_points for i in (0, 1)]
            if drops[0] > 5:
                break
            previous = [target.hp.hit_points, bystander.hp.hit_points]
        self.assertEqual(drops[0], unit.damage + 1)  # one point of Cannon decay
        self.assertEqual(drops[1], 1, "the dash radius damaged a bystander")
        self.assertEqual(CARDS["MegaKnight"]["dash_radius"], 2200)
        self.assertEqual(CARDS["MegaKnight"]["area_damage_radius"], 1300)


class JumpTest(unittest.TestCase):
    """The jump arc is real; its trigger and height bookkeeping are not."""

    # Prince spawned at (9000, 14000), no enemy.
    # Re-measured 2026-12-01 (the old pin jumped on tick 1 from (9018, 14056)
    # and landed at tick 20 after 3202 units). Since engine-dash c978622
    # ("drop the bank-distance and water-goal guards from the river jump") the
    # jump follows crforge crossWaterByJumping: it fires on the first visit
    # whose next waypoint is water and flies straight to the first land cell
    # beyond the river (pinned in test_pathfinding_parity
    # cross_water_by_jumping_targets_the_first_land_cell_beyond_the_river).
    # The Prince walks one tick, jumps on tick 2 at 160 a tick along the
    # diagonal to that cell, and lands (MOVING) on tick 29 past row 33.
    PRINCE_TICKS = {
        1: (9042, 14042, S.MOVING, 60, 0),
        2: (9084, 14084, S.JUMPING, 160, 0),
        3: (9197, 14197, S.JUMPING, 160, 1),
        4: (9310, 14310, S.JUMPING, 160, 2),
        28: (12022, 17022, S.JUMPING, 160, 26),
        29: (12135, 17135, S.MOVING, 60, 26),
        30: (12177, 17177, S.MOVING, 60, 26),
    }
    PRINCE_HEIGHTS = [500, 1000, 1500, 1750, 2250, 2500, 2750, 3000, 3250,
                      3500, 3750, 3750, 4000, 4000, 4000, 3750, 3750, 3500,
                      3250, 3000, 2750, 2500, 2250, 1750, 1500, 1000]

    def test_prince_jump_is_pinned_tick_by_tick(self):
        battle = Battle(decks=(("Prince",) * 8, ("Knight",) * 8))
        unit = _spawn(battle, 0, "Prince", 9000, 14000)
        for tick in range(1, 31):
            battle.step()
            if tick in self.PRINCE_TICKS:
                expected = self.PRINCE_TICKS[tick]
                actual = (unit.entity.x, unit.entity.y, unit.entity.state,
                          unit.movement_queries.speed_budget(),
                          len(unit.movement.jump_heights))
                self.assertEqual(actual, expected, "tick %d" % tick)
            # The jump's z is never written: the arc lives only in jump_heights.
            self.assertEqual(unit.entity.z, 0, "tick %d" % tick)
            self.assertFalse(has_flag(unit.entity, "UNTARGETABLE"), "tick %d" % tick)
        self.assertEqual(unit.movement.jump_total_distance, 4477)  # was 3202
        self.assertEqual(unit.movement.jump_heights, self.PRINCE_HEIGHTS)
        self.assertEqual(CARDS["Prince"]["jump_height"], 4000)
        self.assertEqual(CARDS["Prince"]["jump_speed"], 160)

    # Re-pinned 2026-12-01 (was "jump_enabled == jump_height > 0, the row's
    # JumpEnabled ignored"): since 236822a the engine gates jumping on the
    # row's JumpEnabled, as crforge does (UnitRecords.java:626,
    # CharacterEntity.java:674).
    def _jump_config(self, card):
        battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
        unit = _spawn(battle, 0, card, 9000, 14000)
        return unit.movement_config.jump_height, unit.movement_config.jump_enabled

    def test_jump_is_enabled_from_the_rows_jump_enabled_flag(self):
        for card, published_flag, height in (
                ("Prince", True, 4000),
                ("DarkPrince", True, 4000),
                ("MegaKnight", False, 3000),   # height but row says False
                ("BattleRam", False, 0)):      # no jump column at all
            self.assertEqual(bool(CARDS[card].get("jump_enabled")), published_flag, card)
            self.assertEqual(self._jump_config(card), (height, published_flag), card)

    def test_hog_rider_jump_enabled_follows_its_row(self):
        # Fixed 2026-12 (9d8728b): the curated card_data.CARDS HogRider row
        # lacked jump_enabled and shadowed the generated JumpEnabled = True, so
        # the HogRider never jumped the river. The curated row now carries it.
        self.assertTrue(CARDS["HogRider"]["jump_enabled"])
        self.assertEqual(self._jump_config("HogRider"), (4000, True))

    def test_mega_knight_does_not_jump_under_its_published_false_flag(self):
        # Inverted 2026-12-01 (was "jumps despite its false flag"): MegaKnight's
        # row has JumpEnabled = False, so since 236822a it walks to the bridge
        # like crforge (UnitRecords.java:626, CharacterEntity.java:674).
        self.assertFalse(CARDS["MegaKnight"]["jump_enabled"])
        battle = Battle(decks=(("MegaKnight",) * 8, ("Knight",) * 8))
        unit = _spawn(battle, 0, "MegaKnight", 9000, 14000)
        states = set()
        for _ in range(20):
            battle.step()
            states.add(unit.entity.state)
            self.assertEqual(unit.entity.z, 0)
        self.assertNotIn(S.JUMPING, states)
        self.assertEqual(states, {S.MOVING})
        self.assertEqual(unit.movement_queries.speed_budget(), 60)
        self.assertEqual(unit.movement.jump_total_distance, 0)

    def test_a_non_jump_row_never_enters_the_jump_state(self):
        battle = Battle(decks=(("BattleRam",) * 8, ("Knight",) * 8))
        unit = _spawn(battle, 0, "BattleRam", 9000, 14000)
        states = set()
        for _ in range(20):
            battle.step()
            states.add(unit.entity.state)
        self.assertNotIn(S.JUMPING, states)
        self.assertEqual(unit.movement.jump_heights, [])
        self.assertEqual(unit.movement.jump_total_distance, 0)


class FlyingTest(unittest.TestCase):
    """Air rows fly at their published height; z separates contact, not hits."""

    HEIGHTS = {1500, 2000, 2500, 3000, 3100, 3500, 4000}

    def test_all_23_air_rows_are_created_at_their_flying_height(self):
        rows = _published(lambda r: (r.get("flying_height") or 0) > 0)
        self.assertEqual(len(rows), 23)
        self.assertEqual({CARDS[name]["flying_height"] for name in rows},
                         self.HEIGHTS)
        for card in sorted(rows):
            height = CARDS[card]["flying_height"]
            battle = Battle()
            unit = _spawn(battle, 0, card, 9000, 16000)
            self.assertTrue(unit.entity.air, card)
            self.assertEqual(unit.movement_config.flying_height, height, card)
            self.assertEqual(unit.entity.z, height, card)
            self.assertEqual(unit.entity.z_total, height, card)
            # The height is the live body height, not a spawn-only value.
            for _ in range(20):
                battle.step()
                self.assertEqual(unit.entity.z, height, card)
        # The four rows the old pin measured.
        self.assertEqual((CARDS["Minion"]["flying_height"],
                          CARDS["BabyDragon"]["flying_height"],
                          CARDS["Balloon"]["flying_height"],
                          CARDS["LavaHound"]["flying_height"]),
                         (1500, 3500, 3000, 4000))

    def test_a_ground_only_knight_still_deals_zero_to_a_flying_minion(self):
        battle = Battle(decks=(("Minion",) * 8, ("Knight",) * 8))
        minion = _spawn(battle, 0, "Minion", 9000, 16000)
        knight = _spawn(battle, 1, "Knight", 9000, 17000)
        self.assertFalse(knight.target.config.attacks_air)
        hit_points = minion.hp.hit_points
        for _ in range(60):
            battle.step()
            self.assertEqual(minion.entity.z, 1500)
        self.assertEqual(minion.hp.hit_points, hit_points)
        self.assertFalse(minion.dead)

    def test_the_logs_ground_band_spares_air_but_hits_the_ground(self):
        battle = _log_battle()
        minion = _spawn(battle, 1, "Minion", 3500, 17000, wait_ms=200000)
        minion_hp = minion.hp.hit_points
        self.assertTrue(battle.play_card(0, LOG, 3500, 16000))
        for _ in range(300):
            battle.step()
            if not battle.projectiles:
                break
        self.assertEqual(minion.hp.hit_points, minion_hp)
        self.assertEqual(minion.entity.z, 1500)

        battle = _log_battle()
        knight = _spawn(battle, 1, "Knight", 3500, 17000, wait_ms=200000)
        knight_hp = knight.hp.hit_points
        self.assertTrue(battle.play_card(0, LOG, 3500, 16000))
        for _ in range(300):
            battle.step()
            if not battle.projectiles:
                break
        self.assertLess(knight.hp.hit_points, knight_hp)
        self.assertEqual(knight.entity.z, 0)

    def test_skeleton_balloon_is_the_only_direct_path_row_and_uses_it(self):
        direct = _published(lambda r: r.get("fly_direct_paths"))
        self.assertEqual(direct, {"SkeletonBalloon"})
        self.assertEqual(CARDS["SkeletonBalloon"]["flying_height"], 3100)
        battle = Battle()
        balloon = _spawn(battle, 0, "SkeletonBalloon", 9000, 16000)
        minion = _spawn(battle, 0, "Minion", 7000, 16000)
        self.assertTrue(balloon.entity.air)
        self.assertEqual(balloon.entity.z, 3100)
        self.assertTrue(balloon.movement_config.fly_direct_paths)
        self.assertFalse(minion.movement_config.fly_direct_paths)

        component = MovementState.for_side(0, 0, 0)
        component.route = Route()
        component.route.add(10 * 36 + 10)

        class Queries:
            def reference_available(self):
                return 1

            def reference_in_range(self):
                return 0

            def special_waypoint(self):
                return [9000, 16000]

            def touchdown_mode_active(self):
                return 0

        class Chain:
            def mark(self, name):
                pass

        owner = GridEntity()
        globals_ = MovementGlobals.for_standard_arena(36)
        self.assertEqual(
            select_waypoint(component, owner, balloon.movement_config,
                            globals_, Queries(), Chain()),
            [9000, 16000])
        routed = balloon.movement_config.copy(fly_direct_paths=False)
        self.assertEqual(
            select_waypoint(component, owner, routed, globals_, Queries(), Chain()),
            [5250, 5250])

    def test_an_air_body_passes_over_a_ground_body(self):
        owner = GridEntity()
        owner.x = 1000
        owner.y = 1000
        owner.dir_x = 1
        owner.dir_y = 0
        owner.mass = 1
        owner.collision_radius = 500
        other = GridEntity()
        other.x = 1200
        other.y = 1000
        other.collision_radius = 500
        component = MovementState.for_side(0, owner.x, owner.y)

        class Queries:
            def entities(self):
                return [owner, other]

            def neighbour_accepts_contact(self, entity, entities):
                return 1

            def neighbour_special_load_pending(self, entity):
                return 0

            def neighbour_avoidance_blend(self, entity):
                return 0

            def grid_width(self):
                return 36

        class Chain:
            def mark(self, name):
                pass

        # At height 0 the ground pair blocks, so the walker steers aside.
        owner.z = 0
        avoidance(component, owner, [other], Queries(), Chain())
        self.assertEqual(component.avoidance_blend, -200)

        # An air body at its flying height passes over the same ground body.
        component.avoidance_blend = 0
        owner.z = 1500
        avoidance(component, owner, [other], Queries(), Chain())
        self.assertEqual(component.avoidance_blend, 0)

    def test_aligned_static_blocking_and_push_are_layer_aware(self):
        owner = GridEntity()
        owner.x = 1000
        owner.y = 1000
        others = [GridEntity(), GridEntity()]
        for offset, other in enumerate(others):
            other.x = 1000
            other.y = 1500 + offset * 100
            other.movement_component = False

        owner.z = 0
        self.assertEqual(AlignedStaticCheck.answer(owner, others), 1)
        owner.z = 1500
        self.assertEqual(AlignedStaticCheck.answer(owner, others), 0)

        # The push pass reads the same live height: a ground neighbour overlaps
        # and pushes a ground owner, an air owner ignores it.
        owner.x = 1000
        owner.y = 1000
        owner.side = 0
        owner.mass = 4
        owner.collision_radius = 500
        other = GridEntity()
        other.x = 1100
        other.y = 1000
        other.side = 1
        other.mass = 4
        other.collision_radius = 500

        class Queries:
            def entities(self):
                return [owner, other]

            def touchdown_mode_active(self):
                return 0

            def touchdown_edge_separate(self):
                return 0

            def owner_side_zero(self):
                return 0

            def grid_width(self):
                return 36

        class Chain:
            def mark(self, name):
                pass

            def aligned_static_neighbours(self):
                return 0

        component = MovementState.for_side(0, owner.x, owner.y)
        owner.z = 0
        push_pass(component, owner, [other], Queries(), Chain())
        self.assertGreater(component.push_count, 0)
        component.push_x = component.push_y = component.push_count = 0
        owner.z = 1500
        push_pass(component, owner, [other], Queries(), Chain())
        self.assertEqual(component.push_count, 0)


class TunnelTest(unittest.TestCase):
    """Miner's spawn pathfinding is implemented end to end."""

    def _battle(self):
        battle = Battle(decks=(("Miner", "Knight"), ("Knight",)))
        miner = _spawn(battle, 0, "Miner", 9000, 14000)
        # A far enemy is the attacker for the area-damage probe; it never walks
        # into the Miner's tunnel.
        attacker = _spawn(battle, 1, "Knight", 3000, 5000)
        return battle, miner, attacker

    def test_underground_travel_surfaces_and_deploys_at_the_played_point(self):
        battle, miner, _ = self._battle()
        self.assertTrue(miner.underground)
        self.assertEqual(miner.entity.state, S.SPAWN_PATHFIND)
        self.assertTrue(has_flag(miner.entity, "UNTARGETABLE"))
        self.assertEqual(miner.movement_queries.speed_budget(), 650)
        positions = {}
        for tick in range(1, 37):
            battle.step()
            if tick in (1, 5, 10, 15, 16, 35, 36):
                positions[tick] = (miner.entity.x, miner.entity.y,
                                   miner.entity.state, miner.deploy_countdown,
                                   bool(has_flag(miner.entity, "UNTARGETABLE")))
        # Re-pinned (engine-dash, D12): the movement config now carries the row's
        # SpawnPathfindSpeed (650), crforge's reached radius in SPAWN_PATHFIND
        # (Displacement.java:220-227; CharacterEntity.java:676), so a node is
        # consumed from 650 out and the plain 250-unit substep accounting walks
        # 650 a tick (RouteFollower.substepLoop) - the port's tunnel
        # compensation is gone. The old pins (9205, 3616) ... surfacing at tick
        # 23 on (9249, 14250) came from a reached radius of 0.
        self.assertEqual(positions[1], (9197, 4276, S.SPAWN_PATHFIND, 0, True))
        self.assertEqual(positions[5], (9243, 6874, S.SPAWN_PATHFIND, 0, True))
        self.assertEqual(positions[10], (9245, 10124, S.SPAWN_PATHFIND, 0, True))
        self.assertEqual(positions[15], (9245, 13374, S.SPAWN_PATHFIND, 0, True))
        # Tick 16 surfaces it, snapped onto the played point.
        self.assertEqual(positions[16], (9000, 14000, S.DEPLOYING, 1000, False))
        self.assertEqual(positions[35], (9000, 14000, S.DEPLOYING, 50, False))
        self.assertEqual(positions[36], (9000, 14000, S.MOVING, 0, False))
        self.assertFalse(miner.underground)
        self.assertEqual(miner.movement_queries.speed_budget(), 90)

    def test_damage_is_refused_underground_and_applied_after_landing(self):
        battle, miner, attacker = self._battle()
        battle.step()
        self.assertTrue(has_flag(miner.entity, "UNTARGETABLE"))
        hit_points = miner.hp.hit_points
        outcome = battle.deal_area_damage(attacker, miner.entity.x, miner.entity.y,
                                          500, 100, 100, battle._new_id())
        self.assertEqual(miner.hp.hit_points, hit_points)
        self.assertNotIn(miner.view, outcome.damaged)
        while miner.underground:
            battle.step()
        self.assertFalse(has_flag(miner.entity, "UNTARGETABLE"))
        while miner.entity.state == S.DEPLOYING:
            battle.step()
        self.assertEqual(miner.entity.state, S.MOVING)
        hit_points = miner.hp.hit_points
        outcome = battle.deal_area_damage(attacker, miner.entity.x, miner.entity.y,
                                          500, 100, 100, battle._new_id())
        self.assertEqual(miner.hp.hit_points, hit_points - 100)
        self.assertIn(miner.view, outcome.damaged)


class InvisibilityTest(unittest.TestCase):
    """Royal Ghost publishes Invisibility; the engine never hides it."""

    def test_ghost_never_gets_hidden_or_untargetable_and_takes_damage(self):
        self.assertEqual(CARDS["Ghost"]["buff_when_not_attacking"], "Invisibility")
        battle = Battle(decks=(("Ghost",) * 8, ("Knight",) * 8))
        ghost = _spawn(battle, 0, "Ghost", 9000, 16000)
        knight = _spawn(battle, 1, "Knight", 9000, 17000)
        hit_points = ghost.hp.hit_points
        flags = set()
        for _ in range(60):
            battle.step()
            flags.add((bool(has_flag(ghost.entity, "HIDDEN")),
                       bool(has_flag(ghost.entity, "UNTARGETABLE"))))
        self.assertEqual(flags, {(False, False)})
        self.assertLess(ghost.hp.hit_points, hit_points)
        self.assertIsNotNone(knight)


if __name__ == "__main__":
    unittest.main()
