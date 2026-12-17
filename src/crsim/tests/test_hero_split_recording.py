# The hero split in the recordings: a Tombstone play makes the three bodies its
# shipped spell lists, and this file measures what the recording and crsim show
# on the ticks around that play.  The split itself is battle.py's CardRecords.
# listed / CardPlacement.place port (commit 2c4ee86).  Everything below is a
# measurement of the checked-in streams and the current tree, not a design note.
#
# scripted_ladder (level 11), Tombstone played on tick 192
# ========================================================
# Ticks 190 and 191 have no Tombstone body.  Tick 192 (the play tick) is exact:
# the same three consecutive ids, rows, HP, side, state 4 (DEPLOYING) and point
# in both boards.
#
# tick  record (dummy, hero, passive)   crsim (dummy, hero, passive)   state
# ----  -----------------------------   ----------------------------   -----
# 192   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 193   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 194   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 195   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 196   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 197   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 198   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 199   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 200   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 201   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 202   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 203   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 204   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 205   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 206   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 207   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 208   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 209   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 210   (2559997, 529, 529)             (2559997, 529, 529)            4 / 4
# 211   (2559997, 529, 529)             (2559997, 529, 529)            0 / 0
# 212   (2559997, 529, 529)             (2559997, 529, 529)            0 / 1
# 213   (2559997, 528, 528)             (2559997, 528, 528)            0 / 1
# 214   (2559997, 527, 528)             (2559997, 527, 528)            0 / 1
# 215   (2559997, 526, 527)             (2559997, 526, 527)            0 / 1
#
# Bodies are ids 5000011 (TombstoneHero_visual_dummy), 5000012 (TombstoneHero)
# and 5000013 (TombstoneHero_Monster_Passive), side 0, at (3500, 9500) on every
# tick.  The first decay is tick 213 in both boards (the first visit after the
# deploy ends); the earlier tree decayed from 193.
#
# real_ladder (level 16), Tombstone played on tick 1747
# =====================================================
# Ticks 1740-1746 have no Tombstone body.  Tick 1747 is the play tick.  Rows,
# HP, side, state and point match; only the numeric ids differ, by +134, because
# crsim has allocated 134 more ids earlier in the replay (extra bodies such as a
# LavaHound at tick 962 and the GoblinGang children, plus the transient
# projectile/effect/death-spawn ids; +20 since the deploy mask accepts the
# tick-1034 Miner; 134 on the combined engine).  The recorded trio is 5000041/5000042/
# 5000043; crsim's is 5000156/5000157/5000158 (offset 115 since the Princess
# fires her real arrow, 2026-12-01).
#
# tick  record (dummy, hero, passive)   crsim (dummy, hero, passive)   state
# ----  -----------------------------   ----------------------------   -----
# 1747  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1748  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1749  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1750  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1751  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1752  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1753  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1754  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1755  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1756  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1757  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1758  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1759  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
# 1760  (4089995, 846, 846)             (4089995, 846, 846)            4 / 4
#
# Both bodies stand at (8500, 9500) and both keep HP 846 through the window; the
# first decay is tick 1767 in both, one tick after the deploy ends.
#
# The remaining differences
# =========================
# * State after the deploy: fixed. crsim reaches STANDING (state 0) on the
#   deploy-end tick 211 and its targeting resume now keeps a speed-0 row
#   STANDING (ResumeHelper.java:70-83), so 212-215 match the recording.
# * Skeleton spawn tick: the recording's first TombstoneHeroSkeleton is tick
#   211 (scripted, id 5000014) / 1766 (real, id 5000044), the deploy-end tick.
#   crsim's is tick 212 / 1767, one tick late: the spawner's first firing
#   happens on the visit after the deploy ends, where the reference fires it as
#   the deploy ends ("the live spawner from the deploy end",
#   CharacterEntity.java:176-177).  Owned by src/crsim/battle.py (_tick_unit
#   spawner block).
# * Passive lifetime: the row publishes LifeTime 41000
#   (data/characters: TombstoneHero_Monster_Passive), and crsim honours it: its
#   scripted passive lived 845 ticks (192..1037) until the hero tombstone's
#   death entry landed (2026-12-02); now it goes 50 ticks (2500 ms) after the
#   hero, as in the recording: scripted hero/dummy last tick 406, passive 456; real
#   hero/dummy 2365, passive 2415.  The dummy publishes no LifeTime and crsim
#   never removes it (still on the scripted board at 1038 and the real board at
#   2429), while the recording drops it with the hero.  The split makes the
#   three bodies independent; the recording keeps the scenery tied to the
#   champion.  Owned by src/crsim/battle.py (_tick_decay/on_death and the
#   _spawn hero split).
# * The scripted hero itself is gone at 406 in the recording and 412 in crsim
#   (six ticks late, from combat, not the lifetime row); the real hero is gone
#   at 2365 in both.  This is outside the split and not pinned here.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.card_data_all import CARDS  # noqa: E402
from crsim.replay_commands import plays_from_scenario  # noqa: E402
from crsim.tests import test_harness as harness  # noqa: E402


