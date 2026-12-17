"""Damage / kill calculator: spell vs unit at level, hits to kill, crown-tower damage.

Two sources of numbers, both exact for what they describe:

* ``source="engine"`` (the default; what a policy playing in crsim needs): every
  number is *measured* on the engine itself, once per (card, level), and cached.
  A unit's hit points are read off a body the engine spawns at that level; a
  spell's damage is the hit-point loss it deals to a Golem (a big ground body,
  so no spell overkills it) and to a Tower Princess, cast by ``Battle.play_card``
  from a real hand at that level. So the calculator agrees with the simulator
  by construction, including the places where the simulator disagrees with the
  live game (``ENGINE_VS_REAL``).
* ``source="real"``: the live game's level-11 numbers from
  ``src/crsim/data/real_game/real_game_stats.json`` (the fandom wiki Cards
  table, retrieved 2026-11-30; docs/REAL_GAME_STATS.md). Other levels scale the
  level-11 value by the engine's own level curve for that card (every card's
  stats grow by the same per-level table, so the ratio is the game's ratio).

Crown-tower reduction: a spell's tower damage is its own crown-tower share
(``crown_tower_damage_percent``, Fireball -77 % -> 23 %), rounded up the way the
engine rounds it (``combat.crown_tower_damage``). The engine source measures it
directly on a tower.

Typical use (the 2.8 Hog expert)::

    calc = Calc()
    calc.spell_damage("Fireball", 11)              # 688
    calc.kills(("Fireball", "Log"), "Witch")        # True: 688 + 268 >= 839
    calc.cheapest_kill(hp=760, spells=("Fireball", "Log", "IceSpirits"))
"""

import json
import math
import os
from functools import lru_cache

#: Deck spellings of the spells and the cheap damage cards the calculator knows,
#: mapped to one canonical name. (A spell card is named by its deck spelling or
#: its projectile row: ``Fireball`` / ``FireballSpell``, ``Log`` / ``LogProjectileRolling``.)
CANON = {
    "FireballSpell": "Fireball", "Fireball": "Fireball",
    "LogProjectileRolling": "Log", "Log": "Log", "TheLog": "Log", "The Log": "Log",
    "ArrowsSpell": "Arrows", "Arrows": "Arrows",
    "Zap": "Zap", "RocketSpell": "Rocket", "Rocket": "Rocket",
    "SnowballSpell": "Snowball", "Snowball": "Snowball", "GiantSnowball": "Snowball",
    "IceSpirits": "IceSpirits", "IceSpirit": "IceSpirits",
}

#: Spells the calculator measures (canonical name -> card cost).
SPELL_COSTS = {"Fireball": 4, "Log": 2, "Arrows": 3, "Zap": 2, "Rocket": 6, "Snowball": 2}

#: Live-game display names (real_game_stats.json keys) of the canonical spells and
#: of unit rows whose engine name differs from it.
REAL_NAMES = {
    "Log": "The Log", "Snowball": "Giant Snowball",
    "IceSpirits": "Ice Spirit", "HogRider": "Hog Rider", "MiniPekka": "Mini P.E.K.K.A.",
    "Pekka": "P.E.K.K.A.", "Skeleton": "Skeletons", "Goblin": "Goblins",
    "SpearGoblin": "Spear Goblins", "Minion": "Minions", "Bat": "Bats",
    "BabyDragon": "Baby Dragon", "ElectroWizard": "Electro Wizard", "IceWizard": "Ice Wizard",
    "DarkWitch": "Night Witch", "AxeMan": "Executioner", "Assassin": "Bandit",
    "RageBarbarian": "Lumberjack", "EliteArcher": "Magic Archer", "Ghost": "Royal Ghost",
    "IceGolemite": "Ice Golem", "SkeletonDragon": "Skeleton Dragons", "MegaMinion": "Mega Minion",
    "MegaKnight": "Mega Knight", "DartGoblin": "Dart Goblin", "Archer": "Archers",
    "Barbarian": "Barbarians", "AngryBarbarian": "Elite Barbarians", "Valkyrie": "Valkyrie",
    "FireSpirits": "Fire Spirit", "ElectroSpirit": "Electro Spirit", "Firecracker": "Firecracker",
    "Princess": "Princess", "Witch": "Witch", "Wizard": "Wizard", "Musketeer": "Musketeer",
    "Knight": "Knight", "Bomber": "Bomber", "Hunter": "Hunter", "Prince": "Prince",
    "DarkPrince": "Dark Prince", "Guard": "Guards", "Cannon": "Cannon", "Tesla": "Tesla",
    "InfernoTower": "Inferno Tower", "Tombstone": "Tombstone", "BombTower": "Bomb Tower",
}

