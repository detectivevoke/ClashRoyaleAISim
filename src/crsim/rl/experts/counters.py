"""Hog-counter opponents: one deck + bot per archetype the 2.8 Hog has to beat.

Each bot is a ladder ``RuleBot`` (``bots.MixedBot`` / ``BeatdownBot`` /
``ChipBot``) with a deck (``.deck``, deck spellings; ``bots.play_match`` deals
it) and one extra rule in front: when an enemy building-targeter (the Hog)
crosses the river it is answered with the deck's Hog counter, placed the way
that counter is played (a building in the centre to pull it, a heavy troop in
front of it, a swarm on it, a Tornado dragging it to the king). Otherwise the
archetype's ladder bot plays the deck.

=================  =====================================================  =========
name               deck                                                   style
=================  =====================================================  =========
``cb_building``    Tesla, Inferno Tower, Miner, Knight, Archers, ...      mixed
``cb_minipekka``   Giant, Mini P.E.K.K.A., Musketeer, Valkyrie, ...       mixed
``cb_swarm``       Balloon, Skeleton Army, Goblin Gang, Minions, ...      mixed
``cb_splash``      Giant, Witch, Wizard, Tombstone, Knight, ...           beatdown
``cb_beatdown``    Golem, Night Witch, Lumberjack, Tornado, ... (meta)    beatdown
``cb_bait``        Log Bait (Goblin Barrel, Princess, Inferno, ...) (meta) chip
=================  =====================================================  =========
"""

from collections import deque

from crsim import env as _env
from crsim.rl import bots as B

W = B.W

#: Default human-like reaction time of the counter bots (seconds): a real player
#: answers a Hog roughly 0.5-1 s after it appears.
REACTION_S = 0.7

COUNTER_DECKS = {
    "cb_building": (("Tesla", "InfernoTower", "Miner", "Knight", "Archer", "Skeletons",
                     "Fireball", "Log"), ("Tesla", "InfernoTower"), B.MixedBot),
    "cb_minipekka": (("Giant", "MiniPekka", "Musketeer", "Valkyrie", "Minions", "Arrows",
                      "Fireball", "Skeletons"), ("MiniPekka", "Valkyrie"), B.MixedBot),
    "cb_swarm": (("Balloon", "SkeletonArmy", "GoblinGang", "Minions", "Musketeer",
                  "IceGolemite", "Zap", "Fireball"), ("SkeletonArmy", "GoblinGang", "Minions"),
                 B.MixedBot),
    "cb_splash": (("Giant", "Witch", "Wizard", "Tombstone", "Knight", "Minions", "Arrows",
                   "Zap"), ("Tombstone", "Knight"), B.BeatdownBot),
    "cb_beatdown": (("Golem", "DarkWitch", "BabyDragon", "RageBarbarian", "Tornado",
                     "Lightning", "MegaMinion", "BarbLog"), ("RageBarbarian", "Tornado"),
                    B.BeatdownBot),
    "cb_bait": (("GoblinBarrel", "Princess", "GoblinGang", "Knight", "InfernoTower",
                 "IceSpirits", "Rocket", "Log"), ("InfernoTower", "GoblinGang", "Knight"),
                B.ChipBot),
}
COUNTER_BOT_NAMES = tuple(COUNTER_DECKS)


def hog_answer(view, counters):
    """Play the first counter card held against a crossing building-targeter (0: none)."""
    for g in view.threat_groups():
        if not g.wincon or g.all_air or g.tank and g.max_hp > 4000:
            continue
        if view.defence_value(g) >= 0.9 * g.value:
            continue
        inward = 1.0 if g.lane == 0 else -1.0
        held = {s.info.row: s for s in view.playable}
        for card in counters:
            s = held.get(card)
            if s is None:
                continue
            info = s.info
            if card == "Tornado":
                x, y = g.front_x + inward * 2000.0, g.front_y - 1500.0
            elif info.building:
                x, y = W / 2 - inward * 1000.0, 10500.0
            elif info.count >= 3:
                x, y = g.front_x, max(g.front_y - 1200.0, 2500.0)
            else:
                x, y = g.front_x, max(g.front_y - 2500.0, 2500.0)
            a = view.place(s, x, y)
            if a:
                return a
    return 0


