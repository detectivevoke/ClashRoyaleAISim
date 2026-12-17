# Real-game mechanics vs the engine

The benchmark here is the real Clash Royale game as of 2026-11-30, not crforge. Each row
gives the real-game rule with numbers and a source, how the engine (`src/crsim`) does it,
the value measured by running the engine, and a verdict. Every checkable row is pinned in
`src/crsim/tests/test_real_game_mechanics.py`. A mismatch is an `expectedFailure` there
(decorator `real_game_mismatch`). Run with `CRSIM_SHOW_MISMATCHES=1` to see each
mismatch's measured engine value in its failure message.

Measured on `60a2e50` with all cards and towers at level 11 unless stated. Balance notes
and deckshop.pro both quote level 11.

**Confidence:** **official** = Supercell patch notes or support; **wiki** = Wikipedia or
the Fandom wiki, quoted through search snippets because Fandom returns HTTP 402 to
automated fetches; **community** = stat sites (deckshop.pro, RoyaleAPI, clasher.us) or
community tests; **uncertain** = sources conflict or are missing.

**Verdicts:** match / **MISMATCH** / unverified (no source, or no probe).

## Summary

| | Count |
|---|---:|
| Mechanics checked | 41 |
| Match | 27 |
| **Mismatch** | **5** (15 pinned failing assertions) |
| Unverified | 9 |

Mismatches, ranked by impact on gameplay:

1. **S2: spell damage level scaling.** Epic and legendary spells are scaled on the Common
   curve. At level 11 the engine's Log deals 614 (real 268, 2.3x), Lightning 1689 (real 1057,
   1.6x) and Poison 1160 in total (real 736). This changes which troops a spell kills, and
   these are among the most-played spells.
2. **B1: Elixir Collector produces no elixir.** The engine never reads the row's
   `mana_collect_amount` or `mana_generate_time_ms`, so a Collector is a 6-elixir building
   that never pays back. Any pump deck is broken.
3. **S1: crown-tower damage of spells.** Ten of eleven spells use pre-June-2026 values (or
   worse, because S2 inflates their base). For example: Log 123 (real 35), Lightning 507
   (real 265), Poison 352 (real 168), Arrows 93 (real 75). Only Fireball (159) matches.
   This adds chip damage and changes the endgame.
4. **S3: Freeze lasts 4.0 s.** Real is 3.5 s since 8 Sep 2026.
5. ~~S5: Rage deals no damage.~~ Fixed 2026-12-01: Rage lands 179 on troops and 45 on a
   crown tower at level 11 (see S5).
6. **E10: a tiebreaker with equal towers is never a draw.** The engine drains side 0 first,
   so side 1 always wins. This is rare in play, but it is a systematic side bias, which
   matters for training. crforge itself gives a draw here, so this is a porting bug.

## Elixir and match clock

