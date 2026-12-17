# Audit: the crown-tower damage share of every damaging playable spell, at
# levels 1/5/9/11/16, against three frozen targets: a ground troop, an enemy
# Princess tower and an enemy King tower.  The same matrix for the rows the
# engine uses as death-damage bombs.
#
# Evidence for the development notes 3.7 (spell damage to Crown
# Towers).  Companion to test_spell_tower_damage.py (route/King activation) and
# test_spell_troop_damage.py (troop/air/building damage).
#
# Method
# ------
# * 50 ms ticks, 1,000 arena units per tile, level-11 towers (Princess 3,052 HP,
#   King 4,824 HP).
# * The card's level is set with Battle.card_levels[0][card]; towers keep the
#   Battle default level 11.  A card's level, not the King's, scales its damage.
# * Troop target: a level-11 Knight spawned with wait_ms=200,000 (frozen, but
#   still targetable).  Princess target: side 1's left tower at (3500, 25500).
#   King target: side 1's King at (9000, 29000).
# * Every target is given 10,000,000 HP before the hit.  A level-16 Rocket is
#   2,372 and a level-16 ClanWarsTowerBomb is 10,000; without headroom the
#   measurement would be clipped by the tower's 3,052/4,824 HP.
# * A single-hit spell is measured as its first burst: step until the target's
#   HP first changes, then 3 more ticks.  This matters for RoyalDelivery, whose
#   impact spawns a DeliveryRecruit that starts hitting the target ~400 ms
#   later; a 300-tick measurement of the level-11 card against a 1,766 HP
#   Knight is 1,766 (the Knight dies), not the 437 the spell row deals.
# * Poison, Tornado and Earthquake carry their damage on buff_data and tick it
#   over life_duration, so they are measured over the whole lifetime
#   (life_duration/50 + 40 ticks).
# * A bomb row has no hitpoints; the battle spawns it, it expires on arrival and
#   on_death runs its death_damage area.  The measurement stops on the
#   detonation tick (settle=0), so a bomb that also spawns children
#   (SkeletonContainer, RoyalDelivery's delivery body) is not credited with
#   their attacks.
# * The engine applies a negative crown share as a cut from the plain damage,
#       crown_tower_damage(p, d) = ceil((max(p, -100) + 100)% * d),
#   for every sign (crforge DirectHit/BuffComponent.java:874): a positive share
#   is a raise (+100 doubles the damage); zero leaves the damage alone.  The effective share pinned below is 100 * tower / troop.
#
# Measured matrix (troop / Princess / King), levels 1, 5, 9, 11, 16
# -----------------------------------------------------------------
# HISTORICAL (the 2023-dump spell rows). Since 2026-12 the spell rows are the
# shipped tables' and CROWN_MATRIX below is authoritative (real game > crforge).
#   Fireball               269/62/62   392/91/91   570/132/132  688/159/159  1100/253/253
#   FireballSpell (alias)  325/75/75   393/91/91   572/132/132  689/159/159  1101/254/254
#   Log                    240/48/48   350/70/70   508/102/102  614/123/123   981/197/197
#   LogProjectileRolling   240/48/48   240/48/48   240/48/48    290/58/58     463/93/93
#   Arrows                 144/36/36   210/54/54   303/78/78    366/93/93     588/147/147
#   BarbLog                151/151/151 220/220/220 320/320/320  386/386/386   617/617/617
#   Freeze                  72/22/22   105/32/32   152/46/46    184/56/56     294/89/89
#   Lightning              413/104/104 602/151/151  875/219/219 1057/265/265  1689/423/423
#   Rocket                 580/145/145 846/212/212 1229/308/308 1484/371/371  2372/593/593
#   RoyalDelivery          171/171/171 249/249/249 362/362/362  437/437/437   699/699/699
#   Snowball                70/21/21   102/31/31   148/45/45    179/54/54     286/86/86
#   Zap                     75/23/23   109/33/33   159/48/48    192/58/58     306/92/92
#   Earthquake             117/78/78   168/111/111 246/162/162  297/195/195   477/312/312
#   Poison                 456/144/144 664/200/200 960/288/288  1160/352/352  1864/560/560
#   Tornado                106/20/20   154/28/28   224/40/40    270/46/46     432/74/74
#
#   bombs (constant at every level: death_damage is never level-scaled)
#   (2026-12-01: the AEO-backed rows below carry the shipped AEO first level)
#   GiantSkeletonBomb      269/269/269   (its full damage, as in the recorded games)
#   BalloonBomb             94/94/94
#   BalloonHero_Bomb        94/94/94
#   BombTowerBomb           87/87/87
#   CommonBomb              90/90/90
#   MagicBomb              160/160/160
#   MightyMinerBomb        130/130/130
#   SkeletonContainer       64/64/64
#   ThrownBomb              90/90/90
#   ClanWarsTowerBomb   10000/10000/10000
#
#   The 0-HP RoyalDelivery row carries death_damage 150, but its name is a
#   SPELL_CARDS row: _spawn routes it to the RoyalDelivery projectile (437 at
#   level 11), so the body itself is not reachable by name and is not in the
#   bomb matrix.  The card's impact is in the spell matrix above.
#
# Duplicate rows for one card (flagged, with both measured values)
# ----------------------------------------------------------------
# HISTORICAL for the first two bullets: since 2026-12 FireballSpell and
# LogProjectileRolling read the shipped Common rows, so each pair of spellings
# measures identically (DuplicateRowTest pins that).
# * Fireball / FireballSpell.  SPELLS["Fireball"] names projectile
#   "FireballSpell" and carries damage 269.  A play of "Fireball" scales that
#   269 on the Common curve (269/392/570/688/1100); a play of the bare
#   projectile row "FireballSpell" scales the row's own 325 on the Rare curve
#   (325/393/572/689/1101).  Both use crown percent -77, so both tower rows are
#   62/91/132/159/253 and 75/91/132/159/254.  A shipped card id (28000000,
#   bridge.card_name) resolves to "Fireball", so the bridge/inject path plays
#   the 269 row; the checked-in HOG_CYCLE_2_8 deck spells it "FireballSpell",
#   so a default-deck play uses the 325 row.
# * Log / LogProjectileRolling.  SPELLS["Log"] is a Common 240 row
#   (240/350/508/614/981); the bare projectile row is Legendary 240
#   (240/240/240/290/463).  Both crown -80, tower 48/70/102/123/197 vs
#   48/48/48/58/93.  Card id 28000011 resolves to "Log"; the default deck
#   spells it "LogProjectileRolling".  Neither alias spelling is a shipped card
#   id (bridge.card_id raises KeyError for both), so these are two engine rows
#   for one real card, not two cards.
# * The remaining card+projectile pairs are one card row plus its projectile
#   row, not two playable names: Arrows/ArrowsSpell, Rocket/RocketSpell,
#   Snowball/SnowballSpell, BarbLog/BarbLogProjectileRolling,
#   RoyalDelivery/RoyalDeliveryProjectile.  Lightning is an instant row with no
#   projectile reference; the raw misspelled "LighningSpell" row is not reached
#   by any card play.  For Arrows, Rocket and Lightning the raw projectile row
#   publishes a different crown percent (-80, -77, -75) from the SPELLS row
#   (-75, -75, -70); _spawn applies the SPELLS row's value, and the
#   measurements below prove the SPELLS value is the one used.  The raw values
#   are pinned so a later data fix has to update this file.
#
# Mismatches / findings reported by this audit
# --------------------------------------------
# 1. GiantSkeletonBomb ships crown_tower_damage_percent 100 and deals 668 to a
#    tower: crforge reads every sign as max(p, -100) + 100, so +100 is a raise
#    to 200% (DirectHitTest.java:129 pins 50 -> 303 of 202, "a raise is allowed
#    too").  Re-pinned from 334 when the port's absolute-share reading was
#    removed (engine-dash, crown-share-raise).  Its sibling MightyMinerBomb
#    (same 334 death_damage, percent 0) deals 334.  Pinned in DeathBombTest.
# 2. Death damage is not level-scaled: every bomb is constant at 1/5/9/11/16.
# 3. Arrows computes the crown share per wave and then sums, so the tower takes
#    93 at level 11 where crown_tower_damage(-75, 366) would say 92.  The
#    effective share is 25.41%, not exactly 25%.
# 4. Poison and Earthquake add the per-tick ceiling: their effective shares are
#    30.34% (row -70) and 65.66% (row -35), not exactly 30%/65%.
# 5. LogProjectileRolling's Legendary curve collapses levels 1/5/9 to 240
#    (only 11 entries); the Log card's Common curve is 240/350/508.  The two
#    spellings of the same card therefore differ by 2.12x at level 11 and
#    2.12x on the tower (123 vs 58).
# 6. RoyalDelivery is not a pure spell: the impact deals its row damage
#    (171/249/362/437/699) and then spawns DeliveryRecruit, which is free to
#    attack.  This audit pins the impact burst; see the method note.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import BOLT_AREAS, Battle, HOG_CYCLE_2_8
from crsim.bridge import card_id, card_name
from crsim.card_data_all import CARDS, PROJECTILES, SPELLS, SPELL_CARDS
from crsim.combat import crown_tower_damage
from crsim.deploy_mask import card_rules as deploy_rules

