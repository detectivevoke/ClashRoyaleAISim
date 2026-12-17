# Audit: every playable spell against (a) an enemy crown tower, (b) troops,
# (c) King activation. Companion to test_spell_troop_damage.py (troop side);
# this file owns the tower/King side plus the spell catalogue.
#
# Evidence for the development notes §3.7 (spell damage to
# Crown Towers) and §3.2 (King activation).
#
# Method: arm the caster's hand, play the card at the enemy left Princess
# tower (3500, 25500), step 250 ticks (12.5 s, longer than every projectile's
# flight) and read the tower HP. Troops are placed frozen with wait_ms so they
# cannot walk out of the blast (the same convention as test_spell_troop_damage).
# The King is read from hold_fire / activation_delay_ms.
#
# Measured on the current tree (2026-11-30), after the rarity revert that made
# the row's declared rarity authoritative again. Battle default level 11
# (Princess 3,052 HP; King 4,824 HP), 50 ms ticks, 1,000 arena units per tile.
#
#   card                   path        row %   lvl-11 dmg   tower   verdict
#   ---------------------  ----------  -----   ----------   -----   -------
#   Arrows                 projectile  -75     122 / wave   93      3 waves x 31; all
#                                                                  3 spawn on one tick
#   Fireball               projectile  -77     688          159     §3.7's 159 of 688
#   FireballSpell (deck)   projectile  -77     689          159     same, via card_data.py
#   Rocket                 projectile  -75     1,484        371     25 % of 1,484
#   Snowball               projectile  -70     179          54      30 % of 179
#   Zap                    instant     -70     192          58      30 % of 192
#   Freeze                 instant     -70     184          56      30 % of 184
#   Lightning (28000007)   bolts       -75     1,057        265     25 % of 1,057
#   RoyalDelivery (18)     projectile  0       437          437     full impact;
#                                                                  its recruit
#                                                                  adds 5 x 133
#                                                                  in 250 ticks
#   Log (28000011)         projectile  -80     614          123     20 % of 614
#   LogProjectileRolling   projectile  -80     290          58      20 % of 290
#                          (the Hog Cycle deck alias has no SPELLS row, so it
#                           reads the projectile row's Legendary rarity)
#   Poison                 instant     0       buff_data    352     DoT over 8 s
#   Earthquake             instant     0       buff_data    195     % HP over 3 s
#   Tornado                instant     0       buff_data    46      DoT over 1.05 s
#   DarkMagic / Global-    instant     0       0            0       no damage row
#   Lightning                                                      and no buff_data
#   Graveyard / Barrel /   projectile  0       0            0       summon cards; their
#   GoblinPartyRocket                                              bodies do the work
#   Clone / Heal / Rage /  instant     0       0            0       utility; correct
#   Mirror / WarmSpell...
#
# Poison, Tornado and Earthquake tick their buff_data damage as an area zone;
# their instant hit is 0, so a single 50 ms tick shows nothing.  The tower
# numbers above are measured over the full life_duration.
#
# RoyalDelivery's 437 is its impact, not the whole card: the projectile row names
# a DeliveryRecruit (547 HP) that is made on the impact tile and attacks for 133
# every 1,300 ms.  A 250-tick tower measurement therefore reads 1,102 (437 + five
# recruit hits), so the row-backed test stops at the first drop and the recruit's
# own damage is pinned separately.  GoblinBarrel's own impact is 0; the three
# Goblins its row spawns do the work.
#
# King (§3.2), measured on the current tree:
#   * A fresh King stays dormant (hold_fire True, activation_delay_ms -1) for
#     200+ ticks with no damage. This was broken before ac4328d.
#   * Non-lethal damage to a Princess does NOT wake the King.
#   * Damage to the King itself arms the 3,300 ms delay and wakes it.
#   * A spell that destroys a Princess arms the same 3,300 ms delay.
#   * A 0-damage spell does not wake the King.
#
# Every assertion is a measurement of the current tree, not of a table. The
# only skipped case is the group of spells the shipped data has no damage for.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, _rarity, _stat
from crsim.bridge import EventBridge
from crsim.card_data import PROJECTILES as CURATED_PROJECTILES
from crsim.card_data_all import CARDS as ALL_CARDS
from crsim.card_data_all import CARDS
from crsim.card_data_all import PROJECTILES as ALL_PROJECTILES, SPELLS, SPELL_CARDS
from crsim.combat import crown_tower_damage
from crsim.deploy_mask import SPELL_OWN_SIDE
from crsim.scaling import COMMON

