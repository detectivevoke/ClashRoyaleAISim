"""Real-game engagement matrix: well-known Clash Royale interactions vs the engine.

Every test sets up one engagement whose outcome in the REAL game (not crforge) is
widely documented, runs it through the Battle API and asserts the real outcome.
A test the engine fails is marked ``@unittest.expectedFailure`` and its
docstring starts with ``real-game mismatch: <summary>``.  The full table with
sources, confidence and the likely cause of each mismatch is
docs/REAL_GAME_ENGAGEMENTS.md.

All numbers are tournament standard, level 11 for every card and tower (the
Battle default), 50 ms ticks, 1,000 arena units per tile.  Side 0 plays from the
bottom (y < 15000), side 1 from the top; the river is y 15000-17000.

Level-11 reference values used below (real game, see the doc for sources):
  Zap 192 (48 to towers), The Log 268 (35 to towers), Arrows 3 x 122 (75 to towers),
  Fireball 688 (159 to towers since the Sept 2026 nerf), Rocket 1484 (342),
  Poison 736 total (168 to towers), Earthquake 243 to troops (147 to towers),
  (re-pinned 2026-12 from the 2023 numbers to the shipped tables / Supercell's
  June 2026 crown-tower list: real game > crforge),
  Snowball 179, Miner 49 per hit to a crown tower.
  HP: Skeleton/Bat 81, Spear Goblin 133, Goblin 202, Minion 230, Princess and
  Dart Goblin 261, Archer/Firecracker 304, Ice Wizard 688, Electro Wizard 714,
  Barbarian 716, Musketeer 721, Wizard 755, Witch 839, Baby Dragon 1152,
  Executioner 1280, Knight 1766, Bowler 2081.
  Princess Tower 3052 HP, King Tower 4824 HP, both 109 damage; Princess hits
  every 0.8 s, King every 1.0 s.
"""

import os
import sys
import unittest
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, TICK_MS

FREEZE_MS = 200000  # a frozen (waiting) body: targetable, never moves or attacks
PRINCESS_HP = 3052
KING_HP = 4824


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _battle(cards0, cards1=None):
    cards1 = cards1 or cards0
    deck0 = tuple(cards0) + ("Knight",) * (8 - len(cards0))
    deck1 = tuple(cards1) + ("Knight",) * (8 - len(cards1))
    return Battle(decks=(deck0, deck1))


def _play(battle, side, card, x, y):
    """Puts the card in hand slot 0 with plenty of elixir and plays it."""
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    return battle.play_card(side, card, x, y)


def _units(battle, side=None, row=None):
    return [u for u in battle.units
            if (side is None or u.side == side)
            and (row is None or u.card == row or u.row == row)
            and not u.dead and u.kind not in ("king", "princess")]


def _first(battle, side, row, limit=60):
    """Steps until a body of ``row`` exists for ``side`` (play_card queues it)."""
    for _ in range(limit):
        found = _units(battle, side, row)
        if found:
            return found[0]
        battle.step()
    raise AssertionError("no %s for side %d" % (row, side))


