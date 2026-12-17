# Adapter over the crsim fixed-tick battle to the simulator's original BattleState API.
# The game rules behind it are ported from crforge @ 1f4243c4aec474199ba83edc329b651686c350c6.
"""A compatibility layer exposing the fixed 50 ms crsim battle through the old
``BattleState`` interface used by ``environment.py``, ``strategies.py`` and the
visualisers.

The old API measures positions in tiles (1000 game units) and time in seconds. The
engine underneath measures both in integer game units and ticks; this module converts
at the boundary and never lets the two mix.
"""

import math

from .battle import Battle, HOG_CYCLE_2_8
from .special_attacks import live_projectiles
from .card_data import CARDS, COST, PROJECTILES
from .card_data_all import CARDS as ALL_CARDS
from .card_data_all import PROJECTILES as ALL_PROJECTILES
from .card_data_all import cost as all_card_cost
from .card_data_all import resolve as resolve_card_row
from .tower_troops import projectiles_in_view

TICK_SECONDS = 0.05

# Old client card name -> crsim row name.
CARD_ALIASES = {
    "HogRider": "HogRider", "Hog Rider": "HogRider",
    "Knight": "Knight",
    "Musketeer": "Musketeer",
    "IceSpirit": "IceSpirits",
    "IceSpirits": "IceSpirits", "Ice Spirit": "IceSpirits",
    "Skeletons": "Skeleton",
    "Skeleton": "Skeleton",
    "Cannon": "Cannon",
    "Fireball": "FireballSpell",
    "FireballSpell": "FireballSpell",
    "TheLog": "LogProjectileRolling", "The Log": "LogProjectileRolling",
    "LogProjectileRolling": "LogProjectileRolling",
}
# And back, for the observations and the play record.
REVERSE_ALIASES = {
    "HogRider": "Hog Rider", "Knight": "Knight", "Musketeer": "Musketeer",
    "IceSpirits": "Ice Spirit", "Skeleton": "Skeletons", "Cannon": "Cannon",
    "FireballSpell": "Fireball", "LogProjectileRolling": "The Log",
    "PrincessTower": "King_PrincessTowers", "KingTower": "KingTower",
}


class Position:
    def __init__(self, x, y):
        self.x = x
        self.y = y

    def distance_to(self, other):
        return math.hypot(self.x - other.x, self.y - other.y)

    def __repr__(self):
        return "Position(%.3f, %.3f)" % (self.x, self.y)


class CardView:
    """The per-entity ``data`` object the observation builder reads."""

    def __init__(self, unit):
        row_name = resolve_card_row(unit.card)
        row = CARDS.get(unit.card) or ALL_CARDS.get(row_name, {})
        self.name = REVERSE_ALIASES.get(unit.card, unit.card)
        self.type = ("troop" if unit.kind in ("king", "princess")
                     else "building" if unit.kind == "building" else "character")
        self.elixir = COST.get(unit.card) or all_card_cost(unit.card)
        self.speed = (row.get("speed", 0) or 0) / 50.0
        self.is_air_unit = False
        self.attack_ground = bool(row.get("attacks_ground", True))
        self.attack_air = bool(row.get("attacks_air", False))
        self.hp = unit.hp.maximum if unit.hp else 0
        self.hit_speed = (row.get("hit_speed", 0) or 0) / 1000.0
        self.range = (row.get("range", 0) or 0) / 1000.0
        self.sight_range = (row.get("sight_range", 0) or 0) / 1000.0
        self.damage = unit.damage
        projectile = (PROJECTILES.get(unit.projectile) or ALL_PROJECTILES.get(unit.projectile, {})
                      if unit.projectile else {})
        proj_damage = projectile.get("damage", 0) or 0
        self.projectile_data = type("ProjectileData", (), {"damage": proj_damage})()
        self.collision_radius = (row.get("collision_radius", 500) or 500) / 1000.0


class EntityView:
    """One live or recently dead entity in the old API's shape."""

    def __init__(self, unit):
        self.id = unit.id
        self.unit = unit
        self.position = Position(unit.entity.x / 1000.0, unit.entity.y / 1000.0)
        self.player = unit.side
        self.card_name = (unit.row if unit.hero_form
                          else REVERSE_ALIASES.get(unit.card, unit.card))
        self.name = self.card_name
        self.data = CardView(unit)
        self.is_alive = (not unit.dead and not unit.removed
                         and (unit.hp is None or unit.hp.hit_points > 0))
        self.is_projectile = False
        self.targetable = bool(unit.entity.targetable & 1)
        # An attached rider (crsim.riders) rides its parent and is not a body of
        # its own; a consumer counting bodies per play skips it.
        self.attached = bool(unit.entity.attached)
        self.hp = unit.hp.hit_points if unit.hp else 0
        self.shield_health = 0

    def to_dict(self):
        return {"type": "entity", "card_name": self.card_name, "player": self.player,
                "x": self.position.x, "y": self.position.y, "hp": self.hp,
                "max_hp": self.data.hp, "collision_radius": self.data.collision_radius}