LEVELS = (1, 5, 9, 11, 16)
PRINCESS = (3500, 25500)      # enemy (side 1) left Princess tower
KING = (9000, 29000)          # enemy (side 1) King tower
# A tile centre: Battle.play_card places through deploy_mask, which lands a
# spell on its tile centre (was (9000, 16000), which the mask moved here).
GROUND = (9500, 16500)        # frozen troop, still targetable
# An own-side spell (RoyalDelivery, and the Log and Barbarian Barrel, which
# deploy like a troop in the real game) is kept on its own half by the mask,
# so it is cast on this own-half tile centre, out of every side-0 crown
# tower's reach, and its target is stood there after the cast.
OWN_SIDE_AIM = (9500, 14500)
BIG_HP = 10_000_000
FREEZE_MS = 200000
ZONE_CARDS = ("Poison", "Tornado", "Earthquake")
ZONE_TICKS = {
    "Poison": 8000 // 50 + 40,
    "Tornado": 1050 // 50 + 40,
    "Earthquake": 3000 // 50 + 40,
}
TICKS = 140                   # longer than every spell projectile's flight

# (card, level) -> (troop damage, Princess tower damage, King tower damage)
# Re-pinned 2026-12 (real game > crforge / the 2023 dump): the card spells now
# read the shipped AEO / BUFF / PROJECTILE table rows (generate_card_data.py,
# "Spell rows from the shipped tables"). Level 11 equals Supercell's June 2026
# crown-tower numbers (Arrows 75, Zap 48, Log 35, Rocket 342, Lightning 265,
# Poison 168, Earthquake 147, Freeze 37, Snowball 45, Rage 45) and the wiki's
# troop damage (Log 268, Lightning 1057, Poison 92/s, Freeze 148, Barbarian
# Barrel 215, Royal Delivery 384). Rage now deals its RageDamage on the cast.
# FireballSpell / LogProjectileRolling are the Hog deck's curated rows.
# Merged with main's rarity-first-level floor (2026-12):
# re-measured on the merged engine; every level-11 row equals the June 2026
# numbers above, levels below the rarity floor read the floor (Log 1-9 = 222).
CROWN_MATRIX = {
    ('Fireball', 1): (325, 75, 75),  # floored at the card's rarity first level (main 0fedb94; was (269, 62, 62))
    ('Fireball', 5): (392, 91, 91),
    ('Fireball', 9): (570, 132, 132),
    ('Fireball', 11): (688, 159, 159),
    ('Fireball', 16): (1100, 253, 253),
    # real game > crforge: the curated 2023 FireballSpell row (Rare 325) now
    # reads the shipped Common 269 row, so both spellings are one curve.
    ('FireballSpell', 1): (325, 75, 75),  # floored at the card's rarity first level (main 0fedb94; was (269, 62, 62))
    ('FireballSpell', 5): (392, 91, 91),
    ('FireballSpell', 9): (570, 132, 132),
    ('FireballSpell', 11): (688, 159, 159),
    ('FireballSpell', 16): (1100, 253, 253),
    ('Log', 1): (222, 29, 29),  # floored at the card's rarity first level (main 0fedb94; was (105, 14, 14))
    ('Log', 5): (222, 29, 29),  # floored at the card's rarity first level (main 0fedb94; was (153, 20, 20))
    ('Log', 9): (222, 29, 29),
    ('Log', 11): (268, 35, 35),
    ('Log', 16): (429, 56, 56),
    # real game > crforge: the curated 2023 LogProjectileRolling row (Legendary
    # 240, -80) now reads the shipped Common 105 / -87 row (Log 268 / 35 at 11).
    ('LogProjectileRolling', 1): (222, 29, 29),  # floored at the card's rarity first level (main 0fedb94; was (105, 14, 14))
    ('LogProjectileRolling', 5): (222, 29, 29),  # floored at the card's rarity first level (main 0fedb94; was (153, 20, 20))
    ('LogProjectileRolling', 9): (222, 29, 29),
    ('LogProjectileRolling', 11): (268, 35, 35),
    ('LogProjectileRolling', 16): (429, 56, 56),
    ('Arrows', 1): (144, 30, 30),
    ('Arrows', 5): (210, 42, 42),
    ('Arrows', 9): (303, 63, 63),
    ('Arrows', 11): (366, 75, 75),
    ('Arrows', 16): (588, 120, 120),
    ('BarbLog', 1): (134, 134, 134),  # floored at the card's rarity first level (main 0fedb94; was (84, 84, 84))
    ('BarbLog', 5): (134, 134, 134),  # floored at the card's rarity first level (main 0fedb94; was (122, 122, 122))
    ('BarbLog', 9): (178, 178, 178),
    ('BarbLog', 11): (215, 215, 215),
    ('BarbLog', 16): (343, 343, 343),
    ('Freeze', 1): (58, 15, 15),
    ('Freeze', 5): (84, 21, 21),
    ('Freeze', 9): (122, 31, 31),
    ('Freeze', 11): (148, 37, 37),
    ('Freeze', 16): (237, 60, 60),
    ('Lightning', 1): (413, 104, 104),
    ('Lightning', 5): (602, 151, 151),
    ('Lightning', 9): (875, 219, 219),
    ('Lightning', 11): (1057, 265, 265),
    ('Lightning', 16): (1689, 423, 423),
    ('Rocket', 1): (701, 162, 162),  # floored at the card's rarity first level (main 0fedb94; was (580, 134, 134))
    ('Rocket', 5): (846, 195, 195),
    ('Rocket', 9): (1229, 283, 283),
    ('Rocket', 11): (1484, 342, 342),
    ('Rocket', 16): (2372, 546, 546),
    ('RoyalDelivery', 1): (150, 150, 150),
    ('RoyalDelivery', 5): (219, 219, 219),
    ('RoyalDelivery', 9): (318, 318, 318),
    ('RoyalDelivery', 11): (384, 384, 384),
    ('RoyalDelivery', 16): (613, 613, 613),
    ('Snowball', 1): (70, 18, 18),
    ('Snowball', 5): (102, 26, 26),
    ('Snowball', 9): (148, 37, 37),
    ('Snowball', 11): (179, 45, 45),
    ('Snowball', 16): (286, 72, 72),
    ('Zap', 1): (75, 19, 19),
    ('Zap', 5): (109, 28, 28),
    ('Zap', 9): (159, 40, 40),
    ('Zap', 11): (192, 48, 48),
    ('Zap', 16): (306, 77, 77),
    ('Earthquake', 1): (96, 60, 60),
    ('Earthquake', 5): (138, 84, 84),
    ('Earthquake', 9): (201, 123, 123),
    ('Earthquake', 11): (243, 147, 147),
    ('Earthquake', 16): (390, 234, 234),
    ('Poison', 1): (288, 64, 64),
    ('Poison', 5): (416, 96, 96),
    ('Poison', 9): (608, 136, 136),
    ('Poison', 11): (736, 168, 168),
    ('Poison', 16): (1176, 264, 264),
    # Tornado re-pinned 2026-12-01 (data-shipped): a zone's crown share is
    # taken of the level's damage per second, then cut to one hit (crforge
    # BuffComponent.crownTowerDamage); level 11 is the wiki's 25 (was 26).
    ('Tornado', 1): (33, 9, 9),
    ('Tornado', 5): (47, 14, 14),
    ('Tornado', 9): (69, 21, 21),
    ('Tornado', 11): (84, 25, 25),
    ('Tornado', 16): (134, 40, 40),
    # Party Rocket lands its chained area (GoblinMorphAOEDamage 9999 Legendary,
    # 0 to towers) in 4 tiles since 2026-12-01; was radius 0 / no damage. The
    # goblin morph is not modelled; levels below 9 are the Legendary floor.
    ('GoblinPartyRocket', 1): (9999, 0, 0),
    ('GoblinPartyRocket', 5): (9999, 0, 0),
    ('GoblinPartyRocket', 9): (9999, 0, 0),
    ('GoblinPartyRocket', 11): (12098, 0, 0),
    ('GoblinPartyRocket', 16): (19298, 0, 0),
    ('Rage', 1): (70, 18, 18),
    ('Rage', 5): (102, 26, 26),
    ('Rage', 9): (148, 37, 37),
    ('Rage', 11): (179, 45, 45),
    ('Rage', 16): (286, 72, 72),
}

