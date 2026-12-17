"""Card audit, slice 5 of 6 (s5): the real game against the engine, card by card.

Slice: the ladder cards of src/crsim/data/real_game/real_game_stats.json sorted by
display name, entries round(4n/6)..round(5n/6) of n=145: Raging Prince .. Super Ice
Golem (24 cards). the development notes has the per-card fact tables.

The real game is the benchmark. Real values come from the
snapshot (Fandom wiki Cards table, card pages, level-11 #vardefine values, Version
History balance changes up to 2026-10-05, retrieved 2026-11-30); each constant below
names its source. Engine values are measured in a running Battle at level 11 through
public APIs (play_card, _spawn, step, units) wherever a behaviour can be observed:
damage per hit and hit interval are read off a frozen dummy's hit points, walking
speed off a unit's displacement, targeting off whether a dummy is ever hit.

A real-game mismatch is an @unittest.expectedFailure with the real and engine values
in the test name's docstring, so the suite stays green and a fix turns it into an
"unexpected success".

Speed convention: the wiki publishes only the speed tier (Medium 60, ...). The engine
spends the tier as game units per 50 ms tick (60 -> 1.2 tiles/s), which is the real
game's conversion (docs/SPEED_UNIT.md, test_economy_speed.RealGameSpeedScaleTest), so
checking that the engine walks at its tier also checks the real tiles/s.
"""

import functools
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data import CARDS as CURATED
from crsim.card_data_all import CARDS as ALL_CARDS, SPAWN_ALL, SPELLS

TOWERS = ("king", "princess")
LEVEL = 11


# -- measurement helpers ------------------------------------------------------------

def _battle(card):
    battle = Battle(decks=((card,) * 8, ("Golem",) * 8))
    battle.sides[0].elixir = 10 ** 6
    battle.sides[1].elixir = 10 ** 6
    return battle


def _new_bodies(battle, before):
    # An attached rider (riders.py: the Ram's rider, Goblin Giant's Spear
    # Goblins) rides its parent and is not one of the card's bodies.
    return [u for u in battle.units if u.id not in before and u.kind not in TOWERS
            and not u.entity.attached]


def _play(battle, side, card, x, y):
    before = {u.id for u in battle.units}
    ok = battle.play_card(side, card, x, y)
    battle.step()
    return ok, _new_bodies(battle, before)


def _spawn(battle, side, card, x, y):
    before = {u.id for u in battle.units}
    battle._spawn(side, card, x, y)
    battle.step()
    return _new_bodies(battle, before)


def _freeze(units):
    for unit in units:
        unit.speed_config.speed = 0
        unit.attack_forbidden = True


def _tower(battle, side, slot):
    return next(u for u in battle.units if u.side == side and getattr(u, "slot", None) == slot)


def _total(unit):
    if unit.dead or unit.hp is None:
        return 0
    return unit.hp.hit_points + (unit.hp.shield or 0)


def _record(battle, victim, ticks):
    """(time_ms, hp lost) for every tick ``victim`` lost hit points."""
    last = _total(victim)
    out = []
    for _ in range(ticks):
        battle.step()
        now = _total(victim)
        if now < last:
            out.append((battle.time_ms, last - now))
        last = now
    return out


def _row(unit):
    return CURATED.get(unit.card) or ALL_CARDS.get(unit.row)


@functools.lru_cache(maxsize=None)
def duel(card, dummy="Golem", spawn=False, dy=2500, ticks=200):
    """One side-0 ``card`` (one body when ``spawn``) against a frozen side-1 dummy.

    Returns (row names of the attacker's bodies, [(time_ms, damage), ...]).
    """
    battle = _battle(card)
    if spawn:
        bodies = _spawn(battle, 0, card, 9000, 13000)
    else:
        ok, bodies = _play(battle, 0, card, 9000, 13000)
        assert ok, card
    target = _spawn(battle, 1, dummy, 9000, 13000 + dy)
    _freeze(target)
    return tuple(u.row for u in bodies), tuple(_record(battle, target[0], ticks))


