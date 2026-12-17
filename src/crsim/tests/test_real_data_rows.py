"""Generated card data checked against the real game (docs/REAL_GAME_STATS.md).

Each test pins one data fix in src/crsim/tools/generate_card_data.py or
src/crsim/card_data.py, where the shipped client tables (src/crsim/data/tables,
the live 16.635.8 data) or documented real-game behaviour replaced a value the
engine used to read from the 2023 cr-api-data dump or from crforge's curated
rows. Levels are 11 unless a test says otherwise.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, _rarity, _stat
from crsim.card_data_all import CARDS, PROJECTILES, cost


def _battle(card, other="Knight", event_cards=False):
    return Battle(decks=((card,) * 8, (other,) * 8), levels=(11, 11), king_levels=(11, 11),
                  event_cards=event_cards)


class BuildingOnlyTargetingTest(unittest.TestCase):
    """TargetOnlyBuildings is a shipped column; the generator used to drop it."""

    ROWS = ("MinionGiant", "GiantBuffer", "SuspiciousBush", "DarkPrinceHero_Mount",
            "GoblinDemolisher_kamikaze_form", "Wallbreaker_mini",
            "TombstoneHero_Monster_Active")

    def test_the_rows_target_buildings_only(self):
        for row in self.ROWS:
            self.assertTrue(CARDS[row].get("target_only_buildings"), row)

    def test_a_minion_giant_unit_targets_buildings_only(self):
        battle = _battle("MinionGiant")
        battle._spawn(0, "MinionGiant", 9000, 10000)
        unit = [u for u in battle.units if u.row == "MinionGiant"][0]
        self.assertTrue(unit.config.target_only_buildings)


class MinionGiantRowTest(unittest.TestCase):

    def test_minion_giant_shot_has_its_shipped_damage(self):
        # EXT.MinionGiant_Projectile = MergeMaidenProjectile_Mounted, Damage 60.
        self.assertEqual(CARDS["MinionGiant"]["projectile"], "MinionGiant_Projectile")
        self.assertEqual(PROJECTILES["MinionGiant_Projectile"]["damage"], 60)
        damage = _stat(60, 11, _rarity("MinionGiant_Projectile"), 1)
        self.assertEqual(damage, 153)

    def test_minion_giant_and_ronin_have_their_costs(self):
        # SPELL_CHARACTER.MinionGiant ManaCost 4, SPELL_CHARACTER.Ronin 5 (wiki: 4, 5).
        self.assertEqual(cost("MinionGiant"), 4)
        self.assertEqual(cost("Ronin"), 5)


class ExtraDamageColumnTest(unittest.TestCase):
    """Special / dash / shield / death numbers come from the shipped (Common-rebased)
    rows, not from the 2023 dump's card-rarity bases scaled as Common."""

    def _scaled(self, row, column, mode=1):
        return _stat(CARDS[row][column], 11, _rarity(row), mode)

    def test_columns_equal_the_shipped_table(self):
        expected = {("Prince", "damage_special"): 306, ("Assassin", "dash_damage"): 152,
                    ("MegaKnight", "dash_damage"): 210, ("DarkPrince", "damage_special"): 208,
                    ("DarkPrince", "shield_hitpoints"): 94, ("Ram", "damage_special"): 212,
                    ("BattleRam", "damage_special"): 224, ("GoldenKnight", "dash_damage"): 131,
                    ("GoldenKnight", "dash_secondary_range"): 5000,
                    ("SkeletonWarrior", "shield_hitpoints"): 100,
                    ("SkeletonContainer", "death_damage"): 64}
        for (row, column), value in expected.items():
            self.assertEqual(CARDS[row].get(column), value, (row, column))

    def test_level_11_numbers(self):
        self.assertEqual(self._scaled("MegaKnight", "dash_damage"), 537)       # S7
        self.assertEqual(self._scaled("DarkPrince", "shield_hitpoints", 2), 240)
        self.assertEqual(self._scaled("SkeletonContainer", "death_damage"), 163)


