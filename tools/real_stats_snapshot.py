"""Build the checked-in real-game card stats snapshot.

Writes src/crsim/data/real_game/real_game_stats.json from three public sources:

* the Clash Royale Fandom wiki, read through its public MediaWiki API
  (https://clashroyale.fandom.com/api.php): every card page (Card Infobox,
  attribute table, the level-11 ``#vardefine`` values), the ``Cards`` page's
  tournament-standard (level 11) comparison tables and ``Version History``'s
  balance changes;
* RoyaleAPI's cr-api-data repository (https://github.com/RoyaleAPI/cr-api-data),
  the newest machine-readable dump of the client's csv_logic tables. Its last
  data commit is 2023-10-18, so its raw columns are the real client as of then;
* a short, hand-transcribed list of balance changes from Version History that
  post-date the card pages (``VERSION_HISTORY_OVERRIDES`` below), each with its
  date.

RoyaleAPI's card pages, statsroyale and the wiki's HTML pages answer automated
clients with a Cloudflare challenge (HTTP 403), so they are not used.

Every value in the output carries the URL it came from, the page revision
timestamp where there is one, and the retrieval date. Run it with
``--cache DIR`` to reuse already-downloaded raw files; without it the script
downloads them (about 10 requests).

    python tools/real_stats_snapshot.py [--cache DIR] [--retrieved YYYY-MM-DD]
"""

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "src", "crsim", "data", "real_game", "real_game_stats.json")
WIKI_API = "https://clashroyale.fandom.com/api.php?"
WIKI_PAGE = "https://clashroyale.fandom.com/wiki/"
CRAPI = "https://raw.githubusercontent.com/RoyaleAPI/cr-api-data/master/docs/json/"
CRAPI_COMMIT = "d5461b0a (2023-10-18)"
UA = {"User-Agent": "crsim-research/1.0"}
CATEGORIES = ("Troop_Cards", "Building_Cards", "Spell_Cards", "Tower_Troop_Cards")
CRAPI_FILES = ("cards", "cards_stats_characters", "cards_stats_building",
               "cards_stats_spell", "cards_stats_projectile", "cards_stats_troop",
               "rarities")

# Balance changes in Version History that the card pages and the Cards table had
# not absorbed when they were read (each was checked against both pages' own
# values on the retrieval date). Absolute values only, at tournament level 11.
# (card, field, value, date of the change, quoted change line)
VERSION_HISTORY_OVERRIDES = [
    ("Lava Hound", "damage_11", 71, "2026-10-05", "Damage increased to 71 (from 53)"),
    ("Lava Hound", "hit_speed_ms", 1500, "2026-10-05",
     "Hit Speed decreased to 1 hit every 1.5sec (from 1.3)"),
    ("Royal Ghost", "hp_11", 1152, "2026-10-05", "Hit Points decreased to 1152 (from 1210)"),
    ("Royal Ghost", "damage_11", 263, "2026-10-05", "Damage increased to 263 (from 261)"),
    ("Barbarian Barrel", "damage_11", 215, "2026-10-05", "Damage decreased to 215 (from 232)"),
    ("Ram Rider", "damage_11", 271, "2026-10-05", "Damage increased to 271 (from 250)"),
    ("X-Bow", "damage_11", 61, "2026-10-05", "Damage increased to 61 (from 58)"),
    ("Wall Breakers", "damage_11", 302, "2026-10-05", "Damage increased to 302 (from 281)"),
    ("Golden Knight", "damage_11", 168, "2026-10-05", "Damage increased to 168 (from 161)"),
    ("Three Musketeers", "hp_11", 906, "2026-10-05", "Hit Points increased to 906 (from 883)"),
    ("Minion Giant", "hit_speed_ms", 1700, "2026-10-05",
     "Hit Speed decreased to 1 hit every 1.7sec (from 1.5)"),
    ("Elixir Collector", "lifetime_ms", 110000, "2026-10-05",
     "Lifetime increased to 110sec (from 93)"),
    ("Goblin Barrel", "first_hit_ms", 300, "2026-10-05",
     "First Hit Time increased to 0.3sec (from 0.4)"),
    ("Battle Ram", "sight_range", 6500, "2026-09-08", "Sight Range increased to 6.5 tiles (from 5.5)"),
    ("Golem", "sight_range", 7500, "2026-09-08", "Sight range increased to 7.5 tiles (from 7)"),
    ("Zappies", "hit_speed_ms", 2300, "2026-09-08", "Hit speed increased to 2.3sec (from 2.2)"),
    ("Wizard", "first_hit_ms", 500, "2026-09-08", "First hit speed increased to 0.5sec (from 0.4)"),
    ("Freeze", "duration_ms", 3500, "2026-09-08", "Duration decreased to 3.5sec (from 4)"),
    ("Skeletons", "summon_radius", 530, "2026-10-05",
     "Spawn Radius decreased to 0.53 tiles (from 0.74)"),
]