TRIO_ROWS = ("TombstoneHero_visual_dummy", "TombstoneHero",
             "TombstoneHero_Monster_Passive")
SKELETON_ROW = "TombstoneHeroSkeleton"

SCRIPTED_LEVEL = 11
REAL_LEVEL = 16
SCRIPTED_TRIO = (5000011, 5000012, 5000013)
REAL_RECORDED_TRIO = (5000041, 5000042, 5000043)
# Re-pinned 2026-12-01 from (5000156, 5000157, 5000158) / 115, deploy mask: see
# test_the_id_offset_is_from_the_earlier_replay.
# Combined (2026-12-01): 134 on the merged engine, see the same test.
# Re-pinned 2026-12-01 (projectile-mech) from 5000175/176/177 / 134: see the
# same test.
# Special attacks (2026-12-01): 134 -> 145, see the same test.
# Our trio's ids are no longer pinned (test-isolation, 2026-12-01): they are the
# recording's plus however many ids crsim allocated before 1747 (115, 117, 134,
# 145, 128, 131, 125, 130, 90 ... across merges), which every upstream divergence moves while
# the split itself (rows, HP, side, state, point) stays exact. The ids are read
# from tick 1747 (the only Tombstone bodies; test_no_tombstone_body_before_the_play)
# and the offset is printed. Last measured: (5000043, 5000044, 5000045), 2 (replay-reds
# 2026-12-02: shots take ids from the 4000000 projectile band, not the entity counter).
REAL_OUR_TRIO_LAST_MEASURED = (5000043, 5000044, 5000045)

# scripted_ladder: the pinned HP triple per tick and the two states.  Rows, ids,
# side and point do not change over the window.
SCRIPTED_192_215 = {
    192: (2559997, 529, 529, 4, 4),
    193: (2559997, 529, 529, 4, 4),
    194: (2559997, 529, 529, 4, 4),
    195: (2559997, 529, 529, 4, 4),
    196: (2559997, 529, 529, 4, 4),
    197: (2559997, 529, 529, 4, 4),
    198: (2559997, 529, 529, 4, 4),
    199: (2559997, 529, 529, 4, 4),
    200: (2559997, 529, 529, 4, 4),
    201: (2559997, 529, 529, 4, 4),
    202: (2559997, 529, 529, 4, 4),
    203: (2559997, 529, 529, 4, 4),
    204: (2559997, 529, 529, 4, 4),
    205: (2559997, 529, 529, 4, 4),
    206: (2559997, 529, 529, 4, 4),
    207: (2559997, 529, 529, 4, 4),
    208: (2559997, 529, 529, 4, 4),
    209: (2559997, 529, 529, 4, 4),
    210: (2559997, 529, 529, 4, 4),
    211: (2559997, 529, 529, 0, 0),
    # 212-215: crsim's state was 1 (MOVING); the resume now leaves a speed-0
    # row STANDING (ResumeHelper.java:70-83), equal to the recording's 0.
    212: (2559997, 529, 529, 0, 0),
    213: (2559997, 528, 528, 0, 0),
    214: (2559997, 527, 528, 0, 0),
    215: (2559997, 526, 527, 0, 0),
}

