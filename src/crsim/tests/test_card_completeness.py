"""Card completeness: every real-game card is fully present in a plain Battle.

The card list is every entry of src/crsim/data/real_game/real_game_stats.json
(the Fandom snapshot of the real game, retrieved 2026-11-30: ladder cards,
champions, event "Super" cards, and the five tower troops), plus every shipped
evolution (crsim/data/legacy/gamedata.json ``evolvedSpellsData``, 34) and every
shipped hero form (src/crsim/data/hero_forms, 18).

Each card is driven through a running Battle (towers silenced so only the card
under test acts) and these checks are recorded, one subTest per card per check:

  name     ``play_card`` by the real display name is accepted
  id       ``bridge.card_id(display)`` is the shipped id of that card, and a deck
           built from ``bridge.card_name(id)`` plays with an effect (and, for a
           troop, the real body count)
  elixir   the play charges the real elixir cost (Mirror: Knight's 3 + 1)
  effect   the play produces something: a body, a zone, a projectile, a hit
           point change, a status, a displacement (no accepted-but-nothing play)
  count    a troop card deploys the real number of bodies (wiki Count; Goblin
           Gang 3+3, Rascals 1+2), counted from the play's queued formation
  damage   it damages a stunned enemy Knight (or a crown tower) within 30 s,
           for every card that deals damage in the real game
  dies     troop bodies die to damage; buildings expire on their real lifetime;
           a spell's zones / projectiles / pending entries run out
  death    the real death effect fires (spawn, blast, rage zone, elixir)
  evo      the evolved form plays when slotted   (pending until integrated)
  ability  a hero / champion ability activates and changes something
           (pending where the engine has no code path for that ability)
  bridge   a play shows up in ``Bridge.snapshot()`` with the card's own id
  vision   the detector class list (vision/harness/dataset_classes.py) has a
           class for the card's on-field sprite
  multi    ``vision/harness/events.MULTI_UNIT_CARDS`` membership matches the
           real body count (> 1)
  tower    a tower troop can be selected for a Battle

A check that does not apply to a card is N/A ("-" in the matrix). Known
failures are listed per check in ``KNOWN_FAIL`` with the card names; each
check has a passing test (every other card), an ``expectedFailure`` test over
exactly the listed cards (a full fix flips it to an unexpected success), and a
staleness test that fails when a listed card starts passing (remove it from
the list).

``python test_card_completeness.py --matrix`` prints the markdown matrix used
by docs/CARD_COMPLETENESS.md.
"""

import functools
import inspect
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(os.path.dirname(HERE))
ROOT = os.path.dirname(SRC)
sys.path.insert(0, SRC)
sys.path.insert(0, os.path.join(ROOT, "vision"))

from crsim import bridge as B  # noqa: E402
from crsim import state as S  # noqa: E402
from crsim.battle import Battle  # noqa: E402
from crsim.card_data_all import HERO_BY_BASE, resolve  # noqa: E402
from crsim.card_data_all import cost as engine_cost  # noqa: E402

try:
    from harness.dataset_classes import DATASET_CLASSES  # noqa: E402
    from harness.events import MULTI_UNIT_CARDS, card_key, is_multi_unit  # noqa: E402
    VISION_OK = True
except Exception:  # pragma: no cover - vision package unavailable
    DATASET_CLASSES, MULTI_UNIT_CARDS, VISION_OK = (), frozenset(), False

    def card_key(card):
        return str(card).lower().replace(" ", "-")

    def is_multi_unit(card, multi_unit_cards=()):
        return False

STUNNED = 10 ** 9
X = 3500             # the left lane
Y_PLAY = 10500       # own half, 4.5 tiles short of the target
Y_TARGET = 15000     # the stunned enemy Knight, still on our side of the river
FULL = 100000        # 10 elixir

# --------------------------------------------------------------------------
# The real-game card list
# --------------------------------------------------------------------------

with open(os.path.join(SRC, "crsim", "data", "real_game", "real_game_stats.json"),
          encoding="utf-8") as _stream:
    REAL = json.load(_stream)
with open(os.path.join(SRC, "crsim", "data", "legacy", "gamedata.json"), encoding="utf-8") as _stream:
    GAMEDATA = json.load(_stream)


def _real(card, key):
    entry = REAL["cards"][card]
    for source in ("wiki_cards_table", "wiki_page"):
        value = entry.get(source, {}).get(key)
        if isinstance(value, dict) and value.get("value") is not None:
            return value["value"]
    return None


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


CARDS = sorted(REAL["cards"])
TOWER_TROOPS = sorted(c for c in CARDS if _real(c, "type") == "Tower Troop")
PLAYABLE = [c for c in CARDS if c not in TOWER_TROOPS]
CHAMPIONS = sorted(c for c in CARDS if _real(c, "rarity") == "Champion")

# Real spell cards (wiki type), plus the two the wiki leaves untyped/typed oddly.
SPELLS = {c for c in CARDS if _real(c, "type") == "Spell"} | {"Heal"}

