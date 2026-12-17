"""The live evolved spells of the 16.635.8 tables, one row per evolution.

Transcribed from the game's own ``spells_evolved`` table (16.635.8, content sha
062a11e0500c03cc041f123413b1ef1846b539a4), keeping the 45 rows whose ``NotInUse``
is false. The base card is the spell whose ``EvolvedSpells`` column names the row
(``spells_characters``, ``spells_buildings`` or ``spells_other`` of the same build).
Only two ``SPELL_EVOLVED`` rows ship under ``src/crsim/data/tables`` (Archer_EV1's
stats tag and Mirror_EV1), so the columns the match reads are carried here until
the generator emits them.

Columns: ``DarkElixirCost`` is the number of plain plays before an evolved one
(the "cycles"), ``ManaCost`` the evolved play's cost (equal to the base card's
on every live row), ``SummonCharacter``/``SummonNumber``/``SummonRadius``/
``SummonDeployDelay`` the bodies an evolved troop play places, and
``Projectile``/``AreaEffectObject`` what an evolved spell play casts. A missing
column is None.
"""

from collections import namedtuple

EvolvedSpell = namedtuple("EvolvedSpell", (
    "card", "spell", "dark_elixir_cost", "mana_cost", "summon_character",
    "summon_number", "summon_radius", "summon_deploy_delay", "projectile",
    "area_effect_object", "mirror"))

TABLE_VERSION = "16.635.8"
TABLE_SHA = "062a11e0500c03cc041f123413b1ef1846b539a4"

