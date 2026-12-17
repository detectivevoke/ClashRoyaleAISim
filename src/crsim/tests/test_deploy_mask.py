"""crforge's deploy legality, ported as pure functions in crsim.deploy_mask.

Reference cases, crforge @ 1f4243c4aec474199ba83edc329b651686c350c6
(core/src/test/java/org/crforge/core/battle/deploy/):

* MapCheckTest.theBoundsAndTheCell - the four bounds and the cell code on the
  raw point, ported row for row.
* PlacementSearchTest.theLandingTilesAreTheTilesTheSearchEndsOn - landingTiles
  is exactly the set of tiles find() leaves a drop on, with every tower up, a
  side's princess towers down, and a building placed at (width/3, 9000).
* PlacementSearchTest.aTroopTakesTheEnemyPocketsOnlyOnceTheirTowersFall - no
  enemy-half tile while the enemy princesses stand, some once they fall, and a
  fallen tower only opens tiles.
* PlacementSearchTest.aCardTheRowLetsOnTheEnemySideLandsThere - a card with
  CanDeployOnEnemySide lands in the enemy half, never on a tower's tile.
* BattleRecordsTest.java:389-396 - Barbarians false, Miner true, RoyalRecruits
  FullLaneDeploy; SpellCardTest.java:37-48 - Fireball may go on the enemy side
  and is searched for no unit, the Goblin Barrel for its projectile's character.

The remaining cases pin the port's own geometry, derived by hand from
DeployMask.markBox / PlacementSearch.find / CardPlacement.columnInterval.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import deploy_mask as D
from crsim.battle import Battle
from crsim.tilemap import standard_1v1

MAP = standard_1v1()
STRIDE = MAP.width >> 1
ROWS = MAP.height >> 1


def towers():
    """The six towers of a fresh Ladder battle as the mask reads them."""
    battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
    return list(D.board_from_battle(battle).entities)


def princesses_down(entities, side):
    return [e._replace(alive=e.alive and not (e.summoner_tower and e.side == side))
            for e in entities]


def with_building(entities):
    """PlacementSearchTest: a building of the tables placed in side 0's half at (width/3, 9000)."""
    return entities + [D.mask_entity("Tombstone", 0, MAP.width_units() // 3, 9000)]


def tile_of(point):
    if point is None:
        return -1
    return (point[1] // 1000) * STRIDE + point[0] // 1000


def enemy_half(lands, side):
    far = side == 0
    rows = range(ROWS // 2, ROWS) if far else range(0, ROWS // 2)
    return sum(lands[r * STRIDE + c] for r in rows for c in range(STRIDE))


def lands_for(rules, side, entities):
    return D.landing_tiles(MAP, rules, D.mask(MAP, rules, side, entities))


def board(entities=None):
    return D.Board(MAP, towers() if entities is None else entities)


class MapCheckTest(unittest.TestCase):
    """MapCheckTest.theBoundsAndTheCell, every CSV row."""

    CASES = (
        (3500, 10000, 0),
        (-499, 10000, 0),
        (-500, 10000, 15),
        (3500, -500, 16),
        (3500, -499, 19),
        (18000, 10000, 17),
        (17999, 10000, 0),
        (3500, 32000, 18),
        (4500, 16250, 19),
    )

    def test_the_bounds_and_the_cell(self):
        knight = D.card_rules("Knight")
        for x, y, code in self.CASES:
            with self.subTest(x=x, y=y):
                self.assertEqual(D.map_check(MAP, knight, x, y), code)

    def test_a_spell_skips_the_map_check(self):
        fireball = D.card_rules("Fireball")
        for x, y, _ in self.CASES:
            self.assertEqual(D.map_check(MAP, fireball, x, y), D.OK)


class CardColumnsTest(unittest.TestCase):
    def test_the_rows_the_reference_pins(self):
        self.assertFalse(D.card_rules("Barbarians").enemy_ok)   # BattleRecordsTest:389
        self.assertTrue(D.card_rules("Miner").enemy_ok)         # BattleRecordsTest:395
        self.assertTrue(D.card_rules("RoyalRecruits").full_lane)  # BattleRecordsTest:396
        fireball = D.card_rules("Fireball")                     # SpellCardTest:37
        self.assertTrue(fireball.spell)
        self.assertTrue(fireball.enemy_ok)
        self.assertIsNone(fireball.unit)

    def test_a_projectile_row_played_by_name_is_placed_as_its_spell(self):
        # play_card accepts FireballSpell / LogProjectileRolling as the card;
        # the curated CARDS table also lists both rows, which once made them
        # searched as ground troops (a Fireball at a tower was moved to the
        # deploy half, (3499, 14500)).
        for row, spell in (("FireballSpell", "Fireball"), ("LogProjectileRolling", "Log")):
            with self.subTest(row=row):
                by_row = D.card_rules(row)
                self.assertEqual(by_row._replace(name=spell), D.card_rules(spell))
                self.assertTrue(by_row.spell)
        board = D.board_from_battle(Battle())
        self.assertEqual(D.place(0, "FireballSpell", 3500, 25500, board),
                         D.Placement(D.OK, 3500, 25500, None))

    def test_the_goblin_barrel_is_searched_for_its_projectiles_character(self):
        barrel = D.card_rules("GoblinBarrel")
        self.assertTrue(barrel.spell)
        self.assertEqual(barrel.unit_name, "BarrelGoblin")

    def test_the_goblin_drill_is_searched_as_the_building_it_surfaces_as(self):
        drill = D.card_rules("GoblinDrill")
        self.assertFalse(drill.spell)
        self.assertEqual(drill.unit_name, "GoblinDrill")
        self.assertTrue(drill.enemy_ok)
        self.assertTrue(drill.spell_as_deploy)

    def test_the_towers_as_the_mask_reads_them(self):
        by_side = {}
        for e in towers():
            by_side.setdefault((e.side, e.summoner), []).append(e)
        for side in (0, 1):
            (king,) = by_side[(side, True)]
            self.assertEqual((king.no_deploy_w, king.no_deploy_h, king.footprint), (18, 16, 2))
            princesses = by_side[(side, False)]
            self.assertEqual(len(princesses), 2)
            for p in princesses:
                self.assertTrue(p.summoner_tower)
                self.assertEqual((p.no_deploy_w, p.no_deploy_h, p.footprint), (11, 21, 3))


class LandingTilesTest(unittest.TestCase):
    """PlacementSearchTest.theLandingTilesAreTheTilesTheSearchEndsOn, on a card subset."""

    CARDS = ("Knight", "Miner", "Tombstone", "GoblinDrill", "Fireball", "GoblinBarrel",
             "MegaMinion")

    def assert_landing_is_the_search(self, card, side, entities):
        rules = D.card_rules(card)
        grid = D.mask(MAP, rules, side, entities)
        lands = D.landing_tiles(MAP, rules, grid)
        self.assertEqual(len(lands), STRIDE * ROWS)
        for row in range(ROWS):
            for col in range(STRIDE):
                # Tiles a drop is moved off answer by the search, which is the
                # slow part; ring 0 decides every tile that lands.
                found = D.find(MAP, rules, col * 1000 + 500, row * 1000 + 500, side, grid)
                self.assertEqual(lands[row * STRIDE + col],
                                 tile_of(found) == row * STRIDE + col,
                                 "%s side %d tile (%d, %d)" % (card, side, col, row))

    def test_every_card_lands_unmoved_exactly_where_the_search_leaves_it(self):
        base = towers()
        for card in self.CARDS:
            for side in (0, 1):
                for entities in (base, princesses_down(base, 1 - side), with_building(base)):
                    self.assert_landing_is_the_search(card, side, entities)


class PocketTest(unittest.TestCase):
    """PlacementSearchTest.aTroopTakesTheEnemyPocketsOnlyOnceTheirTowersFall."""

    def test_a_troop_takes_the_enemy_pockets_only_once_their_towers_fall(self):
        knight = D.card_rules("Knight")
        base = towers()
        for side in (0, 1):
            up = lands_for(knight, side, base)
            down = lands_for(knight, side, princesses_down(base, 1 - side))
            self.assertEqual(enemy_half(up, side), 0)
            self.assertGreater(enemy_half(down, side), 0)
            for t in range(len(up)):
                self.assertTrue(not up[t] or down[t], "side %d tile %d" % (side, t))

    def test_the_pockets_end_at_the_king_box(self):
        # The princess boxes span rows 15..35; the king box rows 21..36 across
        # the width. With both princesses down only the rows before the king
        # box open in the enemy half (rows 16..20: the bridge tiles of row 16,
        # then dry land), and every column takes part.
        knight = D.card_rules("Knight")
        down = lands_for(knight, 0, princesses_down(towers(), 1))
        opened = {(r, c) for r in range(ROWS // 2, ROWS) for c in range(STRIDE)
                  if down[r * STRIDE + c]}
        self.assertEqual({r for r, _ in opened}, {16, 17, 18, 19, 20})
        self.assertEqual({c for _, c in opened}, set(range(0, 18)))
        self.assertEqual({c for r, c in opened if r == 16}, {3, 14})

    def test_one_fallen_princess_opens_only_its_own_side(self):
        knight = D.card_rules("Knight")
        base = towers()
        left_down = [e._replace(alive=False) if (e.side == 1 and e.summoner_tower and e.x < 9000)
                     else e for e in base]
        lands = lands_for(knight, 0, left_down)
        opened = {c for r in range(ROWS // 2, ROWS) for c in range(STRIDE)
                  if lands[r * STRIDE + c]}
        self.assertTrue(opened)
        self.assertLessEqual(max(opened), 8)

    def test_the_recorded_pocket_plays_land_unmoved(self):
        # real_ladder ticks 2037 and 2077: side 0's Barbarians at (8499, 20500)
        # and Phoenix at (8500, 20500), after side 1's left princess fell.
        board_down = D.Board(MAP, [e._replace(alive=False) if (e.side == 1 and e.summoner_tower
                                                               and e.x < 9000) else e
                                   for e in towers()])
        self.assertEqual(D.relocate(0, "Barbarians", 8499, 20500, board_down), (8499, 20500))
        self.assertEqual(D.relocate(0, "Phoenix", 8500, 20500, board_down), (8500, 20500))


class EnemySideTest(unittest.TestCase):
    """PlacementSearchTest.aCardTheRowLetsOnTheEnemySideLandsThere and the tunnel gate."""

    def test_a_card_the_row_lets_on_the_enemy_side_lands_there_never_on_a_tower(self):
        anywhere = D.card_rules("Knight")._replace(enemy_ok=True)
        base = towers()
        lands = lands_for(anywhere, 0, base)
        self.assertGreater(enemy_half(lands, 0), 0)
        for tower in base:
            self.assertFalse(lands[(tower.y // 1000) * STRIDE + tower.x // 1000],
                             "tower at (%d, %d)" % (tower.x, tower.y))

    def test_the_recorded_miner_plays_land_unmoved(self):
        # real_ladder 1034 (1500, 26500) and 2197 (8500, 31500); scripted_ladder
        # 810 and 2327 (1500, 25500). A tunnelling unit takes no symmetrical snap.
        b = board()
        for x, y in ((1500, 26500), (8500, 31500), (1500, 25500)):
            self.assertEqual(D.relocate(0, "Miner", x, y, b), (x, y))
            self.assertTrue(D.legal(0, "Miner", x, y, b))

    def test_a_knight_dropped_on_the_enemy_side_is_moved_to_its_own_half(self):
        # crforge refuses only at the map check or with no tile in 30 rings; an
        # enemy-half drop on dry land is accepted and moved to the nearest legal
        # tile, here the river bank row 14.
        b = board()
        self.assertEqual(D.relocate(0, "Knight", 1500, 26500, b), (1499, 14500))
        self.assertEqual(D.relocate(0, "Knight", 9000, 24000, b), (8500, 14500))

    def test_the_miner_on_the_river_is_refused_by_the_map_check(self):
        b = board()
        self.assertEqual(D.place(0, "Miner", 9000, 16000, b).code, D.CODE_CELL)
        self.assertFalse(D.legal(0, "Knight", 9000, 16000, b))

    def test_the_miner_cannot_land_on_an_enemy_tower_footprint(self):
        b = board()
        # The enemy left princess's 3x3 footprint: cols 2..4, rows 24..26.
        self.assertNotEqual(tile_of(D.relocate(0, "Miner", 3500, 25500, b)),
                            25 * STRIDE + 3)

    def test_the_goblin_drill_lands_on_the_tile_centre_unsnapped(self):
        b = board()
        self.assertEqual(D.relocate(0, "GoblinDrill", 3200, 22100, b), (3500, 22500))


class RealGameRuleTest(unittest.TestCase):
    """The real-game benchmark: docs/REAL_GAME_ENGAGEMENTS.md (on main) item 2 (pocket
    deploy after a Princess Tower falls) and item 10 (Miner deploys anywhere), both
    source S12 (Clash Royale Wiki card pages), confidence H. The points are those of
    test_real_engagements.test_destroyed_princess_opens_the_pocket and
    test_miner_can_be_deployed_on_the_enemy_side."""

    def test_the_miner_deploys_anywhere_on_the_enemy_side(self):
        self.assertEqual(D.relocate(0, "Miner", 14500, 23300, board()), (14500, 23500))
        self.assertEqual(D.relocate(0, "GoblinDrill", 14500, 23300, board()), (14500, 23500))

    def test_a_fallen_princess_opens_its_lane_pocket(self):
        right_down = [e._replace(alive=False) if (e.side == 1 and e.summoner_tower
                                                  and e.x > 9000) else e for e in towers()]
        # Tile row 21 is the first row of the enemy king's 18x16 box (rows 21..36),
        # so the drop lands on the pocket's last row, 20, still in the enemy half.
        self.assertEqual(D.relocate(0, "Knight", 14500, 21000, D.Board(MAP, right_down)),
                         (14500, 20500))
        # With the tower standing the same drop is moved back to its own half.
        self.assertLess(D.relocate(0, "Knight", 14500, 21000, board())[1], 16000)


class FootprintTest(unittest.TestCase):
    def test_a_building_closes_its_footprint_box(self):
        # Tombstone collision 1000 -> footprint 3 tiles; at (6000, 9000) the box
        # is cols (6000-1500)/1000..(6000+1500)/1000 = 4..6, rows 7..9.
        entities = with_building(towers())
        knight = D.card_rules("Knight")
        lands = lands_for(knight, 0, entities)
        for r in range(7, 10):
            for c in range(4, 7):
                self.assertFalse(lands[r * STRIDE + c], (c, r))
        self.assertTrue(lands[10 * STRIDE + 5])
        self.assertTrue(lands[8 * STRIDE + 7])
        found = D.relocate(0, "Knight", 5500, 8500, D.Board(MAP, entities))
        self.assertIsNotNone(found)
        self.assertNotIn((found[0] // 1000, found[1] // 1000),
                         {(c, r) for c in range(4, 7) for r in range(7, 10)})

    def test_an_even_building_is_searched_on_the_tile_edge(self):
        # Tesla, collision 500 -> footprint 2: snapped to the tile corner.
        self.assertEqual(D.relocate(0, "Tesla", 6700, 10300, board()), (6000, 10000))

    def test_the_own_towers_close_their_footprints(self):
        knight = D.card_rules("Knight")
        lands = lands_for(knight, 0, towers())
        for r in range(5, 8):
            for c in range(2, 5):
                self.assertFalse(lands[r * STRIDE + c], (c, r))


class SymmetricalSnapTest(unittest.TestCase):
    def test_a_ground_troop_is_mirrored_by_one_unit(self):
        b = board()
        self.assertEqual(D.relocate(1, "Knight", 3500, 22500, b), (3499, 22499))
        self.assertEqual(D.relocate(1, "Knight", 3499, 22499, b), (3499, 22499))
        self.assertEqual(D.relocate(0, "Knight", 3500, 10500, b), (3499, 10500))
        self.assertEqual(D.relocate(0, "Knight", 14500, 10500, b), (14500, 10500))

    def test_a_flying_troop_and_a_building_are_not_snapped(self):
        b = board()
        self.assertEqual(D.relocate(0, "MegaMinion", 3500, 10500, b), (3500, 10500))
        self.assertEqual(D.relocate(1, "Tombstone", 3500, 21500, b), (3500, 21500))


class SpellClampTest(unittest.TestCase):
    def test_a_spell_lands_on_the_clamped_tile_centre(self):
        b = board()
        for (x, y), expected in (((-500, 9000), (500, 9500)),
                                 ((18500, 10000), (17500, 10500)),
                                 ((9000, 33000), (9500, 31500)),
                                 ((-1, -1), (500, 500)),
                                 ((9250, 24100), (9500, 24500))):
            with self.subTest(x=x, y=y):
                self.assertEqual(D.clamp_spell(x, y, MAP), expected)
                self.assertEqual(D.relocate(0, "Fireball", x, y, b), expected)

    def test_a_spell_may_land_on_the_river_and_on_a_tower(self):
        b = board()
        self.assertEqual(D.relocate(0, "Zap", 9000, 16000, b), (9500, 16500))
        self.assertEqual(D.relocate(0, "Fireball", 3500, 25500, b), (3500, 25500))

    def test_the_goblin_barrel_is_snapped_as_its_goblin(self):
        b = board()
        self.assertEqual(D.relocate(0, "GoblinBarrel", 3500, 21500, b), (3499, 21500))


class RollingSpellOwnSideTest(unittest.TestCase):
    """The Log and the Barbarian Barrel deploy like a troop (real game).

    Clash Royale Wiki, The Log and Barbarian Barrel card pages: "It can only be
    deployed on the player's own side." They roll into the enemy half from there.
    A fallen princess opens its lane's pocket to them as to a troop
    (docs/REAL_GAME_ENGAGEMENTS.md item 2), and the Log's history (Clan Wars
    update, 25/4/2018) lets it on the river once a crown tower has fallen.
    Their spell rows publish no CanDeployOnEnemySide column, so before
    deploy_mask.SPELL_OWN_SIDE listed them they took the spells' "anywhere".
    """

    ROLLING = ("Log", "BarbLog", "LogProjectileRolling")

    @staticmethod
    def _right_down(side):
        """The board with the right princess of the caster's enemy fallen."""
        return D.Board(MAP, [e._replace(alive=False) if (e.side == 1 - side and e.summoner_tower
                                                         and e.x > 9000) else e
                             for e in towers()])

    def test_the_rows_keep_them_off_the_enemy_side(self):
        for card in self.ROLLING:
            with self.subTest(card=card):
                rules = D.card_rules(card)
                self.assertTrue(rules.spell)
                self.assertFalse(rules.enemy_ok)
                self.assertTrue(rules.on_buildings)

    def test_they_may_be_cast_on_an_own_tower(self):
        # Recorded real games do it in 7 to 12% of their plays (docs/AI.md).
        b = board()
        for card in ("Log", "BarbLog", "RoyalDelivery"):
            with self.subTest(card=card):
                for side, y in ((0, 6500), (1, 25500)):
                    x, at = D.relocate(side, card, 14500, y, b)
                    self.assertLessEqual(abs(x - 14500) + abs(at - y), 2)

    def test_no_enemy_half_tile_while_the_princesses_stand(self):
        for card in ("Log", "BarbLog"):
            rules = D.card_rules(card)
            for side in (0, 1):
                with self.subTest(card=card, side=side):
                    lands = lands_for(rules, side, towers())
                    self.assertEqual(enemy_half(lands, side), 0)
                    self.assertGreater(sum(lands), 100)

    def test_an_own_half_cast_lands_unmoved(self):
        b = board()
        # The Log is searched for no unit: the tile centre. The Barbarian
        # Barrel is searched for its Barbarian and takes the ground troop's
        # symmetrical snap (x - 1 on the left half, y - 1 for side 1).
        for card, side, point, expected in (
                ("Log", 0, (3500, 10500), (3500, 10500)),
                ("Log", 1, (14500, 21500), (14500, 21500)),
                ("BarbLog", 0, (14500, 12500), (14500, 12500)),
                ("BarbLog", 1, (3500, 22500), (3499, 22499))):
            with self.subTest(card=card, side=side):
                self.assertEqual(D.relocate(side, card, *point, b), expected)

    def test_a_deep_enemy_cast_never_lands_in_the_enemy_half(self):
        # crforge refuses only at the map check (a spell skips it) or with no
        # tile in 30 rings, so the drop is moved to the nearest own-half tile,
        # the river bank (row 14 for side 0, row 17 for side 1); before the
        # rule it landed where it was aimed (side 0 at (14500, 26500)).
        b = board()
        for card in ("Log", "BarbLog"):
            with self.subTest(card=card):
                self.assertEqual(D.relocate(0, card, 14500, 26500, b), (14500, 14500))
                self.assertEqual(D.relocate(1, card, 14500, 5500, b)[:1], (14500,))
                self.assertGreaterEqual(D.relocate(1, card, 14500, 5500, b)[1], 17000)
                self.assertNotEqual(D.relocate(0, card, 14500, 26500, b),
                                    (14500, 26500))

    def test_the_river_is_closed_while_the_princesses_stand(self):
        b = board()
        for card in ("Log", "BarbLog"):
            with self.subTest(card=card):
                self.assertEqual(D.relocate(0, card, 14500, 16000, b), (14500, 14500))
                self.assertGreaterEqual(D.relocate(1, card, 14500, 16000, b)[1], 17000)

    def test_a_fallen_princess_opens_its_pocket_and_river(self):
        for card in ("Log", "BarbLog"):
            snap = 1 if card == "BarbLog" else 0
            with self.subTest(card=card):
                # Side 0 into side 1's right pocket: rows 15..20 open in that
                # lane (the river rows 15..16 and the land up to the king box).
                down = self._right_down(0)
                self.assertEqual(D.relocate(0, card, 14500, 20500, down), (14500, 20500))
                self.assertEqual(D.relocate(0, card, 14500, 26500, down), (14500, 20500))
                self.assertEqual(D.relocate(0, card, 14500, 15500, down), (14500, 15500))
                # Side 1 into side 0's right pocket.
                down = self._right_down(1)
                self.assertEqual(D.relocate(1, card, 14500, 11500, down),
                                 (14500, 11500 - snap))
                self.assertEqual(D.relocate(1, card, 14500, 5500, down),
                                 (14500, 11500 - snap))
                # The other lane stays closed: its princess still stands.
                self.assertEqual(D.relocate(1, card, 3500, 11500, down)[1] >= 17000, True)
                lands = lands_for(D.card_rules(card), 0, self._right_down(0).entities)
                opened = {c for r in range(ROWS // 2, ROWS) for c in range(STRIDE)
                          if lands[r * STRIDE + c]}
                self.assertTrue(opened)
                self.assertGreaterEqual(min(opened), 9)

    def test_play_card_moves_an_enemy_half_log_back_over_the_river(self):
        for card in ("Log", "BarbLog"):
            with self.subTest(card=card):
                battle = Battle(decks=((card,) + ("Knight",) * 7, ("Knight",) * 8))
                battle.start_cooldown = False
                self.assertTrue(battle.play_card(0, card, 14500, 26500))
                # pending_spawns entry: (time, side, row, x, y, level, ...).
                self.assertEqual(battle.pending_spawns[-1][3:5], (14500, 14500))


class ColumnIntervalTest(unittest.TestCase):
    def test_the_open_column_with_every_tower_up(self):
        b = board()
        self.assertEqual(D.place(0, "Knight", 3500, 10500, b).interval, (0, 14500))
        # Side 1: rows 17..31 open (side 0's boxes reach row 16), shifted half a
        # tile and lowered by one.
        self.assertEqual(D.place(1, "Knight", 3500, 20500, b).interval, (17499, 31000))

    def test_a_card_on_the_enemy_side_has_no_column(self):
        self.assertIsNone(D.place(0, "Miner", 1500, 26500, board()).interval)

    def test_a_spell_has_no_column(self):
        self.assertIsNone(D.place(0, "Fireball", 3500, 10500, board()).interval)


class RefusalTest(unittest.TestCase):
    def test_no_legal_tile_answers_no_position(self):
        closed = D.card_rules("Knight")._replace(margin=9)
        self.assertEqual(D.place(0, closed, 3500, 10500, board()).code, D.NO_POSITION)
        self.assertIsNone(D.relocate(0, closed, 3500, 10500, board()))

    def test_a_full_lane_card_keeps_only_whole_rows(self):
        recruits = D.card_rules("RoyalRecruits")
        lands = lands_for(recruits, 0, towers())
        for r in (2, 3, 5, 6, 7):
            self.assertFalse(any(lands[r * STRIDE:(r + 1) * STRIDE]), r)
        self.assertTrue(any(lands[10 * STRIDE:11 * STRIDE]))


if __name__ == "__main__":
    unittest.main()
