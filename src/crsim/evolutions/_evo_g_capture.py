"""ActionCaptureCharacter for the evo-g evolutions: the evolved Goblin Cage's
arm and the evolved Giant Snowball's rolling ball.

Ported from crforge projectile/CaptureRun.java and action/CaptureCharacter.java
@ 1f4243c4aec474199ba83edc329b651686c350c6. One run lives on its owner (a
building or a rolling projectile, through a small host object) and, each 50 ms
step:

1. forgets the captures that died or left, each starting the cooldown;
2. while the host claims (always for a projectile; for a character only while
   its targeting is on): grants last step's claims, from the last, whose unit is
   not held by another captor and still passes the filter, then claims what the
   query finds within the capture radius around the owner, nearest first, up to
   the count and with the cooldown run out;
3. drags every capture past its drag delay: during the pause it only waits;
   then it moves toward the owner by an eased share of its distance at the
   capture less the hide distance; once the drag time has passed since the
   pause, or it stands within the hide distance, it is put on the owner's point
   and (the first time) hidden. A hit timer, stepped at the owner's hit speed
   while a capture has reached its drag delay, deals the damage per hit to each
   capture every hit frequency.

The target locks are reduced to one captor per unit (``unit.evo_g_captor``):
the only lock owners in this tree are these captures.
"""

from ..fixedmath import guarded_distance, normalize, sine1024
from . import _evo_g_common as common

CAPTURE_BUFF_MS = 99999
CAPTURE_BUFF = "evo_g_capture_incapacitate"


class CaptureColumns:
    def __init__(self, capture_radius, count, drag_time_ms, hide_distance,
                 hit_frequency_ms=1000000, damage_per_hit=0, drag_delay_ms=0,
                 pause_ms=0, pull_offset_x=0, pull_offset_y=0, cooldown_ms=0,
                 buildings=False, air=True, ground=True, buff_during_capture=True,
                 hide=True):
        self.capture_radius = capture_radius
        self.count = count
        self.drag_time_ms = drag_time_ms
        self.hide_distance = hide_distance
        self.hit_frequency_ms = hit_frequency_ms
        self.damage_per_hit = damage_per_hit
        self.drag_delay_ms = drag_delay_ms
        self.pause_ms = pause_ms
        self.pull_offset_x = pull_offset_x
        self.pull_offset_y = pull_offset_y
        self.cooldown_ms = cooldown_ms
        self.buildings = buildings
        self.air = air
        self.ground = ground
        self.buff_during_capture = buff_during_capture
        self.hide = hide