# Real elixir: the wiki "Cards" table, else the card page, else RoyaleAPI.
def real_cost(card):
    if card == "Mirror":
        return None   # variable: the mirrored card's cost + 1
    cost = _real(card, "cost")
    if cost is None:
        cost = (REAL["crapi_cards"].get(card) or {}).get("elixir")
    return cost


def real_count(card):
    """Bodies on deploy in the real game (wiki Count; mixed cards summed)."""
    # Goblinstein is the monster plus its Doctor (two bodies, one card).
    mixed = {"Goblin Gang": 6, "Rascals": 3, "Goblinstein": 2}
    if card in mixed:
        return mixed[card]
    count = _real(card, "count")
    if count is None:
        raw = REAL["cards"][card].get("wiki_attributes_raw", {}).get("primary", {})
        match = re.search(r"\d+", raw.get("Count", "") or "")
        count = int(match.group()) if match else 1
    return int(count)


# The shipped id of each display name (gamedata englishName, punctuation-blind).
_BY_ENGLISH = {}
for _item in GAMEDATA["items"]["spells"]:
    if _item.get("englishName") and _item.get("id") is not None:
        _BY_ENGLISH.setdefault(_norm(_item["englishName"]), []).append(
            (int(_item["id"]), _item["name"]))
# Where the shipped table lists several rows under one English name, the
# deck card is the plain one (the others are the Spooky-Chess / global /
# mounted variants).
ID_OVERRIDES = {"Clone": 28000013, "Lightning": 28000007,
                "Royal Recruits": 26000047, "Spirit Empress": 28000025}


def expected_id(card):
    if card in ID_OVERRIDES:
        return ID_OVERRIDES[card]
    rows = _BY_ENGLISH.get(_norm(card))
    if not rows:
        return None
    sc_key = (REAL["crapi_cards"].get(card) or {}).get("sc_key")
    for cid, name in rows:
        if name == sc_key:
            return cid
    return min(rows)[0]


# Evolutions (34) and hero forms (18) from the shipped tables.
_ENGLISH_BY_NAME = {i["name"]: i.get("englishName") for i in GAMEDATA["items"]["spells"]}
_DISPLAY_BY_NORM = {_norm(c): c for c in REAL["cards"]}
EVOLUTIONS = sorted(_DISPLAY_BY_NORM.get(_norm(_ENGLISH_BY_NAME.get(i["name"])),
                                         _ENGLISH_BY_NAME.get(i["name"]) or i["name"])
                    for i in GAMEDATA["items"]["spells"] if i.get("evolvedSpellsData"))
HEROES = sorted({
    "Balloon", "Barbarian Barrel", "Berserker", "Bowler", "Dark Prince",
    "Electro Wizard", "Magic Archer", "Giant", "Goblins", "Ice Golem",
    "Ice Wizard", "Knight", "Mega Minion", "Mini P.E.K.K.A.", "Musketeer",
    "Tombstone", "Valkyrie", "Wizard"})
# The hero body row where the card's resolved row is not HERO_BY_BASE's key.
HERO_ROW = {"Barbarian Barrel": "BarbLogBarbarianHero", "Goblins": "GoblinHero"}
assert len(os.listdir(os.path.join(SRC, "crsim", "data", "hero_forms"))) == 2 * len(HEROES)

# Cards that deal no damage in the real game (support / copy / economy).
NO_DAMAGE = {"Clone", "Elixir Collector", "Heal", "Mirror", "Warmth"}

# Real death effects (wiki "Death Damage", card pages, and the shipped client
# tables' death_spawn columns): kind is what is observed after the kill.
# Furnace left 2026-12-02: the reworked troop (furnace_rework.toml) publishes no
# death spawn; the 2023 building row did.
# Cannon Cart left 2026-12-16: it becomes the broken cannon at half its hit points
# (ActionRunActionAtHealth 50), so a cart killed outright leaves nothing.
DEATH = {
    "Balloon": "damage", "Barbarian Hut": "spawn", "Battle Ram": "spawn",
    "Bomb Tower": "damage", "Elixir Collector": "elixir",
    "Elixir Golem": "spawn", "Giant Skeleton": "damage",
    "Goblin Cage": "spawn", "Goblin Drill": "spawn", "Goblin Hut": "spawn",
    "Golem": "spawn", "Ice Golem": "damage", "Lava Hound": "spawn",
    "Lumberjack": "zone", "Night Witch": "spawn", "Party Hut": "spawn",
    "Phoenix": "spawn", "Skeleton Barrel": "spawn", "Super Ice Golem": "damage",
    "Super Lava Hound": "spawn", "Suspicious Bush": "spawn", "Tombstone": "spawn",
}

