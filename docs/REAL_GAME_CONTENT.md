# Real-game benchmark for live battle content

Written 2026-12-01 against main `8fbaa77`. It is the claim register for
`src/crsim/tests/test_real_content.py`: 152 tests covering champion and hero abilities,
tower troops, evolutions, attached riders and the special cards. 25 pass today; 127 are
`expectedFailure` markers (`@open_("not yet modelled: …")`).

The tests were written independently of the code building this content, so the content
is graded against claims it did not choose. Authority follows the development notes: the
real game first, then the shipped tables, then crforge.

## How to use it

- **When an implementation lands**, its tests turn into *unexpected successes* and the
  suite goes red. Delete the `@open_` marker in the same commit.
- **To see what an open claim fails on**, run with the markers off:
  `CRSIM_CONTENT_STRICT=1 python -m unittest test_real_content`
  (from `src/crsim/tests`). The full file runs in about 5 s.
- **Two APIs do not exist yet.** The tests call them by the names
  the development notes proposes:
  - `Battle(slot_flags=(flags0, flags1))` with `match_side.EVOLUTION_SLOT` (§1.1);
  - `Battle(tower_troops=(sel0, sel1), tower_levels=(l0, l1))` with the support-card
    names `King_PrincessTowers`, `King_CannonTowers`, `King_KnifeTowers`,
    `King_ChefTowers` (§3.1).

  If the final API differs, change only `_evo_battle` and `_tower_battle` in the test
  file, never the claims.
- **The evolution and tower-troop tests have not been run past their setup**, because the
  setup raises today. When those APIs land, check that any failure is in the claim and not
  in the scenario before you change a number.
- **Every other open test** was checked in strict mode: it fails on its claim (or on the
  ability being refused), not on its own setup.

## Sources

