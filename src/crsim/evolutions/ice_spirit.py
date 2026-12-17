"""Evolved Ice Spirit: a wider first freeze, then a crystal that follows the
frozen target and freezes again 3 s later.

Real-game rule (16.635.8 rows, src/crsim/data/tables/
csv_logic__characters__icespirits_ev1.toml; spells_evolved.json IceSpirits_EV1):

* Cycles: DarkElixirCost 2 (every 3rd play is evolved). Cost 1, as the base.
* Body: the base IceSpirits row (84 HP base, kamikaze, range 2500); only its
  projectile changes, to IceSpiritsProjectile_EV1.
* First hit (IceSpiritsProjectile_EV1): radius 2000 (base 1500), damage 43 base
  (110 at level 11), Freeze 1100 ms (base 1200 ms). The engine's impact already
  deals this once the projectile row is swapped (on_deploy).
* The projectile's SpawnAreaEffectObject IceSpiritsAOE_EV1: FollowBehaviour
  FollowTarget, StayAfterParentDies, LifeDuration 3000, HitSpeedOffset 3000,
  radius 2000, damage 43 base, Freeze 1100 ms, filter aeo_enemy_affects_hidden.
  It has a filter and no HitsAir/HitsGround, so it is crforge's filter form,
  which hits once, on the update whose start is its HitSpeedOffset
  (AreaEffectEntity.filterHitDue @ 1f4243c4aec474199ba83edc329b651686c350c6):
  the second freeze lands 3000 ms into the crystal's life, on its last update.
  The area is admitted at the impact tick's cleanup, so its first update is the
  next tick; the second freeze is therefore 3050 ms after the impact tick.
* While the followed unit lives the crystal stands on it; once it is gone the
  crystal stays on its last point (StayAfterParentDies).

Community description: "the Evolved Ice Spirit's freeze ... freezes again
after a short delay" (Clash Royale wiki, Ice Spirit page, evolution section,
via search snippet; medium confidence on wording, the numbers above are the
game's own rows).
"""

from . import _evo_g_common as common

CARD = "IceSpirits"
EVOLVED_ROW = "IceSpirits_EV1"
CYCLES = 2
TICK_PHASE = "after_projectiles"  # evolution-core: its crystals step after the projectiles
PROJECTILE = "IceSpiritsProjectile_EV1"
AREA = "IceSpiritsAOE_EV1"

RADIUS = 2000
FREEZE_MS = 1100
DAMAGE_BASE = 43
LIFE_MS = 3000
HIT_OFFSET_MS = 3000
FREEZE_BUFF = "Freeze"


def on_deploy(battle, unit):
    """The evolved body shoots the evolved projectile; nothing else changes."""
    unit.projectile = PROJECTILE
    unit.evo_row = EVOLVED_ROW


class Crystal:
    """IceSpiritsAOE_EV1: follows its target, freezes once at 3000 ms."""

    def __init__(self, battle, side, level, x, y, follow, attacker):
        self.side = side
        self.level = level
        self.x = x
        self.y = y
        self.follow = follow
        self.attacker = attacker
        self.born_ms = battle.time_ms
        self.age_ms = 0
        self.done = False
        self.hits = []
        self.damage = common.level_stat(DAMAGE_BASE, level, "IceSpirits")

    def tick(self, battle):
        # Admitted at the creating tick's cleanup: the first update is the next tick.
        if battle.time_ms <= self.born_ms:
            return
        if self.follow is not None:
            if common.alive(self.follow):
                self.x = self.follow.entity.x
                self.y = self.follow.entity.y
            else:
                # StayAfterParentDies: it keeps its last point.
                self.follow = None
        start = self.age_ms
        self.age_ms += common.STEP_MS
        if start // common.STEP_MS == HIT_OFFSET_MS // common.STEP_MS:
            self._hit(battle)
        if self.age_ms > LIFE_MS:
            self.done = True

    def _hit(self, battle):
        victims = common.enemies_in_circle(battle, self.side, self.x, self.y, RADIUS)
        self.hits.append((battle.time_ms, [u.id for u in victims]))
        for unit in victims:
            common.freeze(battle, unit, FREEZE_BUFF, FREEZE_MS)
            common.hit(battle, self.attacker, unit, self.damage, pass_hidden=True)


def on_impact(battle, projectile, target_unit):
    """Called from Battle._impact for an IceSpiritsProjectile_EV1 impact."""
    owner = projectile.owner
    side = owner.side if owner is not None else 0
    level = owner.level if owner is not None else 11
    crystal = Crystal(battle, side, level, projectile.x, projectile.y,
                      target_unit if common.alive(target_unit) else None, owner)
    common.effects(battle, CARD).append(crystal)
    return crystal


def on_tick(battle):
    """Steps this module's crystals; run once per tick after the projectiles."""
    common.tick_effects(battle, CARD)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES,
                      on_deploy=on_deploy, on_impact=on_impact, on_tick=on_tick)
