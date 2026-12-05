"""Region and city maps: known places, routes, and where the party is.

A map file (`{campaign}/stage/maps/<map-id>.json`) holds places and routes. A map made by `dnd-cli map gen`
also holds a `gen` block (see docs/design/atlas.md): its places are written when the party sees their gate.
The DM adds them with `dnd-cli map place`; a place it marks hidden stays off
the players' map until `map reveal`. A map with `"in": "<parent-map>"` is the
inside of the parent's place with the same id; a site is the inside of the
place with the site's id. Place ids are unique in the campaign and are also
scene location ids. See docs/design/dungeon-crawl.md.
"""

from __future__ import annotations

import random
from pathlib import Path

from stage import atlas, crawl
from core import difficulty
from core.ids import ID_RULE
from dnd_cli.world import DAY, WorldError, parse_duration, route_between, shortest
from stage.beat import SLUG_RE, title
from core.files import read_json, write_json

DIRS = {"n": (0, -1), "ne": (1, -1), "e": (1, 0), "se": (1, 1), "s": (0, 1), "sw": (-1, 1), "w": (-1, 0), "nw": (-1, -1)}
STEP = 2


class MapError(ValueError):
    """A bad map command. The message says how to fix it."""


def maps_dir(campaign_dir: Path) -> Path:
    return campaign_dir / "stage" / "maps"


def load(campaign_dir: Path, map_id: str) -> dict | None:
    return read_json(maps_dir(campaign_dir) / f"{map_id}.json") if SLUG_RE.match(map_id) else None


def save(campaign_dir: Path, map_id: str, m: dict) -> Path:
    return write_json(maps_dir(campaign_dir) / f"{map_id}.json", m)


def all_maps(campaign_dir: Path) -> dict[str, dict]:
    out = {}
    for path in sorted(maps_dir(campaign_dir).glob("*.json")):
        m = load(campaign_dir, path.stem)
        if m is not None:
            out[path.stem] = m
    return out


def find_place(found: dict[str, dict], place_id: str) -> str | None:
    """The map (of `all_maps()`) that holds this place, if any."""
    return next((mid for mid, m in found.items() if place_id in m["places"]), None)


def _check_id(value: str, what: str) -> str:
    if not SLUG_RE.match(value):
        raise MapError(f"{what} {value!r}: {ID_RULE}.")
    return value


def _free_spot(m: dict, start: list[int], d: tuple[int, int]) -> list[int]:
    taken = {tuple(p["at"]) for p in m["places"].values()}
    x, y = start[0] + d[0] * STEP, start[1] + d[1] * STEP
    while (x, y) in taken:
        x, y = x + d[0], y + d[1]
    return [x, y]


def place(campaign_dir: Path, map_id: str, place_id: str, tokens: list[str]) -> dict:
    """Add a place (and its route from `from=`). Creates the map on its first place."""
    _check_id(map_id, "map id")
    _check_id(place_id, "place id")
    opts: dict[str, str] = {}
    for token in tokens:
        key, eq, value = token.partition("=")
        if not eq or key not in ("name", "icon", "from", "dir", "travel", "in", "hidden"):
            raise MapError(f"{token!r}: use name=, icon=, from=, dir=, travel=, in=, hidden=yes.")
        opts[key] = value
    found = all_maps(campaign_dir)
    m = found.get(map_id) or {"name": title(map_id), "places": {}, "routes": []}
    if place_id in m["places"]:
        raise MapError(f"{place_id!r} is already on {map_id}. Use `map route` or `map reveal` to change what is known.")
    other = find_place(found, place_id)
    if other and other != map_id:
        raise MapError(f"{place_id!r} is already a place on the map {other!r}. A place id is on one map only.")
    if "in" in opts:
        parent = found.get(_check_id(opts["in"], "in="))
        if parent is None or map_id not in parent["places"]:
            raise MapError(f"in={opts['in']} is the id of the parent map that holds the place {map_id!r}. "
                           f"First run: map place {opts['in']} {map_id}. Then: map place {map_id} <place-id> in={opts['in']}.")
        m["in"] = opts["in"]
        m["name"] = parent["places"][map_id]["name"]
    if m["places"]:
        if "from" not in opts or opts.get("dir") not in DIRS:
            raise MapError(f"a new place on {map_id} needs from=<place> and dir=<{'|'.join(DIRS)}>.")
        if opts["from"] not in m["places"]:
            raise MapError(f"from={opts['from']}: no such place on {map_id}. Places: {', '.join(m['places'])}.")
        at = _free_spot(m, m["places"][opts["from"]]["at"], DIRS[opts["dir"]])
    else:
        at = [0, 0]
    pins = (m.get("gen") or {}).get("pins", {})
    dropped = [k for k in pins if [2 * int(v) for v in k.split(",")] == at]
    for k in dropped:
        del pins[k]
    site = crawl.load(campaign_dir, place_id)
    # A site's place shows its theme (crypt, cave, ...); otherwise guess from the id.
    icon = opts.get("icon") or crawl.guess_icon(site["spec"]["theme"] if site else place_id, lambda _: False)
    if icon not in crawl.data()["icons"]:
        raise MapError(f"icon={icon}: use one of {', '.join(crawl.data()['icons'])}.")
    known = opts.get("hidden", "no").lower() not in ("yes", "true", "1")
    m["places"][place_id] = {
        "name": opts.get("name", "").replace("_", " ").strip() or (site and site["spec"].get("name")) or title(place_id),
        "icon": icon,
        "at": at,
        "known": known,
        "visited": False,
    }
    if "from" in opts:
        m["routes"].append({"a": opts["from"], "b": place_id, "travel": opts.get("travel", "").replace("_", " ")})
    save(campaign_dir, map_id, m)
    if dropped:
        m["_note"] = f"Warning: the pin for node {dropped[0]} is dropped: this place now holds that spot."
    return m