| Key | Source | Read |
|---|---|---|
| W:<page> | Clash Royale Fandom wiki, `https://clashroyale.fandom.com/wiki/<page>`: infobox, attribute tables and the level-11 `#vardefine` values in the page source (MediaWiki API) | 2026-12-01 |
| SC-AUG | Supercell, [final August balance changes](https://supercell.com/en/games/clashroyale/blog/news/final-august-balance-changes-826/) (2026-08-04): every champion and hero ability is single-use except Boss Bandit's | via CONTENT_PLAN §2.0 |
| T | The shipped 16.635.8 rows, as quoted in the development notes. Used only where the wiki is silent or stale, and marked so | — |

**Confidence.**
- **High:** the wiki stat table or infobox, agreeing with the table.
- **Medium:** wiki prose only, or the wiki and the table disagree on a detail the test
  avoids.
- **Low:** inferred.

**Wiki "cooldown" figures are stale.** GK 12 s, AQ 17 s, MM 13 s, Monk 17 s, SK 20 s and
LP 30 s are superseded by SC-AUG (single use). The tests use single use.

## 1. Champions (37 tests, 9 pass)

| Claim (level 11) | Source | Conf. | Test |
|---|---|---|---|
| Golden Knight 1799 HP, 4 elixir | W:Golden_Knight | high | `ChampionStatsTest.test_golden_knight_hp_1799_cost_4` ✓ |
| Archer Queen 1000 HP, 5 elixir | W:Archer_Queen | high | `test_archer_queen_hp_1000_cost_5` ✓ |
| Skeleton King 2298 HP, 4 elixir | W:Skeleton_King | high | `test_skeleton_king_hp_2298_cost_4` ✓ |
| Mighty Miner 2250 HP, 4 elixir | W:Mighty_Miner | high | `test_mighty_miner_hp_2250_cost_4` ✓ |
| Monk 2214 HP, 5 elixir | W:Monk | high | `test_monk_hp_2214_cost_5` ✓ |
| Boss Bandit 2624 HP, 6 elixir | W:Boss_Bandit | high | `test_boss_bandit_hp_2624_cost_6` ✓ |
| Little Prince 698 HP, 3 elixir | W:Little_Prince | high | `test_little_prince_hp_698_cost_3` ✓ |
| Goblinstein doctor 721 HP, 5 elixir; doctor and Monster both deploy | W:Goblinstein | high | `test_goblinstein_doctor_hp_721_cost_5` ✓, `test_goblinstein_deploys_the_doctor_and_the_monster` ✓ |
| Ability elixir: GK 1, AQ 1, SK 2, MM 1, Monk 1, BB 1, LP 3, Goblinstein 2, paid at activation | W:each page (infobox `AbilityCost`) | high | `ChampionAbilityGateTest.test_<champion>_ability_costs_<n>` (8) |
| Single use per deployment (GK, Monk, SK shown) | SC-AUG | high | `test_<champion>_ability_is_single_use` (3) |
| Refused without the elixir; the charge survives | W:Heroes (ability costs elixir to cast); CONTENT_PLAN §2.1 gate 9 | medium | `test_ability_refused_without_the_elixir` |
| GK dash chain: 335 per dash kills three 304-HP Archers at once | W:Golden_Knight (`dash_11` 335, 5.5-tile chain) | high | `GoldenKnightTest.test_dash_chain_kills_three_archers_at_once` |
| GK stops after 10 dashes, each exactly 335 | W:Golden_Knight ("Maximum Dashes 10") | high | `test_chain_stops_after_ten_dashes_of_335` |
| GK speed boost to Very Fast (120) with no enemy near | W:Golden_Knight | high | `test_speed_boost_with_no_enemy_near` (≥1.7× his normal path) |
| AQ invisible to enemy troops for 3.5 s | W:Archer_Queen | high | `ArcherQueenTest.test_enemy_knight_cannot_hit_her_while_cloaked` |
| SK summons 6 Skeletons with 0 souls | W:Skeleton_King | high | `SkeletonKingTest.test_six_skeletons_with_no_souls` |
| SK gains 1 soul per troop death: 4 deaths give 10 | W:Skeleton_King | high | `test_four_deaths_give_ten_skeletons` |
| SK skeletons arrive one at a time, every 0.25 s | W:Skeleton_King | high | `test_skeletons_arrive_one_at_a_time` |
| MM moves to the horizontally mirrored position | W:Mighty_Miner | high | `MightyMinerTest.test_moves_to_the_mirrored_lane` |
| MM bomb deals 332 where he stood (`escape_11`) | W:Mighty_Miner | high | `test_bomb_deals_332_where_he_stood` |
| Monk takes 65% less damage (Zap 192 → 67) | W:Monk | high | `MonkTest.test_zap_deals_35_percent_during_protection` |
| Monk's protection lasts 4 s (full Zap again after) | W:Monk | high | `test_protection_has_ended_after_four_seconds` |
| Monk sends spells to the nearest enemy crown tower | W:Monk | high | `test_fireball_is_deflected_to_the_casters_tower` |
| BB has 2 uses, 3 s cooldown, refused at +2 s and refused a 3rd time | W:Boss_Bandit, SC-AUG | high | `BossBanditTest.test_two_uses_three_seconds_apart` |
| BB teleports 6 tiles back | W:Boss_Bandit | high | `test_warps_back_about_six_tiles` (≥4 tiles) |
| LP's Guardienne arrives with 1600 HP and stays | W:Little_Prince (`guard_hp_11`) | high | `LittlePrinceTest.test_guardienne_arrives_and_stays` |
| Goblinstein link shocks enemies near the tether every 0.5 s for 3.5 s | W:Goblinstein (107 per hit); T 94 | medium (number) | `GoblinsteinTest.test_link_shocks_an_enemy_between_them` (≥5 hits of 93–108) |

## 2. Heroes (30 tests, 3 pass)

| Claim | Source | Conf. | Test |
|---|---|---|---|
| Ability elixir: Knight 2, Giant 2, Mini P.E.K.K.A 1, Musketeer 3, Ice Golem 2, Mega Minion 2, Magic Archer 2, Balloon 2, Bowler 2, Dark Prince 3, Valkyrie 3, Berserker 3, Ice Wizard 2 | W:Heroes list, W:<card>/Hero; T rows (CONTENT_PLAN §2.2) | high (Knight, Giant, MP, Musk, IG, MM, MA, Balloon, DP); medium (the rest, table only) | `HeroAbilityCostTest.test_<base>_ability_costs_<n>` (13) |
| A hero card plays as its hero form (Knight → `KnightHero`, 1766 HP) | W:Knight/Hero | high | `HeroGateTest.test_hero_knight_plays_as_its_hero_form` ✓ |
| Hero abilities are single use | SC-AUG | high | `test_hero_ability_is_single_use` ✓ |
| Refused without the elixir | W:Heroes | high | `test_hero_ability_refused_without_the_elixir` |
| Knight shield 512 | W:Knight/Hero (`Shild_11`) | high | `HeroEffectTest.test_knight_gains_a_512_shield` |
| Knight taunts enemies within 7.5 tiles onto him | W:Knight/Hero | high | `test_knight_taunt_pulls_an_enemy_onto_him` |
| Ice Golem snowstorm: 3 pulses of 69 | W:Ice_Golem/Hero (`bliz_11` 69, "3 pulses") | high | `test_ice_golem_snowstorm_hits_three_times`; first pulse `test_ice_golem_snowstorm_first_pulse_is_69` ✓ |
| Musketeer turret, 1536 HP | W:Musketeer/Hero (`tur_hp_11`) | high | `test_musketeer_spawns_a_1536_hp_turret` |
| Mini P.E.K.K.A gains ≥1 level with no pancakes | W:Mini_P.E.K.K.A./Hero | high | `test_mini_pekka_levels_up` (max HP ≥ +8%) |
| Mega Minion warps to the lowest-HP enemy | W:Mega_Minion/Hero | high | `test_mega_minion_warps_to_the_lowest_hp_enemy` |
| Mega Minion returns to its launch point | W:Mega_Minion/Hero (3.5 s or target death) | high | `test_mega_minion_returns_to_its_launch_point` |
| Giant throws the highest-HP enemy troop across the arena | W:Giant/Hero (throw range 9) | high | `test_giant_throws_an_enemy_across_the_arena` (≥5 tiles in x) |
| Balloon's Skeletrooper, 473 HP | W:Balloon/Hero (`skelhp_11`) | high | `test_balloon_drops_a_skeletrooper` |
| Dark Prince dismounts: rider and Rhino are two bodies | W:Dark_Prince/Hero | high | `test_dark_prince_dismounts_into_two_bodies` |
| Magic Archer decoy, 271 HP | W:Magic_Archer/Hero (`decoy_hp_11`) | high | `test_magic_archer_leaves_a_decoy` |
| Wizard flies during Fiery Flight | W:Wizard/Hero | high | `test_wizard_takes_flight` |
| Valkyrie whirlwind speed boost | T `ValkyrieHero` (+200%); wiki page silent | medium | `test_valkyrie_whirlwind_speeds_her_up` (≥1.8×) |

## 3. Tower troops (22 tests, 3 pass)

All numbers come from the wiki stat tables (the CONTENT_PLAN §3.1 tables agree), at the
tower troop's own level.

| Claim | Source | Conf. | Test |
|---|---|---|---|
| Default Tower Princess: 3052 HP / 109 at 11, 4858 / 173 at 16 | W:Tower_Princess | high | `TowerTroopStatsTest.test_default_princess_level_11_…` ✓, `…_level_16_…` ✓ |
| Tower Princess hits every 0.8 s | W:Tower_Princess | high | `test_default_princess_hits_every_0_8_s` ✓ |
| Selected Princess 11/14/15/16: 3052/109, 4032/144, 4424/158, 4858/173 | W:Tower_Princess | high | `test_king_princesstowers_level_{11,14,15,16}` |
| Cannoneer 11/14/15/16: 2616/320, 3456/423, 3792/465, 4164/511 (scales like a card, not a tower) | W:Cannoneer | high | `test_king_cannontowers_level_{11,14,15,16}` |
| Dagger Duchess 11/14/15: 2768/107, 3657/142, 4013/156 | W:Dagger_Duchess | high | `test_king_knifetowers_level_{11,14,15}` |
| Royal Chef 11/14/15: 2703/109, 3571/144, 3918/158 | W:Royal_Chef | high | `test_king_cheftowers_level_{11,14,15}` |
| Tower level is separate from the king level | W:Tower_Princess; CONTENT_PLAN §3.1 | high | `TowerTroopBehaviourTest.test_tower_level_is_independent_of_the_king` |
| Cannoneer fires every 2.2 s | W:Cannoneer | high | `test_cannoneer_fires_every_2_2_s` |
| Duchess throws 8 daggers (7 gaps at 0.5 s, the last charge's at the 70% entry, about 0.75 s), then reloads one per 0.9 s (corrected 2026-12-01: 0.5 s is the row HitSpeed; shipped AttackSequenceList + crforge TRACED BurstAttack) | W:Dagger_Duchess ("Count 8", "0.9 sec"); dagger_duchess.toml | high | `test_dagger_duchess_throws_eight_fast_daggers_then_slows` |
| Chef: first pancake ~7 s delay + 23 s (idle towers); +1 level (Knight 1766 → 1938) | W:Royal_Chef ("23-38 sec", "7 sec", "+1") | high | `test_royal_chef_first_pancake_after_30_s_with_idle_towers` |
| Chef feeds the higher-HP troop first | W:Royal_Chef ("prioritizes higher-hitpoint troops") | high | `test_royal_chef_feeds_the_highest_hp_troop` |

## 4. Evolutions (29 tests, 1 passes)

Cycle counts come from the wiki "Cycles" column, which agrees with the table for every card
used: Witch 1, MK 1, EB 1, Barbarians 1, and 2 for the rest.

| Claim | Source | Conf. | Test |
|---|---|---|---|
| Knight (2 cycles) evolves on plays 3 and 6 | W:Card_Evolution, W:Knight/Evolution | high | `EvolutionCycleTest.test_knight_evolves_every_third_play` ✓ match (test deck had 8 Knights; fixed 2026-12-02) |
| Mega Knight (1 cycle) evolves on plays 2 and 4 | W:Mega_Knight/Evolution | high | `test_mega_knight_evolves_every_second_play` ✓ match (fixed in eced3a0) |
| The evolved play costs the base cost (Knight 3) | W:Knight/Evolution | high | `test_evolved_knight_costs_three` ✓ match (fixed in eced3a0) |
| A card outside the evo slot never evolves | W:Card_Evolution | high | `test_a_card_outside_the_evolution_slot_never_evolves` ✓ |
| The evolved body keeps its card identity | CONTENT_PLAN §1.1 step 5 (vision contract) | medium | `test_evolved_body_keeps_the_base_card` ✓ match (fixed in eced3a0) |
| Witch heals when her skeletons die | W:Witch/Evolution (76, max +24%); T 153, overheal to 173% | medium (number) | `EvolutionEffectTest.test_witch_heals_on_skeleton_death` (>+60) ✓ match (child_spawned row match, 2026-12-02) |
| Witch overheals above 839 | W, T (cap disputed) | medium | `test_witch_can_overheal_above_her_maximum` (≤173%) ✓ match (2026-12-02) |
| Mega Knight's 2nd hit launches the target ~4 tiles | W:Mega_Knight/Evolution | high | `test_mega_knight_uppercut_launches_the_target` (≥3000 in 0.9 s) ✓ match (fixed in eced3a0) |
| Firecracker sparks tick every 0.25 s | W:Firecracker/Evolution (48; T 51) | high | `test_firecracker_sparks_keep_burning` (≥4 ticks of 40–58) ✓ match (fixed in eced3a0) |
| Battle Ram survives hitting a building | W:Battle_Ram/Evolution | high | `test_battle_ram_survives_hitting_a_building` ✓ match (fixed in eced3a0) |
| Skeleton Barrel has 665 HP | W:Skeleton_Barrel/Evolution | high | `test_skeleton_barrel_has_665_hp` ✓ match (fixed in eced3a0) |
| Skeleton Barrel drops a barrel at 75% HP | W:Skeleton_Barrel/Evolution | high | `test_skeleton_barrel_drops_skeletons_at_three_quarters` ✓ match (fixed in eced3a0) |
| Cannon deploy barrage hits troops ahead | W:Cannon/Evolution (304, 9 balls); T 261 | medium (number) | `test_cannon_barrage_hits_troops_in_front` (a 250–310 hit) ✓ match (fixed in eced3a0) |
| Lumberjack leaves a ghost on death | W:Lumberjack/Evolution | high | `test_lumberjack_leaves_a_ghost` ✓ match (ghost after the bottle's 500 ms fall) |
| Elite Barbarians throw a 220 spear at 3–4.5 tiles | W:Elite_Barbarians/Evolution | high | `test_elite_barbarians_throw_a_spear_from_range` ✓ match (test geometry fixed 2026-12-02) |
| Goblin Barrel decoy lands mirrored, with 3 decoys of 81 HP | W:Goblin_Barrel/Evolution | high | `test_goblin_barrel_decoy_lands_in_the_other_lane` ✓ match (fixed in eced3a0) |
| Tesla pulse hits on deploy | W:Tesla/Evolution (174); T 148 | medium (number) | `test_tesla_pulse_hits_and_stuns_on_deploy` (a 140–180 hit) ✓ match (fixed in eced3a0) |
| Baby Dragon wind slows enemies 30% | W:Baby_Dragon/Evolution | high | `test_baby_dragon_wind_slows_enemies` (≤0.8× walk) ✓ match (fixed in eced3a0) |
| Zap hits twice, 192 each | W:Zap/Evolution | high | `test_zap_hits_twice` ✓ match (fixed in eced3a0) |
| Skeleton Army: 15 Skeletons plus General Gerry | W:Skeleton_Army/Evolution | high | `test_skeleton_army_brings_a_general` ✓ match (fixed in eced3a0) |
| Royal Hogs deploy flying | W:Royal_Hogs/Evolution | high | `test_royal_hogs_deploy_flying` ✓ match (fixed in eced3a0) |
| Royal Ghost attacks summon souldiers | W:Royal_Ghost/Evolution | high | `test_royal_ghost_attack_summons_souldiers` ✓ match (fixed in eced3a0) |
| Each Mortar shot spawns a Goblin (202 HP) | W:Mortar/Evolution | high | `test_mortar_shell_spawns_a_goblin` ✓ match (fixed in eced3a0) |
| Musketeer snipes beyond range for 390 | W:Musketeer/Evolution (`snipe_dmg_11`) | high | `test_musketeer_snipes_beyond_her_range` |
| Valkyrie tornado reaches 5.5 tiles (84 kills a Skeleton) | W:Valkyrie/Evolution | high | `test_valkyrie_tornado_reaches_four_tiles` ✓ match (fixed in eced3a0) |
| Skeletons multiply up to 8 | W:Skeletons/Evolution | high | `test_skeletons_multiply_up_to_eight` ✓ match (fixed in eced3a0) |
| Knight takes 60% less when not attacking (Zap 192 → 77) | W:Knight/Evolution | high | `test_knight_takes_60_percent_less_when_not_attacking` ✓ match (fixed in eced3a0) |
| Bats have 122 HP | W:Bats/Evolution | high | `test_bats_have_122_hp` ✓ match (fixed in eced3a0) |
| Barbarians have no bonus HP since Aug 2026 (716; was +10%) | S-Aug26 (docs/REAL_EVOLUTIONS.md) | high | `test_barbarians_have_the_base_hp` ✓ match |

**Not covered:** Evo Furnace. It is blocked on the Furnace rework (CONTENT_PLAN §1.4).

## 5. Attached riders (7 tests, 1 passes)

| Claim | Source | Conf. | Test |
|---|---|---|---|
| Goblin Giant carries 2 Spear Goblins (3 bodies) | W:Goblin_Giant | high | `AttachedRiderTest.test_goblin_giant_carries_two_spear_goblins` |
| The riders shoot troops for 81 | W:Goblin_Giant (`spear_dmg_11`) | high | `test_goblin_giant_riders_shoot_troops` |
| On death the riders drop as 2 Spear Goblins of 133 HP | W:Goblin_Giant | high | `test_goblin_giant_death_releases_two_spear_goblins` |
| Ram Rider has a rider body | W:Ram_Rider | high | `test_ram_rider_has_a_rider` |
| The bola deals 104 to troops | W:Ram_Rider (`rider_dmg_11`) | high | `test_ram_rider_bola_hits_a_troop` |
| The bola snares −70% speed | W:Ram_Rider | high | `test_ram_rider_bola_snares_a_walking_troop` (≤0.5× walk) ✓ match (0.29×; the control was the Ram Rider itself, fixed 2026-12-02) |
| Ram 1766 HP | W:Ram_Rider | high | `test_ram_rider_hp_1766` ✓ |

## 6. Special cards (27 tests, 8 pass)

| Claim | Source | Conf. | Test |
|---|---|---|---|
| Hunter 885 HP, 4 elixir | W:Hunter | high | `HunterTest.test_hunter_hp_885_cost_4` ✓ |
| Hunter volley: 10 pellets of 84; point blank lands 8–10 | W:Hunter | high | `test_point_blank_volley_lands_most_bullets` ✓ match (fixed in dd97d11) |
| Hunter fires every 2.2 s | W:Hunter | high | `test_hunter_volley_repeats_every_2_2_s` ✓ |
| Fisherman 870 HP, 194 damage | W:Fisherman | high | `FishermanTest.test_fisherman_hp_870_damage_194` ✓ |
| Fisherman hooks ground troops at 3.5–7 tiles and pulls them to him | W:Fisherman | high | `test_hook_drags_a_ranged_troop_to_him` ✓ match (fixed in dd97d11) |
| Phoenix 1052 HP, 217 damage | W:Phoenix | high | `PhoenixTest.test_phoenix_hp_1052_damage_217` ✓ |
| Death explosion 163 | W:Phoenix (`death_11`) | high | `test_death_fireball_deals_163` ✓ match (fixed in dd97d11) |
| Leaves an egg | W:Phoenix | high | `test_death_leaves_an_egg` ✓ match (fixed in dd97d11) |
| The egg hatches after 3.8 s into a full 1052-HP Phoenix | W:Phoenix | high | `test_egg_hatches_into_a_full_phoenix` ✓ match (fixed in dd97d11) |
| Void costs 5 | W:Void | high | `VoidTest.test_void_costs_5` |
| Void, lone target: 3 strikes of 696 | W:Void | high | `test_lone_target_takes_three_strikes_of_696` |
| Void, 3 targets: 307 each per strike | W:Void; 2026-10-19 notes (CONTENT_PLAN §5.4) | high | `test_three_targets_take_307_each` |
| Void, lone crown tower: 97 per strike | W:Void | high | `test_lone_crown_tower_takes_97_per_strike` |
| Vines costs 3 | W:Vines | high | `VinesTest.test_vines_costs_3` |
| Vines holds its target (no movement) | W:Vines | high | `test_vines_hold_a_walking_golem` |
| Vines damage: 2 hits of 153 | W:Vines (`dmg_11`, `dmg_hits` 2) | high | `test_vines_damage` |
| Goblin Curse costs 2 | W:Goblin_Curse | high | `GoblinCurseTest.test_goblin_curse_costs_2` ✓ |
| Curse deals 35/s for 6 s (~210) | W:Goblin_Curse | high | `test_curse_deals_about_210_over_six_seconds` |
| A troop dying inside returns as a caster-side Goblin (202 HP) | W:Goblin_Curse | high | `test_cursed_skeleton_returns_as_a_friendly_goblin` |
| Crown tower takes 10/s (~60) | W:Goblin_Curse | high | `test_curse_on_a_crown_tower_deals_about_60` |
| Spirit Empress at ≥6 elixir: flying form for 6, 1121 HP | W:Spirit_Empress (level table) | high | `SpiritEmpressTest.test_with_seven_elixir_she_flies_for_six` |
| Below 6: ground form for 3 | W:Spirit_Empress | high | `test_with_four_elixir_she_walks_for_three` |
| Refused at 2 elixir | W:Spirit_Empress | high | `test_with_two_elixir_she_is_refused` ✓ |
| Ronin costs 5 | W:Ronin | high | `RoninTest.test_ronin_costs_5` |
| Ronin 1779 HP, 371 damage | W:Ronin | high | `test_ronin_hp_1779_damage_371` ✓ |
| Parry returns 200% of a melee hit (Knight 202 → 404) | W:Ronin | high | `test_parry_blocks_a_knight_and_returns_double` |
| The parry never touches ranged hits | W:Ronin ("Target Melee") | high | `test_parry_never_blocks_a_ranged_shot` ✓ |

## 7. Conflicts found and deliberately not pinned

Where the wiki and the 16.635.8 table disagree, a test either uses a range covering both
(noted above) or is left out. The engine currently follows the table in every case below.

| Item | Wiki | Table / engine | Note |
|---|---|---|---|
| Golden Knight swing damage | 161 | 168 | |
| Goblin Giant HP | 3022 | 3110 | |
| Goblinstein Monster HP | 2393 | 2240 | |
| Goblinstein link per hit | 107 | 94 | Test accepts 93–108 |
| Evo Witch heal / overheal | 76 / +24% | 153 / 173% | Range test |
| Evo Cannon barrage (troop / crown) | 304 / 89 | 261 / 53 | Range test |
| Evo Tesla pulse | 174 | 148 | Range test |
| Hero Mega Minion warp hit | 399 | 422 | Not pinned |
| Hero Wizard ability cost | 2 (W:Wizard/Hero) | 1 (W:Heroes list; T) | Not pinned |
| Vines hold duration; crown damage | 2.5 s; 39 | 2.0 s; 35 | Not pinned |
| Fisherman 35% slow for 1.5 s | wiki intro | not in the table (CONTENT_PLAN §5.2) | Not pinned |
| Phoenix egg HP | 240 | 317 | Not pinned |
| Musketeer shot | 217 | 218 (engine rounding) | Ronin test accepts both |
| Ability cooldowns (GK 12 s, AQ 17 s, MM 13 s, …) | wiki | single use (SC-AUG) | Wiki stale |