LEVEL = 11
PRINCESS = (3500, 25500)      # enemy (side 1) left princess tower
KING = (9000, 29000)          # enemy (side 1) king tower
TICKS = 250
FREEZE_MS = 200000


# ---------------------------------------------------------------------------
# The spell universe and its classification.
#
# kind:  how play_card routes it on the current tree.
#        "instant"    -> pending_spells, one AreaDamage at the aim point.
#        "projectile" -> pending_spawns, a Projectile from the caster's King.
# role:  what the card is, independent of what the engine models.
#        "damage"     -> must take tower HP.
#        "summon"     -> spawns bodies; the spell itself must not damage.
#        "utility"    -> clone/heal/rage/mirror; no damage.
#        "unmodeled"  -> the real card damages, but the row has neither a damage
#                        column nor a buff_data schedule.
#        "unknown"    -> no SPELLS row and no shipped packet; cannot classify.
# ---------------------------------------------------------------------------
SPELL_TABLE = {
    # card                    (kind,         role,        should_damage_tower)
    "Arrows":                 ("projectile", "damage",    True),
    "BarbLog":                ("projectile", "summon",    False),
    "Clone":                  ("instant",    "utility",   False),
    "DarkMagic":              ("instant",    "unknown",   False),
    "Earthquake":             ("instant",    "damage",    True),
    "Fireball":               ("projectile", "damage",    True),
    "Freeze":                 ("instant",    "damage",    True),
    "GlobalClone":            ("instant",    "utility",   False),
    "GlobalLightning":        ("instant",    "unmodeled", False),
    "GoblinBarrel":           ("projectile", "summon",    False),
    "GoblinCurse":            ("instant",    "unknown",   False),
    "GoblinPartyRocket":      ("projectile", "summon",    False),
    "Graveyard":              ("instant",    "summon",    False),
    # "Heal" left 2026-12-01 (heal-spirit): the card key plays the Heal Spirit
    # troop (card 28000016), not the retired heal spell, so it is no spell card.
    "Lightning":              ("instant",    "damage",    True),
    "Log":                    ("projectile", "damage",    True),
    "Mirror":                 ("instant",    "utility",   False),
    "Poison":                 ("instant",    "damage",    True),
    # Rage deals RageDamage on the cast (real 179 / 45 to a tower, Supercell
    # June 2026; shipped AEO.RageDamage 70/18), so it is a damage card now.
    "Rage":                   ("instant",    "damage",    True),
    "Rocket":                 ("projectile", "damage",    True),
    "RoyalDelivery":          ("projectile", "damage",    True),
    "Snowball":               ("projectile", "damage",    True),
    "Tornado":                ("instant",    "damage",    True),
    # Vines (2026-12, AEO.Vines_AeO) damages in the real game, but its shipped
    # AEO row carries no Damage column and no buff (the snare is an action).
    "Vines":                  ("instant",    "unmodeled", False),
    "WarmSpell":              ("instant",    "unknown",   False),
    "Zap":                    ("instant",    "damage",    True),
    # The checked-in Hog Cycle deck names its two spells this way.
    "FireballSpell":          ("projectile", "damage",    True),
    "LogProjectileRolling":   ("projectile", "damage",    True),
}

PLAYABLE_SPELLS = tuple(SPELL_CARDS) + ("FireballSpell", "LogProjectileRolling")
DAMAGE_CARDS = tuple(c for c, row in SPELL_TABLE.items() if row[1] == "damage")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _path(card):
    """The route play_card takes today: a projectile row or an instant row."""
    spell = SPELLS.get(card, {})
    if spell.get("projectile") or card in ALL_PROJECTILES:
        return "projectile"
    return "instant"