def route(campaign_dir: Path, map_id: str, a: str, b: str, travel: str = "") -> dict:
    m = load(campaign_dir, map_id)
    if m is None:
        raise MapError(f"no map {map_id!r}.")
    for p in (a, b):
        if p not in m["places"]:
            raise MapError(f"no place {p!r} on {map_id}. Places: {', '.join(m['places'])}.")
    r = route_between(m, a, b)
    if r is None:
        m["routes"].append({"a": a, "b": b, "travel": travel.replace("_", " ")})
    elif travel:
        r["travel"] = travel.replace("_", " ")
    save(campaign_dir, map_id, m)
    return m


def reveal(campaign_dir: Path, map_id: str, place_id: str) -> dict:
    """Show a hidden place. A route shows when the players know both of its places."""
    m = load(campaign_dir, map_id)
    if m is None or place_id not in m["places"]:
        raise MapError(f"no place {place_id!r} on the map {map_id!r}.")
    m["places"][place_id]["known"] = True
    save(campaign_dir, map_id, m)
    return m


def visit(campaign_dir: Path, found: dict[str, dict], place_id: str) -> str | None:
    """Mark a place known and visited when the party is there. Returns its map."""
    map_id = find_place(found, place_id)
    if map_id is None:
        return None
    m = found[map_id]
    p = m["places"][place_id]
    if not (p["known"] and p["visited"]):
        p["known"] = p["visited"] = True
        save(campaign_dir, map_id, m)
    return map_id


def hint(campaign_dir: Path, place_id: str) -> str | None:
    """For a new place that is on no map: how to put it on one."""
    found = all_maps(campaign_dir)
    if find_place(found, place_id):
        return None
    known = ", ".join(found) or "none yet"
    return (f"Map: {place_id!r} is on no map. If the players can travel to it (not a room inside another place), "
            f"put it on one: uv run dnd-cli map place <map-id> {place_id} from=<place-id> dir=<n|ne|e|se|s|sw|w|nw> "
            f"(maps: {known}; see uv run dnd-cli map options).")


def chain(found: dict[str, dict], explore: str | None, place: dict | None) -> list[dict]:
    """The levels from the current one up: the site (if exploring), then the maps.

    `place` is the stage state's last `at` event; `@explore` of a site that is
    a place sets it too.
    """
    levels: list[dict] = [{"kind": "site", "id": explore}] if explore else []
    map_id = place.get("map") if place else None
    while map_id in found and all(lvl["id"] != map_id for lvl in levels):
        levels.append({"kind": "map", "id": map_id})
        map_id = found[map_id].get("in")
    return levels


def here(found: dict[str, dict], map_id: str, explore: str | None, place: dict | None) -> str | None:
    """The party's place on this map: the current place, or the place that holds it."""
    places = found.get(map_id, {}).get("places", {})
    ids = [place.get("place") if place else None] + [lvl["id"] for lvl in chain(found, explore, place)]
    return next((i for i in ids if i in places), None)


def view(m: dict, map_id: str, here_id: str | None) -> dict:
    """Only what the players know."""
    places = {pid: p for pid, p in m["places"].items() if p["known"]}
    return {
        "id": map_id,
        "name": m["name"],
        "up": m.get("in"),
        "here": here_id,
        "places": [{"id": pid, **{k: p[k] for k in ("name", "icon", "at", "visited")}} for pid, p in places.items()],
        "routes": [
            {k: r[k] for k in ("a", "b", "travel")}
            for r in m["routes"]
            if r["a"] in places and r["b"] in places
        ],
    }


