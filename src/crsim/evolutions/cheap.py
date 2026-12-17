"""The cheap evolutions of the development notes section 1.2: rows plus generic columns.

Each entry names its real-game effect, the 16.635.8 rows it reads and the level-11
numbers the tests pin (src/crsim/tests/test_evolution.py). Cycles are the
``DarkElixirCost`` of ``spells_evolved`` (evolutions/table.py).

| Evo         | Cycles | Effect (rows)                                                        |
|-------------|--------|----------------------------------------------------------------------|
| Knight      | 2 | 60% damage reduction while not attacking (Knight_EV1 BuffWhenNotAttacking Knight_Fortify_EV1, DamageReduction 60) |
| Barbarians  | 1 | each hit: +30% move and hit speed for 5 s (Barbarian_EV1 BuffAfterHits Barbarian_EVO_Rage 130/130, 5000 ms) |
| Bats        | 2 | HP 150% (122 at L11); each hit: heal 30/s base (38 per 500 ms at L11) for 1 s, overheal to 200% (BatsEV1_Heal) |
| Skeletons   | 2 | each hit: one more Skeleton_EV1 in front, group capped at 8 (SkeletonDuplication_EV1, GroupMaxSize 8) |
| Mortar      | 2 | each shell spawns a Goblin at impact, deploy 500 ms (MortarProjectile_EV1 SpawnCharacter) |
| Bomber      | 2 | the bomb bounces twice, 3000 further each time, full damage each (BombSkeletonProjectile_EV1 SpawnChain 2) |
| Archers     | 2 | range and sight 120% (6000); a target beyond 4500 takes a power shot, 125% damage (Archer_EV1_ArrowDoubleDamage) |
| Royal Giant | 1 | each shot: a push of 1000 and 32 base damage (81 at L11) on enemy ground troops within 3000 (EvoRoyalGiantPush_EV1) |
| Mirror      | 2 | repeats the last card in its evolved form, one level up (evolution.EvolutionRuntime._mirror_play) |
"""

from ..evolution import Evolution, register
from .behaviours import (AttackActionArea, AttackSequenceByRange, BuffAfterHits,
                         ImpactSpawns, NotAttackingBuff)


@register
class EvoKnight(NotAttackingBuff):
    card = "Knight"


@register
class EvoBarbarians(BuffAfterHits):
    card = "Barbarians"


@register
class EvoBats(BuffAfterHits):
    card = "Bats"


@register
class EvoSkeletons(BuffAfterHits):
    card = "Skeletons"


@register
class EvoMortar(ImpactSpawns):
    card = "Mortar"


@register
class EvoBomber(ImpactSpawns):
    card = "Bomber"


@register
class EvoArchers(AttackSequenceByRange):
    card = "Archer"
    variable = "Archer_EV1_power_shot_min_range"


@register
class EvoRoyalGiant(AttackActionArea):
    card = "RoyalGiant"


@register
class EvoMirror(Evolution):
    """The evolved Mirror has no body of its own; the runtime's Mirror path plays it."""
    card = "Mirror"
