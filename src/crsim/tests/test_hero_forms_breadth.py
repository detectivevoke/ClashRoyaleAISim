"""Breadth audit of the hero-form plays: one executed play per shipped hero card,
the bodies it makes, the ability timers its row publishes, and the rows that no
play can ever make.

Every number below is a measurement of the current crsim tree (2026-11-30), not
of a design document.  A hero card is a key of the generated ``HERO_CARDS``
(review-4 R4-5: the shipped [SPELL_HERO.*] rows, card by card), which
scenario_levels.hero_cards also reads.  That gives 18 cards: the 16 of
test_hero_forms.py, hero Goblins and hero Barbarian Barrel.  (The table used to
be ``HERO_FORMS[row]`` for every row ending in ``Hero``, which named the
sub-rows ``Barbarian`` and ``GoblinHero_Base`` as cards: neither is a card.)

The play
========
Each card is played alone, at level 11, at (9500, 6500) on tick 5 of an empty
board, with no enemy in range.  The step that follows the play makes the bodies;
"first" is the play tick whose step makes them (the recording shows its play-tick
bodies on that same frame).  State 4 is ``state.DEPLOYING``; every body has
``wait_countdown`` 0 and a 1000 ms deploy row, so the snapshot below is the
deploying one.  HP is ``unit.hp.hit_points`` at level 11.

card              bodies                                                  HP       lvl side tile  state first
----------------  ------------------------------------------------------  -------  ---  ---  -----  ----  -----
Balloon           BalloonHero                                             1676     11   0   (9,5)   4     5
BarbLog           BarbLogBarbarianHero (the hero roll's end, 4500 on)     716      11   0   (9,11)  4     28
Berserker         BerserkerHero                                           896      11   0   (9,5)   4     5
Bowler            BowlerHero                                              2081     11   0   (9,5)   4     5
DarkPrince        DarkPrinceHero                                          1200     11   0   (9,5)   4     5
ElectroWizard     ElectroWizardHero                                       714      11   0   (9,5)   4     5
EliteArcher       EliteArcherHero                                         529      11   0   (9,5)   4     5
Giant             GiantHero                                               3968     11   0   (9,5)   4     5
Goblins           GoblinHero x4 (the Goblins formation, staggered)        202      11   0   (10,5)  4/11  5
IceGolemite       IceGolemiteHero                                         1228     11   0   (9,5)   4     5
IceWizard         IceWizardHero                                           688      11   0   (9,5)   4     5
Knight            KnightHero                                              1766     11   0   (9,5)   4     5
MegaMinion        MegaMinionHero                                          837      11   0   (9,5)   4     5
MiniPekka         MiniPekkaHero                                           1390     11   0   (9,5)   4     5
Musketeer         MusketeerHero                                           721      11   0   (9,5)   4     5
Tombstone         TombstoneHero_visual_dummy                              2559997  11   0   (9,5)   4     5
                  TombstoneHero                                           529      11   0   (9,5)   4     5
                  TombstoneHero_Monster_Passive                           529      11   0   (9,5)   4     5
Valkyrie          ValkyrieHero                                            1907     11   0   (9,5)   4     5
Wizard            WizardHero                                              755      11   0   (9,5)   4     5

Only TombstoneHero (the champion) is a hero body with an ability charge; the
recording's visual dummy and passive monster are scenery (``hero_form`` False,
``ability_charges`` 0, ``targetable`` 0).  Every other play makes exactly one
hero body with one charge and a targetable entity.

Ability timers
==============
The shipped [ABILITY.*] rows publish CastTime, TriggerDelay, an optional
Cooldown (absent means 0) and MaxCharges.  All 18 rows carry MaxCharges 1 and
only MegaMinion_Teleport_Ability carries a cooldown (1000 ms).  The engine's
``Battle.activate_ability`` hard-codes exactly this table:

card              body row               [ABILITY.<row>]                Cast Trigger Cool Max
----------------  ---------------------  -----------------------------  ----  ------  ----  ---
Balloon           BalloonHero            BalloonHero_Ability             0      0      0    1
BarbLog           BarbLogBarbarianHero   BarbLogHeroAbility             950     50      0    1
Berserker         BerserkerHero          BerserkerHeroAbility           1450    100      0    1
Bowler            BowlerHero             BowlerHeroAbility              2500    200      0    1
DarkPrince        DarkPrinceHero         DarkPrinceHero_Ability         2000     50      0    1
ElectroWizard     ElectroWizardHero      ElectroWizardHero_Ability       450    250      0    1
EliteArcher       EliteArcherHero        EliteArcherHero_Ability         950    250      0    1
Giant             GiantHero              GiantHero_Ability                0      0      0    1
Goblins           GoblinHero             GoblinHero_Ability              500    500      0    1
IceGolemite       IceGolemiteHero        IceGolemiteHero_Ability          0      0      0    1
IceWizard         IceWizardHero          IceWizardHero_ability            0      0      0    1
Knight            KnightHero             Knight_hero_Ability            1200    150      0    1
MegaMinion        MegaMinionHero         MegaMinion_Teleport_Ability     250    200   1000    1
MiniPekka         MiniPekkaHero          MiniPekkHeroAbility             950    200      0    1
Musketeer         MusketeerHero          Musketeer_hero_Ability          950    200      0    1
Tombstone         TombstoneHero          Tombstone_hero_Ability           0      0      0    1
Valkyrie          ValkyrieHero           ValkyrieHero_Ability             0      0      0    1
Wizard            WizardHero             WizardHeroAbility               950    200      0    1

Heroes with no data-driven ability
==================================
Two of the 18 hero bodies do not name an ability on their own row:

* GoblinHero: ``[CHARACTER.GoblinHero_Flag_Building]`` carries
  ``Ability = "GoblinHero_Ability"`` (goblins_hero.toml:107), not GoblinHero.
  The flag building is never spawned by this engine.
* TombstoneHero: ``[CHARACTER.TombstoneHero_Monster_Passive]`` carries
  ``Ability = "Tombstone_hero_Ability"`` (tombstone_hero.toml:253), not
  TombstoneHero.  The engine gives the charge to the hero body instead.

The other 16 bodies name their ability directly.  The split forms are also
silent on their own rows: BarbLogBarbarianHeroNaked and
IceWizardHeroFloatingCube set ``Ability = ""``; BerserkerHero_BearForm and
WizardHero_air name none.  The engine's HERO_FORMS fallback still lets them
inherit the base form's timer, which the data does not state.

Unplayable hero rows
====================
A hero play makes 18 of the 42 rows HERO_FORMS names (the Tombstone play also
makes two character rows the table does not key, TombstoneHero_visual_dummy
and TombstoneHero_Monster_Passive).  The other 24 rows are listed in
UNPLAYABLE_HERO_ROWS: no hero play can make any of them, and all 24 have cost
99 under their own row name.  They are the projectile aliases, the alternate
forms and morphs, the broken tombstone, and the Goblin/Skeleton mapping rows
(Goblin_dummy, TombstoneHeroSkeleton) that a normal play of those cards never
reads.  Every hero card is playable: GoblinHero_Base (cost 99) was a row the
old derivation took for a card; the Goblins card plays GoblinHero.

scripted_ladder tick 190-215
============================
Ticks 190 and 191 have no TombstoneHero bodies.  Tick 192 (the Tombstone play
tick) matches the recording exactly: 5000011 dummy 2559997 HP, 5000012 hero
529 HP, 5000013 passive monster 529 HP, all side 0, state 4 (DEPLOYING) at
(3500, 9500).  Rows, sides and positions match at every tick through 215, and
the HP now matches too: the trio holds (2559997, 529, 529) through tick 212
and first loses a point at 213, exactly as the recording does.

The lifetime decay is gated on the entity state as crforge's hit-points visit is
(``CharacterEntity.java:5895-5900``: no decay while ``DEPLOYING``,
``WAITING_TO_DEPLOY`` or ``SPAWN_PATHFIND``).  That gate landed in crsim at
commit ``e6c7650`` in ``Battle._tick_unit``.  The engine also leaves the deploy
standing at 211 like the recording and, since ``05ed723`` (a speed-0 row
resumes STANDING), keeps standing (state 0) at 212 and 213 as the recording
does; it used to walk from 212.  The HP is identical because the gate holds
the deploy window.
"""