| ID | Mechanic | Real game (source, confidence) | Engine (file:line) and measured value | Verdict | Priority |
|---|---|---|---|---|---|
| E1 | Starting elixir | **6 at 0:00, 7 (7.60) at the first deployable moment.** Reconciled 2026-12-01. The "5" (Wikipedia, chess.com, Fandom wiki Elixir page rev 437424) is the 2016-17 client's `globals.csv` `START_MANA=5` (apk 1.7.0 and 2.2.1, github.com/smlbiobot/cr); 2.2.1 also adds `LOGIC_BATTLE_START_COOLDOWN=3500`. The live client reads the mode's timeline instead: `battle_timelines` row "Default" `StartingElixir=6` in every RoyaleAPI cr-api-data dump 2020-02-11 .. 2023-10-18 and in crforge's 16.635.8 tables (BattleRecords.java:270), with Double/Triple Elixir at 0 - the same 0 the wiki gives for those modes, so the wiki's numbers come from the 2017 data. Production runs from the first tick through the 4500 ms start cooldown (crforge MatchSide.visit every step; community guide clashroyalegameplay.weebly.com/elixir.html: "seen as starting with 6 or 7 Elixir as it starts to produce as soon as the timer starts, which is during the battle intro"). No display offset found. Confidence: 6 high (shipped data, several versions); production during the cooldown medium (reference port + one guide, no frame-by-frame capture found) | `timeline.py` `starting_elixir=6`. Measured: 6 at tick 0, 76020 (whole 7) at tick 90 | match | - |
| E1 | Starting elixir | 6. The client's `battle_timelines.csv` row "Default" (data 16.635.8, via crforge) and NamuWiki's current "How to play" page ("엘릭서는 처음 시작할 때 6개가 주어지는데": elixir starts at 6) agree; the "5" of Wikipedia, chess.com and the older NamuWiki revision predates the 24 Apr 2018 start-lock patch. Elixir fills during the 4.5 s start lock, so players see 6-7 after the intro. See `docs/MATCH_RULES.md` M7. **wiki + client data** | `timeline.py:58` `starting_elixir=6`. Measured: 6 at tick 0, 7 at the first legal play (tick 90) | match | - |
| E2 | 1x generation | 1 elixir / 2.8 s ([Wikipedia](https://en.wikipedia.org/wiki/Clash_Royale), community; wiki) | `timeline.py:58` full bar 28000 ms; `match_side.py:244` adds 178/10000 per tick. Measured: 2809 ms per elixir | match | - |
| E3 | Double elixir | Last minute of regulation, i.e. from 2:00 elapsed: "elixir generation doubling during the final minute" (Wikipedia; wiki) | rate 2 from 120 s. Measured: 357/tick from tick 2401 = 1401 ms per elixir | match | - |
| E4 | Overtime, first minute | 2x continues (Wikipedia: tripled only in the final minute of overtime; wiki) | 2x from 180 s to 240 s. Measured: 1401 ms per elixir at tick 3700 | match | - |
| E5 | Triple elixir | Last 60 s of overtime, 2.8/3 = 0.93 s (Wikipedia; wiki) | rate 3 from 240 s, bar 9300 ms. Measured: 537/tick = 931 ms per elixir from tick 4801 | match | - |
| E6 | Elixir cap | 10 (Wikipedia; wiki) | `battle.py:64` `MAX_MANA = 10`. Measured: 10 at tick 225, then flat | match | - |
| E7 | Regulation length | 3:00. Unequal crowns at 3:00 end the match (Wikipedia; wiki) | `battle.py:2939` `_check_win`. Measured: a 1-crown lead ends the match at 180.0 s | match | - |
| E8 | Overtime | 2:00 of sudden death: the first tower destroyed wins (Wikipedia; wiki) | Timeline section 1 from 180 s to 300 s. Measured: a crown at 185 s ends the match within 10 ticks; no end before 300 s with equal crowns | match | - |
| E9 | Tiebreaker | After overtime, towers drain and the side whose lowest tower has the least HP loses ([Supercell, Sept 2019 dev post](https://devtrackers.gg/clash-royale/p/5a49e01f-official-what-we-ve-been-up-to-13th-september-2019); Wikipedia; official) | `battle.py:2921` `drain_step`, `battle.py:2930` `_tiebreaker_drain`. Measured: side 1 500 HP down, so side 0 wins at about 300.x s | match | - |
| E10 | Tiebreaker with identical towers | Draw, no trophy change (Fandom snippet via search; wiki). crforge `LadderMatch.java:100-103` also says "equal lowest towers end it a draw" | `battle.py` `_tiebreaker_drain`: one drain step hits both sides at once, then equal lowest towers end the match with `winner=None`. Measured 2026-12-01: untouched match ends `winner=None` at 300.05 s (tick 6001); side 1 500 HP down gives `winner=0` at 304.4 s | match (was MISMATCH: the old port drained side 0 first) | - |
| E11 | King destroyed | Immediate 3-crown win (Wikipedia; wiki) | `battle.py:2939`; pinned in `test_crowns.py` | match | - |

## Crown towers

| ID | Mechanic | Real game (source, confidence) | Engine and measured value | Verdict | Priority |
|---|---|---|---|---|---|
| T1 | Princess Tower HP | Level 11: 3052; level 15: 4424 (clasher.us / noff.gg via search; community) | `battle.py` `_stat(... mode 6)`. Measured: 3052 / 4424 (level 16: 4858, matching the real_ladder replay) | match | - |
| T2 | King Tower HP | Level 11: 4824; level 15: 7032 (community) | Measured: 4824 / 7032 (level 16: 7728) | match | - |
| T3 | Princess Tower damage | 109 at level 11 (community) | Measured: every shot on a Knight is 109 | match | - |
| T4 | Princess Tower hit speed | 0.8 s ([clasher.us](https://clasher.us/clash-royale/card/Princess_Towers) via search; community) | Row 800 ms. Measured: shots on a still target every 16 ticks = 800 ms | match | - |
| T5 | Tower range | Princess 7.5 tiles, King 7 tiles; the Princess is "0.5 tiles longer" (community) | Rows 7500 / 7000; `battle.py:280` | match | - |
| T6 | Towers target air | Yes (community) | Rows `attacks_air=True` | match | - |
| T7 | King activation trigger | "after a Princess Tower is destroyed or once the King Tower has taken damage" ([Wikipedia](https://en.wikipedia.org/wiki/Clash_Royale); wiki) | `battle.py:1505` (princess death), `battle.py:2004-2013` (damage seen). Measured: a Knight hitting a Princess leaves the King asleep; a Princess kill wakes him | match | - |
| T8 | A spell on the King wakes him | Any damage counts, so a Zap or Fireball touching the King activates him (community guides: [touchtapplay](https://www.touchtapplay.com/best-ways-to-activate-king-tower-in-clash-royale/), [theriagames](https://theriagames.com/guide/clash-royale-king-tower/)) | `battle.py:2347`. Measured: Zap on King gives HP < 4824 and the King awake | match | - |
| T9 | King wake-up delay | No published number; the shipped client row `king_tower.toml` `WaitForKingTowerActivation.OnActivateAction` has `ActionDuration = 3300` (docs/MATCH_RULES.md M10) | `battle.py:1505` 3300 ms. Measured: armed 3300 ms after a Princess dies | match (client data) | - |

## Troops

| ID | Mechanic | Real game (source, confidence) | Engine and measured value | Verdict | Priority |
|---|---|---|---|---|---|
| U1 | Deploy time | 1 s for most troops; Golem 3 s (wiki card pages; community) | `battle.py:382` row `deploy_time`. Measured: Knight first moves at 1050 ms (one 50 ms tick of grain); Golem row 3000 | match | - |
| U2 | First hit | First hit = hit time - load time, counted from entering range ([RoyaleAPI "Secret Stats"](https://royaleapi.com/blog/secret-stats); community) | Knight 1200 - 700. Measured: first hit 500 ms after the Knight stops | match | - |
| U3 | Hit speed | Knight 1.2 s (community) | Measured: Knight hits the tower every 24 ticks = 1200 ms | match | - |
| U4 | Range is edge to edge | Range is measured between collision edges (wiki, community) | Measured: Knight stops 2660 from the tower centre. Expected 1000 + 500 + 1200 = 2700, and 40 is under one 60-unit step | match | - |
| U5 | Level-11 troop stats | Knight 1766 HP / 202 dmg; Giant 3968; Musketeer 720; Hog Rider 1696; Miner 1210; P.E.K.K.A 3760; Balloon 1676; Sparky 1451; Ice Golem 1228 (after 8 Sep 2026); Wizard first hit 0.5 s (after 16 Sep 2026) (RoyaleAPI, deckshop, Supercell notes; community / official) | Measured HP equal for all listed; Knight hit 202 | match | - |
| U6 | Movement speed scale | Medium = 60, Fast = 90, Very Fast = 120 (Fandom glossary via search). Tiles per second not published; the game's recorded traces move each row its speed column per 50 ms frame, and 2016 community timings (Knight ~12 s, Giant ~16 s, Mini P.E.K.K.A ~8 s, Hog ~6 s from own tower to enemy tower) agree (docs/SPEED_UNIT.md) | Measured: Knight (60) moves 60 units/tick = 1.2 tiles/s; first tower damage 12.65 / 16.10 / 9.20 / 7.30 s | match | - |
| U7 | Sight range | Golem 7 -> 7.5, Battle Ram 5.5 -> 6.5 (Supercell, 16 Sep 2026; official) | Rows Golem 7500, Battle Ram 6500 | match | - |
| U8 | Knockback | Fireball knocks back light troops; heavy troops (Giant, Golem, P.E.K.K.A, Mega Knight...) ignore knockback (wiki; community) | `battle.py:1776` `_push_unit`, row `ignore_pushback`. Measured: Fireball moves a Knight about 1000 units and a Giant 0 | match | - |
| U9 | Retargeting | Troops keep their target until it dies or leaves range; load time is the retarget penalty ([Fandom user blog on first attack speed](https://clashroyale.fandom.com/wiki/User_blog:AesDragon/Hidden_card_stats:_First_attack_speed); RoyaleAPI Hero Berserker post, Aug 2026; community) | `targeting.py` (crforge port) | unverified (no probe) | high |
| U10 | River jump | Hog Rider, Royal Hogs and Ram Rider jump the river (wiki) | Row `jump_enabled` (Hog Rider True); `battle.py` `costs_for` water permission | unverified (data only) | medium |
| U11 | Building pull / nearest target | Building-targeting troops go to the nearest building; a placed building pulls them (wiki) | `targeting.py` | unverified | high |
| U12 | Collision mass | Heavier troops push lighter ones (wiki) | Mass loaded (`battle.py` Unit init); knockback ignores mass (crforge) | unverified | medium |

## Spells

| ID | Mechanic | Real game (source, confidence) | Engine and measured value | Verdict | Priority |
|---|---|---|---|---|---|
| S1 | Crown-tower damage, level 11 | Official ([June 2026](https://supercell.com/en/games/clashroyale/blog/release-notes/june-balance-changes-2026) after values; [Sep 2026](https://supercell.com/en/games/clashroyale/zh/blog/release-notes/september-balance-changes-2026) Fireball 172 -> 159): Fireball 159, Arrows 75, Zap 48, Log 35, Rocket 342, Lightning 265, Poison 168, Earthquake 147, Freeze 37, Giant Snowball 45, Rage 45 | `battle.py:2320` (instant spells) and `battle.py:2752` (projectile spells) take the SPELLS row's percent, which overrides the projectile row. Measured: Fireball **159**, Arrows 93, Zap 58, Log 123, Rocket 371, Lightning 507, Poison 352, Earthquake 195, Freeze 56, Snowball 54, Rage **45** (fixed 2026-12-01, S5). Arrows, Zap, Rocket and Snowball equal the pre-June-2026 values that deckshop.pro still lists. The projectile rows already hold the newer percents (ArrowsSpell -80 gives 75, RocketSpell -77 gives 342) | **MISMATCH** (9 of 11) | high |
| S2 | Spell damage, level 11 | [deckshop.pro "Friendly level 11"](https://www.deckshop.pro/card/damage): Fireball 688, Rocket 1484, Zap 192, Arrows 366, Giant Snowball 179, **Log 268, Lightning 1057, Poison 736** (community). Log 384 at level 14 (Sportskeeda) agrees with about 290 at level 11 | `battle.py:2318` and `battle.py:2715` scale by `_rarity(card)` (`battle.py:115`). That returns **Common** for every spell card name, because the SPELLS rows carry no rarity. Measured: Fireball 688, Rocket 1484, Zap 192, Arrows 366, Snowball 179 (Common and Rare are right); **Log 614, Lightning 1689, Poison 1160**. Freeze (184), Earthquake (297) and Tornado are suspect too, but deckshop's numbers for them are ambiguous | **MISMATCH** | **highest** |
| S3 | Freeze duration | 4 s -> 3.5 s (Supercell, 8 Sep 2026; official) | SPELLS Freeze `buff_time`/`life_duration` 4000. Measured: Knight frozen 4000 ms | **MISMATCH** | medium |
| S4 | Zap stun | 0.5 s (wiki) | Row `buff_time` 500; `battle.py:2370`. Measured: 500 ms | match | - |
| S5 | Rage damage | Rage deals damage on cast: 179 at level 11, 286 at level 16 (wiki Cards table); crown tower 54 -> 45 (Supercell June 2026 notes, official), i.e. a 30% -> 25% share. The 179 is the shipped row's 120 base after the 2025 changes (-23% Apr, +21% Aug: 120 x 0.77 x 1.21 = 112) | Rage spawns `RageDamage` (`battle.py` `_area_object_damage`); the row is overridden to base 112 / -75 (`tools/generate_card_data.py` `SPELL_FIELD_OVERRIDES`; the shipped 120 / -70 gave 192 / 58). Measured: 179 to a troop, 45 to a princess tower | match | - |

## Buildings, champions, evolutions

| ID | Mechanic | Real game (source, confidence) | Engine and measured value | Verdict | Priority |
|---|---|---|---|---|---|
| B1 | Elixir Collector | Pumps 1 elixir per interval for its lifetime: 13 s / 1:33 before Oct 2026, 15 s / 1:50 from 6 Oct 2026 (Supercell notes via [AccountShark](https://accountshark.net/blog/clash-royale-october-2026-balance-changes-guide); official via secondary) | Row has `life_time` 110000 (matches 1:50) but `mana_generate_time_ms` 9000. The engine never reads `mana_collect_amount` / `mana_generate_time_ms` / `mana_on_death` (grep: only `card_data_all.py`). Measured: over 60 s the Collector returns 0 elixir; net -6 | **MISMATCH** | high |
| C1 | Champions | One champion per deck. Since the Oct 2025 rework, champions cycle like other cards (3rd-party guide; official notes confirm only "one Champion per deck"). If several of the same champion are out, only the most recent can use its ability ([support](https://support.clashroyale.com/hc/en-us/articles/49484915467291-Champions); official) | `battle.py` `activate_ability`, `ability_charges` per body | unverified | medium |
| C2 | Evolution cycle counts | Per card (e.g. 1 or 2 cycles); not collected here | `match_side.py` `dark_elixir_cost` count | unverified | medium |
| C3 | Cannon hit speed | 0.9 s -> 1.0 s (Supercell, Mar 2025); no later reversal found | Row `hit_speed` 900 | unverified (may have been re-buffed) | low |

## crforge vs the real game

- **Tiebreaker draw (E10).** crforge (`LadderMatch.java:100-103`) gives a draw on equal
  lowest towers, as the real game does. The engine does not, so this is a porting bug,
  not a crforge disagreement.
- **Spell rarity (S2).** The engine's `_rarity` (`battle.py:115-132`) deliberately follows
  crforge's own tables rather than the client catalogue. Its docstring says the crforge
  recordings scale LavaHound on the Common curve. For spells this gives the Common curve
  where the real game uses Epic or Legendary. crforge's `BattleWorld` re-bases area
  effects on their own rarity (`BattleWorld.java:2121`), so the spell part may also be a
  porting gap. The LavaHound part is a real crforge-vs-real disagreement (Lava Hound is
  Legendary in the client), and it is not measured here.
- **Elixir Collector (B1).** crforge reads `manaCollect` (`CharacterEntity.java`,
  `UnitRecords.java`), so this is a porting gap.
- **Crown-tower percents (S1).** The engine's SPELLS rows hold older percents than the
  projectile rows. crforge's data (16.635.8) has the projectile rows at the current values.
- **Recordings.** The `real_ladder` / `scripted_ladder` streams in
  `src/crsim/tests/data/replays` are crforge's output for real battle setups, not captures
  of the game. Where they agree with the engine (starting elixir 6, King wake 3.3 s), that
  is agreement with crforge, not proof about the real game.

## Sources

- Supercell release notes:
  [June 2026](https://supercell.com/en/games/clashroyale/blog/release-notes/june-balance-changes-2026),
  [September 2026](https://supercell.com/en/games/clashroyale/zh/blog/release-notes/september-balance-changes-2026),
  [August 2026](https://supercell.com/en/games/clashroyale/blog/news/final-august-balance-changes-826/),
  [March 2025](https://supercell.com/en/games/clashroyale/blog/release-notes/march-balance-changes),
  [Season 14 (2020)](https://supercell.com/en/games/clashroyale/blog/release-notes/season-14-balance-changes).
- [Wikipedia: Clash Royale](https://en.wikipedia.org/wiki/Clash_Royale) (gameplay section).
- [deckshop.pro damage table](https://www.deckshop.pro/card/damage) (level 11).
- [RoyaleAPI: The Secret Stats](https://royaleapi.com/blog/secret-stats),
  [RoyaleAPI help: hit speed](https://help.royaleapi.com/en/faq_hit_speed.html).
- [Supercell 2019 tiebreaker post](https://devtrackers.gg/clash-royale/p/5a49e01f-official-what-we-ve-been-up-to-13th-september-2019),
  [RoyaleAPI Sept 2019 client update](https://royaleapi.com/blog/september-2019-client-update).
- [Clash Royale support: Champions](https://support.clashroyale.com/hc/en-us/articles/49484915467291-Champions).
- King activation guides: [touchtapplay](https://www.touchtapplay.com/best-ways-to-activate-king-tower-in-clash-royale/),
  [theriagames](https://theriagames.com/guide/clash-royale-king-tower/).
- Elixir Collector October 2026:
  [AccountShark](https://accountshark.net/blog/clash-royale-october-2026-balance-changes-guide).

Fandom wiki pages (Elixir, Battles, Crown Towers) return HTTP 402 to automated fetches,
and BreezeWiki asks for a CAPTCHA. Wiki-level claims above therefore come from search
snippets and Wikipedia, and should be re-checked by hand where a priority is high.
