"""Per-episode match setups for training: decks, evolution slots, levels, tower troops.

``CrsimEnv(sampler=...)`` draws one :class:`Setup` per episode from an
:class:`EpisodeSampler`, from a generator derived from the episode's battle seed
(so a run stays a pure function of its seed, and the env's own draws are the
same with or without a sampler). With ``sampler=None`` (the default) nothing
here runs and the env plays its fixed ``decks`` / ``levels`` / ``tower_troops``.

What is sampled (each side independently: the opponent's deck, levels and tower
troop are separate draws, optionally from another pool):

* **Deck.** ``"meta"``: one of :data:`META_DECKS` (30 current-meta archetypes,
  each with its evolution cards, its source and the date it was compiled);
  ``"random"``: a random legal deck (:func:`random_deck`); ``"mixed"``: meta with
  probability ``meta_prob``, else random; ``"fixed"``: the env's ``decks``.
* **Evolution slots.** Since 2026-03-16 a deck has one Evo slot, one Hero slot
  and one Wild slot (Evo, Hero or Champion) (Supercell, March update 2026;
  the development notes section 0). So a deck carries at most 2 evolutions and at
  most 2 champions, and evolutions + champions <= 3. A meta deck flags its listed
  evolution cards; a random deck flags 0-2 of its cards that have a live
  evolution (``evolution.evolved_spell``), at most 3 - champions. The flags go to
  ``Battle(slot_flags=...)``. ``evolutions=False`` drops every flag.
  Hero cards are not sampled: ``Battle(heroes=...)`` is one set for both sides,
  so a per-side Hero slot is not expressible yet.
* **Levels.** ``"tournament"``: every card, king and tower troop at 11 (the
  tournament standard); ``"ladder"``: a ladder-like spread (:func:`ladder_levels`);
  ``"fixed"``: the env's ``levels`` / ``king_levels`` / ``card_levels``.
* **Tower troop.** ``"princess"``, ``"random"`` (uniform over the four
  selections in ``tower_troops.TOWER_TROOPS``), a list of selections to draw
  from, or ``"fixed"`` (the env's ``tower_troops``).

Card names are the engine's deck names (``card_data_all.CARD_RARITY`` keys:
``Assassin`` is the Bandit, ``Ghost`` the Royal Ghost, ``EliteArcher`` the Magic
Archer, ``RageBarbarian`` the Lumberjack, ``IceGolemite`` the Ice Golem,
``AngryBarbarians`` the Elite Barbarians, ``AxeMan`` the Executioner,
``DarkWitch`` the Night Witch, ``ZapMachine`` the Sparky, ``DartBarrell`` the
Flying Machine, ``BarbLog`` the Barbarian Barrel). ``test_rl_decks`` plays every
card of every pool deck through the env.
"""

from collections import namedtuple
from dataclasses import dataclass, field

from crsim import tower_troops as _tt
from crsim.card_data_all import CARD_RARITY
from crsim.evolution import EVOLUTION_SLOT, MAX_EVOLUTION_SLOTS, evolved_spell

DECK_SIZE = 8
MAX_CHAMPIONS = 2
#: Evo slot + Hero slot + Wild slot: evolutions and champions share three slots.
MAX_SPECIAL_SLOTS = 3

MetaDeck = namedtuple("MetaDeck", ("name", "cards", "evolutions", "source", "date"))

# -- sources ------------------------------------------------------------------------

_SRC_BFA = ("bestforandroid.com/clash-royale-decks (RoyaleAPI win rates 2026-05-01..14; "
            "fetched 2026-12-02)")
_SRC_EVO = ("evolution picks: timesaver.gg/blog/clash-royale-tier-list (Season 89, "
            "RoyaleTracker data 2026-11-14; top evos Mortar, Battle Ram, Goblin Cage, "
            "Royal Ghost, Zap)")
_SRC_ARCH = ("well-known community archetype (RoyaleAPI / Deck Shop popular-deck lists), "
             "compiled from the archetype's standard list; not checked against Season 89 "
             "usage (RoyaleAPI returns 403 to automated clients)")

