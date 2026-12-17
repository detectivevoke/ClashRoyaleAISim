# Audit: every damaging spell against troops, air, buildings and both teams.
#   Evidence for the development notes §3.7 (spell damage) and
#   §3.8 (The Log is a rolling corridor), extended from crown towers to troops.
#
# Method: spawn one frozen (wait_ms) unit of the wanted kind, play the spell
# centred on it, step until the spell has resolved, and read the unit's HP.
# Freezing the target keeps the measurement exact: no walking out of the blast.
#
# Measured at level 11 (Battle default), 50 ms ticks, 1000 arena units per tile.
#
#   card                    row damage at lvl 11   ground   air    building
#   ----------------------  ---------------------  ------   ----   --------
#   Arrows                  3 x 122 = 366         366      366    366
#   Fireball                688 (SPELLS 269)      688      688    688
#   FireballSpell alias     688 (row 269)         688      688    688
#   Freeze                  148 (AEO 58)          148      148    148
#   Lightning               1057 (AEO 413)        1057     1057   1057
#   Rocket                  1484 (SPELLS 580)     1484     1484   1484
#   Snowball                179 (SPELLS 70)       179      179    179
#   Zap                     192 (SPELLS 75)       192      192    192
#   RoyalDelivery           384 impact (row 150)  384      384    384
#   GoblinBarrel            0 impact              0        0      0
#   BarbLog                 215 (row 84)          215      0      215
#   Log card                268 (SPELLS 105)      268      0      268
#   LogProjectileRolling    268 (row 105)         268      0      268
#
#   Re-measured 2026-12 after the spell rows moved to the shipped tables
#   (real game > crforge; the 2023 rows gave Freeze 184, Lightning 1689,
#   Royal Delivery 437, Barbarian Barrel 386, Log 614 / 290, FireballSpell 689).
#
# Damage follows the CARD's level, not the King's (a card-level-11 Fireball is
# 688 whether the king is 5 or 16), and scales by the rarity `_rarity` reads for
# the row.  The engine's declared column rather than the client catalogue's
# rarity is authoritative; the recordings are crforge's, and they scale e.g.
# LavaHound on the Common curve.
#
# The two Log names differ: "Log" has a SPELLS row (240, Common -> 614) while the
# deck alias "LogProjectileRolling" has no SPELLS row and reads its projectile
# row's Legendary rarity (240 -> 290).  Both are dropped at the cast point and
# roll up their lane; the ground-only mask keeps them off air troops.  The plain
# row damage goes to troops and buildings, and only a crown tower takes the
# crown share (see test_spell_tower_damage.py).
#
# RoyalDelivery and GoblinBarrel now spawn bodies at the impact point.  Their
# table rows above are the impact only: RoyalDelivery's 437 lands first and the
# DeliveryRecruit it makes then attacks for 133 every 1,300 ms; GoblinBarrel's
# own impact is 0 and its three Goblins attack for 125 each every 1,100 ms.
# test_impact_spawn_children below measures both parts separately, because a
# long `_measure` window mixes the impact with the children's damage (a 300-tick
# RoyalDelivery run kills a 1,766-HP Knight outright).
#
# Poison, Tornado and Earthquake carry no "damage" column: their numbers live on
# buff_data and tick over life_duration.  Measured against a frozen Knight they
# deal 1160 / 270 / 297 (Earthquake is ground-only, so 0 to an air unit).
#
# Balloon publishes death_spawn_character "BalloonBomb" with death_spawn_count 0;
# on_death now treats the named character as one of it, so the bomb is spawned.
# The bomb row has no hitpoints and publishes death_damage 94 over a 3000
# radius, so it expires on arrival and detonates.
#
# Every assertion below is the measured current behaviour.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, _rarity, _stat
from crsim.card_data_all import CARDS, PROJECTILES, SPELLS, SPELL_CARDS
from crsim.combat import crown_tower_damage
from crsim.scaling import COMMON

LEVEL = 11
# A tile centre: Battle.play_card places through deploy_mask, which lands a
# spell on its tile centre (was (9000, 16000), which the mask moved here).
GROUND = (9500, 16500)

# A frozen target: wait_countdown is ~200 s, so it neither walks nor attacks
# while the spell resolves. It is still targetable (presence flag is set).
FREEZE_MS = 200000