class ProjectileView:
    def __init__(self, projectile):
        self.id = projectile.id
        self.player = projectile.owner.side if projectile.owner else 0
        self.card_name = REVERSE_ALIASES.get(projectile.name, projectile.name)
        self.name = self.card_name
        self.position = Position(projectile.x / 1000.0, projectile.y / 1000.0)
        self.is_alive = not getattr(projectile, "dead", False)
        self.is_projectile = True
        self.targetable = False
        self.hp = 0
        self.shield_health = 0
        self.data = CardView(type("FakeUnit", (), {
            "card": projectile.name, "kind": "troop", "hp": None,
            "damage": getattr(projectile, "damage", 0),
            "projectile": None})())

    def to_dict(self):
        return {"type": "projectile", "card_name": self.card_name, "player": self.player,
                "x": self.position.x, "y": self.position.y}


class PlayerView:
    """The old player state, with elixir and cycle read from the crsim match side."""

    def __init__(self, battle_state, side, original=None):
        self.battle_state = battle_state
        self.player_id = side
        self.original = original
        if original is not None:
            self.cycle = [CARD_ALIASES.get(c, c) for c in original.cycle[:8]]
        else:
            self.cycle = list(HOG_CYCLE_2_8)

    def _side(self):
        return self.battle_state.battle.sides[self.player_id]

    @property
    def elixir(self):
        return self._side().elixir / 10000.0

    @elixir.setter
    def elixir(self, value):
        self._side().elixir = int(value * 10000)

    @property
    def king_tower_hp(self):
        king = self.battle_state.battle.find_king(self.player_id)
        return king.hp.hit_points if king and king.hp else 0

    @king_tower_hp.setter
    def king_tower_hp(self, value):
        pass

    @property
    def left_tower_hp(self):
        return self.battle_state._tower_hp(self.player_id, "left")

    @left_tower_hp.setter
    def left_tower_hp(self, value):
        pass

    @property
    def right_tower_hp(self):
        return self.battle_state._tower_hp(self.player_id, "right")

    @right_tower_hp.setter
    def right_tower_hp(self, value):
        pass

    def get_crown_count(self):
        return self.battle_state.battle.crowns(self.player_id)

    def can_play_card(self, card_name):
        card = CARD_ALIASES.get(card_name, card_name)
        return self.battle_state.battle.can_play(self.player_id, card)

    def play_card(self, card_name):
        card = CARD_ALIASES.get(card_name, card_name)
        return self.battle_state.battle.play_card(self.player_id, card, 0, 0)

    def regenerate_elixir(self, dt, base_regen_time=2.8):
        # The engine regenerates on its own tick; this is a no-op kept for compatibility.
        pass

    def get_next_card(self):
        side = self._side()
        if not side.hand.queue:
            return None
        name = side.deck[side.hand.queue[0]].name
        return REVERSE_ALIASES.get(name, name)