# real_ladder: HP is constant and the state is DEPLOYING on every window tick in
# both boards; only the ids differ.
REAL_1747_1760 = {tick: (4089995, 846, 846, 4, 4)
                  for tick in range(1747, 1761)}

SCRIPTED_HERO_FIRST_DECAY = 213
REAL_HERO_FIRST_DECAY = 1767
# (recorded, crsim). crsim was one tick late (212, 1767) until the spawner
# timer started at deploy end (SpawnStartTime, counted from the deploy-ending
# visit); it is now tick-exact in both streams.
SCRIPTED_SKELETON = (211, 211)
REAL_SKELETON = (1766, 1766)
PASSIVE_LIFETIME_MS = 41000
# Re-pinned 2026-12-02 (crsim 1037 -> 557): battle.py now runs
# hero_abilities_more.on_hero_body_death when the hero tombstone falls, which
# opens the passive monster's 1500 ms button and removes it 1000 ms later unless
# cast (Tombstone_hero_Ability_Timer / _Timer_Ended_group). crsim's hero falls
# at 507 (last tick on the board), so its passive is gone 50 ticks later, the
# recording's own SCENERY_AFTER_HERO gap, instead of at the 41000 ms LifeTime.
SCRIPTED_PASSIVE_LAST = (456, 557)  # recorded, crsim
SCRIPTED_HERO_LAST_CRSIM = 507
REAL_HERO_LAST = 2365
REAL_DUMMY_LAST = 2365
REAL_PASSIVE_LAST = 2415
SCENERY_AFTER_HERO = 50              # ticks the passive outlives the hero


def replay(name, level, last_tick):
    """Replay a recording to ``last_tick`` and snapshot the Tombstone bodies.

    Returns (battle, frames, recorded, ours, first_skeleton).  ``recorded`` and
    ``ours`` map a tick to {id: (row, hp, side, state, x, y)} for the three
    Tombstone rows; ``first_skeleton`` maps "recorded"/"ours" to the first tick
    a TombstoneHeroSkeleton body is on that board.  ``replay.births`` is set
    to {"recorded": [...], "ours": [...]}: the tick each new skeleton id first
    appears on that board, in order (the spawner's wave cadence).
    """
    battle, frames, scenario, id_to_name = harness.replay_battle(name, level)
    plays, abilities = plays_from_scenario(frames, scenario, id_to_name)
    recorded = {}
    ours = {}
    first_skeleton = {}
    births = {"recorded": [], "ours": []}
    seen = {"recorded": set(), "ours": set()}
    for tick in range(last_tick + 1):
        for side, card, x, y in plays.get(tick, []):
            battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
            battle.play_card(side, card, x, y)
        for unit_id in abilities.get(tick, []):
            battle.activate_ability(unit_id)
        if tick:
            battle.step(continue_after_end=True)
        frame = frames[tick]
        recorded[tick] = {
            e["id"]: (e.get("row"), e.get("hp"), e.get("side"),
                      e.get("state"), e.get("x"), e.get("y"))
            for e in frame["entities"] if e.get("row") in TRIO_ROWS}
        ours[tick] = {
            u.id: (u.row, u.hp.hit_points if u.hp else 0, u.side,
                   u.entity.state, u.entity.x, u.entity.y)
            for u in battle.units if not u.dead and u.row in TRIO_ROWS}
        for label, board in (("recorded", recorded[tick]), ("ours", ours[tick])):
            if label not in first_skeleton and any(
                    value[0] == SKELETON_ROW for value in board.values()):
                first_skeleton[label] = tick
        for e in frame["entities"]:
            if e.get("row") == SKELETON_ROW and e["id"] not in seen["recorded"]:
                seen["recorded"].add(e["id"])
                births["recorded"].append(tick)
        for u in battle.units:
            if not u.dead and u.row == SKELETON_ROW and u.id not in seen["ours"]:
                seen["ours"].add(u.id)
                births["ours"].append(tick)
        if "recorded" not in first_skeleton:
            if any(e.get("row") == SKELETON_ROW for e in frame["entities"]):
                first_skeleton["recorded"] = tick
        if "ours" not in first_skeleton:
            if any(u.row == SKELETON_ROW for u in battle.units if not u.dead):
                first_skeleton["ours"] = tick
    replay.births = births
    return battle, frames, recorded, ours, first_skeleton