# The same three columns for the rows that are death-damage bombs (no hitpoints
# column and a non-zero death_damage).  Re-pinned 2026-12-01 (data-shipped):
# on_death scales death_damage with the dying unit's level on the AEO's rarity
# (real game: Balloon 240, Bomb Tower 222, Giant Skeleton 688, Skeleton Barrel
# 163, Mighty Miner bomb 332 at level 11); it used to deal the raw column.
# MagicBomb is Legendary: levels below 9 sit on its floor.
BOMB_MATRIX = {
    ('GiantSkeletonBomb', 1): (269, 269, 269),
    ('GiantSkeletonBomb', 5): (392, 392, 392),
    ('GiantSkeletonBomb', 9): (570, 570, 570),
    ('GiantSkeletonBomb', 11): (688, 688, 688),
    ('GiantSkeletonBomb', 16): (1100, 1100, 1100),
    ('BalloonBomb', 1): (94, 94, 94),
    ('BalloonBomb', 5): (137, 137, 137),
    ('BalloonBomb', 9): (199, 199, 199),
    ('BalloonBomb', 11): (240, 240, 240),
    ('BalloonBomb', 16): (384, 384, 384),
    ('BalloonHero_Bomb', 1): (94, 94, 94),
    ('BalloonHero_Bomb', 5): (137, 137, 137),
    ('BalloonHero_Bomb', 9): (199, 199, 199),
    ('BalloonHero_Bomb', 11): (240, 240, 240),
    ('BalloonHero_Bomb', 16): (384, 384, 384),
    ('BombTowerBomb', 1): (87, 87, 87),
    ('BombTowerBomb', 5): (127, 127, 127),
    ('BombTowerBomb', 9): (184, 184, 184),
    ('BombTowerBomb', 11): (222, 222, 222),
    ('BombTowerBomb', 16): (355, 355, 355),
    ('CommonBomb', 1): (90, 90, 90),
    ('CommonBomb', 5): (131, 131, 131),
    ('CommonBomb', 9): (190, 190, 190),
    ('CommonBomb', 11): (230, 230, 230),
    ('CommonBomb', 16): (368, 368, 368),
    ('MagicBomb', 1): (160, 160, 160),
    ('MagicBomb', 5): (160, 160, 160),
    ('MagicBomb', 9): (160, 160, 160),
    ('MagicBomb', 11): (193, 193, 193),
    ('MagicBomb', 16): (308, 308, 308),
    ('MightyMinerBomb', 1): (130, 130, 130),
    ('MightyMinerBomb', 5): (189, 189, 189),
    ('MightyMinerBomb', 9): (275, 275, 275),
    ('MightyMinerBomb', 11): (332, 332, 332),
    ('MightyMinerBomb', 16): (531, 531, 531),
    ('SkeletonContainer', 1): (64, 64, 64),
    ('SkeletonContainer', 5): (93, 93, 93),
    ('SkeletonContainer', 9): (135, 135, 135),
    ('SkeletonContainer', 11): (163, 163, 163),
    ('SkeletonContainer', 16): (261, 261, 261),
    ('ThrownBomb', 1): (90, 90, 90),
    ('ThrownBomb', 5): (131, 131, 131),
    ('ThrownBomb', 9): (190, 190, 190),
    ('ThrownBomb', 11): (230, 230, 230),
    ('ThrownBomb', 16): (368, 368, 368),
    ('ClanWarsTowerBomb', 1): (10000, 10000, 10000),
    ('ClanWarsTowerBomb', 5): (14600, 14600, 14600),
    ('ClanWarsTowerBomb', 9): (21200, 21200, 21200),
    ('ClanWarsTowerBomb', 11): (25600, 25600, 25600),
    ('ClanWarsTowerBomb', 16): (40900, 40900, 40900),
}

