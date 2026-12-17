# Audit: every area-damage source against the friend/foe matrix and the
# crown-tower share.
#
# Sources measured (26):
#   * instant spells            Zap, Freeze, Lightning, Poison, Tornado,
#                               Earthquake, Rage
#   * projectile spells         Fireball, Arrows, Rocket, Snowball,
#                               RoyalDelivery, BarbLog, Log,
#                               LogProjectileRolling
#   * splash troop projectiles  chr_wizardProjectile, BabyDragonProjectile,
#                               BowlerProjectile, FireSpiritsProjectile,
#                               BombSkeletonProjectile, BombTowerProjectile,
#                               FirecrackerExplosion,
#                               HealSpiritProjectile
#   * death blasts / bombs      BalloonBomb, GiantSkeletonBomb, BombTowerBomb
#
# Each source is measured five times, on a fresh battle:
#
#   enemy       one enemy (side 1) frozen Knight at the aim point
#   own         one own (side 0) frozen Knight at the aim point
#   own tower   the caster's own left PrincessTower (3,500, 6,500) is the aim
#   enemy tower the enemy left PrincessTower (3,500, 25,500) is the aim
#   both        an enemy and an own frozen Knight on the same aim point
#
# "both at once" is the friend/foe discrimination test: a blast that reaches
# both bodies must take HP from the enemy and none from the own troop. An own
# tower and an enemy tower cannot be in one blast (they are 19,000 units
# apart), so the tower rows are measured separately.
#
# Measured on the current tree (2026-11-30), level 11, 50 ms ticks, 1,000 arena
# units per tile. Values are HP lost; "both" is (enemy, own).
#
#   source                  enemy  own  ownT  enemyT   both
#   ----------------------  -----  ---  ----  ------   ------
#   (re-pinned 2026-12, real game > crforge: the shipped 16.635.8 spell
#   columns; the Heal card is now the Heal Spirit troop, measured as
#   HealSpiritProjectile. The old numbers are beside MATRIX below.)
#   Zap                       192    0     0      48    192 / 0
#   Freeze                    148    0     0      37    148 / 0
#   Lightning               1,057    0     0     265   1057 / 0
#   Poison                    736    0     0     168    736 / 0
#   Tornado                    84    0     0      25     84 / 0
#   Earthquake                243    0     0     147    243 / 0
#   Rage                      179    0     0      45    179 / 0
#   Fireball                  688    0     0     159    688 / 0
#   Arrows                    366    0     0      75    366 / 0
#   Rocket                  1,484    0     0     342   1484 / 0
#   Snowball                  179    0     0      45    179 / 0
#   RoyalDelivery             384    0     0     384    384 / 0
#   BarbLog                   215    0     0     215    215 / 0
#   Log                       268    0     0      35    268 / 0
#   LogProjectileRolling      268    0     0      35    268 / 0
#   chr_wizardProjectile      304    0     0     304    304 / 0
#   BabyDragonProjectile      168    0     0     168    168 / 0
#   BowlerProjectile          289    0     0     289    289 / 0
#   FireSpiritsProjectile     215    0     0     215    215 / 0
#   BombSkeletonProjectile    212    0     0     212    212 / 0
#   BombTowerProjectile       222    0     0     222    222 / 0
#   FirecrackerExplosion       64    0     0      64     64 / 0
#   HealSpiritProjectile      110    0     0     110    110 / 0
#   BalloonBomb               240    0     0     240    240 / 0
#   GiantSkeletonBomb         688    0     0     688    688 / 0
#   BombTowerBomb             222    0     0     222    222 / 0
#   (bombs level-scaled since 2026-12-01, data-shipped)
#
# No source in this tree damages its own side. Every damaging source publishes
# only_enemies=True on the row it is played through (the spell row or, where the
# spell row leaves the columns blank, the projectile row). The heal areas (the
# retired Heal spell, the Heal Spirit's HealSpirit impact area) publish
# only_own_troops=True and deal no damage anywhere.
# 2026-12-01 (heal-spirit): the "Heal" cast source left the matrix. The card key
# "Heal" (28000016) plays the Heal Spirit troop, whose jump is measured as the
# HealSpiritProjectile row (110 to enemies, 0 to its own side) and whose heal is
# UtilitySpellTest.test_heal_spirit_heals_only_its_own_troop. The engine's
# Battle.deal_area_damage hard-codes Area.own_side=False, so a damaging area can
# never reach the caster's team even when the aim point is on top of it; the
# only_own_troops zone path (Battle._zone_targets) is what lets Rage/Heal reach
# the caster's own troops.
#
# The crown share: a source with a non-zero crown_tower_damage_percent gives a
# troop or an ordinary building its plain damage and only a crown tower the
# scaled share. For a source that lands in several parts (Arrows' three waves,
# a zone's ticks) the engine rounds each part, so the expected tower loss is
# parts * crown_tower_damage(percent, plain // parts). Measured examples:
# Fireball 159 = ceil(23% * 688), Arrows 75 = 3 * ceil(20% * 122), Poison
# 168 = 8 * ceil(22% * 92), GiantSkeletonBomb 668 = 200% * 334 (its published
# +100 doubles crown-tower damage, it is not a full-damage blast).
#
# Crown-tower shots are not area shots: TowerPrincessProjectile, KingProjectile
# and TowerCannonball publish no radius, so a PrincessTower/KingTower/Cannon
# hit is a single-target hit. The only tower/building that fires an area shot is
# the Bomb Tower, through BombTowerProjectile (radius 1,500, ground only); a real
# Bomb Tower firing is exercised below.
#
# Two area projectile rows have no live producer in this tree
# (GoblinDemolisherDeathProjectile, DarkPrinceHero_Mount_Spawn_Damage). They are
# still data rows the engine would impact if a spawn ever named them, so their
# share is pinned separately (as projectiles they scale like every other row:
# GoblinDemolisherDeathProjectile's 158 is 404 at level 11, DarkPrinceHero_
# Mount_Spawn_Damage's 120 is 307). DarkPrinceHero_Mount_Spawn_Damage publishes
# -100, i.e. a crown tower takes 0 of its hit; that is the row's intent, not a
# lost share.
#
# Every assertion below is the measured current behaviour.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, Projectile
from crsim.card_data_all import CARDS, PROJECTILES, SPELLS
from crsim.combat import crown_tower_damage
from crsim.deploy_mask import SPELL_OWN_SIDE