EVOLVED_SPELL_ROWS = (
    EvolvedSpell('Knight', 'Knight_EV1', dark_elixir_cost=2, mana_cost=3, summon_character='Knight_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Archer', 'Archer_EV1', dark_elixir_cost=2, mana_cost=3, summon_character='Archer_EV1', summon_number=2, summon_radius=None, summon_deploy_delay=100, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Giant', 'Giant_EV1', dark_elixir_cost=1, mana_cost=5, summon_character=None, summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Pekka', 'Pekka_EV1', dark_elixir_cost=1, mana_cost=7, summon_character='Pekka_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Witch', 'Witch_EV1', dark_elixir_cost=1, mana_cost=5, summon_character='Witch_EV1', summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Barbarians', 'Barbarians_EV1', dark_elixir_cost=1, mana_cost=5, summon_character='Barbarian_EV1', summon_number=5, summon_radius=700, summon_deploy_delay=100, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Skeletons', 'Skeletons_EV1', dark_elixir_cost=2, mana_cost=1, summon_character='Skeleton_EV1', summon_number=3, summon_radius=500, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Valkyrie', 'Valkyrie_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='Valkyrie_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('SkeletonArmy', 'SkeletonArmy_EV1', dark_elixir_cost=2, mana_cost=3, summon_character='SkeletonArmy_EV1_Soldier', summon_number=15, summon_radius=400, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Bomber', 'Bomber_EV1', dark_elixir_cost=2, mana_cost=2, summon_character='Bomber_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Musketeer', 'Musketeer_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='Musketeer_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('BabyDragon', 'BabyDragon_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='BabyDragon_EV1', summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Wizard', 'Wizard_EV1', dark_elixir_cost=1, mana_cost=5, summon_character='Wizard_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('MinionHorde', 'MinionHorde_EV1', dark_elixir_cost=1, mana_cost=5, summon_character='MinionHorde_EV1', summon_number=6, summon_radius=600, summon_deploy_delay=100, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('RoyalGiant', 'RoyalGiant_EV1', dark_elixir_cost=1, mana_cost=6, summon_character='RoyalGiant_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Princess', 'Princess_EV1', dark_elixir_cost=2, mana_cost=3, summon_character='Princess_EV1', summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('IceSpirits', 'IceSpirits_EV1', dark_elixir_cost=2, mana_cost=1, summon_character='IceSpirits_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('RageBarbarian', 'RageBarbarian_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='RageBarbarian_EV1', summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('BattleRam', 'BattleRam_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='BattleRam_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('InfernoDragon', 'InfernoDragon_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='InfernoDragon_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('BlowdartGoblin', 'BlowdartGoblin_EV1', dark_elixir_cost=2, mana_cost=3, summon_character='BlowdartGoblin_EV1', summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('AngryBarbarians', 'AngryBarbarians_EV1', dark_elixir_cost=1, mana_cost=6, summon_character=None, summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Hunter', 'Hunter_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='Hunter_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('AxeMan', 'AxeMan_EV1', dark_elixir_cost=1, mana_cost=5, summon_character='AxeMan_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('RoyalRecruits', 'RoyalRecruits_EV1', dark_elixir_cost=1, mana_cost=7, summon_character='Recruit_EV1', summon_number=6, summon_radius=500, summon_deploy_delay=100, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Bats', 'Bats_EV1', dark_elixir_cost=2, mana_cost=2, summon_character='Bat_EV1', summon_number=5, summon_radius=750, summon_deploy_delay=100, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Ghost', 'Ghost_EV1', dark_elixir_cost=2, mana_cost=3, summon_character='Ghost_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('MegaKnight', 'MegaKnight_EV1', dark_elixir_cost=1, mana_cost=7, summon_character='MegaKnight_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile='MegaKnight_EV1_appear', area_effect_object=None, mirror=False),
    EvolvedSpell('SkeletonBalloon', 'SkeletonBalloon_EV1', dark_elixir_cost=2, mana_cost=3, summon_character='SkeletonBalloon_EV1', summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Wallbreakers', 'Wallbreakers_EV1', dark_elixir_cost=2, mana_cost=2, summon_character='Wallbreaker_EV1', summon_number=2, summon_radius=750, summon_deploy_delay=100, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('RoyalHogs', 'RoyalHogs_EV1', dark_elixir_cost=2, mana_cost=5, summon_character='RoyalHog_EV1', summon_number=4, summon_radius=1, summon_deploy_delay=100, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('GoblinGiant', 'GoblinGiant_EV1', dark_elixir_cost=1, mana_cost=6, summon_character='GoblinGiant_EV1', summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('ElectroDragon', 'ElectroDragon_EV1', dark_elixir_cost=1, mana_cost=5, summon_character='electro_dragon_ev1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Firecracker', 'Firecracker_EV1', dark_elixir_cost=2, mana_cost=3, summon_character='Firecracker_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('ElectroGiant', 'ElectroGiant_EV1', dark_elixir_cost=1, mana_cost=7, summon_character='ElectroGiant_EV1', summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('GoblinBarrel', 'GoblinBarrel_EV1', dark_elixir_cost=2, mana_cost=3, summon_character=None, summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile='GoblinBarrelSpell_EV1', area_effect_object=None, mirror=False),
    EvolvedSpell('Mirror', 'Mirror_EV1', dark_elixir_cost=2, mana_cost=1, summon_character=None, summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=True),
    EvolvedSpell('Zap', 'Zap_EV1', dark_elixir_cost=2, mana_cost=2, summon_character=None, summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object='Zap_EV1', mirror=False),
    EvolvedSpell('Snowball', 'Snowball_EV1', dark_elixir_cost=2, mana_cost=2, summon_character=None, summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile='SnowballSpell_EV1', area_effect_object=None, mirror=False),
    EvolvedSpell('Cannon', 'Cannon_EV1', dark_elixir_cost=2, mana_cost=3, summon_character='Cannon_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Mortar', 'Mortar_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='Mortar_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('Tesla', 'Tesla_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='Tesla_EV1', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('FirespiritHut', 'FirespiritHut_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='Furnace_EV1', summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('GoblinCage', 'GoblinCage_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='GoblinCage_EV1_TEMPNAME', summon_number=1, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
    EvolvedSpell('GoblinDrill', 'GoblinDrill_EV1', dark_elixir_cost=2, mana_cost=4, summon_character='GoblinDrill_EV1_Dig', summon_number=None, summon_radius=None, summon_deploy_delay=None, projectile=None, area_effect_object=None, mirror=False),
)