# The detector class for each card whose sprite name is not its card key.
VISION_CLASS = {
    "Archers": "archer", "Barbarians": "barbarian", "Bats": "bat",
    "Elite Barbarians": "elite-barbarian", "Goblin Gang": "spear-goblin",
    "Goblins": "goblin", "Guards": "guard", "Minion Horde": "minion",
    "Minions": "minion", "Rascals": "rascal-boy", "Royal Hogs": "royal-hog",
    "Royal Recruits": "royal-recruit", "Skeleton Army": "skeleton",
    "Skeleton Dragons": "skeleton-dragon", "Skeletons": "skeleton",
    "Spear Goblins": "spear-goblin", "Three Musketeers": "musketeer",
    "Wall Breakers": "wall-breaker", "Zappies": "zappy",
    "Elixir Golem": "elixir-golem-big", "Phoenix": "phoenix-big",
    "Mini P.E.K.K.A.": "mini-pekka", "P.E.K.K.A.": "pekka",
    "Tower Princess": "queen-tower", "Cannoneer": "cannoneer-tower",
    "Dagger Duchess": "dagger-duchess-tower", "Baby Goblins": "baby-goblin",
    "Heal Spirit": "heal-spirit", "Mirror": None,
}

CHECKS = ("name", "id", "elixir", "effect", "count", "damage", "dies", "death", "evo",
          "ability", "bridge", "vision", "multi", "tower")

OWNER = {
    "name": "real-data", "id": "bridge-tools", "elixir": "real-data",
    "effect": "engine-battle", "count": "real-data", "damage": "engine-battle", "dies": "engine-battle",
    "death": "engine-battle", "evo": "evolutions", "ability": "hero-abilities",
    "bridge": "bridge-tools", "vision": "vision-train", "multi": "vision-runtime",
    "tower": "tower-troops",
}

# --------------------------------------------------------------------------
# Known failures per check (see docs/CARD_COMPLETENESS.md)
# --------------------------------------------------------------------------

# Known failures that pass in some runs: test_<check>_known_failures_still_fail ignores them.
# Bowler's hero ability depends on where its first roll lands against the twin battle.
FLAKY = {"ability": {"Bowler"}}

KNOWN_FAIL = {
    # 2026-12-02 (data-shipped merged with main): the shipped rows and the
    # Minion Giant display alias made these pass (were listed):
    # ability Golden Knight; bridge Spirit Empress, Wizard Trio; count Minion Giant,
    # Ronin, Spirit Empress; damage Minion Giant, Party Rocket, Ronin, Spirit Empress,
    # Wizard Trio; dies Minion Giant, Ronin, Spirit Empress, Vines, Wizard Trio; effect
    # Minion Giant, Ronin, Spirit Empress, Vines, Wizard Trio; elixir Minion Giant,
    # Ronin, Vines, Void, Wizard Trio; id Heal Spirit, Spirit Empress; name Minion
    # Giant, Ronin, Vines, Wizard Trio
    "name": [
        "Rocket Silo", "Super Knight",
    ],
    "id": [
        "Heal", "Minion Giant", "Rocket Silo", "Ronin", "Super Knight", "Vines",
        "Wizard Trio",
    ],
    "elixir": [
        "Rocket Silo", "Super Knight",
    ],
    "effect": [
        "Rocket Silo", "Super Knight",
    ],
    "count": [
        "Super Knight", "Wizard Trio",
    ],
    # Goblin Curse, Vines and Void deal their card_effects damage since the
    # new-cards hooks (2026-12-02 merge): measured passing, removed.
    "damage": [
        "Barbarian Launcher", "Rocket Silo", "Super Knight",
    ],
    "dies": [
        "Goblin Drill", "Rocket Silo", "Super Knight",
    ],
    "death": [],
    "evo": [],
    "ability": [
        "Bowler", "Goblins", "Knight",
    ],
    "bridge": [
        "Minion Giant", "Rocket Silo", "Ronin", "Super Knight",
    ],
    "vision": [
        "Heal", "Santa Hog Rider", "Super Archers", "Super Ice Golem", "Super Knight",
        "Super Lava Hound", "Super Magic Archer", "Super Mini P.E.K.K.A.",
        "Super Witch", "Warmth", "Wizard Trio",
    ],
    "multi": [],
    "tower": [],
}


# --------------------------------------------------------------------------
# Measurement
# --------------------------------------------------------------------------

PASS, FAIL, NA, PENDING = "pass", "fail", "n/a", "pending"


from crsim.card_effects import is_event_only  # noqa: E402


def _silence_towers(battle):
    for unit in battle.units:
        if unit.kind in ("king", "princess"):
            unit.hold_fire = True
            unit.activation_delay_ms = -1
            unit.target.targeting_component_active = False


def _spawn_stunned(battle, side, card, x, y):
    before = {u.id for u in battle.units}
    battle._spawn(side, card, x, y)
    new = [u for u in battle.units if u.id not in before]
    for unit in new:
        unit.stun_until_ms = STUNNED
    return new[0] if new else None


