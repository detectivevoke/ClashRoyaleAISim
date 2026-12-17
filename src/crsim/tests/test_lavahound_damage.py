"""Measured LavaHound damage timeline on ``real_ladder`` (level 16).

The recording's first damage to the LavaHound is the side-1 princess tower's
173 at tick 678 (``test_replay`` pins the HP window through 673, i.e. before
it).  The port takes a different first hit: the side-1 Tesla, 351 at tick 672.

Why the Tesla fires so early
----------------------------
The Tesla is a building at (7000, 21000).  The LavaHound walks into its
6750-unit reach (5500 range + 500 own radius + 750 hound radius) at tick 666,
and the port acquires it and zaps at 672.  In the recording the Tesla is
already holding the side-0 ``DartBarrell`` from tick 634 and only re-targets
the Hound after that barrel dies at tick 684, which puts its next zap at 705
on the same 22-tick cadence.  The recording's zap ticks are 705, 727, 749 and
771; ours are 672, 694, 716, 738, 760, 782 and 804.

The DartBarre's route is the upstream cause, and it differs for two reasons:

1. ``WorldEntity.registerCandidates`` (crforge @
   1f4243c4aec474199ba83edc329b651686c350c6) says the opposing king "fills the
   side's tower slot: it seeds the selection and is no candidate".  The port
   registers the king in ``registered_towers`` too, so
   ``DefaultTargetSelection``'s x-position ranking sends the DartBarre at the
   king (x 9000) instead of the lane's princess (x 3500).
2. The DartBarre stops at tick 581 to shoot the three side-1 Skeletons and
   resumes at 618; the recording resumes at 596.  ``ReferenceValidator``'s
   pending-damage rule (``WorldEntity.addPendingDamage`` /
   ``EntityStateVisit`` section 6) is what makes the recording drop a doomed
   skeleton: ``ReferenceValidator.java:232-273`` refuses a projectile attacker
   a target whose pending damage is lethal and lands within
   ``pendingDamageIgnoreIfDurationLess`` (600 ms).  crforge stores the shot's
   flight time rounded up to 50 ms (``WorldEntity.java:1484-1492``); the port
   stores a flat 1000 ms sentinel in ``battle.py`` (``launch_projectile``), so
   ``targeting._pending_damage_rule`` always sees ``duration > 600`` and never
   fires.  The tower then wastes its tick-589 shot on the Skeleton the
   DartBarre is already killing and the DartBarre keeps shooting 22 ticks too
   long.

The one-line fix (``pending_damage_duration_ms = min(max(existing, flight_ms
rounded up to 50), 1000)``) is in ``battle.py``, outside this task's file
ownership.  This test pins the measured timeline so that fix, when it lands,
is forced to update these numbers instead of silently changing the replay.

Re-pinned 2026-11-30 (red-timing): the flight-time fix above has landed, and
52aaee9 wired ``BattleValidatorQueries`` so the pending-damage rule
(``ReferenceValidator.pendingDamageRule``) is live for the first time.  The
Hound itself is a projectile attacker: at tick 701 its reference, the side-1
Tesla, has 146 HP with 286 lethal damage pending inside 600 ms, so the rule
refuses it and the Hound turns to the princess tower.  That is the crforge
rule on the port's state; the state was already wrong (our Tesla has 146 HP
where the recording's has 432, an upstream divergence from the DartBarrell's
route), so the first position divergence moves 748 -> 701 and the state one
790 -> 714.  Bisected with HEAD's test files on exported copies of each
commit: 08b359a measures {673, 748, 790}, 52aaee9 {673, 701, 714}; removing
only the ``validator_queries=BattleValidatorQueries(battle)`` argument on HEAD
restores {673, 748, 790}.  The Tesla now zaps twice before it dies at 708
and the Hound lives to 1207 (pups at 1209, 247 ticks after the recording);
with the deploy mask wired (2026-12-01) the tick-1034 Miner is accepted and
the Hound lives to 1220 (pups at 1222, 260 ticks late).

A further engine bug sat on the same rule (proposal P1, see
``KeepTargetWithPendingDamageTest``): ``TargetingConfig`` left
``keep_target_with_pending_damage`` False where crforge's loader makes it true
for every row.  Fixed 2026-12-01 (real-mech): the DartBarrell matches the
recording through tick 626 (was 593) and the Hound's position through 702.
"""