class CuratedRowRefreshTest(unittest.TestCase):
    """card_data.py's curated rows carry the shipped (live) timing columns."""

    def test_curated_rows_equal_the_shipped_table(self):
        from crsim.card_data import CARDS as CURATED, PROJECTILES as CURATED_PROJECTILES
        expected = {("Skeleton", "hit_speed"): 1100, ("Skeleton", "load_time"): 600,
                    ("Cannon", "hit_speed"): 1000, ("Cannon", "load_time"): 100,
                    ("Musketeer", "load_time"): 300, ("IceSpirits", "hitpoints"): 84,
                    ("FireballSpell", "damage"): 269, ("LogProjectileRolling", "damage"): 105}
        for (row, column), value in expected.items():
            self.assertEqual(CURATED[row][column], value, (row, column))
            # The generated row for the same body agrees (a "Skeletons" play
            # reaches ALL_CARDS["Skeleton"], not the curated row).
            generated = CARDS.get(row) or PROJECTILES[row]
            self.assertEqual(generated[column], value, (row, column))
        self.assertEqual(CURATED_PROJECTILES["LogProjectileRolling"]["crown_tower_damage_percent"], -87)
        self.assertEqual(PROJECTILES["SnowballSpell"]["damage"], 70)

    def test_the_hog_deck_spells_deal_the_real_numbers(self):
        # FireballSpell / LogProjectileRolling are the Hog Cycle deck's spellings;
        # real level 11: Fireball 688, The Log 268 (was 689 / 290 on the 2023
        # Rare 325 / Legendary 240 rows).
        self.assertEqual(_stat(269, 11, _rarity("FireballSpell"), 1), 688)
        self.assertEqual(_stat(105, 11, _rarity("LogProjectileRolling"), 1), 268)

    def test_hog_rider_jumps_the_river_from_its_first_tick(self):
        from crsim import state as S
        battle = Battle(decks=(("HogRider",) * 8, ("Knight",) * 8))
        battle._spawn(0, "HogRider", 9000, 14000, deploy_ms=0)
        hog = [u for u in battle.units if u.card == "HogRider"][-1]
        # The curated row used to carry jump_height but no jump_enabled, so the
        # engine's preferred row said "no jump" until a movement visit restored
        # it from the generated row. The shipped row has JumpEnabled = true.
        self.assertTrue(hog.movement_config.jump_enabled)
        states = set()
        for _ in range(40):
            battle.step()
            states.add(hog.entity.state)
        self.assertIn(S.JUMPING, states)


