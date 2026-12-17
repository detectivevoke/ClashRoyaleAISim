# Every shipped hero ability row, and the timers Battle.activate_ability applies.
#
# The source is the hero-form tables checked in under src/crsim/data/hero_forms/:
# each [EXT.<HeroRow>] names an [ABILITY.<Row>] with CastTime, TriggerDelay,
# MaxCharges, an optional Cooldown and an OnActivationAction. The tests parse
# those tables rather than restating their numbers, so a changed row fails here.

import glob
import os
import sys
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, Unit, _rarity, _stat
from crsim.match_side import SCALE
from crsim.card_data_all import HERO_BY_BASE, HERO_FORMS


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
HERO_FORMS_DIR = os.path.join(ROOT, "src", "crsim", "data", "hero_forms")

# (base card, the hero body row it spawns, the ability row that body names).
# The 16 card-playable heroes plus GoblinHero, whose banner row carries
# "Ability = GoblinHero_Ability" (data/hero_forms/...goblins_hero.toml:107).
HEROES = (
    ("Balloon", "BalloonHero", "BalloonHero_Ability"),
    ("Barbarian", "BarbLogBarbarianHero", "BarbLogHeroAbility"),
    ("Berserker", "BerserkerHero", "BerserkerHeroAbility"),
    ("Bowler", "BowlerHero", "BowlerHeroAbility"),
    ("DarkPrince", "DarkPrinceHero", "DarkPrinceHero_Ability"),
    ("ElectroWizard", "ElectroWizardHero", "ElectroWizardHero_Ability"),
    ("EliteArcher", "EliteArcherHero", "EliteArcherHero_Ability"),
    ("Giant", "GiantHero", "GiantHero_Ability"),
    ("GoblinHero_Base", "GoblinHero", "GoblinHero_Ability"),
    ("IceGolemite", "IceGolemiteHero", "IceGolemiteHero_Ability"),
    ("IceWizard", "IceWizardHero", "IceWizardHero_ability"),
    ("Knight", "KnightHero", "Knight_hero_Ability"),
    ("MegaMinion", "MegaMinionHero", "MegaMinion_Teleport_Ability"),
    ("MiniPekka", "MiniPekkaHero", "MiniPekkHeroAbility"),
    ("Musketeer", "MusketeerHero", "Musketeer_hero_Ability"),
    ("Tombstone", "TombstoneHero", "Tombstone_hero_Ability"),
    ("Valkyrie", "ValkyrieHero", "ValkyrieHero_Ability"),
    ("Wizard", "WizardHero", "WizardHeroAbility"),
)


def ability_row(name):
    """The [ABILITY.<name>] row from the shipped hero-form tables."""
    for path in sorted(glob.glob(os.path.join(HERO_FORMS_DIR, "*.toml"))):
        if path.endswith("_spell.toml"):
            continue
        with open(path, "rb") as stream:
            document = tomllib.load(stream)
        row = document.get("ABILITY", {}).get(name)
        if row is not None:
            return row
    raise AssertionError("no shipped [ABILITY.%s] row" % name)


def make_battle(base):
    return Battle(decks=((base,), (base,)), levels=(11, 11), king_levels=(11, 11),
                  card_levels=({base: 11}, {base: 11}), heroes={base})


def make_unit(battle, unit_id, side, card, x, y, row_override=None):
    unit = Unit(battle, unit_id, side, "troop", x, y, card, level=11,
                row_override=row_override)
    battle._register(unit)
    # A hero still deploying holds a paid use until it lands (abilities.py,
    # review-4 R4-4), so the bodies made here by hand are set down as deployed,
    # as a played body is after its deploy time, to cast on the command's step.
    unit.deploy_countdown = 0
    unit.entity.state = S.STANDING
    return unit