import gzip
import json
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from crsim.battle import Battle  # noqa: E402
from crsim.combat import DamageApplication  # noqa: E402
from crsim.replay_commands import plays_from_scenario  # noqa: E402
from crsim.scenario_levels import card_levels, hero_cards  # noqa: E402

REPLAY_DIR = os.path.join(_HERE, "data", "replays")
GAMEDATA_PATH = os.path.join(_SRC, "crsim", "data", "legacy", "gamedata.json")
REPLAY_ID_BASE = 4999999
HOUND = 5000006
# The recording's first damage and its first gone tick, read from the frames.
RECORDED_FIRST_DROP = 678
RECORDED_FIRST_PUP = 962

# Measured 2026-11-30: every hit that reaches the Hound, (tick, shooter, amount,
# HP after).  Re-pinned 2026-12-01 (building-mech, Tesla hiding): the side-1
# Tesla is hidden until the DartBarrell comes into its range and so is no
# early target; it now zaps the Hound at 705, 727, 749 and 771, the recording's
# own zap ticks, and the first hit is the princess tower's 173 at 679 (the
# recording's at 678).  Was: the Tesla's early zap at 672 first.
# Re-pinned 2026-12-01 (projectile-mech, on top of the Tesla hiding): the
# Princess fires her CustomFirstProjectile PrincessProjectile (245 at level
# 16), not the damage-less deco arrow (was 0 at 746/806/864/924/984). The
# recording shows those 245 hits at 748/808/866/926; the Hound's HP now follows
# the recording's (3909 after 748, 2095 after 808).
MEASURED_DAMAGE = [
    (679, "PrincessTower", 173, 5548),
    (694, "PrincessTower", 173, 5375),
    (705, "Tesla", 351, 5024),
    (709, "PrincessTower", 173, 4851),
    (725, "PrincessTower", 173, 4678),
    (727, "Tesla", 351, 4327),
    (741, "PrincessTower", 173, 4154),
    (746, "Princess", 245, 3909),
    (749, "Tesla", 351, 3558),
    (757, "PrincessTower", 173, 3385),
    (765, "IceSpirits", 175, 3210),
    (771, "Tesla", 351, 2859),
    (773, "PrincessTower", 173, 2686),
    (789, "PrincessTower", 173, 2513),
    (804, "PrincessTower", 173, 2340),
    (806, "Princess", 245, 2095),
    (819, "PrincessTower", 173, 1922),
    (835, "PrincessTower", 173, 1749),
    (851, "PrincessTower", 173, 1576),
    (864, "Princess", 245, 1331),
    (867, "PrincessTower", 173, 1158),
    (883, "PrincessTower", 173, 985),
    (899, "PrincessTower", 173, 812),
    (906, "Tesla", 351, 461),
    (915, "PrincessTower", 173, 288),
    (924, "Princess", 245, 43),
    (928, "Tesla", 351, 0),
]

# The Hound's own HP on the divergent ticks around the first hit.  The
# recording is flat at 5721 until its 678 shot.
MEASURED_HP = {
    672: 5721, 673: 5721, 677: 5721, 678: 5721, 679: 5721, 680: 5548,
    693: 5548, 694: 5548, 695: 5375, 709: 5024, 710: 4851,
}


def _load_frames(name):
    with gzip.open(os.path.join(REPLAY_DIR, name + ".jsonl.gz"), "rt", encoding="utf-8") as s:
        return [json.loads(line) for line in s]