#: Where the engine and the live game differ at level 11 (measured by this module;
#: docs/REAL_GAME_STATS.md lists the causes). Kept as data so a test pins it and a
#: data fix shows up as a changed pin, not as a silent drift. Empty since the
#: card-data merge (2026-12-02): it moved The Log from 614/123
#: to the live 268/35, Arrows' tower damage 93 -> 75 and Zap's 58 -> 48.
ENGINE_VS_REAL = {}
#: Spells checked equal in both sources at level 11: (damage, crown-tower damage).
ENGINE_EQUALS_REAL = {"Fireball": (688, 159), "Log": (268, 35), "Arrows": (366, 75),
                      "Zap": (192, 48)}

_REAL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                          "data", "real_game", "real_game_stats.json")


def canon(name):
    """The canonical spell / damage-card name of a deck spelling (else ``name``)."""
    return CANON.get(name, name)


def hits_to_kill(damage, hp):
    """Hits of ``damage`` that take ``hp`` to zero (``math.inf`` for no damage)."""
    if hp <= 0:
        return 0
    if damage <= 0:
        return math.inf
    return int(math.ceil(hp / float(damage)))


# -- engine measurements ---------------------------------------------------------

_FILLER = ("HogRider", "Knight", "Musketeer", "Cannon", "Skeletons", "IceSpirits", "Fireball",
           "Log", "Arrows", "Zap")


def _deck_with(card):
    deck = [card]
    for c in _FILLER:
        if len(deck) == 8:
            break
        if canon(c) != canon(card) and c != card:
            deck.append(c)
    return tuple(deck)


@lru_cache(maxsize=None)
def engine_unit_hp(row, level=11):
    """Hit points of one body of ``row`` spawned by the engine at ``level``."""
    from crsim import battle as _battle
    b = _battle.Battle(seed=1, levels=(level, level), start_cooldown=False)
    k = len(b.units)
    b._spawn(1, row, 9000, 24000, level=level)
    bodies = [u for u in b.units[k:] if u.hp is not None]
    if not bodies:
        raise KeyError("the engine spawns no body for %r" % (row,))
    return int(bodies[0].hp.maximum)


@lru_cache(maxsize=None)
def engine_tower_hp(level=11, king=False):
    from crsim import battle as _battle
    b = _battle.Battle(seed=1, levels=(level, level), king_levels=(level, level),
                       start_cooldown=False)
    kind = "king" if king else "princess"
    return int(next(u.hp.maximum for u in b.units if u.side == 1 and u.kind == kind))


_SPELL_DECK_NAME = {"Fireball": "Fireball", "Log": "Log", "Arrows": "Arrows", "Zap": "Zap",
                    "Rocket": "Rocket", "Snowball": "Snowball"}


@lru_cache(maxsize=None)
def engine_spell_hit(spell, level=11, tower=False):
    """Hit-point loss one cast of ``spell`` at ``level`` deals to a level-11 Golem
    (``tower`` False) or to a level-11 enemy Tower Princess (True)."""
    from crsim.bridge import Bridge
    spell = canon(spell)
    name = _SPELL_DECK_NAME[spell]
    deck = _deck_with(name)
    br = Bridge(decks=(deck, deck), levels=(level, 11), seed=5, start_cooldown=False)
    b = br.battle
    hand = [name] + [c for c in deck[1:4]]
    if not br.set_hand(0, hand):
        raise KeyError(spell)
    card = br.get_hand(0)[0]
    b.step()
    if tower:
        victim = next(u for u in b.units if u.side == 1 and u.kind == "princess"
                      and getattr(u, "slot", None) == "left")
    else:
        k = len(b.units)
        b._spawn(1, "Golem", 9000, 22000, level=11)
        victim = b.units[k]
    x, y = victim.entity.x, victim.entity.y
    if spell in ("Log", "BarbLog"):
        y -= 1500                       # a rolling spell starts short of its target
    hp0 = victim.hp.hit_points
    b.sides[0].elixir = 100000
    if not b.play_card(0, card, x, y):
        raise RuntimeError("the engine refused %s" % spell)
    for _ in range(140):                # 7 s: the slowest spell (Rocket) has landed
        b.step()
    return int(hp0 - victim.hp.hit_points)