@functools.lru_cache(maxsize=None)
def vs_tower(card, ticks=400):
    """``card`` played in the right lane against the enemy right princess (not firing)."""
    battle = _battle(card)
    ok, bodies = _play(battle, 0, card, 14500, 14000)
    assert ok, card
    tower = _tower(battle, 1, "right")
    tower.attack_forbidden = True
    return tuple(u.row for u in bodies), tuple(_record(battle, tower, ticks))


@functools.lru_cache(maxsize=None)
def walk_per_tick(card, spawn=False):
    """Game units walked per tick after deploy, far from any enemy."""
    battle = _battle(card)
    if spawn:
        bodies = _spawn(battle, 0, card, 3500, 9000)
    else:
        ok, bodies = _play(battle, 0, card, 3500, 9000)
        assert ok, card
    unit = bodies[0]
    for _ in range(40):
        battle.step()
    x, y = unit.entity.x, unit.entity.y
    for _ in range(20):
        battle.step()
    return ((unit.entity.x - x) ** 2 + (unit.entity.y - y) ** 2) ** 0.5 / 20


@functools.lru_cache(maxsize=None)
def bodies(card, spawn=False):
    """The bodies one play (or one _spawn) of ``card`` makes, as unit objects."""
    battle = _battle(card)
    if spawn:
        return tuple(_spawn(battle, 0, card, 9000, 10000))
    ok, units = _play(battle, 0, card, 9000, 10000)
    assert ok, card
    return tuple(units)


def intervals(events):
    times = [t for t, _ in events]
    return [b - a for a, b in zip(times, times[1:])]


def cost(card):
    return Battle()._cost(card)


class _Audit(unittest.TestCase):
    def assertHits(self, events, damage, interval=None, n=3):
        self.assertGreaterEqual(len(events), n, events)
        self.assertEqual([d for _, d in events[:n]], [damage] * n, events)
        if interval is not None:
            self.assertEqual(intervals(events[:n]), [interval] * (n - 1), events)

    def assertWalks(self, card, tier, spawn=False):
        # Engine convention: tier game units per tick (see module docstring).
        self.assertAlmostEqual(walk_per_tick(card, spawn), tier, delta=tier * 0.05)

    def assertFirstHit(self, unit, real_ms):
        row = _row(unit)
        self.assertEqual(row["hit_speed"] - row["load_time"], real_ms)


# -- cards ------------------------------------------------------------------------

