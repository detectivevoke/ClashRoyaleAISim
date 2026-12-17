"""Independent real-game benchmark for the live battle content (abilities, evolutions,
tower troops, attached riders and the special cards).

Every test states one observable outcome of the REAL game, taken from the sources in
docs/REAL_GAME_CONTENT.md (each row names its source, confidence and the test that
checks it), and asserts it through the engine's public surface: ``Battle``,
``play_card``, ``play_cost``, ``activate_ability``, ``step`` and ``units``.  The tests
are independent of the implementation, so the engine is graded against claims it did
not choose.

A test the engine fails today is marked ``@open_("not yet modelled: <what>")``, an
``unittest.expectedFailure`` whose reason names the missing behaviour.  When an
implementation lands the test turns into an unexpected success; delete its marker in
the same commit.  Unmarked tests pass today and guard behaviour that is already right.

Conventions
- Level 11 for every card and tower (the tournament standard and the Battle default);
  50 ms ticks; 1,000 arena units per tile; elixir is kept in 1/10,000ths.
- Side 0 plays from the bottom.  Its princess towers sit at (3500, 6500) and
  (14500, 6500) and reach about 8,000 units, so enemy dummies stand at x near 9000,
  y 13,000-15,000 (out of reach of both sides' towers) unless a test needs a tower.
- A "frozen" dummy is a body held in its deploy wait: targetable, never moves or attacks.
  Kills used as test SET-UP (not as the claim) set the victim's hit points to 0; the
  engine's step then runs the ordinary death path.
- APIs that do not exist yet are called by the names the development notes proposes:
  ``Battle(slot_flags=...)`` with ``match_side.EVOLUTION_SLOT`` for evolutions (§1.1)
  and ``Battle(tower_troops=..., tower_levels=...)`` for tower troops (§3.1).  Those are
  the only two adaptation points; if the final API differs, change ``_evo_battle`` /
  ``_tower_battle`` below, not the claims.
"""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle

TICK_MS = 50
TOWER_SHOT = 109        # a level-11 princess shot; tower hits on a dummy are 109 or 218
FROZEN_MS = 200000
ELIXIR = 10000          # one elixir in the engine's units
FILLER = "Knight"


def open_(what):
    """Marks a claim the engine does not model yet.

    With ``CRSIM_CONTENT_STRICT=1`` in the environment the marker is ignored, so a
    run shows each open claim's actual failure (what an implementer works against).
    """
    assert what.startswith("not yet modelled: "), what
    if os.environ.get("CRSIM_CONTENT_STRICT") == "1":
        return lambda test: test
    return unittest.expectedFailure


# ---------------------------------------------------------------------------
# helpers (setup only; every claim is asserted in the test body)
# ---------------------------------------------------------------------------

def _deck(cards):
    cards = tuple(cards)
    return cards + (FILLER,) * (8 - len(cards))


def _battle(cards0=(), cards1=(), **kwargs):
    return Battle(decks=(_deck(cards0), _deck(cards1)), **kwargs)


def _hero_battle(base, cards1=()):
    return _battle([base], cards1, heroes={base})


def _evo_battle(card, cards1=()):
    """A battle whose side 0 holds ``card`` in the evolution slot (deck index 0)."""
    from crsim.match_side import EVOLUTION_SLOT
    flags0 = [EVOLUTION_SLOT] + [0] * 7
    return _battle([card], cards1, slot_flags=(flags0, [0] * 8))


def _evo_ready(battle, card, cycles):
    """Pre-sets the evolution count so the next play of ``card`` is the evolved one."""
    battle.sides[0].evolution_counts[battle._deck_index(0, card)] = cycles


def _tower_battle(troop0, level=11, troop1="King_PrincessTowers", king_levels=(11, 11)):
    return _battle([], [], tower_troops=(troop0, troop1), tower_levels=(level, 11),
                   king_levels=king_levels)


def _step(battle, ticks):
    for _ in range(ticks):
        battle.step()


def _units(battle, side=None):
    return [u for u in battle.units
            if u.kind not in ("king", "princess") and not u.dead and not u.removed
            and (side is None or u.side == side)]


def _named(battle, side, name):
    return [u for u in _units(battle, side) if name in (u.card, u.row)]


def _play(battle, side, card, x, y, elixir=100000):
    battle.sides[side].elixir = elixir
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    return battle.play_card(side, card, x, y)


def _deploy(battle, side, card, x, y, name=None, ticks=45):
    """Plays ``card`` and steps until its body has finished deploying."""
    before = {u.id for u in battle.units}
    assert _play(battle, side, card, x, y), card
    _step(battle, ticks)
    # An attached rider (riders.py) rides its parent and is not the body played:
    # the Ram's rider row is named RamRider and is made before the Ram.
    made = [u for u in _units(battle, side)
            if u.id not in before and not u.entity.attached]
    if name is not None:
        made = [u for u in made if name in (u.card, u.row)] or made
    assert made, "no body for %s" % card
    return made[0]


def _frozen(battle, side, row, x, y):
    battle._spawn(side, row, x, y, wait_ms=FROZEN_MS)
    return [u for u in battle.units if u.side == side and u.kind not in ("king", "princess")][-1]


def _active(battle, side, row, x, y):
    battle._spawn(side, row, x, y)
    return [u for u in battle.units if u.side == side and u.kind not in ("king", "princess")][-1]


