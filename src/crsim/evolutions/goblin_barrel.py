"""Evolved Goblin Barrel: a decoy barrel thrown at the point mirrored across the arena width.

Real-game rule:
- The evolved play casts the ordinary barrel (3 Goblins, 1100 ms deploy) and, in the same
  tick, a decoy barrel from the same king tower at the cast's aim turned over across the
  arena width: x' = W - x, y unchanged (W = 36 cells x 500 = 18000).
- The decoy lands like the real barrel and drops 3 ``GoblinDummy``: 81 HP and 66 damage at
  level 11 (base 32 / 26, Common curve), speed 120.
- Cycles: 2 (two plain plays, then the third is evolved).

Shipped rows: src/crsim/data/tables/csv_logic__characters__goblinbarrelspell_ev1.toml
- ``[EXT.GoblinBarrelSpell_EV1]`` Base GoblinBarrelSpell, visuals only, so the real barrel
  behaves as GoblinBarrelSpell;
- ``[ACTION.GoblinBarrel_EV1_CreateDecoy]`` ClassType ActionMirroredExtraSpell, Projectile
  GoblinBarrelSpell_EV1_Decoy;
- ``[EXT.GoblinBarrelSpell_EV1_Decoy]`` Base GoblinBarrelSpell, SpawnCharacter GoblinDummy;
- ``[CHARACTER.GoblinDummy]`` Hitpoints 32, Damage 26, Speed 120, DeployTime 1000.

Implementation detail from crforge @ 1f4243c4 (port target only):
core/.../battle/action/MirroredExtraSpell.java and BattleWorld.castMirroredExtraSpell: the
extra projectile starts where the cast projectile stands, at its level and side, and aims at
``tileMap.width() * CELL_UNITS - aimX, aimY``; it is added right after the cast.

Real-game sources: RoyaleAPI "Goblin Barrel Evolution - June 2024 (Season 60)"
(royaleapi.com/blog/goblin-barrel-2024-june), RoyaleAPI card page goblin-barrel-ev1, Theria
Games (decoys ~81 HP at level 11), Sportskeeda (decoy thrown to the opposite lane).
"""

from ..battle import WIDTH, Projectile, _rarity
from ..card_data_all import PROJECTILES as ALL_PROJECTILES
from ..shared_tables import install_row, remove_installed
from ..tilemap import CELL_UNITS

CARD = "GoblinBarrel"
CYCLES = 2
EVOLVED_ROW = "GoblinBarrelSpell_EV1"
BASE_PROJECTILE = "GoblinBarrelSpell"
DECOY_PROJECTILE = "GoblinBarrelSpell_EV1_Decoy"
# The rows this module adds to the shared tables at run time: its battle's overlay
# (evolution.activate_rows, the development notes R4-9).
RUNTIME_ROWS = {"projectiles": (DECOY_PROJECTILE,)}
DUMMY_ROW = "GoblinDummy"
ARENA_WIDTH = WIDTH * CELL_UNITS  # 18000


def decoy_row():
    """The decoy projectile row: GoblinBarrelSpell with SpawnCharacter GoblinDummy.

    The generator does not emit EXT projectile rows yet (CONTENT_PLAN 1.1 step 1), so the
    row is resolved here from its shipped Base, exactly as the TOML EXT says.
    """
    row = dict(ALL_PROJECTILES[BASE_PROJECTILE])
    row["spawn_character"] = DUMMY_ROW
    return row


def install_rows():
    """Adds the decoy projectile row to the shipped projectile table when it is missing.

    Idempotent; once the generator emits GoblinBarrelSpell_EV1_Decoy this changes nothing.
    """
    if DECOY_PROJECTILE not in ALL_PROJECTILES:
        install_row(ALL_PROJECTILES, DECOY_PROJECTILE, decoy_row())


def remove_rows():
    """Takes out the row install_rows added (tests call it on teardown)."""
    remove_installed(ALL_PROJECTILES, {DECOY_PROJECTILE})


def mirrored_aim(x, y):
    """The decoy's aim: the cast's aim turned over across the arena width."""
    return ARENA_WIDTH - x, y


def on_cast(battle, source):
    """Throws the decoy for the evolved barrel ``source`` (the cast Projectile).

    Call it right after the cast projectile is added to ``battle.projectiles``, in the same
    tick. Returns the decoy Projectile.
    """
    install_rows()
    aim_x, aim_y = mirrored_aim(source.target_x, source.target_y)
    level = getattr(source, "spell_level", None)
    decoy = Projectile(battle.new_projectile_id(), source.owner, DECOY_PROJECTILE,
                       source.x, source.y, aim_x, aim_y,
                       level=level, rarity=_rarity(CARD))
    decoy.homing = False
    decoy.damage = source.damage
    decoy.spell_card = getattr(source, "spell_card", CARD)
    decoy.spell_level = level
    decoy.side = getattr(source, "side", source.owner.side if source.owner else 0)
    decoy.evolution_decoy = True
    battle.projectiles.append(decoy)
    return decoy


def register(registry):
    """Registers the evolved Goblin Barrel with the evolution registry (the decoy row is
    added at the cast, never here: every battle registers)."""
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, on_cast=on_cast)