def _replay_battle(name, level):
    frames = _load_frames(name)
    with open(os.path.join(REPLAY_DIR, name + "_scenario.json"), encoding="utf-8") as s:
        scenario = json.load(s)
    with open(GAMEDATA_PATH, encoding="utf-8") as s:
        gamedata = json.load(s)
    id_to_name = {c["id"]: c["name"] for c in gamedata["items"]["spells"] if "id" in c}
    decks = tuple(tuple(id_to_name[e["d"]] for e in scenario["battle"]["deck%d" % side]["sp"])
                  for side in (0, 1))
    battle = Battle(decks=decks, levels=(level, level), king_levels=(level, level),
                    id_base=REPLAY_ID_BASE,
                    card_levels=card_levels(scenario, id_to_name, gamedata),
                    heroes=hero_cards(frames))
    for side in range(2):
        first = frames[0]["sides"][side]
        battle.sides[side].hand.slots = list(first["hand"])
        battle.sides[side].hand.queue = list(first["queue"])
    return battle, frames, scenario, id_to_name


def _run(limit):
    """Replay ``real_ladder`` and collect the Hound's damage timeline."""
    battle, frames, scenario, id_to_name = _replay_battle("real_ladder", 16)
    plays, abilities = plays_from_scenario(frames, scenario, id_to_name)

    events = []
    original = DamageApplication.damage

    def damage(hit_points, amount, dedupe_id, direction_x, direction_y, queries):
        result = original(hit_points, amount, dedupe_id, direction_x, direction_y, queries)
        target = getattr(queries, "target_unit", None)
        if target is not None and target.id == HOUND:
            attacker = getattr(queries, "attacker", None)
            # battle.tick is the tick the step is applying, the same index the
            # frame comparison uses after the step.
            events.append((battle.tick, getattr(attacker, "card", "?"), amount,
                           hit_points.hit_points))
        return result

    DamageApplication.damage = staticmethod(damage)
    hp = {}
    first_pup = None
    try:
        for tick in range(limit):
            for side, card, x, y in plays.get(tick, []):
                battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
                battle.play_card(side, card, x, y)
            for unit_id in abilities.get(tick, []):
                battle.activate_ability(unit_id)
            if tick:
                battle.step(continue_after_end=True)
            ours = [u for u in battle.units if u.id == HOUND]
            if ours:
                hp[tick] = ours[0].hp.hit_points if ours[0].hp else 0
            if first_pup is None and any(u.card == "LavaPups" for u in battle.units):
                first_pup = tick
            record = [e for e in frames[tick]["entities"] if e["id"] == HOUND]
            if not ours and record and hp:
                # The Hound's own unit is gone while the recording still has it.
                hp[tick] = 0
    finally:
        DamageApplication.damage = original
    return events, hp, first_pup, frames


class LavaHoundDamageTimelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # One replay serves both tests; the Hound dies at 948, the pups follow.
        cls.events, cls.hp, cls.first_pup, cls.frames = _run(1000)

    def test_first_damage_is_the_princess_tower_shot(self):
        self.assertEqual(self.events, MEASURED_DAMAGE)
        first_tick, first_shooter, first_amount, _ = self.events[0]
        # Re-pinned (was (672, "Tesla", 351)): see MEASURED_DAMAGE.
        self.assertEqual((first_tick, first_shooter, first_amount), (679, "PrincessTower", 173))
        # The recording takes nothing until its princess-tower shot at 678.
        for tick in range(672, RECORDED_FIRST_DROP):
            self.assertEqual(next(e["hp"] for e in self.frames[tick]["entities"]
                                  if e["id"] == HOUND), 5721, "recorded tick %d" % tick)
        self.assertEqual(next(e["hp"] for e in self.frames[RECORDED_FIRST_DROP]["entities"]
                              if e["id"] == HOUND), 5548)

        # Tick by tick HP, ours.
        for tick, measured in MEASURED_HP.items():
            self.assertEqual(self.hp[tick], measured, "HP tick %d" % tick)
        self.assertEqual(self.hp[673], 5721)

        # Two early zaps, then our Tesla dies at 708 (the Hound dropped it at
        # 701 under the pending-damage rule with two lethal shots already in
        # flight); the recording's Tesla zaps at 705, 727, 749 and 771.
        # Re-pinned (was [672, 694], the Tesla dying at 708): with the Tesla
        # hidden until the DartBarrell reaches it, our zaps are the recording's.
        ours_zaps = [tick for tick, shooter, _, _ in self.events if shooter == "Tesla"]
        # projectile-mech: the Hound now lives to 928 under the Princess's real
        # arrows, so two more zaps (906, 928) fall inside the 1000-tick window.
        self.assertEqual(ours_zaps, [705, 727, 749, 771, 906, 928])

    def test_first_hound_death_and_lavapups_are_32_ticks_early(self):
        # Re-pinned 2026-11-30: was 13 ticks early (Hound dead at 948) while
        # the Tesla kept zapping; now the Tesla dies at 708 and the Hound takes
        # only tower and troop damage.
        # Re-pinned 2026-12-01 (real-mech, P1): real game > crforge-port default:
        # keep_target_with_pending_damage now loads true for every row, as
        # crforge's loader and the real game keep a target the unit's own shot
        # will kill. The DartBarrell walks with the recording through 626, so
        # the Hound's last hit lands in the 1204 step (was 1207), the unit is
        # gone at 1205 and the death spawn appears on 1206 (was 1209).
        # Re-pinned 2026-12-01 (real-mech, stun gate): real game > crforge-port
        # gap: a stun now drops the stunned unit's reference every tick it lasts
        # (crforge CombatGate.targetingOn), so the Hound, stunned for 21 ticks in
        # this replay, re-selects after the stun; its last hit lands in the 1225
        # step (was 1204) and the death spawn appears on 1227 (was 1206).
        # Deploy-mask branch (measured alone on the pre-P1 engine), from 1207
        # (pups 1209, 247 late):
        # play_card now places through deploy_mask, so the tick-1034 Miner at
        # (1500, 26500) is accepted on the enemy side (the real game's "Miner
        # deploys anywhere"); before it was refused. The recording has that
        # Miner (id 5000039) at exactly (1500, 26500) from 1034, so the play is
        # right. It is the only play that changes before 1260 (all others land
        # where they did). The side-1 princess tower and the Princess then spend
        # shots on the Miner (the Princess's 1160 shot no longer reaches the
        # Hound), so the tower's last 173 lands in the 1220 step, the unit is
        # gone at 1221 and the death spawn appears on 1222.
        # Combined (2026-12-01, measured with _run(1300) on the
        # merged engine: P1 + stun gate + deploy mask): last hit
        # (1225, PrincessTower, 173, 0), HP 43 at 1225, unit gone at 1226,
        # first pup 1227, 265 ticks late -- the same as P1 + stun gate alone.
        # The tick-1034 Miner is applied (real_ladder plays 18/18); on the
        # stun-gated timeline its shot-drawing does not move the Hound's final
        # PrincessTower hit (measured, not derived).
        # Re-pinned 2026-12-01 (building-mech, Tesla hiding): the Tesla now zaps
        # the Hound four times, as in the recording (it died after two before),
        # so the last 173 lands in the 1043 step (was 1225) and the first pup
        # appears on 1045: 83 ticks late, was 265.
        # Re-pinned 2026-12-01 (projectile-mech): the Princess's real arrows
        # (245 x 4, the recording's own hits) add 980 damage, so the Tesla's
        # 928 zap is the last hit, the pup appears on 930: 32 ticks early (the
        # recording's Tesla zaps four times, ours six), was 83 late.
        events, hp, first_pup, _ = _run(1300)
        self.assertEqual(events[-1], (928, "Tesla", 351, 0))
        self.assertEqual(hp[928], 43)
        self.assertEqual(hp.get(929, 0), 0)
        self.assertEqual(first_pup, 930)
        self.assertEqual(RECORDED_FIRST_PUP, 962)
        self.assertEqual(first_pup - RECORDED_FIRST_PUP, -32)