# 30 current-meta decks. ``evolutions`` are the cards in the Evo/Wild slots; every one
# has a live evolution. Dates are when the list was compiled for this pool.
META_DECKS = (
    MetaDeck("Hog 2.6 Cycle", ("HogRider", "Musketeer", "IceGolemite", "IceSpirits",
                               "Skeletons", "Cannon", "Fireball", "Log"),
             ("Cannon", "Skeletons"), _SRC_BFA + "; " + _SRC_EVO, "2026-12-02"),
    MetaDeck("Royal Giant Mega Knight", ("RoyalGiant", "MegaKnight", "MightyMiner",
                                         "ElectroWizard", "Earthquake", "Lightning",
                                         "SkeletonDragons", "Tornado"),
             ("RoyalGiant", "MegaKnight"), _SRC_BFA, "2026-12-02"),
    MetaDeck("LavaLoon", ("LavaHound", "Balloon", "MegaMinion", "SkeletonDragons",
                          "Tombstone", "Fireball", "Arrows", "SkeletonKing"),
             (), _SRC_BFA + " (no card of the list has a live evolution)", "2026-12-02"),
    MetaDeck("X-Bow Cycle", ("Xbow", "Tesla", "IceGolemite", "Knight", "Archer",
                             "Skeletons", "Log", "Fireball"),
             ("Tesla", "Knight"), _SRC_BFA, "2026-12-02"),
    MetaDeck("Mortar Bait", ("Mortar", "GoblinBarrel", "Princess", "GoblinGang",
                             "SkeletonArmy", "Knight", "Log", "Rocket"),
             ("Mortar", "GoblinBarrel"), _SRC_BFA + "; " + _SRC_EVO, "2026-12-02"),
    MetaDeck("PEKKA Bridge Spam", ("Pekka", "Assassin", "Ghost", "EliteArcher",
                                   "BattleRam", "ElectroWizard", "Zap", "Poison"),
             ("BattleRam", "Ghost"), _SRC_BFA + "; " + _SRC_EVO, "2026-12-02"),
    MetaDeck("Log Bait", ("GoblinBarrel", "Princess", "GoblinGang", "Knight",
                          "InfernoTower", "IceSpirits", "Rocket", "Log"),
             ("GoblinBarrel", "Knight"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Golem Night Witch", ("Golem", "DarkWitch", "BabyDragon", "RageBarbarian",
                                   "Tornado", "Lightning", "MegaMinion", "BarbLog"),
             ("BabyDragon", "RageBarbarian"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Splashyard", ("Graveyard", "Poison", "IceWizard", "BabyDragon", "Tornado",
                            "Tombstone", "Knight", "BarbLog"),
             ("BabyDragon", "Knight"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Miner Poison Control", ("Miner", "Poison", "Log", "Valkyrie", "Bats",
                                      "Musketeer", "InfernoTower", "IceSpirits"),
             ("Valkyrie", "Bats"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Miner Wall Breakers", ("Miner", "Wallbreakers", "Ghost", "EliteArcher",
                                     "BombTower", "SpearGoblins", "Fireball", "Log"),
             ("Wallbreakers", "Ghost"), _SRC_ARCH + "; " + _SRC_EVO, "2026-12-02"),
    MetaDeck("Royal Hogs Recruits", ("RoyalHogs", "RoyalRecruits", "DartBarrell",
                                     "GoblinCage", "Fireball", "Zap", "BarbLog",
                                     "ElectroSpirit"),
             ("RoyalRecruits", "GoblinCage"), _SRC_ARCH + "; " + _SRC_EVO, "2026-12-02"),
    MetaDeck("Giant Double Prince", ("Giant", "Prince", "DarkPrince", "ElectroWizard",
                                     "MegaMinion", "Arrows", "Fireball", "Miner"),
             ("Giant",), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Goblin Giant Sparky", ("GoblinGiant", "ZapMachine", "DarkPrince",
                                     "MegaMinion", "ElectroDragon", "Zap", "Rage",
                                     "Fireball"),
             ("GoblinGiant", "ElectroDragon"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Lumberloon Freeze", ("Balloon", "RageBarbarian", "Freeze", "Bowler",
                                   "IceGolemite", "Tornado", "Log", "BabyDragon"),
             ("RageBarbarian", "BabyDragon"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Three Musketeers Ram", ("ThreeMusketeers", "BattleRam", "Elixir Collector",
                                      "IceGolemite", "MiniPekka", "Assassin", "Snowball",
                                      "Zap"),
             ("BattleRam", "Snowball"), _SRC_ARCH + "; " + _SRC_EVO, "2026-12-02"),
    MetaDeck("Hog Earthquake Firecracker", ("HogRider", "Earthquake", "Firecracker",
                                            "Valkyrie", "Cannon", "Skeletons",
                                            "IceSpirits", "Log"),
             ("Firecracker", "Valkyrie"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Elixir Golem Healer", ("ElixirGolem", "BattleHealer", "ElectroDragon",
                                     "DarkWitch", "BabyDragon", "Rage", "Tornado",
                                     "BarbLog"),
             ("ElectroDragon", "BabyDragon"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Electro Giant Phoenix", ("ElectroGiant", "Tornado", "Lightning", "Bowler",
                                       "Phoenix", "BarbLog", "Bats", "GoldenKnight"),
             ("ElectroGiant", "Bats"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Mega Knight Miner", ("MegaKnight", "Miner", "Wallbreakers", "Bats",
                                   "SpearGoblins", "InfernoDragon", "Zap", "Fireball"),
             ("MegaKnight", "Wallbreakers"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Royal Giant Fisherman", ("RoyalGiant", "Fisherman", "Hunter",
                                       "ElectroSpirit", "Lightning", "Log", "Skeletons",
                                       "Phoenix"),
             ("RoyalGiant", "Hunter"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Goblin Drill Cycle", ("GoblinDrill", "Bomber", "Wallbreakers", "Tesla",
                                    "Knight", "Fireball", "Log", "Skeletons"),
             ("GoblinDrill", "Bomber"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Hog Executioner Tornado", ("HogRider", "AxeMan", "Tornado", "Rocket",
                                         "IceSpirits", "Zap", "Knight", "Cannon"),
             ("AxeMan", "Knight"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Graveyard Freeze", ("Graveyard", "Freeze", "IceWizard", "Valkyrie",
                                  "Tombstone", "Poison", "BarbLog", "Bats"),
             ("Valkyrie", "Bats"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Balloon Cycle", ("Balloon", "Musketeer", "IceGolemite", "IceSpirits",
                               "Skeletons", "BombTower", "Log", "Snowball"),
             ("Musketeer", "IceSpirits"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Little Prince Hog", ("HogRider", "LittlePrince", "Firecracker", "Cannon",
                                   "IceSpirits", "Skeletons", "Log", "Fireball"),
             ("Firecracker", "Cannon"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Lava Phoenix", ("LavaHound", "Phoenix", "Balloon", "MinionHorde",
                              "InfernoDragon", "Arrows", "Zap", "Tombstone"),
             ("InfernoDragon", "MinionHorde"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Giant Skeleton Witch", ("GiantSkeleton", "Miner", "Witch", "BarbLog",
                                      "Fireball", "Tornado", "Hunter", "IceSpirits"),
             ("Witch", "Hunter"), _SRC_ARCH, "2026-12-02"),
    MetaDeck("Boss Bandit Ram", ("BattleRam", "BossBandit", "Ghost", "EliteArcher",
                                 "Valkyrie", "Zap", "Poison", "Pekka"),
             ("BattleRam", "Valkyrie"), _SRC_ARCH + "; " + _SRC_EVO, "2026-12-02"),
    MetaDeck("Elite Barbarians Ram", ("AngryBarbarians", "BattleRam", "MegaKnight",
                                      "Bats", "Zap", "Fireball", "SpearGoblins", "Ghost"),
             ("AngryBarbarians", "BattleRam"), _SRC_ARCH, "2026-12-02"),
    # The classic 2.8 Hog Cycle (avg 2.75): the deck the RL agent and the hog28
    # expert (crsim.rl.experts.hog28) play; the engine's default HOG_CYCLE_2_8 in
    # deck spellings. Evolution picks: Knight and Skeletons, the usual 2.8 evos.
    MetaDeck("Hog 2.8 Cycle", ("HogRider", "Musketeer", "Knight", "Cannon", "IceSpirits",
                               "Skeletons", "Fireball", "Log"),
             ("Knight", "Skeletons"), _SRC_ARCH, "2026-12-02"),
)