# The crown-tower percentage the engine actually applies on a card play.
SHIPPED_PERCENT = {
    'Fireball': -77,
    'FireballSpell': -77,
    'Log': -87,
    'LogProjectileRolling': -87,
    'Arrows': -80,
    'BarbLog': 0,
    'Freeze': -75,
    'Lightning': -75,
    'Rocket': -77,
    'RoyalDelivery': 0,
    'Snowball': -75,
    'Zap': -75,
    'Earthquake': -40,
    'Poison': -78,
    'Tornado': -70,
    'Rage': -75,
    'GoblinPartyRocket': -100,
}

# Effective share at level 11, 100 * tower damage / troop damage, rounded to
# two places.  This is the number the bridge exposes against the shipped row.
LEVEL_11_SHARE = {
    'Fireball': 23.11,
    'FireballSpell': 23.11,
    'Log': 13.06,
    'LogProjectileRolling': 13.06,
    'Arrows': 20.49,
    'BarbLog': 100.00,
    'Freeze': 25.00,
    'Lightning': 25.07,
    'Rocket': 23.05,
    'RoyalDelivery': 100.00,
    'Snowball': 25.14,
    'Zap': 25.00,
    'Earthquake': 60.49,
    'Poison': 22.83,
    'Tornado': 29.76,
    'Rage': 25.14,
    'GoblinPartyRocket': 0.0,
}