def _scaled_spell_damage(card):
    """The damage the engine applies, read the way _spawn/_tick_spells read it.

    Instant spells use SPELLS[card]["damage"] scaled as Common. Projectile
    spells that name a projectile use that projectile row when SPELLS has no
    damage of its own (FireballSpell, LogProjectileRolling).
    """
    spell = SPELLS.get(card, {})
    own = spell.get("damage") or 0
    if own > 0:
        return _stat(own, LEVEL, COMMON, 1)
    projectile = spell.get("projectile")
    if projectile is None and card in CURATED_PROJECTILES:
        projectile = card
    if projectile:
        row = CURATED_PROJECTILES.get(projectile) or ALL_PROJECTILES.get(projectile, {})
        base = row.get("damage") or 0
        if base > 0:
            return _stat(base, LEVEL, _rarity(projectile), 1)
    return 0


def _published_percent(card):
    """The crown-tower percentage the engine reads for this card."""
    spell = SPELLS.get(card, {})
    if "crown_tower_damage_percent" in spell:
        return spell["crown_tower_damage_percent"] or 0
    projectile = spell.get("projectile")
    if projectile is None and card in CURATED_PROJECTILES:
        projectile = card
    if projectile:
        row = CURATED_PROJECTILES.get(projectile) or ALL_PROJECTILES.get(projectile, {})
        return row.get("crown_tower_damage_percent", 0) or 0
    return 0


def _battle_for(card):
    """A battle whose side 0 can play `card`, with a real MatchCard cost."""
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    side = battle.sides[0]
    index = battle._deck_index(0, card)
    side.elixir = 100000
    side.hand.slots[0] = index
    # Battle.__init__ takes the deck cost from the curated COST table, which
    # only lists the eight Hog Cycle cards; fix it to the card's real cost so a
    # payment test measures play_card, not the deck table.
    side.deck[index].cost = battle._cost(card)
    return battle, index


def _tower(battle, side=1, slot="left"):
    return next(u for u in battle.units
                if u.side == side and u.kind == "princess" and u.slot == slot)


# RoyalDelivery is an own-side spell: deploy_mask.SPELL_OWN_SIDE, and the real
# game also keeps it on your own half, so Battle.play_card (which places through
# deploy_mask) moves a drop on the enemy tower back over the river.  To keep
# measuring its crown-tower share, such a card is cast on the own-half tile
# centre OWN_SIDE_TILE and the tower is stood there after the cast (the
# test_area_geometry convention), at the same offset from the cast as before.
OWN_SIDE_TILE = (9500, 13500)          # out of every crown tower's reach


def _play_at(battle, tower, card, aim):
    if card not in SPELL_OWN_SIDE:
        return battle.play_card(0, card, *aim)
    accepted = battle.play_card(0, card, *OWN_SIDE_TILE)
    # The caster's own crown towers and the moved tower would duel on this
    # half: silence them (test_clone_breadth's convention) and make them
    # untargetable, so only the card damages the tower and the tower's return
    # fire goes to the card's recruit, as on its own half.
    for unit in battle.units:
        if unit.side == 0 and unit.kind in ("king", "princess"):
            unit.hold_fire = True
            unit.activation_delay_ms = 10 ** 9
            unit.target.targeting_component_active = False
            unit.entity.flags |= unit.entity.flag_bits.untargetable
    tower.entity.x = OWN_SIDE_TILE[0] + tower.entity.x - aim[0]
    tower.entity.y = OWN_SIDE_TILE[1] + tower.entity.y - aim[1]
    return accepted


def _cast_at_tower(card, aim=PRINCESS, ticks=TICKS):
    """Play `card` at `aim` and return the measurement."""
    battle, _ = _battle_for(card)
    tower = _tower(battle)
    before = tower.hp.hit_points
    accepted = _play_at(battle, tower, card, aim)
    for _ in range(ticks):
        battle.step()
    return {
        "battle": battle,
        "tower": tower,
        "king": battle.find_king(1),
        "accepted": accepted,
        "before": before,
        "after": tower.hp.hit_points,
        "loss": before - tower.hp.hit_points,
    }