class BattleState:
    """The original ``BattleState`` API, backed by the fixed-tick crsim engine."""

    def __init__(self, player_0=None, player_1=None, tower_troops=None, tower_levels=None,
                 start_cooldown=False):
        # start_cooldown: the real 4.5 s battle-start lock (docs/MATCH_RULES.md M8),
        # passed to Battle; CREnv turns it on, other callers keep the tick-0 default.
        # tower_troops / tower_levels: each side's tower troop and its level, as
        # ``Battle`` takes them (support-card or plain names, tower_troops.py). Left None,
        # they are read from the players' ``tower_troop`` / ``tower_level`` attributes
        # when either player carries one; otherwise the Princess at the king's level.
        players = (player_0, player_1)
        if tower_troops is None:
            picks = tuple(getattr(p, "tower_troop", None) for p in players)
            if any(pick is not None for pick in picks):
                tower_troops = picks
        if tower_levels is None:
            picks = tuple(getattr(p, "tower_level", None) for p in players)
            if any(pick is not None for pick in picks):
                tower_levels = tuple(11 if pick is None else pick for pick in picks)
        self.players = [PlayerView(self, 0, player_0), PlayerView(self, 1, player_1)]
        decks = (tuple(self.players[0].cycle), tuple(self.players[1].cycle))
        self.battle = Battle(decks=decks, tower_troops=tower_troops, tower_levels=tower_levels,
                             start_cooldown=start_cooldown)
        self.entities = {}
        self.time = 0.0
        self.tick = 0
        self.game_over = False
        self.winner = None
        self.next_entity_id = self.battle.next_id
        self._accumulator = 0.0
        self.regen = 2.8
        self._sync()

    def _tower_hp(self, side, slot):
        for unit in self.battle.units:
            if unit.side == side and getattr(unit, "slot", None) == slot:
                return unit.hp.hit_points if unit.hp else 0
        return 0

    def crowns(self, side):
        """Crowns taken by ``side``, exposed for the visualiser and UI."""
        return self.battle.crowns(side)

    def activate_ability(self, unit_id):
        """Starts a hero's ability from a recorded or client command."""
        return self.battle.activate_ability(unit_id)

    def _sync(self):
        entities = {}
        for unit in self.battle.units:
            if unit.dead or unit.removed:
                continue
            entities[unit.id] = EntityView(unit)
        # projectiles_in_view adds the Royal Chef pancakes in flight (tower_troops.py).
        for projectile in projectiles_in_view(self.battle):
            entities[projectile.id] = ProjectileView(projectile)
        if self.battle.special_attacks_state is not None:
            # Hunter bullets, Fisherman hooks, Phoenix fireballs (special_attacks.py).
            for projectile in live_projectiles(self.battle):
                entities[projectile.id] = ProjectileView(projectile)
        self.entities = entities
        self.game_over = self.battle.game_over
        self.winner = self.battle.winner
        self.time = self.battle.tick * TICK_SECONDS
        self.tick = self.battle.tick
        for side, player in enumerate(self.players):
            side_state = self.battle.sides[side]
            # A slot emptied by a play stays EMPTY (-1) for the refill cooldown;
            # it shows the queue card sliding into it, as the client does (and
            # never deck[-1], which an EMPTY index used to read). can_play_card
            # is False for it until the refill lands.
            queue = list(side_state.hand.queue)
            slots = [i if i >= 0 else (queue.pop(0) if queue else None)
                     for i in side_state.hand.slots]
            player.cycle = [REVERSE_ALIASES.get(side_state.deck[i].name, side_state.deck[i].name)
                            for i in (*slots, *queue) if i is not None]

    def step(self, dt=0.05):
        if self.game_over:
            return
        self._accumulator += dt
        while self._accumulator >= TICK_SECONDS - 1e-9:
            self.battle.step()
            self._accumulator -= TICK_SECONDS
        self._sync()

    def deploy_card(self, player_id, card_name, position, delay=0.0):
        card = CARD_ALIASES.get(card_name, card_name)
        if card not in COST:
            return False
        x = int(position.x * 1000)
        y = int(position.y * 1000)
        return self.battle.play_card(player_id, card, x, y, int(delay * 1000))

    def can_place_troop(self, player_id, position, card_name=None):
        """Whether ``play_card`` accepts a drop here. With a card, the card-aware
        deploy_mask rule (the drop may be relocated); without, the legacy
        card-blind rule."""
        x = int(position.x * 1000)
        y = int(position.y * 1000)
        if card_name is None:
            return self.battle.can_place_troop(player_id, x, y)
        card = CARD_ALIASES.get(card_name, card_name)
        return self.battle.can_place_troop(player_id, x, y, card)

    def legal_tiles(self, player_id, card_name):
        """(32, 18) int8 strict deploy mask of a card in ``player_id``'s own view
        (environment.to_world): 1 where a play at the tile centre is accepted and
        lands on that tile. Drops the engine would refuse or pull to another tile
        (an enemy-half troop) are 0, as in the real client. See crsim.env.landing_tiles."""
        import numpy as np

        from .env import landing_tiles
        card = CARD_ALIASES.get(card_name, card_name)
        tiles = landing_tiles(self.battle, player_id, card).reshape(32, 18)
        if player_id == 1:
            tiles = tiles[::-1, ::-1]
        return tiles.astype(np.int8)

    @property
    def building_positions(self):
        result = []
        for unit in self.battle.units:
            if unit.kind in ("king", "princess", "building") and not unit.dead:
                result.append((unit.entity.x / 1000.0, unit.entity.y / 1000.0,
                               unit.entity.collision_radius / 1000.0))
        return result

    @property
    def plays(self):
        result = []
        for when_ms, side, card, x, y in self.battle.plays:
            result.append((when_ms / 1000.0, side, REVERSE_ALIASES.get(card, card),
                           x / 1000.0, y / 1000.0))
        return result

    def in_river(self, position):
        row = int(position.y * 2)
        col = int(position.x * 2)
        return 30 <= row <= 33 and not (
            (row in (31, 32) and col in (6, 7, 28, 29))) and not (
            row in (30, 33) and col in (5, 6, 7, 8, 27, 28, 29, 30))

    def update_player_hp(self):
        pass

    def deal_area_damage(self, from_player, position, range_, amount, attack_air, attack_ground,
                         crown_tower_damage_percent=1.0):
        pass