def _battle(card, heroes=None, bridge=False):
    if card == "Mirror":
        deck = ("Mirror", "Knight") * 4
    elif card == "Clone":
        deck = ("Clone", "Knight") * 4
    else:
        deck = (card,) * 8
    kwargs = dict(decks=(deck, ("Knight",) * 8), heroes=heroes)
    if bridge:
        # The Bridge now opens with the real 4.5 s start lock (start_cooldown=True);
        # every scenario plays on tick 0, so the lock is off here as in Battle.
        host = B.Bridge(start_cooldown=False, **kwargs)
        battle = host.battle
    else:
        host = None
        battle = Battle(**kwargs)
    if is_event_only(card):
        # An event card (Warmth, Party Rocket, Wizard Trio, Rocket Silo) is
        # refused on the ladder (card_effects); the matrix plays it as the event
        # battle it belongs to.
        battle.card_effects.ladder = False
    _silence_towers(battle)
    battle.sides[0].hand.slots = [0, 1, 2, 3]
    battle.sides[0].hand.queue = [4, 5, 6, 7]
    battle.sides[0].elixir = FULL
    return battle, host


def _tower_shot(projectile):
    owner = getattr(projectile, "owner", None)
    return owner is not None and getattr(owner, "kind", None) in ("king", "princess")


class Watch:
    """Everything a play changes, tick by tick."""

    def __init__(self, battle):
        self.battle = battle
        self.baseline = {u.id for u in battle.units}
        self.hp = {u.id: (u.hp.hit_points if u.hp else None) for u in battle.units}
        self.side = {u.id: u.side for u in battle.units}
        self.pos = {u.id: (u.entity.x, u.entity.y) for u in battle.units}
        self.projectiles = {id(p) for p in battle.projectiles}
        self.created = []           # (tick, unit)
        self.new_projectiles = set()
        self.zones = set()
        self.enemy_damage = 0
        self.friendly_heal = 0
        self.statuses = False
        self.moved = False
        self.elixir_jump = False
        self.elixir = [s.elixir for s in battle.sides]

    def step(self, ticks):
        battle = self.battle
        for _ in range(ticks):
            battle.step(continue_after_end=True)
            live = {u.id: u for u in battle.units}
            for uid, old in list(self.hp.items()):
                unit = live.get(uid)
                if unit is None:
                    if self.side.get(uid) == 1 and old:
                        self.enemy_damage += old   # killed this tick
                    del self.hp[uid]
                    continue
                now = unit.hp.hit_points if unit.hp else None
                if old is not None and now is not None:
                    if now < old and unit.side == 1:
                        self.enemy_damage += old - now
                    if now > old and unit.side == 0:
                        self.friendly_heal += now - old
                self.hp[uid] = now
            for uid, unit in live.items():
                if uid not in self.side:
                    self.side[uid] = unit.side
                    self.hp[uid] = unit.hp.hit_points if unit.hp else None
                    if uid not in self.baseline:
                        self.created.append((battle.tick, unit))
                if unit.status_buffs:
                    self.statuses = True
                if uid in self.pos and uid in self.baseline:
                    px, py = self.pos[uid]
                    if abs(unit.entity.x - px) + abs(unit.entity.y - py) > 0:
                        self.moved = True
            for projectile in battle.projectiles:
                if _tower_shot(projectile):
                    continue
                if id(projectile) not in self.projectiles:
                    self.projectiles.add(id(projectile))
                    self.new_projectiles.add(projectile.name)
            for zone in battle.zones:
                self.zones.add(zone.card)
            for side in (0, 1):
                elixir = battle.sides[side].elixir
                if elixir - self.elixir[side] > 3000:
                    self.elixir_jump = True
                self.elixir[side] = elixir

    def own_created(self):
        return [u for _, u in self.created if u.side == 0]

    def signature(self):
        return (tuple(sorted(u.row for u in self.own_created())),
                tuple(sorted(self.new_projectiles)), tuple(sorted(self.zones)))

    def any_effect(self):
        return bool(self.created or self.new_projectiles or self.zones
                    or self.enemy_damage or self.friendly_heal or self.statuses
                    or self.moved)


def _is_troop(card):
    """A real troop card that deploys bodies (not a spell, building or tower troop)."""
    return (card in PLAYABLE and card not in SPELLS and card != "Mirror"
            and _real(card, "type") not in ("Building", "Spell"))


# Cards with a minimum range are played farther back, outside their blind spot.
# The Mortar's MinimumRange 3500 is measured edge to edge (its 600 radius plus the
# Knight's 500), so at Y_PLAY the Knight 4500 away sits inside it (3400 edge to
# edge) and the real Mortar would not fire either (real: 3.5-tile blind spot,
# clashroyale.fandom.com/wiki/Mortar). 6500 away it fires.
PLAY_POINTS = {"Mortar": (X, Y_TARGET - 6500)}


def _play_point(card):
    if card in PLAY_POINTS:
        return PLAY_POINTS[card]
    return (X, Y_TARGET) if card in SPELLS else (X, Y_PLAY)


def _prepare(battle, card):
    """The stunned enemy Knight, plus (for spells) a stunned, hurt friendly Knight."""
    enemy = _spawn_stunned(battle, 1, "Knight", X, Y_TARGET)
    friend = None
    if card in SPELLS or card == "Clone":
        friend = _spawn_stunned(battle, 0, "Knight", X - 600, Y_TARGET - 600)
        if friend is not None and friend.hp is not None:
            friend.hp.hit_points = friend.hp.maximum // 2
    return enemy, friend