def travel_prompt(m: dict, origin: str, dest: str) -> str:
    name = lambda pid: m["places"][pid]["name"]  # noqa: E731
    path = shortest(m, origin, dest)
    if path is None:
        way = "no known route; the party goes across country"
    else:
        legs = [(route_between(m, x, y) or {}).get("travel") for x, y in zip(path, path[1:])]
        times = ", ".join(t for t in legs if t)
        way = " → ".join(name(p) for p in path) + (f" ({times})" if times else "")
    arrive = f"start its site with `@explore {dest}`" if m["places"][dest].get("spec") else f"show the arrival with `@scene {dest}`"
    return (f"[map] The party travels from {name(origin)} to {name(dest)}: {way}. "
            f"Run the journey (encounter checks on the way), then {arrive}.")


# -- generated maps (see docs/design/atlas.md) -----------------------------


def spec_of(found: dict[str, dict], place_id: str) -> dict | None:
    """The spec that a generated place carries; its site is made from it on first entry."""
    map_id = find_place(found, place_id)
    return found[map_id]["places"][place_id].get("spec") if map_id else None


def _mix(text: str) -> dict[str, float]:
    try:
        return atlas.check_mix({k: float(v) for k, _, v in (part.partition(":") for part in text.split(",") if part)})
    except (ValueError, crawl.SiteError) as e:
        raise MapError(f"mix={text}: write mix=<theme>:<weight>,... for example mix=forest:4,shore:2. {e}") from e


def _pin(g: dict, m: dict, difficulty_name: str, value: str) -> tuple[str, dict | None]:
    """`<cx>,<cy>:key=value,...` as (node key, pin). An empty list of keys clears the pin."""
    where, _, rest = value.partition(":")
    try:
        cx, cy = (int(v) for v in where.split(","))
    except ValueError as e:
        raise MapError(f"pin={value}: write pin=<cx>,<cy>:name=...,theme=... for example pin=2,-1:theme=forge.") from e
    key = f"{cx},{cy}"
    if not atlas.in_bounds((cx, cy), g["radius"]):
        raise MapError(f"pin={value}: the node {key} is outside the radius {g['radius']}.")
    if any(p["at"] == [2 * cx, 2 * cy] for p in m["places"].values()):
        raise MapError(f"pin={value}: a place already holds that spot. A place wins over a pin.")
    pin = {}
    for part in filter(None, rest.split(",")):
        k, eq, v = part.partition("=")
        if not eq:
            raise MapError(f"pin={value}: {part!r} is not key=value.")
        pin[k] = v.replace("_", " ").strip() if k == "name" else v
    if pin:
        node = (cx, cy)
        theme = pin.get("theme") or atlas.theme_at(g["seed"], node, g["mix"] or atlas.default_mix())
        try:
            atlas.check_pin(theme, atlas.tier_of(node, g["tier_cap"], difficulty_name)[1], pin)
        except crawl.SiteError as e:
            raise MapError(str(e)) from e
    return key, pin or None


def gen(campaign_dir: Path, map_id: str, tokens: list[str]) -> dict:
    """Set up (or change) the generator of a map, and write its start place. Never rewrites a revealed node.

    Keys: size=XS..XL, radius=, tier_cap=, seed=, mix=<theme>:<weight>,..., cluster=<0 to 10>, travel=<duration>, pin=<cx>,<cy>:key=value,...
    """
    _check_id(map_id, "map id")
    m = load(campaign_dir, map_id) or {"name": title(map_id), "places": {}, "routes": []}
    g = m.get("gen") or {"seed": random.randrange(1, 10**6), "mix": {}, "pins": {}, "travel": atlas.data()["travel"], **atlas.limits(campaign_dir)}
    level, pins = difficulty.for_campaign(campaign_dir), []
    for token in sorted(tokens, key=lambda t: not t.startswith("size=")):  # size first: radius= and tier_cap= win over it
        key, eq, value = token.partition("=")
        if not eq or key not in ("size", "radius", "tier_cap", "seed", "mix", "cluster", "travel", "pin"):
            raise MapError(f"{token!r}: use size=, radius=, tier_cap=, seed=, mix=, cluster=, travel=, pin=.")
        if key == "size":
            if value.upper() not in atlas.data()["sizes"] or value.lower() == "none":
                raise MapError("size= is XS, S, M, L or XL.")
            g.update(atlas.data()["sizes"][value.upper()])
        elif key in ("radius", "tier_cap", "seed"):
            if not value.isdigit() or (key == "tier_cap" and not 1 <= int(value) <= 4):
                raise MapError(f"{key}= is a whole number" + (" from 1 to 4 (0 for radius means no bound)." if key == "tier_cap" else "."))
            g[key] = int(value)
        elif key == "mix":
            g["mix"] = _mix(value)
        elif key == "cluster":
            try:
                g["cluster"] = float(value)
            except ValueError:
                g["cluster"] = -1
            if not 0 <= g["cluster"] <= 10:
                raise MapError("cluster= is a number from 0 (off, the default) to 10: how strongly a region takes the theme of its neighbours.")
        elif key == "travel":
            try:
                minutes = parse_duration(value.replace("_", " "))
            except WorldError as e:
                raise MapError(f"travel={value}: {e}") from e
            if minutes >= DAY:
                raise MapError(f"travel={value}: a step between two regions takes less than one day.")
            g["travel"] = value.replace("_", " ")
        else:
            pins.append(value)
    m["gen"] = g
    for value in pins:
        key, pin = _pin(g, m, level, value)
        if pin:
            g["pins"][key] = pin
        else:
            g["pins"].pop(key, None)
    origin = next((pid for pid, p in m["places"].items() if p["at"] == [0, 0]), None)
    if origin is None:
        _reveal_node(m, map_id, (0, 0), None, level)
    elif "spec" not in m["places"][origin]:  # a story place has no gates: its four neighbours show now
        for dx, dy in atlas.DIRS.values():
            _reveal_node(m, map_id, (dx, dy), origin, level)
    save(campaign_dir, map_id, m)
    return m