class ReworkedCardTest(unittest.TestCase):
    """Cards whose 2023 rows were replaced by a rework in the live game."""

    def _played(self, card, x=9000, y=8000):
        battle = _battle(card)
        battle.sides[0].elixir = 10 * 10000
        self.assertTrue(battle.play_card(0, card, x, y), card)
        for _ in range(3):
            battle.step()
        return battle, [u for u in battle.units if u.side == 0 and u.kind not in ("king", "princess")]

    def test_three_musketeers_play_the_rework_row(self):
        _, bodies = self._played("ThreeMusketeers")
        self.assertEqual([u.row for u in bodies], ["ThreeMusketeer_Rework"] * 3)
        unit = bodies[0]
        self.assertEqual(unit.hp.maximum, 906)          # VH 2026-10-05
        self.assertEqual(CARDS["ThreeMusketeer_Rework"]["hit_speed"], 1300)
        self.assertEqual(_stat(PROJECTILES["ThreeMusketeer_Rework_Projectile"]["damage"], 11,
                               _rarity("ThreeMusketeer_Rework_Projectile"), 1), 204)

    def test_furnace_is_a_troop(self):
        _, bodies = self._played("Furnace")
        self.assertEqual([u.row for u in bodies], ["Furnace_rework"])
        unit = bodies[0]
        self.assertEqual(unit.kind, "troop")
        self.assertEqual(unit.hp.maximum, 727)          # wiki Cards, level 11
        self.assertEqual(CARDS["Furnace_rework"]["hit_speed"], 1700)
        self.assertTrue(CARDS["Furnace_rework"]["attacks_air"])
        self.assertEqual(_stat(PROJECTILES["Furnace_Rework_Projectile"]["damage"], 11,
                               _rarity("Furnace_Rework_Projectile"), 1), 179)
        self.assertEqual(CARDS["Furnace_rework"]["spawn_character"], "FireSpirits")

    def test_every_spelling_of_a_reworked_card_reaches_the_rework_row(self):
        # REWORKED_ROWS used to skip the retired row's own spelling, so the
        # client key ("FirespiritHut", the 2023 catalogue's Furnace) still
        # resolved to the 2023 building and "ThreeMusketeer" to the 354-HP row.
        from crsim.card_data_all import resolve
        from crsim.card_data_all import REWORKED_ROWS
        for old, new in REWORKED_ROWS.items():
            for spelling in (old, old.lower()):
                self.assertEqual(resolve(spelling), new, spelling)
        self.assertEqual(resolve("FirespiritHut"), "Furnace_rework")
        self.assertEqual(resolve("ThreeMusketeer"), "ThreeMusketeer_Rework")

    def test_the_client_key_plays_the_furnace_troop(self):
        _, bodies = self._played("FirespiritHut")
        self.assertEqual([u.row for u in bodies], ["Furnace_rework"])

    def test_the_client_key_furnace_is_a_troop(self):
        # Passes since the merge with main (2026-12-02): Battle._spawn no longer
        # classifies the Furnace_rework body as a building by the raw card name.
        _, bodies = self._played("FirespiritHut")
        self.assertEqual(bodies[0].kind, "troop")

    def test_heal_card_is_the_heal_spirit_troop(self):
        _, bodies = self._played("Heal")
        self.assertEqual([u.row for u in bodies], ["HealSpirit"])
        self.assertEqual(bodies[0].hp.maximum, 215)    # wiki Cards, level 11
        self.assertEqual(cost("Heal"), 1)

    def test_elixir_collector_publishes_the_live_rate(self):
        # Shipped ManaGenerateTimeMs 15000 (the 2023 row said 9000). The engine
        # does not run the pump yet (battle.py; see the report).
        self.assertEqual(CARDS["ElixirCollector"]["mana_generate_time_ms"], 15000)
        self.assertEqual(CARDS["ElixirCollector"]["life_time"], 110000)


class IceSpiritFreezeTest(unittest.TestCase):
    """Ice Spirit freezes for 1.1 s: the shipped 16.635.8 IceSpiritsProjectile
    BuffTime is 1100 and the wiki card page says "Freeze Duration 1.1 sec"
    (real_game_stats.json, retrieved 2026-11-30). 1200 is the 2023 client
    JSON / crforge value, not the live game."""

    def test_the_freeze_is_1100_ms(self):
        self.assertEqual(PROJECTILES["IceSpiritsProjectile"]["buff_time"], 1100)