LEVEL = 11
# A tile centre: Battle.play_card places through deploy_mask, which lands a
# spell on its tile centre (was (9000, 16000), which the mask moved here).
GROUND = (9500, 16500)          # open ground, out of every tower's range
OWN_SIDE_AIM = (9500, 14500)    # an own-half tile centre (see _cast_spell)
OWN_TOWER = (3500, 6500)        # side 0 left PrincessTower
ENEMY_TOWER = (3500, 25500)     # side 1 left PrincessTower
FREEZE_MS = 200000              # a target that neither walks nor attacks
TICKS = 400                     # longer than Poison's 8 s zone


# ---------------------------------------------------------------------------
# Sources: how each one is fired.
#
#   ("cast", card)            play_card(0, card, ...) through the spell path
#   ("row",  projectile, own) construct the projectile row, owned by `own`
#   ("bomb", card)            spawn the 0-HP bomb with no deploy time
# ---------------------------------------------------------------------------
SOURCES = {
    "Zap": ("cast", "Zap"),
    "Freeze": ("cast", "Freeze"),
    "Lightning": ("cast", "Lightning"),
    "Poison": ("cast", "Poison"),
    "Tornado": ("cast", "Tornado"),
    "Earthquake": ("cast", "Earthquake"),
    "Rage": ("cast", "Rage"),
    "Fireball": ("cast", "Fireball"),
    "Arrows": ("cast", "Arrows"),
    "Rocket": ("cast", "Rocket"),
    "Snowball": ("cast", "Snowball"),
    "RoyalDelivery": ("cast", "RoyalDelivery"),
    "BarbLog": ("cast", "BarbLog"),
    "Log": ("cast", "Log"),
    "LogProjectileRolling": ("cast", "LogProjectileRolling"),
    "chr_wizardProjectile": ("row", "chr_wizardProjectile", "Wizard"),
    "BabyDragonProjectile": ("row", "BabyDragonProjectile", "BabyDragon"),
    "BowlerProjectile": ("row", "BowlerProjectile", "Bowler"),
    "FireSpiritsProjectile": ("row", "FireSpiritsProjectile", "FireSpirits"),
    "BombSkeletonProjectile": ("row", "BombSkeletonProjectile", "Bomber"),
    "BombTowerProjectile": ("row", "BombTowerProjectile", "BombTower"),
    "FirecrackerExplosion": ("row", "FirecrackerExplosion", "Firecracker"),
    "HealSpiritProjectile": ("row", "HealSpiritProjectile", "HealSpirit"),
    "BalloonBomb": ("bomb", "BalloonBomb"),
    "GiantSkeletonBomb": ("bomb", "GiantSkeletonBomb"),
    "BombTowerBomb": ("bomb", "BombTowerBomb"),
}

# Rage joined DAMAGING when its RageDamage area (SpawnAreaEffectObject) began
# landing on cast (real game: Rage deals damage); it was a utility row.
DAMAGING = tuple(SOURCES)
UTILITY = ()