#: The 2.8 Hog Cycle preset by name (also in META_DECKS).
HOG_28 = next(d for d in META_DECKS if d.name == "Hog 2.8 Cycle")

# -- the random-deck catalogue --------------------------------------------------------

#: Catalogue rows that are not ladder deck cards: the four tower troops, rows with no
#: generated table (``play_card`` refuses them), event-only and Super/chess variants,
#: and the long-removed Heal spell.
NOT_DECK_CARDS = frozenset((
    "King_PrincessTowers", "King_CannonTowers", "King_KnifeTowers", "King_ChefTowers",
    "GoblinRocketSilo", "SkeletonWarriors_SpookyChess", "TriWizards", "SuperKnight",
    "WarmSpell", "GoblinPartyRocket", "GlobalLightning", "GlobalClone",
    "SuperArcher", "SuperEliteArcher", "SuperHogRider", "SuperHogRiderTerry",
    "SuperIceGolemite", "SuperLavaHound", "SuperMiniPekka", "SuperWitch",
    "RoyalRecruits_Chess", "MergeMaiden", "MergeMaiden_Mounted", "MergeMaiden_Normal",
    "MiniSparkys", "Heal",
))

CATALOGUE = tuple(sorted(name for name in CARD_RARITY if name not in NOT_DECK_CARDS))
CHAMPIONS = frozenset(name for name in CATALOGUE if CARD_RARITY[name] == "Champion")
EVO_CARDS = frozenset(name for name in CATALOGUE if evolved_spell(name) is not None)