import glob
import os
import sys
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle
from crsim.card_data_all import HERO_CARD_PROJECTILES, HERO_FORMS, HERO_GROUP_CARDS
from crsim.card_data_all import HERO_CARDS as HERO_BODY_OF
from crsim.card_data_all import cost as all_card_cost
from crsim.replay_commands import plays_from_scenario
from crsim.tests import test_harness as harness


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
HERO_FORMS_DIR = os.path.join(ROOT, "src", "crsim", "data", "hero_forms")

LEVEL = 11
# A tile centre: play_card places through deploy_mask, which snaps the play
# there (was (9000, 5000), which it moved to (9500, 5500); one tile up, since
# the mask moves the 3x3 Tombstone footprint off (9500, 5500) to (9500, 6500)).
PLAY_X, PLAY_Y = 9500, 6500
PLAY_TILE = (PLAY_X // 1000, PLAY_Y // 1000)
PLAY_TICK = 5

# The 18 hero cards (HERO_CARDS, the shipped [SPELL_HERO.*] rows), sorted, and
# the hero body each one's play makes.
HERO_CARDS = tuple(sorted(HERO_BODY_OF))
HERO_ROWS = tuple(HERO_BODY_OF[card] for card in HERO_CARDS)

# Pinned post-step board: (body row, HP, level, side, tile, state, first tick).
# Tile (9, 6) since the play point moved to (9500, 6500) (deploy mask, above).
HERO_PLAYS = (
    ("Balloon", (("BalloonHero", 1676, 11, 0, (9, 6), 4, 5),)),
    # Re-pinned (R4-5): the card is the Barbarian Barrel, not the Barbarian
    # sub-row. Its hero log (BarbLogHeroProjectile's roll) leaves the hero
    # barbarian at the end of its 4500 roll, 23 ticks after the play.
    ("BarbLog", (("BarbLogBarbarianHero", 716, 11, 0, (9, 11), 4, 28),)),
    ("Berserker", (("BerserkerHero", 896, 11, 0, (9, 6), 4, 5),)),
    ("Bowler", (("BowlerHero", 2081, 11, 0, (9, 6), 4, 5),)),
    ("DarkPrince", (("DarkPrinceHero", 1200, 11, 0, (9, 6), 4, 5),)),
    ("ElectroWizard", (("ElectroWizardHero", 714, 11, 0, (9, 6), 4, 5),)),
    ("EliteArcher", (("EliteArcherHero", 529, 11, 0, (9, 6), 4, 5),)),
    ("Giant", (("GiantHero", 3968, 11, 0, (9, 6), 4, 5),)),
    # Re-pinned (R4-5): the card is Goblins (was the GoblinHero_Base row, a
    # refused play injected through _spawn). SPELL_HERO.Goblins_hero summons
    # four GoblinHero on the Goblins formation, the later three waiting.
    ("Goblins", (("GoblinHero", 202, 11, 0, (10, 5), 4, 5),
                 ("GoblinHero", 202, 11, 0, (10, 7), 11, 5),
                 ("GoblinHero", 202, 11, 0, (8, 7), 11, 5),
                 ("GoblinHero", 202, 11, 0, (8, 5), 11, 5))),
    ("IceGolemite", (("IceGolemiteHero", 1228, 11, 0, (9, 6), 4, 5),)),
    # Re-pinned: the hero form's floating cube rider (SpawnAttach) is made first;
    # the generator used to drop its SpawnCharacter.
    ("IceWizard", (("IceWizardHeroFloatingCube", 688, 11, 0, (9, 6), 4, 5),
                   ("IceWizardHero", 688, 11, 0, (9, 6), 4, 5))),
    ("Knight", (("KnightHero", 1766, 11, 0, (9, 6), 4, 5),)),
    ("MegaMinion", (("MegaMinionHero", 837, 11, 0, (9, 6), 4, 5),)),
    ("MiniPekka", (("MiniPekkaHero", 1390, 11, 0, (9, 6), 4, 5),)),
    ("Musketeer", (("MusketeerHero", 721, 11, 0, (9, 6), 4, 5),)),
    ("Tombstone", (("TombstoneHero_visual_dummy", 2559997, 11, 0, (9, 6), 4, 5),
                   ("TombstoneHero", 529, 11, 0, (9, 6), 4, 5),
                   ("TombstoneHero_Monster_Passive", 529, 11, 0, (9, 6), 4, 5))),
    ("Valkyrie", (("ValkyrieHero", 1907, 11, 0, (9, 6), 4, 5),)),
    ("Wizard", (("WizardHero", 755, 11, 0, (9, 6), 4, 5),)),
)

# No hero card is refused (was GoblinHero_Base, a row taken for a card).
UNPLAYABLE_HERO_CARDS = ()

# HERO_FORMS rows no hero play makes (all 24, sorted).  Every one costs 99 under
# its own row name; Goblin_dummy and TombstoneHeroSkeleton are the Goblin and
# Skeleton mapping rows that only the hero table's lookup could use.
UNPLAYABLE_HERO_ROWS = (
    "BalloonHero_Bomb",
    "BarbLogBarbarianHeroNaked",
    "BarbLogHeroProjectile",
    "BarbLogHeroProjectileReRolling",
    "BarbLogHeroProjectileRolling",
    "BerserkerHero_BearForm",
    "BowlerHeroProjectile",
    "BowlerHero_SiegeProjectile",
    "BowlerHero_SiegeProjectile_CloseRange",
    "EliteArcherHero_Ability_Power_Shot_Projectile_Middle",
    "EliteArcherHero_Ability_Triple_Shot_Projectile",
    "EliteArcherHero_arrow_projectile",
    "GoblinHero_Base",
    "Goblin_dummy",
    "IceWizardHeroProjectile",
    "MegaMinionHeroProjectile",
    "MegaMinionSpit_DoubleDamage",
    "MusketeerTurret_Projectile",
    "TombstoneHeroSkeleton",
    "TombstoneHero_broken_visual_dummy",
    "WizardHeroAbilityProjectile",
    "WizardHero_air",
    "Wizard_hero_ground_projectile",
)

# The Tombstone scenery rows: no champion, no charge, not targetable.
SCENERY = frozenset(("TombstoneHero_visual_dummy", "TombstoneHero_broken_visual_dummy",
                     "TombstoneHero_Monster_Passive"))
# Attached riders a hero play makes: no hero body, no charge (riders.make_riders).
HERO_RIDERS = frozenset(("IceWizardHeroFloatingCube",))

# (card, hero body row, the [ABILITY.<row>] its body names).
HERO_ABILITIES = (
    ("Balloon", "BalloonHero", "BalloonHero_Ability"),
    ("BarbLog", "BarbLogBarbarianHero", "BarbLogHeroAbility"),
    ("Berserker", "BerserkerHero", "BerserkerHeroAbility"),
    ("Bowler", "BowlerHero", "BowlerHeroAbility"),
    ("DarkPrince", "DarkPrinceHero", "DarkPrinceHero_Ability"),
    ("ElectroWizard", "ElectroWizardHero", "ElectroWizardHero_Ability"),
    ("EliteArcher", "EliteArcherHero", "EliteArcherHero_Ability"),
    ("Giant", "GiantHero", "GiantHero_Ability"),
    ("Goblins", "GoblinHero", "GoblinHero_Ability"),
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

# The shipped [ABILITY.*] timers as (CastTime, TriggerDelay, Cooldown, MaxCharges).
ABILITY_TIMERS = {
    "BalloonHero_Ability": (0, 0, 0, 1),
    "BarbLogHeroAbility": (950, 50, 0, 1),
    "BerserkerHeroAbility": (1450, 100, 0, 1),
    "BowlerHeroAbility": (2500, 200, 0, 1),
    "DarkPrinceHero_Ability": (2000, 50, 0, 1),
    "ElectroWizardHero_Ability": (450, 250, 0, 1),
    "EliteArcherHero_Ability": (950, 250, 0, 1),
    "GiantHero_Ability": (0, 0, 0, 1),
    "GoblinHero_Ability": (500, 500, 0, 1),
    "IceGolemiteHero_Ability": (0, 0, 0, 1),
    "IceWizardHero_ability": (0, 0, 0, 1),
    "Knight_hero_Ability": (1200, 150, 0, 1),
    "MegaMinion_Teleport_Ability": (250, 200, 1000, 1),
    "MiniPekkHeroAbility": (950, 200, 0, 1),
    "Musketeer_hero_Ability": (950, 200, 0, 1),
    "Tombstone_hero_Ability": (0, 0, 0, 1),
    "ValkyrieHero_Ability": (0, 0, 0, 1),
    "WizardHeroAbility": (950, 200, 0, 1),
}

# The two hero bodies whose own row names no ability, and the row that carries
# it instead (data/hero_forms/*.toml).
NO_DATA_DRIVEN_ABILITY = ("GoblinHero", "TombstoneHero")
ABILITY_CARRIER = {
    "GoblinHero": "GoblinHero_Flag_Building",
    "TombstoneHero": "TombstoneHero_Monster_Passive",
}

# The split forms whose own rows publish no ability (two say so explicitly).
SILENT_FORMS = {
    "BarbLogBarbarianHeroNaked": "",
    "IceWizardHeroFloatingCube": "",
    "BerserkerHero_BearForm": None,
    "WizardHero_air": None,
}

# scripted_ladder: the Tombstone play tick and the next ticks of the trio.
TRIO = (5000011, 5000012, 5000013)
RECORDED_TRIO_192 = {
    5000011: ("TombstoneHero_visual_dummy", 2559997, 0, 4, 3500, 9500),
    5000012: ("TombstoneHero", 529, 0, 4, 3500, 9500),
    5000013: ("TombstoneHero_Monster_Passive", 529, 0, 4, 3500, 9500),
}
# Re-pinned 2026-11-30: the deploy-gated decay holds the trio at full HP, so the
# engine tuple equals the recording at every tick (was 528/528 ... 522/524).
ENGINE_TRIO_HP = {tick: (2559997, 529, 529) for tick in range(193, 201)}
RECORDED_TRIO_HP_190_TO_200 = (2559997, 529, 529)
TRIPLE_HOLD_UNTIL = 212          # the recording's hero/monster hold 529 through here
RECORDED_FIRST_DECAY = 213
ENGINE_FIRST_DECAY = 213         # gated decay: CharacterEntity.java:5895-5900, e6c7650


# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------

def _documents():
    for path in sorted(glob.glob(os.path.join(HERO_FORMS_DIR, "*.toml"))):
        if path.endswith("_spell.toml"):
            continue
        with open(path, "rb") as stream:
            yield tomllib.load(stream)


def ability_row(name):
    """The shipped [ABILITY.<name>] row."""
    for document in _documents():
        row = document.get("ABILITY", {}).get(name)
        if row is not None:
            return row
    raise AssertionError("no shipped [ABILITY.%s] row" % name)


def ability_owner_rows():
    """Every row that names an Ability, mapped to the ability name."""
    owners = {}
    for document in _documents():
        for section in ("EXT", "CHARACTER"):
            for row, data in document.get(section, {}).items():
                if "Ability" in data:
                    owners[row] = data["Ability"]
    return owners


# ---------------------------------------------------------------------------
# Play helpers
# ---------------------------------------------------------------------------

def new_battle(card):
    battle = Battle(decks=((card,), (card,)), levels=(LEVEL, LEVEL),
                    king_levels=(LEVEL, LEVEL),
                    card_levels=({card: LEVEL}, {card: LEVEL}), heroes={card})
    battle.sides[0].elixir = 20 * 10000
    battle.sides[0].hand.slots = [0, -1, -1, -1]
    battle.sides[0].hand.queue = []
    for _ in range(PLAY_TICK):
        battle.step()
    return battle


def measure_play(card):
    """Play ``card`` at PLAY_X/PLAY_Y and return the bodies the next step makes.

    Returns (accepted, entries, battle, bodies).  A spell hero (the Barbarian
    Barrel) makes its body at the end of its roll: the steps run until it
    stands, and "first" is the tick whose step made it.
    """
    battle = new_battle(card)
    before = {id(unit) for unit in battle.units}
    accepted = battle.play_card(0, card, PLAY_X, PLAY_Y)
    bodies = []
    for _ in range(100):
        first_tick = battle.tick
        battle.step()
        bodies = [unit for unit in battle.units
                  if id(unit) not in before and unit.kind not in ("king", "princess")]
        if bodies or card not in HERO_CARD_PROJECTILES:
            break
    entries = tuple((unit.row, unit.hp.hit_points, unit.level, unit.side,
                     (unit.entity.x // 1000, unit.entity.y // 1000),
                     unit.entity.state, first_tick) for unit in bodies)
    return accepted, entries, battle, bodies


def hero_body(bodies, card):
    return next(unit for unit in bodies if unit.row == HERO_BODY_OF[card])


def ready_to_cast(battle, hero, card):
    """Re-pinned with the ability system (abilities.py): a hero still deploying
    holds a paid use until it lands (review-4 R4-4), so the body is landed first
    to cast on the command's step; every hero ability pays its
    ManaCost, and the Mega Minion's warp is refused until its mark has a target
    (MarkStart 1500 ms). Steps the played body down, gives an enemy to mark and
    fills the side's elixir. Returns the elixir before the command."""
    from crsim import hero_abilities as H
    from crsim.match_side import SCALE
    if card == "MegaMinion":
        battle._spawn(1, "Knight", PLAY_X, 28000)
        for _ in range(H.MARK_START_MS // 50 + 2):
            battle.step()
    for _ in range(100):
        if hero.entity.state not in (S.DEPLOYING, S.WAITING_TO_DEPLOY):
            break
        battle.step()
    battle.sides[0].elixir = 10 * SCALE
    return battle.sides[0].elixir


# ---------------------------------------------------------------------------
# 1. The table
# ---------------------------------------------------------------------------

class HeroPlayTableTest(unittest.TestCase):
    def test_the_table_is_the_shipped_hero_cards(self):
        self.assertEqual(len(HERO_ROWS), 18)
        self.assertEqual(len(set(HERO_CARDS)), 18)
        self.assertEqual(tuple(card for card, _ in HERO_PLAYS), HERO_CARDS)

    def test_every_hero_play_makes_its_pinned_bodies(self):
        for card, expected in HERO_PLAYS:
            with self.subTest(card=card):
                accepted, entries, battle, bodies = measure_play(card)
                self.assertEqual(accepted, card not in UNPLAYABLE_HERO_CARDS, card)
                self.assertEqual(entries, expected, card)
                self.assertEqual(battle.tick, expected[0][-1] + 1, card)
                self.assertEqual(tuple(unit.id for unit in bodies),
                                 tuple(range(bodies[0].id,
                                             bodies[0].id + len(bodies))), card)
                self.assertEqual(bodies[0].id, battle.next_id - len(bodies), card)
                for unit in bodies:
                    self.assertEqual(unit.level, LEVEL, card)
                    self.assertEqual(unit.side, 0, card)
                    if card in HERO_GROUP_CARDS or card in HERO_CARD_PROJECTILES:
                        continue   # the formation / the roll's end: pinned tiles
                    self.assertEqual(unit.entity.x, PLAY_X, card)
                    self.assertEqual(unit.entity.y, PLAY_Y, card)
                    self.assertEqual(unit.wait_countdown, 0, card)
                    self.assertEqual(unit.entity.state, S.DEPLOYING, card)

    def test_only_the_tombstone_hero_and_scenery_carry_a_charge(self):
        for card, _ in HERO_PLAYS:
            with self.subTest(card=card):
                _, _, battle, bodies = measure_play(card)
                for unit in bodies:
                    if unit.row in HERO_RIDERS:
                        self.assertFalse(unit.hero_form, unit.row)
                        self.assertEqual(unit.ability_charges, 0, unit.row)
                        continue
                    if unit.row == "GoblinHero":
                        # The goblins carry no charge: the button is the banner's
                        # (GoblinHero_Flag_Building Ability, made when the last
                        # goblin falls; test_hero_abilities_more GoblinsTest).
                        self.assertFalse(unit.hero_form, unit.row)
                        self.assertEqual(unit.ability_charges, 0, unit.row)
                        continue
                    scenery = unit.row in SCENERY
                    # The passive monster has the Tomb Queen's button from the play on.
                    button = unit.row == "TombstoneHero_Monster_Passive"
                    self.assertEqual(unit.hero_form, not scenery or button, unit.row)
                    self.assertEqual(unit.ability_charges, 0 if scenery and not button else 1,
                                     unit.row)
                    self.assertEqual(unit.entity.targetable, 0 if scenery else 1,
                                     unit.row)
                if card == "Tombstone":
                    self.assertEqual([unit.row for unit in bodies if unit.hero_form],
                                     ["TombstoneHero", "TombstoneHero_Monster_Passive"])
                    # A command on the tombstone goes to its monster and is paid.
                    hero = hero_body(bodies, card)
                    before = ready_to_cast(battle, hero, card)
                    self.assertTrue(battle.activate_ability(hero.id))
                    self.assertLess(battle.sides[0].elixir, before)

    def test_the_play_point_is_one_tile(self):
        self.assertEqual(PLAY_TILE, (9, 6))
        self.assertEqual(PLAY_X % 1000, 500)   # the tile centre
        self.assertEqual(PLAY_Y % 1000, 500)
        self.assertEqual(S.DEPLOYING, 4)


# ---------------------------------------------------------------------------
# 2. Ability charges and cooldowns, from the shipped rows
# ---------------------------------------------------------------------------

class HeroAbilityBreadthTest(unittest.TestCase):
    def test_the_ability_rows_are_pinned(self):
        parsed = {}
        for _, _, ability in HERO_ABILITIES:
            row = ability_row(ability)
            parsed[ability] = (row.get("CastTime", 0), row.get("TriggerDelay", 0),
                               row.get("Cooldown", 0), row.get("MaxCharges", 0))
        self.assertEqual(parsed, ABILITY_TIMERS)
        self.assertEqual(len(parsed), 18)
        self.assertEqual({name: timers[2] for name, timers in parsed.items()
                          if timers[2]},
                         {"MegaMinion_Teleport_Ability": 1000})
        self.assertEqual({timers[3] for timers in parsed.values()}, {1})

    def test_a_played_body_gets_the_rows_charges_and_timers(self):
        for card, body_row, ability in HERO_ABILITIES:
            with self.subTest(card=card):
                cast_ms, trigger_ms, cooldown_ms, max_charges = ABILITY_TIMERS[ability]
                _, _, battle, bodies = measure_play(card)
                hero = hero_body(bodies, card)
                self.assertEqual(hero.row, body_row)
                charges = 0 if body_row == "GoblinHero" else max_charges
                self.assertEqual(hero.ability_charges, charges)
                before = ready_to_cast(battle, hero, card)
                now = battle.time_ms

                if body_row in NO_DATA_DRIVEN_ABILITY:
                    # A hero goblin's command is redirected to its banner, refused and
                    # unpaid while a goblin stands; a hero Tombstone's goes to its
                    # passive monster and calls the Tomb Queen for 5 (battle.py,
                    # hero_abilities_more 1c, test_hero_abilities_more).
                    if body_row == "TombstoneHero":
                        self.assertTrue(battle.activate_ability(hero.id), body_row)
                        continue
                    self.assertFalse(battle.activate_ability(hero.id), body_row)
                    self.assertEqual(battle.sides[0].elixir, before, body_row)
                    self.assertEqual(hero.ability_charges, charges, body_row)
                    continue
                self.assertTrue(battle.activate_ability(hero.id), body_row)
                # Re-pinned: the row's ManaCost is paid (the legacy path cast
                # free; real game: every hero ability costs elixir, Supercell
                # final August balance changes 2026-08-04).
                from crsim import abilities
                from crsim.match_side import SCALE
                paid = abilities.ability_row(ability).mana_cost
                self.assertEqual(before - battle.sides[0].elixir, paid * SCALE, body_row)
                # Re-pinned: CastTime 0 means no cast (the legacy path set
                # CASTING until now, which the next unit visit left at once).
                if cast_ms:
                    self.assertEqual(hero.entity.state, S.CASTING, body_row)
                else:
                    self.assertNotEqual(hero.entity.state, S.CASTING, body_row)
                self.assertEqual(hero.ability_charges, max_charges - 1, body_row)
                self.assertEqual(hero.cast_until_ms, now + cast_ms, body_row)
                self.assertEqual(hero.ability_until_ms, now + cast_ms, body_row)
                self.assertEqual(hero.ability_trigger_until_ms, now + trigger_ms,
                                 body_row)
                self.assertEqual(hero.ability_cooldown_until_ms, now + cooldown_ms,
                                 body_row)
                # A second tap finds no charge, whatever the cooldown.
                self.assertFalse(battle.activate_ability(hero.id), body_row)

    def test_the_mega_minion_cooldown_refuses_a_refilled_charge(self):
        card, _, ability = next(entry for entry in HERO_ABILITIES
                                if entry[2] == "MegaMinion_Teleport_Ability")
        _, _, battle, bodies = measure_play(card)
        hero = hero_body(bodies, card)
        ready_to_cast(battle, hero, card)
        self.assertTrue(battle.activate_ability(hero.id))
        self.assertEqual(hero.ability_cooldown_until_ms, battle.time_ms + 1000)
        # Re-pinned: the charge is the ability system's slot, not the mirror.
        slot = battle.abilities.slots[(0, ability)]
        slot.charges = 1
        self.assertFalse(battle.activate_ability(hero.id))
        self.assertEqual(slot.charges, 1)
        battle.time_ms = hero.ability_cooldown_until_ms
        hero.entity.state = S.STANDING  # the 250 ms cast is over by then
        self.assertTrue(battle.activate_ability(hero.id))
        self.assertEqual(hero.ability_charges, 0)

    def test_scenery_and_plain_bodies_refuse_the_ability(self):
        _, _, battle, bodies = measure_play("Tombstone")
        for unit in bodies:
            if unit.row in SCENERY and unit.row != "TombstoneHero_Monster_Passive":
                self.assertFalse(unit.hero_form, unit.row)
                self.assertEqual(unit.ability_charges, 0, unit.row)
                self.assertFalse(battle.activate_ability(unit.id), unit.row)
        plain = Battle()
        plain._spawn(0, "Knight", PLAY_X, PLAY_Y)
        knight = [unit for unit in plain.units if unit.card == "Knight"][-1]
        self.assertFalse(knight.hero_form)
        self.assertFalse(plain.activate_ability(knight.id))


# ---------------------------------------------------------------------------
# 3. Heroes with no data-driven ability
# ---------------------------------------------------------------------------

class HeroAbilityDataTest(unittest.TestCase):
    def test_every_hero_body_but_two_names_its_ability(self):
        owners = ability_owner_rows()
        bodies = [HERO_BODY_OF[card] for card in HERO_CARDS]
        self.assertEqual([body for body in bodies if not owners.get(body)],
                         list(NO_DATA_DRIVEN_ABILITY))
        for card, body_row, ability in HERO_ABILITIES:
            if body_row in NO_DATA_DRIVEN_ABILITY:
                continue
            self.assertEqual(owners.get(body_row), ability, body_row)

    def test_the_two_abilities_live_on_another_body(self):
        owners = ability_owner_rows()
        for body_row, carrier in ABILITY_CARRIER.items():
            ability = next(ability for _, body, ability in HERO_ABILITIES
                           if body == body_row)
            self.assertNotIn(body_row, owners)
            self.assertEqual(owners.get(carrier), ability, carrier)
            self.assertNotEqual(carrier, body_row)

    def test_the_split_forms_publish_no_ability(self):
        owners = ability_owner_rows()
        for row, value in SILENT_FORMS.items():
            self.assertEqual(owners.get(row), value, row)
        # The engine still lets these inherit through HERO_FORMS, which the
        # rows do not state.
        for row in SILENT_FORMS:
            self.assertIn(row, HERO_FORMS)
            self.assertIn(HERO_FORMS[row], {body for _, body, _ in HERO_ABILITIES})


# ---------------------------------------------------------------------------
# 4. Unplayable hero rows
# ---------------------------------------------------------------------------

class UnplayableHeroRowsTest(unittest.TestCase):
    def test_no_hero_play_makes_the_pinned_rows(self):
        made = frozenset(row for _, entries in HERO_PLAYS for row, *_ in entries)
        self.assertEqual(frozenset(HERO_FORMS) - made,
                         frozenset(UNPLAYABLE_HERO_ROWS))
        self.assertEqual(UNPLAYABLE_HERO_ROWS,
                         tuple(sorted(UNPLAYABLE_HERO_ROWS)))
        # 24 -> 23: IceWizardHeroFloatingCube is made now (the hero Ice Wizard's
        # rider; the generator used to drop its SpawnCharacter).
        self.assertEqual(len(UNPLAYABLE_HERO_ROWS), 23)
        for row in UNPLAYABLE_HERO_ROWS:
            self.assertEqual(all_card_cost(row), 99, row)
            self.assertIn(row, HERO_FORMS)

    def test_every_row_no_hero_play_makes_is_really_unmade(self):
        made = set()
        for card in HERO_CARDS:
            _, _, _, bodies = measure_play(card)
            made.update(unit.row for unit in bodies)
        self.assertEqual(frozenset(HERO_FORMS) - made,
                         frozenset(UNPLAYABLE_HERO_ROWS))

    def test_every_hero_card_is_playable(self):
        # Re-pinned (R4-5): GoblinHero_Base (cost 99, a refused play) was the
        # old derivation's "card"; it is a sub-row (Goblin_Stab -> GoblinHero_Base
        # -> GoblinHero in HERO_BY_BASE), and the Goblins card plays GoblinHero.
        self.assertEqual(UNPLAYABLE_HERO_CARDS, ())
        self.assertEqual([card for card in HERO_CARDS
                          if all_card_cost(card) >= 99], [])
        self.assertNotIn("GoblinHero_Base", HERO_CARDS)
        self.assertNotIn("Barbarian", HERO_CARDS)
        accepted, entries, battle, bodies = measure_play("Goblins")
        self.assertTrue(accepted)
        self.assertEqual([unit.row for unit in bodies], ["GoblinHero"] * 4)


# ---------------------------------------------------------------------------
# 5. scripted_ladder: the Tombstone trio at ticks 190-200
# ---------------------------------------------------------------------------

def _snapshot(board):
    return {entity_id: value for entity_id, value in board.items()
            if entity_id in TRIO}


def _without_hp(board):
    return {entity_id: (value[0],) + value[2:]
            for entity_id, value in board.items()}


class ScriptedLadderTrioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        battle, frames, scenario, id_to_name = harness.replay_battle(
            "scripted_ladder", LEVEL)
        plays, abilities = plays_from_scenario(frames, scenario, id_to_name)
        cls.frames = frames
        cls.boards = {}
        cls.recorded = {}
        for tick in range(RECORDED_FIRST_DECAY + 1):
            for side, card, x, y in plays.get(tick, []):
                battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
                battle.play_card(side, card, x, y)
            for unit_id in abilities.get(tick, []):
                battle.activate_ability(unit_id)
            if tick:
                battle.step(continue_after_end=True)
            cls.boards[tick] = _snapshot({
                unit.id: (unit.row, unit.hp.hit_points if unit.hp else 0,
                          unit.side, unit.entity.state,
                          unit.entity.x, unit.entity.y)
                for unit in battle.units})
            cls.recorded[tick] = _snapshot({
                entity["id"]: (entity.get("row"), entity.get("hp"),
                               entity.get("side"), entity.get("state"),
                               entity.get("x"), entity.get("y"))
                for entity in frames[tick]["entities"]
                if entity.get("id") in TRIO})

    def test_ticks_190_and_191_have_no_tombstone_bodies(self):
        for tick in (190, 191):
            self.assertEqual(self.boards[tick], {}, tick)
            self.assertEqual(self.recorded[tick], {}, tick)

    def test_tick_192_matches_the_recording_exactly(self):
        self.assertEqual(self.recorded[192], RECORDED_TRIO_192)
        self.assertEqual(self.boards[192], RECORDED_TRIO_192)

    def test_ticks_193_to_200_match_the_recording(self):
        for tick in range(193, 201):
            with self.subTest(tick=tick):
                self.assertEqual(_without_hp(self.boards[tick]),
                                 _without_hp(self.recorded[tick]))
                self.assertEqual(tuple(self.recorded[tick][unit_id][1]
                                       for unit_id in TRIO),
                                 RECORDED_TRIO_HP_190_TO_200)
                self.assertEqual(tuple(self.boards[tick][unit_id][1]
                                       for unit_id in TRIO),
                                 ENGINE_TRIO_HP[tick])
                self.assertEqual(self.boards[tick][5000011][1], 2559997)

    def test_the_decay_and_the_post_deploy_state_match_the_recording(self):
        # CharacterEntity.java:5895-5900 @ CRFORGE_COMMIT, ported at crsim
        # commit e6c7650: no decay while the hit points' entity is DEPLOYING.
        engine_first = next(tick for tick in range(192, RECORDED_FIRST_DECAY + 1)
                            if self.boards[tick][5000012][1] < 529)
        recorded_first = next(tick for tick in range(192, RECORDED_FIRST_DECAY + 1)
                              if self.recorded[tick][5000012][1] < 529)
        self.assertEqual((engine_first, recorded_first),
                         (ENGINE_FIRST_DECAY, RECORDED_FIRST_DECAY))
        # Both hold 529 while the state is DEPLOYING and first decay on a
        # STANDING visit after the deploy ends; the gate is why they agree.
        # Was MOVING: 05ed723 (engine-battle, merged at 21b9fd3) resumes a
        # speed-0 row STANDING (crforge ResumeHelper.java:70-83), as recorded.
        self.assertEqual(self.boards[ENGINE_FIRST_DECAY][5000012][3], S.STANDING)
        self.assertEqual(self.recorded[RECORDED_FIRST_DECAY][5000012][3], S.STANDING)
        for tick in range(193, 211):
            self.assertEqual(self.recorded[tick][5000012][3], S.DEPLOYING)
            self.assertEqual(self.boards[tick][5000012][3], S.DEPLOYING)
            self.assertEqual(self.recorded[tick][5000012][1], 529)
            self.assertEqual(self.boards[tick][5000012][1], 529)
            self.assertEqual(self.recorded[tick][5000013][1], 529)
            self.assertEqual(self.boards[tick][5000013][1], 529)
        for tick in range(211, TRIPLE_HOLD_UNTIL + 1):
            self.assertEqual(self.recorded[tick][5000012][3], S.STANDING)
            self.assertEqual(self.recorded[tick][5000012][1], 529)
            self.assertEqual(self.boards[tick][5000012][1], 529)
            self.assertEqual(self.boards[tick][5000013][1], 529)
        self.assertEqual(self.recorded[211][5000012][3], S.STANDING)
        self.assertEqual([self.recorded[tick][5000012][1]
                          for tick in (211, 212, 213)], [529, 529, 528])
        # The engine stands at 211 and, since 05ed723, also at 212 and 213 as
        # the recording does (it used to start walking at 212); HP identical.
        self.assertEqual(self.boards[211][5000012][3], S.STANDING)
        self.assertEqual(self.boards[212][5000012][3], S.STANDING)
        self.assertEqual(self.boards[213][5000012][3], S.STANDING)
        self.assertEqual(self.boards[211][5000012][1], 529)
        self.assertEqual([self.boards[tick][5000012][1]
                          for tick in (211, 212, 213)], [529, 529, 528])


if __name__ == "__main__":
    unittest.main()
