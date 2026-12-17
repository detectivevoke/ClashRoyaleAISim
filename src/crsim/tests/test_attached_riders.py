"""Attached riders (SpawnAttach): Goblin Giant's Spear Goblins and Ram Rider's rider.

Real-game benchmark (the development notes section 4; Fandom wiki Goblin_Giant and
Ram_Rider), level 11:
  * Goblin Giant carries 2 Spear Goblins that ride on it, cannot be targeted or
    hurt, and throw their own spears (81 damage, air and ground, range 5,
    every 1.6 s). When the Giant dies they drop off as Spear Goblins (133 HP)
    that deploy for 0.7 s.
  * Ram Rider's rider throws a bola at troops only (104 damage, range 5.5,
    every 1.1 s) that snares: -70% movement for 2 s, no stun. The rider leaves
    with the Ram.
Shipped rows: csv_logic__characters__goblingiant.toml, ..._ram_rider.toml.

The rider hooks live in battle.py; ``RiderBattle`` is the
real ``Battle`` with only a ``launch_projectile`` log added. The old
TodayWithoutHooksTest, which pinned "no rider is made", was deleted when the
hooks landed.
"""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import riders
from crsim import state as S
from crsim.tests.hand_support import force_card
from crsim.battle import Battle, TICK_MS
from crsim.entity import has_flag, untouchable

FREEZE_MS = 200000  # a waiting body: targetable, never moves or attacks
RIDER_PROJECTILES = riders.rider_projectiles()


class RiderBattle(Battle):
    """The real Battle (riders are hooked into battle.py) with a launch log."""

    def __init__(self, *args, **kwargs):
        self.launches = []
        super().__init__(*args, **kwargs)

    def launch_projectile(self, unit, target):
        if target is not None:
            self.launches.append((self.time_ms, unit.id, unit.row, target.id()))
        super().launch_projectile(unit, target)


def _battle(cls=RiderBattle, cards0=("GoblinGiant", "RamRider"), cards1=("Knight", "Musketeer")):
    deck0 = tuple(cards0) + ("Knight",) * (8 - len(cards0))
    deck1 = tuple(cards1) + ("Knight",) * (8 - len(cards1))
    return cls(decks=(deck0, deck1))


def _play(battle, side, card, x, y):
    battle.sides[side].elixir = 100000
    force_card(battle, side, card, 0)
    return battle.play_card(side, card, x, y)


def _troops(battle, side=None):
    return [u for u in battle.units if u.kind not in ("king", "princess")
            and not u.dead and (side is None or u.side == side)]


def _rows(battle, row, side=None):
    return [u for u in _troops(battle, side) if u.row == row]


def _spawn(battle, side, card, x, y, **kwargs):
    before = len(battle.units)
    battle._spawn(side, card, x, y, **kwargs)
    return battle.units[before:]


def _distance(a, b):
    return math.hypot(a.entity.x - b.entity.x, a.entity.y - b.entity.y)


class RiderRowsTest(unittest.TestCase):
    """The shipped SpawnAttach rows and the placement geometry."""

    def test_rider_specs_from_the_shipped_rows(self):
        self.assertEqual(riders.rider_spec("GoblinGiant"), ("SpearGoblinGiant", 2, 900))
        self.assertEqual(riders.rider_spec("Ram"), ("RamRider", 1, 0))
        # The hero Ice Wizard's floating cube ([EXT.IceWizardHero] SpawnAttach,
        # SpawnCharacter IceWizardHeroFloatingCube, SpawnNumber 1). Re-pinned from
        # None: the generator used to drop the hero form's SpawnCharacter because
        # the base IceWizard row has none (generate_card_data, hero forms).
        self.assertEqual(riders.rider_spec("IceWizardHero"),
                         ("IceWizardHeroFloatingCube", 1, 0))
        self.assertIsNone(riders.rider_spec("Knight"))
        self.assertEqual(RIDER_PROJECTILES,
                         frozenset({"SpearGoblinGiantProjectile", "RamRiderBola"}))

    def test_riders_sit_behind_the_parent_on_its_spawn_radius(self):
        from crsim.entity import GridEntity
        parent = GridEntity()
        parent.side = 0
        parent.dir_x, parent.dir_y = 0, 256  # walking up the arena
        # SpearGoblinGiant: SpawnAngleShift -22, SpawnMaxAngle 90; shares 180 and 0.
        a = riders.attached_offset(parent, riders.share_angle(0, 2), -22, 90, 900)
        b = riders.attached_offset(parent, riders.share_angle(1, 2), -22, 90, 900)
        for dx, dy in (a, b):
            self.assertLess(dy, 0, "a rider rides behind the Giant's heading")
            self.assertAlmostEqual(math.hypot(dx, dy), 900, delta=3)
        self.assertGreater(a[0], 0)
        self.assertLess(b[0], 0)
        # Turned with the parent: walking down the arena puts them above it.
        parent.dir_x, parent.dir_y = 0, -256
        dx, dy = riders.attached_offset(parent, 180, -22, 90, 900)
        self.assertGreater(dy, 0)
        # The Ram's rider has no radius: she sits on the Ram's point.
        self.assertEqual(riders.attached_offset(parent, 0, 0, 0, 0), (0, 0))