class ReactionDelay(_env.Policy):
    """A human-like reaction time for any policy: it sees the board (units, towers)
    as it was ``delay_s`` ago, rounded to whole env steps, while its own hand,
    elixir, clock and action mask are the current ones (so every play is still
    legal now). Seeing late is the only change; it decides every step as before."""

    BOARD_KEYS = ("units", "unit_cards", "towers")

    def __init__(self, policy, delay_s=REACTION_S, frame_skip=5):
        self.policy = policy
        self.delay_s = float(delay_s)
        self.steps = int(round(self.delay_s * _env.TICKS_PER_SECOND / frame_skip))
        self.past = deque(maxlen=self.steps + 1)
        for attr in ("deck", "counters", "name"):
            if hasattr(policy, attr):
                setattr(self, attr, getattr(policy, attr))

    def reset(self, seed=None):
        self.past.clear()
        self.policy.reset(seed)

    def act(self, obs, mask, ctx):
        if self.steps <= 0:
            return self.policy.act(obs, mask, ctx)
        self.past.append({k: obs[k] for k in self.BOARD_KEYS})
        seen = dict(obs)
        seen.update(self.past[0])           # the board as it was delay_s ago
        return self.policy.act(seen, mask, ctx)


def make_counter_bot(name, reaction_s=None):
    """A Hog-counter bot; ``reaction_s`` (default ``REACTION_S``; 0 = instant) is its
    reaction delay. ``name`` may carry it: ``"cb_minipekka@0"``, ``"cb_bait@1.0"``."""
    if "@" in name:
        name, _, r = name.partition("@")
        reaction_s = float(r)
    if reaction_s is None:
        reaction_s = REACTION_S
    bot = _make_counter_bot(name)
    return ReactionDelay(bot, reaction_s) if reaction_s > 0 else bot


class LogBaitBot(B.ChipBot):
    """Log Bait as people play it: the Goblin Barrel goes on the tower when The Log has
    been played within the rival's last 4 plays (or it has not shown one, or we are about to
    leak); Goblin Gang and Princess come out to draw The Log; the Inferno Tower waits for the
    Hog; the Rocket is for the tower, late. Reads the public play log only."""

    name = "log_bait"
    deck = COUNTER_DECKS["cb_bait"][0]
    counters = COUNTER_DECKS["cb_bait"][1]
    HELD = ("GoblinBarrel", "InfernoTower", "Rocket")

    def _reset_state(self):
        self.tracker = None

    def act(self, obs, mask, ctx):
        from crsim.rl.experts.hog28 import OpponentTracker
        if self.tracker is None:
            self.tracker = OpponentTracker(ctx.team)
        self.tracker.update(ctx._env.bridge.battle)
        return super().act(obs, mask, ctx)

    def decide(self, view):
        a = hog_answer(view, self.counters)
        if a:
            return a
        hand = {s.info.row: s for s in view.playable}
        seen = self.tracker.seen()
        log_out = "Log" not in seen or self.tracker.out_of_hand("Log")
        weak = view.weak_lane()
        barrel = next((s for s in view.playable if s.info.troop_spell), None)
        if barrel is not None and (log_out or view.elixir >= 9.5):
            a = view.place(barrel, *B.attack_spot(view, barrel, weak))
            if a:
                return a
        rocket = hand.get("Rocket")
        frac = view.enemy_towers[weak][1]
        if rocket is not None and (frac <= 0.16 or (view.double and view.elixir >= 8 and frac <= 0.7)):
            a = view.place(rocket, B.LANE_X[weak], B.H - 6500)
            if a:
                return a
        # The gang is kept for the Hog only while the Inferno Tower is out of hand.
        playable, view.playable = view.playable, [s for s in view.playable
                                                  if not s.info.troop_spell and s.info.row not in self.HELD]
        try:
            a = B.defend(view, frugal=1.6) or B.value_spell(view, margin=1.0)
            if a:
                return a
            if view.elixir >= (5 if view.double else 7):
                for card, y in (("GoblinGang", B.BRIDGE_Y), ("Princess", B.BRIDGE_Y), ("IceSpirits", B.BRIDGE_Y),
                                ("Knight", B.BRIDGE_Y)):
                    s = hand.get(card)
                    if s is not None and not (card == "GoblinGang" and "InfernoTower" not in hand):
                        return view.place(s, B.LANE_X[weak], y)
        finally:
            view.playable = playable
        return B.leak_guard(view) if view.elixir >= 10 else 0


def make_log_bait(reaction_s=REACTION_S):
    return ReactionDelay(LogBaitBot(), reaction_s)


def _make_counter_bot(name):
    deck, counters, base = COUNTER_DECKS[name]

    class CounterBot(base):
        def decide(self, view):
            if hasattr(self, "_track"):
                self._track(view.obs)       # MixedBot's elixir estimate sees every step
            return hog_answer(view, counters) or base.decide(self, view)

    CounterBot.__name__ = "CounterBot_" + name
    bot = CounterBot()
    bot.name = name
    bot.deck = deck
    bot.counters = counters
    return bot