class CaptureRun:
    def __init__(self, columns, host):
        self.columns = columns
        self.host = host
        self.captured = []
        self.times = []
        self.lengths = []
        self.complete = []
        self.claimed = []
        self.first_captured = False
        self.hit_timer_ms = 0
        self.cooldown_ms = 0
        self.prior_stun = {}
        self.log = []

    # -- filter ---------------------------------------------------------------

    def _passes(self, unit):
        c = self.columns
        if not common.alive(unit) or unit.hp is None or unit.side == self.host.side:
            return False
        if unit.kind in ("king", "princess"):
            return False
        if unit.entity.building and not c.buildings:
            return False
        if unit.entity.air and not c.air:
            return False
        if not unit.entity.air and not c.ground:
            return False
        held = getattr(unit, "evo_g_captor", None)
        return held is None or held is self

    # -- the step -------------------------------------------------------------

    def update(self, battle):
        for k in range(len(self.captured) - 1, -1, -1):
            unit = self.captured[k]
            if not common.alive(unit):
                self.captured.pop(k)
                self.times.pop(k)
                self.cooldown_ms = self.columns.cooldown_ms
                if unit in self.complete:
                    self.complete.remove(unit)
                if getattr(unit, "evo_g_captor", None) is self:
                    unit.evo_g_captor = None
        if self.host.claims(battle):
            self._claims(battle)
        self._drags(battle)
        if self.cooldown_ms >= 1:
            self.cooldown_ms -= common.STEP_MS

    def _claims(self, battle):
        x, y = self.host.x, self.host.y
        cx = x + self.columns.pull_offset_x
        cy = y + self.columns.pull_offset_y
        for k in range(len(self.claimed) - 1, -1, -1):
            unit = self.claimed[k]
            if unit in self.captured:
                continue
            if self._passes(unit):
                self._capture(battle, unit, cx, cy)
        self.claimed = []
        if len(self.captured) < self.columns.count and self.cooldown_ms <= 0:
            found = [u for u in common.enemies_in_circle(
                battle, self.host.side, x, y, self.columns.capture_radius,
                buildings=self.columns.buildings, towers=False)
                if self._passes(u)]
            while found and len(self.captured) + len(self.claimed) < self.columns.count:
                pick = min(found, key=lambda u: ((x - u.entity.x) ** 2 + (y - u.entity.y) ** 2,
                                                 found.index(u)))
                found.remove(pick)
                if pick in self.captured:
                    continue
                self.claimed.append(pick)

    def _capture(self, battle, unit, x, y):
        self.captured.append(unit)
        self.times.append(0)
        self.lengths.append(guarded_distance(x - unit.entity.x, y - unit.entity.y))
        unit.evo_g_captor = self
        self.log.append((battle.time_ms, "capture", unit.id))
        if not self.first_captured:
            self.first_captured = True
            self.host.on_first_capture(battle, unit)
        self.host.on_captured(battle, unit)
        if self.columns.buff_during_capture:
            self.prior_stun[unit.id] = unit.stun_until_ms
            unit.stun_until_ms = max(unit.stun_until_ms, battle.time_ms + CAPTURE_BUFF_MS)

    def _drags(self, battle):
        if not self.captured:
            self.hit_timer_ms = 0
            return
        c = self.columns
        timer = self.hit_timer_ms
        if timer >= c.hit_frequency_ms:
            self.hit_timer_ms = 0
        reached = False
        for k, unit in enumerate(list(self.captured)):
            t = self.times[k]
            delayed = t >= c.drag_delay_ms
            if delayed and self._drag(battle, unit, t - c.drag_delay_ms, self.lengths[k]):
                if c.hide and not getattr(unit, "evo_g_hidden", False):
                    unit.evo_g_hidden = True
                    common.set_untargetable(unit, True)
                    unit.entity.flags |= getattr(unit.entity.flag_bits, "hidden", 0)
            self.times[k] = t + common.STEP_MS
            if timer >= c.hit_frequency_ms and c.damage_per_hit:
                self.log.append((battle.time_ms, "hit", unit.id))
                self.host.hit(battle, unit, c.damage_per_hit)
            reached = reached or delayed
        self.hit_timer_ms = (self.hit_timer_ms + self.host.hit_step(battle, common.STEP_MS)
                             if reached else 0)

    def _drag(self, battle, unit, t, length):
        if not common.alive(unit):
            return False
        c = self.columns
        x, y = self.host.x, self.host.y
        distance = guarded_distance(x - unit.entity.x, y - unit.entity.y)
        paused = t - c.pause_ms
        if paused < 0:
            return False
        if paused >= c.drag_time_ms or distance < c.hide_distance:
            unit.entity.x = x
            unit.entity.y = y
            if unit not in self.complete:
                self.complete.append(unit)
                self.log.append((battle.time_ms, "complete", unit.id))
            return True
        angle = paused * 100000 // c.drag_time_ms * 90 // 100000
        sine = sine1024(angle)
        step = (length - c.hide_distance) * sine * 50 // 1048 // c.drag_time_ms
        vec = [x - unit.entity.x, y - unit.entity.y]
        normalize(vec, step)
        unit.entity.x += vec[0]
        unit.entity.y += vec[1]
        return False

    # -- the end --------------------------------------------------------------

    def release_all(self, battle):
        """The owner left: every capture's buff ends and it shows again where it stands."""
        released = list(self.captured)
        for unit in released:
            self.release(battle, unit)
        self.captured = []
        self.times = []
        self.complete = []
        return released

    def release(self, battle, unit):
        if getattr(unit, "evo_g_captor", None) is self:
            unit.evo_g_captor = None
        if getattr(unit, "evo_g_hidden", False):
            unit.evo_g_hidden = False
            common.set_untargetable(unit, False)
            unit.entity.flags &= ~getattr(unit.entity.flag_bits, "hidden", 0)
        if unit.id in self.prior_stun:
            unit.stun_until_ms = self.prior_stun.pop(unit.id)