class GoblinGiantRidersTest(unittest.TestCase):

    def test_deploy_makes_two_riders_with_lower_ids_that_ride_and_are_never_targeted(self):
        battle = _battle()
        self.assertTrue(_play(battle, 0, "GoblinGiant", 3500, 8000))
        battle.step()
        bodies = sorted(_troops(battle, 0), key=lambda u: u.id)
        self.assertEqual([u.row for u in bodies],
                         ["SpearGoblinGiant", "SpearGoblinGiant", "GoblinGiant"])
        first = bodies[0].id
        self.assertEqual([u.id for u in bodies], [first, first + 1, first + 2])
        giant = bodies[2]
        spears = bodies[:2]
        for spear in spears:
            self.assertIs(spear.rider_parent, giant)
            self.assertTrue(spear.entity.attached)
            self.assertTrue(has_flag(spear.entity, "UNTARGETABLE"))
            self.assertTrue(untouchable(spear.entity))
            self.assertEqual(spear.hp.hit_points, 133)  # SpearGoblin HP at level 11
        # An enemy Musketeer walks into range of both while they ride.
        musketeer = _spawn(battle, 1, "Musketeer", 3500, 14500, deploy_ms=0)[0]
        musketeer_targets = set()
        moved = 0
        start = (giant.entity.x, giant.entity.y)
        for _ in range(100):
            # Riders have the lower ids, so each tick they are placed around the
            # Giant before the Giant takes its own step (crforge visits them
            # first): on the 900 ring of where the Giant stood as the tick began.
            was = (giant.entity.x, giant.entity.y)
            battle.step()
            if giant.dead:
                break
            for spear in spears:
                ring = math.hypot(spear.entity.x - was[0], spear.entity.y - was[1])
                self.assertAlmostEqual(ring, 900, delta=3,
                                       msg="a rider stays on the Giant's 900 ring")
                self.assertLess(spear.entity.y, was[1], "behind a Giant walking up")
            if musketeer.target.reference is not None:
                musketeer_targets.add(musketeer.target.reference.id())
        moved = math.hypot(giant.entity.x - start[0], giant.entity.y - start[1])
        self.assertGreater(moved, 1000, "the Giant walked, carrying its riders")
        self.assertTrue(musketeer_targets, "the Musketeer took a target")
        self.assertFalse(musketeer_targets & {s.id for s in spears},
                         "a riding Spear Goblin is never a target")
        for spear in spears:
            self.assertEqual(spear.hp.hit_points, 133, "a riding Spear Goblin takes no damage")

    def test_riders_throw_their_own_spears_at_a_troop_the_giant_ignores(self):
        battle = _battle()
        # On the enemy half, out of reach of side 0's own princess towers, so
        # only the riders can hit the Knight.
        knight = _spawn(battle, 1, "Knight", 8000, 20000, wait_ms=FREEZE_MS)[0]
        start_hp = knight.hp.hit_points
        made = _spawn(battle, 0, "GoblinGiant", 3500, 20000)
        spears = [u for u in made if u.row == "SpearGoblinGiant"]
        giant = [u for u in made if u.row == "GoblinGiant"][0]
        self.assertEqual(len(spears), 2)
        drops = []
        last = start_hp
        for _ in range(140):
            battle.step()
            if knight.hp.hit_points != last:
                drops.append((battle.time_ms, last - knight.hp.hit_points))
                last = knight.hp.hit_points
        self.assertTrue(drops, "the riders hit the Knight")
        for _, amount in drops:
            self.assertEqual(amount % 81, 0, "each spear lands 81 (32 at level 11)")
        throws = [(t, uid) for t, uid, row, target in battle.launches
                  if row == "SpearGoblinGiant" and target == knight.id]
        by_rider = {s.id: [t for t, uid in throws if uid == s.id] for s in spears}
        for rider_id, times in by_rider.items():
            self.assertGreaterEqual(len(times), 3, "rider %d threw" % rider_id)
            gaps = {b - a for a, b in zip(times, times[1:])}
            self.assertEqual(gaps, {1600}, "one spear every 1.6 s (HitSpeed 1600)")
        # The Giant targets only buildings: it never takes the Knight.
        self.assertFalse([t for t, uid, row, target in battle.launches if uid == giant.id])
        self.assertTrue(giant.target.reference is None
                        or giant.target.reference.id() != knight.id)
        # Wiki: first hit 0.5 s. Both riders throw 450 ms after the 1000 ms deploy.
        first = min(t for t, _ in throws)
        self.assertEqual(first, 1000 + 450)
        self.assertEqual(len({min(times) for times in by_rider.values()}), 1)

    def test_giant_death_drops_two_spear_goblins_where_they_rode(self):
        battle = _battle()
        made = _spawn(battle, 0, "GoblinGiant", 3500, 9000)
        giant = [u for u in made if u.row == "GoblinGiant"][0]
        spears = [u for u in made if u.row == "SpearGoblinGiant"]
        for _ in range(40):
            battle.step()
        giant.hp.hit_points = 0
        battle.step()
        rode_at = sorted((s.entity.x, s.entity.y) for s in spears)
        self.assertTrue(giant.removed)
        self.assertFalse(_rows(battle, "SpearGoblinGiant"),
                         "no rider remains in the tick the Giant leaves")
        self.assertTrue(all(s.removed for s in spears))
        # Each rider's death slot queued one SpearGoblin where it rode, deploying
        # for 700 ms (DeathSpawnDeployTime).
        queued = sorted((e[3], e[4]) for e in battle.pending_spawns if e[2] == "SpearGoblin")
        self.assertEqual(queued, rode_at)
        self.assertEqual({e[7] for e in battle.pending_spawns if e[2] == "SpearGoblin"}, {700})
        battle.step()
        dropped = _rows(battle, "SpearGoblin", 0)
        self.assertEqual(len(dropped), 2)
        for goblin in dropped:
            # Made on the ring points, 685 apart with radius 500 each, so the
            # deploying push pass spreads them a little on their first tick.
            self.assertLess(min(math.hypot(goblin.entity.x - x, goblin.entity.y - y)
                                for x, y in rode_at), 250)
        for goblin in dropped:
            self.assertEqual(goblin.hp.hit_points, 133)
            self.assertEqual(goblin.entity.state, S.DEPLOYING)
            self.assertFalse(goblin.entity.attached)
            self.assertFalse(has_flag(goblin.entity, "UNTARGETABLE"))
        for _ in range(700 // TICK_MS):
            battle.step()
        for goblin in dropped:
            self.assertNotEqual(goblin.entity.state, S.DEPLOYING,
                                "active after DeathSpawnDeployTime 700 ms")

    def test_area_damage_spares_a_riding_spear_goblin(self):
        battle = _battle()
        made = _spawn(battle, 0, "GoblinGiant", 3500, 9000)
        giant = [u for u in made if u.row == "GoblinGiant"][0]
        spears = [u for u in made if u.row == "SpearGoblinGiant"]
        for _ in range(25):
            battle.step()
        enemy_king = battle.find_king(1)
        before = giant.hp.hit_points
        battle.deal_area_damage(enemy_king, giant.entity.x, giant.entity.y, 3000,
                                100, 100, battle._new_id())
        self.assertLess(giant.hp.hit_points, before)
        for spear in spears:
            self.assertEqual(spear.hp.hit_points, 133)

    def test_a_stun_on_the_giant_holds_its_riders(self):
        battle = _battle()
        made = _spawn(battle, 0, "GoblinGiant", 3500, 9000)
        giant = [u for u in made if u.row == "GoblinGiant"][0]
        spears = [u for u in made if u.row == "SpearGoblinGiant"]
        battle.step()
        giant.stun_until_ms = battle.time_ms + 1000
        giant.apply_status("RageBuff", battle.time_ms + 2000, 1.35, 1.35)
        battle.step()
        for spear in spears:
            self.assertEqual(spear.stun_until_ms, giant.stun_until_ms)
            self.assertAlmostEqual(spear.attack_multiplier(), 1.35)


class RamRiderTest(unittest.TestCase):

    def test_bola_hits_104_and_snares_seventy_percent_for_two_seconds(self):
        battle = _battle()
        # On the enemy half (no friendly tower reaches the Knight), 5.5 tiles apart.
        knight = _spawn(battle, 1, "Knight", 9000, 20000, wait_ms=FREEZE_MS)[0]
        made = _spawn(battle, 0, "RamRider", 3500, 20000)
        self.assertEqual([u.row for u in made], ["RamRider", "Ram"])
        rider, ram = made
        self.assertEqual(rider.id + 1, ram.id)
        start_hp = knight.hp.hit_points
        hit_tick_ms = None
        for _ in range(120):
            was = (ram.entity.x, ram.entity.y)
            battle.step()
            self.assertEqual((rider.entity.x, rider.entity.y), was,
                             "the rider sits on the Ram's point (no SpawnRadius)")
            if knight.hp.hit_points < start_hp:
                hit_tick_ms = battle.time_ms - TICK_MS  # the tick the bola landed
                break
        self.assertIsNotNone(hit_tick_ms, "the bola reached the Knight")
        self.assertEqual(start_hp - knight.hp.hit_points, 104)
        self.assertLessEqual(knight.stun_until_ms, battle.time_ms, "a snare, not a stun")
        self.assertAlmostEqual(knight.status_multiplier(), 0.3)
        self.assertEqual(knight.status_buffs["BolaSnare"][0], hit_tick_ms + 2000)
        # Wiki: first hit 0.4 s; the bola leaves 350 ms after the 1000 ms deploy.
        throws = [t for t, uid, _, _ in battle.launches if uid == rider.id]
        self.assertEqual(throws[0], 1000 + 350)
        self.assertAlmostEqual(knight.attack_multiplier(), 1.0, msg="speed only")
        # The Ram targets only buildings; only the rider threw at the Knight.
        self.assertEqual({row for _, _, row, target in battle.launches if target == knight.id},
                         {"RamRider"})

    def test_bola_every_1_1_s_and_the_snare_expires_after_2_s(self):
        battle = _battle()
        knight = _spawn(battle, 1, "Knight", 9000, 20000, wait_ms=FREEZE_MS)[0]
        rider, ram = _spawn(battle, 0, "RamRider", 3500, 20000)
        for _ in range(80):
            battle.step()
        throws = [t for t, uid, _, target in battle.launches if uid == rider.id]
        self.assertGreaterEqual(len(throws), 3)
        self.assertEqual({b - a for a, b in zip(throws, throws[1:])}, {1100})
        # Kill the Ram: no more bolas, and the last snare runs out 2 s after it landed.
        ram.hp.hit_points = 0
        battle.step()
        until = knight.status_buffs["BolaSnare"][0]
        while battle.time_ms < until:
            battle.step()
        self.assertAlmostEqual(knight.status_multiplier(), 1.0)

    def test_bola_targets_troops_only(self):
        battle = _battle()
        rider, ram = _spawn(battle, 0, "RamRider", 3500, 20000)
        for _ in range(80):
            battle.step()
            if rider.target.reference is not None:
                self.assertFalse(rider.target.reference.building(),
                                 "TargetOnlyTroops: never a tower or building")
        self.assertFalse([1 for _, uid, _, _ in battle.launches if uid == rider.id])

    def test_rider_leaves_with_the_ram(self):
        battle = _battle()
        rider, ram = _spawn(battle, 0, "RamRider", 3500, 9000)
        for _ in range(30):
            battle.step()
        ram.hp.hit_points = 0
        battle.step()
        self.assertTrue(rider.removed)
        battle.step()
        self.assertEqual(_troops(battle, 0), [], "the rider leaves nothing behind")

    def test_waiting_parent_makes_its_rider_when_the_wait_ends(self):
        battle = _battle()
        made = _spawn(battle, 0, "RamRider", 3500, 9000, wait_ms=200)
        self.assertEqual([u.row for u in made], ["Ram"])
        ram = made[0]
        for _ in range(6):
            battle.step()
        rider = _rows(battle, "RamRider", 0)
        self.assertEqual(len(rider), 1)
        self.assertGreater(rider[0].id, ram.id, "made after a waiting parent")
        self.assertIs(rider[0].rider_parent, ram)


class PlainBattleRegressionTest(unittest.TestCase):
    """Regression for the 70c0402 spawner due gate (review-3).

    That gate stopped the riders arriving as free spawner children, which left
    a Goblin Giant with no Spear Goblins and a Ram Rider with no rider. A plain
    ``Battle`` card play must make them again, and the Spear Goblins must drop
    off as SpearGoblin when the Giant dies (real game, Fandom wiki).
    """

    def test_a_plain_battle_goblin_giant_play_rides_two_spear_goblins(self):
        battle = _battle(Battle)
        _play(battle, 0, "GoblinGiant", 3500, 8000)
        battle.step()
        giant = _rows(battle, "GoblinGiant", 0)[0]
        riding = _rows(battle, "SpearGoblinGiant", 0)
        self.assertEqual(len(riding), 2)
        self.assertTrue(all(r.entity.attached and r.rider_parent is giant for r in riding))
        battle.on_death(giant)
        battle.step()
        self.assertEqual(_rows(battle, "SpearGoblinGiant", 0), [])
        dropped = [u for u in battle.units if u.side == 0 and u.row == "SpearGoblin"
                   and not u.dead]
        dropped += [entry for entry in battle.pending_spawns
                    if entry[1] == 0 and entry[2] == "SpearGoblin"]
        self.assertEqual(len(dropped), 2)

    def test_a_plain_battle_ram_rider_play_carries_its_rider(self):
        battle = _battle(Battle)
        _play(battle, 0, "RamRider", 3500, 8000)
        battle.step()
        bodies = _troops(battle, 0)
        self.assertEqual(sorted((u.row, u.entity.attached) for u in bodies),
                         [("Ram", False), ("RamRider", True)])


class PublicSurfaceTest(unittest.TestCase):
    """Bridge observation and battle_state mark a riding body ``attached``.

    A consumer that counts bodies per play (vision's spawn gate, the sim
    contract) skips attached units: the camera sees one Goblin Giant, not three
    bodies, and one Ram Rider.
    """

    def test_bridge_publishes_attached_for_a_played_rider(self):
        from crsim import bridge as B
        self.assertIn("attached", B.UNIT_KEYS)
        # Plays on tick 0: opt out of the battle-start lock (MATCH_RULES M8).
        b = B.Bridge(start_cooldown=False)
        _play(b.battle, 0, "GoblinGiant", 3500, 8000)
        b.step(2)
        rows = [u for u in b.observation()["units"] if u["team"] == 0]
        for row in rows:
            self.assertEqual(set(row), B.UNIT_KEYS)
        self.assertEqual(sorted((u["card"], u["attached"]) for u in rows),
                         [("GoblinGiant", False), ("SpearGoblinGiant", True),
                          ("SpearGoblinGiant", True)])

    def test_an_injected_rider_body_carries_its_riders(self):
        from crsim import bridge as B
        for card, parent, rider in (("GoblinGiant", "GoblinGiant", "SpearGoblinGiant"),
                                    ("RamRider", "Ram", "RamRider")):
            with self.subTest(card=card):
                b = B.Bridge()
                unit_id = b.inject(0, card, 9000, 9000)
                rows = [u for u in b.observation()["units"] if u["team"] == 0]
                free = [u for u in rows if not u["attached"]]
                self.assertEqual([(u["unit_id"], u["card"]) for u in free],
                                 [(unit_id, parent)])
                self.assertTrue(rows and all(u["card"] == rider
                                             for u in rows if u["attached"]))
                # A second inject of the same body dedupes on the parent, never
                # on the rider (RamRider's rider row resolves to Ram).
                self.assertEqual(b.inject(0, card, 9000, 9000), unit_id)
                b.step(1)
                self.assertEqual(len([u for u in b.observation()["units"]
                                      if u["team"] == 0]), len(rows))

    def test_battle_state_entity_view_marks_riders(self):
        from crsim.battle_state import EntityView
        battle = _battle()
        made = _spawn(battle, 0, "RamRider", 9000, 9000)
        # The old API names the Ram body by its card alias, so both read
        # "RamRider": the flag is the only way to tell the rider apart.
        self.assertEqual(sorted((EntityView(u).card_name, EntityView(u).attached)
                                for u in made),
                         [("RamRider", False), ("RamRider", True)])


if __name__ == "__main__":
    unittest.main()