def slot_flags(cards, evolutions):
    """The deck's ``Battle`` slot flags: EVOLUTION_SLOT on each card in ``evolutions``."""
    evolutions = set(evolutions)
    return tuple(EVOLUTION_SLOT if card in evolutions else 0 for card in cards)


def check_deck(cards, evolutions=()):
    """Raise ValueError unless ``cards`` is a legal deck with ``evolutions`` slotted."""
    cards = tuple(cards)
    if len(cards) != DECK_SIZE or len(set(cards)) != DECK_SIZE:
        raise ValueError("a deck is %d different cards: %r" % (DECK_SIZE, cards))
    champions = sum(1 for card in cards if card in CHAMPIONS)
    if champions > MAX_CHAMPIONS:
        raise ValueError("a deck has at most %d champions: %r" % (MAX_CHAMPIONS, cards))
    evolutions = tuple(evolutions)
    if len(evolutions) > MAX_EVOLUTION_SLOTS or len(set(evolutions)) != len(evolutions):
        raise ValueError("a deck has at most %d evolutions: %r"
                         % (MAX_EVOLUTION_SLOTS, evolutions))
    if len(evolutions) + champions > MAX_SPECIAL_SLOTS:
        raise ValueError("evolutions and champions share %d slots: %r, %r"
                         % (MAX_SPECIAL_SLOTS, cards, evolutions))
    for card in evolutions:
        if card not in cards:
            raise ValueError("evolution %r is not in the deck" % (card,))
        if evolved_spell(card) is None:
            raise ValueError("%r has no live evolution" % (card,))
    return cards, evolutions