# Units of the attribute-table columns the checker reads.
TIME_FIELDS = {"Hit Speed": "hit_speed_ms", "First Hit Speed": "first_hit_ms",
               "Deploy Time": "deploy_time_ms", "Lifetime": "lifetime_ms",
               "Spawn Speed": "spawn_interval_ms", "Duration": "duration_ms",
               "Attack Period": "hit_speed_ms", "First Attack Period": "first_hit_ms"}
STAT_SECTIONS = ("Troops", "Defensive Buildings", "Passive Buildings", "Damaging Spells",
                 "Tower Troops")
TILE_FIELDS = {"Range": "range", "Splash Radius": "area_radius", "Radius": "radius",
               "Projectile Range": "projectile_range"}


def fetch(url, cache, name):
    path = os.path.join(cache, name) if cache else None
    if path and os.path.exists(path):
        with open(path, "rb") as stream:
            return stream.read()
    request = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read()
    if path:
        with open(path, "wb") as stream:
            stream.write(data)
    return data


def wiki_query(params):
    return WIKI_API + urllib.parse.urlencode(params)


def strip_markup(text):
    text = re.sub(r"\{\{Rarity\|([^}|]+)[^}]*\}\}", r"\1", text)
    text = re.sub(r"\{\{Icon[^}]*\}\}", "", text)
    text = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("'''", "").replace("''", "")
    return " ".join(text.split()).strip()


def seconds_ms(text):
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:sec|s\b)", text)
    if not match:
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", text)
    return int(round(float(match.group(1)) * 1000)) if match else None


def tiles_units(text):
    match = re.search(r"\((\d+(?:\.\d+)?)\)", text) if "Melee" in text else None
    span = re.match(r"\s*\d+(?:\.\d+)?\s*-\s*(\d+(?:\.\d+)?)", text)
    if span:
        # "3.5-11.5" is minimum-maximum range; the engine's `range` is the maximum.
        return int(round(float(span.group(1)) * 1000))
    if not match:
        match = re.match(r"\s*(\d+(?:\.\d+)?)", text)
    return int(round(float(match.group(1)) * 1000)) if match else None


def table_rows(body):
    """Data rows of a wikitable body: lists of cell texts."""
    rows = []
    for chunk in re.split(r"\n\|-[^\n]*", "\n" + body):
        cells = []
        for line in chunk.split("\n"):
            line = line.strip()
            if not line.startswith("|") or line.startswith("|}") or line.startswith("|-"):
                continue
            cells.extend(cell.strip() for cell in line[1:].split("||"))
        if cells:
            rows.append(cells)
    return rows


