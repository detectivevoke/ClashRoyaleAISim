# Integration tests for the fixed-tick battle, its Ladder rules and the legacy adapter.
# Tower positions/levels and elixir rates are pinned to crforge's LadderMatch and
# MatchSideTest expectations @ 1f4243c4aec474199ba83edc329b651686c350c6.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, HOG_CYCLE_2_8
from crsim.battle_state import BattleState, Position


class BattleTest(unittest.TestCase):
    def test_the_six_towers_stand_at_the_published_positions_and_levels(self):
        battle = Battle()
        self.assertEqual(len(battle.units), 6)
        by_side = {}
        for unit in battle.units:
            by_side.setdefault(unit.side, {})[unit.slot] = unit
        for side, expected in (
            (0, {"king": (9000, 3000, 4824), "left": (3500, 6500, 3052),
                 "right": (14500, 6500, 3052)}),
            (1, {"king": (9000, 29000, 4824), "left": (3500, 25500, 3052),
                 "right": (14500, 25500, 3052)})):
            for slot, (x, y, hp) in expected.items():
                unit = by_side[side][slot]
                self.assertEqual((unit.entity.x, unit.entity.y), (x, y))
                self.assertEqual(unit.hp.hit_points, hp)

    def test_both_sides_start_with_six_elixir_and_a_four_card_hand(self):
        battle = Battle()
        for side in range(2):
            self.assertEqual(battle.whole_elixir(side), 6)
            self.assertEqual(len([s for s in battle.sides[side].hand.slots if s >= 0]), 4)
            self.assertEqual(len(battle.sides[side].hand.queue), 4)

    def test_elixir_regenerates_at_178_per_tick_and_caps(self):
        battle = Battle()
        before = battle.sides[0].elixir
        battle.step()
        self.assertEqual(battle.sides[0].elixir - before, 178)
        battle.sides[0].elixir = 100000 - 100
        battle.step()
        self.assertEqual(battle.sides[0].elixir, 100000)
        self.assertEqual(battle.sides[0].wasted, 78)

    def test_the_battle_runs_without_a_play(self):
        battle = Battle()
        for _ in range(100):
            battle.step()
        self.assertEqual(battle.tick, 100)
        self.assertEqual(battle.time_ms, 5000)
        self.assertEqual(battle.whole_elixir(0), 7)

    def test_a_hog_walks_to_the_enemy_tower_and_damages_it(self):
        battle = Battle()
        self.assertTrue(battle.play_card(0, "HogRider", 3500, 10000))
        for _ in range(25):
            battle.step()
        hog = [u for u in battle.units if u.card == "HogRider"][0]
        self.assertEqual(hog.entity.state, 1)  # moving
        self.assertIsNotNone(hog.target.reference)
        for _ in range(600):
            battle.step()
        tower = battle.find_king(1)
        # The left princess of side 1 is the Hog's default target.
        left_hp = [u.hp.hit_points for u in battle.units
                   if u.side == 1 and u.slot == "left"][0]
        self.assertLess(left_hp, 3052)
        self.assertTrue(hog.dead or hog.hp.hit_points < 2048)

    def test_the_tiebreaker_drains_instead_of_ending_on_the_clock(self):
        battle = Battle()
        battle.tick = 6000
        battle.time_ms = 300000
        # Side 1's left princess 1 HP lower: an equal board now draws on the
        # first drain step (crforge lowestTied), so it would end at once.
        [u for u in battle.units if u.side == 1 and u.slot == "left"][0].hp.hit_points -= 1
        before = battle.lowest_tower()
        battle.step()
        self.assertTrue(battle.tiebreaker)
        self.assertFalse(battle.game_over)
        self.assertLess(battle.lowest_tower(), before)

    def test_cannon_decays_away_over_its_lifetime(self):
        battle = Battle()
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Cannon")
        self.assertTrue(battle.play_card(0, "Cannon", 3500, 10000))
        for _ in range(21):
            battle.step()
        cannon = [u for u in battle.units if u.card == "Cannon"][0]
        self.assertGreater(cannon.decay_step, 0)
        for _ in range(300):
            battle.step()
        self.assertTrue(cannon.dead or cannon.hp.hit_points < 824)

    def test_a_miner_travels_underground_then_surfaces(self):
        battle = Battle(decks=(("Miner",) * 8, ("Miner",) * 8))
        battle.sides[0].elixir = 100000
        self.assertTrue(battle.play_card(0, "Miner", 9000, 10000))
        battle.step()
        miner = [u for u in battle.units if u.card == "Miner"][0]
        self.assertTrue(miner.underground)
        self.assertEqual(miner.entity.state, 6)
        self.assertEqual(miner.movement_queries.speed_budget(), 650)
        start_y = miner.entity.y
        for _ in range(5):
            battle.step()
        self.assertGreater(miner.entity.y - start_y, 500)
        self.assertNotEqual(miner.entity.flags & getattr(miner.entity.flag_bits, "untargetable", 0), 0)

    def test_a_hero_ability_puts_the_unit_into_casting(self):
        battle = Battle(decks=(("MegaMinion",) * 8, ("MegaMinion",) * 8),
                        heroes={"MegaMinion"})
        battle.play_card(0, "MegaMinion", 3500, 10000)
        # Re-pinned (was 21 steps, no enemy): with the ability system the warp
        # is refused until the mark has an enemy target, picked 1500 ms after
        # the hero's start (hero_abilities.MegaMinionMark; the real game greys
        # the button out with no mark), so an enemy stands far off and the
        # battle runs past the first pick.
        battle._spawn(1, "Knight", 3500, 28000, wait_ms=100000)
        for _ in range(55):
            battle.step()
        unit = [u for u in battle.units if u.card == "MegaMinion"][0]
        self.assertTrue(battle.activate_ability(unit.id))
        self.assertEqual(unit.entity.state, 10)
        for _ in range(9):
            battle.step()
        self.assertEqual(unit.entity.state, 1)

    def test_a_hero_ability_has_one_charge_and_a_cooldown(self):
        battle = Battle(decks=(("MegaMinion",) * 8, ("MegaMinion",) * 8),
                        heroes={"MegaMinion"})
        battle.play_card(0, "MegaMinion", 3500, 10000)
        # Re-pinned (was 21 steps, no enemy): with the ability system the warp
        # is refused until the mark has an enemy target, picked 1500 ms after
        # the hero's start (hero_abilities.MegaMinionMark; the real game greys
        # the button out with no mark), so an enemy stands far off and the
        # battle runs past the first pick.
        battle._spawn(1, "Knight", 3500, 28000, wait_ms=100000)
        for _ in range(55):
            battle.step()
        unit = [u for u in battle.units if u.card == "MegaMinion"][0]
        self.assertEqual(unit.ability_charges, 1)
        self.assertTrue(battle.activate_ability(unit.id))
        self.assertFalse(battle.activate_ability(unit.id))
        self.assertEqual(unit.ability_charges, 0)

    def test_a_hero_ability_repositions_the_unit(self):
        battle = Battle(decks=(("MegaMinion",) * 8, ("MegaMinion",) * 8),
                        heroes={"MegaMinion"})
        battle.play_card(0, "MegaMinion", 3500, 10000)
        # Re-pinned (was 21 steps, no enemy): with the ability system the warp
        # is refused until the mark has an enemy target, picked 1500 ms after
        # the hero's start (hero_abilities.MegaMinionMark; the real game greys
        # the button out with no mark), so an enemy stands far off and the
        # battle runs past the first pick.
        battle._spawn(1, "Knight", 3500, 28000, wait_ms=100000)
        for _ in range(55):
            battle.step()
        unit = [u for u in battle.units if u.card == "MegaMinion"][0]
        before = (unit.entity.x, unit.entity.y)
        battle.activate_ability(unit.id)
        self.assertEqual(unit.movement_queries.speed_budget(), 1200)
        for _ in range(9):
            battle.step()
        self.assertNotEqual((unit.entity.x, unit.entity.y), before)

    def test_a_deck_hero_slot_spawns_the_shipped_hero_form(self):
        battle = Battle(decks=(("MegaMinion",) * 8, ("MegaMinion",) * 8),
                        heroes={"MegaMinion"})
        self.assertTrue(battle.play_card(0, "MegaMinion", 3500, 10000))
        for _ in range(21):
            battle.step()
        unit = [u for u in battle.units if u.card == "MegaMinion"][0]
        self.assertTrue(unit.hero_form)
        self.assertEqual(unit.row, "MegaMinionHero")
        self.assertEqual(unit.hp.maximum, 837)
        self.assertEqual(unit.projectile, "MegaMinionHeroProjectile")

    def test_a_mega_knight_lands_with_area_damage(self):
        battle = Battle(decks=(("MegaKnight",) * 8, ("Knight",) * 8))
        battle.sides[0].elixir = 100000
        battle.sides[1].elixir = 100000
        self.assertTrue(battle.play_card(0, "MegaKnight", 5000, 10000))
        battle.step()
        battle._spawn(1, "Knight", 5000, 11000)
        for _ in range(21):
            battle.step()
        knight = [u for u in battle.units if u.card == "Knight"][0]
        self.assertLess(knight.hp.hit_points, 1766)

    def test_a_tombstone_spawns_skeletons_until_it_dies(self):
        battle = Battle(decks=(("Tombstone",) * 8, ("Tombstone",) * 8))
        battle.sides[0].elixir = 100000
        self.assertTrue(battle.play_card(0, "Tombstone", 3500, 10000))
        for _ in range(45):
            battle.step()
        skeletons = [u for u in battle.units if u.card == "Skeleton"]
        self.assertGreaterEqual(len(skeletons), 2)
        tomb = [u for u in battle.units if u.card == "Tombstone"][0]
        battle.on_death(tomb)
        for _ in range(21):
            battle.step()
        self.assertGreaterEqual(len([u for u in battle.units if u.card == "Skeleton"]), 6)

    def test_a_lava_hound_death_spawns_six_pups(self):
        battle = Battle(decks=(("LavaHound",) * 8, ("LavaHound",) * 8),
                        levels=(16, 16), king_levels=(16, 16))
        battle.sides[0].elixir = 100000
        self.assertTrue(battle.play_card(0, "LavaHound", 500, 1500))
        for _ in range(21):
            battle.step()
        hound = [u for u in battle.units if u.card == "LavaHound"][0]
        battle.on_death(hound)
        for _ in range(21):
            battle.step()
        pups = [u for u in battle.units if u.card == "LavaPups"]
        self.assertEqual(len(pups), 6)
        self.assertTrue(all(0 <= u.entity.x < 18000 and 0 <= u.entity.y < 32000
                            for u in pups))
        self.assertTrue(all(u.entity.air for u in pups))

    def test_a_card_deploys_all_its_summoned_units(self):
        battle = Battle(decks=(("Skeletons",) * 8, ("GoblinGang",) * 8))
        for side, card, x, y in ((0, "Skeletons", 3500, 10000),
                                 (1, "GoblinGang", 7000, 21000)):
            battle.sides[side].elixir = 100000
            battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
            self.assertTrue(battle.play_card(side, card, x, y))
        for _ in range(21):
            battle.step()
        self.assertEqual(len([u for u in battle.units if u.card == "Skeleton"]), 3)
        self.assertEqual(len([u for u in battle.units if u.card == "Goblin"]), 3)
        self.assertEqual(len([u for u in battle.units if u.card == "SpearGoblin"]), 3)

    def test_a_deploying_unit_is_pushed_off_an_overlapping_ally(self):
        battle = Battle(decks=(("Skeletons",) * 8, ("Skeletons",) * 8))
        battle.step()
        # Two Skeleton units placed on the same point overlap; the push pass runs
        # during DEPLOYING, so they separate before the countdown ends.
        battle._spawn(0, "Skeleton", 7000, 10000)
        battle._spawn(0, "Skeleton", 7000, 10000)
        pair = [u for u in battle.units if u.card == "Skeleton"]
        self.assertEqual(len(pair), 2)
        self.assertEqual(pair[0].entity.state, 4)
        for _ in range(4):
            battle.step()
        self.assertEqual(pair[0].entity.state, 4)
        self.assertNotEqual((pair[0].entity.x, pair[0].entity.y),
                            (pair[1].entity.x, pair[1].entity.y))

    def test_an_attacking_unit_is_pushed_by_an_overlapping_ally(self):
        # crforge CharacterEntity.MovementComponent.visit runs the movement visit
        # in every state while the movement component is active; ATTACKING and
        # STANDING only zero the speed budget (SPEED_ZERO_STATES) and skip
        # avoidance, the push pass still runs (PUSH_GATE_MASK leaves them out).
        # Skipping the visit made attackers immovable walls, so a swarm reached
        # a single melee target one or two at a time (engagement #16).
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        battle.step()
        battle._spawn(0, "Knight", 9000, 16000)
        battle._spawn(1, "Knight", 9000, 17300)
        attacker = [u for u in battle.units if u.card == "Knight" and u.side == 0][0]
        for _ in range(60):
            battle.step()
            if attacker.entity.state == 2:
                break
        self.assertEqual(attacker.entity.state, 2)
        before = (attacker.entity.x, attacker.entity.y)
        battle._spawn(0, "Knight", before[0] + 100, before[1])
        for _ in range(3):
            battle.step()
        self.assertEqual(attacker.entity.state, 2)
        self.assertLess(attacker.entity.x, before[0])

    def test_a_back_line_summon_stays_inside_the_arena(self):
        battle = Battle(decks=(("Skeletons",) * 8, ("Skeletons",) * 8))
        battle.sides[1].elixir = 100000
        battle.sides[1].hand.slots[0] = battle._deck_index(1, "Skeletons")
        self.assertTrue(battle.play_card(1, "Skeletons", 7499, 31499))
        for _ in range(21):
            battle.step()
        units = [u for u in battle.units if u.card in ("Skeleton", "Skeletons")]
        self.assertEqual(len(units), 3)
        for unit in units:
            self.assertGreaterEqual(unit.entity.y, 0)
            self.assertLess(unit.entity.y, 64 * 500)
            self.assertGreaterEqual(unit.entity.x, 0)
            self.assertLess(unit.entity.x, 36 * 500)

    def test_a_goblin_gang_formation_matches_the_recorded_ring(self):
        battle = Battle(decks=(("Knight",) * 8, ("GoblinGang",) * 8))
        battle.sides[1].elixir = 100000
        battle.sides[1].hand.slots[0] = battle._deck_index(1, "GoblinGang")
        self.assertTrue(battle.play_card(1, "GoblinGang", 10500, 19499))
        for _ in range(20):
            battle.step()
        units = [(u.card, u.entity.x, u.entity.y) for u in battle.units
                 if u.card in ("Goblin", "SpearGoblin")]
        self.assertEqual(len(units), 6)
        for card, x, y in units:
            self.assertAlmostEqual(((x - 10500) ** 2 + (y - 19499) ** 2) ** 0.5,
                                   1154, delta=3)
            if card == "Goblin":
                self.assertLess(y, 19499)
            else:
                self.assertGreater(y, 19499)

    def test_each_card_uses_its_own_scenario_level(self):
        battle = Battle(levels=(16, 16), decks=(("Skeletons",) * 8, ("Skeletons",) * 8),
                        card_levels=({"Skeletons": 14}, {"Skeletons": 14}))
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Skeletons")
        battle.play_card(0, "Skeletons", 3500, 10000)
        for _ in range(21):
            battle.step()
        skeletons = [u for u in battle.units if u.card == "Skeleton"]
        self.assertEqual(skeletons[0].level, 14)
        self.assertEqual(skeletons[0].hp.maximum, 108)

    def test_a_generic_shipped_card_spawns_with_its_published_stats(self):
        battle = Battle(decks=(("Mini P.E.K.K.A",) * 8, ("Mini P.E.K.K.A",) * 8))
        self.assertTrue(battle.play_card(0, "Mini P.E.K.K.A", 3500, 10000))
        for _ in range(21):
            battle.step()
        mini = [u for u in battle.units if u.card == "Mini P.E.K.K.A"][0]
        self.assertEqual(mini.row, "MiniPekka")
        self.assertEqual(mini.hp.maximum, 1390)
        self.assertGreater(mini.damage, 0)

    def test_a_placed_tesla_is_flagged_as_a_building(self):
        from crsim.card_data_all import CARDS
        self.assertTrue(CARDS["Tesla"]["is_building"])
        battle = Battle(decks=(("Tesla",) * 8, ("Tesla",) * 8))
        battle.sides[1].elixir = 100000
        battle.sides[1].hand.slots[0] = battle._deck_index(1, "Tesla")
        self.assertTrue(battle.play_card(1, "Tesla", 7000, 21000))
        for _ in range(21):
            battle.step()
        tesla = [u for u in battle.units if u.card == "Tesla"][0]
        self.assertTrue(tesla.entity.building)
        self.assertFalse(tesla.entity.movement_component)

    def test_a_building_targeter_selects_a_placed_building_over_a_tower(self):
        battle = Battle(levels=(16, 16), king_levels=(16, 16),
                        decks=(("LavaHound",) * 8, ("Tesla",) * 8))
        battle.sides[0].elixir = 100000
        battle.sides[1].elixir = 100000
        battle.sides[1].hand.slots[0] = battle._deck_index(1, "Tesla")
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "LavaHound")
        battle.play_card(1, "Tesla", 7000, 21000)
        battle.play_card(0, "LavaHound", 7000, 14500)
        for _ in range(60):
            battle.step()
        hound = [u for u in battle.units if u.card == "LavaHound"][0]
        self.assertIsNotNone(hound.target.reference)
        self.assertEqual(hound.target.reference.entity.name, "Tesla")

    def test_tower_projectiles_use_the_published_tower_damage_scaling(self):
        from crsim.battle import Projectile
        battle = Battle(king_levels=(16, 16))
        princess = [u for u in battle.units if u.card == "PrincessTower"][0]
        king = [u for u in battle.units if u.card == "KingTower"][0]
        self.assertEqual(Projectile(1, princess, "TowerPrincessProjectile", 0, 0, 0, 0).damage, 173)
        self.assertEqual(Projectile(1, king, "KingProjectile", 0, 0, 0, 0).damage, 173)

    def test_shipped_area_and_crown_columns_reach_the_targeting_config(self):
        battle = Battle(decks=(("MegaKnight",) * 8, ("MegaKnight",) * 8))
        battle.sides[0].elixir = 100000
        battle.play_card(0, "MegaKnight", 5000, 10000)
        for _ in range(21):
            battle.step()
        mega = [u for u in battle.units if u.card == "MegaKnight"][0]
        self.assertEqual(mega.config.area_damage_radius, 1300)

    def test_a_new_unit_sees_units_that_existed_before_it(self):
        battle = Battle()
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Knight")
        battle.sides[1].hand.slots[0] = battle._deck_index(1, "Knight")
        self.assertTrue(battle.play_card(0, "Knight", 3500, 10000))
        self.assertTrue(battle.play_card(1, "Knight", 14500, 20000))
        for _ in range(21):
            battle.step()
        knights = [u for u in battle.units if u.card == "Knight"]
        self.assertEqual(len(knights), 2)
        for knight in knights:
            enemy = [u for u in knights if u.side != knight.side][0]
            self.assertIn(id(enemy.entity), knight.selection.views)

    def test_both_sides_towers_have_their_opposing_towers_and_seed(self):
        battle = Battle()
        for unit in battle.units:
            if unit.kind not in ("king", "princess"):
                continue
            chain = unit.selection
            # crforge WorldEntity.registerCandidates: the King is the selection
            # seed, never a candidate; only the two princesses are registered.
            self.assertEqual(len(chain.registered_towers), 2)
            self.assertIsNotNone(chain.seed)
            self.assertNotEqual(chain.seed.entity.side, unit.side)

    def test_a_defending_tower_acquires_an_enemy_troop(self):
        battle = Battle()
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Knight")
        self.assertTrue(battle.play_card(0, "Knight", 3500, 12000))
        for _ in range(200):
            battle.step()
        knight = [u for u in battle.units if u.card == "Knight"][0]
        defenders = [u for u in battle.units
                     if u.side == 1 and u.kind in ("king", "princess")]
        self.assertTrue(any(u.target.reference is knight.view for u in defenders))
        self.assertLess(knight.hp.hit_points, 1766)

    def test_the_spatial_index_pool_survives_a_full_battle(self):
        battle = Battle()
        for _ in range(600):
            battle.step()
        self.assertGreater(battle.index.free_result_lists, 0)

    def test_musketeer_projectiles_damage_a_tower(self):
        battle = Battle()
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Musketeer")
        self.assertTrue(battle.play_card(0, "Musketeer", 3500, 10000))
        for _ in range(30):
            battle.step()
        musketeer = [u for u in battle.units if u.card == "Musketeer"][0]
        self.assertTrue(musketeer.config.has_projectile)
        before = [u.hp.hit_points for u in battle.units
                  if u.side == 1 and u.slot == "left"][0]
        for _ in range(400):
            battle.step()
        after = [u.hp.hit_points for u in battle.units
                 if u.side == 1 and u.slot == "left"][0]
        self.assertLess(after, before)

    def test_the_king_wakes_3300_ms_after_a_princess_falls(self):
        battle = Battle()
        princess = [u for u in battle.units if u.side == 1 and u.slot == "left"][0]
        king = battle.find_king(1)
        battle.on_death(princess)
        for _ in range(60):
            battle.step()
        self.assertTrue(king.hold_fire)
        for _ in range(12):
            battle.step()
        self.assertFalse(king.hold_fire)

    def test_a_stunned_unit_spends_no_movement_budget(self):
        battle = Battle()
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Knight")
        self.assertTrue(battle.play_card(0, "Knight", 3500, 10000))
        for _ in range(25):
            battle.step()
        knight = [u for u in battle.units if u.card == "Knight"][0]
        knight.stun_until_ms = battle.time_ms + 1100
        self.assertEqual(knight.movement_queries.speed_budget(), 0)

    def test_the_tiebreaker_drain_step_follows_the_published_thresholds(self):
        battle = Battle()
        self.assertEqual(battle.drain_step(20), 1)
        self.assertEqual(battle.drain_step(199), 10)
        self.assertEqual(battle.drain_step(499), 20)
        self.assertEqual(battle.drain_step(999), 40)
        self.assertEqual(battle.drain_step(1000), 50)

    def test_the_deploy_cooldown_delays_the_units_appearance(self):
        battle = Battle()
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Knight")
        self.assertTrue(battle.play_card(0, "Knight", 3500, 10000))
        self.assertEqual(len(battle.units), 6)
        for _ in range(20):
            battle.step()
        self.assertEqual(len([u for u in battle.units if u.card == "Knight"]), 1)

    def test_a_spell_travels_from_the_king_and_damages_an_area(self):
        battle = Battle()
        index = battle._deck_index(0, "FireballSpell")
        battle.sides[0].hand.slots[0] = index
        self.assertTrue(battle.play_card(0, "FireballSpell", 3500, 25500))
        battle.step()
        self.assertEqual(len(battle.projectiles), 1)
        before = [u.hp.hit_points for u in battle.units if u.card == "PrincessTower"]
        for _ in range(100):
            battle.step()
        after = [u.hp.hit_points for u in battle.units if u.card == "PrincessTower"]
        self.assertLess(sum(after), sum(before))

    def test_fireball_pushes_its_victims_back(self):
        battle = Battle()
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Knight")
        self.assertTrue(battle.play_card(0, "Knight", 3500, 12000))
        for _ in range(30):
            battle.step()
        knight = [u for u in battle.units if u.card == "Knight"][0]
        before = (knight.entity.x, knight.entity.y)
        index = battle._deck_index(0, "FireballSpell")
        battle.sides[0].hand.slots[0] = index
        battle.play_card(0, "FireballSpell", knight.entity.x, knight.entity.y)
        for _ in range(100):
            battle.step()
        after = (knight.entity.x, knight.entity.y)
        self.assertNotEqual(before, after)

    def test_the_log_rolls_through_a_ground_band(self):
        battle = Battle()
        index = battle._deck_index(0, "LogProjectileRolling")
        battle.sides[0].hand.slots[0] = index
        # Cast on the river bank (row 14): the Log deploys on its caster's own
        # half only (deploy_mask.SPELL_OWN_SIDE; the river at (3500, 16000) is
        # closed while the enemy princess stands). Side 0 rolls up its lane
        # toward the enemy, 10.1 tiles to y = 24600, into her box. The Log keeps
        # the cast point's x and gains y.
        self.assertTrue(battle.play_card(0, "LogProjectileRolling", 3500, 14500))
        self.assertEqual(tuple(battle.plays[-1][3:5]), (3500, 14500))
        battle.step()
        projectile = battle.projectiles[0]
        self.assertTrue(projectile.rolling)
        self.assertEqual(projectile.x, 3500)
        self.assertGreater(projectile.y, 14500)
        left_before = [u.hp.hit_points for u in battle.units
                       if u.side == 1 and u.slot == "left"][0]
        for _ in range(120):
            battle.step()
        left_after = [u.hp.hit_points for u in battle.units
                      if u.side == 1 and u.slot == "left"][0]
        self.assertLess(left_after, left_before)

    def test_ice_spirit_kills_itself_after_its_first_hit(self):
        battle = Battle()
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "IceSpirits")
        self.assertTrue(battle.play_card(0, "IceSpirits", 3500, 10000))
        for _ in range(21):
            battle.step()
        spirit = [u for u in battle.units if u.card == "IceSpirits"][0]
        for _ in range(300):
            battle.step()
        self.assertTrue(spirit.dead)

    def test_skeletons_spawn_as_three_separate_units(self):
        battle = Battle()
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Skeleton")
        self.assertTrue(battle.play_card(0, "Skeleton", 3500, 10000))
        for _ in range(25):
            battle.step()
        skeletons = [u for u in battle.units if u.card == "Skeleton"]
        self.assertEqual(len(skeletons), 3)
        positions = {(u.entity.x, u.entity.y) for u in skeletons}
        self.assertGreater(len(positions), 1)


class BattleStateAdapterTest(unittest.TestCase):
    class Player:
        def __init__(self, side):
            self.player_id = side
            self.cycle = list(HOG_CYCLE_2_8)
            self.elixir = 6.0

    def test_the_adapter_exposes_the_original_api(self):
        state = BattleState(self.Player(0), self.Player(1))
        self.assertEqual(len(state.entities), 6)
        self.assertEqual(state.players[0].elixir, 6.0)
        self.assertEqual(len(state.building_positions), 6)
        self.assertTrue(state.can_place_troop(0, Position(3.5, 10.5)))
        self.assertTrue(state.deploy_card(0, "HogRider", Position(3.5, 10.5)))
        for _ in range(40):
            state.step(0.05)
        self.assertEqual(state.tick, 40)
        self.assertAlmostEqual(state.time, 2.0)
        self.assertTrue(state.plays)
        self.assertEqual(state.plays[0][1], 0)
        self.assertEqual(state.plays[0][2], "Hog Rider")


if __name__ == "__main__":
    unittest.main()