def _first_divergences(limit=800, ids=(HOUND,)):
    """First hp/pos/state divergence of each id against the recording."""
    battle, frames, scenario, id_to_name = _replay_battle("real_ladder", 16)
    plays, _ = plays_from_scenario(frames, scenario, id_to_name)
    first = {i: {"hp": None, "pos": None, "state": None} for i in ids}
    for tick in range(limit):
        for side, card, x, y in plays.get(tick, []):
            battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
            battle.play_card(side, card, x, y)
        if tick:
            battle.step(continue_after_end=True)
        for unit_id in ids:
            ours = [u for u in battle.units if u.id == unit_id]
            record = [e for e in frames[tick]["entities"] if e["id"] == unit_id]
            if not ours or not record:
                continue
            seen = first[unit_id]
            if seen["hp"] is None and ours[0].hp and ours[0].hp.hit_points != record[0]["hp"]:
                seen["hp"] = tick
            if seen["pos"] is None and (ours[0].entity.x, ours[0].entity.y) != (
                    record[0]["x"], record[0]["y"]):
                seen["pos"] = tick
            if seen["state"] is None and ours[0].entity.state != record[0]["state"]:
                seen["state"] = tick
    return first


DART_BARREL = 5000011


class LavaHoundWindowTest(unittest.TestCase):
    """The three pinned divergence ticks, measured on the same replay."""

    def test_pinned_windows_are_678_748_788(self):
        # Re-pinned 2026-11-30 from {673, 748, 790}: the pending-damage rule
        # went live in 52aaee9 (see the module docstring for the bisection).
        # Re-pinned 2026-12-01 from {673, 701, 714} (real-mech, P1): real game >
        # crforge-port default: keep_target_with_pending_damage loads true for
        # every row, so the position holds through 702.
        # Re-pinned 2026-12-01 from {673, 703, 714} (building-mech, Tesla
        # hiding): no early Tesla zap, so the HP holds to 677 (one tick before
        # the recording's own first drop), the position to 747, the state to 787.
        first = _first_divergences()[HOUND]
        # pos 748 -> 788 with the attacker push pass (crowding-fix; measured
        # with the push toggled on the same merge): the Hound's position now
        # matches the recording 40 ticks longer, up to the state divergence.
        self.assertEqual(first, {"hp": 678, "pos": 788, "state": 788})


class KeepTargetWithPendingDamageTest(unittest.TestCase):
    """Proposal P1 (red-timing, 2026-11-30), fixed 2026-12-01 by real-mech.

    crforge's loader makes ``keepTargetWithPendingDamage`` true for every row
    (UnitData.java:248-250) and TargetingVisit.java:296-304 keeps a hit-started
    reference through the pending-damage rule with it; the port's
    ``TargetingConfig.for_unit``/``.tower`` leave it False. On real_ladder the
    side-0 princess tower drops the Skeleton its own shot will kill at 578,
    so the DartBarrell keeps shooting that Skeleton and resumes its walk at
    594, one tick before the recording. With P1 applied (measured on a patched
    copy) the tower keeps it, the DartBarrell refuses the doomed Skeleton and
    walks exactly with the recording through tick 626, and the Hound's
    position holds through 702. P1 landed (TargetingConfig.for_unit/.tower load
    the rule true) and LavaHoundWindowTest is re-pinned to {673, 703, 714}.
    """

    def test_dart_barrell_walks_with_the_recording_through_626(self):
        # Re-pinned 2026-12-01 from 627 (building-mech): with the side-1 Tesla
        # hidden the DartBarrell walks with the recording through 632.
        # Re-pinned 2026-12-02 (replay-reds): the hide step runs after every
        # unit's visit (crforge EntityHolder.tick post-hook), so the Flying
        # Machine still sees the Tesla hidden on 633 and stops on 634 as
        # recorded: no position divergence through 640
        # (test_replay.SecondReplayTest holds it tick-exact through 742).
        first = _first_divergences(limit=640, ids=(DART_BARREL,))[DART_BARREL]
        self.assertIsNone(first["pos"])

    def test_hound_windows_with_the_keep_rule(self):
        # Re-pinned with LavaHoundWindowTest (Tesla hiding).
        first = _first_divergences()[HOUND]
        # pos 748 -> 788 with the attacker push pass (crowding-fix; measured
        # with the push toggled on the same merge): the Hound's position now
        # matches the recording 40 ticks longer, up to the state divergence.
        self.assertEqual(first, {"hp": 678, "pos": 788, "state": 788})


if __name__ == "__main__":
    unittest.main()