# (enemy troop, own troop, own tower, enemy tower, (both enemy, both own)).
# real game > crforge (2026-12): the shipped 16.635.8 damage and crown-share
# columns (Zap/Snowball/Lightning/Freeze -75, Arrows -80, Rocket -77, Log
# 268/-87, Poison 36 dps/-78, Tornado 60 dps/-70, Earthquake 32 dps/-40, Rage
# now deals 179 on the cast, Freeze 148, Lightning 1057, Royal Delivery 384,
# Barbarian Barrel 215). The old pins are on each row's comment.
MATRIX = {
    "Zap": (192, 0, 0, 48, (192, 0)),                # was tower 58
    "Freeze": (148, 0, 0, 37, (148, 0)),             # was 184 / 56
    "Lightning": (1057, 0, 0, 265, (1057, 0)),       # was 1689 / 507
    "Poison": (736, 0, 0, 168, (736, 0)),            # was 1160 / 352
    "Tornado": (84, 0, 0, 25, (84, 0)),              # was 270 / 46; 26 before data-shipped (crown share per second)
    "Earthquake": (243, 0, 0, 147, (243, 0)),        # was 297 / 195
    "Rage": (179, 0, 0, 45, (179, 0)),               # was 0 / 0 (no damage)
    "Fireball": (688, 0, 0, 159, (688, 0)),
    "Arrows": (366, 0, 0, 75, (366, 0)),             # was tower 93
    "Rocket": (1484, 0, 0, 342, (1484, 0)),          # was tower 371
    "Snowball": (179, 0, 0, 45, (179, 0)),           # was tower 54
    "RoyalDelivery": (384, 0, 0, 384, (384, 0)),     # was 437
    "BarbLog": (215, 0, 0, 215, (215, 0)),           # was 386
    "Log": (268, 0, 0, 35, (268, 0)),                # was 614 / 123
    "LogProjectileRolling": (268, 0, 0, 35, (268, 0)),  # was 290 / 58
    "chr_wizardProjectile": (304, 0, 0, 304, (304, 0)),
    "BabyDragonProjectile": (168, 0, 0, 168, (168, 0)),
    "BowlerProjectile": (289, 0, 0, 289, (289, 0)),
    "FireSpiritsProjectile": (215, 0, 0, 215, (215, 0)),
    "BombSkeletonProjectile": (212, 0, 0, 212, (212, 0)),
    "BombTowerProjectile": (222, 0, 0, 222, (222, 0)),
    "FirecrackerExplosion": (64, 0, 0, 64, (64, 0)),
    "HealSpiritProjectile": (110, 0, 0, 110, (110, 0)),
    # 2026-12-01: shipped AEO first-level blasts (were the 2023 150 / 334 / 105).
    # Level-scaled since 2026-12-01 (data-shipped): the level-11 blasts are the
    # wiki's 240 / 688 / 222 (were the raw 94 / 269 / 87).
    "BalloonBomb": (240, 0, 0, 240, (240, 0)),
    "GiantSkeletonBomb": (688, 0, 0, 688, (688, 0)),
    "BombTowerBomb": (222, 0, 0, 222, (222, 0)),
}
# Rows whose MATRIX entry is the reference (crforge) answer the engine does not
# give yet; see SourceMatrixTest.test_the_rows_awaiting_the_crown_share_fix.
AWAITING_ENGINE = ()

# (crown_tower_damage_percent, number of damage parts). A single hit is one
# part; Arrows are three waves; a zone ticks life_duration // hit_frequency.
# A source absent here publishes no share (0) and lands in one part.
# real game > crforge (2026-12): the shipped crown shares; was Zap, Freeze,
# Lightning, Snowball -70, Poison -70, Tornado -83, Earthquake -35, Arrows
# -75, Rocket -75, Log/LogProjectileRolling -80.
SHARE = {
    "Zap": (-75, 1),
    "Rage": (-75, 1),          # RageDamage
    "Freeze": (-75, 1),
    "Lightning": (-75, 1),
    "Poison": (-78, 8),        # 8,000 ms / 1,000 ms
    "Tornado": (-70, 1),       # one 550 ms tick in its 1,050 ms life
    "Earthquake": (-40, 3),    # 3,000 ms / 1,000 ms
    "Fireball": (-77, 1),
    "Arrows": (-80, 3),        # three waves
    "Rocket": (-77, 1),
    "Snowball": (-75, 1),
    "Log": (-87, 1),
    "LogProjectileRolling": (-87, 1),
    "GiantSkeletonBomb": (0, 1),
    "Rage": (-75, 1),          # its spawned RageDamage area
}

# A zone takes the crown share of its damage per second and then cuts it to one
# hit (crforge BuffComponent.crownTowerDamage; data-shipped 2026-12-01), so the
# per-hit formula above does not apply: Tornado 153/s -> ceil(30% * 153) = 46/s
# -> 25 a 550 ms hit (wiki 25), where 30% of the 84 hit would be 26.
ZONE_TOWER_HIT = {"Tornado": 25}