def trio_tuple(board, ids):
    """The (dummy, hero, passive) HP triple and the (recorded, ours) state pair."""
    if not board:
        return None
    values = [board[unit_id] for unit_id in ids]
    return (values[0][1], values[1][1], values[2][1])


def print_table(name, lo, hi, recorded, ours, recorded_ids, our_ids):
    print("\n%s %s-%s bodies (id row hp state x y)"
          % (name, lo, hi))
    for tick in range(lo, hi + 1):
        rec = recorded[tick]
        mine = ours[tick]
        print("  tick %d" % tick)
        for label, board, ids in (("recorded", rec, recorded_ids),
                                  ("crsim", mine, our_ids)):
            if not board:
                print("    %-8s -" % label)
                continue
            entries = []
            for unit_id in ids:
                value = board.get(unit_id)
                if value is None:
                    entries.append("%d absent" % unit_id)
                else:
                    entries.append("%d %s hp=%s s=%s (%s,%s)"
                                   % (unit_id, value[0], value[1], value[3],
                                      value[4], value[5]))
            print("    %-8s %s" % (label, "; ".join(entries)))


class ScriptedLadderTombstoneTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.battle, cls.frames, cls.recorded, cls.ours, cls.skeleton = replay(
            "scripted_ladder", SCRIPTED_LEVEL, 1038)
        cls.births = replay.births
        print_table("scripted_ladder", 192, 215, cls.recorded, cls.ours,
                    SCRIPTED_TRIO, SCRIPTED_TRIO)
        print("scripted_ladder skeleton spawn: recorded=%d crsim=%d"
              % (cls.skeleton["recorded"], cls.skeleton["ours"]))

    def test_no_tombstone_body_before_the_play(self):
        for tick in (190, 191):
            self.assertEqual(self.recorded[tick], {}, tick)
            self.assertEqual(self.ours[tick], {}, tick)

    def test_the_play_tick_192_matches_exactly(self):
        expected = {
            5000011: ("TombstoneHero_visual_dummy", 2559997, 0, 4, 3500, 9500),
            5000012: ("TombstoneHero", 529, 0, 4, 3500, 9500),
            5000013: ("TombstoneHero_Monster_Passive", 529, 0, 4, 3500, 9500),
        }
        self.assertEqual(self.recorded[192], expected)
        self.assertEqual(self.ours[192], expected)

    def test_192_to_215_table_is_pinned(self):
        for tick in range(192, 216):
            with self.subTest(tick=tick):
                expected = SCRIPTED_192_215[tick]
                rec = self.recorded[tick]
                mine = self.ours[tick]
                self.assertEqual(tuple(rec[unit_id][1] for unit_id in SCRIPTED_TRIO)
                                 + (rec[5000012][3], mine[5000012][3]), expected)
                self.assertEqual(tuple(mine[unit_id][1] for unit_id in SCRIPTED_TRIO)
                                 + (rec[5000012][3], mine[5000012][3]), expected)
                for unit_id, row in zip(SCRIPTED_TRIO, TRIO_ROWS):
                    self.assertEqual(rec[unit_id][0], row)
                    self.assertEqual(mine[unit_id][0], row)
                    self.assertEqual(rec[unit_id][2], 0)
                    self.assertEqual(mine[unit_id][2], 0)
                    self.assertEqual(rec[unit_id][4:], (3500, 9500))
                    self.assertEqual(mine[unit_id][4:], (3500, 9500))

    def test_decay_starts_on_the_first_visit_after_the_deploy(self):
        def first_decay(board, unit_id, start):
            for tick in range(start, 1039):
                if board[tick][unit_id][1] < board[start][unit_id][1]:
                    return tick
            return None

        self.assertEqual(first_decay(self.recorded, 5000012, 192),
                         SCRIPTED_HERO_FIRST_DECAY)
        self.assertEqual(first_decay(self.ours, 5000012, 192),
                         SCRIPTED_HERO_FIRST_DECAY)
        self.assertEqual(first_decay(self.recorded, 5000013, 192),
                         SCRIPTED_HERO_FIRST_DECAY)
        self.assertEqual(first_decay(self.ours, 5000013, 192),
                         SCRIPTED_HERO_FIRST_DECAY)
        # The dummy publishes no lifetime and never decays in either board.
        self.assertEqual({value[1] for value in
                          (self.recorded[tick][5000011] for tick in range(192, 407))},
                         {2559997})
        self.assertEqual(self.ours[1038][5000011][1], 2559997)

    def test_the_skeleton_spawns_on_the_deploy_end_tick_in_the_recording(self):
        self.assertEqual(self.skeleton["recorded"], SCRIPTED_SKELETON[0])
        self.assertEqual(self.skeleton["ours"], SCRIPTED_SKELETON[1])

    def test_the_spawner_waves_land_on_the_recorded_ticks(self):
        # The first six skeletons are the spawner's three waves; the burst at
        # 407 that follows is a separate (death-spawn) gap, ours 415.
        self.assertEqual(self.births["recorded"][:6], [211, 220, 290, 300, 370, 380])
        self.assertEqual(self.births["ours"][:6], self.births["recorded"][:6])

    def test_the_passive_row_lifetime_is_41000_but_the_recording_ties_it_to_the_hero(self):
        self.assertEqual(CARDS["TombstoneHero_Monster_Passive"]["life_time"],
                         PASSIVE_LIFETIME_MS)
        self.assertEqual(CARDS["TombstoneHero"]["life_time"], 30000)
        self.assertNotIn("life_time", CARDS["TombstoneHero_visual_dummy"])
        # The recording removes the passive 50 ticks after the hero, which is
        # gone at 406; crsim now does the same off its own hero death
        # (SCRIPTED_HERO_LAST_CRSIM + 50, the ability window and self-destruct).
        # The dummy leaves with the hero in the recording and has no lifetime
        # in crsim, so it is still on the board at 1038.
        self.assertIn(5000013, self.recorded[SCRIPTED_PASSIVE_LAST[0]])
        self.assertNotIn(5000013, self.recorded[SCRIPTED_PASSIVE_LAST[0] + 1])
        self.assertIn(5000013, self.ours[SCRIPTED_PASSIVE_LAST[1]])
        self.assertNotIn(5000013, self.ours[SCRIPTED_PASSIVE_LAST[1] + 1])
        self.assertNotIn(5000012, self.recorded[SCRIPTED_PASSIVE_LAST[0]])
        self.assertNotIn(5000011, self.recorded[SCRIPTED_PASSIVE_LAST[0]])
        self.assertEqual(SCRIPTED_PASSIVE_LAST[0] - 406, SCENERY_AFTER_HERO)
        self.assertNotIn(5000012, self.ours[SCRIPTED_HERO_LAST_CRSIM + 1])
        self.assertIn(5000012, self.ours[SCRIPTED_HERO_LAST_CRSIM])
        self.assertEqual(SCRIPTED_PASSIVE_LAST[1] - SCRIPTED_HERO_LAST_CRSIM,
                         SCENERY_AFTER_HERO)
        self.assertIn(5000011, self.ours[1038])

    def test_the_hero_death_not_the_lifetime_ends_the_passive(self):
        # Re-pinned 2026-12-02: the passive lived 845 ticks (192..1037, the
        # 41000 ms LifeTime + 1000 ms deploy); the hero's fall now ends it at
        # 1500 + 1000 ms = 50 ticks, well inside the row lifetime.
        spawn = 192
        self.assertEqual(SCRIPTED_PASSIVE_LAST[1] - spawn, 365)
        self.assertLess(SCRIPTED_PASSIVE_LAST[1] - spawn, (PASSIVE_LIFETIME_MS + 1000) // 50)
        self.assertEqual((1500 + 1000) // 50, SCENERY_AFTER_HERO)


class RealLadderTombstoneTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.battle, cls.frames, cls.recorded, cls.ours, cls.skeleton = replay(
            "real_ladder", REAL_LEVEL, 1770)
        cls.births = replay.births
        cls.our_trio = tuple(sorted(cls.ours[1747]))
        print("real_ladder our trio %r, id offset %d"
              % (cls.our_trio, cls.our_trio[0] - REAL_RECORDED_TRIO[0] if cls.our_trio else 0))
        print_table("real_ladder", 1747, 1760, cls.recorded, cls.ours,
                    REAL_RECORDED_TRIO, cls.our_trio)
        print("real_ladder skeleton spawn: recorded=%d crsim=%d"
              % (cls.skeleton["recorded"], cls.skeleton["ours"]))

    def test_no_tombstone_body_before_the_play(self):
        for tick in range(1740, 1747):
            self.assertEqual(self.recorded[tick], {}, tick)
            self.assertEqual(self.ours[tick], {}, tick)

    def test_the_trio_at_1747_matches_up_to_the_id_offset(self):
        recorded = self.recorded[1747]
        mine = self.ours[1747]
        self.assertEqual(tuple(recorded), REAL_RECORDED_TRIO)
        self.assertEqual(len(mine), 3)
        # Consecutive ids, in row order, as the recording allocates them.
        self.assertEqual(self.our_trio, tuple(range(self.our_trio[0], self.our_trio[0] + 3)))
        self.assertEqual(tuple(recorded[unit_id][0] for unit_id in REAL_RECORDED_TRIO),
                         TRIO_ROWS)
        self.assertEqual(tuple(mine[unit_id][0] for unit_id in self.our_trio),
                         TRIO_ROWS)
        for recorded_id, our_id in zip(REAL_RECORDED_TRIO, self.our_trio):
            self.assertEqual(recorded[recorded_id][1:], (4089995, 0, 4, 8500, 9500)
                             if recorded_id == 5000041 else
                             (846, 0, 4, 8500, 9500))
            self.assertEqual(mine[our_id][1:], recorded[recorded_id][1:])

    def test_1747_to_1760_table_is_pinned(self):
        for tick in range(1747, 1761):
            with self.subTest(tick=tick):
                expected = REAL_1747_1760[tick]
                rec = self.recorded[tick]
                mine = self.ours[tick]
                self.assertEqual(tuple(rec[unit_id][1] for unit_id in REAL_RECORDED_TRIO)
                                 + (rec[5000042][3], mine[self.our_trio[1]][3]),
                                 expected)
                self.assertEqual(tuple(mine[unit_id][1] for unit_id in self.our_trio)
                                 + (rec[5000042][3], mine[self.our_trio[1]][3]),
                                 expected)
                for unit_id, row in zip(REAL_RECORDED_TRIO, TRIO_ROWS):
                    self.assertEqual(rec[unit_id][0], row)
                    self.assertEqual(rec[unit_id][2], 0)
                    self.assertEqual(rec[unit_id][4:], (8500, 9500))
                for unit_id, row in zip(self.our_trio, TRIO_ROWS):
                    self.assertEqual(mine[unit_id][0], row)
                    self.assertEqual(mine[unit_id][2], 0)
                    self.assertEqual(mine[unit_id][4:], (8500, 9500))

    def test_the_skeleton_spawns_on_the_deploy_end_tick_in_the_recording(self):
        self.assertEqual(self.skeleton["recorded"], REAL_SKELETON[0])
        self.assertEqual(self.skeleton["ours"], REAL_SKELETON[1])

    def test_every_skeleton_wave_lands_on_the_recorded_tick(self):
        # crforge's spawner carries the timer's overshoot into the next wait
        # (spawnTimer + next): +9, +70, +10 ticks, not +10, +70, +10.
        # The class window ends at 1770, so this replays its own, longer one.
        replay("real_ladder", REAL_LEVEL, 2180)
        births = replay.births
        self.assertEqual(births["recorded"][:12],
                         [1766, 1775, 1845, 1855, 1925, 1935,
                          2005, 2015, 2085, 2095, 2165, 2175])
        self.assertEqual(births["ours"][:12], births["recorded"][:12])

    def test_the_recording_ties_the_scenery_to_the_hero(self):
        def last_tick(row):
            for tick in range(len(self.frames) - 1, -1, -1):
                if any(e.get("row") == row for e in self.frames[tick]["entities"]):
                    return tick
            return None

        self.assertEqual(last_tick("TombstoneHero"), REAL_HERO_LAST)
        self.assertEqual(last_tick("TombstoneHero_visual_dummy"), REAL_DUMMY_LAST)
        self.assertEqual(last_tick("TombstoneHero_Monster_Passive"),
                         REAL_PASSIVE_LAST)
        self.assertEqual(REAL_PASSIVE_LAST - REAL_HERO_LAST, SCENERY_AFTER_HERO)
        # crsim's passive would hit the row's 41000 ms lifetime after the
        # stream ends (1747 + 845 = 2592 > 2429), and its dummy has no lifetime.
        self.assertIn(self.our_trio[2], self.ours[1770])
        self.assertIn(self.our_trio[0], self.ours[1770])

    def test_the_id_offset_is_from_the_earlier_replay(self):
        # The extra bodies earlier in crsim's replay (a LavaHound at tick 962,
        # the GoblinGang children) and the transient ids before 1747 take the
        # offset to 115.  This is an id-allocation difference, not a body
        # difference: rows, HP, side, state and point match at 1747.
        # Re-pinned 2026-12-01 from 115, deploy mask: play_card places through
        # deploy_mask, so the tick-1034 Miner at (1500, 26500) is accepted on
        # the enemy side (before it was refused); the recording has it there
        # (id 5000039).  It is the only play before 1747 that changes.  Traced
        # with a counting Battle._new_id: next_id at 1747 goes 5000156 ->
        # 5000176, i.e. +1 for the Miner (_tick_spawns 7 -> 8) and +19 for the
        # projectiles the side-1 towers and Princess fire at it
        # (launch_projectiles 47 -> 66 after tick 1034).  No other body is added.
        # Combined (2026-12-01), measured on the merged engine (main
        # P1 keep-target + stun gate, deploy mask, battle-realmech): our trio
        # is 5000175/176/177, offset 134.  Main alone (pre-deploy) measured
        # 5000158 (offset 117, +2 over 115 from P1/stun-gate shot changes);
        # the deploy branch alone 135 on its pre-P1 engine.  On the combined
        # engine the accepted Miner and the shots fired at it add 17 ids
        # (117 -> 134).  Rows, HP, side, state and point still match the
        # recording on every tick 1747-1760, and the skeleton waves are exact.
        # Re-pinned 2026-12-01 (projectile-mech), 134 -> 115: the Princess now
        # fires her CustomFirstProjectile PrincessProjectile (168 area damage,
        # 245 at level 16) instead of the damage-less deco arrow. The recording
        # shows those hits on the LavaHound (245 at ticks 748/808/866/926;
        # ours 745/804/864/924), so it dies sooner and the replay allocates
        # 19 fewer ids before 1747. Rows, HP, side, state and point still match the
        # recording on every tick 1747-1760.
        # Special attacks (2026-12-01): 134 -> 145, measured by counting
        # Battle._new_id callers to tick 1747 with the battle.py hooks on and off:
        # the Phoenix's death fireball (+1), its area hit (+1), the egg it leaves
        # (+1) and 8 more shots fired at the egg (+8). The engine's Phoenix dies at
        # 1207 instead of the recording's 883 (upstream divergence), so the egg is
        # an extra body at that point. Rows, HP, side, state and point at 1747-1760
        # are unchanged.
        # No longer an exact pin (see REAL_OUR_TRIO_LAST_MEASURED): the offset is
        # the same for all three bodies, i.e. only ids allocated before the play
        # differ, none inside the split.
        offsets = {ours - recorded for ours, recorded in zip(self.our_trio, REAL_RECORDED_TRIO)}
        self.assertEqual(len(offsets), 1, offsets)


if __name__ == "__main__":
    unittest.main()