def _frozen(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    return [u for u in battle.units if u.side == side and u.kind not in ("king", "princess")][-1]


def _step(battle, ticks):
    for _ in range(ticks):
        battle.step()


def _tower(battle, side, slot):
    return [u for u in battle.units if u.side == side and getattr(u, "slot", None) == slot][0]


def _hp(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points


def _drops(battle, unit, ticks):
    """Every HP drop the unit takes over ``ticks`` ticks, in order."""
    out = []
    last = _hp(unit)
    for _ in range(ticks):
        battle.step()
        now = _hp(unit)
        if now != last:
            out.append(last - now)
        last = now
    return out


def _spells_on(spells, target, x=9000, y=22000, ticks=200):
    """Casts ``spells`` (side 0) on one frozen side-1 ``target``.

    Returns the target's remaining HP (0 when dead).  The Log is cast two tiles
    short of the target because it rolls forward from the cast point.
    """
    battle = _battle(sorted(set(spells)), [target])
    unit = _frozen(battle, 1, target, x, y)
    for spell in spells:
        aim_y = y - 2000 if spell == "LogProjectileRolling" else y
        assert _play(battle, 0, spell, x, aim_y), spell
        battle.step()
    _step(battle, ticks)
    return _hp(unit)


def _group_spell(spell, group, ticks):
    """Deploys ``group`` for side 1, then casts ``spell`` on its centroid.

    Returns (bodies deployed, bodies alive ``ticks`` after the cast).
    """
    battle = _battle([spell], [group])
    rolling = spell == "LogProjectileRolling"
    # The Log deploys on its caster's own half only (Clash Royale Wiki, The
    # Log; deploy_mask.SPELL_OWN_SIDE): it is cast on side 0's river bank,
    # y 14500, and rolls its 10.1 tiles to 24600.  The group is deployed near
    # the front of side 1's half, y 18500 (was 24000 with the Log cast 2000
    # short of it, in the enemy half), so the roll meets all of it within 4
    # tiles, before its outer bodies walk out of the 3.9-tile band toward the
    # bridges (from y 20000 three of the fifteen got away).
    assert _play(battle, 1, group, 9000, 18500 if rolling else 24000)
    _first(battle, 1, None)
    battle.step()
    bodies = _units(battle, 1)
    cx = sum(u.entity.x for u in bodies) // len(bodies)
    cy = sum(u.entity.y for u in bodies) // len(bodies)
    aim_y = 14500 if rolling else cy
    assert _play(battle, 0, spell, cx, aim_y)
    if rolling:
        assert battle.plays[-1][4] == 14500, battle.plays[-1]
    _step(battle, ticks)
    return len(bodies), len(_units(battle, 1))


def _crown_damage(spell):
    battle = _battle([spell])
    tower = _tower(battle, 1, "right")
    # The Log from side 0's own river bank (it deploys on the own half only):
    # it rolls to 24600 and reaches her (25500, radius 1000).  Was 23500, which
    # the deploy mask now moves to this point.
    aim_y = 14500 if spell == "LogProjectileRolling" else 25500
    assert _play(battle, 0, spell, 14500, aim_y)
    _step(battle, 300)
    return PRINCESS_HP - tower.hp.hit_points


def _duel(card0, card1, ticks=600):
    """A 1v1 in the middle of side 0's half, out of every tower's range."""
    battle = _battle([card0], [card1])
    battle._spawn(0, card0, 9000, 12500)
    battle._spawn(1, card1, 9000, 14500)
    for _ in range(ticks):
        battle.step()
        if not _units(battle, 0) or not _units(battle, 1):
            break
    return _units(battle, 0), _units(battle, 1)


def _swarm_duel(single, swarm, ticks=600):
    """One side-0 troop against a side-1 swarm card, out of tower range."""
    battle = _battle([single], [swarm])
    battle._spawn(0, single, 9000, 18000)
    assert _play(battle, 1, swarm, 9000, 20500)
    for tick in range(ticks):
        battle.step()
        if tick > 40 and (not _units(battle, 0) or not _units(battle, 1)):
            break
    return _units(battle, 0), _units(battle, 1)


def _deployed(card, x=9000, y=10000):
    battle = _battle([card])
    assert _play(battle, 0, card, x, y)
    _step(battle, 60)
    return Counter(u.row for u in _units(battle, 0))


# ---------------------------------------------------------------------------
# 1. Spell kill thresholds against single troops (equal level 11)
# ---------------------------------------------------------------------------

class SpellKillThresholdTest(unittest.TestCase):
    def test_zap_kills_skeleton(self):
        self.assertEqual(_spells_on(["Zap"], "Skeleton"), 0)

    def test_zap_kills_bat(self):
        self.assertEqual(_spells_on(["Zap"], "Bat"), 0)

    def test_zap_kills_spear_goblin(self):
        self.assertEqual(_spells_on(["Zap"], "SpearGoblin"), 0)

    def test_goblin_survives_zap_on_10_hp(self):
        self.assertEqual(_spells_on(["Zap"], "Goblin"), 202 - 192)

    def test_minion_survives_zap_on_38_hp(self):
        self.assertEqual(_spells_on(["Zap"], "Minion"), 230 - 192)

    def test_log_kills_princess(self):
        self.assertEqual(_spells_on(["LogProjectileRolling"], "Princess"), 0)

    def test_log_kills_dart_goblin(self):
        self.assertEqual(_spells_on(["LogProjectileRolling"], "DartGoblin"), 0)

    def test_log_kills_goblin(self):
        self.assertEqual(_spells_on(["LogProjectileRolling"], "Goblin"), 0)

    def test_archer_survives_log_on_36_hp(self):
        # The Log is 268 at level 11 (wiki Cards, shipped 105 Common); the 290 of
        # the 2023 Legendary row left the Archer on 14.
        self.assertEqual(_spells_on(["LogProjectileRolling"], "Archer"), 304 - 268)

    def test_arrows_kill_archer(self):
        self.assertEqual(_spells_on(["Arrows"], "Archer"), 0)

    def test_arrows_kill_minion(self):
        self.assertEqual(_spells_on(["Arrows"], "Minion"), 0)

    def test_arrows_kill_firecracker(self):
        self.assertEqual(_spells_on(["Arrows"], "Firecracker"), 0)

    def test_snowball_kills_bat(self):
        self.assertEqual(_spells_on(["Snowball"], "Bat"), 0)

    def test_goblin_survives_snowball(self):
        self.assertEqual(_spells_on(["Snowball"], "Goblin"), 202 - 179)

    def test_musketeer_survives_fireball_on_31_hp(self):
        self.assertEqual(_spells_on(["FireballSpell"], "Musketeer"), 721 - 688)

    def test_wizard_survives_fireball(self):
        self.assertEqual(_spells_on(["FireballSpell"], "Wizard"), 755 - 688)

    def test_electro_wizard_survives_fireball(self):
        self.assertEqual(_spells_on(["FireballSpell"], "ElectroWizard"), 714 - 688)

    def test_witch_survives_fireball(self):
        self.assertEqual(_spells_on(["FireballSpell"], "Witch"), 839 - 688)

    def test_barbarian_survives_fireball(self):
        self.assertEqual(_spells_on(["FireballSpell"], "Barbarian"), 716 - 688)

    def test_fireball_kills_magic_archer(self):
        self.assertEqual(_spells_on(["FireballSpell"], "MagicArcher"), 0)

    def test_fireball_plus_zap_kills_wizard(self):
        self.assertEqual(_spells_on(["FireballSpell", "Zap"], "Wizard"), 0)

    def test_fireball_plus_log_kills_witch(self):
        self.assertEqual(_spells_on(["FireballSpell", "LogProjectileRolling"], "Witch"), 0)

    def test_fireball_plus_log_kills_musketeer(self):
        self.assertEqual(_spells_on(["FireballSpell", "LogProjectileRolling"], "Musketeer"), 0)

    def test_rocket_kills_executioner(self):
        self.assertEqual(_spells_on(["Rocket"], "Executioner"), 0)

    def test_rocket_kills_elixir_collector(self):
        self.assertEqual(_spells_on(["Rocket"], "ElixirCollector"), 0)

    def test_bowler_survives_rocket(self):
        self.assertEqual(_spells_on(["Rocket"], "Bowler"), 2081 - 1484)

    def test_lightning_kills_musketeer(self):
        self.assertEqual(_spells_on(["Lightning"], "Musketeer"), 0)

    def test_poison_kills_a_musketeer_that_stays_inside(self):
        # 728 total against 720 HP.
        self.assertEqual(_spells_on(["Poison"], "Musketeer", ticks=240), 0)

    def test_poison_total_damage_is_736(self):
        """Poison deals 8 x 92 = 736 to a troop over 8 s (DeckShop 736, S4; the shipped
        BUFF.Poison 36 dps on the Common curve). Was pinned to RoyaleAPI's 728; the
        shipped table and Supercell's per-second number give 736 (real game > crforge)."""
        self.assertEqual(1766 - _spells_on(["Poison"], "Knight", ticks=240), 736)

    def test_earthquake_troop_damage_is_243(self):
        """Earthquake deals 3 x 81 = 243 to a troop (DeckShop 243, S4; shipped BUFF.Earthquake
        32 dps). RoyaleAPI's 246 is not reachable from the shipped row."""
        self.assertEqual(1766 - _spells_on(["Earthquake"], "Knight", ticks=120), 243)


# ---------------------------------------------------------------------------
# 2. Spells against swarms
# ---------------------------------------------------------------------------

class SwarmSpellTest(unittest.TestCase):
    def test_zap_clears_bats(self):
        deployed, alive = _group_spell("Zap", "Bats", 10)
        self.assertEqual((deployed, alive), (5, 0))

    def test_zap_clears_skeleton_army(self):
        deployed, alive = _group_spell("Zap", "SkeletonArmy", 10)
        self.assertEqual((deployed, alive), (15, 0))

    def test_zap_leaves_goblin_gang_goblins(self):
        # Zap kills the three Spear Goblins (133) but not the Goblins (202).
        battle = _battle(["Zap"], ["GoblinGang"])
        _play(battle, 1, "GoblinGang", 9000, 24000)
        _step(battle, 15)  # both halves of the gang are down
        bodies = _units(battle, 1)
        cx = sum(u.entity.x for u in bodies) // len(bodies)
        cy = sum(u.entity.y for u in bodies) // len(bodies)
        _play(battle, 0, "Zap", cx, cy)
        _step(battle, 10)
        self.assertEqual(Counter(u.row for u in _units(battle, 1)), Counter({"Goblin": 3}))

    def test_log_clears_goblin_gang(self):
        deployed, alive = _group_spell("LogProjectileRolling", "GoblinGang", 50)
        self.assertEqual((deployed, alive), (6, 0))

    def test_log_clears_skeleton_army(self):
        deployed, alive = _group_spell("LogProjectileRolling", "SkeletonArmy", 50)
        self.assertEqual((deployed, alive), (15, 0))

    def test_arrows_clear_minion_horde(self):
        """Fixed real-game mismatch (was: Arrows on a fresh Minion Horde left a Minion alive)."""
        deployed, alive = _group_spell("Arrows", "MinionHorde", 80)
        self.assertEqual((deployed, alive), (6, 0), "real-game mismatch: Arrows vs Minion Horde")

    def test_arrows_cover_a_4_tile_radius(self):
        """Fixed real-game mismatch (was: Arrows hit only ~1.4 tiles around the aim, not 4)."""
        import math
        battle = _battle(["Arrows"], ["Minion"])
        for k in range(6):
            angle = 2 * math.pi * k / 6
            _frozen(battle, 1, "Minion", 9000 + int(3000 * math.cos(angle)),
                    22000 + int(3000 * math.sin(angle)))
        _play(battle, 0, "Arrows", 9000, 22000)
        _step(battle, 100)
        self.assertEqual(_units(battle, 1), [], "real-game mismatch: Arrows radius")

    def _ring_hits(self, spell, radius):
        import math
        battle = _battle([spell], ["Knight"])
        bodies = []
        for k in range(6):
            angle = 2 * math.pi * k / 6
            bodies.append(_frozen(battle, 1, "Knight", 9000 + int(radius * math.cos(angle)),
                                  22000 + int(radius * math.sin(angle))))
        _play(battle, 0, spell, 9000, 22000)
        _step(battle, 100)
        return sum(1 for b in bodies if _hp(b) < 1766)

    def test_zap_radius_2_5_tiles(self):
        self.assertEqual(self._ring_hits("Zap", 2300), 6)

    def test_fireball_radius_2_5_tiles(self):
        self.assertEqual(self._ring_hits("FireballSpell", 2300), 6)

    def test_zap_does_not_kill_minion_horde(self):
        deployed, alive = _group_spell("Zap", "MinionHorde", 10)
        self.assertEqual((deployed, alive), (6, 6))


# ---------------------------------------------------------------------------
# 3. Spell and troop damage to crown towers
# ---------------------------------------------------------------------------

class CrownTowerDamageTest(unittest.TestCase):
    def test_fireball_crown_damage_159(self):
        self.assertEqual(_crown_damage("FireballSpell"), 159)

    def test_log_crown_damage_35(self):
        # Supercell June 2026: The Log deals 35 to a crown tower at level 11
        # (shipped -87%); the 58 (S2) is the 2022 share (real game > crforge).
        self.assertEqual(_crown_damage("LogProjectileRolling"), 35)

    # Re-pinned 2026-12 (real game > crforge): Supercell's June 2026 balance notes
    # give the level-11 crown-tower numbers Zap 48, Arrows 75, Rocket 342, Poison 168,
    # Earthquake 147 (test_real_game_mechanics.CROWN_TOWER_DAMAGE), and the shipped
    # tables reproduce them. The old pins (58 / 93 / 371, S12 "M") were the 2023 rows.
    def test_zap_crown_damage_48(self):
        self.assertEqual(_crown_damage("Zap"), 48)

    def test_arrows_crown_damage_75(self):
        self.assertEqual(_crown_damage("Arrows"), 75)

    def test_rocket_crown_damage_342(self):
        self.assertEqual(_crown_damage("Rocket"), 342)

    def test_poison_crown_damage_168(self):
        self.assertEqual(_crown_damage("Poison"), 168)

    def test_earthquake_crown_damage_147(self):
        self.assertEqual(_crown_damage("Earthquake"), 147)

    def test_miner_hits_a_crown_tower_for_39(self):
        # The shipped -80 of 194; 62 of 310 at level 16 in the recorded real games
        # (docs/AI.md). The wiki's 48 is the older -75.
        battle = _battle(["Miner"])
        tower = _tower(battle, 1, "right")
        battle._spawn(0, "Miner", 14500, 23300)
        self.assertEqual(_drops(battle, tower, 120)[:3], [39, 39, 39])


# ---------------------------------------------------------------------------
# 4. Crown towers: stats, shots to kill, king activation, crowns
# ---------------------------------------------------------------------------

class CrownTowerTest(unittest.TestCase):
    def test_tower_hitpoints_at_level_11(self):
        battle = _battle(["Knight"])
        self.assertEqual(_tower(battle, 1, "left").hp.hit_points, PRINCESS_HP)
        self.assertEqual(_tower(battle, 1, "king").hp.hit_points, KING_HP)

    def _shots(self, card):
        battle = _battle(["Knight"])
        target = _frozen(battle, 1, card, 3500, 12500)
        shots = []
        last = _hp(target)
        for tick in range(1200):
            battle.step()
            now = _hp(target)
            if now < last:
                shots.append((tick, last - now))
            last = now
            if now == 0:
                break
        return shots

    def test_princess_tower_one_shots_a_skeleton(self):
        self.assertEqual(len(self._shots("Skeleton")), 1)

    def test_princess_tower_two_shots_a_goblin(self):
        self.assertEqual(len(self._shots("Goblin")), 2)

    def test_princess_tower_three_shots_a_minion(self):
        self.assertEqual(len(self._shots("Minion")), 3)

    def test_princess_tower_shot_is_109_every_800_ms(self):
        shots = self._shots("Knight")
        self.assertEqual(len(shots), 17)  # ceil(1766 / 109)
        self.assertEqual({damage for _, damage in shots[:-1]}, {109})
        gaps = {b[0] - a[0] for a, b in zip(shots, shots[1:])}
        self.assertEqual(gaps, {800 // TICK_MS})

    def test_king_tower_shot_is_109_every_1000_ms(self):
        battle = _battle(["Knight"])
        king = _tower(battle, 0, "king")
        king.hold_fire = False
        king.target.targeting_component_active = True
        # Park both princesses (waiting state) so only the King shoots.
        for slot in ("left", "right"):
            princess = _tower(battle, 0, slot)
            princess.entity.state = S.WAITING_TO_DEPLOY
            princess.wait_countdown = FREEZE_MS
        target = _frozen(battle, 1, "Knight", 9000, 8500)
        shots = []
        last = _hp(target)
        for tick in range(200):
            battle.step()
            now = _hp(target)
            if now < last:
                shots.append((tick, last - now))
            last = now
        self.assertGreaterEqual(len(shots), 3)
        self.assertEqual({damage for _, damage in shots}, {109})
        self.assertEqual({b[0] - a[0] for a, b in zip(shots, shots[1:])}, {1000 // TICK_MS})

    def test_unsupported_hog_does_not_take_a_tower(self):
        # Hog Rider (1696 HP, 318 per 1.6 s) dies to an equal-level tower first.
        battle = _battle(["HogRider"])
        _play(battle, 1, "HogRider", 14500, 18000)
        hog = _first(battle, 1, "HogRider")
        tower = _tower(battle, 0, "right")
        _step(battle, 600)
        self.assertTrue(hog.dead)
        self.assertGreater(tower.hp.hit_points, 0)
        self.assertLess(tower.hp.hit_points, PRINCESS_HP)

    def test_king_stays_asleep_while_a_hog_hits_a_princess(self):
        battle = _battle(["HogRider"])
        _play(battle, 1, "HogRider", 3500, 17500)
        king = _tower(battle, 0, "king")
        _step(battle, 300)
        self.assertTrue(king.hold_fire)

    def test_spell_damage_on_the_king_activates_it(self):
        battle = _battle(["Zap"])
        king = _tower(battle, 1, "king")
        _play(battle, 0, "Zap", 9000, 27500)
        _step(battle, 120)
        self.assertLess(king.hp.hit_points, KING_HP)
        self.assertFalse(king.hold_fire)

    def test_princess_destroyed_activates_king_and_scores_one_crown(self):
        battle = _battle(["Zap"])
        _tower(battle, 1, "right").hp.hit_points = 40  # under Zap's real 48 tower damage (was 50 vs the 2023 58)
        king = _tower(battle, 1, "king")
        _play(battle, 0, "Zap", 14500, 25500)
        _step(battle, 120)
        self.assertFalse(king.hold_fire)
        self.assertEqual(king.hp.hit_points, KING_HP)
        self.assertEqual(battle.crowns(0), 1)
        self.assertFalse(battle.game_over)

    def test_king_destroyed_is_three_crowns_and_ends_the_game(self):
        battle = _battle(["Zap"])
        _tower(battle, 1, "king").hp.hit_points = 40  # under Zap's real 48 tower damage (was 50 vs the 2023 58)
        _play(battle, 0, "Zap", 9000, 29000)
        _step(battle, 30)
        self.assertEqual(battle.crowns(0), 3)
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)

    def test_tornado_drags_hog_onto_the_king_and_activates_it(self):
        battle = _battle(["Tornado"], ["HogRider"])
        _play(battle, 1, "HogRider", 3500, 17500)
        hog = _first(battle, 1, "HogRider")
        king = _tower(battle, 0, "king")
        cast = False
        for _ in range(300):
            battle.step()
            if not cast and hog.entity.y < 11000:
                # The tile centre (7500, 6500): play_card places through
                # deploy_mask, which moved the old (8000, 6500) aim to
                # (8500, 6500), from where the drag no longer woke the King.
                _play(battle, 0, "Tornado", 7500, 6500)
                cast = True
        self.assertTrue(cast)
        self.assertFalse(king.hold_fire)

    def test_freeze_stops_a_princess_tower(self):
        battle = _battle(["Freeze", "Knight"])
        battle._spawn(0, "Knight", 3500, 18500)
        knight = _units(battle, 0, "Knight")[0]
        _play(battle, 0, "Freeze", 3500, 25500)
        _step(battle, 70)
        self.assertEqual(knight.hp.hit_points, 1766)
        _step(battle, 70)
        self.assertLess(knight.hp.hit_points, 1766)


# ---------------------------------------------------------------------------
# 5. Troop duels (equal level, open field)
# ---------------------------------------------------------------------------

class DuelTest(unittest.TestCase):
    def test_valkyrie_beats_knight(self):
        knights, valks = _duel("Knight", "Valkyrie")
        self.assertEqual(knights, [])
        self.assertEqual(len(valks), 1)

    def test_mini_pekka_beats_knight(self):
        mini, knights = _duel("MiniPekka", "Knight")
        self.assertEqual(knights, [])
        self.assertEqual(len(mini), 1)

    def test_mini_pekka_beats_valkyrie(self):
        mini, valks = _duel("MiniPekka", "Valkyrie")
        self.assertEqual(valks, [])
        self.assertEqual(len(mini), 1)

    def test_pekka_beats_mega_knight(self):
        pekka, mega = _duel("Pekka", "MegaKnight")
        self.assertEqual(mega, [])
        self.assertEqual(len(pekka), 1)

    def test_prince_beats_knight(self):
        prince, knights = _duel("Prince", "Knight")
        self.assertEqual(knights, [])
        self.assertEqual(len(prince), 1)

    def test_knight_beats_musketeer_up_close(self):
        musketeers, knights = _duel("Musketeer", "Knight")
        self.assertEqual(musketeers, [])
        self.assertEqual(len(knights), 1)

    def test_valkyrie_beats_skeleton_army(self):
        valks, skeletons = _swarm_duel("Valkyrie", "SkeletonArmy")
        self.assertEqual(skeletons, [])
        self.assertEqual(len(valks), 1)

    def test_valkyrie_beats_goblin_gang(self):
        valks, gang = _swarm_duel("Valkyrie", "GoblinGang")
        self.assertEqual(gang, [])
        self.assertEqual(len(valks), 1)

    def test_skeleton_army_beats_mini_pekka(self):
        mini, skeletons = _swarm_duel("MiniPekka", "SkeletonArmy")
        self.assertEqual(mini, [])
        self.assertGreater(len(skeletons), 0)

    def test_skeleton_army_beats_pekka(self):
        pekka, skeletons = _swarm_duel("Pekka", "SkeletonArmy")
        self.assertEqual(pekka, [])
        self.assertGreater(len(skeletons), 0)

    def test_skeleton_army_beats_knight(self):
        knights, skeletons = _swarm_duel("Knight", "SkeletonArmy")
        self.assertEqual(knights, [])
        self.assertGreater(len(skeletons), 0)

    def test_minion_horde_beats_baby_dragon(self):
        dragons, minions = _swarm_duel("BabyDragon", "MinionHorde")
        self.assertEqual(dragons, [])
        self.assertGreater(len(minions), 0)

    def test_wizard_beats_skeleton_army(self):
        wizards, skeletons = _swarm_duel("Wizard", "SkeletonArmy")
        self.assertEqual(skeletons, [])
        self.assertEqual(len(wizards), 1)

    def test_inferno_tower_melts_a_giant(self):
        """The Inferno Tower ramps through 3 stages and melts a Giant (fixed by real-mech)."""
        battle = _battle(["InfernoTower"], ["Giant"])
        battle._spawn(0, "InfernoTower", 9000, 11000)
        inferno = _units(battle, 0, "InfernoTower")[0]
        battle._spawn(1, "Giant", 9000, 15000)
        giant = _units(battle, 1, "Giant")[0]
        _step(battle, 400)
        self.assertFalse(inferno.dead, "real-game mismatch: Inferno Tower ramp")
        self.assertTrue(giant.dead)

    def _inferno_on_frozen(self, card, retarget_at=None):
        """Every hit the inferno lands on a frozen Golem, as (tick, damage)."""
        battle = _battle([card], ["Golem"])
        battle._spawn(0, card, 9000, 11000, deploy_ms=0)
        inferno = _units(battle, 0, card)[0]
        golem = _frozen(battle, 1, "Golem", 9000, 14000)
        golem.hp.hit_points = 10 ** 6
        hits = []
        last = _hp(golem)
        for tick in range(240):
            if retarget_at is not None and tick == retarget_at:
                # A new target: the reference is dropped and taken again.
                inferno.target.reference = None
                from crsim.targeting import reference_setter_set
                reference_setter_set(inferno.target, golem.view, False, False, False,
                                     inferno.selection, inferno.selection.outcome)
            battle.step()
            now = _hp(golem)
            if now != last:
                hits.append((battle.tick, last - now))
            last = now
        return hits

    def test_inferno_tower_damage_ramps_in_three_stages(self):
        """Stage 1 for 2 s, stage 2 for 2 s, then stage 3 (S12: three-stage ramp)."""
        hits = self._inferno_on_frozen("InfernoTower")
        damages = [d for _, d in hits]
        stages = sorted(set(damages))
        self.assertEqual(len(stages), 3, damages)
        first, second, third = stages
        self.assertLess(first * 3, second)
        self.assertLess(second * 3, third)
        # The stages come in order: never a lower stage after a higher one.
        self.assertEqual(damages, sorted(damages))
        # Each of the first two stages is a 2000 ms window of the attack timer at a
        # 400 ms hit speed. The timer's first hit lands at 400 ms, so stage 1 holds
        # the hits at 400..1600 (4) and stage 2 those at 2000..3600 (5), as crforge's
        # AttackSequence.windowAt walks them.
        self.assertEqual(damages.count(first), 4)
        self.assertEqual(damages.count(second), 5)

    def test_inferno_dragon_damage_ramps_in_three_stages(self):
        battle = _battle(["InfernoDragon"], ["Golem"])
        battle._spawn(0, "InfernoDragon", 9000, 12000, deploy_ms=0)
        golem = _frozen(battle, 1, "Golem", 9000, 14500)
        golem.hp.hit_points = 10 ** 6
        damages = _drops(battle, golem, 240)
        self.assertEqual(len(set(damages)), 3, damages)
        self.assertEqual(damages, sorted(damages))

    def test_inferno_ramp_restarts_on_a_new_target(self):
        """A retarget clears the attack, so the ramp starts again at stage 1."""
        hits = self._inferno_on_frozen("InfernoTower")
        third = max(d for _, d in hits)
        reached = next(t for t, d in hits if d == third)
        reset = self._inferno_on_frozen("InfernoTower", retarget_at=reached + 2)
        after = [d for t, d in reset if t > reached + 2]
        self.assertEqual(after[0], min(d for _, d in hits))


# ---------------------------------------------------------------------------
# 6. Movement, targeting and building pulls
# ---------------------------------------------------------------------------

class MovementTargetingTest(unittest.TestCase):
    def _river_xs(self, card, ticks):
        battle = _battle([card])
        _play(battle, 1, card, 9000, 18500)
        unit = _first(battle, 1, card)
        xs = []
        for _ in range(ticks):
            battle.step()
            if 15000 <= unit.entity.y <= 17000:
                xs.append(unit.entity.x)
        return xs

    def test_hog_rider_jumps_the_river_off_the_bridge(self):
        xs = self._river_xs("HogRider", 200)
        self.assertTrue(xs)
        self.assertLess(max(xs), 13000)  # the right bridge starts at x 13000

    def test_knight_crosses_on_the_bridge(self):
        xs = self._river_xs("Knight", 300)
        self.assertTrue(xs)
        self.assertGreaterEqual(min(xs), 13000)

    def test_minions_fly_straight_over_the_river(self):
        battle = _battle(["Minions"])
        _play(battle, 0, "Minions", 9000, 12000)
        minion = _first(battle, 0, "Minion")
        xs = []
        for _ in range(200):
            battle.step()
            if 15000 <= minion.entity.y <= 17000:
                xs.append(minion.entity.x)
        self.assertTrue(xs)
        self.assertLess(max(xs), 13000)

    def test_giant_ignores_a_knight(self):
        battle = _battle(["Knight"], ["Giant"])
        _play(battle, 1, "Giant", 14500, 18500)
        _first(battle, 1, "Giant")
        battle._spawn(0, "Knight", 14500, 13000)
        knight = _units(battle, 0, "Knight")[0]
        _step(battle, 200)
        self.assertEqual(knight.hp.hit_points, 1766)

    def test_lava_hound_ignores_a_musketeer(self):
        battle = _battle(["LavaHound"], ["Knight"])
        battle._spawn(0, "LavaHound", 9000, 12000)
        musketeer = _frozen(battle, 1, "Musketeer", 9000, 15000)
        _step(battle, 200)
        self.assertEqual(musketeer.hp.hit_points, 721)

    def test_center_cannon_pulls_a_hog_off_both_towers(self):
        battle = _battle(["Cannon"], ["HogRider"])
        _play(battle, 1, "HogRider", 14500, 17500)
        hog = _first(battle, 1, "HogRider")
        placed = False
        for _ in range(400):
            battle.step()
            if not placed and hog.entity.y < 16500:
                self.assertTrue(_play(battle, 0, "Cannon", 9000, 11500))
                placed = True
        self.assertTrue(hog.dead)
        self.assertEqual(_tower(battle, 0, "right").hp.hit_points, PRINCESS_HP)
        self.assertEqual(_tower(battle, 0, "left").hp.hit_points, PRINCESS_HP)

    def test_log_pushes_back_a_giant(self):
        battle = _battle(["LogProjectileRolling"], ["Giant"])
        giant = _frozen(battle, 1, "Giant", 9000, 22000)
        y0 = giant.entity.y
        _play(battle, 0, "LogProjectileRolling", 9000, 20000)
        _step(battle, 60)
        self.assertGreater(giant.entity.y, y0)

    def test_log_does_not_hit_air(self):
        self.assertEqual(_spells_on(["LogProjectileRolling"], "Minion"), 230)

    def test_earthquake_does_not_hit_air(self):
        self.assertEqual(_spells_on(["Earthquake"], "Minion"), 230)

    def test_zap_hits_air(self):
        self.assertEqual(_spells_on(["Zap"], "Minion"), 38)

    def test_miner_can_be_deployed_on_the_enemy_side(self):
        """Miner deploys anywhere on the arena (play_card places via deploy_mask)."""
        battle = _battle(["Miner"])
        self.assertTrue(_play(battle, 0, "Miner", 14500, 23300),
                        "real-game mismatch: Miner deploy anywhere")
        # It lands on the enemy tile itself, not moved back over the river.
        self.assertEqual(battle.pending_spawns[0][2:5], ("Miner", 14500, 23500))

    def test_destroyed_princess_opens_the_pocket(self):
        """A fallen princess tower opens its pocket (play_card places via deploy_mask)."""
        battle = _battle(["Zap", "Knight"])
        _tower(battle, 1, "right").hp.hit_points = 40  # under Zap's real 48 tower damage (was 50 vs the 2023 58)
        _play(battle, 0, "Zap", 14500, 25500)
        _step(battle, 40)
        self.assertEqual(battle.crowns(0), 1)
        self.assertTrue(_play(battle, 0, "Knight", 14500, 21000),
                        "real-game mismatch: pocket deployment")
        # A standing tower would move the drop back to the own half; the
        # pocket holds it (y 21000 is the king box's first row, so it lands on
        # the pocket's last row).
        knight = [p for p in battle.pending_spawns if p[2] == "Knight"]
        self.assertEqual(knight[0][3:5], (14500, 20500))


# ---------------------------------------------------------------------------
# 7. Card mechanics
# ---------------------------------------------------------------------------

class CardMechanicsTest(unittest.TestCase):
    def test_skeleton_army_is_15(self):
        self.assertEqual(_deployed("SkeletonArmy"), Counter({"Skeleton": 15}))

    def test_minion_horde_is_6(self):
        self.assertEqual(_deployed("MinionHorde"), Counter({"Minion": 6}))

    def test_bats_are_5(self):
        self.assertEqual(_deployed("Bats"), Counter({"Bat": 5}))

    def test_goblin_gang_is_3_goblins_and_3_spear_goblins(self):
        self.assertEqual(_deployed("GoblinGang"), Counter({"Goblin": 3, "SpearGoblin": 3}))

    def test_barbarians_are_5(self):
        self.assertEqual(_deployed("Barbarians"), Counter({"Barbarian": 5}))

    def test_royal_hogs_are_4(self):
        self.assertEqual(_deployed("RoyalHogs"), Counter({"RoyalHog": 4}))

    def test_royal_recruits_are_6(self):
        self.assertEqual(_deployed("RoyalRecruits"), Counter({"Recruit": 6}))

    def test_rascals_are_one_boy_two_girls(self):
        self.assertEqual(_deployed("Rascals"), Counter({"RascalBoy": 1, "RascalGirl": 2}))

    def test_goblin_barrel_drops_3_goblins(self):
        self.assertEqual(_deployed("GoblinBarrel", 14500, 25500), Counter({"Goblin": 3}))

    # Fixed 2026-12-01 (play_card reads the card's formation through card_aliases).
    def test_guards_card_is_3_guards(self):
        """The 'Guards' card alias deploys 3 Guards (was 1)."""
        self.assertEqual(_deployed("Guards"), Counter({"SkeletonWarrior": 3}),
                         "real-game mismatch: Guards count")

    # Fixed 2026-12-01 (as above).
    def test_wall_breakers_card_is_2(self):
        """The 'WallBreakers' card alias deploys 2 Wall Breakers (was 1)."""
        self.assertEqual(_deployed("WallBreakers"), Counter({"Wallbreaker": 2}),
                         "real-game mismatch: Wall Breakers count")

    # Fixed 2026-12-01 (as above).
    def test_elite_barbarians_card_is_2(self):
        """The 'EliteBarbarians' card alias deploys 2 Elite Barbarians (was 1)."""
        self.assertEqual(_deployed("EliteBarbarians"), Counter({"AngryBarbarian": 2}),
                         "real-game mismatch: Elite Barbarians count")

    def test_ram_rider_is_one_body(self):
        """Fixed real-game mismatch (was: Ram Rider kept spawning Ram bodies, 47 after 3 s)."""
        battle = _battle(["RamRider"])
        _play(battle, 0, "RamRider", 9000, 11000)
        _step(battle, 60)
        # The attached rider (riders.py) is a second, untargetable unit that
        # rides the Ram; count only the bodies that are not riding.
        bodies = [u for u in _units(battle, 0) if not u.entity.attached]
        self.assertEqual(len(bodies), 1, "real-game mismatch: Ram Rider spawns Rams")
        self.assertEqual(sum(1 for u in _units(battle, 0) if u.entity.attached), 1,
                         "the Ram carries its one rider")

    def test_ice_wizard_slows_its_target(self):
        """Fixed real-game mismatch (was: an Ice Wizard hit stunned for 2.5 s).

        battle._impact now applies the projectile row's TargetBuff through
        combat.apply_projectile_buff (IceWizardSlowDown, -35%) and stuns only
        for a row without a modelled buff.
        """
        battle = _battle(["IceWizard"], ["Knight"])
        battle._spawn(1, "Knight", 9000, 15000)
        knight = _units(battle, 1, "Knight")[0]
        battle._spawn(0, "IceWizard", 9000, 11000)
        for _ in range(100):
            battle.step()
            if knight.hp.hit_points < 1766:
                break
        battle.step()
        self.assertLess(knight.status_multiplier(), 1.0, "real-game mismatch: Ice Wizard slow")

    def test_electro_wizard_hit_stuns_for_half_a_second(self):
        """Each Electro Wizard hit stuns its target 0.5 s (BuffOnDamage ZapFreeze, S12)."""
        battle = _battle(["ElectroWizard"], ["Knight"])
        battle._spawn(1, "Knight", 9000, 15000)
        knight = _units(battle, 1, "Knight")[0]
        battle._spawn(0, "ElectroWizard", 9000, 11000)
        for _ in range(100):
            before = _hp(knight)
            battle.step()
            if _hp(knight) < before:
                break
        self.assertLess(_hp(knight), 1766)
        self.assertEqual(knight.stun_until_ms - battle.time_ms, 500 - TICK_MS)

    def test_ice_wizard_projectile_buff_is_a_30_percent_slow(self):
        """The projectile's IceWizardSlowDown is a -30% slow for 2.5 s, not a stun.

        Re-pinned 2026-12-01 (data-shipped): the shipped BUFF.IceWizardSlowDown
        is -30 (wiki "Slowdown -30%"); the 2023 copy said -35.
        """
        from crsim.combat import apply_projectile_buff
        battle = _battle(["IceWizard"], ["Knight"])
        battle._spawn(1, "Knight", 9000, 15000)
        knight = _units(battle, 1, "Knight")[0]
        self.assertTrue(apply_projectile_buff(knight, "ice_wizardProjectile"))
        self.assertLessEqual(knight.stun_until_ms, battle.time_ms)
        self.assertAlmostEqual(knight.status_multiplier(), 0.70)
        self.assertAlmostEqual(knight.attack_multiplier(), 0.70)
        self.assertEqual(knight.slow_until_ms, battle.time_ms + 2500)

    def test_ice_spirit_freezes_its_target(self):
        battle = _battle(["IceSpirits"], ["Knight"])
        battle._spawn(1, "Knight", 9000, 14000)
        knight = _units(battle, 1, "Knight")[0]
        _play(battle, 0, "IceSpirits", 9000, 12500)
        frozen = False
        for _ in range(80):
            battle.step()
            frozen = frozen or knight.stun_until_ms > battle.time_ms
        self.assertTrue(frozen)

    def test_clone_copies_have_1_hp(self):
        battle = _battle(["Clone", "Knight"])
        _frozen(battle, 0, "Knight", 9000, 10000)
        _play(battle, 0, "Clone", 9000, 10000)
        _step(battle, 30)
        clones = [u for u in _units(battle, 0, "Knight") if u.is_clone]
        self.assertEqual([u.hp.hit_points for u in clones], [1])

    def _kill(self, card):
        battle = _battle([card], ["Zap"])
        unit = _frozen(battle, 0, card, 9000, 12000)
        unit.hp.hit_points = 1
        _play(battle, 1, "Zap", 9000, 12000)
        _step(battle, 40)
        self.assertTrue(unit.dead)
        return battle

    def test_golem_splits_into_2_golemites(self):
        battle = self._kill("Golem")
        self.assertEqual(Counter(u.row for u in _units(battle, 0)), Counter({"Golemite": 2}))

    def test_lava_hound_bursts_into_6_pups(self):
        battle = self._kill("LavaHound")
        self.assertEqual(Counter(u.row for u in _units(battle, 0)), Counter({"LavaPups": 6}))

    def test_tombstone_releases_4_skeletons_at_end_of_life(self):
        battle = _battle(["Tombstone"])
        _play(battle, 0, "Tombstone", 9000, 8500)
        tomb = _first(battle, 0, "Tombstone")
        for _ in range(700):
            battle.step()
            if tomb.dead:
                break
        self.assertTrue(tomb.dead)
        # Count the death spawn itself, not every live Skeleton: the spawner's
        # children now stand in front of the Tombstone and walk off at once
        # (CharacterSpawns.liveSpawn), so how many of them still live at the
        # death tick says nothing about the death spawn. The death spawn is
        # created at the death and listed by the next tick.
        before = {u.id for u in _units(battle, 0, "Skeleton")}
        battle.step()
        released = [u for u in _units(battle, 0, "Skeleton") if u.id not in before]
        self.assertEqual(len(released), 4)

    def _lifetime_ms(self, card):
        battle = _battle([card])
        _play(battle, 0, card, 9000, 8500)
        unit = _first(battle, 0, card)
        start = battle.time_ms
        for _ in range(1400):
            battle.step()
            if unit.dead:
                return battle.time_ms - start
        return None

    def test_cannon_lives_30_seconds(self):
        self.assertAlmostEqual(self._lifetime_ms("Cannon"), 31000, delta=500)  # 1 s deploy + 30 s

    def test_inferno_tower_lives_30_seconds(self):
        self.assertAlmostEqual(self._lifetime_ms("InfernoTower"), 31000, delta=500)

    def test_graveyard_first_skeleton_after_2_2_seconds(self):
        battle = _battle(["Graveyard"])
        _play(battle, 0, "Graveyard", 14500, 24000)
        for tick in range(100):
            battle.step()
            if _units(battle, 0, "Skeleton"):
                break
        self.assertAlmostEqual(tick * TICK_MS, 2200, delta=100)

    def test_graveyard_spawns_12_skeletons(self):
        """The reworked Graveyard (AEO.Graveyard_rework) drops 12 Skeletons over 9 s."""
        battle = _battle(["Graveyard"])
        _play(battle, 0, "Graveyard", 14500, 24000)
        seen = set()
        for _ in range(260):
            battle.step()
            seen.update(u.id for u in _units(battle, 0, "Skeleton"))
        self.assertEqual(len(seen), 12)

    def test_lumberjack_drops_rage_on_death(self):
        """A dead Lumberjack drops a Rage: his bottle falls for 500 ms
        (RageBarbarianBottle deploy) and breaks into the Rage zone. The test used to
        look one tick after the death, while the bottle was still falling."""
        battle = _battle(["Lumberjack"], ["Rocket"])
        lumberjack = _frozen(battle, 0, "Lumberjack", 9000, 12000)
        lumberjack.hp.hit_points = 1
        _play(battle, 1, "Rocket", 9000, 12000)
        for _ in range(60):
            battle.step()
            if lumberjack.dead:
                break
        for _ in range(20):
            battle.step()
        self.assertTrue(lumberjack.dead)
        self.assertIn("Rage", [zone.card for zone in battle.zones] + [p.name for p in battle.projectiles],
                      "real-game mismatch: Lumberjack rage")

    def test_elixir_collector_produces_elixir(self):
        """Fixed real-game mismatch (was: the Elixir Collector never added elixir)."""
        battle = _battle(["ElixirCollector"])
        _play(battle, 0, "ElixirCollector", 9000, 8500)
        _first(battle, 0, "ElixirCollector")
        bonus = 0
        # 35 s: the live Collector pumps every 15000 ms (shipped
        # ManaGenerateTimeMs, 2026-10 balance change; the 2023 row said 9000),
        # so two pumps need more than the 30 s this window used to be.
        for _ in range(700):
            battle.sides[0].elixir = 0
            battle.sides[1].elixir = 0
            battle.step()
            bonus += battle.sides[0].elixir - battle.sides[1].elixir
        self.assertGreaterEqual(bonus, 2 * 10000, "real-game mismatch: Elixir Collector")


# ---------------------------------------------------------------------------
# 8. Charge, dash, jump and stun-reset interactions
# ---------------------------------------------------------------------------

class SpecialAttackTest(unittest.TestCase):
    def _first_drop(self, attacker, attacker_y, victim_y, ticks=300, play=False):
        battle = _battle([attacker])
        victim = _frozen(battle, 1, "Knight", 9000, victim_y)
        if play:
            _play(battle, 0, attacker, 9000, attacker_y)
        else:
            battle._spawn(0, attacker, 9000, attacker_y, deploy_ms=0)
        drops = _drops(battle, victim, ticks)
        return drops

    def test_prince_charge_hit_is_783(self):
        """The Prince's charged hit: shipped DamageSpecial 306 (Common) -> 783 at level 11.

        The source (S12) says "double damage", i.e. 2 x 391 = 782; the client scales the
        DamageSpecial column itself, not twice the scaled hit (Mega Knight's quoted 537
        jump is 210 scaled, not 2 x 268 = 536), so the real hit is 783. Was 1254 on the
        2023 Epic base 490 scaled as Common."""
        drops = self._first_drop("Prince", 8000, 14500, play=True)
        self.assertEqual(drops[0], 783)

    def test_prince_charge_hits_harder_than_a_normal_hit(self):
        drops = self._first_drop("Prince", 8000, 14500, play=True)
        self.assertGreater(drops[0], 391)
        self.assertEqual(drops[1], 391)

    def test_bandit_dash_hit_is_389(self):
        """The Bandit's dash: shipped DashDamage 152 (Common) -> 389 at level 11 ("double
        damage", S8: 2 x 194 = 388 before the column is scaled on its own, see the Prince
        test). Was 819 on the 2023 Legendary base 320 scaled as Common."""
        drops = self._first_drop("Bandit", 10000, 15500, play=True)
        self.assertEqual(drops[0], 389)

    def test_bandit_dashes_from_range(self):
        drops = self._first_drop("Bandit", 10000, 15500, play=True)
        self.assertGreater(drops[0], 194)
        self.assertEqual(drops[1], 194)

    def test_mega_knight_jump_hit_is_537(self):
        """The Mega Knight's jump deals 537 (S7): shipped DashDamage 210 (Common)."""
        drops = self._first_drop("MegaKnight", 14500, 19000)
        self.assertEqual(drops[0], 537)

    def test_mega_knight_spawn_damage_is_430(self):
        """Fixed real-game mismatch (was: the Mega Knight's landing dealt no 430 spawn damage)."""
        drops = self._first_drop("MegaKnight", 11500, 12000, ticks=30, play=True)
        self.assertEqual(drops[0], 430, "real-game mismatch: Mega Knight spawn damage")

    def _sparky_shots(self, zap_at=None):
        battle = _battle(["Knight"], ["Zap"])
        battle._spawn(0, "Sparky", 9000, 12000)
        sparky = _units(battle, 0)[0]
        golem = _frozen(battle, 1, "Golem", 9000, 16500)
        shots = []
        last = _hp(golem)
        for tick in range(260):
            if zap_at is not None and tick == zap_at:
                _play(battle, 1, "Zap", sparky.entity.x, sparky.entity.y)
            battle.step()
            if _hp(golem) < last - 300:
                shots.append(tick)
            last = _hp(golem)
        return shots

    def test_sparky_fires_every_4_seconds(self):
        shots = self._sparky_shots()
        self.assertEqual({b - a for a, b in zip(shots, shots[1:])}, {4000 // TICK_MS})

    def test_zap_resets_sparky_charge(self):
        """A stun resets Sparky's charge (S12; fixed by real-mech: the combat gate's stun drop)."""
        base = self._sparky_shots()
        zapped = self._sparky_shots(zap_at=base[1] - 10)
        # A reset Sparky has to load its full 3 s again after the 0.5 s stun.
        self.assertGreaterEqual(zapped[1], base[1] - 10 + (500 + 3000) // TICK_MS,
                                "real-game mismatch: Sparky reset")

    def _inferno_hits_with_zap(self, zap_at=None):
        battle = _battle(["InfernoTower"], ["Zap"])
        battle._spawn(0, "InfernoTower", 9000, 11000, deploy_ms=0)
        inferno = _units(battle, 0, "InfernoTower")[0]
        golem = _frozen(battle, 1, "Golem", 9000, 14000)
        golem.hp.hit_points = 10 ** 6
        hits = []
        last = _hp(golem)
        for tick in range(200):
            if zap_at is not None and tick == zap_at:
                _play(battle, 1, "Zap", inferno.entity.x, inferno.entity.y)
            battle.step()
            now = _hp(golem)
            if now != last:
                hits.append((battle.tick, last - now))
            last = now
        return hits

    def test_zap_resets_the_inferno_ramp(self):
        """A stun resets the Inferno Tower's ramp to its first stage (S12)."""
        base = self._inferno_hits_with_zap()
        top = max(d for _, d in base)
        reached = next(t for t, d in base if d == top)
        zapped = self._inferno_hits_with_zap(zap_at=reached + 2)
        after = [d for t, d in zapped if t > reached + 2 + 12]
        self.assertTrue(after)
        self.assertEqual(after[0], min(d for _, d in base))


# ---------------------------------------------------------------------------
# 9. Elixir and match clock
# ---------------------------------------------------------------------------

def _align(battle, tick):
    battle.tick = tick
    battle.time_ms = tick * TICK_MS
    battle.timeline.set_crowns_equal(battle.crowns_equal())
    battle.timeline.advance(tick)


class ElixirClockTest(unittest.TestCase):
    def test_match_starts_with_6_elixir(self):
        """Settled (docs/MATCH_RULES.md M7): a battle starts at 6 (client timeline row,
        current NamuWiki); the old "5" predates the 2018 start-lock change."""
        battle = Battle()
        self.assertEqual(battle.sides[0].elixir, 60000)

    def test_one_elixir_every_2_8_seconds(self):
        battle = Battle()
        battle.sides[0].elixir = 0
        _step(battle, 2800 // TICK_MS)
        self.assertAlmostEqual(battle.sides[0].elixir, 10000, delta=100)

    def test_elixir_caps_at_10(self):
        battle = Battle()
        _step(battle, 20000 // TICK_MS)
        self.assertEqual(battle.sides[0].elixir, 100000)

    def _gain_per_second(self, tick):
        battle = Battle()
        _align(battle, tick)
        battle.sides[0].elixir = 0
        _step(battle, 20)
        return battle.sides[0].elixir

    def test_double_elixir_in_the_last_minute(self):
        # 3:00 regulation; the last 60 s (from 120 s) run at 1 elixir / 1.4 s.
        self.assertAlmostEqual(self._gain_per_second(2400), 10000 / 1.4, delta=60)

    def test_triple_elixir_in_the_last_minute_of_overtime(self):
        # Overtime 180-300 s: double for its first minute, triple from 240 s.
        self.assertAlmostEqual(self._gain_per_second(3700), 10000 / 1.4, delta=60)
        self.assertAlmostEqual(self._gain_per_second(4800), 10000 * 3 / 2.8, delta=60)

    def test_a_tie_goes_to_overtime_at_3_minutes(self):
        battle = Battle()
        _align(battle, 3600)
        battle.step()
        self.assertFalse(battle.game_over)
        self.assertTrue(battle.timeline.overtime())

    def test_a_crown_lead_wins_at_3_minutes(self):
        battle = _battle(["Zap"])
        _tower(battle, 1, "right").hp.hit_points = 40  # under Zap's real 48 tower damage (was 50 vs the 2023 58)
        _play(battle, 0, "Zap", 14500, 25500)
        _step(battle, 20)
        _align(battle, 3600)
        battle.step()
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)

    def test_first_crown_in_overtime_wins(self):
        battle = _battle(["Zap"])
        _align(battle, 3700)
        _tower(battle, 1, "right").hp.hit_points = 40  # under Zap's real 48 tower damage (was 50 vs the 2023 58)
        _play(battle, 0, "Zap", 14500, 25500)
        _step(battle, 20)
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)

    def test_overtime_ends_at_5_minutes_with_a_tiebreaker(self):
        battle = Battle()
        _align(battle, 5999)
        battle.step()
        self.assertFalse(battle.tiebreaker)
        battle.step()
        self.assertTrue(battle.tiebreaker)


if __name__ == "__main__":
    unittest.main()