def _spawn_frozen(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    return [u for u in battle.units if u.side == side and u.card == card][-1]


def _first_drop_at_tower(card, aim=PRINCESS, ticks=TICKS):
    """Plays ``card`` at a tower and returns the first HP drop, not the total.

    A spell whose projectile spawns children at the impact (RoyalDelivery) deals
    its own hit first; the children then keep attacking.  Stopping at the first
    drop measures the spell row.
    """
    battle, _ = _battle_for(card)
    tower = _tower(battle)
    before = tower.hp.hit_points
    accepted = _play_at(battle, tower, card, aim)
    loss = 0
    for _ in range(ticks):
        battle.step()
        loss = before - tower.hp.hit_points
        if loss:
            break
    return accepted, loss, battle, tower, before


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------

class SpellCatalogueTest(unittest.TestCase):
    """The table is the audit's contract: every playable spell, once."""

    def test_the_table_covers_every_playable_spell(self):
        self.assertEqual(set(SPELL_TABLE), set(PLAYABLE_SPELLS))
        self.assertEqual(len(SPELL_TABLE), len(PLAYABLE_SPELLS))

    def test_every_classification_matches_the_route_play_card_takes(self):
        for card, (kind, _, _) in SPELL_TABLE.items():
            self.assertEqual(kind, _path(card), card)

    def test_the_checked_in_deck_aliases_are_damage_spells(self):
        for card in ("FireballSpell", "LogProjectileRolling"):
            self.assertEqual(SPELL_TABLE[card][1], "damage", card)
            self.assertGreater(_scaled_spell_damage(card), 0, card)

    def test_every_playable_spell_is_accepted_by_play_card(self):
        for card in PLAYABLE_SPELLS:
            battle, _ = _battle_for(card)
            self.assertTrue(battle.can_play(0, card), card)


# ---------------------------------------------------------------------------
# Crown-tower damage
# ---------------------------------------------------------------------------

class CrownTowerDamageTest(unittest.TestCase):
    """§3.7: a spell's tower damage is its damage times the crown share."""

    def test_single_hit_spells_match_their_published_crown_share(self):
        # Spells whose row is fully reached today. The expected value is derived
        # from the row the engine reads, so a data fix (e.g. Fireball -70 ->
        # -77) moves the assertion with it.
        for card in ("Fireball", "FireballSpell", "Rocket", "Snowball",
                     "Zap", "Freeze", "LogProjectileRolling"):
            with self.subTest(card=card):
                measured = _cast_at_tower(card)
                self.assertTrue(measured["accepted"], card)
                scaled = _scaled_spell_damage(card)
                percent = _published_percent(card)
                self.assertGreater(scaled, 0, card)
                self.assertEqual(measured["loss"], crown_tower_damage(percent, scaled),
                                 "%s: %d of %d, row %+d%%"
                                 % (card, measured["loss"], scaled, percent))

    def test_arrows_is_three_waves_of_its_row_damage(self):
        self.assertEqual(SPELLS["Arrows"]["waves"], 3)
        measured = _cast_at_tower("Arrows")
        scaled = _scaled_spell_damage("Arrows")
        per_wave = crown_tower_damage(SPELLS["Arrows"]["crown_tower_damage_percent"],
                                      scaled)
        # 25 = Arrows' real level-11 crown share per wave (Supercell June 2026:
        # 75 for three waves); was 31 on the 2023 -75 row (real game > crforge).
        self.assertEqual(per_wave, 25)
        # All three waves are created on the same tick (wave_interval is never
        # read), so the tower takes three hits.
        self.assertEqual(measured["loss"], 3 * per_wave)

    def test_fireball_matches_the_measured_real_game_share(self):
        # §3.7 measures the real card as 159 of a 688-damage Fireball (~23%).
        # The curated row carries both -77 and -70; the duplicate -70 wins
        # today, so the engine deals 207 (30%). The evidence and the shadowed
        # row value both say -77, which yields exactly 159.
        scaled = _scaled_spell_damage("Fireball")
        self.assertEqual(scaled, 688, "the §3.7 'of 688' figure")
        self.assertEqual(SPELLS["Fireball"]["crown_tower_damage_percent"], -77,
                         "Fireball's real crown share is 23% (-77)")
        measured = _cast_at_tower("Fireball")
        self.assertEqual(measured["loss"], 159)
        self.assertEqual(measured["loss"], crown_tower_damage(-77, scaled))

    def test_log_card_deals_the_log_row_damage(self):
        # The bridge maps card id 28000011 ("Log") to the card name "Log". The
        # row must point at the rolling projectile that carries the damage
        # (shipped LogProjectileRolling 105 Common, crown -87), not the
        # damage-less visual LogProjectile. Expected: 35 to a tower, 268 to a
        # ground troop (the real level-11 numbers; was 123/614 on the 2023 row).
        self.assertIn("Log", SPELLS)
        self.assertGreater(SPELLS["Log"]["damage"], 0)
        self.assertEqual(SPELLS["Log"]["crown_tower_damage_percent"], -87)
        scaled = _scaled_spell_damage("Log")
        self.assertEqual(scaled, 268)
        measured = _cast_at_tower("Log")
        self.assertEqual(measured["loss"], crown_tower_damage(-87, scaled))
        self.assertEqual(measured["loss"], 35)

    def test_lightning_deals_the_lightning_row_damage(self):
        # The damage lives on the "LighningSpell" projectile row the AEO
        # strikes with (shipped: 413 Common, crown -75); real level 11 is 1057
        # per strike and 265 to a tower (was 1689 / 507 on the 2023 row).
        self.assertGreater(SPELLS["Lightning"]["damage"], 0)
        self.assertEqual(SPELLS["Lightning"]["crown_tower_damage_percent"], -75)
        scaled = _scaled_spell_damage("Lightning")
        self.assertEqual(scaled, 1057)
        measured = _cast_at_tower("Lightning")
        self.assertEqual(measured["loss"], crown_tower_damage(-75, scaled))
        self.assertEqual(measured["loss"], 265)

    def test_royal_delivery_deals_the_delivery_row_damage(self):
        # "RoyalDelivery" originally had no SPELLS row at all (only the empty
        # "RoyalDeliveryArea"), so the card was queued as a zero-damage instant
        # spell. The damage (171) is on RoyalDeliveryProjectile. The row is a
        # projectile row; it deals the delivery damage to the aim point.  That
        # 437 is the impact: the DeliveryRecruit made at the point attacks later
        # (test_royal_delivery_recruit_adds_its_own_tower_damage).
        self.assertTrue("RoyalDelivery" in SPELLS,
                        "RoyalDelivery has no SPELLS row (only RoyalDeliveryArea)")
        self.assertGreater(SPELLS["RoyalDelivery"].get("damage", 0), 0)
        scaled = _scaled_spell_damage("RoyalDelivery")
        # 384 = shipped RoyalDeliveryProjectile 150 Common, the real level-11
        # number (wiki Cards); was 437 on the 2023 171 row.
        self.assertEqual(scaled, 384)
        accepted, loss, battle, _, _ = _first_drop_at_tower("RoyalDelivery")
        self.assertTrue(accepted)
        self.assertEqual(loss, 384)

    def test_royal_delivery_recruit_adds_its_own_tower_damage(self):
        # The impact is 437; the DeliveryRecruit the projectile row names then
        # attacks for 133 every 1,300 ms.  Over the 250-tick cast window it lands
        # six hits on the princess (the tower's return fire eventually removes
        # it), so the card's total is 437 + 6 x 133 = 1,235, not 437.  Was five
        # (1,102) before the push pass ran for ATTACKING units (crforge runs the
        # movement visit in every state): the recruit is now pushed off the
        # tower's collision circle it overlaps and lives into a sixth swing.
        self.assertEqual(ALL_PROJECTILES["RoyalDeliveryProjectile"]["spawn_character"],
                         "DeliveryRecruit")
        scaled = _scaled_spell_damage("RoyalDelivery")
        recruit_damage = _stat(CARDS["DeliveryRecruit"]["damage"], LEVEL,
                               _rarity("DeliveryRecruit"), 1)
        self.assertEqual(scaled, 384)  # real level 11 (was the 2023 437)
        self.assertEqual(recruit_damage, 133)
        measured = _cast_at_tower("RoyalDelivery")
        self.assertTrue(measured["accepted"])
        self.assertEqual(measured["loss"], scaled + 6 * recruit_damage)
        self.assertEqual(measured["loss"], 1182)  # 384 + 6 x 133 (main 1235 used the 2023 437)

    def test_every_damage_spell_takes_hp_from_the_enemy_princess(self):
        # Capstone for §3.7: no card classified "damage" may silently deal 0.
        zeros = []
        for card in DAMAGE_CARDS:
            measured = _cast_at_tower(card)
            if measured["loss"] <= 0:
                zeros.append((card, _scaled_spell_damage(card),
                              _published_percent(card)))
        self.assertEqual(zeros, [],
                         "damage spells that took no tower HP: %r" % (zeros,))

    def test_no_damage_spell_changes_its_own_towers(self):
        for card in DAMAGE_CARDS:
            battle, _ = _battle_for(card)
            own = [u for u in battle.units
                   if u.side == 0 and u.kind == "princess"]
            before = [u.hp.hit_points for u in own]
            self.assertTrue(battle.play_card(0, card, *PRINCESS))
            for _ in range(TICKS):
                battle.step()
            self.assertEqual([u.hp.hit_points for u in own], before, card)

    def test_the_rolling_log_applies_the_crown_share_only_to_the_tower(self):
        # _tick_rolling gives a troop or building the plain damage and a crown
        # tower the row's crown share (see test_spell_troop_damage.py for the
        # troop half).  real game > crforge: the alias row was the 2023
        # Legendary 290 / -80 (58); it now reads the shipped Common row, so it
        # deals the card's 268 and the tower takes 35 (Supercell June 2026).
        measured = _cast_at_tower("LogProjectileRolling")
        self.assertEqual(measured["loss"], 35)
        self.assertEqual(measured["loss"],
                         crown_tower_damage(-87, _scaled_spell_damage(
                             "LogProjectileRolling")))

    def test_instant_spells_can_damage_a_tower_while_the_caster_king_is_dormant(self):
        # _tick_spells uses the caster's King as the attacker. A dormant King
        # has targeting_component_active False, but shared_validate reads only
        # its config (attacks_air/ground True, no do_not_target_towers), so the
        # instant path must still reach a crown tower.
        battle, _ = _battle_for("Zap")
        king = battle.find_king(0)
        self.assertTrue(king.hold_fire)
        self.assertFalse(king.target.targeting_component_active)
        tower = _tower(battle)
        before = tower.hp.hit_points
        self.assertTrue(battle.play_card(0, "Zap", *PRINCESS))
        battle.step()
        self.assertLess(tower.hp.hit_points, before)


# ---------------------------------------------------------------------------
# King activation (§3.2)
# ---------------------------------------------------------------------------

class KingActivationTest(unittest.TestCase):
    """Dormant until the King is damaged or a Princess falls."""

    def test_a_fresh_king_stays_dormant_without_damage(self):
        battle = Battle()
        king = battle.find_king(1)
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, -1)
        for _ in range(200):
            battle.step()
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, -1)

    def test_non_lethal_damage_to_a_princess_does_not_wake_the_king(self):
        battle, _ = _battle_for("Fireball")
        king = battle.find_king(1)
        tower = _tower(battle)
        before_hp = tower.hp.hit_points
        before_king = king.hp.hit_points
        self.assertTrue(battle.play_card(0, "Fireball", *PRINCESS))
        for _ in range(TICKS):
            battle.step()
        self.assertLess(tower.hp.hit_points, before_hp)   # the tower was hit
        self.assertEqual(king.hp.hit_points, before_king)  # the King was not
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, -1)

    def test_damage_to_the_king_arms_the_3300ms_delay(self):
        battle, _ = _battle_for("Fireball")
        king = battle.find_king(1)
        before = king.hp.hit_points
        self.assertTrue(battle.play_card(0, "Fireball", *KING))
        landed = False
        for _ in range(TICKS):
            battle.step()
            if king.hp.hit_points < before:
                landed = True
                break
        self.assertTrue(landed, "the Fireball never reached the King")
        battle.step()   # the King's visit reads the drop on the next tick
        self.assertTrue(king.hold_fire, "the 3,300 ms window must still be dark")
        self.assertGreater(king.activation_delay_ms, 0)
        for _ in range(70):
            battle.step()
        self.assertFalse(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, 0)

    def test_destroying_a_princess_arms_the_3300ms_delay(self):
        battle, _ = _battle_for("Zap")
        princess = _tower(battle)
        king = battle.find_king(1)
        princess.hp.hit_points = 20
        self.assertTrue(battle.play_card(0, "Zap", *PRINCESS))
        battle.step()
        self.assertTrue(princess.dead)
        self.assertTrue(king.hold_fire)
        self.assertGreater(king.activation_delay_ms, 0)
        self.assertLessEqual(king.activation_delay_ms, 3300)
        for _ in range(70):
            battle.step()
        self.assertFalse(king.hold_fire)

    def test_a_zero_damage_spell_does_not_wake_the_king(self):
        # Was the retired Heal spell; since 2026-12-01 (heal-spirit) "Heal" plays
        # the Heal Spirit troop (own side only), so Clone is the zero-damage cast.
        battle, _ = _battle_for("Clone")
        king = battle.find_king(1)
        before = king.hp.hit_points
        self.assertTrue(battle.play_card(0, "Clone", *KING))
        for _ in range(TICKS):
            battle.step()
        self.assertEqual(king.hp.hit_points, before)
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, -1)


