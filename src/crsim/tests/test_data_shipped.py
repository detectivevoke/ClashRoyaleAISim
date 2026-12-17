"""Shipped-table values the engine now reads, checked against the real game.

Each test pins one fix of the data-shipped pass (2026-12-01): a column the
generator (src/crsim/tools/generate_card_data.py) now reads from the shipped
16.635.8 tables (src/crsim/data/tables), or an engine path that now spends the
shipped number the way the real game does. Real values are level 11 from the
wiki Cards table / card pages and the Supercell June 2026 balance notes
(docs/card_audit/s*.md, docs/REAL_GAME_STATS.md).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, _rarity, _stat
from crsim.card_data_all import CARDS, PROJECTILES, SPELLS

TOWERS = ("king", "princess")


def _total(unit):
    if unit.dead or unit.hp is None:
        return 0
    return unit.hp.hit_points + (unit.hp.shield or 0)


def _battle(card, other="Golem"):
    battle = Battle(decks=((card,) * 8, (other,) * 8))
    battle.sides[0].elixir = 10 ** 6
    battle.sides[1].elixir = 10 ** 6
    return battle


def _spawn(battle, side, card, x, y):
    before = {u.id for u in battle.units}
    battle._spawn(side, card, x, y)
    battle.step()
    return [u for u in battle.units if u.id not in before and u.kind not in TOWERS]


def _frozen(battle, side, card, x, y):
    unit = _spawn(battle, side, card, x, y)[0]
    unit.speed_config.speed = 0
    unit.attack_forbidden = True
    return unit


def _tower_hits(card, ticks=200):
    """Per-hit losses of the enemy right princess when ``card`` is cast beside it."""
    battle = _battle(card)
    tower = next(u for u in battle.units if u.side == 1 and getattr(u, "slot", None) == "right")
    for unit in battle.units:
        if unit.kind in TOWERS:
            unit.attack_forbidden = True
    last = _total(tower)
    battle.play_card(0, card, tower.entity.x, tower.entity.y - 1500)
    hits = []
    for _ in range(ticks):
        battle.step()
        now = _total(tower)
        if now < last:
            hits.append(last - now)
        last = now
    return hits


class BuffCrownShareTest(unittest.TestCase):
    """A damage-over-time zone's crown share is taken per second (crforge
    BuffComponent.crownTowerDamage), not of the per-hit damage."""

    def test_tornado_deals_25_a_tick_to_a_crown_tower(self):
        # Wiki Cards table: Tornado 84 a tick, 25 to crown towers (was 26).
        self.assertEqual(_tower_hits("Tornado"), [25])

    def test_poison_and_earthquake_keep_their_tower_numbers(self):
        # June 2026 notes: Poison 168 total (21 x 8), Earthquake 147 (49 x 3).
        self.assertEqual(_tower_hits("Poison", ticks=300), [21] * 8)
        self.assertEqual(_tower_hits("Earthquake"), [49] * 3)


class VariableDamageColumnTest(unittest.TestCase):
    """VariableDamage2/3 are the shipped Common-rebased ramp columns."""

    def _ramp(self, row):
        data = CARDS[row]
        rarity = _rarity(row)
        return [_stat(data["damage"], 11, rarity, 1),
                _stat(data["variable_damage2"], 11, rarity, 1),
                _stat(data["variable_damage3"], 11, rarity, 1)]

    def test_inferno_dragon_ramps_35_120_422(self):
        self.assertEqual(self._ramp("InfernoDragon"), [35, 120, 422])

    def test_inferno_tower_ramps_43_158_847(self):
        self.assertEqual(self._ramp("InfernoTower"), [43, 158, 847])

    def test_mighty_miner_ramps_43_204_409(self):
        self.assertEqual(self._ramp("MightyMiner"), [43, 204, 409])


class IgnoreBuffColumnTest(unittest.TestCase):
    """IgnoreBuff is a list in the tables; the 2023 dump kept the first entry."""

    def test_every_row_carries_a_list(self):
        for name, row in CARDS.items():
            if "ignore_buff" in row:
                self.assertIsInstance(row["ignore_buff"], list, name)

    def test_full_lists(self):
        self.assertEqual(CARDS["RamRider"]["ignore_buff"],
                         ["VoodooCurse", "GoblinCurse", "Event_Berserk_OnStartBuff",
                          "VoodooCurse_crazy_3"])
        self.assertEqual(CARDS["BattleHealer"]["ignore_buff"],
                         ["BattleHealerAll", "BattleHealerSpawnBuff"])


class InternalAreaEffectRowTest(unittest.TestCase):
    """The area effects troops make read their shipped AEO rows."""

    def _per_hit(self, spell):
        buff = SPELLS[spell]["buff_data"]
        level_dps = _stat(buff["heal_per_second"], 11, _rarity(spell), 1)
        return level_dps * buff["hit_frequency"] // 1000

    def test_battle_healer_heals_25_a_pulse_within_3_tiles(self):
        # Wiki: 4 pulses of 25 a hit; shipped BattleHealerHeal radius 3000,
        # BattleHealerAll 40/s Common every 250 ms (2023: radius 4000, 48/s Rare).
        self.assertEqual(SPELLS["BattleHealerHeal"]["radius"], 3000)
        self.assertEqual(self._per_hit("BattleHealerHeal"), 25)

    def test_battle_healer_heals_a_hurt_friend_by_25_a_pulse(self):
        battle = _battle("BattleHealer", "Golem")
        friend = _frozen(battle, 0, "Knight", 9000, 9000)
        friend.hp.hit_points -= 1000
        healer = _spawn(battle, 0, "BattleHealer", 9000, 9800)[0]
        healer.speed_config.speed = 0
        golem = _frozen(battle, 1, "Golem", 9000, 11000)
        golem.attack_forbidden = True
        gains = []
        last = friend.hp.hit_points
        for _ in range(120):
            battle.step()
            now = friend.hp.hit_points
            if now > last:
                gains.append(now - last)
            last = now
        # 25 a pulse from each landed hit; the deploy heal (BattleHealerSpawnHeal,
        # main's on-deploy path) lands 50s first.
        self.assertIn(25, gains)
        self.assertLessEqual(set(gains), {25, 50})

    def test_lumberjack_rage_is_the_live_rage(self):
        # Shipped AEO.BarbarianRage: 5500 ms life, 1000 ms buff, +30% (2023:
        # 6000 / 2000 / +35%); its damage area BarbarianRageDamage 70 Common
        # = 179 at level 11 (2023: 160 Rare).
        rage = SPELLS["BarbarianRage"]
        self.assertEqual((rage["life_duration"], rage["buff_time"]), (5500, 1000))
        self.assertEqual(rage["buff_data"]["speed_multiplier"], 130)
        damage = SPELLS["BarbarianRageDamage"]
        self.assertEqual(_stat(damage["damage"], 11, _rarity("BarbarianRageDamage"), 1), 179)

    def test_electro_wizard_and_ice_wizard_spawn_areas(self):
        # Wiki: Electro Wizard spawn zap 192 in 3 tiles; Ice Wizard spawn blast
        # 84 with a 2.5 s -30% slow (the engine does not cast them yet).
        zap = SPELLS["ElectroWizardZap"]
        self.assertEqual(zap["radius"], 3000)
        self.assertEqual(_stat(zap["damage"], 11, _rarity("ElectroWizardZap"), 1), 192)
        cold = SPELLS["IceWizardCold"]
        self.assertEqual(_stat(cold["damage"], 11, _rarity("IceWizardCold"), 1), 84)
        self.assertEqual(cold["buff_time"], 2500)
        self.assertEqual(cold["buff_data"]["speed_multiplier"], -30)

    def test_heal_spirit_heals_about_400(self):
        # Wiki: the jump heals ~400 over 1 s; shipped HealSpiritBuff 157/s Common.
        buff = SPELLS["HealSpirit"]["buff_data"]
        self.assertEqual(_stat(buff["heal_per_second"], 11, _rarity("HealSpirit"), 1), 401)

    def test_ice_golem_death_slow_lasts_2500_ms_at_minus_30(self):
        row = SPELLS["FreezeIceGolemite"]
        self.assertEqual(row["buff_time"], 2500)
        self.assertEqual(row["buff_data"]["speed_multiplier"], -30)


class ProjectileTargetBuffTest(unittest.TestCase):

    def test_ice_wizard_slows_by_30_percent(self):
        # Wiki "Slowdown -30%"; shipped BUFF.IceWizardSlowDown -30 (2023 -35).
        buff = PROJECTILES["ice_wizardProjectile"]["target_buff_data"]
        self.assertEqual((buff["speed_multiplier"], buff["hit_speed_multiplier"]), (-30, -30))

    def test_an_ice_wizard_hit_leaves_70_percent_speed(self):
        battle = _battle("IceWizard", "Golem")
        wizard = _spawn(battle, 0, "IceWizard", 9000, 9000)[0]
        wizard.speed_config.speed = 0
        golem = _frozen(battle, 1, "Golem", 9000, 13000)
        factor = None
        for _ in range(100):
            battle.step()
            entry = golem.status_buffs.get("IceWizardSlowDown")
            if entry:
                factor = entry[1]
                break
        self.assertAlmostEqual(factor, 0.70)


class PartyRocketAreaTest(unittest.TestCase):

    def test_the_rocket_lands_its_4_tile_area(self):
        # Wiki: radius 4 tiles; shipped GoblinMorphProjectile -> GoblinMorphAOE*
        # radius 4000 -> GoblinMorphAOEDamage 9999, 0 to towers. The goblin
        # morph itself is not modelled: the troops in the area die.
        row = SPELLS["GoblinPartyRocket"]
        self.assertEqual((row["radius"], row["damage"], row["crown_tower_damage_percent"]),
                         (4000, 9999, -100))
        battle = _battle("GoblinPartyRocket", "Knight")
        # An event card since the new-cards hooks (2026-12): refused on the
        # ladder, so the rocket is played in an event battle.
        battle = Battle(decks=(("GoblinPartyRocket",) * 8, ("Knight",) * 8), event_cards=True)
        battle.sides[0].elixir = battle.sides[1].elixir = 10 ** 6
        knight = _frozen(battle, 1, "Knight", 9500 + 3500, 22500)
        battle.play_card(0, "GoblinPartyRocket", 9500, 22500)
        for _ in range(160):
            battle.step()
        self.assertTrue(knight.dead)


class DeathDamageLevelTest(unittest.TestCase):
    """A death blast scales with the dying unit's level."""

    def _blast(self, card):
        """Death-blast loss of a frozen enemy Golem beside a dying ``card``."""
        battle = Battle(decks=((card,) * 8, ("Zap",) * 8))
        battle.sides[1].elixir = 10 ** 6
        for unit in battle.units:
            if unit.kind in TOWERS:
                unit.attack_forbidden = True
        body = _frozen(battle, 0, card, 9500, 12500)
        victim = _frozen(battle, 1, "Golem", 9500, 13500)
        body.hp.hit_points = 1
        self.assertTrue(battle.play_card(1, "Zap", 9500, 12500))
        for _ in range(40):
            last = _total(victim)
            battle.step()
            if body.dead:
                # The loss on the tick the body dies is the blast alone.
                return last - _total(victim)
        self.fail("the body did not die")

    def test_golem_225_and_golemite_99(self):
        self.assertEqual(_stat(CARDS["Golem"]["death_damage"], 11, _rarity("Golem"), 1), 225)
        self.assertEqual(_stat(CARDS["Golemite"]["death_damage"], 11, _rarity("Golemite"), 1), 99)

    def test_ice_golem_blast_deals_84(self):
        # Wiki: Ice Golem death damage 84 (shipped 33 Common; was dealt raw, 33).
        self.assertEqual(self._blast("IceGolemite"), 84)


class RamRiderChargeTest(unittest.TestCase):

    def test_the_ram_charges_for_542(self):
        # Wiki: Ram Rider charge 542 at level 11 (shipped Ram DamageSpecial 212);
        # the movement columns were looked up under the card name RamRider (the
        # rider's row, no ChargeRange), so the Ram never charged (271).
        battle = _battle("RamRider", "Cannon")
        cannon = _frozen(battle, 1, "Cannon", 9000, 14500)
        cannon.hp.hit_points = 10 ** 6
        battle.play_card(0, "RamRider", 9000, 8000)
        last = _total(cannon)
        first = None
        for _ in range(300):
            battle.step()
            now = _total(cannon)
            # A building also decays a few points a tick over its life time.
            if last - now > 50:
                first = last - now
                break
            last = now
        # The Cannon's own life-time decay (1 a tick) lands on the same tick.
        self.assertEqual(first, 542 + 1)


if __name__ == "__main__":
    unittest.main()