# -- live-game (level 11) numbers ------------------------------------------------------

@lru_cache(maxsize=1)
def _real_cards():
    with open(_REAL_PATH, encoding="utf-8") as fh:
        return json.load(fh)["cards"]


def _real_field(name, field):
    card = _real_cards().get(REAL_NAMES.get(name, name)) or {}
    table = card.get("wiki_cards_table") or {}
    v = table.get(field)
    if isinstance(v, dict):
        v = v.get("value")
    if v is None:
        raise KeyError("%s has no live-game %s" % (name, field))
    return v


class Calc:
    """Spell damage, unit/tower hit points and kill checks at given levels."""

    def __init__(self, source="engine"):
        if source not in ("engine", "real"):
            raise ValueError("source must be 'engine' or 'real'")
        self.source = source

    # -- numbers ------------------------------------------------------------------

    def spell_damage(self, spell, level=11):
        spell = canon(spell)
        eng = engine_spell_hit(spell, level)
        if self.source == "engine":
            return eng
        return self._real_scaled(spell, "damage_11", eng, engine_spell_hit(spell, 11))

    def spell_tower_damage(self, spell, level=11):
        """Damage to a crown tower (the crown-tower reduction applied)."""
        spell = canon(spell)
        eng = engine_spell_hit(spell, level, True)
        if self.source == "engine":
            return eng
        return self._real_scaled(spell, "crown_damage_11", eng, engine_spell_hit(spell, 11, True))

    def unit_hp(self, row, level=11):
        eng = engine_unit_hp(row, level)
        if self.source == "engine":
            return eng
        return self._real_scaled(row, "hp_11", eng, engine_unit_hp(row, 11))

    def tower_hp(self, level=11, king=False):
        return engine_tower_hp(level, king)

    @staticmethod
    def _real_scaled(name, field, eng_at_level, eng_at_11):
        real11 = _real_field(name, field)
        if eng_at_11 <= 0:
            return int(real11)
        return int(round(real11 * eng_at_level / float(eng_at_11)))

    # -- kill checks -----------------------------------------------------------------

    def total_damage(self, spells, level=11):
        return sum(self.spell_damage(s, level) for s in spells)

    def kills(self, spells, row=None, level=11, unit_level=11, hp=None):
        """Whether ``spells`` (cast together) kill one body of ``row`` (or ``hp``)."""
        if hp is None:
            hp = self.unit_hp(row, unit_level)
        return self.total_damage(spells, level) >= hp

    def spell_hits_to_kill(self, spell, row=None, level=11, unit_level=11, hp=None, tower=False):
        """Casts of ``spell`` that kill ``row`` / ``hp`` (``tower``: a princess tower)."""
        if tower:
            hp = self.tower_hp(unit_level) if hp is None else hp
            return hits_to_kill(self.spell_tower_damage(spell, level), hp)
        if hp is None:
            hp = self.unit_hp(row, unit_level)
        return hits_to_kill(self.spell_damage(spell, level), hp)

    def cheapest_kill(self, hp, spells, level=11):
        """The cheapest subset of ``spells`` whose damage reaches ``hp``: (cost, tuple)
        or None. Each spell is used at most once (one card in hand)."""
        spells = [canon(s) for s in spells if canon(s) in SPELL_COSTS]
        best = None
        n = len(spells)
        for mask in range(1, 1 << n):
            pick = tuple(spells[i] for i in range(n) if mask >> i & 1)
            if self.total_damage(pick, level) >= hp:
                cost = sum(SPELL_COSTS[s] for s in pick)
                if best is None or (cost, len(pick)) < (best[0], len(best[1])):
                    best = (cost, pick)
        return best

    def finishes_tower(self, spell, tower_hp, level=11):
        return self.spell_tower_damage(spell, level) >= tower_hp


#: The process-wide engine calculator the expert uses.
ENGINE = Calc("engine")