def random_deck(rng, evolution_counts=(0.1, 0.3, 0.6)):
    """A random legal deck and its evolutions.

    Eight different catalogue cards with at most two champions; then 0, 1 or 2
    evolution slots (drawn with ``evolution_counts`` probabilities, capped by the
    deck's evolution-capable cards and by 3 - champions), filled with random
    evolution-capable cards of the deck.
    """
    while True:
        picks = rng.choice(len(CATALOGUE), size=DECK_SIZE, replace=False)
        cards = tuple(CATALOGUE[int(i)] for i in picks)
        champions = sum(1 for card in cards if card in CHAMPIONS)
        if champions <= MAX_CHAMPIONS:
            break
    capable = [card for card in cards if card in EVO_CARDS]
    want = int(rng.choice(len(evolution_counts), p=_normalised(evolution_counts)))
    room = min(want, len(capable), MAX_EVOLUTION_SLOTS, MAX_SPECIAL_SLOTS - champions)
    evolutions = ()
    if room > 0:
        chosen = rng.choice(len(capable), size=room, replace=False)
        evolutions = tuple(capable[int(i)] for i in sorted(chosen))
    return cards, evolutions


def _normalised(weights):
    total = float(sum(weights))
    return [float(w) / total for w in weights]


# -- levels -----------------------------------------------------------------------------

TOURNAMENT_LEVEL = 11
#: King levels a ladder-like opponent stands at, with their weights (upper ladder / Path
#: of Legends band; level 16 is the cap since the 2025 level-16 update).
LADDER_KING_LEVELS = (11, 12, 13, 14, 15, 16)
LADDER_KING_WEIGHTS = (0.05, 0.10, 0.20, 0.30, 0.25, 0.10)
#: A card's level below its king's: 0, 1 or 2 with these weights.
LADDER_CARD_GAP_WEIGHTS = (0.55, 0.30, 0.15)
MIN_LEVEL, MAX_LEVEL = 9, 16


def ladder_levels(rng, cards, king=None):
    """(king level, side card level, {card: level}, tower level) for a ladder-like side.

    The king level is drawn from ``LADDER_KING_LEVELS`` unless given; each card is
    0-2 levels below it (``card_level_floor`` in the engine still lifts a
    Legendary/Champion to its rarity's first level). The side level (``Battle``
    ``levels``) is the king's; the per-card levels go to ``card_levels``.
    """
    if king is None:
        king = int(rng.choice(LADDER_KING_LEVELS, p=_normalised(LADDER_KING_WEIGHTS)))
    gaps = rng.choice(len(LADDER_CARD_GAP_WEIGHTS), size=len(cards),
                      p=_normalised(LADDER_CARD_GAP_WEIGHTS))
    card_levels = {card: int(max(MIN_LEVEL, min(MAX_LEVEL, king - int(gap))))
                   for card, gap in zip(cards, gaps)}
    tower_gap = int(rng.choice(len(LADDER_CARD_GAP_WEIGHTS),
                               p=_normalised(LADDER_CARD_GAP_WEIGHTS)))
    return king, king, card_levels, king - tower_gap


# -- the sampler ------------------------------------------------------------------------

# Hog Rider counters by role, for weighting the opponent pool towards the decks a
# Hog player must play around (``EpisodeSampler(opponent_weighting="hog_counters")``).
HOG_COUNTERS = {
    "building": frozenset(("Cannon", "Tesla", "Tombstone", "InfernoTower", "BombTower",
                           "GoblinCage", "Mortar", "Xbow", "GoblinHut", "Furnace")),
    "melee": frozenset(("MiniPekka", "Pekka", "MegaKnight", "Hunter", "GoldenKnight",
                        "Ghost", "Valkyrie")),
    "swarm": frozenset(("SkeletonArmy", "GoblinGang", "MinionHorde", "Goblins",
                        "Guards", "Bats")),
    "splash": frozenset(("Witch", "Wizard", "DarkWitch", "IceWizard", "ElectroWizard",
                         "Executioner", "AxeMan", "Bowler")),
}


def hog_counter_weight(cards):
    """1 + the number of Hog-counter roles (building, melee killer, swarm, splash
    caster) the deck covers: 1 for a deck with none, 5 for one with all four."""
    cards = set(cards)
    return 1.0 + sum(1.0 for role in HOG_COUNTERS.values() if cards & role)