class RagingPrinceAudit(_Audit):
    """Raging Prince (PrinceBuff). Wiki card page (rev 2026-01-24); no level-11 hit
    points or damage are published in the snapshot, so those are not asserted."""

    def test_cost_count_deploy(self):
        self.assertEqual(cost("PrinceBuff"), 5)
        units = bodies("PrinceBuff")
        self.assertEqual(len(units), 1)
        self.assertEqual(_row(units[0])["deploy_time"], 1000)

    def test_hit_speed_1400_and_first_hit_500(self):
        _, events = duel("PrinceBuff")
        self.assertHits(events, bodies("PrinceBuff")[0].damage, interval=1400)
        self.assertFirstHit(bodies("PrinceBuff")[0], 500)

    def test_range_1600_ground_only(self):
        self.assertEqual(_row(bodies("PrinceBuff")[0])["range"], 1600)
        self.assertEqual(duel("PrinceBuff", dummy="LavaHound")[1], ())

    def test_walks_medium_60(self):
        self.assertWalks("PrinceBuff", 60)

    def test_charge_after_three_tiles_doubles_the_hit(self):
        # Wiki: Charge Range 3 tiles, charge speed Very Fast (120); a Prince-family
        # charge hits for twice the damage.
        row = _row(bodies("PrinceBuff")[0])
        self.assertEqual(row["charge_range"] * 10, 3000)
        self.assertEqual(60 * row["charge_speed_multiplier"] // 100, 120)
        battle = _battle("PrinceBuff")
        _play(battle, 0, "PrinceBuff", 3500, 10000)
        tower = _tower(battle, 1, "left")
        tower.attack_forbidden = True
        events = _record(battle, tower, 300)
        damage = bodies("PrinceBuff")[0].damage
        self.assertEqual([d for _, d in events[:2]], [2 * damage, damage])


class RamRiderAudit(_Audit):
    """Ram Rider (card RamRider, row Ram). Cards table / Version History 2026-10-05."""

    def test_cost_hp_damage(self):
        self.assertEqual(cost("RamRider"), 5)
        ram = bodies("RamRider")[0]
        self.assertEqual(ram.hp.maximum, 1766)
        self.assertEqual(ram.damage, 271)  # VH 2026-10-05: 250 -> 271

    def test_hits_buildings_every_1700(self):
        # Cards table attack period 1.7 s (card page 1.8 s, older).
        _, events = vs_tower("RamRider")
        self.assertEqual(intervals(events[1:4]), [1700, 1700])
        self.assertFirstHit(bodies("RamRider")[0], 600)

    def test_targets_buildings_only(self):
        # Re-pinned 2026-12-01 (riders) from (): the Ram still never hits the
        # troop dummy, but its attached rider now throws her 104-damage bola at
        # it (real game: the rider targets troops, Fandom wiki Ram_Rider).
        rows, hits = duel("RamRider")
        self.assertEqual(rows, ("Ram",))
        self.assertTrue(hits)
        self.assertEqual({damage for _, damage in hits}, {104})
        self.assertEqual(_row(bodies("RamRider")[0])["range"], 800)

    def test_walks_medium_60(self):
        self.assertWalks("RamRider", 60)

    def test_charge_hit_is_double(self):
        """real-game mismatch: charge damage, real 2x damage (Cards table 501 at 250
        damage, so ~542 at 271) vs engine 271 (the charged first hit on a tower is
        an ordinary hit)."""
        _, events = vs_tower("RamRider")
        self.assertEqual(events[0][1], 2 * 271)

    # Fixed 2026-12-01 (riders.py, attached riders): was a real-game mismatch.
    def test_rider_body_rides_the_ram(self):
        """real-game mismatch: the Rider (104 damage, 1.1 s, range 5.5, -70% snare
        for 2 s on troops) rides the Ram; engine makes no Rider body at all
        (the Ram row's spawn_character RamRider is never created)."""
        battle = _battle("RamRider")
        _play(battle, 0, "RamRider", 9000, 10000)
        for _ in range(40):
            battle.step()
        rows = [u.row for u in battle.units if u.side == 0 and u.kind not in TOWERS]
        self.assertEqual(len(rows), 2, rows)


class RascalsAudit(_Audit):
    """Rascals: 1 Rascal Boy + 2 Rascal Girls. Card page vars (rev 2026-09-20)."""

    def test_cost_and_formation(self):
        self.assertEqual(cost("Rascals"), 5)
        rows = sorted(u.row for u in bodies("Rascals"))
        self.assertEqual(rows, ["RascalBoy", "RascalGirl", "RascalGirl"])

    def test_boy_hit_points(self):
        # Wiki card page 1868; the engine's 1832 equals the shipped client table
        # (docs/REAL_GAME_STATS.md: wiki-side, low confidence). Pinned, not failed.
        boy = next(u for u in bodies("Rascals") if u.row == "RascalBoy")
        self.assertEqual(boy.hp.maximum, 1832)

    def test_boy_217_every_1500_ground_only(self):
        _, events = duel("RascalBoy", spawn=True)
        self.assertHits(events, 217, interval=1500)
        self.assertEqual(duel("RascalBoy", dummy="LavaHound", spawn=True)[1], ())
        boy = next(u for u in bodies("Rascals") if u.row == "RascalBoy")
        self.assertFirstHit(boy, 400)

    def test_girl_261_hp_125_every_1000_hits_air(self):
        girl = next(u for u in bodies("Rascals") if u.row == "RascalGirl")
        self.assertEqual(girl.hp.maximum, 261)
        self.assertEqual(_row(girl)["range"], 5000)
        self.assertFirstHit(girl, 500)
        _, events = duel("RascalGirl", dummy="LavaHound", spawn=True)
        self.assertHits(events, 125, interval=1000)

    def test_walks_medium_60(self):
        self.assertWalks("Rascals", 60)


class RocketAudit(_Audit):
    """Rocket. Cards table: 1484 damage, 342 to crown towers, radius 2 tiles."""

    def _cast(self, x, y, victim_spawn):
        battle = _battle("Rocket")
        if victim_spawn:
            victim = _spawn(battle, 1, "Golem", x, y)[0]
            _freeze([victim])
        else:
            victim = _tower(battle, 1, "right")
            victim.attack_forbidden = True
        self.assertTrue(battle.play_card(0, "Rocket", x, y))
        return _record(battle, victim, 140)

    def test_cost_radius_damage(self):
        self.assertEqual(cost("Rocket"), 6)
        self.assertEqual(SPELLS["Rocket"]["radius"], 2000)
        self.assertEqual([d for _, d in self._cast(14500, 21000, True)], [1484])

    def test_crown_tower_damage_342(self):
        """real-game mismatch: crown-tower damage, real 342 (-77%) vs engine 371
        (the 2023 spell row's -75% share)."""
        self.assertEqual([d for _, d in self._cast(14500, 25500, False)], [342])


class RocketSiloAudit(_Audit):
    """Rocket Silo (GoblinRocketSilo): 7 elixir building, wiki card page."""

    def test_cost_7(self):
        self.assertEqual(cost("GoblinRocketSilo"), 7)

    @unittest.expectedFailure
    def test_card_places_a_building(self):
        """real-game mismatch: Rocket Silo is in the ladder pool (7 elixir, 12 s
        building firing at the King's Tower); engine has no GoblinRocketSilo row,
        so play_card refuses it."""
        battle = _battle("GoblinRocketSilo")
        ok, units = _play(battle, 0, "GoblinRocketSilo", 9000, 10000)
        self.assertTrue(ok)
        self.assertEqual(len(units), 1)


class RoninAudit(_Audit):
    """Ronin. Cards table / card page (rev 2026-11-08)."""

    def test_body_stats(self):
        ronin = bodies("Ronin", spawn=True)[0]
        self.assertEqual(ronin.hp.maximum, 1779)
        self.assertEqual(ronin.damage, 371)
        self.assertEqual(_row(ronin)["range"], 1200)
        self.assertFirstHit(ronin, 400)
        _, events = duel("Ronin", spawn=True)
        self.assertHits(events, 371, interval=1300)

    def test_walks_fast_90(self):
        self.assertWalks("Ronin", 90, spawn=True)

    def test_costs_5_and_is_playable(self):
        """real-game mismatch: cost, real 5 vs engine 99 (no cost row), so
        play_card refuses the card."""
        self.assertEqual(cost("Ronin"), 5)


class RoyalChefAudit(_Audit):
    """Royal Chef is a tower troop (Cards table 'Tower Troops': 2703 HP, 109 damage,
    1.0 s, range 7.5). The engine models only the Princess tower troop; not a deck
    card, so only its absence from play is pinned."""

    def test_not_a_playable_card(self):
        self.assertEqual(cost("RoyalChef"), 99)


class RoyalDeliveryAudit(_Audit):
    """Royal Delivery. Cards table 384 damage, radius 3 tiles; one Royal Recruit."""

    def _cast(self):
        battle = _battle("RoyalDelivery")
        golem = _spawn(battle, 1, "Golem", 9000, 14000)[0]
        _freeze([golem])
        before = {u.id for u in battle.units}
        self.assertTrue(battle.play_card(0, "RoyalDelivery", 9000, 14000))
        events = _record(battle, golem, 100)
        return events, _new_bodies(battle, before)

    def test_cost_radius_one_recruit(self):
        self.assertEqual(cost("RoyalDelivery"), 3)
        self.assertEqual(SPELLS["RoyalDelivery"]["radius"], 3000)
        _, units = self._cast()
        self.assertEqual([u.row for u in units], ["DeliveryRecruit"])
        recruit = units[0]
        self.assertEqual(recruit.hp.maximum, 547)
        self.assertEqual(recruit.hp.shield_maximum, 240)
        self.assertEqual(recruit.damage, 133)

    def test_landing_damage_384(self):
        """real-game mismatch: damage, real 384 vs engine 437 (2023 row 171 base,
        shipped 150)."""
        events, _ = self._cast()
        self.assertEqual(events[0][1], 384)


class RoyalGhostAudit(_Audit):
    """Royal Ghost. Version History 2026-10-05: 1152 HP, 263 damage."""

    def test_stats(self):
        self.assertEqual(cost("Ghost"), 3)
        ghost = bodies("Ghost")[0]
        self.assertEqual(ghost.hp.maximum, 1152)
        self.assertEqual(_row(ghost)["range"], 1200)
        self.assertFirstHit(ghost, 600)
        _, events = duel("Ghost")
        self.assertHits(events, 263, interval=1800)
        self.assertEqual(duel("Ghost", dummy="LavaHound")[1], ())

    def test_walks_fast_90(self):
        self.assertWalks("Ghost", 90)

    def test_invisible_when_not_attacking(self):
        # Wiki lists "Invisibility Time 2 sec"; the row's BuffWhenNotAttackingTime is
        # 1800 ms. Low confidence (wiki display rounding), so the row is pinned.
        row = _row(bodies("Ghost")[0])
        self.assertEqual(row["buff_when_not_attacking"], "Invisibility")
        self.assertEqual(row["buff_when_not_attacking_time"], 1800)


class RoyalGiantAudit(_Audit):
    """Royal Giant. Cards table 3164 HP, 307 damage, 1.8 s, range 5."""

    def test_stats(self):
        self.assertEqual(cost("RoyalGiant"), 6)
        giant = bodies("RoyalGiant")[0]
        self.assertEqual(giant.hp.maximum, 3164)
        self.assertEqual(_row(giant)["range"], 5000)
        self.assertFirstHit(giant, 900)
        _, events = vs_tower("RoyalGiant")
        self.assertHits(events, 307, interval=1800)
        self.assertEqual(duel("RoyalGiant")[1], ())

    def test_walks_slow_45(self):
        self.assertWalks("RoyalGiant", 45)


class RoyalHogsAudit(_Audit):
    """Royal Hogs: 4 bodies, 837 HP, 74 damage, 1.2 s, range 0.7, Very Fast."""

    def test_stats(self):
        self.assertEqual(cost("RoyalHogs"), 5)
        hogs = bodies("RoyalHogs")
        self.assertEqual([u.hp.maximum for u in hogs], [837] * 4)
        self.assertFirstHit(hogs[0], 400)
        # Row range 750 vs wiki 0.7 tiles: within the 50-unit display rounding.
        self.assertAlmostEqual(_row(hogs[0])["range"], 700, delta=50)
        _, events = vs_tower("RoyalHogs")
        # The hogs now arrive on a line (SummonWidth 3500), so two can land a hit
        # on the same tick and the tower's HP drop is their sum (148 = 2 x 74).
        self.assertIn(74, {d for _, d in events})
        self.assertEqual({d % 74 for _, d in events}, {0})
        self.assertEqual(duel("RoyalHogs")[1], ())
        self.assertEqual(_row(hogs[0])["hit_speed"], 1200)

    def test_walks_very_fast_120(self):
        # One hog alone: the card's line of four converges on one bridge and the
        # bodies push each other, which is not the hog's walking speed.
        self.assertWalks("RoyalHog", 120, spawn=True)


class RoyalRecruitsAudit(_Audit):
    """Royal Recruits: 6 bodies, 547 HP + 240 shield, 133 damage, 1.3 s."""

    def test_stats(self):
        self.assertEqual(cost("RoyalRecruits"), 7)
        recruits = bodies("RoyalRecruits")
        self.assertEqual(len(recruits), 6)
        self.assertEqual({(u.hp.maximum, u.hp.shield_maximum) for u in recruits}, {(547, 240)})
        self.assertEqual(_row(recruits[0])["range"], 1600)
        self.assertFirstHit(recruits[0], 500)
        _, events = duel("Recruit", spawn=True)
        self.assertHits(events, 133, interval=1300)

    def test_walks_medium_60(self):
        # One recruit alone: the card's 14-tile line puts its first body against
        # the arena edge, where it slides along the wall (57 per tick).
        self.assertWalks("Recruit", 60, spawn=True)


class RuneGiantAudit(_Audit):
    """Rune Giant (GiantBuffer). Cards table 2816 HP, 153 damage, 1.5 s."""

    def test_stats(self):
        self.assertEqual(cost("GiantBuffer"), 4)
        giant = bodies("GiantBuffer")[0]
        self.assertEqual(giant.hp.maximum, 2816)
        self.assertFirstHit(giant, 500)
        _, events = vs_tower("GiantBuffer")
        self.assertHits(events, 153, interval=1500)

    def test_walks_medium_60(self):
        self.assertWalks("GiantBuffer", 60)

    def test_targets_buildings_only(self):
        """real-game mismatch: targets, real Buildings vs engine any ground unit
        (it hits a Golem for 153 every 1.5 s; generator drops TargetOnlyBuildings)."""
        self.assertEqual(duel("GiantBuffer")[1], ())


class SantaHogRiderAudit(_Audit):
    """Santa Hog Rider (event card, SuperHogRider). Card page: 1.6 s, first hit 0.6 s,
    Very Fast, buildings; no level-11 hit points / damage in the snapshot."""

    def test_stats(self):
        self.assertEqual(cost("SantaHogRider"), 5)
        rider = bodies("SantaHogRider")[0]
        self.assertFirstHit(rider, 600)
        self.assertEqual(_row(rider)["range"], 800)
        _, events = vs_tower("SantaHogRider")
        self.assertHits(events, rider.damage, interval=1600)
        self.assertEqual(duel("SantaHogRider")[1], ())

    def test_walks_very_fast_120(self):
        self.assertWalks("SantaHogRider", 120)


class SkeletonArmyAudit(_Audit):
    """Skeleton Army: 15 Skeletons, 81 HP, 81 damage, Cards table 1.1 s."""

    def test_stats(self):
        self.assertEqual(cost("SkeletonArmy"), 3)
        skeletons = bodies("SkeletonArmy")
        self.assertEqual(len(skeletons), 15)
        self.assertEqual({u.hp.maximum for u in skeletons}, {81})
        self.assertEqual({u.damage for u in skeletons}, {81})
        self.assertEqual(_row(skeletons[0])["range"], 500)

    def test_walks_fast_90(self):
        self.assertWalks("Skeleton", 90, spawn=True)

    def test_hit_speed_1100(self):
        """real-game mismatch: hit speed, real 1.1 s (load 600) vs engine 1.0 s
        (the curated 2023 Skeleton row in card_data.py shadows the table)."""
        _, events = duel("Skeleton", spawn=True)
        self.assertHits(events, 81, interval=1100)


class SkeletonBarrelAudit(_Audit):
    """Skeleton Barrel. Card page vars: 532 HP, 145 death damage, 7 Skeletons."""

    def test_stats(self):
        self.assertEqual(cost("SkeletonBalloon"), 3)
        barrel = bodies("SkeletonBalloon")[0]
        self.assertEqual(barrel.hp.maximum, 532)
        self.assertTrue(barrel.entity.air)
        self.assertTrue(_row(barrel)["target_only_buildings"])

    def test_walks_fast_90(self):
        self.assertWalks("SkeletonBalloon", 90)

    def _burst(self):
        battle = _battle("SkeletonBalloon")
        _, (barrel,) = _play(battle, 0, "SkeletonBalloon", 9000, 13000)
        golem = _spawn(battle, 1, "Golem", 9000, 15000)[0]
        _freeze([golem])
        for _ in range(25):
            battle.step()
        before = {u.id for u in battle.units}
        barrel.hp.hit_points = 0
        events = _record(battle, golem, 30)
        return events, _new_bodies(battle, before)

    def test_death_drops_seven_skeletons(self):
        _, units = self._burst()
        self.assertEqual([u.row for u in units], ["Skeleton"] * 7)

    @unittest.expectedFailure
    def test_death_damage_145(self):
        """real-game mismatch: death damage, real 145 vs engine 52 (the
        SkeletonContainer row's death_damage is applied unscaled)."""
        events, _ = self._burst()
        self.assertEqual(events[0][1], 145)


class SkeletonDragonsAudit(_Audit):
    """Skeleton Dragons: 2 flying, 560 HP, Cards table 151 damage, 2 s, range 3.5."""

    def test_stats(self):
        self.assertEqual(cost("SkeletonDragons"), 4)
        dragons = bodies("SkeletonDragons")
        self.assertEqual(len(dragons), 2)
        self.assertEqual({u.hp.maximum for u in dragons}, {560})
        self.assertTrue(all(u.entity.air for u in dragons))
        self.assertEqual(_row(dragons[0])["range"], 3500)
        self.assertFirstHit(dragons[0], 400)
        _, events = duel("SkeletonDragon", dummy="LavaHound", spawn=True)
        self.assertHits(events, 151, interval=2000)

    def test_walks_fast_90(self):
        self.assertWalks("SkeletonDragons", 90)


class SkeletonKingAudit(_Audit):
    """Skeleton King. Cards table 2298 HP, 204 damage, 1.6 s; splash 1.3 tiles."""

    def test_stats(self):
        self.assertEqual(cost("SkeletonKing"), 4)
        king = bodies("SkeletonKing")[0]
        self.assertEqual(king.hp.maximum, 2298)
        self.assertEqual(_row(king)["area_damage_radius"], 1300)
        self.assertFirstHit(king, 300)
        _, events = duel("SkeletonKing")
        self.assertHits(events, 204, interval=1600)
        self.assertEqual(duel("SkeletonKing", dummy="LavaHound")[1], ())

    def test_walks_medium_60(self):
        self.assertWalks("SkeletonKing", 60)


class SkeletonsAudit(_Audit):
    """Skeletons: 3 bodies, 81 HP, 81 damage, 1.1 s; summon radius 500 (16.635.8;
    the wiki's 530 from VH 2026-10-05 is superseded, docs/REAL_GAME_STATS.md
    "Skeletons summon radius: decision")."""

    def test_both_spellings_place_one_ring(self):
        """The curated Hog-deck row (card_data.SPAWN["Skeleton"], was 700) and
        the shipped card (SPAWN_ALL["Skeletons"]) place the same formation.
        The value is the shipped table's (test_summon_radius_500 below)."""
        from crsim.card_data import SPAWN
        self.assertEqual(SPAWN["Skeleton"]["radius"], SPAWN_ALL["Skeletons"]["radius"])
        self.assertEqual(SPAWN["Skeleton"]["count"], SPAWN_ALL["Skeletons"]["count"])

    def test_stats(self):
        self.assertEqual(cost("Skeletons"), 1)
        skeletons = bodies("Skeletons")
        self.assertEqual(len(skeletons), 3)
        self.assertEqual({(u.hp.maximum, u.damage) for u in skeletons}, {(81, 81)})

    def test_hit_speed_1100(self):
        """real-game mismatch: hit speed, real 1.1 s vs engine 1.0 s (stale curated
        2023 Skeleton row)."""
        # The card's body row is Skeleton; one body is timed alone.
        self.assertEqual({u.row for u in bodies("Skeletons")}, {"Skeleton"})
        _, events = duel("Skeleton", spawn=True)
        self.assertHits(events, 81, interval=1100)

    def test_summon_radius_500(self):
        """Settled 2026-12-01 (heal-spirit), wiki-side: was an expectedFailure for
        530 (wiki Version History 2026-10-05, "0.74 -> 0.53 tiles"). That entry
        was superseded by the 2026-10-19 mid-season fix and the live data 16.635.8
        (served since 2026-11-03, after both) places the three Skeletons on radius
        500: the 16.635.8 recordings pin it tick-exact (29 pins in
        test_hero_split_recording, test_lavahound_damage, test_movement_first_step,
        test_projectile_matrix, test_stress_matrix and real_ladder move at 530).
        docs/REAL_GAME_STATS.md "Skeletons summon radius: decision"."""
        self.assertEqual(SPAWN_ALL["Skeletons"]["radius"], 500)


class SparkyAudit(_Audit):
    """Sparky (ZapMachine). Cards table 1451 HP, 1331 damage, 4 s; splash 1.8."""

    def test_stats(self):
        self.assertEqual(cost("ZapMachine"), 6)
        sparky = bodies("ZapMachine")[0]
        self.assertEqual(sparky.hp.maximum, 1451)
        self.assertEqual(_row(sparky)["range"], 5000)
        self.assertFirstHit(sparky, 1000)
        _, events = duel("ZapMachine")
        self.assertHits(events, 1331, interval=4000)
        self.assertEqual(duel("ZapMachine", dummy="LavaHound")[1], ())

    def test_walks_slow_45(self):
        self.assertWalks("ZapMachine", 45)


class SpearGoblinsAudit(_Audit):
    """Spear Goblins: 3 bodies, 133 HP, 81 damage, 1.6 s, range 5, air & ground."""

    def test_stats(self):
        self.assertEqual(cost("SpearGoblins"), 2)
        goblins = bodies("SpearGoblins")
        self.assertEqual(len(goblins), 3)
        self.assertEqual({u.hp.maximum for u in goblins}, {133})
        self.assertEqual(_row(goblins[0])["range"], 5000)
        self.assertFirstHit(goblins[0], 500)
        _, events = duel("SpearGoblin", dummy="LavaHound", spawn=True)
        self.assertHits(events, 81, interval=1600)

    def test_walks_very_fast_120(self):
        self.assertWalks("SpearGoblins", 120)


class SpiritEmpressAudit(_Audit):
    """Spirit Empress (MergeMaiden). Cards table 1121 HP, 320 damage (ground form)."""

    def test_cost_and_form_rows(self):
        self.assertEqual(cost("MergeMaiden"), 6)
        ground = bodies("MergeMaiden_Normal", spawn=True)[0]
        self.assertEqual((ground.hp.maximum, ground.damage), (1121, 320))
        air = bodies("MergeMaiden_Mounted", spawn=True)[0]
        self.assertEqual(air.hp.maximum, 1121)
        self.assertTrue(air.entity.air)

    def test_card_places_a_body(self):
        """real-game mismatch: Spirit Empress is a troop; engine lists MergeMaiden as a
        spell card, so play_card pays 6 elixir and places nothing."""
        battle = _battle("MergeMaiden")
        before = {u.id for u in battle.units}
        self.assertTrue(battle.play_card(0, "MergeMaiden", 9000, 13000))
        for _ in range(30):
            battle.step()
        self.assertEqual(len(_new_bodies(battle, before)), 1)


class SuperArchersAudit(_Audit):
    """Super Archers (event card). Card page: 2 bodies, 2 s, first hit 0.5 s, range 5,
    piercing arrow 10 tiles; no level-11 damage in the snapshot."""

    def test_formation_and_timing(self):
        self.assertEqual(cost("SuperArcher"), 3)
        archers = bodies("SuperArcher")
        self.assertEqual(len(archers), 2)
        self.assertEqual(_row(archers[0])["hit_speed"], 2000)
        self.assertFirstHit(archers[0], 500)

    def test_walks_medium_60(self):
        self.assertWalks("SuperArcher", 60)

    def test_arrow_deals_damage(self):
        """Super Archers' arrows deal damage. Was a mismatch (SuperArcherChargeArrow has
        no damage); fixed 2026-12-01: the arrow carries SuperArcherChargePull, whose
        SuperArcherTornado buff burns (Battle._attach_following_area)."""
        _, events = duel("SuperArcher")
        self.assertTrue(events)


class SuperIceGolemAudit(_Audit):
    """Super Ice Golem (event card). Card page: 2.5 s, first hit 1 s, Very Slow,
    range 0.75, buildings."""

    def test_stats(self):
        self.assertEqual(cost("SuperIceGolemite"), 4)
        golem = bodies("SuperIceGolemite")[0]
        self.assertEqual(_row(golem)["range"], 750)
        self.assertFirstHit(golem, 1000)
        self.assertTrue(_row(golem)["target_only_buildings"])
        _, events = vs_tower("SuperIceGolemite", ticks=500)
        self.assertHits(events, golem.damage, interval=2500, n=2)

    def test_walks_very_slow_30(self):
        self.assertWalks("SuperIceGolemite", 30)


if __name__ == "__main__":
    unittest.main()
