"""Evolved Giant Snowball: the ball lands, then rolls 4 tiles forward, hitting
and slowing what it rolls over once each and carrying the troops it catches,
which it drops (still slowed) where it stops.

Real-game rule (16.635.8 rows, src/crsim/data/tables/
csv_logic__characters__snowball_ev1.toml; spells_evolved.json Snowball_EV1):

* Cycles: DarkElixirCost 2. Cost 2, as the base.
* SnowballSpell_EV1 (the thrown ball): Base SnowballSpell with Damage 0,
  Pushback 0, no TargetBuff; on landing it spawns SnowballSpell_EV1_Rolling
  (SpawnProjectile, SpawnChain 1). So the landing itself deals nothing.
* SnowballSpell_EV1_Rolling's OnStartingAction is an ActionGroup of
  SnowballSpell_EV1_capture_unit and SnowballSpell_EV1_rolling_projectile:
  - ActionRollingProjectile: Speed 300 a step, DistanceY 4000 forward for the
    caster's side, DistanceX 0, Radius 2500, filter
    characters_no_deflecting_including_invisible, BuffOnHit
    snowball_spell_ev1_hit for 3000 ms, once per object. The buff is
    DamagePerSecond 70 with HitFrequency -1 (crforge BuffInstance.countHit: one
    hit of a full second's damage on its first visit), 179 at level 11,
    CrownTowerDamagePerHit 18 (46 at level 11), and -35% speed / hit speed /
    spawn speed. crforge RollingRun @ 1f4243c4aec474199ba83edc329b651686c350c6:
    each step buffs what it finds, then moves its speed toward the end; the
    step that reaches it puts it there, buffs again and releases it.
  - ActionCaptureCharacter: CaptureRadius 2500, NumberOfUnitsToCapture 1000,
    filter characters_no_buildings_no_deflecting_including_invisible,
    CaptureDragTime 300, HideDistance 100, no drag delay or pause, no damage,
    BuffDuringCapture snowball_spell_ev1_incapacitate_target (-100), HideAction,
    ActionOnCapturedObject: on the ball's end, snowball_spell_ev1_after_release
    (-35% for 3000 ms).

Community description: "the Evolved Giant Snowball rolls forward, picking up
enemy troops and carrying them" (Clash Royale wiki, Giant Snowball evolution
section, via search snippet; medium confidence on wording, numbers are the
rows').
"""

from . import _evo_g_capture as capture
from . import _evo_g_common as common
from ..battle import CELL_UNITS, HEIGHT, WIDTH

CARD = "Snowball"
EVOLVED_ROW = "Snowball_EV1"
THROWN_PROJECTILE = "SnowballSpell_EV1"
ROLLING_PROJECTILE = "SnowballSpell_EV1_Rolling"
CYCLES = 2
TICK_PHASE = "after_projectiles"  # evolution-core: its roll steps after the projectiles

SPEED = 300
DISTANCE_Y = 4000
DISTANCE_X = 0
RADIUS = 2500
WALK_BACK = 100
BUFF_MS = 3000
SLOW_PERCENT = 35
DAMAGE_BASE = 70
TOWER_DAMAGE_BASE = 18
HIT_BUFF = "snowball_spell_ev1_hit"
RELEASE_BUFF = "snowball_spell_ev1_after_release"
CAPTURE_RADIUS = 2500
CAPTURE_DRAG_MS = 300
CAPTURE_HIDE_DISTANCE = 100


def _blocked(x, y):
    """Off the map. (crforge also refuses a lone not-placeable cell in its 2x2
    block; no such cell is on the standard arena's playable rows.)"""
    return not (0 <= x < WIDTH * CELL_UNITS and 0 <= y < HEIGHT * CELL_UNITS)


class RollHost:
    """The rolling ball as a capture's owner: it always claims."""

    def __init__(self, roll):
        self.roll = roll
        self.side = roll.side

    @property
    def x(self):
        return self.roll.x

    @property
    def y(self):
        return self.roll.y

    def claims(self, battle):
        return True

    def on_first_capture(self, battle, unit):
        pass

    def on_captured(self, battle, unit):
        pass

    def hit(self, battle, unit, damage):
        pass

    def hit_step(self, battle, step_ms):
        return step_ms


class Roll:
    def __init__(self, battle, side, x, y, level):
        self.side = side
        self.level = level
        self.x = x
        self.y = y
        self.born_ms = battle.time_ms
        self.done = False
        self.hit_ids = []
        self.damage = common.level_stat(DAMAGE_BASE, level, "Snowball")
        self.tower_damage = common.level_stat(TOWER_DAMAGE_BASE, level, "Snowball")
        self.destination_x, self.destination_y = self._destination(DISTANCE_X, DISTANCE_Y)
        self.capture = capture.CaptureRun(capture.CaptureColumns(
            capture_radius=CAPTURE_RADIUS, count=1000, drag_time_ms=CAPTURE_DRAG_MS,
            hide_distance=CAPTURE_HIDE_DISTANCE, buildings=False), RollHost(self))
        self.released = []
        self.end_ms = None

    def _destination(self, dx, dy):
        half = WIDTH // 2
        tx = (-dx if self.x // CELL_UNITS >= half else dx) + self.x
        ty = (-dy if self.side & 1 else dy) + self.y
        length = common.distance(tx, ty, self.x, self.y)
        if length == 0:
            return self.x, self.y
        sx = (tx - self.x) * WALK_BACK // length
        sy = (ty - self.y) * WALK_BACK // length
        walked = 0
        while True:
            if not _blocked(tx, ty):
                return tx, ty
            walked += WALK_BACK
            tx -= sx
            ty -= sy
            if walked > length:
                return self.x, self.y

    def _hit_pass(self, battle):
        for unit in common.enemies_in_circle(battle, self.side, self.x, self.y, RADIUS):
            if unit.id in self.hit_ids:
                continue
            self.hit_ids.append(unit.id)
            common.slow(battle, unit, HIT_BUFF, BUFF_MS, SLOW_PERCENT)
            common.hit(battle, None, unit, self.damage, tower_damage=self.tower_damage,
                       pass_hidden=True)

    def tick(self, battle):
        if battle.time_ms <= self.born_ms:
            return
        # The ActionGroup's order: the capture's step, then the roll's.
        self.capture.update(battle)
        self._hit_pass(battle)
        dx = self.destination_x - self.x
        dy = self.destination_y - self.y
        distance = common.distance(self.destination_x, self.destination_y, self.x, self.y)
        if SPEED < distance:
            self.x += SPEED * dx // distance if dx >= 0 else -(SPEED * -dx // distance)
            self.y += SPEED * dy // distance if dy >= 0 else -(SPEED * -dy // distance)
            return
        self.x, self.y = self.destination_x, self.destination_y
        self._hit_pass(battle)
        self.end_ms = battle.time_ms
        self.released = self.capture.release_all(battle)
        for unit in self.released:
            if common.alive(unit):
                common.slow(battle, unit, RELEASE_BUFF, BUFF_MS, SLOW_PERCENT)
        self.done = True


def on_impact(battle, side, x, y, level):
    """The thrown SnowballSpell_EV1 landed: the rolling ball starts there."""
    roll = Roll(battle, side, x, y, level)
    common.effects(battle, CARD).append(roll)
    return roll


def on_tick(battle):
    common.tick_effects(battle, CARD)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES,
                      on_impact=on_impact, on_tick=on_tick)