# ---------------------------------------------------------------------------
# The direct-hit path (no projectile)
# ---------------------------------------------------------------------------

class DirectHitTowerShareTest(unittest.TestCase):
    """view.crown_tower_target must choose the share, and nothing else."""

    @staticmethod
    def _first_drop(card, percent=None, force_ground=False):
        battle, _ = _battle_for(card)
        battle._spawn(0, card, 3500, 24000, level=LEVEL)
        attacker = [u for u in battle.units
                    if u.side == 0 and u.card == card][-1]
        if force_ground:
            attacker.entity.x, attacker.entity.y = 3500, 24000
            attacker.underground = False
            attacker.entity.state = S.MOVING
            attacker.deploy_countdown = 0
        if percent is not None:
            attacker.target.config = attacker.target.config.copy(
                crown_tower_damage_percent=percent)
        tower = _tower(battle)
        for _ in range(500):
            before = tower.hp.hit_points
            battle.step()
            if tower.hp.hit_points != before:
                return attacker.damage, before - tower.hp.hit_points
        return attacker.damage, None

    def test_an_ordinary_troop_deals_full_damage_to_a_tower(self):
        damage, drop = self._first_drop("Knight")
        self.assertEqual(damage, 202)
        self.assertEqual(drop, 202)
        self.assertEqual(drop, crown_tower_damage(0, damage))

    def test_a_crown_percent_reduces_a_direct_hit(self):
        damage, drop = self._first_drop("Miner", percent=-75, force_ground=True)
        self.assertEqual(damage, 194)
        # The levelled hit is cut (crforge's crownTowerDamage): at level 16 the Miner's
        # real 62 is 310 x 20%; the cut base levelled would give 61.
        self.assertEqual(drop, crown_tower_damage(-75, damage))

    def test_character_rows_that_publish_a_crown_tower_percent(self):
        # The review's data gap ("no CARDS row carries crown_tower_damage_percent,
        # so the Miner's -75 is lost") is closed: the generator now copies the
        # column. Only the Miner carries one (generator REAL_CROWN_PERCENT, with the
        # recorded evidence against GiantSkeletonBomb's 100 and MegaMinionHero's -75).
        carriers = {name: row["crown_tower_damage_percent"]
                    for name, row in ALL_CARDS.items()
                    if row.get("crown_tower_damage_percent")}
        self.assertEqual(carriers, {"Miner": -80})
        from crsim.combat import crown_tower_damage

        self.assertEqual(crown_tower_damage(-75, 400), 100)