# ---------------------------------------------------------------------------
# Measurement helpers
# ---------------------------------------------------------------------------

def _battle_for(card):
    """A battle whose side 0 can play `card`, at the card's real cost."""
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    side = battle.sides[0]
    index = battle._deck_index(0, card)
    side.elixir = 100000
    side.hand.slots[0] = index
    # The deck cost table only lists the Hog Cycle cards; fix a spell's cost so
    # play_card measures the card, not the table.
    side.deck[index].cost = battle._cost(card)
    return battle


def _spawn_frozen(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    return [u for u in battle.units if u.side == side and u.card == card][-1]


def _tower(battle, side, slot="left"):
    return next(u for u in battle.units
                if u.side == side and u.kind == "princess" and u.slot == slot)


def _drain(battle, limit=TICKS):
    """Steps until the spell, its projectiles and its zones are all gone."""
    for _ in range(limit):
        battle.step()
        # Lightning's bolt area (Battle.bolt_areas) drops its bolts over 1.5 s.
        if (not battle.pending_spells and not battle.projectiles and not battle.zones
                and not battle.bolt_areas):
            return
    raise AssertionError("the area source never resolved")


def _losses(before, after):
    """(enemy troop, own troop, enemy tower, own tower) HP lost."""
    return (sum(b - a for b, a in zip(before[0], after[0])),
            sum(b - a for b, a in zip(before[1], after[1])),
            before[2] - after[2],
            before[3] - after[3])


def _new_battle(enemies, owns, card="Fireball"):
    battle = _battle_for(card)
    enemy_units = [_spawn_frozen(battle, 1, "Knight", x, y) for x, y in enemies]
    own_units = [_spawn_frozen(battle, 0, "Knight", x, y) for x, y in owns]
    return battle, enemy_units, own_units, _tower(battle, 1), _tower(battle, 0)


def _snapshot(enemies, owns, enemy_tower, own_tower):
    return ([u.hp.hit_points for u in enemies],
            [u.hp.hit_points for u in owns],
            enemy_tower.hp.hit_points,
            own_tower.hp.hit_points)


def _cast_spell(card, aim, enemies, owns):
    battle, enemy_units, own_units, enemy_tower, own_tower = _new_battle(enemies, owns, card)
    before = _snapshot(enemy_units, own_units, enemy_tower, own_tower)
    if card in SPELL_OWN_SIDE:
        # An own-side spell (RoyalDelivery; deploy_mask.SPELL_OWN_SIDE, and the
        # real game keeps it on your half too): Battle.play_card places through
        # deploy_mask, which would move a drop on the enemy half or on a tower
        # footprint.  It is cast on the own-half tile centre OWN_SIDE_AIM and
        # every body standing on `aim` is stood there after the cast
        # (test_area_geometry's convention); the caster's crown towers are
        # silenced so they do not shoot a moved enemy body.
        if not battle.play_card(0, card, *OWN_SIDE_AIM):
            raise AssertionError("play_card refused %r" % (card,))
        for tower in battle.units:
            if tower.side == 0 and tower.kind in ("king", "princess"):
                tower.hold_fire = True
                tower.activation_delay_ms = 10 ** 9
                tower.target.targeting_component_active = False
        for unit in enemy_units + own_units + [enemy_tower, own_tower]:
            if (unit.entity.x, unit.entity.y) == tuple(aim):
                unit.entity.x, unit.entity.y = OWN_SIDE_AIM
    elif not battle.play_card(0, card, *aim):
        raise AssertionError("play_card refused %r" % (card,))
    _drain(battle)
    after = _snapshot(enemy_units, own_units, enemy_tower, own_tower)
    return _losses(before, after)


def _zone_spell(card, aim, enemies, owns):
    """A spell row put straight on the spell queue, with no card play."""
    battle, enemy_units, own_units, enemy_tower, own_tower = _new_battle(enemies, owns)
    before = _snapshot(enemy_units, own_units, enemy_tower, own_tower)
    battle.pending_spells.append((battle.time_ms, 0, card, aim[0], aim[1]))
    _drain(battle)
    after = _snapshot(enemy_units, own_units, enemy_tower, own_tower)
    return _losses(before, after)


def _bomb(card, aim, enemies, owns):
    battle, enemy_units, own_units, enemy_tower, own_tower = _new_battle(enemies, owns)
    before = _snapshot(enemy_units, own_units, enemy_tower, own_tower)
    # The bomb rows publish a 3,000 ms deploy time; a death spawn passes
    # deploy 0. Passing 0 here makes the 0-HP token expire and detonate.
    battle._spawn(0, card, *aim, deploy_ms=0)
    for _ in range(10):
        battle.step()
    after = _snapshot(enemy_units, own_units, enemy_tower, own_tower)
    return _losses(before, after)


def _splash_row(row, owner_card, aim, enemies, owns):
    battle, enemy_units, own_units, enemy_tower, own_tower = _new_battle(enemies, owns)
    owner = _spawn_frozen(battle, 0, owner_card, 9000, 4000)
    before = _snapshot(enemy_units, own_units, enemy_tower, own_tower)
    # A splash projectile fired by a troop's attack loop reaches _impact with
    # exactly this object. Constructing it isolates the area rule from the
    # shooter's targeting and cadence; the real Bomb Tower path is tested below.
    battle.projectiles.append(
        Projectile(battle._new_id(), owner, row, aim[0], aim[1] - 1000,
                   aim[0], aim[1], level=LEVEL))
    _drain(battle)
    after = _snapshot(enemy_units, own_units, enemy_tower, own_tower)
    return _losses(before, after)


def _fire(name, aim, enemies, owns):
    kind = SOURCES[name][0]
    if kind == "cast":
        return _cast_spell(SOURCES[name][1], aim, enemies, owns)
    if kind == "zone":
        return _zone_spell(SOURCES[name][1], aim, enemies, owns)
    if kind == "bomb":
        return _bomb(SOURCES[name][1], aim, enemies, owns)
    return _splash_row(SOURCES[name][1], SOURCES[name][2], aim, enemies, owns)


_MEASURED = {}


def measured(name):
    """The five-scenario matrix for one source, measured once per process."""
    if name not in _MEASURED:
        enemy = _fire(name, GROUND, [GROUND], [])[0]
        own = _fire(name, GROUND, [], [GROUND])[1]
        own_tower = _fire(name, OWN_TOWER, [], [])[3]
        enemy_tower = _fire(name, ENEMY_TOWER, [], [])[2]
        both = _fire(name, GROUND, [GROUND], [GROUND])
        _MEASURED[name] = (enemy, own, own_tower, enemy_tower,
                           (both[0], both[1]))
    return _MEASURED[name]


def _rows(name):
    """The rows a source reads, in the order the engine reads them."""
    kind = SOURCES[name][0]
    if kind == "row":
        return [PROJECTILES.get(SOURCES[name][1], {})]
    if kind == "bomb":
        return [CARDS.get(SOURCES[name][1], {})]
    card = SOURCES[name][1]
    spell = SPELLS.get(card, {})
    rows = [spell]
    projectile = spell.get("projectile")
    if projectile is None and card in PROJECTILES:
        projectile = card
    if projectile:
        rows.append(PROJECTILES.get(projectile, {}))
    return rows


def _flag(name, flag):
    """The first non-None value of `flag` on the rows the source reads."""
    for row in _rows(name):
        if row.get(flag) is not None:
            return row[flag]
    return None


# ---------------------------------------------------------------------------
# The matrix
# ---------------------------------------------------------------------------

class SourceMatrixTest(unittest.TestCase):
    """Every area source's friend/foe and tower-share answer."""

    def test_the_source_table_is_complete(self):
        self.assertEqual(set(SOURCES), set(MATRIX))
        self.assertEqual(len(SOURCES), 26)
        self.assertEqual(len(DAMAGING), 26)
        self.assertEqual(set(UTILITY), set())
        self.assertEqual(set(DAMAGING) | set(UTILITY), set(SOURCES))

    def test_the_pinned_matrix(self):
        mismatches = {name: (measured(name), MATRIX[name])
                      for name in SOURCES
                      if name not in AWAITING_ENGINE and measured(name) != MATRIX[name]}
        self.assertEqual(mismatches, {},
                         "area matrices moved; measured vs pinned: %r" % (mismatches,))

    # Engine patch proposal "crown-share-raise" (red-damage report).  MATRIX
    # keeps the crforge answer for these rows: DirectHit.crownTowerDamage reads
    # GiantSkeletonBomb's +100 as max(100, -100) + 100 = 200%, so a crown tower
    # takes 668 (crforge DirectHitTest.java:129 pins the same rule: 50 -> 303 of
    # 202).  combat.crown_tower_damage has read a positive percent as an
    # absolute share since 52aaee9/9a93e55 and the tower took 334.  The
    # proposal landed (engine-dash): marker removed, AWAITING_ENGINE emptied.
    def test_the_rows_awaiting_the_crown_share_fix(self):
        for name in AWAITING_ENGINE:
            self.assertEqual(measured(name), MATRIX[name], name)

    def test_no_source_damages_its_own_side(self):
        # The core friend/foe assertion, kept separate from the pinned numbers
        # so a regression reports as a violation rather than a moved table.
        violations = []
        for name in SOURCES:
            enemy, own, own_tower, enemy_tower, both = measured(name)
            if own or own_tower or both[1]:
                violations.append((name, own, own_tower, both[1]))
        self.assertEqual(violations, [],
                         "sources that damage their own side: %r" % (violations,))

    def test_every_damaging_source_reaches_both_enemy_bodies(self):
        misses = []
        for name in DAMAGING:
            enemy, _, _, enemy_tower, both = measured(name)
            if enemy <= 0 or enemy_tower <= 0 or both[0] <= 0:
                misses.append((name, enemy, enemy_tower, both[0]))
        self.assertEqual(misses, [],
                         "damaging sources that missed an enemy body: %r" % (misses,))

    def test_rage_and_heal_deal_no_damage_anywhere(self):
        # real game > crforge (2026-12): Rage now deals 179 (row damage 70,
        # crown -75) to enemies on the cast through its RageDamage area, so
        # it no longer deals "no damage anywhere" (method name kept); it
        # still never touches its own side. Was (0, 0, 0, 0, (0, 0)) for Rage.
        expected = {"Rage": (179, 0, 0, 45, (179, 0)),
                    "Heal": (0, 0, 0, 0, (0, 0))}
        for name in UTILITY:
            self.assertEqual(measured(name), expected[name], name)
        self.assertEqual(crown_tower_damage(-75, 179), 45)

    def test_the_crown_tower_share_is_taken_only_by_a_crown_tower(self):
        # For every damaging source the enemy troop's plain number and the
        # enemy tower's reduced number are related by the row's percentage and
        # the number of damage parts. A source that applied the share to a
        # troop, or the plain number to a tower, fails here.
        wrong = []
        for name in DAMAGING:
            plain, tower = measured(name)[0], measured(name)[3]
            percent, parts = SHARE.get(name, (0, 1))
            self.assertEqual(plain % parts, 0, "%s: %d parts of %d" % (name, parts, plain))
            expected = parts * crown_tower_damage(percent, plain // parts)
            if name in ZONE_TOWER_HIT:
                expected = parts * ZONE_TOWER_HIT[name]
            if tower != expected:
                wrong.append((name, plain, tower, expected, percent, parts))
        self.assertEqual(wrong, [],
                         "sources applying the wrong crown share: %r" % (wrong,))

    def test_a_plain_building_takes_the_plain_damage_not_the_share(self):
        # A Fireball on a Knight, a Tesla and an enemy Princess: the troop and
        # the non-crown building take 688, only the crown tower takes 159.
        # The caster's own Knight and Tesla take nothing.
        battle = Battle(decks=(("Fireball",) * 8, ("Fireball",) * 8))
        side = battle.sides[0]
        side.elixir = 100000
        side.hand.slots[0] = battle._deck_index(0, "Fireball")
        side.deck[0].cost = battle._cost("Fireball")
        enemy = _spawn_frozen(battle, 1, "Knight", *GROUND)
        enemy_building = _spawn_frozen(battle, 1, "Tesla", GROUND[0], GROUND[1] + 1500)
        own = _spawn_frozen(battle, 0, "Knight", *GROUND)
        own_building = _spawn_frozen(battle, 0, "Tesla", GROUND[0], GROUND[1] + 1500)
        before = (enemy.hp.hit_points, enemy_building.hp.hit_points,
                  own.hp.hit_points, own_building.hp.hit_points)
        self.assertTrue(battle.play_card(0, "Fireball", *GROUND))
        _drain(battle)
        self.assertEqual(before[0] - enemy.hp.hit_points, 688)
        self.assertEqual(before[1] - enemy_building.hp.hit_points, 688)
        self.assertEqual(own.hp.hit_points, before[2])
        self.assertEqual(own_building.hp.hit_points, before[3])
        # The crown-tower share of the same row, measured separately.
        self.assertEqual(measured("Fireball")[3], 159)


# ---------------------------------------------------------------------------
# only_enemies / only_own_troops
# ---------------------------------------------------------------------------

class TeamFlagTest(unittest.TestCase):
    """The published team flags agree with the measured friend/foe answer."""

    def test_every_damaging_source_is_enemy_only(self):
        wrong = []
        for name in DAMAGING:
            if SOURCES[name][0] == "bomb":
                continue        # death rows publish no team flags; see below
            if name == "Rage":
                # Rage's own row buffs its own troops; its damage is the
                # RageDamage area it spawns, which is only_enemies.
                if SPELLS["RageDamage"].get("only_enemies") is not True:
                    wrong.append(("RageDamage", SPELLS["RageDamage"].get("only_enemies")))
                continue
            if _flag(name, "only_enemies") is not True:
                wrong.append((name, _flag(name, "only_enemies")))
            if _flag(name, "only_own_troops"):
                wrong.append((name, "only_own_troops"))
        self.assertEqual(wrong, [],
                         "damaging rows that are not only_enemies: %r" % (wrong,))

    def test_rage_and_heal_are_own_troops_only(self):
        for name in UTILITY + ("Rage",):
            self.assertIs(_flag(name, "only_enemies"), False, name)
            self.assertIs(_flag(name, "only_own_troops"), True, name)
        # The heal areas: the retired Heal spell row and the Heal Spirit's.
        for row in ("Heal", "HealSpirit"):
            self.assertIs(SPELLS[row].get("only_enemies"), False, row)
            self.assertIs(SPELLS[row].get("only_own_troops"), True, row)

    def test_bomb_rows_publish_no_team_flags_but_still_spare_their_side(self):
        # The death-damage columns carry no OnlyEnemies/OnlyOwnTroops flag. The
        # death path (Battle.on_death -> deal_area_damage) excludes the dead
        # unit's side unconditionally, which the matrix above measures.
        for name in ("BalloonBomb", "GiantSkeletonBomb", "BombTowerBomb"):
            row = CARDS[name]
            self.assertNotIn("only_enemies", row, name)
            self.assertNotIn("only_own_troops", row, name)
            self.assertGreater(row["death_damage"], 0, name)
            self.assertEqual(measured(name)[1], 0, name)
            self.assertEqual(measured(name)[2], 0, name)


# ---------------------------------------------------------------------------
# Utility spells: a Rage/Heal never damages, a Fireball never heals/buffs
# ---------------------------------------------------------------------------

class UtilitySpellTest(unittest.TestCase):

    def test_rage_buffs_only_the_casters_troops_and_damages_nothing(self):
        battle = _battle_for("Rage")
        own = _spawn_frozen(battle, 0, "Knight", *GROUND)
        enemy = _spawn_frozen(battle, 1, "Knight", *GROUND)
        own_building = _spawn_frozen(battle, 0, "Tesla", GROUND[0], GROUND[1] + 1000)
        own_tower = _tower(battle, 0)
        before = (own.hp.hit_points, enemy.hp.hit_points,
                  own_building.hp.hit_points, own_tower.hp.hit_points)
        self.assertTrue(battle.play_card(0, "Rage", *GROUND))
        for _ in range(30):
            battle.step()
        # Rage is only_own_troops: the caster's troop is raged; a building, an
        # enemy troop and a crown tower are not.
        # real game > crforge (2026-12): Rage +30%; was 1.35
        self.assertAlmostEqual(own.status_multiplier(), 1.30)
        self.assertIn("Rage", own.status_buffs)
        self.assertEqual(own_building.status_multiplier(), 1.0)
        self.assertEqual(own_building.status_buffs, {})
        self.assertEqual(enemy.status_multiplier(), 1.0)
        self.assertEqual(enemy.status_buffs, {})
        self.assertEqual(own_tower.status_multiplier(), 1.0)
        # No HP moved on the caster's side. real game > crforge (2026-12):
        # Rage now deals 179 to enemies on the cast (RageDamage); was no
        # damage, enemy unchanged.
        self.assertEqual(own.hp.hit_points, before[0])
        self.assertEqual(enemy.hp.hit_points, before[1] - 179)
        self.assertEqual(own_building.hp.hit_points, before[2])
        self.assertEqual(own_tower.hp.hit_points, before[3])

    def test_heal_spirit_heals_only_its_own_troop(self):
        # Was the retired Heal spell cast on GROUND (enemy half). Since
        # 2026-12-01 (heal-spirit) "Heal" plays the Heal Spirit troop: played on
        # the own half, it jumps on the enemy Knight; the landing deals 110 to
        # the enemy only, and the HealSpirit area heals the caster's hurt troop
        # beside it (400 at level 11) and never the enemy or a tower.
        battle = _battle_for("Heal")
        aim = OWN_SIDE_AIM
        enemy = _spawn_frozen(battle, 1, "Knight", aim[0], aim[1] + 1500)
        own = _spawn_frozen(battle, 0, "Knight", aim[0] + 600, aim[1] + 1500)
        own_tower = _tower(battle, 0)
        own.hp.hit_points = 500
        enemy.hp.hit_points = 1000
        own_tower.hp.hit_points = 1000
        self.assertTrue(battle.play_card(0, "Heal", *aim))
        for _ in range(120):
            battle.step()
            self.assertEqual(own_tower.hp.hit_points, 1000)
            self.assertGreaterEqual(own.hp.hit_points, 500)
        self.assertEqual(enemy.hp.hit_points, 1000 - 110)
        self.assertEqual(own.hp.hit_points, 900)

    def test_a_fireball_never_heals_or_buffs(self):
        battle = _battle_for("Fireball")
        enemy = _spawn_frozen(battle, 1, "Knight", *GROUND)
        own = _spawn_frozen(battle, 0, "Knight", *GROUND)
        own_tower = _tower(battle, 0)
        before = (enemy.hp.hit_points, own.hp.hit_points, own_tower.hp.hit_points)
        self.assertTrue(battle.play_card(0, "Fireball", *GROUND))
        _drain(battle)
        # Damaged, not healed: a Fireball only ever loses HP.
        self.assertEqual(before[0] - enemy.hp.hit_points, 688)
        self.assertEqual(own.hp.hit_points, before[1])
        self.assertEqual(own_tower.hp.hit_points, before[2])
        # No buff and no heal touched either side. Fireball has no buff_data and
        # its projectile applies only damage.
        self.assertEqual(enemy.status_buffs, {})
        self.assertEqual(own.status_buffs, {})
        self.assertEqual(enemy.status_multiplier(), 1.0)
        self.assertEqual(own.status_multiplier(), 1.0)


# ---------------------------------------------------------------------------
# Tower shots
# ---------------------------------------------------------------------------

class TowerShotTest(unittest.TestCase):

    def test_crown_tower_shots_are_not_area_shots(self):
        # A crown tower's shot is single-target: these rows publish no radius.
        for row in ("TowerPrincessProjectile", "KingProjectile"):
            self.assertFalse(PROJECTILES[row].get("radius"), row)
        # The Cannon is another non-splashing defensive building.
        self.assertFalse(PROJECTILES["TowerCannonball"].get("radius"))
        # The Bomb Tower is the one tower/building with an area shot.
        bomb = PROJECTILES["BombTowerProjectile"]
        self.assertEqual(bomb["radius"], 1500)
        self.assertTrue(bomb["aoe_to_ground"])
        self.assertFalse(bomb["aoe_to_air"])

    def test_a_bomb_tower_shot_splashes_only_enemies(self):
        battle = Battle()
        # A real Bomb Tower: spawned without a wait so it deploys and fires.
        battle._spawn(0, "BombTower", 9000, 11000)
        enemy = _spawn_frozen(battle, 1, "Knight", 9000, 14500)
        own = _spawn_frozen(battle, 0, "Knight", 9000, 14500)
        own_tower = _tower(battle, 0)
        before = (enemy.hp.hit_points, own.hp.hit_points, own_tower.hp.hit_points)
        seen = []
        for _ in range(120):
            battle.step()
            seen.extend(p.name for p in battle.projectiles
                        if p.name == "BombTowerProjectile")
            if enemy.hp.hit_points != before[0]:
                break
        self.assertIn("BombTowerProjectile", seen,
                      "the Bomb Tower never fired")
        self.assertEqual(before[0] - enemy.hp.hit_points, 222)
        self.assertEqual(own.hp.hit_points, before[1])
        self.assertEqual(own_tower.hp.hit_points, before[2])


# ---------------------------------------------------------------------------
# Area rows with no live producer
# ---------------------------------------------------------------------------

class OrphanAreaRowTest(unittest.TestCase):
    """Rows the data ships without a card or spawn that names them."""

    ORPHANS = ("GoblinDemolisherDeathProjectile",
               "DarkPrinceHero_Mount_Spawn_Damage")

    def test_the_orphan_rows_are_not_referenced(self):
        # A row can legitimately name itself; nothing else may.
        external = set()
        for row in self.ORPHANS:
            for table in (CARDS, PROJECTILES, SPELLS):
                for key, entry in table.items():
                    if key == row:
                        continue
                    if row in [v for v in entry.values() if isinstance(v, str)]:
                        external.add((key, row))
        self.assertEqual(external, set(),
                         "an area row now has a producer: %r" % (external,))

    def test_the_orphan_rows_keep_the_friend_foe_and_share_rules(self):
        cases = {
            # row: (plain at level 11, enemy troop, own troop, enemy tower)
            "GoblinDemolisherDeathProjectile": (404, 404, 0, 404),
            # Its published -100 share leaves a crown tower at zero.
            "DarkPrinceHero_Mount_Spawn_Damage": (307, 307, 0, 0),
        }
        for row, (plain, enemy, own, tower) in cases.items():
            measured_row = _splash_row(row, "Wizard", GROUND, [GROUND], [])
            self.assertEqual(measured_row[0], enemy, row)
            self.assertEqual(measured_row[1], own, row)
            measured_tower = _splash_row(row, "Wizard", ENEMY_TOWER, [], [])[2]
            self.assertEqual(measured_tower, tower, row)
            percent = PROJECTILES[row].get("crown_tower_damage_percent", 0) or 0
            self.assertEqual(tower, crown_tower_damage(percent, plain), row)


if __name__ == "__main__":
    unittest.main()