def _reveal_node(m: dict, map_id: str, node: atlas.Node, via: str | None, level: str) -> str | None:
    """Write the place of a node, with its route from `via`. Returns its id; None when out of bounds or the spot holds a story place."""
    g = m["gen"]
    at = [2 * node[0], 2 * node[1]]
    held = next((pid for pid, p in m["places"].items() if p["at"] == at), None)
    if held is None and not atlas.in_bounds(node, g["radius"]):
        return None
    if held is None:
        around = [p["spec"] for p in m["places"].values()
                  if p.get("spec") and abs(p["at"][0] - at[0]) + abs(p["at"][1] - at[1]) == 2 and (p["at"][0] == at[0] or p["at"][1] == at[1])]
        try:
            spec = atlas.make_spec(g, node, level, around)
        except crawl.SiteError:  # a pin that the theme vetoes since (the mix changed): the node rolls without it
            spec = atlas.make_spec({**g, "pins": {}}, node, level, around)
        held = atlas.place_id(map_id, node)
        m["places"][held] = {"name": spec.get("name") or title(held), "icon": crawl.guess_icon(spec["theme"], lambda _: False),
                             "at": at, "known": True, "visited": False, "spec": spec}
        g["pins"].pop(f"{node[0]},{node[1]}", None)
    elif "spec" not in m["places"][held]:
        return None
    if via and via != held and route_between(m, via, held) is None:
        m["routes"].append({"a": via, "b": held, "travel": g["travel"]})
    return held


def reveal_gates(campaign_dir: Path, site_id: str, site: dict) -> str | None:
    """Write the places behind the gates that the party sees. Returns the map id when it changed."""
    found = all_maps(campaign_dir)
    map_id = find_place(found, site_id)
    a = site["spec"].get("atlas")
    if not a or not map_id or "gen" not in found[map_id]:
        return None
    m, level, changed = found[map_id], difficulty.for_campaign(campaign_dir), False
    for gate in site.get("gates", []):
        if site["seen"][gate["y"]][gate["x"]] == "1":
            dx, dy = atlas.DIRS[gate["dir"]]
            before = len(m["places"]) + len(m["routes"])
            _reveal_node(m, map_id, (a["node"][0] + dx, a["node"][1] + dy), site_id, level)
            changed = changed or len(m["places"]) + len(m["routes"]) != before
    if changed:
        save(campaign_dir, map_id, m)
    return map_id if changed else None


def seen_gates(found: dict[str, dict], site_id: str, site: dict) -> list[dict]:
    """The gates the party has seen, each with the place behind it and its map. Never an unseen gate."""
    a, map_id = site["spec"].get("atlas"), find_place(found, site_id)
    if not a or not map_id:
        return []
    places, out = found[map_id]["places"], []
    for gate in site.get("gates", []):
        dx, dy = atlas.DIRS[gate["dir"]]
        at = [2 * (a["node"][0] + dx), 2 * (a["node"][1] + dy)]
        to = next((pid for pid, p in places.items() if p["at"] == at and p["known"]), None)
        if to and site["seen"][gate["y"]][gate["x"]] == "1":
            out.append({**gate, "to": to, "name": places[to]["name"], "map": map_id})
    return out