OPPONENT_WEIGHTINGS = (None, "uniform", "hog_counters")
DECK_MODES = ("fixed", "meta", "random", "mixed")
LEVEL_MODES = ("fixed", "tournament", "ladder")
TOWER_MODES = ("fixed", "princess", "random")


@dataclass(frozen=True)
class Setup:
    """One episode's match setup, per team (index 0 and 1)."""
    decks: tuple
    slot_flags: tuple
    deck_names: tuple
    levels: object = None
    king_levels: tuple = (11, 11)
    card_levels: object = None
    tower_troops: object = None
    tower_levels: object = None


@dataclass(frozen=True)
class SideDraw:
    deck: tuple
    evolutions: tuple
    deck_name: str
    level: object
    king_level: object
    card_levels: object
    tower_troop: object
    tower_level: object


@dataclass(frozen=True)
class EpisodeSampler:
    """What a ``CrsimEnv`` draws per episode (see the module docstring).

    ``opponent_decks`` / ``opponent_meta_prob`` default to the learner's; the two
    sides are always independent draws. ``meta_decks`` restricts the meta pool
    (deck names). Picklable, so it crosses ``SubprocVecEnv``'s spawn.
    """
    decks: str = "mixed"
    meta_prob: float = 0.5
    opponent_decks: str = None
    opponent_meta_prob: float = None
    levels: str = "tournament"
    tower_troops: object = "princess"
    evolutions: bool = True
    meta_decks: tuple = field(default=None)
    #: the opponent's meta draw: None/"uniform", or "hog_counters" (weights from
    #: :func:`hog_counter_weight`, so decks with a building, a melee Hog killer, a
    #: swarm and a splash caster come up most).
    opponent_weighting: str = None

    def __post_init__(self):
        for mode in (self.decks, self.opponent_decks or self.decks):
            if mode not in DECK_MODES:
                raise ValueError("decks must be one of %s, got %r" % (DECK_MODES, mode))
        if self.levels not in LEVEL_MODES:
            raise ValueError("levels must be one of %s, got %r" % (LEVEL_MODES, self.levels))
        if isinstance(self.tower_troops, str):
            if self.tower_troops not in TOWER_MODES:
                raise ValueError("tower_troops must be one of %s or a list, got %r"
                                 % (TOWER_MODES, self.tower_troops))
        else:
            object.__setattr__(self, "tower_troops",
                               tuple(_tt.selection_name(t) for t in self.tower_troops))
        if self.opponent_weighting not in OPPONENT_WEIGHTINGS:
            raise ValueError("opponent_weighting must be one of %s, got %r"
                             % (OPPONENT_WEIGHTINGS, self.opponent_weighting))
        if self.meta_decks is not None:
            names = {deck.name for deck in META_DECKS}
            unknown = [n for n in self.meta_decks if n not in names]
            if unknown:
                raise ValueError("unknown meta decks %r" % (unknown,))
            object.__setattr__(self, "meta_decks", tuple(self.meta_decks))

    @classmethod
    def from_spec(cls, spec):
        """None/"off" -> None; a sampler; a dict of fields; or a deck mode string."""
        if spec is None or spec is False or spec in ("", "off", "none"):
            return None
        if isinstance(spec, cls):
            return spec
        if isinstance(spec, str):
            return cls(decks=spec)
        if isinstance(spec, dict):
            return cls(**spec)
        raise ValueError("unknown sampler spec %r" % (spec,))

    def _pool(self):
        if self.meta_decks is None:
            return META_DECKS
        return tuple(d for d in META_DECKS if d.name in self.meta_decks)

    def _deck(self, rng, mode, meta_prob, fixed, weighting=None):
        if mode == "mixed":
            mode = "meta" if rng.random() < meta_prob else "random"
        if mode == "meta":
            pool = self._pool()
            if weighting == "hog_counters":
                w = [hog_counter_weight(d.cards) for d in pool]
                total = sum(w)
                u, acc, i = rng.random() * total, 0.0, 0
                for i, wi in enumerate(w):
                    acc += wi
                    if u < acc:
                        break
                deck = pool[i]
            else:
                deck = pool[int(rng.integers(len(pool)))]
            return deck.cards, deck.evolutions, deck.name
        if mode == "random":
            cards, evolutions = random_deck(rng)
            return cards, evolutions, "random"
        cards, flags = fixed
        evolutions = tuple(c for c, f in zip(cards, flags or ()) if f & EVOLUTION_SLOT)
        return tuple(cards), evolutions, "fixed"

    def _side(self, rng, role, fixed_deck, fixed_levels, fixed_tower, king=None):
        if role == "agent":
            mode, meta_prob = self.decks, self.meta_prob
        else:
            mode = self.opponent_decks or self.decks
            meta_prob = (self.meta_prob if self.opponent_meta_prob is None
                         else self.opponent_meta_prob)
        cards, evolutions, name = self._deck(
            rng, mode, meta_prob, fixed_deck,
            weighting=self.opponent_weighting if role == "opponent" else None)
        if not self.evolutions:
            evolutions = ()
        if self.levels == "tournament":
            level = king_level = TOURNAMENT_LEVEL
            card_levels, tower_level = None, TOURNAMENT_LEVEL
        elif self.levels == "ladder":
            king_level, level, card_levels, tower_level = ladder_levels(rng, cards, king)
        else:
            level, king_level, card_levels = fixed_levels
            tower_level = None
        if self.tower_troops == "fixed":
            troop, tower_level = fixed_tower
        elif self.tower_troops == "princess":
            troop = _tt.PRINCESS
        else:
            pool = (tuple(_tt.TOWER_TROOPS) if self.tower_troops == "random"
                    else self.tower_troops)
            troop = pool[int(rng.integers(len(pool)))]
        if tower_level is not None and troop is not None:
            spec = _tt.tower_troop(troop)
            tower_level = max(spec.min_level, min(spec.max_level, int(tower_level)))
        return SideDraw(cards, evolutions, name, level, king_level, card_levels,
                        troop, tower_level)

    def sample(self, rng, agent_team, fixed):
        """The episode's :class:`Setup`; ``fixed`` is the env's own setup
        (decks, slot_flags, levels, king_levels, card_levels, tower_troops,
        tower_levels), read only for the "fixed" modes."""
        decks, flags, levels, kings, card_levels, troops, tower_levels = fixed
        draws = {}
        agent_king = None
        for role in ("agent", "opponent"):
            team = agent_team if role == "agent" else 1 - agent_team
            fixed_levels = (None if levels is None else levels[team],
                            kings[team],
                            None if card_levels is None else card_levels[team])
            fixed_tower = (None if troops is None else troops[team],
                           None if tower_levels is None else tower_levels[team])
            fixed_deck = (decks[team], None if flags is None else flags[team])
            king = None
            if role == "opponent" and agent_king is not None:
                # Ladder matchmaking pairs similar king levels: within one of the learner's.
                king = int(max(LADDER_KING_LEVELS[0],
                               min(LADDER_KING_LEVELS[-1],
                                   agent_king + int(rng.integers(-1, 2)))))
            draw = self._side(rng, role, fixed_deck, fixed_levels, fixed_tower, king)
            if role == "agent" and self.levels == "ladder":
                agent_king = draw.king_level
            draws[team] = draw
        sides = (draws[0], draws[1])
        level_pairs = tuple(d.level for d in sides)
        card_level_pairs = tuple(d.card_levels or {} for d in sides)
        tower_pairs = tuple(d.tower_troop for d in sides)
        tower_level_pairs = tuple(d.tower_level for d in sides)
        return Setup(
            decks=tuple(d.deck for d in sides),
            slot_flags=tuple(slot_flags(d.deck, d.evolutions) for d in sides),
            deck_names=tuple(d.deck_name for d in sides),
            levels=None if None in level_pairs else level_pairs,
            king_levels=tuple(d.king_level if d.king_level is not None else 11
                              for d in sides),
            card_levels=card_level_pairs if any(card_level_pairs) else None,
            tower_troops=None if None in tower_pairs else tower_pairs,
            tower_levels=None if None in tower_level_pairs else tower_level_pairs,
        )