class ExtProjectileRowTest(unittest.TestCase):
    """EXT projectile rows may publish a column as a percent of their base."""

    def test_percent_columns_resolve_against_the_base_row(self):
        # Archer_EV1_ArrowDoubleDamage = ArcherArrow with Damage ["%", 125]; the
        # generator copied the list, and Projectile() crashed on it.
        bad = [(name, key) for name, row in PROJECTILES.items()
               for key, value in row.items()
               if key == "damage" and not isinstance(value, (int, float))]
        self.assertEqual(bad, [])
        self.assertEqual(PROJECTILES["Archer_EV1_ArrowDoubleDamage"]["damage"],
                         PROJECTILES["ArcherArrow"]["damage"] * 125 // 100)


class NewCardRowTest(unittest.TestCase):
    """Ladder cards that had no engine row (docs/REAL_GAME_STATS.md #19)."""

    def test_new_spell_cards_have_their_shipped_area_rows(self):
        from crsim.card_data_all import SPELLS, SPELL_CARDS
        expected = {"GoblinCurse": (3000, 6000), "Vines": (2500, 1400),
                    "DarkMagic": (2500, 4000), "WarmSpell": (4000, 1000)}
        for card, (radius, life) in expected.items():
            self.assertIn(card, SPELL_CARDS, card)
            self.assertEqual((SPELLS[card]["radius"], SPELLS[card]["life_duration"]),
                             (radius, life), card)
        self.assertEqual(SPELLS["GoblinCurse"]["buff_data"]["damage_per_second"], 14)
        self.assertIn("Mirror", SPELLS)
        self.assertEqual((cost("GoblinCurse"), cost("Vines"), cost("WarmSpell")), (2, 3, 1))

    def test_void_costs_5_since_its_rework(self):
        # Supercell 2026-08-04: Void reworked to 5 elixir (wiki Cards table 5);
        # the 2023 catalogue's 3 is the pre-rework cost.
        for name in ("Void", "DarkMagic", "void"):
            self.assertEqual(cost(name), 5, name)
        battle = _battle("DarkMagic")
        side = battle.sides[0]
        side.elixir = 5 * 10000
        side.hand.slots[0] = battle._deck_index(0, "DarkMagic")
        self.assertTrue(battle.play_card(0, "DarkMagic", 9000, 20000))
        self.assertLess(side.elixir, 10000)

    def test_spirit_empress_and_wizard_trio_deploy_troops(self):
        # Re-pinned 2026-12 (new-cards hooks in battle.py): the Spirit Empress
        # is a variant card, so a play at 10 elixir takes the 6-elixir air
        # form MergeMaiden_Mounted (was the ground row at any elixir;
        # card_effects.SPIRIT_EMPRESS_OPTIONS). Wizard Trio is NotVisible and
        # refused on the ladder, so it is played in an event battle.
        for card, rows in (("MergeMaiden", ["MergeMaiden_Mounted"]),
                           ("TriWizards", ["ElectroWizard", "IceWizard", "TriWizard"])):
            battle = _battle(card, event_cards=True)
            battle.sides[0].elixir = 10 * 10000
            self.assertTrue(battle.play_card(0, card, 9000, 8000), card)
            for _ in range(20):
                battle.step()
            self.assertEqual(sorted(u.row for u in battle.units if u.side == 0
                                    and u.kind not in ("king", "princess")), rows, card)
        self.assertEqual((cost("MergeMaiden"), cost("TriWizards")), (6, 7))

    def test_the_display_spellings_play_the_same_troops(self):
        # "Wizard Trio" / "Spirit Empress" aliased to the card names, which
        # now resolve on to the rows, so resolve() was not idempotent and the
        # display spelling of Wizard Trio deployed one body.
        from crsim.card_data_all import resolve
        for name in ("Spirit Empress", "spiritempress", "Wizard Trio", "wizardtrio"):
            self.assertEqual(resolve(resolve(name)), resolve(name), name)
        # Re-pinned 2026-12 as above: 10 elixir plays the Mounted form, and the
        # trio is an event card.
        for card, rows in (("Spirit Empress", ["MergeMaiden_Mounted"]),
                           ("Wizard Trio", ["ElectroWizard", "IceWizard", "TriWizard"])):
            battle = _battle(card, event_cards=True)
            battle.sides[0].elixir = 10 * 10000
            self.assertTrue(battle.play_card(0, card, 9000, 8000), card)
            for _ in range(20):
                battle.step()
            self.assertEqual(sorted(u.row for u in battle.units if u.side == 0
                                    and u.kind not in ("king", "princess")), rows, card)


class DeathDamageRowTest(unittest.TestCase):
    """Death blasts come from the shipped AEO rows, scaled on the AEO's curve.

    Level-11 values: wiki card pages (Golem 225, Golemite 99, Ice Golem 84, Giant
    Skeleton 688, Balloon 240, Bomb Tower 222), Skeleton Barrel 163 after the
    2026-10-19 change 145 -> 163 (docs/REAL_GAME_VERSION.md section 2), Mighty
    Miner 332 from AEO.MightyMinerExplosion (no wiki value in the snapshot).
    """

    LEVEL_11 = {"Golem": 225, "Golemite": 99, "IceGolemite": 84,
                "GiantSkeletonBomb": 688, "BalloonBomb": 240, "BombTowerBomb": 222,
                "SkeletonContainer": 163, "MightyMinerBomb": 332}

    def test_the_columns_scale_to_the_real_level_11_blast(self):
        from crsim.battle import _RARITIES
        for row, expected in self.LEVEL_11.items():
            data = CARDS[row]
            rarity = _RARITIES[data["death_damage_rarity"]]
            self.assertEqual(_stat(data["death_damage"], 11, rarity, 1), expected, row)

    def test_the_engine_scales_the_blast_by_level(self):
        # Open, needs battle.py (another owner): Battle.on_death deals the raw
        # first-level death_damage (64 for the Skeleton Barrel) instead of
        # scaling it as crforge EntityDeaths.deathDamage does (LevelScaling,
        # CARD_DAMAGE mode, the dying unit's level).
        battle = _battle("Knight")
        battle._spawn(1, "Knight", 9000, 17000)
        victim = [u for u in battle.units if u.side == 1 and u.row == "Knight"][-1]
        victim.hp.hit_points = 100000
        battle._spawn(0, "SkeletonContainer", 9000, 16500)
        container = [u for u in battle.units if u.row == "SkeletonContainer"][-1]
        battle.on_death(container)
        self.assertEqual(100000 - victim.hp.hit_points, 163)


class AttackSequenceDamageTest(unittest.TestCase):
    """Berserker publishes its hit only on AttackSequenceList (40, 40, 40)."""

    def test_berserker_hits_for_its_shipped_damage(self):
        self.assertEqual(CARDS["Berserker"]["damage"], 40)
        # wiki Cards table: 102 at level 11.
        self.assertEqual(_stat(CARDS["Berserker"]["damage"], 11, _rarity("Berserker"), 1), 102)
        # A sequence with differing hits keeps its row value (Electro Wizard
        # hero 46/50/50 keeps 46).
        self.assertEqual(CARDS["ElectroWizardHero"]["damage"], 46)


class StaleWikiValueTest(unittest.TestCase):
    """Two wiki values older than the live data (docs/REAL_GAME_STATS.md).

    Minion Giant: the wiki Cards table's 168 damage (and 1.5 s hit speed) predate
    the 2026-10-19 balance change 168 -> 153; the shipped table has 153.
    Furnace: the card page (revision 2026-08-14, also still 1.8 s hit speed) says a
    7 s spawn speed; the newer Cards page Spawners table (revision 2026-11-29) and
    the shipped ACTION.Furnace_rework_continuous_spawn both say 5 s.
    The data keeps the shipped values; the checker reads the newer source.
    """

    def _checker(self):
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))))
        sys.path.insert(0, os.path.join(root, "tools"))
        import json
        import real_stats_check
        with open(os.path.join(root, real_stats_check.SNAPSHOT), encoding="utf-8") as stream:
            return real_stats_check, json.load(stream)

    def test_the_data_keeps_the_live_values(self):
        self.assertEqual(_stat(PROJECTILES["MinionGiant_Projectile"]["damage"], 11,
                               _rarity("MinionGiant_Projectile"), 1), 153)
        self.assertEqual(CARDS["Furnace_rework"]["spawn_pause_time"], 5000)

    def test_the_checker_reports_no_mismatch_for_them(self):
        checker, snapshot = self._checker()
        _, mismatches = checker.compare(snapshot, {"Minion Giant", "Furnace"})
        fields = {(m["card"], m["field"]) for m in mismatches}
        for level in (11, 14, 15, 16):
            self.assertNotIn(("Minion Giant", "damage@%d" % level), fields)
        self.assertNotIn(("Furnace", "spawn_interval_ms"), fields)


if __name__ == "__main__":
    unittest.main()