# ---------------------------------------------------------------------------
# The play path and the bridge entry point
# ---------------------------------------------------------------------------

class SpellPlayPathTest(unittest.TestCase):
    """play_card must pay, cycle and record every card, instant or not."""

    def test_an_instant_spell_is_paid_and_cycles_its_slot(self):
        battle, _ = _battle_for("Zap")
        side = battle.sides[0]
        before = side.elixir
        self.assertEqual(battle._cost("Zap"), 2)
        self.assertTrue(battle.play_card(0, "Zap", *PRINCESS))
        self.assertEqual(side.elixir, before - 2 * 10000,
                         "an instant spell must cost elixir")
        self.assertEqual(side.hand.slots[0], -1,
                         "a played card must leave the slot it was in")
        self.assertEqual([play[2] for play in battle.plays], ["Zap"])

    def test_bridge_inject_of_a_projectile_spell_casts_it(self):
        # EventBridge.inject is the perception entry point. It used to build a
        # Unit for every card, so casting card id 28000000 (Fireball) raised
        # KeyError. Injecting a spell must queue a cast and damage the tower.
        bridge = EventBridge()
        tower = _tower(bridge.battle)
        before = tower.hp.hit_points
        bridge.inject(0, 28000000, *PRINCESS)   # Fireball
        bridge.step(TICKS)
        self.assertLess(tower.hp.hit_points, before,
                        "an injected Fireball must damage the tower")

    def test_bridge_inject_of_an_instant_spell_casts_it(self):
        # The first bridge fix queued every spell into pending_spawns; an
        # instant spell has no projectile, so _spawn then tries to build a Unit
        # for it and raises KeyError. Card id 28000008 is Zap.
        bridge = EventBridge()
        tower = _tower(bridge.battle)
        before = tower.hp.hit_points
        bridge.inject(0, 28000008, *PRINCESS)   # Zap
        bridge.step(3)
        self.assertLess(tower.hp.hit_points, before,
                        "an injected Zap must damage the tower")