def mark_settles(battle):
    """Steps past the Mega Minion mark's first pick (MarkStart 1500 ms after the
    hero's start): before it the warp is ABILITY_DISABLED and refused."""
    from crsim import hero_abilities as H
    for _ in range(H.MARK_START_MS // 50 + 2):
        battle.step()


# Hero rows whose ability reaches no [ABILITY.*] row from the hero body itself:
# the ability sits on a body the hero makes later (GoblinHero_Flag_Building,
# TombstoneHero_Monster_Passive). In a played match battle.py sends a command on
# them to that body (hero_abilities_more.ability_body_id), which pays its
# ManaCost once (test_hero_abilities_more GoblinsTest / TombstoneTest). A bare
# body made here, with no banner or passive monster to redirect to, still
# reaches the battle's legacy hero path: free, and castable while deploying.
LEGACY_HEROES = {"GoblinHero", "TombstoneHero"}


class HeroAbilityRowsTest(unittest.TestCase):
    """One test per shipped hero body, asserting the row's timers it applies."""

    def test_the_table_is_the_shipped_hero_bodies_with_an_ability_row(self):
        # The mapping is hand-written, so this pins its extent: every entry has a
        # real [ABILITY.*] row, every base routes to its hero body through the
        # shipped mapping, and no hero body with an ability row is left out.
        self.assertEqual(len(HEROES), 18)  # the 17 card-playable hero bodies plus GoblinHero
        self.assertEqual(len({hero for _, hero, _ in HEROES}), len(HEROES))
        for base, hero, ability in HEROES:
            self.assertEqual(HERO_BY_BASE.get(base), hero, base)
            self.assertIn("CastTime", ability_row(ability), ability)
        bodies = {hero for _, hero, _ in HEROES}
        # Secondary forms inherit their base hero's ability through HERO_FORMS.
        for sub, base in (("BerserkerHero_BearForm", "BerserkerHero"),
                          ("WizardHero_air", "WizardHero"),
                          ("BarbLogBarbarianHeroNaked", "BarbLogBarbarianHero"),
                          ("IceWizardHeroFloatingCube", "IceWizardHero")):
            self.assertEqual(HERO_FORMS.get(sub), base)
            self.assertIn(base, bodies)


def _hero_test(base, hero_row, ability_name):
    def test(self):
        row = ability_row(ability_name)
        cast_ms = row.get("CastTime", 0)
        trigger_ms = row.get("TriggerDelay", 0)
        cooldown_ms = row.get("Cooldown", 0)
        max_charges = row.get("MaxCharges", 0)

        battle = make_battle(base)
        unit = make_unit(battle, 900001, 0, hero_row, 9000, 5000,
                         row_override=hero_row)
        self.assertTrue(unit.hero_form, hero_row)
        self.assertEqual(unit.ability_charges, max_charges, hero_row)
        if hero_row == "MegaMinionHero":
            # Re-pinned: with no enemy to mark the warp is ABILITY_DISABLED and
            # the system refuses it (hero_abilities._mega_minion_can_activate).
            make_unit(battle, 900101, 1, "Knight", 9000, 25000)
            mark_settles(battle)
        now = battle.time_ms
        battle.sides[0].elixir = 10 * SCALE

        self.assertTrue(battle.activate_ability(unit.id), hero_row)
        # Re-pinned: every hero ability now pays its row's ManaCost (the legacy
        # path cast for free). Real game: each hero ability costs elixir and is
        # single-use (Supercell, final August balance changes, 2026-08-04).
        paid = 0 if hero_row in LEGACY_HEROES else row.get("ManaCost", 0)
        self.assertEqual(battle.sides[0].elixir, (10 - paid) * SCALE, hero_row)
        # Re-pinned: a row with CastTime 0 has no cast (the legacy path set
        # CASTING with cast_until_ms = now, which the next unit visit left at once).
        if cast_ms or hero_row in LEGACY_HEROES:
            self.assertEqual(unit.entity.state, S.CASTING, hero_row)
        else:
            self.assertNotEqual(unit.entity.state, S.CASTING, hero_row)
        self.assertEqual(unit.ability_charges, max_charges - 1, hero_row)
        self.assertEqual(unit.cast_until_ms, now + cast_ms, hero_row)
        self.assertEqual(unit.ability_until_ms, now + cast_ms, hero_row)
        self.assertEqual(unit.ability_trigger_until_ms, now + trigger_ms, hero_row)
        self.assertEqual(unit.ability_cooldown_until_ms, now + cooldown_ms, hero_row)

        # A second tap on the same body finds no charge, whatever the cooldown.
        self.assertFalse(battle.activate_ability(unit.id), hero_row)

    return test


for _base, _hero, _ability in HEROES:
    setattr(HeroAbilityRowsTest, "test_" + _hero, _hero_test(_base, _hero, _ability))


class HeroAbilityRefusalTest(unittest.TestCase):
    def test_a_non_hero_body_has_no_ability(self):
        battle = Battle()
        knight = make_unit(battle, 900002, 0, "Knight", 9000, 5000)
        self.assertFalse(knight.hero_form)
        self.assertEqual(knight.ability_charges, 0)
        self.assertFalse(battle.activate_ability(knight.id))

    def test_a_dead_hero_refuses(self):
        battle = make_battle("Knight")
        hero = make_unit(battle, 900003, 0, "KnightHero", 9000, 5000,
                         row_override="KnightHero")
        hero.dead = True
        self.assertFalse(battle.activate_ability(hero.id))
        self.assertEqual(hero.ability_charges, 1)

    def test_a_hero_with_no_charge_refuses(self):
        battle = make_battle("Knight")
        hero = make_unit(battle, 900004, 0, "KnightHero", 9000, 5000,
                         row_override="KnightHero")
        # Re-pinned: the charge lives in the ability system's slot (abilities.py),
        # so it is spent by a use rather than by writing the unit's mirror.
        battle.sides[0].elixir = 10 * SCALE
        self.assertTrue(battle.activate_ability(hero.id))
        cast_until = hero.cast_until_ms
        battle.time_ms = cast_until  # the cast is over
        self.assertFalse(battle.activate_ability(hero.id))
        self.assertEqual(battle.abilities.last_refusal, "no_charges")
        self.assertEqual(hero.cast_until_ms, cast_until)
        self.assertEqual(hero.ability_charges, 0)
        self.assertEqual(battle.sides[0].elixir, 8 * SCALE)

    def test_a_hero_on_cooldown_refuses(self):
        battle = make_battle("MegaMinion")
        hero = make_unit(battle, 900005, 0, "MegaMinionHero", 9000, 5000,
                         row_override="MegaMinionHero")
        make_unit(battle, 900105, 1, "Knight", 9000, 25000)  # a mark target
        mark_settles(battle)
        battle.sides[0].elixir = 10 * SCALE
        self.assertTrue(battle.activate_ability(hero.id))
        self.assertEqual(hero.ability_cooldown_until_ms, battle.time_ms + 1000)
        # Refill the charge by hand (re-pinned: in the system's slot): the
        # cooldown alone must still refuse.
        slot = battle.abilities.slots[(0, "MegaMinion_Teleport_Ability")]
        slot.charges = 1
        self.assertFalse(battle.activate_ability(hero.id))
        self.assertEqual(battle.abilities.last_refusal, "cooldown")
        self.assertEqual(slot.charges, 1)
        battle.time_ms = hero.ability_cooldown_until_ms
        hero.entity.state = S.STANDING  # the 250 ms cast is over by then
        self.assertTrue(battle.activate_ability(hero.id))
        self.assertEqual(hero.ability_charges, 0)

    def test_an_unknown_id_refuses(self):
        self.assertFalse(make_battle("Knight").activate_ability(123456))


class HeroAbilityTimingTest(unittest.TestCase):
    def test_casting_lasts_the_rows_cast_time(self):
        for base, hero_row, ability in (("MegaMinion", "MegaMinionHero",
                                         "MegaMinion_Teleport_Ability"),
                                        ("Knight", "KnightHero", "Knight_hero_Ability")):
            with self.subTest(hero=hero_row):
                cast_ms = ability_row(ability)["CastTime"]
                battle = make_battle(base)
                hero = make_unit(battle, 900006, 0, hero_row, 9000, 5000,
                                 row_override=hero_row)
                # Re-pinned: a mark target for the Mega Minion (else refused).
                make_unit(battle, 900106, 1, "Knight", 9000, 25000)
                if hero_row == "MegaMinionHero":
                    mark_settles(battle)
                battle.sides[0].elixir = 10 * SCALE
                self.assertTrue(battle.activate_ability(hero.id))
                ticks_before_end = (cast_ms - 1) // 50 + 1
                for _ in range(ticks_before_end):
                    self.assertEqual(hero.entity.state, S.CASTING, hero_row)
                    battle.step()
                # The tick that reaches cast_until_ms leaves the casting state.
                battle.step()
                self.assertNotEqual(hero.entity.state, S.CASTING, hero_row)

    def test_only_mega_minion_publishes_a_cooldown(self):
        cooldowns = {ability: ability_row(ability).get("Cooldown", 0)
                     for _, _, ability in HEROES}
        self.assertEqual({name: ms for name, ms in cooldowns.items() if ms},
                         {"MegaMinion_Teleport_Ability": 1000})
        charges = {ability: ability_row(ability).get("MaxCharges", 0)
                   for _, _, ability in HEROES}
        self.assertEqual(set(charges.values()), {1})


class IceGolemiteAbilityEffectTest(unittest.TestCase):
    """The one hero effect the existing damage/status helpers can express."""

    def test_the_first_damage_and_slow_hit_lands_on_enemies_only(self):
        battle = Battle()
        hero = make_unit(battle, 900007, 0, "IceGolemiteHero", 9000, 5000,
                         row_override="IceGolemiteHero")
        enemy = make_unit(battle, 900008, 1, "Knight", 10000, 5000)
        ally = make_unit(battle, 900009, 0, "Knight", 10000, 5000)
        enemy_hp = enemy.hp.hit_points
        ally_hp = ally.hp.hit_points

        battle.sides[0].elixir = 10 * SCALE
        self.assertTrue(battle.activate_ability(hero.id))
        # Re-pinned: the hit is the registered effect (hero_abilities_more
        # Snowstorm's first pulse), fired by the ability system at TriggerDelay 0, at
        # the end of the command's step. Run just the system's part of that step
        # so the Knights' own swings do not enter the numbers.
        battle.abilities.tick()
        battle.abilities.after_units()

        damage = _stat(27, 11, _rarity("IceGolemiteHero"), 1)
        self.assertEqual(enemy.hp.hit_points, enemy_hp - damage)
        self.assertEqual(ally.hp.hit_points, ally_hp)
        self.assertAlmostEqual(enemy.slow_multiplier, 0.7)
        self.assertAlmostEqual(enemy.hit_speed_multiplier, 0.7)
        self.assertAlmostEqual(ally.slow_multiplier, 1.0)
        self.assertAlmostEqual(ally.hit_speed_multiplier, 1.0)


if __name__ == "__main__":
    unittest.main()