def attribute_tables(wikitext):
    """Each unit-attributes table as (table id, title, {header: cell text})."""
    tables = []
    pattern = re.compile(
        r"(?:\{\{StatisticsSubheader\|([^}]*)\}\}\s*)?\{\|[^\n]*id=\"(unit-attributes-table[^\"]*)\"[^\n]*\n(.*?)\n\|\}",
        re.S)
    for match in pattern.finditer(wikitext):
        title, table_id, body = match.group(1), match.group(2), match.group(3)
        headers = []
        for line in body.split("\n"):
            if line.strip().startswith("!"):
                cell = line.strip()[1:]
                cell = cell.split("|", 1)[1] if "scope" in cell and "|" in cell else cell
                headers.append(strip_markup(cell.split("<br")[0]))
            elif headers and line.strip() and not line.strip().startswith(("|", "!")) and "Icon" in line:
                continue
        rows = table_rows(body.split("|-", 1)[1] if "|-" in body else "")
        if not rows:
            continue
        values = dict(zip(headers, rows[0]))
        tables.append((table_id, title, values))
    return tables


def parse_attributes(values):
    parsed = {}
    for header, cell in values.items():
        text = strip_markup(cell)
        if header in TIME_FIELDS:
            number = seconds_ms(text)
            if number is not None:
                parsed[TIME_FIELDS[header]] = number
        elif header in TILE_FIELDS:
            number = tiles_units(text)
            if number is not None:
                parsed[TILE_FIELDS[header]] = number
        elif header == "Speed":
            match = re.search(r"\((\d+)\)", text)
            if match:
                parsed["speed"] = int(match.group(1))
            parsed["speed_category"] = text.split("(")[0].strip()
        elif header == "Cost":
            if re.fullmatch(r"\d+", text):
                parsed["cost"] = int(text)
        elif header == "Count":
            match = re.search(r"x\s*(\d+)", text)
            if match:
                parsed["count"] = int(match.group(1))
        elif header == "Target":
            parsed["targets"] = "Buildings" if text == "Building" else text
        elif header == "Transport":
            parsed["transport"] = text
        elif header == "Rarity":
            parsed["rarity"] = text
        elif header == "Projectile Speed":
            if re.fullmatch(r"\d+", text):
                parsed["projectile_speed"] = int(text)
    return parsed


def vardefines(wikitext):
    out = {}
    for name, value in re.findall(r"\{\{#vardefine:\s*([^|}]+?)\s*\|\s*([^}]*?)\s*\}\}", wikitext):
        try:
            out[name] = float(value) if "." in value else int(value)
        except ValueError:
            pass
    return out


def infobox(wikitext):
    match = re.search(r"\{\{Card Infobox([^}]*)\}\}", wikitext)
    out = {}
    if match:
        for key, value in re.findall(r"\|\s*(\w+)\s*=\s*([^|]*)", match.group(1)):
            out[key] = value.strip()
    return out


def number(text):
    text = strip_markup(text).replace(",", "")
    match = re.match(r"\s*(\d+(?:\.\d+)?)", text)
    if not match:
        return None
    value = float(match.group(1))
    return int(value) if value.is_integer() else value


def cards_page_tables(wikitext):
    """The Cards page's level-11 comparison tables: {section: {card: {header: cell}}}."""
    out = {}
    pattern = re.compile(r"\{\{StatisticsSubheader\|([^}]*)\}\}.*?\{\|(.*?)\n\|\}", re.S)
    for match in pattern.finditer(wikitext):
        section, body = match.group(1), match.group(2)
        headers = [strip_markup(h.split("|", 1)[1].split("<br")[0]) if "|" in h else strip_markup(h)
                   for h in re.findall(r"^!([^\n]*)", body, re.M)]
        rows = {}
        for cells in table_rows(body.split("\n|-", 1)[1] if "\n|-" in body else body):
            if not cells or "(All Troops)" in cells[0] or "{{#expr" in "".join(cells[1:3]):
                continue
            link = re.match(r"\[\[([^|\]]+)(?:\|([^\]]*))?\]\]", cells[0])
            if not link:
                continue
            target, alias = link.group(1), link.group(2)
            # "[[Lava Hound|Lava Pup]]" is the card's secondary unit, not the card.
            key = target if not alias or alias == target else "%s|%s" % (target, alias)
            rows[key] = dict(zip(headers, cells))
        if section not in out:
            out[section] = rows
    return out