def _play(battle, card, name=None):
    """Plays ``name`` (default the display name); Mirror/Clone get their setup."""
    side = battle.sides[0]
    if card == "Mirror":
        battle.play_card(0, "Knight", X, Y_PLAY)
        battle.step()
        side.elixir = FULL
    spent = side.spent
    x, y = _play_point(card)
    if card == "Clone":
        x, y = X - 600, Y_TARGET - 600
    ok = battle.play_card(0, name or card, x, y)
    return ok, side.spent - spent


@functools.lru_cache(maxsize=None)
def scenario_main(card):
    """Plays by display name: acceptance, elixir, effect (5 s), damage (30 s)."""
    battle, _ = _battle(card)
    _prepare(battle, card)
    watch = Watch(battle)
    queued = len(battle.pending_spawns)
    ok, spent = _play(battle, card)
    formation = len(battle.pending_spawns) - queued
    watch.step(100)
    effect = watch.any_effect()
    signature = watch.signature()
    watch.step(500)
    return dict(ok=ok, spent=spent, effect=effect, signature=signature, formation=formation,
                damage=watch.enemy_damage, zones=sorted(watch.zones),
                bodies=len(watch.own_created()))


@functools.lru_cache(maxsize=None)
def scenario_id(card):
    cid = expected_id(card)
    if cid is None:
        return dict(cid=None)
    try:
        mapped = B.card_id(card)
    except KeyError:
        mapped = None
    name = B.card_name(cid)
    battle, _ = _battle(card if card in ("Mirror", "Clone") else name)
    _prepare(battle, card)
    watch = Watch(battle)
    queued = len(battle.pending_spawns)
    ok, _ = _play(battle, card, name=None if card in ("Mirror", "Clone") else name)
    formation = len(battle.pending_spawns) - queued
    watch.step(100)
    return dict(cid=cid, mapped=mapped, name=name, ok=ok, effect=watch.any_effect(),
                formation=formation,
                signature=watch.signature())


def _lifetime_ms(card):
    raw = REAL["cards"][card].get("wiki_attributes_raw", {}).get("primary", {})
    text = raw.get("Lifetime")
    if not text:
        return None
    minutes = re.search(r"(\d+)\s*min", text)
    seconds = re.search(r"(\d+)\s*sec", text)
    return 1000 * (60 * int(minutes.group(1)) if minutes else 0) + (
        1000 * int(seconds.group(1)) if seconds else 0)


@functools.lru_cache(maxsize=None)
def scenario_death(card):
    """Kills the play's bodies with damage, then watches for the death effect."""
    battle, _ = _battle(card)
    _play(battle, card)
    for _ in range(100):
        battle.step(continue_after_end=True)
    bodies = [u for u in battle.units
              if u.side == 0 and u.kind not in ("king", "princess") and not u.dead
              and u.hp is not None and u.entity.targetable]
    if not bodies:
        return dict(bodies=0)
    first = bodies[0]
    # The killer must hit air (area damage validates on the attacker's row).
    enemy = _spawn_stunned(battle, 1, "Musketeer", first.entity.x,
                           min(first.entity.y + 1200, 31000))
    watch = Watch(battle)
    ids = {u.id for u in bodies}
    killed_at = None
    for tick in range(40):
        alive = [u for u in battle.units if u.id in ids and not u.dead and not u.removed]
        if not alive:
            killed_at = tick
            break
        for unit in alive:
            battle.deal_area_damage(enemy, unit.entity.x, unit.entity.y, 200,
                                    10 ** 6, 10 ** 6, battle._new_id())
        watch.step(1)
    watch.step(100)
    return dict(bodies=len(bodies), killed=killed_at is not None,
                spawned=len(watch.own_created()), damage=watch.enemy_damage,
                zones=sorted(watch.zones), elixir=watch.elixir_jump)