# ---------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------

def _battle_for(card, level):
    """One battle whose side 0 owns `card` and can pay for it at `level`."""
    # An event battle (new-cards hooks, 2026-12): the NotVisible event cards
    # (Party Rocket, Warmth) are refused on the ladder; this matrix audits rows.
    battle = Battle(decks=((card,) * 8, (card,) * 8), event_cards=True)
    side = battle.sides[0]
    index = battle._deck_index(0, card)
    side.elixir = 100000
    side.hand.slots[0] = index
    # The deck cost table only lists the Hog Cycle eight; use the card's real
    # cost so play_card's payment is not the thing under test.
    side.deck[index].cost = battle._cost(card)
    battle.card_levels[0][card] = level
    return battle, index


def _prepare(battle, target):
    """Spawn/choose the frozen target and give it measurement headroom."""
    if target == "troop":
        battle._spawn(1, "Knight", GROUND[0], GROUND[1], wait_ms=FREEZE_MS)
        unit = [u for u in battle.units if u.side == 1 and u.card == "Knight"][-1]
        aim = GROUND
    elif target == "princess":
        unit = next(u for u in battle.units
                    if u.side == 1 and u.kind == "princess" and u.slot == "left")
        aim = PRINCESS
    else:
        unit = battle.find_king(1)
        aim = KING
    unit.hp.hit_points = BIG_HP
    if unit.hp.maximum < BIG_HP:
        unit.hp.maximum = BIG_HP
    return unit, aim


def _first_burst(battle, unit, ticks=TICKS, settle=3):
    """The damage of the hit(s) on the first tick the target changes."""
    before = unit.hp.hit_points
    for _ in range(ticks):
        battle.step()
        if unit.hp.hit_points != before:
            for _ in range(settle):
                battle.step()
            break
    return before - unit.hp.hit_points


def _measure_spell(card, level, target):
    battle, index = _battle_for(card, level)
    unit, aim = _prepare(battle, target)
    battle.sides[0].hand.slots[0] = index
    # An own-side spell by its deploy rules, so a row spelling of one
    # (LogProjectileRolling, placed as the Log) takes the convention too.
    own_side = not deploy_rules(card).enemy_ok
    if own_side:
        aim = OWN_SIDE_AIM
    if not battle.play_card(0, card, aim[0], aim[1]):
        raise AssertionError("play_card refused %r" % (card,))
    if own_side:
        # test_area_geometry's convention: the target is stood on the cast
        # after it, and the caster's crown towers are silenced and untargetable
        # so only the card changes the target's HP.
        for tower in battle.units:
            if tower.side == 0 and tower.kind in ("king", "princess"):
                tower.hold_fire = True
                tower.activation_delay_ms = 10 ** 9
                tower.target.targeting_component_active = False
                tower.entity.flags |= tower.entity.flag_bits.untargetable
        unit.entity.x, unit.entity.y = aim
    if card in ZONE_CARDS:
        before = unit.hp.hit_points
        for _ in range(ZONE_TICKS[card]):
            battle.step()
        return before - unit.hp.hit_points
    return _first_burst(battle, unit)


def _measure_bomb(card, level, target):
    battle, _ = _battle_for("Knight", level)
    unit, aim = _prepare(battle, target)
    battle._spawn(0, card, aim[0], aim[1], level=level)
    # A bomb has deploy_time up to 3,000 ms, so allow 120 ticks; the blast is
    # one tick and settle=0 keeps spawned children out of the number.
    return _first_burst(battle, unit, ticks=120, settle=0)


def _spell_damaging_cards():
    """The playable spells whose played row can damage anything at all."""
    cards = set()
    for card in list(SPELL_CARDS) + ["FireballSpell", "LogProjectileRolling"]:
        if card == "GoblinCurse":
            # Its row carries BUFF.GoblinCurseDamage (14 dps, -72) since
            # 2026-12, but the engine runs a damage buff only for
            # battle.ZONE_SPELLS, so a cast deals 0 (battle.py gap, reported).
            continue
        spell = SPELLS.get(card, {})
        projectile = spell.get("projectile") or (
            card if card in PROJECTILES else None)
        row = PROJECTILES.get(projectile, {}) if projectile else {}
        child = SPELLS.get(spell.get("spawn_area_effect_object") or "", {})
        if ((spell.get("damage") or 0) > 0
                or (row.get("damage") or 0) > 0
                or ((spell.get("buff_data") or {}).get("damage_per_second") or 0) > 0
                or (child.get("damage") or 0) > 0):
            # Rage's damage is the RageDamage area its row spawns on the cast.
            cards.add(card)
    return cards