def entry(value, url, retrieved, revision=None, note=None):
    item = {"value": value, "url": url, "retrieved": retrieved}
    if revision:
        item["revision"] = revision
    if note:
        item["note"] = note
    return item


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cache", help="directory for raw downloads (reused when present)")
    parser.add_argument("--retrieved", default="2026-11-30")
    args = parser.parse_args()
    if args.cache:
        os.makedirs(args.cache, exist_ok=True)
    retrieved = args.retrieved

    titles = []
    for category in CATEGORIES:
        raw = fetch(wiki_query({"action": "query", "list": "categorymembers",
                                "cmtitle": "Category:" + category, "cmlimit": "500",
                                "format": "json"}), args.cache, "cat_%s.json" % category)
        for member in json.loads(raw)["query"]["categorymembers"]:
            title = member["title"]
            if not title.startswith("Category:") and "/" not in title:
                titles.append(title)
    pages = {}
    wanted = titles + ["Cards", "Version History"]
    for start in range(0, len(wanted), 40):
        chunk = wanted[start:start + 40]
        raw = fetch(wiki_query({"action": "query", "prop": "revisions",
                                "rvprop": "content|timestamp", "rvslots": "main",
                                "titles": "|".join(chunk), "format": "json",
                                "redirects": "1"}), args.cache, "pages_%03d.json" % start)
        for page in json.loads(raw)["query"]["pages"].values():
            if "revisions" in page:
                revision = page["revisions"][0]
                pages[page["title"]] = (revision["timestamp"], revision["slots"]["main"]["*"])

    crapi = {}
    for name in CRAPI_FILES:
        crapi[name] = json.loads(fetch(CRAPI + name + ".json", args.cache, "crapi_%s.json" % name))

    cards = {}
    for title in titles:
        if title not in pages:
            continue
        revision, text = pages[title]
        url = WIKI_PAGE + urllib.parse.quote(title.replace(" ", "_"))
        card = {"wiki_page": {}, "wiki_vars_11": {}, "wiki_attributes_raw": {}}
        box = infobox(text)
        if box.get("Cost", "").isdigit():
            card["wiki_page"]["cost"] = entry(int(box["Cost"]), url, retrieved, revision)
        if box.get("Rarity"):
            card["wiki_page"]["rarity"] = entry(box["Rarity"], url, retrieved, revision)
        if box.get("Type"):
            card["wiki_page"]["type"] = entry(box["Type"], url, retrieved, revision)
        for table_id, table_title, values in attribute_tables(text):
            key = "primary" if table_id == "unit-attributes-table" else (
                table_title or table_id).strip()
            if key in card["wiki_attributes_raw"]:
                key = "%s#%d" % (key, len(card["wiki_attributes_raw"]))
            card["wiki_attributes_raw"][key] = {h: strip_markup(v) for h, v in values.items()}
            if key == "primary":
                for field, value in parse_attributes(values).items():
                    card["wiki_page"].setdefault(field, entry(value, url, retrieved, revision))
            else:
                card.setdefault("wiki_secondary", {})[key] = {
                    field: entry(value, url, retrieved, revision)
                    for field, value in parse_attributes(values).items()}
        for name, value in vardefines(text).items():
            card["wiki_vars_11"][name] = entry(value, url, retrieved, revision)
        cards[title] = card

    cards_revision, cards_text = pages["Cards"]
    cards_url = WIKI_PAGE + "Cards"
    for section, rows in cards_page_tables(cards_text).items():
        if section not in STAT_SECTIONS:
            # Spawners, Evolutions, Heroes, Champions: other headers, kept raw.
            for title, row in rows.items():
                if title in cards:
                    cards[title].setdefault("wiki_cards_other", {})[section] = {
                        h: strip_markup(c) for h, c in row.items()}
            continue
        for title, row in rows.items():
            sub = None
            if "|" in title:
                title, sub = title.split("|", 1)
            card = cards.setdefault(title, {"wiki_page": {}, "wiki_vars_11": {},
                                            "wiki_attributes_raw": {}})
            if sub:
                table = card.setdefault("wiki_cards_table_units", {}).setdefault(sub, {})
            else:
                table = card.setdefault("wiki_cards_table", {})
            table["section"] = section
            for header, cell in row.items():
                value = number(cell)
                field = {"Cost": "cost", "Hitpoints (Base+Shield)": "hp_11", "Hitpoints": "hp_11",
                         "Health": "hp_11", "Damage": "damage_11",
                         "Attack Period (seconds)": "hit_speed_s", "Range": "range_tiles",
                         "Count": "count", "Crown Tower Damage": "crown_damage_11",
                         "Radius": "radius_tiles", "Lifetime": "lifetime_s"}.get(header)
                if field and value is not None:
                    table[field] = entry(value, cards_url, retrieved, cards_revision,
                                         "tournament standard level 11")
                elif header not in ("Card", "Damage Per Second", "Damage per Second"):
                    table.setdefault("raw", {})[header] = strip_markup(cell)

    vh_url = WIKI_PAGE + "Version_History"
    for title, field, value, date, line in VERSION_HISTORY_OVERRIDES:
        card = cards.setdefault(title, {"wiki_page": {}, "wiki_vars_11": {},
                                        "wiki_attributes_raw": {}})
        card.setdefault("version_history", {})[field] = entry(
            value, vh_url, retrieved, pages["Version History"][0],
            "balance change %s: %s" % (date, line))

    crapi_rows = {}
    for name in ("cards_stats_characters", "cards_stats_building", "cards_stats_projectile",
                 "cards_stats_spell", "cards_stats_troop"):
        for row in crapi[name]:
            if row.get("name"):
                crapi_rows.setdefault(name, {})[row["name"]] = {
                    k: v for k, v in row.items()
                    if v not in (None, "", False, 0) and not k.startswith(("prestige", "shader",
                                                                          "tid", "icon", "highres"))
                    and k not in ("description", "description_en", "name_en", "scale",
                                  "health_bar", "health_bar_offset_y", "file_name")}

    snapshot = {
        "meta": {
            "retrieved": retrieved,
            "game_state": {
                "season": 89,
                "season_name": "King vs King (November 2026)",
                "season_source": vh_url,
                "latest_balance_change": "2026-10-05",
                "card_level_cap": 16,
                "card_level_cap_since": "2025-11-24 (Level 16 Update)",
                "tournament_standard_level": 11,
                "level_convention": ("Card levels are unified across rarities: Common 1-16, Rare 3-16, "
                                     "Epic 6-16, Legendary 9-16, Champion 11-16. Stats at level L are the "
                                     "rarity's first-level base times the rarity multiplier for "
                                     "L - first level, over 100, truncated."),
            },
            "sources": {
                "wiki_page": "Fandom card page (Card Infobox + unit-attributes-table), via %s" % WIKI_API,
                "wiki_vars_11": "the card page's level-11 #vardefine values (hp_11, dmg_11, ...)",
                "wiki_cards_table": "Fandom 'Cards' page comparison tables at tournament level 11",
                "version_history": "Fandom 'Version History' balance changes newer than the pages",
                "crapi": "RoyaleAPI cr-api-data %s, %s" % (CRAPI_COMMIT, CRAPI),
            },
            "rarities_crapi": {row["name"]: row["power_level_multiplier"] for row in crapi["rarities"]},
            "unavailable": ("royaleapi.com, statsroyale.com and the wiki's HTML pages return a "
                            "Cloudflare challenge (HTTP 403) to automated clients"),
        },
        "cards": cards,
        "crapi_rows": crapi_rows,
        "crapi_cards": {row["name"]: {"elixir": row.get("elixir"), "rarity": row.get("rarity"),
                                      "type": row.get("type"), "sc_key": row.get("sc_key")}
                        for row in crapi["cards"]},
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as stream:
        json.dump(snapshot, stream, indent=1, sort_keys=True, ensure_ascii=False)
        stream.write("\n")
    print("wrote %s: %d cards" % (OUT, len(cards)))


if __name__ == "__main__":
    sys.exit(main())