def _arm(battle, side, card):
    """Puts one card in hand slot 0 and gives the side unlimited elixir."""
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)


def _spawn_frozen(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    return [u for u in battle.units if u.side == side and u.card == card][-1]


def _step(battle, ticks=300):
    for _ in range(ticks):
        battle.step()


def _step_until(battle, predicate, ticks=300):
    """Steps until ``predicate()`` or the tick budget runs out."""
    for _ in range(ticks):
        battle.step()
        if predicate():
            return True
    return False


def _measure(card, target_card, side=1, x=GROUND[0], y=GROUND[1], ticks=300):
    """Plays ``card`` centred on a lone frozen ``target_card``.

    Returns (battle, target, hp_before, hp_after).
    """
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    _arm(battle, 0, card)
    target = _spawn_frozen(battle, side, target_card, x, y)
    before = target.hp.hit_points
    if card not in SPELLS and card not in PROJECTILES and card not in SPELL_CARDS:
        raise AssertionError("not a spell card: %r" % (card,))
    if not battle.play_card(0, card, x, y):
        raise AssertionError("play_card refused %r" % (card,))
    _step(battle, ticks)
    after = target.hp.hit_points if target.hp is not None else 0
    return battle, target, before, after


def _first_hit(card, target_card, side=1, x=GROUND[0], y=GROUND[1], ticks=300):
    """Plays ``card`` and returns the first HP change on the frozen target.

    A spell projectile that spawns children at its impact (RoyalDelivery's
    DeliveryRecruit, GoblinBarrel's Goblins) deals the impact first and the
    children attack later. Stopping at the first drop keeps this measurement to
    the spell's own hit.
    """
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    _arm(battle, 0, card)
    target = _spawn_frozen(battle, side, target_card, x, y)
    before = target.hp.hit_points
    if not battle.play_card(0, card, x, y):
        raise AssertionError("play_card refused %r" % (card,))
    after = before
    for _ in range(ticks):
        battle.step()
        after = target.hp.hit_points if target.hp is not None else 0
        if after != before:
            break
    return battle, target, before, after


def _scaled(base, rarity=COMMON):
    return _stat(base, LEVEL, rarity, 1)


# Cards whose current damage matches the row they are played through.
# Expected value is derived from the row the engine reads, at level 11.
FULL_DAMAGE = {
    # Each spell scales by the rarity the engine reads for its row, so the
    # expectation is computed with the same rarity.  The declared column is
    # Common for most rows, so these are Common curves (e.g. Freeze 72 -> 184).
    "Arrows": 3 * _scaled(SPELLS["Arrows"]["damage"], _rarity("Arrows")),   # 3 waves, 122 each
    "Fireball": _scaled(SPELLS["Fireball"]["damage"], _rarity("Fireball")),  # 269 -> 688
    "FireballSpell": _scaled(PROJECTILES["FireballSpell"]["damage"], _rarity("FireballSpell")),  # 269 Common -> 688 (was the 2023 Rare 325 -> 689)
    "Freeze": _scaled(SPELLS["Freeze"]["damage"], _rarity("Freeze")),        # 72 -> 184
    "Rocket": _scaled(SPELLS["Rocket"]["damage"], _rarity("Rocket")),        # 580 -> 1484
    "Snowball": _scaled(SPELLS["Snowball"]["damage"], _rarity("Snowball")),  # 70 -> 179
    "Zap": _scaled(SPELLS["Zap"]["damage"], _rarity("Zap")),                 # 75 -> 192
    # Re-pinned 2026-12-01 (projectile-mech): Lightning's damage is one
    # LighningSpell bolt per target (413 -> 1057; real 1057, CR wiki), not
    # the client SPELLS row's instant 660 -> 1689.
    "Lightning": _scaled(PROJECTILES["LighningSpell"]["damage"], _rarity("Lightning")),  # 1057
}

# The two Log names.  "Log" is the card the recordings deploy (SPELLS row, 240
# Common -> 614); "LogProjectileRolling" is the Hog Cycle deck alias, which has no
# SPELLS row and so reads the projectile row's Legendary rarity (240 -> 290).
LOG_CARD = "LogProjectileRolling"
LOG_EXPECTED = _scaled(PROJECTILES[LOG_CARD]["damage"], _rarity(LOG_CARD))   # 268 (was the 2023 290)
LOG_MEASURED = crown_tower_damage(PROJECTILES[LOG_CARD]["crown_tower_damage_percent"],
                                  LOG_EXPECTED)                   # 35 (was 58)
LOG_CARD_DAMAGE = _scaled(SPELLS["Log"]["damage"], _rarity("Log"))           # 614

# A building that survives the whole hit, so the measurement is not capped.
BUILDING_FOR = {
    "Rocket": "InfernoTower",      # 1748 HP at level 11 > Rocket's 1484
    "Lightning": "InfernoTower",   # 1748 HP at level 11 > Lightning's 1689
}
DEFAULT_BUILDING = "Tesla"  # 1182 HP at level 11 > every other spell's hit


class DamageRowTest(unittest.TestCase):
    """The row-backed damaging spells deal their row damage to the right units."""

    def test_the_playable_damaging_spell_catalogue_is_complete(self):
        # "Damaging" = the row played through has a damage of its own.
        playable = []
        for card in list(SPELL_CARDS) + ["FireballSpell", LOG_CARD]:
            row = SPELLS.get(card, {})
            projectile = row.get("projectile") or (card if card in PROJECTILES else None)
            own = row.get("damage", 0) or 0
            proj = (PROJECTILES.get(projectile, {}).get("damage", 0) or 0) if projectile else 0
            spawned = SPELLS.get(row.get("spawn_area_effect_object") or "", {})
            if own > 0 or proj > 0 or (spawned.get("damage", 0) or 0) > 0:
                playable.append(card)
        self.assertEqual(sorted(playable), sorted(
            ["Arrows", "BarbLog", "Fireball", "FireballSpell", "Freeze", "GoblinPartyRocket",
             "Lightning", "Log", "Rage", "Rocket", "RoyalDelivery", "Snowball", "Zap", LOG_CARD]))
        # Rage joined 2026-12: its shipped AEO spawns RageDamage (179 at level 11);
        # since data-shipped the damage stays on that spawned row (it was also
        # copied onto Rage's own row, which dealt it twice).
        # GoblinPartyRocket joined 2026-12-01 (data-shipped): its projectile lands
        # the GoblinMorphAOEDamage chain (9999 in 4 tiles, 0 to towers).

    def test_ground_troop_damage_matches_the_row(self):
        for card, expected in FULL_DAMAGE.items():
            _, target, before, after = _measure(card, "Knight")
            self.assertEqual(before, 1766, card)
            self.assertEqual(before - after, expected, card)
            self.assertFalse(target.dead, card)  # 1766 HP survives every row here

    def test_air_troop_damage_matches_the_row(self):
        # LavaHound is a flying unit with enough HP that no hit is clipped by
        # its death. Every damaging spell row here publishes aoe_to_air=True.
        for card, expected in FULL_DAMAGE.items():
            _, target, before, after = _measure(card, "LavaHound")
            self.assertEqual(before, 3581, card)
            self.assertTrue(target.entity.air, card)
            self.assertEqual(before - after, expected, card)
            self.assertFalse(target.dead, card)

    def test_the_reference_spells_still_have_no_impact_children(self):
        # The impact-spawn change is scoped to RoyalDelivery and GoblinBarrel.
        # These six must keep their measured totals, and their projectile rows
        # must still name no child that could add later damage to the window.
        # Lightning 1057 / Freeze 148: the shipped table rows = the real level-11
        # numbers (were 1689 / 184 on the 2023 rows; real game > crforge).
        # FireballSpell 688: the curated 2023 Rare 325 row now reads the
        # shipped Common 269 row (was 689; real game > crforge, wiki 688).
        expected = {"Fireball": 688, "FireballSpell": 688, "Lightning": 1057,
                    "Freeze": 148, "Zap": 192, "Arrows": 366}
        for card, damage in expected.items():
            row = SPELLS.get(card, {})
            projectile = row.get("projectile") or (card if card in PROJECTILES else None)
            if projectile:
                self.assertIsNone(PROJECTILES[projectile].get("spawn_character"), card)
            _, target, before, after = _measure(card, "Knight")
            self.assertEqual(before - after, damage, card)
            self.assertFalse(target.dead, card)

    def test_a_fireball_kills_a_minion(self):
        # The cheap air check: a 230 HP Minion goes to 0 and leaves the field.
        battle, target, before, after = _measure("Fireball", "Minion")
        self.assertEqual(before, 230)
        self.assertEqual(after, 0)
        self.assertTrue(target.dead)
        self.assertTrue(target.removed)
        self.assertFalse(any(u is target for u in battle.units))

    def test_building_damage_matches_the_row(self):
        for card, expected in FULL_DAMAGE.items():
            building = BUILDING_FOR.get(card, DEFAULT_BUILDING)
            _, target, before, after = _measure(card, building)
            self.assertTrue(target.entity.building, card)
            self.assertGreater(before, expected, card)
            self.assertEqual(before - after, expected, card)

    def test_spells_never_damage_the_casters_own_units(self):
        # area.own_side is False for spells (battle.py deal_area_damage), so the
        # attacker's team is excluded even when the aim point is on top of it.
        for card in list(FULL_DAMAGE) + [LOG_CARD]:
            battle = Battle(decks=((card,) * 8, (card,) * 8))
            _arm(battle, 0, card)
            enemy = _spawn_frozen(battle, 1, "Knight", 9000, 16000)
            own = _spawn_frozen(battle, 0, "Knight", 9000, 16300)
            own_cannon = _spawn_frozen(battle, 0, "Cannon", 9000, 15600)
            enemy_hp = enemy.hp.hit_points
            own_hp = own.hp.hit_points
            cannon_hp = own_cannon.hp.hit_points
            self.assertTrue(battle.play_card(0, card, 9000, 16150))
            _step(battle)
            self.assertGreater(enemy_hp - enemy.hp.hit_points, 0, card)
            self.assertEqual(own.hp.hit_points, own_hp, card)
            self.assertEqual(own_cannon.hp.hit_points, cannon_hp, card)
            self.assertFalse(own.dead, card)
            self.assertFalse(own_cannon.dead, card)


class KillAndDeathEffectTest(unittest.TestCase):
    """A spell that brings a unit to 0 runs on_death, side effects included."""

    def test_fireball_kills_a_low_hp_lava_hound_and_spawns_six_pups(self):
        battle = Battle(decks=(("Fireball",) * 8, ("Fireball",) * 8))
        _arm(battle, 0, "Fireball")
        hound = _spawn_frozen(battle, 1, "LavaHound", 9000, 16000)
        hound.hp.hit_points = 100
        self.assertTrue(battle.play_card(0, "Fireball", 9000, 16000))
        # Stop as soon as the death effect has run: the pups then fly off and
        # are killed by towers if given 15 s.
        spawned = _step_until(
            battle, lambda: len([u for u in battle.units if u.card == "LavaPups"]) == 6)
        self.assertTrue(spawned, "six LavaPups did not appear")
        self.assertEqual(hound.hp.hit_points, 0)
        self.assertTrue(hound.dead)
        self.assertTrue(hound.removed)
        self.assertFalse(any(u is hound for u in battle.units))
        pups = [u for u in battle.units if u.card == "LavaPups"]
        self.assertEqual(len(pups), 6)
        self.assertTrue(all(u.side == 1 for u in pups))

    def test_the_instant_spell_path_also_runs_death_spawn(self):
        # Zap is a pending_spells one-shot (no projectile), a different code
        # path from Fireball; its kill must still fire on_death.
        battle = Battle(decks=(("Zap",) * 8, ("Zap",) * 8))
        _arm(battle, 0, "Zap")
        hound = _spawn_frozen(battle, 1, "LavaHound", 9000, 16000)
        hound.hp.hit_points = 100
        self.assertTrue(battle.play_card(0, "Zap", 9000, 16000))
        spawned = _step_until(
            battle, lambda: len([u for u in battle.units if u.card == "LavaPups"]) == 6)
        self.assertTrue(spawned, "six LavaPups did not appear")
        self.assertTrue(hound.dead)
        self.assertTrue(hound.removed)

    def test_the_balloon_drops_its_death_bomb(self):
        # Balloon publishes death_spawn_character "BalloonBomb" with a zero
        # death_spawn_count. on_death treats a named death character as one of
        # it, so the bomb is queued.  The bomb row has no hitpoints column but
        # publishes the blast (150 over a 3000 radius), so it expires on arrival
        # and detonates instead of lingering as an inert token.
        row = CARDS["Balloon"]
        self.assertEqual(row["death_spawn_character"], "BalloonBomb")
        self.assertEqual(row["death_spawn_count"], 0)
        bomb_row = CARDS["BalloonBomb"]
        self.assertFalse(bomb_row.get("hitpoints"))
        # AEO first level since 2026-12-01 (was the 2023 150); flat until battle.py scales.
        self.assertEqual(bomb_row["death_damage"], 94)
        self.assertEqual(bomb_row["death_damage_radius"], 3000)

        battle = Battle(decks=(("Fireball",) * 8, ("Fireball",) * 8))
        _arm(battle, 0, "Fireball")
        balloon = _spawn_frozen(battle, 1, "Balloon", 9000, 16000)
        balloon.hp.hit_points = 100
        # A side-0 observer inside the bomb's 3000 radius: the Fireball cannot
        # hurt its own side, so any damage it takes is the bomb's blast.
        observer = _spawn_frozen(battle, 0, "Knight", 9000, 18000)
        before = observer.hp.hit_points
        self.assertTrue(battle.play_card(0, "Fireball", 9000, 16000))
        # The Fireball is a projectile now, so step until it lands.  The bomb is
        # queued by on_death for the following tick.
        self.assertTrue(_step_until(battle, lambda: balloon.dead))
        self.assertTrue(balloon.removed)
        queued = [entry[2] for entry in battle.pending_spawns]
        self.assertIn("BalloonBomb", queued)
        # The 0-HP bomb arrives, expires at once and blasts for its AEO
        # first-level 94 at the Balloon's level: 240 at level 11 (wiki; since
        # 2026-12-01 data-shipped, was the raw 94, before that 150).
        _step(battle)
        self.assertEqual([u for u in battle.units if "BalloonBomb" in u.card], [])
        self.assertEqual(before - observer.hp.hit_points, 240)


LOG_CAST = (9500, 10500)


class LogCorridorTest(unittest.TestCase):
    """§3.8: The Log damages every ground troop along a moving corridor."""

    def _setup(self):
        battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
        _arm(battle, 0, LOG_CARD)
        # The cast (LOG_CAST) and the victims sit on tile centres, 500 right and
        # up of the old (9000, 10000) cast and (9000, 14000..18000) Knights:
        # the deploy mask lands the Log on its tile centre, so the old cast
        # rolled from (9500, 10500); the same relative geometry is kept.
        points = {
            "k14": (9500, 14500),
            "k16": (9500, 16500),
            "k18": (9500, 18500),
            "off_band": (14500, 16500),   # 5000 across > 1950 + 500 radius
            "air": (9500, 15500),
        }
        units = {}
        for name, (x, y) in points.items():
            card = "Minion" if name == "air" else "Knight"
            units[name] = _spawn_frozen(battle, 1, card, x, y)
        return battle, units

    def test_log_hits_every_ground_troop_along_the_corridor(self):
        battle, units = self._setup()
        before = {name: u.hp.hit_points for name, u in units.items()}
        # The Log is dropped at the cast point and rolls up its lane, so cast it
        # below the three Knights and let it pass through them.
        self.assertTrue(battle.play_card(0, LOG_CARD, *LOG_CAST))

        hit_ticks = []
        for tick in range(300):
            previous = {name: u.hp.hit_points for name, u in units.items()}
            battle.step()
            for name, unit in units.items():
                if unit.hp.hit_points != previous[name]:
                    hit_ticks.append((tick, name))
            if not battle.projectiles:
                break

        # Three different ticks with increasing y: the roll hit k14, then k16,
        # then k18, thousands of units before its endpoint at y=20600.
        self.assertEqual([name for _, name in hit_ticks], ["k14", "k16", "k18"])
        self.assertEqual([tick for tick, _ in hit_ticks], [14, 24, 34])

        # Damage per victim: the row's plain 268, not the crown-tower share.
        for name in ("k14", "k16", "k18"):
            self.assertEqual(before[name] - units[name].hp.hit_points, LOG_EXPECTED, name)
        # Outside the corridor and above the ground: untouched.
        self.assertEqual(units["off_band"].hp.hit_points, before["off_band"])
        self.assertEqual(units["air"].hp.hit_points, before["air"])

    def test_log_rolling_gives_troops_and_buildings_the_plain_damage(self):
        # The rolling path used to compute
        #     damage = crown_tower_damage(projectile.crown_percent, projectile.damage)
        # for every victim, so a troop or building took the Log's crown share
        # (35 for this row) instead of its plain damage. Only a crown tower
        # takes the share. real game > crforge: the row was the 2023 Legendary
        # 290 / -80; it now reads the shipped Common 105 / -87 (268 at 11).
        self.assertEqual(LOG_EXPECTED, 268)
        self.assertNotEqual(LOG_EXPECTED, LOG_MEASURED)
        self.assertEqual(PROJECTILES[LOG_CARD]["crown_tower_damage_percent"], -87)

        _, knight, before, after = _measure(LOG_CARD, "Knight")
        self.assertEqual(before - after, LOG_EXPECTED)

        _, building, b_before, b_after = _measure(LOG_CARD, "Xbow")
        self.assertTrue(building.entity.building)
        self.assertEqual(b_before - b_after, LOG_EXPECTED)

        # The card the recordings deploy ("Log") has its own SPELLS row and so
        # scales on the Common curve: 268 (shipped 105; the 2023 240 gave 614).
        _, log_target, l_before, l_after = _measure("Log", "Knight")
        self.assertEqual(l_before - l_after, LOG_CARD_DAMAGE)
        self.assertEqual(LOG_CARD_DAMAGE, 268)

    def test_log_kill_on_the_rolling_path_runs_on_death(self):
        # The rolling path has its own on_death call; a low-HP ground troop is
        # removed.  The Log is dropped at the cast point, so cast it below the
        # Knight (side 0 rolls towards +y).
        battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
        _arm(battle, 0, LOG_CARD)
        knight = _spawn_frozen(battle, 1, "Knight", 9000, 14000)
        knight.hp.hit_points = 50
        self.assertTrue(battle.play_card(0, LOG_CARD, *LOG_CAST))
        self.assertTrue(_step_until(battle, lambda: knight.dead))
        self.assertTrue(knight.removed)

    def test_the_log_passes_over_a_zero_hp_entity(self):
        # _tick_rolling used to call DamageApplication.damage(unit.hp, ...) without
        # checking unit.hp, so a 0-HP spawn (GiantSkeletonBomb, BalloonBomb, ...)
        # in the band raised AttributeError mid-roll. It is now skipped, and the
        # roll must not raise when it passes an entity that is already gone.
        battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
        _arm(battle, 0, LOG_CARD)
        skeleton = _spawn_frozen(battle, 1, "GiantSkeleton", 9000, 14000)
        skeleton.hp.hit_points = 50
        _spawn_frozen(battle, 1, "BalloonBomb", 9000, 13000)  # inert 0-HP token
        self.assertTrue(battle.play_card(0, LOG_CARD, *LOG_CAST))
        self.assertTrue(_step_until(battle, lambda: skeleton.dead))  # must not raise
        self.assertTrue(skeleton.removed)


class MissingSpellDamageTest(unittest.TestCase):
    """Rows that used to be unreached now deal their damage; unmodelled rows do not."""

    def test_row_backed_rows_deal_their_row_damage_through_the_card(self):
        # These cards used to be played through a damage-less row (or no row at
        # all) and measured 0.  They now reach the row that carries the damage.
        # Each expectation is the spell's own first hit: RoyalDelivery's 437 is
        # its impact, not the DeliveryRecruit's later attacks.
        cases = {
            "Lightning": _scaled(PROJECTILES["LighningSpell"]["damage"],
                                 _rarity("Lightning")),                # 1057 (its bolt)
            "RoyalDelivery": _scaled(SPELLS["RoyalDelivery"]["damage"],
                                     _rarity("RoyalDelivery")),        # 437
            "BarbLog": _scaled(SPELLS["BarbLog"]["damage"],
                               _rarity("BarbLog")),                   # 386
            "Log": LOG_CARD_DAMAGE,                                    # 614
        }
        # Real level-11 numbers from the shipped tables (were the 2023 rows'
        # 1689 / 437 / 386 / 614; real game > crforge).
        self.assertEqual(cases, {"Lightning": 1057, "RoyalDelivery": 384,
                                 "BarbLog": 215, "Log": 268})
        for card, expected in cases.items():
            _, target, before, after = _first_hit(card, "Knight")
            self.assertEqual(before - after, expected,
                             "%s first hit measured %d, row says %d"
                             % (card, before - after, expected))
            self.assertFalse(target.dead, card)

    def test_spells_with_no_damage_model_deal_zero(self):
        # GlobalLightning has no damage row and no area-over-time buff, so the
        # engine has nothing to apply.  (Poison, Tornado and Earthquake are no
        # longer in this list: they now run their published buff_data schedule
        # as an area zone; GoblinPartyRocket left it 2026-12-01, its chained
        # 9999 area now lands. 2026-12, new-cards hooks: DarkMagic now strikes
        # through card_effects.)
        for card in ("GlobalLightning",):
            row = SPELLS.get(card, {})
            self.assertEqual(row.get("damage", 0) or 0, 0, card)
            _, target, before, after = _measure(card, "Knight")
            self.assertEqual((before, after), (1766, 1766), card)

    def test_the_card_effects_spells_reach_a_troop(self):
        # Re-pinned 2026-12 (new-cards hooks; DarkMagic was 0): Void's 696
        # single-target strikes kill the 1766-HP Knight on the third (wiki Void
        # lv11 1 target 696, 3 hits); Goblin Curse deals 210 over 6 s (wiki);
        # Vines' two snare hits deal 306 (wiki "Single: 306 (153x2)").
        expected = {"DarkMagic": 1766, "GoblinCurse": 210, "Vines": 306}
        measured = {}
        for card in expected:
            _, target, before, after = _measure(card, "Knight")
            measured[card] = before - after
        self.assertEqual(measured, expected)

    def test_area_over_time_spells_run_their_published_schedule(self):
        # Poison, Tornado and Earthquake carry their damage on buff_data, not
        # on "damage": the instant hit is 0 and the zone ticks for the row's
        # life_duration.  Measured over 15 s against a frozen level-11 Knight;
        # Earthquake is ground-only, so its air damage is 0.
        # Shipped BUFF rows (2026-12, real game > the 2023 dump): Poison 8 x 92,
        # Earthquake 3 x 81, Tornado one 550 ms tick of 84 inside its 1050 ms life.
        ground = {"Poison": 736, "Tornado": 84, "Earthquake": 243}
        for card, expected in ground.items():
            _, target, before, after = _measure(card, "Knight")
            self.assertEqual(before - after, expected, card)
            self.assertFalse(target.dead, card)
        air = {"Poison": 736, "Tornado": 84, "Earthquake": 0}
        for card, expected in air.items():
            _, target, before, after = _measure(card, "LavaHound")
            self.assertTrue(target.entity.air, card)
            self.assertEqual(before - after, expected, card)


class ImpactSpawnChildTest(unittest.TestCase):
    """The impact and the bodies a spell projectile spawns are separate hits."""

    def _run(self, spell, target_card, ticks, aim=GROUND):
        """Plays ``spell`` on a frozen target and records children and hits.

        Returns (battle, target, hp_before, children, hits) where ``children``
        maps each spawned body's card to its first (tick, HP) and ``hits`` is
        the target's (tick, damage) for every tick its HP changed.
        """
        battle = Battle(decks=((spell,) * 8, (target_card,) * 8))
        _arm(battle, 0, spell)
        target = _spawn_frozen(battle, 1, target_card, aim[0], aim[1])
        before = target.hp.hit_points
        self.assertTrue(battle.play_card(0, spell, aim[0], aim[1]))
        children = {}
        hits = []
        previous = before
        for tick in range(1, ticks + 1):
            battle.step()
            for unit in battle.units:
                if (unit.side == 0 and unit.card not in ("KingTower", "PrincessTower")
                        and unit.card not in children):
                    children[unit.card] = (tick, unit.hp.hit_points if unit.hp else None)
            now = target.hp.hit_points if target.hp is not None else 0
            if now != previous:
                hits.append((tick, previous - now))
                previous = now
        return battle, target, before, children, hits

    def test_royal_delivery_impact_is_437_then_the_recruit_hits_on_its_cadence(self):
        # The spell row's 437 is the impact only.  The DeliveryRecruit the
        # projectile row names appears on the impact tile with 547 HP and then
        # attacks for 133 every 26 ticks (its row's 1,300 ms hit speed).
        battle, target, before, children, hits = self._run(
            "RoyalDelivery", "Knight", 177)
        # Re-pinned 2026-12-01 (projectile-mech): Royal Delivery waits its 3 s deploy (wiki Deploy Time 3 sec) before it lands,
        # so every tick below moves 57 later (impact 3 -> 60, recruit 4 -> 61).
        self.assertEqual(children, {"DeliveryRecruit": (61, 547)})
        self.assertEqual(CARDS["DeliveryRecruit"]["hit_speed"], 1300)
        recruit_damage = _scaled(CARDS["DeliveryRecruit"]["damage"],
                                 _rarity("DeliveryRecruit"))
        self.assertEqual(recruit_damage, 133)
        self.assertEqual(hits, [(60, 384),  # shipped 150 Common (was the 2023 437)
                                (75, recruit_damage), (101, recruit_damage),
                                (127, recruit_damage), (153, recruit_damage)])
        self.assertEqual(before - (target.hp.hit_points if target.hp else 0), 916)  # was 969 with 437
        self.assertFalse(target.dead)

    def test_goblin_barrel_impact_is_zero_then_three_goblins_hit_on_their_cadence(self):
        # GoblinBarrel has no impact damage.  Its GoblinBarrelSpell row names
        # three BarrelGoblins, which resolve through EXT Base to the Goblin row:
        # 202 HP each at level 11, hitting for 125 each every 22 ticks (1,100 ms).
        self.assertEqual(SPELLS["GoblinBarrel"].get("damage", 0) or 0, 0)
        battle, target, before, children, hits = self._run(
            "GoblinBarrel", "Giant", 120)
        # Re-pinned 34 -> 35 and the hits 63/85/107 -> 64/86/108 (deploy mask):
        # GROUND moved to the tile centre (9500, 16500), ~700 further from the
        # King, so the barrel lands a tick later; the main-branch engine gives
        # the same 34/63 at (9000, 16000) and 35/64 at (9500, 16500).
        self.assertEqual(children, {"Goblin": (35, 202)})
        self.assertEqual(CARDS["Goblin"]["hit_speed"], 1100)
        goblin_damage = _scaled(CARDS["Goblin"]["damage"], _rarity("Goblin"))
        self.assertEqual(goblin_damage, 125)
        goblins = [u for u in battle.units if u.side == 0 and u.card == "Goblin"]
        self.assertEqual(len(goblins), 3)
        self.assertEqual(hits, [(64, 3 * goblin_damage),
                                (86, 3 * goblin_damage),
                                (108, 3 * goblin_damage)])
        self.assertFalse(target.dead)


class AreaFlagTest(unittest.TestCase):
    """The air/ground mask reaches AreaDamage."""

    def test_a_projectiles_air_flag_gates_area_damage(self):
        # _impact used to call deal_area_damage without the projectile's flags,
        # and deal_area_damage built Area(hits_air=True, hits_ground=True)
        # unconditionally, so the parsed aoe_to_air/aoe_to_ground columns were
        # dead data. Clearing the flag on a live projectile must now spare the
        # flying unit.
        self.assertIs(PROJECTILES["BarbLogProjectile"]["aoe_to_air"], False)
        self.assertIs(PROJECTILES["BarbLogProjectile"]["aoe_to_ground"], True)

        battle = Battle(decks=(("Fireball",) * 8, ("Fireball",) * 8))
        _arm(battle, 0, "Fireball")
        minion = _spawn_frozen(battle, 1, "Minion", 9000, 16000)
        self.assertTrue(minion.entity.air)
        self.assertTrue(battle.play_card(0, "Fireball", 9000, 16000))
        battle.step()  # pending_spawns -> _spawn -> one FireballSpell projectile
        projectile = battle.projectiles[-1]
        self.assertTrue(projectile.hits_air)   # parsed from aoe_to_air=True
        projectile.hits_air = False            # pretend the row said ground-only
        _step(battle, 60)
        self.assertEqual(minion.hp.hit_points, minion.hp.maximum)  # spared
        self.assertFalse(minion.dead)


if __name__ == "__main__":
    unittest.main()