@functools.lru_cache(maxsize=None)
def scenario_expire(card):
    """A building left alone must expire; a spell's effect must run out."""
    battle, _ = _battle(card)
    ok, _ = _play(battle, card)
    if card in SPELLS:
        for _ in range(300):
            battle.step(continue_after_end=True)
        shots = [p.name for p in battle.projectiles if not _tower_shot(p)]
        return dict(done=not battle.zones and not battle.pending_spells and not shots,
                    zones=[z.card for z in battle.zones] + shots)
    for _ in range(20):
        battle.step(continue_after_end=True)
    own = [u for u in battle.units if u.side == 0 and u.kind == "building"]
    ids = {u.id for u in own}
    life = _lifetime_ms(card) or 60000
    for _ in range((life + 5000) // 50):
        battle.step(continue_after_end=True)
    left = [u.row for u in battle.units if u.id in ids and not u.dead]
    return dict(done=bool(ids) and not left, bodies=len(ids), left=left)


@functools.lru_cache(maxsize=None)
def scenario_bridge(card):
    cid = expected_id(card)
    battle, host = _battle(card, bridge=True)
    ok, _ = _play(battle, card)
    seen = set()
    for _ in range(10):
        host.step(10)
        for unit in host.snapshot()["units"]:
            if unit["team"] == 0:
                seen.add(unit["card_id"])
    return dict(cid=cid, ok=ok, seen=sorted(i for i in seen if i is not None))


def _ability_supported(row):
    """Whether the engine has any code path for this unit row's ability: an
    effect registered in the shared ability system (crsim.abilities), or a row
    of Battle.activate_ability's legacy table."""
    if row is None:
        return False
    try:
        from crsim import abilities, champion_abilities, hero_abilities  # noqa: F401
        ability = abilities.ability_of_row(row)
        if ability is not None and abilities.registered(ability.name):
            return True
    except ImportError:
        pass
    source = inspect.getsource(Battle.activate_ability)
    return ('"%s"' % row) in source


def _ability_run(card, heroes, activate):
    battle, _ = _battle(card, heroes=heroes)
    _play(battle, card)
    for _ in range(80):
        battle.step(continue_after_end=True)
    own = [u for u in battle.units if u.side == 0 and u.kind not in ("king", "princess")
           and not u.dead]
    target = own[0] if own else None
    if target is not None:
        _spawn_stunned(battle, 1, "Knight", target.entity.x,
                       min(target.entity.y + 3500, 31000))
        for _ in range(25):
            battle.step(continue_after_end=True)
    hero = None
    for unit in own:
        if heroes is None or unit.hero_form:
            hero = unit
            break
    watch = Watch(battle)
    accepted = None
    if hero is not None and activate:
        accepted = battle.activate_ability(hero.id)
    rows = set()
    dashed = False
    hidden = False
    path = []
    for _ in range(60):
        watch.step(1)
        if hero is not None:
            rows.add(hero.row)
            dashed = dashed or hero.entity.state in (S.DASHING, S.JUMPING)
            hidden = (hidden or not (hero.entity.targetable & 1)
                      or getattr(hero, "damage_reduction_percent", 0) > 0)
            path.append((hero.entity.x, hero.entity.y))
    return dict(hero=hero.row if hero else None, accepted=accepted,
                created=len(watch.created), projectiles=len(watch.new_projectiles),
                zones=len(watch.zones), damage=watch.enemy_damage,
                heal=watch.friendly_heal, rows=len(rows), dashed=dashed,
                hidden=hidden, path=path,
                statuses=bool(hero is not None and hero.status_buffs))


@functools.lru_cache(maxsize=None)
def scenario_ability(card):
    heroes = None
    if card in HEROES:
        heroes = frozenset({card, resolve(card), B.card_name(expected_id(card))})
    on = _ability_run(card, heroes, True)
    off = _ability_run(card, heroes, False)
    return on, off


def _jumped(on, off):
    """The ability moved the body more than 2 tiles off the twin's path."""
    return any(abs(a[0] - b[0]) + abs(a[1] - b[1]) > 2000 for a, b in zip(on, off))


def evolutions_supported():
    params = inspect.signature(Battle.__init__).parameters
    return any("evo" in name for name in params)


def tower_troops_supported():
    params = inspect.signature(Battle.__init__).parameters
    return any("tower" in name and "king" not in name for name in params)


def _vision_class(card):
    if card in VISION_CLASS:
        return VISION_CLASS[card]
    key = card_key(card).replace(".", "")
    for candidate in (key, key[:-1] if key.endswith("s") else key):
        if candidate in DATASET_CLASSES:
            return candidate
    return key


@functools.lru_cache(maxsize=None)
def measure(card):
    """{check: (status, detail)} for one card."""
    out = {}
    playable = card in PLAYABLE

    if playable:
        main = scenario_main(card)
        out["name"] = (PASS if main["ok"] else FAIL,
                       "" if main["ok"] else "play_card(%r) refused (row %r)"
                       % (card, resolve(card)))
        real = real_cost(card)
        if card == "Mirror":
            real = 3 + 1
        if not main["ok"]:
            out["elixir"] = (FAIL, "not playable; engine cost %r, real %r"
                             % (engine_cost(card), real))
        else:
            spent = main["spent"] // 10000
            out["elixir"] = ((PASS, "") if spent == real
                             else (FAIL, "charged %r, real %r" % (spent, real)))
        if main["ok"]:
            out["effect"] = ((PASS, "") if main["effect"]
                             else (FAIL, "accepted but nothing happened in 5 s"))
        else:
            out["effect"] = (FAIL, "not playable")
        if not _is_troop(card):
            out["count"] = (NA, "")
        elif not main["ok"]:
            out["count"] = (FAIL, "not playable")
        else:
            out["count"] = ((PASS, "") if main["formation"] == real_count(card)
                            else (FAIL, "deploys %d bodies, real %d"
                                  % (main["formation"], real_count(card))))
        if card in NO_DAMAGE:
            out["damage"] = (NA, "")
        elif not main["ok"]:
            out["damage"] = (FAIL, "not playable")
        else:
            out["damage"] = ((PASS, "%d hp" % main["damage"]) if main["damage"] > 0
                             else (FAIL, "no enemy damage in 30 s"))

        ident = scenario_id(card)
        if ident["cid"] is None:
            out["id"] = (FAIL, "no shipped card id for %r" % card)
        elif ident["mapped"] != ident["cid"]:
            out["id"] = (FAIL, "card_id(%r) = %r, shipped id %r"
                         % (card, ident["mapped"], ident["cid"]))
        elif not ident["ok"] or not ident["effect"]:
            out["id"] = (FAIL, "deck card %r (id %r) not playable / no effect"
                         % (ident["name"], ident["cid"]))
        elif _is_troop(card) and ident["formation"] != real_count(card):
            out["id"] = (FAIL, "id %r deploys %d bodies, real %d"
                         % (ident["cid"], ident["formation"], real_count(card)))
        else:
            out["id"] = (PASS, "")

        if not main["ok"]:
            out["dies"] = (FAIL, "not playable")
        elif card in SPELLS or _real(card, "type") == "Building":
            exp = scenario_expire(card)
            if card in SPELLS:
                out["dies"] = ((PASS, "") if exp["done"]
                               else (FAIL, "still active after 15 s: %r" % exp["zones"]))
            else:
                out["dies"] = ((PASS, "") if exp["done"]
                               else (FAIL, "no building body" if not exp["bodies"]
                                     else "still standing after lifetime+5 s"))
        else:
            dead = scenario_death(card)
            if not dead["bodies"]:
                out["dies"] = (FAIL, "no body to kill")
            else:
                out["dies"] = ((PASS, "") if dead["killed"]
                               else (FAIL, "survived 40 lethal hits"))

        kind = DEATH.get(card)
        if kind is None:
            out["death"] = (NA, "")
        elif not main["ok"]:
            out["death"] = (FAIL, "not playable")
        else:
            dead = scenario_death(card)
            seen = {"spawn": dead.get("spawned", 0) > 0,
                    "damage": dead.get("damage", 0) > 0,
                    "zone": bool(dead.get("zones")),
                    "elixir": dead.get("elixir", False)}
            out["death"] = ((PASS, "") if seen[kind]
                            else (FAIL, "no death %s (bodies %r)"
                                  % (kind, dead.get("bodies"))))

        cid = expected_id(card)
        if card in SPELLS:
            out["bridge"] = (NA, "")
        elif cid is None:
            out["bridge"] = (FAIL, "no shipped card id")
        else:
            obs = scenario_bridge(card)
            out["bridge"] = ((PASS, "") if cid in obs["seen"]
                             else (FAIL, "snapshot ids %r, want %r" % (obs["seen"][:3], cid)))
    else:
        for check in ("name", "id", "elixir", "effect", "count", "damage", "dies",
                      "death", "bridge"):
            out[check] = (NA, "")

    if card in EVOLUTIONS:
        out["evo"] = ((PENDING, "no evolution slot in Battle") if not evolutions_supported()
                      else (FAIL, "evolution support landed; write the play check"))
    else:
        out["evo"] = (NA, "")

    if card in HEROES or card in CHAMPIONS:
        if card in HEROES:
            row = HERO_ROW.get(card) or HERO_BY_BASE.get(resolve(card))
        else:
            row = resolve(card)
        if not _ability_supported(row):
            out["ability"] = (PENDING, "activate_ability has no %s row" % row)
        else:
            on, off = scenario_ability(card)
            if on["hero"] is None:
                out["ability"] = (FAIL, "no %s body spawned" % ("hero" if card in HEROES
                                                                  else "champion"))
            elif not on["accepted"]:
                out["ability"] = (FAIL, "activate_ability refused")
            else:
                changed = (on["created"] > off["created"]
                           or on["projectiles"] > off["projectiles"]
                           or on["zones"] > off["zones"] or on["damage"] > off["damage"]
                           or on["heal"] > off["heal"] or on["rows"] > off["rows"]
                           or (on["dashed"] and not off["dashed"])
                           or (on["hidden"] and not off["hidden"])
                           or _jumped(on["path"], off["path"])
                           or (on["statuses"] and not off["statuses"]))
                out["ability"] = ((PASS, "") if changed
                                  else (FAIL, "accepted; no spawn, shot, zone, damage, heal, form change, "
                                        "dash, warp, invisibility or damage reduction vs a "
                                        "no-ability twin in 3 s"))
    else:
        out["ability"] = (NA, "")

    if not VISION_OK:
        out["vision"] = (NA, "screen-reading package not in this tree")
        out["multi"] = (NA, "screen-reading package not in this tree")
    else:
        cls = _vision_class(card)
        if card == "Mirror":
            out["vision"] = (NA, "")
        else:
            out["vision"] = ((PASS, cls) if cls in DATASET_CLASSES
                             else (FAIL, "no detector class %r" % cls))
        if card in TOWER_TROOPS or card in SPELLS:
            out["multi"] = (NA, "")
        else:
            multi = is_multi_unit(card_key(card).replace(".", ""))
            want = real_count(card) > 1
            out["multi"] = ((PASS, "") if multi == want
                            else (FAIL, "MULTI_UNIT_CARDS %s, real count %d"
                                  % ("has it" if multi else "lacks it", real_count(card))))

    if card in TOWER_TROOPS:
        if card == "Tower Princess":
            ok = any(u.kind == "princess" for u in Battle().units)
            out["tower"] = (PASS, "") if ok else (FAIL, "no princess towers")
        else:
            out["tower"] = ((PASS, "") if tower_troops_supported()
                            else (FAIL, "Battle has no tower-troop option"))
    else:
        out["tower"] = (NA, "")
    return out


ALL = sorted(set(CARDS) | set(EVOLUTIONS) | set(HEROES))


def _measure_extra(card):
    """An evolution / hero name that is not itself in the real list."""
    if card in REAL["cards"]:
        return measure(card)
    return {check: (NA, "") for check in CHECKS}


def results(check):
    """{card: (status, detail)} for every card the check applies to."""
    table = {}
    for card in ALL:
        status, detail = _measure_extra(card)[check]
        if status != NA:
            table[card] = (status, detail)
    return table


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------

class CardCompletenessTest(unittest.TestCase):
    maxDiff = None


def _make(check):
    if check in ("vision", "multi") and not VISION_OK:
        @unittest.skip("the screen-reading package (vision/) is not in this tree")
        def test_skipped(self):
            pass
        test_skipped.__name__ = "test_%s" % check
        setattr(CardCompletenessTest, test_skipped.__name__, test_skipped)
        return
    known = set(KNOWN_FAIL.get(check, ()))

    def test_passes(self):
        for card, (status, detail) in sorted(results(check).items()):
            if card in known:
                continue
            with self.subTest(card=card, check=check):
                if status == PENDING:
                    continue   # reported by test_<check>_pending
                self.assertEqual(status, PASS, "%s: %s" % (card, detail))

    def test_known_failures(self):
        table = results(check)
        for card in sorted(known):
            with self.subTest(card=card, check=check):
                self.assertEqual(table.get(card, (NA, ""))[0], PASS,
                                 "%s: %s" % (card, table.get(card, (NA, ""))[1]))

    def test_known_failures_still_fail(self):
        table = results(check)
        fixed = sorted(c for c in known - FLAKY.get(check, set())
                       if table.get(c, (NA, ""))[0] == PASS)
        self.assertEqual(fixed, [], "now passing; remove from KNOWN_FAIL[%r]" % check)

    def test_pending(self):
        pending = sorted(c for c, (s, _) in results(check).items() if s == PENDING)
        if pending:
            self.skipTest("pending (%d): %s" % (len(pending), ", ".join(pending)))

    test_passes.__name__ = "test_%s" % check
    test_known_failures.__name__ = "test_%s_known_failures" % check
    test_known_failures.__doc__ = ("real-game mismatch, owner %s: %s"
                                   % (OWNER[check], ", ".join(sorted(known))))
    setattr(CardCompletenessTest, test_passes.__name__, test_passes)
    if known:
        setattr(CardCompletenessTest, test_known_failures.__name__,
                unittest.expectedFailure(test_known_failures))
        setattr(CardCompletenessTest, "test_%s_known_failures_still_fail" % check,
                test_known_failures_still_fail)
    setattr(CardCompletenessTest, "test_%s_pending" % check, test_pending)


for _check in CHECKS:
    _make(_check)


class ListTest(unittest.TestCase):
    def test_every_real_card_is_in_the_matrix(self):
        self.assertEqual(len(CARDS), len(REAL["cards"]))
        self.assertGreaterEqual(len(CARDS), 145)

    def test_known_fail_names_are_cards(self):
        for check, cards in KNOWN_FAIL.items():
            self.assertIn(check, CHECKS)
            for card in cards:
                self.assertIn(card, ALL, (check, card))


# --------------------------------------------------------------------------
# Matrix
# --------------------------------------------------------------------------

MARK = {PASS: "✓", FAIL: "✗", NA: "-", PENDING: "pending"}


def matrix():
    lines = ["| card | " + " | ".join(CHECKS) + " |",
             "|---|" + "---|" * len(CHECKS)]
    for card in ALL:
        row = _measure_extra(card)
        lines.append("| %s | %s |" % (card, " | ".join(MARK[row[c][0]] for c in CHECKS)))
    return "\n".join(lines)


def failures():
    lines = []
    for check in CHECKS:
        for card, (status, detail) in sorted(results(check).items()):
            if status == FAIL:
                lines.append("%s\t%s\t%s\t%s" % (OWNER[check], check, card, detail))
    return "\n".join(lines)


def counts():
    lines = ["| check | ✓ | ✗ | pending | n/a |", "|---|---|---|---|---|"]
    for check in CHECKS:
        tally = {PASS: 0, FAIL: 0, PENDING: 0, NA: 0}
        for card in ALL:
            tally[_measure_extra(card)[check][0]] += 1
        lines.append("| %s | %d | %d | %d | %d |" % (check, tally[PASS], tally[FAIL],
                                                      tally[PENDING], tally[NA]))
    return "\n".join(lines)


if __name__ == "__main__":
    if "--matrix" in sys.argv:
        sys.stdout.reconfigure(encoding="utf-8")
        print(counts())
        print()
        print(matrix())
        print()
        print(failures())
    else:
        unittest.main()
