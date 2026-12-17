"""Evolved Goblin Cage: an arm grabs the nearest enemy ground troop, holds it
inside the cage and hits it every second; the cage's death frees it and lets
out an (evolved) Goblin Brawler.

Real-game rule (16.635.8 rows, src/crsim/data/tables/
csv_logic__characters__goblin_cage_ev1.toml; spells_evolved.json
GoblinCage_EV1):

* Cycles: DarkElixirCost 2. Cost 4, as the base. Summons
  GoblinCage_EV1_TEMPNAME, the base GoblinCage building (305 HP base, 780 at
  level 11, LifeTime 20000) whose death spawn is GoblinCage_EV1_GoblinBrawler,
  the base GoblinBrawler with new art (same 438 HP / 132 damage base).
* GoblinCage_EV1_CaptureUnit (ActionCaptureCharacter): CaptureRadius 3000,
  NumberOfUnitsToCapture 1, TargetFilter GroundCharacterTargetsNoBuildings,
  DragDelay 100, TimePausedWhenGrabbing 500, CaptureDragTime 300,
  HideDistance 200, PullCenterOffsetY -1000, CaptureCooldown 300,
  HitFrequency 1000, DamagePerHit 143 (366 at level 11), BuffDuringCapture
  GoblinCage_EV1_incapacitate_target (-100 speed / hit speed / spawn speed),
  HideAction GoblinCage_EV1_hide_captured_unit.
* The run is crforge CaptureRun (see _evo_g_capture.py); on a character it
  claims only while the cage's targeting is on (not deploying, not stunned),
  and its hit timer runs at the cage's hit speed.

Community description: "the Evolved Goblin Cage pulls in an enemy ground troop
and damages it while it is trapped; when the cage is destroyed the troop is
released along with the Goblin Brawler" (Clash Royale wiki, Goblin Cage
evolution section, via search snippet; medium confidence on wording, numbers
are the rows').
"""

from . import _evo_g_capture as capture
from . import _evo_g_common as common
from .. import state as S

CARD = "GoblinCage"
EVOLVED_ROW = "GoblinCage_EV1_TEMPNAME"
BRAWLER_ROW = "GoblinCage_EV1_GoblinBrawler"
CYCLES = 2
TICK_PHASE = "after_projectiles"  # evolution-core: its pass runs after the projectiles

CAPTURE_RADIUS = 3000
COUNT = 1
DRAG_DELAY_MS = 100
PAUSE_MS = 500
DRAG_TIME_MS = 300
HIDE_DISTANCE = 200
PULL_OFFSET_Y = -1000
COOLDOWN_MS = 300
HIT_FREQUENCY_MS = 1000
DAMAGE_PER_HIT_BASE = 143


class CageHost:
    def __init__(self, cage):
        self.cage = cage
        self.side = cage.side

    @property
    def x(self):
        return self.cage.entity.x

    @property
    def y(self):
        return self.cage.entity.y

    def claims(self, battle):
        cage = self.cage
        if cage.entity.state in (S.DEPLOYING, S.WAITING_TO_DEPLOY):
            return False
        return cage.stun_until_ms <= battle.time_ms

    def on_first_capture(self, battle, unit):
        pass

    def on_captured(self, battle, unit):
        pass

    def hit(self, battle, unit, damage):
        common.hit(battle, self.cage, unit, damage, pass_hidden=True)

    def hit_step(self, battle, step_ms):
        return self.cage._scale_attack_time(step_ms)


def columns(level):
    return capture.CaptureColumns(
        capture_radius=CAPTURE_RADIUS, count=COUNT, drag_time_ms=DRAG_TIME_MS,
        hide_distance=HIDE_DISTANCE, hit_frequency_ms=HIT_FREQUENCY_MS,
        damage_per_hit=common.level_stat(DAMAGE_PER_HIT_BASE, level, "GoblinCage"),
        drag_delay_ms=DRAG_DELAY_MS, pause_ms=PAUSE_MS, pull_offset_y=PULL_OFFSET_Y,
        cooldown_ms=COOLDOWN_MS, buildings=False, air=False, ground=True)


def on_deploy(battle, cage):
    cage.evo_row = EVOLVED_ROW
    run = capture.CaptureRun(columns(cage.level), CageHost(cage))
    cage.evo_goblin_cage = run
    return run


def on_death(battle, cage):
    """The cage left: its capture's buff and hide end with it. The base death
    spawn (GoblinBrawler; the evolved row is the same numbers) is the engine's."""
    run = getattr(cage, "evo_goblin_cage", None)
    if run is not None:
        run.release_all(battle)
    # Falsy: the engine's own death columns (the GoblinBrawler spawn) still run.
    return False


def on_tick(battle):
    for unit in common.units_having(battle.units, "evo_goblin_cage"):
        if common.alive(unit):
            unit.evo_goblin_cage.update(battle)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES,
                      on_deploy=on_deploy, on_tick=on_tick, on_death=on_death)