def _bomb_rows():
    # A 0-HP death_damage row that is not also a played spell name.  The
    # 0-HP RoyalDelivery row is excluded: _spawn sees the name in SPELL_CARDS
    # and fires the RoyalDelivery projectile instead of the body.
    return {name for name, row in CARDS.items()
            if (row.get("death_damage") or 0) > 0
            and not (row.get("hitpoints") or 0)
            and name not in SPELL_CARDS}


def _played_percent(card):
    """The percent _spawn/_tick_spells/Zone reads for a play of `card`."""
    if card in ZONE_CARDS:
        return (SPELLS[card].get("buff_data") or {}).get(
            "crown_tower_damage_percent", 0) or 0
    if card in BOLT_AREAS:
        # Lightning's bolts are its LighningSpell projectile rows (-75).
        return PROJECTILES[BOLT_AREAS[card]["projectile"]]["crown_tower_damage_percent"]
    spell = SPELLS.get(card, {})
    child = SPELLS.get(spell.get("spawn_area_effect_object") or "", {})
    if not (spell.get("damage") or 0) and (child.get("damage") or 0):
        # Rage: the spawned RageDamage area carries the damage and its share.
        return child.get("crown_tower_damage_percent", 0) or 0
    if spell.get("projectile") or card in ("FireballSpell", "LogProjectileRolling"):
        if spell.get("crown_tower_damage_percent") is not None:
            return spell["crown_tower_damage_percent"] or 0
        row = PROJECTILES.get(spell.get("projectile") or card, {})
        return row.get("crown_tower_damage_percent", 0) or 0
    return spell.get("crown_tower_damage_percent", 0) or 0