# ---------------------------------------------------------------------------
# Known gaps, pinned so the report and the code cannot drift apart
# ---------------------------------------------------------------------------

class UnmodelledSpellTest(unittest.TestCase):
    """Cards with neither a damage column nor a buff_data schedule stay at zero.

    Poison, Tornado and Earthquake used to be listed here; they now tick their
    buff_data damage as an area zone, so the damage capstone covers them.
    """

    def test_cards_without_a_damage_model_deal_zero(self):
        # DarkMagic and GoblinCurse left this list 2026-12: the new-cards hooks
        # run their card_effects damage (pinned below).
        for card in ("GlobalLightning",):
            measured = _cast_at_tower(card)
            self.assertEqual(measured["loss"], 0, card)

    def test_the_card_effects_spells_hit_the_tower_for_their_crown_damage(self):
        # Re-pinned 2026-12 (new-cards hooks in battle.py; were 0 unmodelled):
        # Void's three strikes on one target, 97 each (wiki Void lv11 crown 97,
        # 3 hits); Goblin Curse's 6 s curse, 60 (wiki crown 10/s); Vines' two
        # snare hits on its one target, 35 each.
        expected = {"DarkMagic": 291, "GoblinCurse": 60, "Vines": 70}
        measured = {card: _cast_at_tower(card)["loss"] for card in expected}
        self.assertEqual(measured, expected)


if __name__ == "__main__":
    unittest.main()