def _hp(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points


def _kill(unit):
    unit.hp.shield = 0
    unit.hp.hit_points = 0


def _drops(battle, unit, ticks):
    """Every HP drop ``unit`` takes over ``ticks`` ticks, in order."""
    out = []
    last = _hp(unit)
    for _ in range(ticks):
        battle.step()
        now = _hp(unit)
        if now < last:
            out.append(last - now)
        last = now
    return out


def _timed_drops(battle, unit, ticks):
    out = []
    last = _hp(unit)
    for _ in range(ticks):
        battle.step()
        now = _hp(unit)
        if now < last:
            out.append((battle.tick, last - now))
        last = now
    return out


def _pos(unit):
    return unit.entity.x, unit.entity.y


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _path_length(battle, unit, ticks):
    total = 0.0
    last = _pos(unit)
    for _ in range(ticks):
        battle.step()
        now = _pos(unit)
        total += _dist(last, now)
        last = now
    return total


def _activate(battle, unit, elixir=5 * ELIXIR):
    """Commands the ability with ``elixir`` banked; returns (accepted, elixir paid)."""
    battle.sides[unit.side].elixir = elixir
    ok = battle.activate_ability(unit.id)
    return ok, elixir - battle.sides[unit.side].elixir


def _tower(battle, side, slot):
    return [u for u in battle.units if u.side == side and getattr(u, "slot", None) == slot][0]


# ---------------------------------------------------------------------------
# 1. Champion abilities
# ---------------------------------------------------------------------------

CHAMPIONS = {
    # card: (deck name, ability elixir, body name)
    "GoldenKnight": ("GoldenKnight", 1, "GoldenKnight"),
    "ArcherQueen": ("ArcherQueen", 1, "ArcherQueen"),
    "SkeletonKing": ("SkeletonKing", 2, "SkeletonKing"),
    "MightyMiner": ("MightyMiner", 1, "MightyMiner"),
    "Monk": ("Monk", 1, "Monk"),
    "BossBandit": ("BossBandit", 1, "BossBandit"),
    "LittlePrince": ("LittlePrince", 3, "LittlePrince"),
    "Goblinstein": ("Goblinstein", 2, "goblinstein_doctor"),
}


def _champion(card, x=9000, y=11000, cards1=()):
    deck_name, _, body = CHAMPIONS[card]
    battle = _battle([deck_name], cards1)
    unit = _deploy(battle, 0, deck_name, x, y, name=body)
    return battle, unit


class ChampionStatsTest(unittest.TestCase):
    """Level-11 hit points and card costs from the wiki infobox and stat tables."""

    def _hp_cost(self, card, hp, cost):
        deck_name, _, body = CHAMPIONS[card]
        battle = _battle([deck_name])
        self.assertEqual(battle.play_cost(0, deck_name), cost)
        unit = _deploy(battle, 0, deck_name, 9000, 11000, name=body)
        self.assertEqual(unit.hp.maximum, hp)

    def test_golden_knight_hp_1799_cost_4(self):
        self._hp_cost("GoldenKnight", 1799, 4)

    def test_archer_queen_hp_1000_cost_5(self):
        self._hp_cost("ArcherQueen", 1000, 5)

    def test_skeleton_king_hp_2298_cost_4(self):
        self._hp_cost("SkeletonKing", 2298, 4)

    def test_mighty_miner_hp_2250_cost_4(self):
        self._hp_cost("MightyMiner", 2250, 4)

    def test_monk_hp_2214_cost_5(self):
        self._hp_cost("Monk", 2214, 5)

    def test_boss_bandit_hp_2624_cost_6(self):
        self._hp_cost("BossBandit", 2624, 6)

    def test_little_prince_hp_698_cost_3(self):
        self._hp_cost("LittlePrince", 698, 3)

    def test_goblinstein_doctor_hp_721_cost_5(self):
        self._hp_cost("Goblinstein", 721, 5)

    def test_goblinstein_deploys_the_doctor_and_the_monster(self):
        battle = _battle(["Goblinstein"])
        _deploy(battle, 0, "Goblinstein", 9000, 11000)
        self.assertEqual(len(_units(battle, 0)), 2)


class ChampionAbilityGateTest(unittest.TestCase):
    """Every champion's ability is accepted once and costs its published elixir.

    Wiki ability tables + Supercell 2026-08-04: every champion/hero ability is single-use
    per deployment except Boss Bandit's (2 charges).
    """

    def _accepted_once_and_paid(self, card):
        battle, unit = _champion(card)
        ok, paid = _activate(battle, unit)
        self.assertTrue(ok)
        self.assertEqual(paid, CHAMPIONS[card][1] * ELIXIR)

    def _single_use(self, card):
        battle, unit = _champion(card)
        self.assertTrue(_activate(battle, unit)[0])
        _step(battle, 100)
        ok, paid = _activate(battle, unit)
        self.assertFalse(ok)
        self.assertEqual(paid, 0)

    def test_golden_knight_ability_costs_1(self):
        self._accepted_once_and_paid("GoldenKnight")

    def test_archer_queen_ability_costs_1(self):
        self._accepted_once_and_paid("ArcherQueen")

    def test_skeleton_king_ability_costs_2(self):
        self._accepted_once_and_paid("SkeletonKing")

    def test_mighty_miner_ability_costs_1(self):
        self._accepted_once_and_paid("MightyMiner")

    def test_monk_ability_costs_1(self):
        self._accepted_once_and_paid("Monk")

    def test_boss_bandit_ability_costs_1(self):
        self._accepted_once_and_paid("BossBandit")

    def test_little_prince_ability_costs_3(self):
        self._accepted_once_and_paid("LittlePrince")

    def test_goblinstein_ability_costs_2(self):
        self._accepted_once_and_paid("Goblinstein")

    def test_golden_knight_ability_is_single_use(self):
        self._single_use("GoldenKnight")

    def test_monk_ability_is_single_use(self):
        self._single_use("Monk")

    def test_skeleton_king_ability_is_single_use(self):
        self._single_use("SkeletonKing")

    def test_ability_refused_without_the_elixir(self):
        battle, unit = _champion("SkeletonKing")
        ok, paid = _activate(battle, unit, elixir=1 * ELIXIR)
        self.assertFalse(ok)
        self.assertEqual(paid, 0)
        # ...and the charge is still there once the elixir is.
        self.assertTrue(_activate(battle, unit)[0])


class GoldenKnightTest(unittest.TestCase):
    """Dashing Dash: speed boost, then up to 10 chained dashes of 335 (wiki, table)."""

    def test_dash_chain_kills_three_archers_at_once(self):
        battle = _battle(["GoldenKnight"], ["Archer"])
        gk = _deploy(battle, 0, "GoldenKnight", 9000, 10500)
        archers = [_frozen(battle, 1, "Archer", x, y)
                   for x, y in ((9000, 13500), (7800, 14300), (10200, 14300))]
        self.assertTrue(_activate(battle, gk)[0])
        # A 335 dash kills a 304 HP Archer; his 168 swing needs two hits each, so
        # without the chain no more than one could fall in 2.5 s.
        _step(battle, 50)
        self.assertEqual([a for a in archers if not a.dead], [])

    def test_chain_stops_after_ten_dashes_of_335(self):
        battle = _battle(["GoldenKnight"], ["Knight"])
        gk = _deploy(battle, 0, "GoldenKnight", 9000, 10000)
        knights = [_frozen(battle, 1, "Knight", 7200 + 1200 * i, 12600 + 1200 * j)
                   for i in range(4) for j in range(3)]
        self.assertTrue(_activate(battle, gk)[0])
        lasts = {k.id: _hp(k) for k in knights}
        dashes = 0
        for _ in range(200):
            battle.step()
            for k in knights:
                now = _hp(k)
                if lasts[k.id] - now == 335:
                    dashes += 1
                lasts[k.id] = now
        self.assertEqual(dashes, 10)

    def test_speed_boost_with_no_enemy_near(self):
        base = _battle(["GoldenKnight"])
        walker = _deploy(base, 0, "GoldenKnight", 3500, 9000)
        _step(base, 25)
        normal = _path_length(base, walker, 20)

        battle = _battle(["GoldenKnight"])
        gk = _deploy(battle, 0, "GoldenKnight", 3500, 9000)
        self.assertTrue(_activate(battle, gk)[0])
        _step(battle, 25)
        boosted = _path_length(battle, gk, 20)
        self.assertGreater(normal, 0)
        self.assertGreaterEqual(boosted, 1.7 * normal)


class ArcherQueenTest(unittest.TestCase):
    """Cloaking Cape: 3.5 s invisible to enemy troops (wiki, table)."""

    def test_enemy_knight_cannot_hit_her_while_cloaked(self):
        battle = _battle(["ArcherQueen"], ["Knight"])
        aq = _deploy(battle, 0, "ArcherQueen", 9000, 11000)
        knight = _active(battle, 1, "Knight", 9000, 14000)
        # Wait for the Knight to start hitting her.
        for _ in range(200):
            battle.step()
            if aq.hp.hit_points < aq.hp.maximum:
                break
        self.assertLess(aq.hp.hit_points, aq.hp.maximum)
        self.assertTrue(_activate(battle, aq)[0])
        _step(battle, 30)          # cast plus trigger, with margin
        self.assertFalse(knight.dead)
        before = _hp(aq)
        # 2 s inside the 3.5 s cloak. The cloaked Queen (2.8x hit speed, wiki
        # "+180%") and her princess tower can kill the 1766 HP Knight inside the
        # cloak, as in the real game (engine: dies 3.35 s after the command), so
        # the claim is checked on every tick he is alive, and he must live for
        # more than one 1.2 s swing period of it.
        alive_ticks = 0
        for _ in range(40):
            battle.step()
            if knight.dead:
                break
            alive_ticks += 1
            self.assertEqual(_hp(aq), before)
        self.assertGreater(alive_ticks, 24)


class SkeletonKingTest(unittest.TestCase):
    """Soul Summoning: 6 + souls skeletons, at most 16 (wiki)."""

    def _summoned(self, souls):
        battle = _battle(["SkeletonKing"], ["Skeleton"])
        sk = _deploy(battle, 0, "SkeletonKing", 9000, 12000)
        victims = [_frozen(battle, 1, "Skeleton", 8600 + 400 * (i % 2), 13300 + 400 * (i // 2))
                   for i in range(souls)]
        _step(battle, 100)
        self.assertTrue(all(v.dead for v in victims))
        before = {u.id for u in battle.units}
        self.assertTrue(_activate(battle, sk)[0])
        _step(battle, 90)
        return [u for u in _units(battle, 0) if u.id not in before]

    def test_six_skeletons_with_no_souls(self):
        self.assertEqual(len(self._summoned(0)), 6)

    def test_four_deaths_give_ten_skeletons(self):
        self.assertEqual(len(self._summoned(4)), 10)

    def test_skeletons_arrive_one_at_a_time(self):
        battle = _battle(["SkeletonKing"])
        sk = _deploy(battle, 0, "SkeletonKing", 9000, 12000)
        before = {u.id for u in battle.units}
        self.assertTrue(_activate(battle, sk)[0])
        # Every skeleton ever made counts: the 1 HP summons that land past the
        # river walk into the enemy princess tower and die inside the window,
        # so a live count undercounts (it read 4 of the 6 made).
        seen = set()
        counts = []
        for _ in range(90):
            battle.step()
            seen.update(u.id for u in _units(battle, 0) if u.id not in before)
            counts.append(len(seen))
        # Never two in one tick, and all six within ~3 s.
        self.assertTrue(all(b - a <= 1 for a, b in zip(counts, counts[1:])))
        self.assertEqual(counts[-1], 6)


class MightyMinerTest(unittest.TestCase):
    """Explosive Escape: swaps to the mirrored lane, leaves a 332 bomb (wiki, table)."""

    def test_moves_to_the_mirrored_lane(self):
        battle = _battle(["MightyMiner"])
        mm = _deploy(battle, 0, "MightyMiner", 4000, 10000)
        x0 = mm.entity.x
        self.assertTrue(_activate(battle, mm)[0])
        _step(battle, 50)
        self.assertLessEqual(abs(mm.entity.x - (18000 - x0)), 1500)

    def test_bomb_deals_332_where_he_stood(self):
        battle = _battle(["MightyMiner"], ["Knight"])
        mm = _deploy(battle, 0, "MightyMiner", 7500, 12000)
        knight = _frozen(battle, 1, "Knight", 7500, 13500)
        for _ in range(120):
            battle.step()
            if _hp(knight) < knight.hp.maximum:
                break
        self.assertTrue(_activate(battle, mm)[0])
        self.assertIn(332, _drops(battle, knight, 80))

    def test_base_attack_ramps_in_three_stages(self):
        # Table [CHARACTER.MightyMiner] Damage 17, VariableDamage2/3 80/160 (Common,
        # 43/204/409 at level 11). The client JSON's 200/400 Champion bases,
        # scaled as Common, gave 512/1024.
        battle = _battle(["MightyMiner"], ["Golem"])
        mm = _deploy(battle, 0, "MightyMiner", 9000, 10000)
        golem = _frozen(battle, 1, "Golem", 9000, 11500)
        stages = []
        for d in _drops(battle, golem, 140):
            # Tower hits on the dummy are 109 or 218 (two on one step).
            if d not in (TOWER_SHOT, 2 * TOWER_SHOT) and d not in stages:
                stages.append(d)
        self.assertEqual(stages[:3], [43, 204, 409])


class MonkTest(unittest.TestCase):
    """Pensive Protection: 4 s, -65% damage taken, spells deflected (wiki, table)."""

    def _zapped_during(self, delay_ticks):
        battle = _battle(["Monk"], ["Zap"])
        monk = _deploy(battle, 0, "Monk", 9000, 11000)
        self.assertTrue(_activate(battle, monk)[0])
        _step(battle, delay_ticks)
        before = _hp(monk)
        self.assertTrue(_play(battle, 1, "Zap", monk.entity.x, monk.entity.y))
        _step(battle, 10)
        return before - _hp(monk)

    def test_third_hit_is_a_422_combo_that_knocks_back(self):
        # Table [CHARACTER.Monk] AttackSequence [0, 1, 2], VariableDamage2/3 55/165
        # (140/422 at level 11), MeleePushback3 1800 with IsMeleePushbackAll3; wiki
        # Monk: every third hit of his combo deals more damage and knocks back.
        battle = _battle(["Monk"], ["Knight"])
        monk = _deploy(battle, 0, "Monk", 9000, 10000)
        knight = _frozen(battle, 1, "Knight", 9000, 11800)
        p0 = _pos(knight)
        drops = [d for d in _drops(battle, knight, 60) if d not in (TOWER_SHOT, 2 * TOWER_SHOT)]
        self.assertEqual(drops[:3], [140, 140, 422])
        self.assertGreaterEqual(_dist(p0, _pos(knight)), 1700)   # pushed 1800, away from him

    def test_zap_deals_35_percent_during_protection(self):
        self.assertTrue(60 <= self._zapped_during(20) <= 75)

    def test_protection_has_ended_after_four_seconds(self):
        # 700 ms trigger + 4000 ms; the full 192 lands again.
        self.assertEqual(self._zapped_during(110), 192)

    def test_fireball_is_deflected_to_the_casters_tower(self):
        battle = _battle(["Monk"], ["FireballSpell"])
        monk = _deploy(battle, 0, "Monk", 9000, 11000)
        towers = [_tower(battle, 1, s) for s in ("left", "right")]
        self.assertTrue(_activate(battle, monk)[0])
        _step(battle, 20)
        before = _hp(monk)
        self.assertTrue(_play(battle, 1, "FireballSpell", monk.entity.x, monk.entity.y + 1000))
        _step(battle, 80)
        self.assertEqual(_hp(monk), before)
        self.assertTrue(any(t.hp.hit_points < t.hp.maximum for t in towers))


class BossBanditTest(unittest.TestCase):
    """Getaway Grenade: 2 charges, 3 s cooldown, warps 6 tiles back (wiki, table)."""

    def test_two_uses_three_seconds_apart(self):
        battle, bb = _champion("BossBandit", y=10000)
        self.assertTrue(_activate(battle, bb)[0])
        _step(battle, 40)
        self.assertFalse(_activate(battle, bb)[0])   # still cooling down at +2 s
        _step(battle, 60)
        ok, paid = _activate(battle, bb)
        self.assertTrue(ok)
        self.assertEqual(paid, ELIXIR)
        _step(battle, 100)
        self.assertFalse(_activate(battle, bb)[0])   # no third charge

    def test_warps_back_about_six_tiles(self):
        battle, bb = _champion("BossBandit", y=11000)
        y0 = bb.entity.y
        self.assertTrue(_activate(battle, bb)[0])
        _step(battle, 50)
        self.assertLessEqual(bb.entity.y, y0 - 4000)


class LittlePrinceTest(unittest.TestCase):
    """Royal Rescue: Guardienne (1600 HP at 11) charges in and stays (wiki)."""

    def test_guardienne_arrives_and_stays(self):
        battle, lp = _champion("LittlePrince", y=10000)
        before = {u.id for u in battle.units}
        self.assertTrue(_activate(battle, lp)[0])
        _step(battle, 80)
        guards = [u for u in _units(battle, 0) if u.id not in before]
        self.assertEqual([g.hp.maximum for g in guards], [1600])
        _step(battle, 160)
        self.assertFalse(guards[0].dead)


class GoblinsteinTest(unittest.TestCase):
    """Lightning Link: the doctor-monster tether shocks enemies near it (wiki)."""

    def test_link_shocks_an_enemy_between_them(self):
        battle = _battle(["Goblinstein"], ["Golem"])
        doctor = _deploy(battle, 0, "Goblinstein", 9000, 9000, name="goblinstein_doctor")
        monster = [u for u in _units(battle, 0) if u is not doctor][0]
        self.assertTrue(_activate(battle, doctor)[0])
        mx = (doctor.entity.x + monster.entity.x) // 2
        my = (doctor.entity.y + monster.entity.y) // 2
        golem = _frozen(battle, 1, "Golem", mx, my)
        drops = _drops(battle, golem, 80)
        # 94 (table) to 107 (wiki) every 0.5 s for 3.5 s; tower shots are 109.
        self.assertGreaterEqual(len([d for d in drops if 93 <= d <= 108]), 5)

    def test_monster_targets_only_buildings(self):
        # Table [CHARACTER.goblinstein] TargetOnlyBuildings; RoyaleAPI compares the
        # Monster to the Goblin Giant. It walks past a troop in its path: no 128
        # (its level-11 swing) ever lands on the Knight.
        battle = _battle(["Goblinstein"], ["Knight"])
        _play(battle, 0, "Goblinstein", 14500, 10000)
        battle.step()
        monster = [u for u in _units(battle, 0) if u.row == "Goblinstein"][0]
        knight = _frozen(battle, 1, "Knight", monster.entity.x, monster.entity.y + 2500)
        drops = _drops(battle, knight, 140)
        self.assertNotIn(128, drops)
        self.assertNotIn(knight.id, [getattr(monster.target, "id", None)])


# ---------------------------------------------------------------------------
# 2. Hero abilities
# ---------------------------------------------------------------------------

HERO_COSTS = {
    # base card: ability elixir (wiki Heroes list / hero pages; CONTENT_PLAN §2.2 rows)
    "Knight": 2, "Giant": 2, "MiniPekka": 1, "Musketeer": 3, "IceGolemite": 2,
    "MegaMinion": 2, "EliteArcher": 2, "Balloon": 2, "Bowler": 2, "DarkPrince": 3,
    "Valkyrie": 3, "Berserker": 3, "IceWizard": 2,
}


def _hero(base, x=9000, y=11000, cards1=()):
    battle = _hero_battle(base, cards1)
    unit = _deploy(battle, 0, base, x, y)
    return battle, unit


def _hero_cost_test(base):
    # The open_ marker is gone: the ability system (abilities.py) charges every
    # hero ability its ManaCost.
    def test(self):
        battle, unit = _hero(base)
        self.assertTrue(unit.hero_form)
        if base == "MegaMinion":
            # The warp is ABILITY_DISABLED until the mark has picked an enemy
            # (1500 ms after the hero's start): give it one and wait the pick.
            battle._spawn(1, "Knight", 9000, 28000, wait_ms=10 ** 6)
            _step(battle, 35)
        ok, paid = _activate(battle, unit)
        self.assertTrue(ok)
        self.assertEqual(paid, HERO_COSTS[base] * ELIXIR)
    test.__doc__ = "%s hero ability costs %d elixir" % (base, HERO_COSTS[base])
    return test


class HeroAbilityCostTest(unittest.TestCase):
    pass


for _base in HERO_COSTS:
    setattr(HeroAbilityCostTest, "test_%s_ability_costs_%d" % (_base.lower(), HERO_COSTS[_base]),
            _hero_cost_test(_base))


class HeroGateTest(unittest.TestCase):

    def test_hero_knight_plays_as_its_hero_form(self):
        battle, unit = _hero("Knight")
        self.assertEqual(unit.row, "KnightHero")
        self.assertEqual(unit.hp.maximum, 1766)

    def test_hero_ability_is_single_use(self):
        battle, unit = _hero("Knight")
        self.assertTrue(battle.activate_ability(unit.id))
        _step(battle, 200)
        self.assertFalse(battle.activate_ability(unit.id))

    def test_hero_ability_refused_without_the_elixir(self):
        battle, unit = _hero("Musketeer")
        ok, paid = _activate(battle, unit, elixir=2 * ELIXIR)
        self.assertFalse(ok)
        self.assertEqual(paid, 0)


class HeroEffectTest(unittest.TestCase):

    def test_knight_gains_a_512_shield(self):
        battle, knight = _hero("Knight")
        self.assertEqual(knight.hp.shield, 0)
        self.assertTrue(battle.activate_ability(knight.id))
        _step(battle, 30)
        self.assertEqual(knight.hp.shield, 512)

    def test_knight_taunt_pulls_an_enemy_onto_him(self):
        battle, knight = _hero("Knight", x=9000, y=8500)
        # An enemy Musketeer busy with a friendly Golem, about 6.5 tiles from the
        # Knight: a Musketeer keeps its target, so only the taunt moves it.
        golem = _frozen(battle, 0, "Golem", 13000, 12000)
        _active(battle, 1, "Musketeer", 13000, 14500)
        _step(battle, 40)
        self.assertLess(_hp(golem), golem.hp.maximum)
        self.assertTrue(battle.activate_ability(knight.id))
        _step(battle, 12)
        before = _hp(golem)
        _step(battle, 30)
        self.assertEqual(_hp(golem), before)

    def test_ice_golem_snowstorm_hits_three_times(self):
        battle, golem = _hero("IceGolemite", y=12000)
        dummy = _frozen(battle, 1, "Golem", 9000, 13800)
        self.assertTrue(battle.activate_ability(golem.id))
        drops = _drops(battle, dummy, 100)
        self.assertEqual(drops.count(69), 3)

    def test_ice_golem_snowstorm_first_pulse_is_69(self):
        battle, golem = _hero("IceGolemite", y=12000)
        dummy = _frozen(battle, 1, "Golem", 9000, 13800)
        before = _hp(dummy)
        self.assertTrue(battle.activate_ability(golem.id))
        _step(battle, 5)
        self.assertEqual(before - _hp(dummy), 69)

    def test_musketeer_spawns_a_1536_hp_turret(self):
        battle, musk = _hero("Musketeer")
        before = {u.id for u in battle.units}
        self.assertTrue(battle.activate_ability(musk.id))
        _step(battle, 40)
        self.assertIn(1536, [u.hp.maximum for u in _units(battle, 0) if u.id not in before])

    def test_mini_pekka_levels_up(self):
        battle, mp = _hero("MiniPekka")
        before = mp.hp.maximum
        self.assertTrue(battle.activate_ability(mp.id))
        _step(battle, 40)
        self.assertGreaterEqual(mp.hp.maximum, before * 1.08)

    def test_mega_minion_warps_to_the_lowest_hp_enemy(self):
        battle, mm = _hero("MegaMinion", y=9000)
        skeleton = _frozen(battle, 1, "Skeleton", 10500, 14500)
        _frozen(battle, 1, "Knight", 7500, 13500)
        _step(battle, 20)
        self.assertTrue(battle.activate_ability(mm.id))
        closest = _dist(_pos(mm), _pos(skeleton))
        for _ in range(40):
            battle.step()
            closest = min(closest, _dist(_pos(mm), _pos(skeleton)))
        self.assertLess(closest, 2000)

    def test_mega_minion_returns_to_its_launch_point(self):
        # Launched far from the Knight: without the return it would end the 5 s
        # beside the Knight, about 3 tiles from the launch point.
        battle, mm = _hero("MegaMinion", y=6000)
        _frozen(battle, 1, "Knight", 9000, 14800)
        _step(battle, 20)
        launch = _pos(mm)
        self.assertTrue(battle.activate_ability(mm.id))
        _step(battle, 100)
        self.assertLess(_dist(_pos(mm), launch), 1500)

    def test_giant_throws_an_enemy_across_the_arena(self):
        battle, giant = _hero("Giant", y=11000)
        knight = _active(battle, 1, "Knight", 9000, 13000)
        _step(battle, 30)
        self.assertTrue(battle.activate_ability(giant.id))
        _step(battle, 60)
        self.assertGreaterEqual(abs(knight.entity.x - 9000), 5000)

    def test_balloon_drops_a_skeletrooper(self):
        battle, balloon = _hero("Balloon", y=11000)
        _frozen(battle, 1, "Knight", 9000, 13500)
        before = {u.id for u in battle.units}
        self.assertTrue(battle.activate_ability(balloon.id))
        _step(battle, 60)
        self.assertIn(473, [u.hp.maximum for u in _units(battle, 0) if u.id not in before])

    def test_dark_prince_dismounts_into_two_bodies(self):
        battle, dp = _hero("DarkPrince", y=10000)
        self.assertEqual(len(_units(battle, 0)), 1)
        self.assertTrue(battle.activate_ability(dp.id))
        _step(battle, 60)
        self.assertEqual(len(_units(battle, 0)), 2)

    def test_magic_archer_leaves_a_decoy(self):
        battle, ma = _hero("EliteArcher", y=10000)
        before = {u.id for u in battle.units}
        self.assertTrue(battle.activate_ability(ma.id))
        _step(battle, 40)
        self.assertIn(271, [u.hp.maximum for u in _units(battle, 0) if u.id not in before])

    def test_wizard_takes_flight(self):
        battle, wiz = _hero("Wizard", y=10000)
        self.assertFalse(wiz.entity.air)
        self.assertTrue(battle.activate_ability(wiz.id))
        _step(battle, 30)
        self.assertTrue(wiz.entity.air)

    def test_valkyrie_whirlwind_speeds_her_up(self):
        base, walker = _hero("Valkyrie", x=3500, y=9000)
        normal = _path_length(base, walker, 20)
        battle, valk = _hero("Valkyrie", x=3500, y=9000)
        self.assertTrue(battle.activate_ability(valk.id))
        boosted = _path_length(battle, valk, 20)
        self.assertGreaterEqual(boosted, 1.8 * normal)


# ---------------------------------------------------------------------------
# 3. Tower troops
# ---------------------------------------------------------------------------

TOWER_STATS = {
    # (support card, level): (princess-slot HP, shot damage)   wiki stat tables
    ("King_PrincessTowers", 11): (3052, 109),
    ("King_PrincessTowers", 14): (4032, 144),
    ("King_PrincessTowers", 15): (4424, 158),
    ("King_PrincessTowers", 16): (4858, 173),
    ("King_CannonTowers", 11): (2616, 320),
    ("King_CannonTowers", 14): (3456, 423),
    ("King_CannonTowers", 15): (3792, 465),
    ("King_CannonTowers", 16): (4164, 511),
    ("King_KnifeTowers", 11): (2768, 107),
    ("King_KnifeTowers", 14): (3657, 142),
    ("King_KnifeTowers", 15): (4013, 156),
    ("King_ChefTowers", 11): (2703, 109),
    ("King_ChefTowers", 14): (3571, 144),
    ("King_ChefTowers", 15): (3918, 158),
}


def _first_shot(battle):
    """The first shot of side 0's left princess-slot tower on a frozen Golem."""
    golem = _frozen(battle, 1, "Golem", 3500, 12500)
    return _timed_drops(battle, golem, 120)


def _default_princess_stats(level):
    battle = _battle([], [], king_levels=(level, level), levels=(level, level))
    tower = _tower(battle, 0, "left")
    drops = _first_shot(battle)
    return tower.hp.maximum, drops[0][1]


def _tower_stats_test(troop, level):
    hp, damage = TOWER_STATS[(troop, level)]

    def test(self):
        battle = _tower_battle(troop, level=level, king_levels=(level, 11))
        tower = _tower(battle, 0, "left")
        self.assertEqual(tower.hp.maximum, hp)
        self.assertEqual(_first_shot(battle)[0][1], damage)
    test.__doc__ = "%s at level %d: %d HP, %d per shot" % (troop, level, hp, damage)
    # Modelled since tower_troops.py landed (CONTENT_PLAN §3.1.1); every row passes.
    return test


class TowerTroopStatsTest(unittest.TestCase):

    def test_default_princess_level_11_is_3052_hp_109_damage(self):
        self.assertEqual(_default_princess_stats(11), (3052, 109))

    def test_default_princess_level_16_is_4858_hp_173_damage(self):
        self.assertEqual(_default_princess_stats(16), (4858, 173))

    def test_default_princess_hits_every_0_8_s(self):
        battle = _battle([])
        drops = _first_shot(battle)
        gaps = [b[0] - a[0] for a, b in zip(drops, drops[1:])]
        self.assertTrue(gaps and all(g == 16 for g in gaps[:4]), gaps)


for (_troop, _level) in TOWER_STATS:
    setattr(TowerTroopStatsTest, "test_%s_level_%d" % (_troop.lower(), _level),
            _tower_stats_test(_troop, _level))


class TowerTroopBehaviourTest(unittest.TestCase):

    def test_tower_level_is_independent_of_the_king(self):
        battle = _tower_battle("King_PrincessTowers", level=14, king_levels=(11, 11))
        self.assertEqual(_tower(battle, 0, "left").hp.maximum, 4032)
        self.assertEqual(_tower(battle, 0, "king").hp.maximum, 4824)

    def test_cannoneer_fires_every_2_2_s(self):
        battle = _tower_battle("King_CannonTowers")
        drops = _first_shot(battle)
        gaps = [b[0] - a[0] for a, b in zip(drops, drops[1:])]
        self.assertTrue(gaps and all(43 <= g <= 45 for g in gaps), gaps)

    def test_dagger_duchess_throws_eight_fast_daggers_then_slows(self):
        # Corrected 2026-12-01: the claim read the wiki's "Hit Speed 0.5 sec" as the pace of
        # all eight daggers. 0.5 s is the row's HitSpeed; the shipped dagger_duchess.toml
        # (AttackSequenceIndices [2,0,1,0,1,0,1,0] picked by the charges left,
        # HitSpeedMultiplier [100,100,70,90]) gives the last charge's dagger entry 2, a 70%
        # pace (500/0.7 = 714 ms, 15 ticks), and the empty daggers entry 3 (90%). crforge's
        # BurstAttack is marked TRACED (line for line) and pins the same 9-10 x6, 14, then
        # ~30-31 gaps (ReplaySmokeRunTest, CONTENT_PLAN §3.1.1). So: seven gaps at 0.5 s,
        # the eighth dagger still faster than one recharge, then >= 0.9 s per dagger.
        battle = _tower_battle("King_KnifeTowers")
        golem = _frozen(battle, 1, "Golem", 3500, 12500)
        drops = _timed_drops(battle, golem, 200)
        self.assertGreaterEqual(len(drops), 10)
        self.assertEqual([d for _, d in drops[:8]], [107] * 8)
        gaps = [b[0] - a[0] for a, b in zip(drops, drops[1:])]
        self.assertTrue(all(g <= 10 for g in gaps[:6]), gaps)     # 0.5 s
        self.assertLessEqual(gaps[6], 15, gaps)                    # last charge: 70% pace
        self.assertTrue(all(g >= 18 for g in gaps[7:]), gaps)      # 0.9 s recharge each

    def test_royal_chef_first_pancake_after_30_s_with_idle_towers(self):
        battle = _tower_battle("King_ChefTowers")
        knight = _frozen(battle, 0, "Knight", 9000, 11000)
        _step(battle, 580)                   # 29 s: still level 11
        self.assertEqual(knight.hp.maximum, 1766)
        _step(battle, 60)                    # 32 s: 7 s delay + 23 s bar + flight
        self.assertEqual(knight.hp.maximum, 1938)

    def test_royal_chef_feeds_the_highest_hp_troop(self):
        battle = _tower_battle("King_ChefTowers")
        giant = _frozen(battle, 0, "Giant", 8000, 11000)
        musk = _frozen(battle, 0, "Musketeer", 10000, 11000)
        g0, m0 = giant.hp.maximum, musk.hp.maximum
        _step(battle, 640)
        self.assertGreater(giant.hp.maximum, g0)
        self.assertEqual(musk.hp.maximum, m0)


# ---------------------------------------------------------------------------
# 4. Evolutions
# ---------------------------------------------------------------------------

EVO_CYCLES = {
    # card: cycles before the evolved play (wiki evolution pages; 16.635.8 DarkElixirCost)
    "Witch": 1, "MegaKnight": 1, "Firecracker": 2, "BattleRam": 2, "SkeletonBarrel": 2,
    "Cannon": 2, "Lumberjack": 2, "EliteBarbarians": 1, "GoblinBarrel": 2, "Tesla": 2,
    "BabyDragon": 2, "Zap": 2, "SkeletonArmy": 2, "RoyalHogs": 2, "RoyalGhost": 2,
    "Mortar": 2, "Musketeer": 2, "Valkyrie": 2, "Skeletons": 2, "Knight": 2, "Bats": 2,
    "Barbarians": 1,
}


def _is_evolved(unit):
    row = unit.row or ""
    return bool(getattr(unit, "evolved", False)) or "_EV" in row or "Evo" in row or "_evo" in row


def _evo(card, x=9000, y=11000, cards1=(), ticks=45, name=None):
    battle = _evo_battle(card, cards1)
    _evo_ready(battle, card, EVO_CYCLES[card])
    before = {u.id for u in battle.units}
    assert _play(battle, 0, card, x, y), card
    _step(battle, ticks)
    made = [u for u in _units(battle, 0) if u.id not in before]
    if name is not None:
        made = [u for u in made if name in (u.card, u.row)] or made
    return battle, made


class EvolutionCycleTest(unittest.TestCase):
    """The shared rule: N plain plays, then the next play is evolved (wiki Card_Evolution)."""

    def _rows_of_plays(self, card, plays):
        battle = _evo_battle(card)
        evolved = []
        for _ in range(plays):
            before = {u.id for u in battle.units}
            self.assertTrue(_play(battle, 0, card, 9000, 8000))
            _step(battle, 30)
            made = [u for u in _units(battle, 0) if u.id not in before]
            evolved.append(any(_is_evolved(u) for u in made))
            for u in made:
                _kill(u)
            _step(battle, 2)
        return evolved

    @open_("not yet modelled: evolution slot and cycle count")
    def test_knight_evolves_every_third_play(self):
        self.assertEqual(self._rows_of_plays("Knight", 6),
                         [False, False, True, False, False, True])

    def test_mega_knight_evolves_every_second_play(self):
        self.assertEqual(self._rows_of_plays("MegaKnight", 4), [False, True, False, True])

    def test_evolved_knight_costs_three(self):
        battle = _evo_battle("Knight")
        _evo_ready(battle, "Knight", 2)
        self.assertTrue(_play(battle, 0, "Knight", 9000, 8000, elixir=10 * ELIXIR))
        self.assertEqual(battle.sides[0].elixir, 7 * ELIXIR)
        _step(battle, 30)
        self.assertTrue(any(_is_evolved(u) for u in _units(battle, 0)))

    def test_a_card_outside_the_evolution_slot_never_evolves(self):
        battle = _battle(["Knight"])
        for _ in range(6):
            self.assertTrue(_play(battle, 0, "Knight", 9000, 8000))
            _step(battle, 30)
            self.assertFalse(any(_is_evolved(u) for u in _units(battle, 0)))
            for u in _units(battle, 0):
                _kill(u)
            _step(battle, 2)

    def test_evolved_body_keeps_the_base_card(self):
        battle, made = _evo("Knight")
        self.assertEqual([u.card for u in made], ["Knight"])
        self.assertTrue(_is_evolved(made[0]))


class EvolutionEffectTest(unittest.TestCase):
    """One observable per top-20 evolution (wiki evolution pages, CONTENT_PLAN §1.2)."""

    def test_witch_heals_on_skeleton_death(self):
        battle, made = _evo("Witch", y=10000, ticks=60)
        witch = [u for u in made if u.card == "Witch"][0]
        witch.hp.hit_points = 500
        skeletons = [u for u in _units(battle, 0) if u.card != "Witch"]
        self.assertTrue(skeletons)
        _kill(skeletons[0])
        _step(battle, 30)
        self.assertGreater(_hp(witch), 560)        # 76 (wiki) .. 153 (table) per skeleton

    def test_witch_can_overheal_above_her_maximum(self):
        battle, made = _evo("Witch", y=10000, ticks=60)
        witch = [u for u in made if u.card == "Witch"][0]
        for skeleton in [u for u in _units(battle, 0) if u.card != "Witch"]:
            _kill(skeleton)
        _step(battle, 30)
        self.assertGreater(_hp(witch), 839)
        self.assertLessEqual(_hp(witch), 839 * 173 // 100)

    def test_mega_knight_uppercut_launches_the_target(self):
        battle, made = _evo("MegaKnight", y=12000, cards1=["Knight"])
        knight = _active(battle, 1, "Knight", 9000, 13800)
        trail = [_pos(knight)]
        for _ in range(140):
            battle.step()
            trail.append(_pos(knight))
        # Every 2nd hit throws the target ~4 tiles within the 900 ms flight; a
        # walking Knight covers about 1 tile in that time.
        jump = max(_dist(trail[i], trail[i + 18]) for i in range(len(trail) - 18))
        self.assertGreaterEqual(jump, 3000)

    def test_firecracker_sparks_keep_burning(self):
        battle, made = _evo("Firecracker", y=9000)
        golem = _frozen(battle, 1, "Golem", 9000, 14000)
        drops = _drops(battle, golem, 120)
        self.assertGreaterEqual(len([d for d in drops if 40 <= d <= 58]), 4)

    def test_battle_ram_survives_hitting_a_building(self):
        battle, made = _evo("BattleRam", y=11000, name="BattleRam")
        ram = made[0]
        cannon = _frozen(battle, 1, "Cannon", 9000, 14500)
        for _ in range(200):
            battle.step()
            if _hp(cannon) < cannon.hp.maximum:
                break
        self.assertLess(_hp(cannon), cannon.hp.maximum)
        _step(battle, 10)
        self.assertFalse(ram.dead)

    def test_skeleton_barrel_has_665_hp(self):
        battle, made = _evo("SkeletonBarrel", y=8000, ticks=25)
        self.assertEqual([u.hp.maximum for u in made], [665])

    def test_skeleton_barrel_drops_skeletons_at_three_quarters(self):
        battle, made = _evo("SkeletonBarrel", y=8000, ticks=25)
        barrel = made[0]
        barrel.hp.hit_points = 480
        before = {u.id for u in battle.units}
        _step(battle, 40)
        self.assertFalse(barrel.dead)
        self.assertGreaterEqual(len([u for u in _units(battle, 0) if u.id not in before]), 5)

    def test_cannon_barrage_hits_troops_in_front(self):
        battle, made = _evo("Cannon", y=11000, ticks=1)
        knights = [_frozen(battle, 1, "Knight", x, y)
                   for x in (2000, 5500, 9000, 12500, 16000) for y in (12500, 14500)]
        last = {k.id: _hp(k) for k in knights}
        chunks = []
        for _ in range(60):
            battle.step()
            for k in knights:
                if last[k.id] - _hp(k) > 0:
                    chunks.append(last[k.id] - _hp(k))
                last[k.id] = _hp(k)
        self.assertTrue(any(250 <= c <= 310 for c in chunks), chunks)  # 261 table, 304 wiki

    def test_lumberjack_leaves_a_ghost(self):
        battle, made = _evo("Lumberjack", y=10000, ticks=25)
        lj = made[0]
        _kill(lj)
        before = {u.id for u in battle.units}
        # The ghost rises from the rage, which breaks out of the bottle after its
        # 500 ms fall: it is there on the 11th tick, so 10 never saw it.
        _step(battle, 20)
        self.assertTrue([u for u in _units(battle, 0) if u.id not in before])

    def test_elite_barbarians_throw_a_spear_from_range(self):
        # The spear flies at a target 3-5 tiles out (centre distance minus both
        # radii). Played at y 10000 and stepped 25 ticks they had already walked to
        # 3.6 tiles of the Golem's centre, inside the 3-tile melee band, and only
        # ever hit for 384; placing the Golem as they finish deploying, 5 tiles off,
        # is the situation the claim is about.
        battle, made = _evo("EliteBarbarians", y=9500, ticks=20)
        golem = _frozen(battle, 1, "Golem", 9000, 14500)
        drops = _drops(battle, golem, 80)
        self.assertIn(220, drops)

    def test_goblin_barrel_decoy_lands_in_the_other_lane(self):
        battle, made = _evo("GoblinBarrel", x=3500, y=24000, ticks=70)
        right = [u for u in _units(battle, 0) if u.entity.x > 9000]
        self.assertEqual(sorted(u.hp.maximum for u in right), [81, 81, 81])

    def test_tesla_pulse_hits_and_stuns_on_deploy(self):
        battle = _evo_battle("Tesla")
        golem = _frozen(battle, 1, "Golem", 9000, 14500)
        _evo_ready(battle, "Tesla", 2)
        self.assertTrue(_play(battle, 0, "Tesla", 9000, 11000))
        drops = _drops(battle, golem, 70)
        self.assertTrue(any(140 <= d <= 180 for d in drops), drops)   # 148 table, 174 wiki

    def test_baby_dragon_wind_slows_enemies(self):
        def walked(evolved):
            battle = _evo_battle("BabyDragon") if evolved else _battle(["BabyDragon"])
            if evolved:
                _evo_ready(battle, "BabyDragon", 2)
            _frozen(battle, 0, "Golem", 9000, 9500)
            _play(battle, 0, "BabyDragon", 9000, 12500)
            _step(battle, 25)
            knight = _active(battle, 1, "Knight", 9000, 14500)
            _step(battle, 10)
            return _path_length(battle, knight, 20)
        self.assertLessEqual(walked(True), 0.8 * walked(False))

    def test_zap_hits_twice(self):
        battle = _evo_battle("Zap")
        golem = _frozen(battle, 1, "Golem", 9000, 14000)
        _evo_ready(battle, "Zap", 2)
        self.assertTrue(_play(battle, 0, "Zap", 9000, 14000))
        self.assertEqual(_drops(battle, golem, 40).count(192), 2)

    def test_skeleton_army_brings_a_general(self):
        battle, made = _evo("SkeletonArmy", y=10000, ticks=30)
        self.assertEqual(len(made), 16)

    def test_royal_hogs_deploy_flying(self):
        battle, made = _evo("RoyalHogs", y=10000, ticks=25)
        self.assertEqual(len(made), 4)
        self.assertTrue(all(u.entity.air for u in made))

    def test_royal_ghost_attack_summons_souldiers(self):
        battle, made = _evo("RoyalGhost", y=12000, ticks=25)
        _frozen(battle, 1, "Golem", 9000, 13800)
        before = {u.id for u in battle.units}
        _step(battle, 80)
        self.assertGreaterEqual(len([u for u in _units(battle, 0) if u.id not in before]), 2)

    def test_mortar_shell_spawns_a_goblin(self):
        battle, made = _evo("Mortar", y=8000, ticks=25)
        _frozen(battle, 1, "Golem", 9000, 14000)
        before = {u.id for u in battle.units}
        _step(battle, 160)
        new = [u for u in _units(battle, 0) if u.id not in before]
        self.assertIn(202, [u.hp.maximum for u in new])

    # Was open_("not yet modelled"): the snipe is live (evolutions/musketeer.py).
    def test_musketeer_snipes_beyond_her_range(self):
        battle, made = _evo("Musketeer", y=11500, ticks=25)
        musk = made[0]
        golem = _frozen(battle, 1, "Golem", 9000, 20000)    # 8.5 tiles: past her 6
        drops = _drops(battle, golem, 60)
        self.assertTrue(any(380 <= d <= 400 for d in drops), drops)
        self.assertLess(musk.entity.y, 13000)

    def test_valkyrie_tornado_reaches_four_tiles(self):
        battle, made = _evo("Valkyrie", y=12000, ticks=25)
        _frozen(battle, 1, "Golem", 9000, 13600)
        skeleton = _frozen(battle, 1, "Skeleton", 12500, 13000)
        _step(battle, 60)
        self.assertTrue(skeleton.dead)

    def test_skeletons_multiply_up_to_eight(self):
        battle, made = _evo("Skeletons", y=12500, ticks=25)
        _frozen(battle, 1, "Golem", 9000, 13800)
        _step(battle, 120)
        count = len(_units(battle, 0))
        self.assertGreater(count, 3)
        self.assertLessEqual(count, 8)

    def test_knight_takes_60_percent_less_when_not_attacking(self):
        battle, made = _evo("Knight", y=10000, cards1=["Zap"])
        knight = made[0]
        before = _hp(knight)
        self.assertTrue(_play(battle, 1, "Zap", knight.entity.x, knight.entity.y))
        _step(battle, 10)
        self.assertTrue(75 <= before - _hp(knight) <= 78)    # 192 x 0.4

    def test_bats_have_122_hp(self):
        battle, made = _evo("Bats", y=10000, ticks=25)
        self.assertEqual([u.hp.maximum for u in made], [122] * 5)

    def test_barbarians_have_the_base_hp(self):
        # Was "+10% HP" (the launch rule). Supercell's final August 2026 balance
        # changes leave Evo Barbarians with no bonus HP, only the rage after a hit
        # (docs/REAL_EVOLUTIONS.md, S-Aug26; Barbarian_EV1 has no HP column), so the
        # newest dated source is the base Barbarian's 716 at level 11.
        battle, made = _evo("Barbarians", y=10000, ticks=25)
        self.assertEqual(len(made), 5)
        self.assertTrue(all(_is_evolved(u) for u in made))
        self.assertEqual([u.hp.maximum for u in made], [716] * 5)


# ---------------------------------------------------------------------------
# 5. Attached riders
# ---------------------------------------------------------------------------

class AttachedRiderTest(unittest.TestCase):

    # Modelled 2026-12-01 (riders.py, attached riders).
    def test_goblin_giant_carries_two_spear_goblins(self):
        battle = _battle(["GoblinGiant"])
        _deploy(battle, 0, "GoblinGiant", 9000, 9000)
        self.assertEqual(len(_units(battle, 0)), 3)

    # Modelled 2026-12-01 (riders.py, attached riders).
    def test_goblin_giant_riders_shoot_troops(self):
        battle = _battle(["GoblinGiant"])
        _deploy(battle, 0, "GoblinGiant", 3500, 9500)
        knight = _frozen(battle, 1, "Golem", 6500, 12000)
        drops = _drops(battle, knight, 80)
        self.assertGreaterEqual(drops.count(81), 2)

    # Modelled 2026-12-01 (riders.py, attached riders).
    def test_goblin_giant_death_releases_two_spear_goblins(self):
        battle = _battle(["GoblinGiant"])
        giant = _deploy(battle, 0, "GoblinGiant", 9000, 9000, name="GoblinGiant")
        _kill(giant)
        _step(battle, 30)
        self.assertEqual(sorted(u.hp.maximum for u in _units(battle, 0)), [133, 133])

    # Modelled 2026-12-01 (riders.py, attached riders).
    def test_ram_rider_has_a_rider(self):
        battle = _battle(["RamRider"])
        _deploy(battle, 0, "RamRider", 9000, 9000)
        self.assertEqual(len(_units(battle, 0)), 2)

    # Modelled 2026-12-01 (riders.py, attached riders).
    def test_ram_rider_bola_hits_a_troop(self):
        battle = _battle(["RamRider"])
        _deploy(battle, 0, "RamRider", 9000, 10500)
        golem = _frozen(battle, 1, "Golem", 9000, 14500)
        self.assertIn(104, _drops(battle, golem, 60))

    # Modelled: BolaSnare -70% speed for 2 s (combat.apply_projectile_buff). The
    # baseline used to be the "Ram" card, but that plays the same Ram + rider body
    # (the Ram row SpawnAttaches RamRider), so it was snared too (343 vs 343): the
    # baseline is now a Hog Rider, a troop with no snare.
    def test_ram_rider_bola_snares_a_walking_troop(self):
        def walked(card):
            battle = _battle([card])
            _deploy(battle, 0, card, 6000, 9500)
            knight = _active(battle, 1, "Knight", 9000, 14500)
            _step(battle, 30)
            return _path_length(battle, knight, 20)
        self.assertLessEqual(walked("RamRider"), 0.5 * walked("HogRider"))

    def test_ram_rider_bola_prefers_a_troop_not_yet_snared(self):
        # Real game (Fandom wiki Ram_Rider): the rider throws her bola at troops
        # that are not snared before one already snared. Data: RamRider
        # IgnoreTargetsWithBuff BolaSnare, DeprioritizeTargetsWithBuff true; crforge
        # TargetPriority.priority + HitQueue.referenceDrop (the reference is dropped
        # when the bola lands, so the next throw chooses again).
        battle = _battle(["RamRider"])
        _deploy(battle, 0, "RamRider", 9000, 10500)
        near = _frozen(battle, 1, "Golem", 9000, 14000)
        far = _frozen(battle, 1, "Golem", 10500, 14600)
        bolas = {}
        for _ in range(120):
            battle.step()
            for projectile in battle.projectiles:
                if projectile.name == "RamRiderBola" and projectile.id not in bolas:
                    bolas[projectile.id] = battle.view_unit(projectile.target)
            if len(bolas) >= 2:
                break
        targets = list(bolas.values())
        self.assertEqual(len(targets), 2)
        self.assertIs(targets[0], near)
        self.assertIs(targets[1], far, "the second bola must go to the unsnared troop")

    def test_ram_rider_hp_1766(self):
        battle = _battle(["RamRider"])
        ram = _deploy(battle, 0, "RamRider", 9000, 9000)
        self.assertEqual(ram.hp.maximum, 1766)


# ---------------------------------------------------------------------------
# 6. Special cards
# ---------------------------------------------------------------------------

class HunterTest(unittest.TestCase):
    """10 pellets of 84 at level 11, 2.2 s; damage falls with distance (wiki)."""

    def test_hunter_hp_885_cost_4(self):
        battle = _battle(["Hunter"])
        self.assertEqual(battle.play_cost(0, "Hunter"), 4)
        self.assertEqual(_deploy(battle, 0, "Hunter", 9000, 11000).hp.maximum, 885)

    def test_point_blank_volley_lands_most_bullets(self):
        battle = _battle(["Hunter"])
        _deploy(battle, 0, "Hunter", 9000, 12300)
        golem = _frozen(battle, 1, "Golem", 9000, 13800)
        drops = [(t, d) for t, d in _timed_drops(battle, golem, 80) if d % TOWER_SHOT]
        first_tick = drops[0][0]
        volley = sum(d for t, d in drops if t - first_tick <= 10)
        self.assertGreaterEqual(volley, 8 * 84)
        self.assertLessEqual(volley, 10 * 84)

    def test_hunter_volley_repeats_every_2_2_s(self):
        battle = _battle(["Hunter"])
        _deploy(battle, 0, "Hunter", 9000, 12300)
        golem = _frozen(battle, 1, "Golem", 9000, 13800)
        drops = [(t, d) for t, d in _timed_drops(battle, golem, 160) if d % TOWER_SHOT]
        starts = [drops[0][0]]
        for t, _ in drops[1:]:
            if t - starts[-1] > 20:
                starts.append(t)
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        self.assertTrue(gaps and all(43 <= g <= 45 for g in gaps), gaps)


class FishermanTest(unittest.TestCase):

    def test_fisherman_hp_870_damage_194(self):
        battle = _battle(["Fisherman"])
        unit = _deploy(battle, 0, "Fisherman", 9000, 11000)
        self.assertEqual((unit.hp.maximum, unit.damage), (870, 194))

    def test_hook_drags_a_ranged_troop_to_him(self):
        battle = _battle(["Fisherman"])
        _deploy(battle, 0, "Fisherman", 9000, 8000, ticks=20)
        musk = _active(battle, 1, "Musketeer", 9000, 14500)
        y0 = musk.entity.y
        _step(battle, 80)
        self.assertLessEqual(musk.entity.y, y0 - 2000)


class PhoenixTest(unittest.TestCase):
    """Death fireball (163), egg, rebirth after 3.8 s with full stats (wiki)."""

    def _dying_phoenix(self):
        battle = _battle(["Phoenix"])
        phoenix = _deploy(battle, 0, "Phoenix", 9000, 12000)
        knight = _frozen(battle, 1, "Golem", 9000, 13600)
        _step(battle, 30)
        return battle, phoenix, knight

    def test_phoenix_hp_1052_damage_217(self):
        battle = _battle(["Phoenix"])
        unit = _deploy(battle, 0, "Phoenix", 9000, 11000)
        self.assertEqual((unit.hp.maximum, unit.damage), (1052, 217))

    def test_death_fireball_deals_163(self):
        battle, phoenix, golem = self._dying_phoenix()
        _kill(phoenix)
        self.assertIn(163, _drops(battle, golem, 30))

    def test_death_leaves_an_egg(self):
        battle, phoenix, _ = self._dying_phoenix()
        _kill(phoenix)
        _step(battle, 30)
        self.assertEqual(len(_units(battle, 0)), 1)

    def test_egg_hatches_into_a_full_phoenix(self):
        battle, phoenix, _ = self._dying_phoenix()
        _kill(phoenix)
        _step(battle, 60)                # 3 s: still an egg
        self.assertNotIn(1052, [u.hp.maximum for u in _units(battle, 0)])
        _step(battle, 30)                # 4.5 s
        self.assertIn(1052, [u.hp.maximum for u in _units(battle, 0)])


class VoidTest(unittest.TestCase):
    """5 elixir; three strikes that hit harder the fewer targets (wiki, 2026-10 notes)."""

    def test_void_costs_5(self):
        self.assertEqual(_battle(["Void"]).play_cost(0, "Void"), 5)

    def test_lone_target_takes_three_strikes_of_696(self):
        battle = _battle(["Void"])
        golem = _frozen(battle, 1, "Golem", 9000, 14000)
        self.assertTrue(_play(battle, 0, "Void", 9000, 14000))
        self.assertEqual(_drops(battle, golem, 100).count(696), 3)

    def test_three_targets_take_307_each(self):
        battle = _battle(["Void"])
        golems = [_frozen(battle, 1, "Golem", x, 14000) for x in (8000, 9000, 10000)]
        self.assertTrue(_play(battle, 0, "Void", 9000, 14000))
        drops = {g.id: [] for g in golems}
        last = {g.id: _hp(g) for g in golems}
        for _ in range(100):
            battle.step()
            for g in golems:
                if _hp(g) < last[g.id]:
                    drops[g.id].append(last[g.id] - _hp(g))
                last[g.id] = _hp(g)
        self.assertEqual([drops[g.id].count(307) for g in golems], [3, 3, 3])

    def test_lone_crown_tower_takes_97_per_strike(self):
        battle = _battle(["Void"])
        tower = _tower(battle, 1, "left")
        self.assertTrue(_play(battle, 0, "Void", 3500, 25500))
        self.assertEqual(_drops(battle, tower, 100).count(97), 3)


class VinesTest(unittest.TestCase):

    def test_vines_costs_3(self):
        self.assertEqual(_battle(["Vines"]).play_cost(0, "Vines"), 3)

    def test_vines_hold_a_walking_golem(self):
        battle = _battle(["Vines"])
        golem = _active(battle, 1, "Golem", 9000, 14500)
        _step(battle, 25)
        self.assertTrue(_play(battle, 0, "Vines", golem.entity.x, golem.entity.y))
        _step(battle, 22)
        p0 = _pos(golem)
        _step(battle, 20)
        self.assertLess(_dist(p0, _pos(golem)), 50)

    def test_vines_damage(self):
        battle = _battle(["Vines"])
        golem = _frozen(battle, 1, "Golem", 9000, 14000)
        self.assertTrue(_play(battle, 0, "Vines", 9000, 14000))
        self.assertEqual(_drops(battle, golem, 80).count(153), 2)


class GoblinCurseTest(unittest.TestCase):
    """2 elixir; 35/s for 6 s (10/s to crown towers); victims return as Goblins (wiki)."""

    def test_goblin_curse_costs_2(self):
        self.assertEqual(_battle(["GoblinCurse"]).play_cost(0, "GoblinCurse"), 2)

    def test_curse_deals_about_210_over_six_seconds(self):
        battle = _battle(["GoblinCurse"])
        golem = _frozen(battle, 1, "Golem", 9000, 14000)
        self.assertTrue(_play(battle, 0, "GoblinCurse", 9000, 14000))
        cursed = sum(d for d in _drops(battle, golem, 140) if d % TOWER_SHOT)
        self.assertTrue(190 <= cursed <= 230, cursed)

    def test_cursed_skeleton_returns_as_a_friendly_goblin(self):
        battle = _battle(["GoblinCurse"])
        _frozen(battle, 1, "Skeleton", 9000, 14000)
        self.assertTrue(_play(battle, 0, "GoblinCurse", 9000, 14000))
        _step(battle, 120)
        self.assertIn(202, [u.hp.maximum for u in _units(battle, 0)])

    def test_curse_on_a_crown_tower_deals_about_60(self):
        battle = _battle(["GoblinCurse"])
        tower = _tower(battle, 1, "left")
        self.assertTrue(_play(battle, 0, "GoblinCurse", 3500, 25500))
        _step(battle, 140)
        self.assertTrue(50 <= tower.hp.maximum - _hp(tower) <= 70)


class SpiritEmpressTest(unittest.TestCase):
    """>=6 elixir: flying form for 6; otherwise ground form for 3; 1121 HP (wiki)."""

    def _play_with(self, elixir):
        battle = _battle(["SpiritEmpress"])
        before = {u.id for u in battle.units}
        ok = _play(battle, 0, "SpiritEmpress", 9000, 9000, elixir=elixir)
        paid = elixir - battle.sides[0].elixir
        _step(battle, 30)
        return ok, paid, [u for u in _units(battle, 0) if u.id not in before]

    @open_("not yet modelled: Spirit Empress elixir variant")
    def test_with_seven_elixir_she_flies_for_six(self):
        ok, paid, made = self._play_with(7 * ELIXIR)
        self.assertTrue(ok)
        self.assertEqual(paid, 6 * ELIXIR)
        self.assertEqual([(u.hp.maximum, u.entity.air) for u in made], [(1121, True)])

    @open_("not yet modelled: Spirit Empress elixir variant")
    def test_with_four_elixir_she_walks_for_three(self):
        ok, paid, made = self._play_with(4 * ELIXIR)
        self.assertTrue(ok)
        self.assertEqual(paid, 3 * ELIXIR)
        self.assertEqual([(u.hp.maximum, u.entity.air) for u in made], [(1121, False)])

    def test_with_two_elixir_she_is_refused(self):
        ok, paid, made = self._play_with(2 * ELIXIR)
        self.assertFalse(ok)
        self.assertEqual((paid, made), (0, []))


class RoninTest(unittest.TestCase):
    """5 elixir; 1779 HP, 371 damage; parries a melee hit every 3.5 s for 2x (wiki)."""

    def test_ronin_costs_5(self):
        self.assertEqual(_battle(["Ronin"]).play_cost(0, "Ronin"), 5)

    def test_ronin_hp_1779_damage_371(self):
        battle = _battle(["Ronin"])
        ronin = _active(battle, 0, "Ronin", 9000, 11000)
        self.assertEqual((ronin.hp.maximum, ronin.damage), (1779, 371))

    def test_parry_blocks_a_knight_and_returns_double(self):
        battle = _battle(["Ronin"])
        ronin = _active(battle, 0, "Ronin", 9000, 12500)
        knight = _active(battle, 1, "Knight", 9000, 14000)
        knight_drops = []
        last_k = _hp(knight)
        first_hit_seen = False
        for _ in range(120):
            battle.step()
            if _hp(knight) < last_k:
                knight_drops.append(last_k - _hp(knight))
            last_k = _hp(knight)
            if knight.entity.state == S.ATTACKING:
                first_hit_seen = True
        self.assertTrue(first_hit_seen)
        self.assertIn(404, knight_drops)

    def test_parry_never_blocks_a_ranged_shot(self):
        battle = _battle(["Ronin"])
        ronin = _active(battle, 0, "Ronin", 9000, 12500)
        musk = _active(battle, 1, "Musketeer", 9000, 17500)
        drops = _drops(battle, ronin, 60)
        # Every Musketeer shot lands in full (217 wiki, 218 by the engine's
        # rounding): no parried hit, no reflection.
        self.assertGreaterEqual(len([d for d in drops if d in (217, 218)]), 2)
        self.assertEqual(_hp(musk), musk.hp.maximum)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