class CrownShareMatrixTest(unittest.TestCase):
    """Measure the whole matrix once, then assert every pinned row against it."""

    @classmethod
    def setUpClass(cls):
        cls.measured = {}
        for card in sorted({c for c, _ in CROWN_MATRIX}):
            for level in LEVELS:
                cls.measured[(card, level)] = tuple(
                    _measure_spell(card, level, target)
                    for target in ("troop", "princess", "king"))
        cls.measured_bombs = {}
        for card in sorted({c for c, _ in BOMB_MATRIX}):
            for level in LEVELS:
                cls.measured_bombs[(card, level)] = tuple(
                    _measure_bomb(card, level, target)
                    for target in ("troop", "princess", "king"))

    def test_the_spell_matrix_covers_every_damaging_playable_spell(self):
        cards = _spell_damaging_cards()
        self.assertEqual(sorted(cards), sorted({c for c, _ in CROWN_MATRIX}))
        self.assertEqual(set(CROWN_MATRIX),
                         {(card, level) for card in cards for level in LEVELS})
        self.assertEqual(len(CROWN_MATRIX), len(cards) * len(LEVELS))

    def test_the_bomb_matrix_covers_every_no_hp_death_damage_row(self):
        self.assertEqual(sorted(_bomb_rows()), sorted({c for c, _ in BOMB_MATRIX}))
        self.assertEqual(set(BOMB_MATRIX),
                         {(card, level) for card in _bomb_rows()
                          for level in LEVELS})

    def test_every_measured_spell_row_matches_the_pinned_matrix(self):
        for key, expected in CROWN_MATRIX.items():
            with self.subTest(card=key[0], level=key[1]):
                self.assertEqual(self.measured[key], expected,
                                 "%s level %d" % key)

    def test_every_measured_bomb_row_matches_the_pinned_matrix(self):
        for key, expected in BOMB_MATRIX.items():
            with self.subTest(card=key[0], level=key[1]):
                self.assertEqual(self.measured_bombs[key], expected,
                                 "%s level %d" % key)

    def test_the_princess_and_king_columns_are_identical(self):
        # Both crown towers read the same crown_tower_damage share; nothing in
        # the shipped rows keys the share to the tower kind.
        for (card, level), (_, princess, king) in CROWN_MATRIX.items():
            self.assertEqual(princess, king, "%s level %d" % (card, level))
        for (card, level), (_, princess, king) in BOMB_MATRIX.items():
            self.assertEqual(princess, king, "%s level %d" % (card, level))

    def test_the_shipped_percent_is_the_one_the_engine_reads(self):
        for card, expected in SHIPPED_PERCENT.items():
            self.assertEqual(_played_percent(card), expected, card)

    def test_the_effective_share_follows_the_shipped_percent(self):
        for card in {c for c, _ in CROWN_MATRIX}:
            percent = _played_percent(card)
            for level in LEVELS:
                troop, princess, _ = CROWN_MATRIX[(card, level)]
                with self.subTest(card=card, level=level):
                    self.assertGreater(troop, 0)
                    if card == "Arrows":
                        # One crown calculation per wave, then the waves sum.
                        self.assertEqual(princess, 3 * crown_tower_damage(
                            percent, troop // 3))
                    elif card in ZONE_CARDS:
                        # Per-tick ceiling: at the smallest per-tick number the
                        # share can stray by up to three points (Poison 31.58%
                        # at level 1); at level 11 the pinned share is exact to
                        # two decimals.
                        self.assertLess(
                            abs(100.0 * princess / troop - (100 + percent)), 3.0)
                    else:
                        self.assertEqual(princess,
                                         crown_tower_damage(percent, troop))
                    # The pinned effective share is exactly tower/troop.
                    if level == 11:
                        self.assertEqual(round(100.0 * princess / troop, 2),
                                         LEVEL_11_SHARE[card], card)

    def test_the_tower_share_is_flat_across_levels(self):
        # A fixed percent and a level-scaled damage int give the same share
        # (rounding at small numbers is under one point).
        for card in {c for c, _ in CROWN_MATRIX}:
            percent = 100 + _played_percent(card)
            tolerance = 3.0 if card in ZONE_CARDS else 1.0
            shares = []
            for level in LEVELS:
                troop, princess, _ = CROWN_MATRIX[(card, level)]
                shares.append(100.0 * princess / troop)
            with self.subTest(card=card):
                for share in shares:
                    self.assertLess(abs(share - percent), tolerance)


class DuplicateRowTest(unittest.TestCase):
    """The two playable spellings of Fireball and The Log, and their rows."""

    def test_fireball_and_fireballspell_are_two_rows_for_one_card(self):
        self.assertEqual(SPELLS["Fireball"]["projectile"], "FireballSpell")
        self.assertIn("FireballSpell", PROJECTILES)
        self.assertEqual(SPELLS["Fireball"]["damage"], 269)
        # real game > crforge: the curated row was the 2023 Rare 325; it now
        # reads the shipped Common 269, so the two spellings agree everywhere.
        self.assertEqual(PROJECTILES["FireballSpell"]["damage"], 269)
        self.assertEqual(CROWN_MATRIX[("Fireball", 11)], (688, 159, 159))
        self.assertEqual(CROWN_MATRIX[("FireballSpell", 11)], (688, 159, 159))
        for level in LEVELS:
            self.assertEqual(CROWN_MATRIX[("Fireball", level)],
                             CROWN_MATRIX[("FireballSpell", level)])
        # The shipped card id is the "Fireball" row; the default deck spells
        # the same card "FireballSpell" and reaches the bare projectile row.
        self.assertEqual(card_name(28000000), "Fireball")
        self.assertEqual(card_id("Fireball"), 28000000)
        self.assertIn("FireballSpell", HOG_CYCLE_2_8)
        with self.assertRaises(KeyError):
            card_id("FireballSpell")

    def test_log_and_logprojectilerolling_are_two_rows_for_one_card(self):
        self.assertEqual(SPELLS["Log"]["projectile"], "LogProjectileRolling")
        self.assertIn("LogProjectileRolling", PROJECTILES)
        self.assertEqual(CROWN_MATRIX[("Log", 11)], (268, 35, 35))  # real game > 2023 row (was 614/123)
        # real game > crforge: was the 2023 Legendary row (290, 58, 58).
        self.assertEqual(CROWN_MATRIX[("LogProjectileRolling", 11)], (268, 35, 35))
        # The shipped card id is the "Log" row; the default deck spells the
        # same card "LogProjectileRolling" and reaches the projectile row.
        self.assertEqual(card_name(28000011), "Log")
        self.assertEqual(card_id("Log"), 28000011)
        self.assertIn("LogProjectileRolling", HOG_CYCLE_2_8)
        with self.assertRaises(KeyError):
            card_id("LogProjectileRolling")

    def test_the_two_log_spellings_share_one_curve(self):
        # Until 2026-12 the bare Log projectile row was the 2023 Legendary 240
        # row with an 11-entry curve (240/240/240/290/463). It now reads the
        # shipped Common row (real game > crforge), so both spellings follow
        # the card's curve. Levels 1 and 5 are floored at the Legendary card's
        # first level 9 (main 0fedb94), so they read 222 like level 9.
        for name in ("Log", "LogProjectileRolling"):
            self.assertEqual([CROWN_MATRIX[(name, level)][0]
                              for level in (1, 5, 9, 11, 16)],
                             [222, 222, 222, 268, 429], name)

    def test_the_other_duplicate_rows_are_card_plus_projectile(self):
        pairs = {
            "Arrows": "ArrowsSpell",
            "Rocket": "RocketSpell",
            "Snowball": "SnowballSpell",
            "BarbLog": "BarbLogProjectileRolling",
            "RoyalDelivery": "RoyalDeliveryProjectile",
        }
        for card, projectile in pairs.items():
            self.assertEqual(SPELLS[card]["projectile"], projectile, card)
            self.assertIn(projectile, PROJECTILES, card)
        # Lightning is an instant row with no projectile reference at all; the
        # raw row is the shipped misspelling "LighningSpell" and is never
        # reached by a card play.
        self.assertNotIn("projectile", SPELLS["Lightning"])
        self.assertIn("LighningSpell", PROJECTILES)

    def test_the_spell_row_and_its_projectile_row_now_agree(self):
        # Until 2026-12 these SPELLS rows carried the 2023 shares (-75, -75,
        # -70) and shadowed their projectile rows (-80, -77, -75). The spell
        # rows now read the shipped tables, so the card and the projectile
        # agree, and the measured tower damage is the projectile row's share
        # (Supercell June 2026: Arrows 75, Rocket 342, Lightning 265 at level
        # 11; real game > crforge).
        pairs = {"Arrows": ("ArrowsSpell", -80), "Rocket": ("RocketSpell", -77),
                 "Lightning": ("LighningSpell", -75)}
        for card, (projectile, percent) in pairs.items():
            with self.subTest(card=card):
                self.assertEqual(SPELLS[card]["crown_tower_damage_percent"], percent)
                self.assertEqual(
                    PROJECTILES[projectile]["crown_tower_damage_percent"], percent)
                troop, princess, _ = CROWN_MATRIX[(card, 11)]
                if card == "Arrows":
                    self.assertEqual(
                        princess, 3 * crown_tower_damage(percent, troop // 3))
                else:
                    self.assertEqual(princess, crown_tower_damage(percent, troop))


class DeathBombTest(unittest.TestCase):
    """Death damage scales with the level, and a positive percent is a raise."""

    def test_giant_skeleton_bomb_deals_full_damage_to_a_tower(self):
        # AEO first level since 2026-12-01 (was the 2023 334); level-scaled
        # since data-shipped (688 at level 11, wiki "688 (Death)").
        self.assertEqual(CARDS["GiantSkeletonBomb"]["death_damage"], 269)
        self.assertEqual(
            CARDS["GiantSkeletonBomb"]["crown_tower_damage_percent"], 0)
        # Re-pinned: 1100 off a tower at level 16 in the recorded real games, the plain
        # damage (docs/AI.md); the 2023 row's +100 had doubled it.
        self.assertEqual(BOMB_MATRIX[("GiantSkeletonBomb", 11)], (688, 688, 688))
        self.assertEqual(crown_tower_damage(100, 688), 1376)
        # A death_damage with percent 0 is flat (MightyMinerBomb, AEO first level since 2026-12-01 (was the 2023 334); flat until battle.py scales).
        self.assertEqual(CARDS["MightyMinerBomb"]["death_damage"], 130)
        self.assertEqual(
            CARDS["MightyMinerBomb"]["crown_tower_damage_percent"], 0)
        self.assertEqual(BOMB_MATRIX[("MightyMinerBomb", 11)], (332, 332, 332))

    def test_the_positive_and_negative_crown_share_encodings(self):
        # Positive is a raise, as crforge reads every sign (re-pinned from the
        # port's absolute 334/167; DirectHitTest.java:129 pins 50 of 202 -> 303).
        self.assertEqual(crown_tower_damage(100, 334), 668)
        self.assertEqual(crown_tower_damage(50, 334), 501)
        self.assertEqual(crown_tower_damage(50, 202), 303)
        # Zero is the no-share default and leaves the plain damage alone.
        self.assertEqual(crown_tower_damage(0, 334), 334)
        # A negative percent is a cut from the plain damage and floors at 0%.
        self.assertEqual(crown_tower_damage(-77, 688), 159)
        self.assertEqual(crown_tower_damage(-80, 290), 58)
        self.assertEqual(crown_tower_damage(-87, 268), 35)
        self.assertEqual(crown_tower_damage(-100, 688), 0)
        self.assertEqual(crown_tower_damage(-250, 688), 0)

    def test_death_damage_is_level_scaled(self):
        # Re-pinned 2026-12-01 (data-shipped): was "not level scaled".
        for card in {c for c, _ in BOMB_MATRIX}:
            rows = [BOMB_MATRIX[(card, level)][0] for level in LEVELS]
            with self.subTest(card=card):
                self.assertEqual(rows, sorted(rows), card)
                self.assertGreater(rows[-1], rows[0], card)

    def test_the_bomb_troop_damage_is_the_raw_death_column(self):
        for card in {c for c, _ in BOMB_MATRIX}:
            with self.subTest(card=card):
                self.assertEqual(BOMB_MATRIX[(card, 1)][0],
                                 CARDS[card]["death_damage"], card)

    def test_royal_delivery_the_body_is_not_reachable_by_name(self):
        # The 0-HP RoyalDelivery row carries death_damage 150, but the name is
        # in SPELL_CARDS, so _spawn routes a play of it to the RoyalDelivery
        # projectile (437 at level 11) and the body row is never created by
        # name.  It is therefore excluded from BOMB_MATRIX; the spell impact is
        # in CROWN_MATRIX instead.
        self.assertEqual(CARDS["RoyalDelivery"]["hitpoints"], 0)
        self.assertEqual(CARDS["RoyalDelivery"]["death_damage"], 150)
        self.assertNotIn(("RoyalDelivery", 11), BOMB_MATRIX)
        self.assertEqual(CROWN_MATRIX[("RoyalDelivery", 11)], (384, 384, 384))  # shipped 150 (was 2023 437)
        battle, _ = _battle_for("RoyalDelivery", 11)
        battle._spawn(0, "RoyalDelivery", PRINCESS[0], PRINCESS[1], level=11)
        battle.step()
        self.assertEqual([p.name for p in battle.projectiles],
                         ["RoyalDeliveryProjectile"])

    def test_royal_delivery_impact_is_not_the_whole_card(self):
        # The impact burst is 437 at level 11; the DeliveryRecruit it spawns
        # then attacks, and a 300-tick measurement of the same card kills a
        # 1,766-HP Knight.  Pinned so the choice of measurement is explicit.
        self.assertEqual(
            PROJECTILES["RoyalDeliveryProjectile"]["spawn_character"],
            "DeliveryRecruit")
        battle, index = _battle_for("RoyalDelivery", 11)
        battle._spawn(1, "Knight", GROUND[0], GROUND[1], wait_ms=FREEZE_MS)
        unit = [u for u in battle.units if u.side == 1 and u.card == "Knight"][-1]
        before = unit.hp.hit_points
        battle.sides[0].hand.slots[0] = index
        self.assertTrue(battle.play_card(0, "RoyalDelivery", *GROUND))
        # 357 ticks: Royal Delivery now waits its 3 s deploy (57 ticks more)
        # before the impact (re-pinned 2026-12-01, projectile-mech; was 300).
        for _ in range(357):
            battle.step()
        self.assertEqual(before - (unit.hp.hit_points if unit.hp else 0), 1766)
        self.assertTrue(unit.dead)


if __name__ == "__main__":
    unittest.main()
