"""The atlas generator: the world's regions as pure functions of a seed (see docs/design/atlas.md).

A map's `gen` block is `{seed, mix, radius, tier_cap, travel, pins}`. `make_spec` turns a node `(cx, cy)` into the spec of its
place: the theme, the tier and the nine axes. `gen_region` turns a spec into a site, as `crawl.generate` does for a DM spec.
Every random choice reads `random.Random(f"{seed}:{tag}:{node}")`, so the visit order does not matter. Python is canonical.
"""

from __future__ import annotations

import json
import random
from functools import cache
from pathlib import Path

from core.difficulty import DEFAULT as DEFAULT_DIFFICULTY
from core.files import read_json
from stage import crawl
from stage.arena import around4, flood
from stage.beat import SLUG_RE

DATA_PATH = Path(__file__).resolve().parent / "data" / "atlas.json"
AXES = ("layout", "size", "hazard", "inhabitants", "light", "air", "loot", "secrets", "landmark")
DIRS = {"n": (0, -1), "e": (1, 0), "s": (0, 1), "w": (-1, 0)}
HAZARD = "~"
GATE_REACH = 24  # the longest passage from a gate to the floor, in cells
ATTEMPTS = 8  # a cave or glade falls back to rooms at attempt 4; hazards drop at attempt 6
Node = tuple[int, int]


@cache
def data() -> dict:
    return json.loads(DATA_PATH.read_text())


def theme_of_site(site_theme: str) -> str | None:
    """The atlas theme of a site theme (the pairs are one to one)."""
    return next((name for name, t in data()["themes"].items() if t["site"] == site_theme), None)


def _key(node: Node) -> str:
    return f"{node[0]},{node[1]}"


# -- world: size, bounds, tier ---------------------------------------------


def limits(campaign_dir: Path | None) -> dict:
    """`{radius, tier_cap}` from the `size` key of `config.json` (XS to XL); an old campaign with no size gets `none`."""
    size = ((read_json(campaign_dir / "config.json") if campaign_dir else None) or {}).get("size")
    return dict(data()["sizes"].get(str(size).upper(), data()["sizes"]["none"]))


def in_bounds(node: Node, radius: int) -> bool:
    """`radius` 0 means no bound."""
    return radius == 0 or abs(node[0]) + abs(node[1]) <= radius


def exits(node: Node, radius: int) -> list[str]:
    """The sides of a region that lead to a node in bounds."""
    return [d for d, (dx, dy) in DIRS.items() if in_bounds((node[0] + dx, node[1] + dy), radius)]


def tier_of(node: Node, tier_cap: int, difficulty: str = DEFAULT_DIFFICULTY) -> tuple[int, int]:
    """`(base, effective)` tier. Base is the Manhattan distance from the origin, in 1 to `tier_cap`. Difficulty shifts it by one."""
    base = max(1, min(tier_cap, abs(node[0]) + abs(node[1])))
    effective = max(1, min(tier_cap, base + data()["difficulty_shift"][difficulty]))
    return base, effective


def check_mix(mix: dict) -> dict:
    """A mix is `{theme: weight}`. Raises SiteError for an unknown theme, a negative weight or a sum of zero."""
    bad = [t for t in mix if t not in data()["themes"]]
    if bad:
        raise crawl.SiteError(f"mix: no theme {bad[0]!r}. Themes: {', '.join(data()['themes'])}.")
    if any(not isinstance(w, (int, float)) or w < 0 for w in mix.values()) or not sum(mix.values()):
        raise crawl.SiteError("mix: every weight is a number of 0 or more, and one is above 0.")
    return mix


def default_mix() -> dict[str, int]:
    return {name: t["share"] for name, t in data()["themes"].items()}


def theme_at(seed: int, node: Node, mix: dict, near: list[str] | None = None, cluster: float = 0) -> str:
    """A weighted draw from the mix. A hash of the node makes the shares exact over many nodes.

    `cluster` above 0 is the optional neighbour bias: the weight of a theme grows by `cluster` for each revealed
    neighbour (`near`, their themes) that has it. It is off by default, and then the shares are the mix.
    """
    names = [t for t, w in mix.items() if w > 0]
    weights = [mix[t] * (1 + cluster * (near or []).count(t)) for t in names]
    return random.Random(f"{seed}:theme:{_key(node)}").choices(names, weights)[0]


# -- recipe: the nine axes -------------------------------------------------


def _table(axis: str, theme: str, tier: int, neighbors: list[dict]) -> dict[str, float]:
    """Weights of the values of an axis for a theme. A value that is not here is vetoed."""
    cfg = data()
    table = dict(cfg["themes"][theme].get(axis) or cfg["base"][axis])
    for value, rule in cfg["tier_rules"].get(axis, {}).items():
        if value in table and tier < rule.get("min_tier", 1) and theme not in rule.get("unless", ()):
            del table[value]
        elif value in table and rule.get("per_tier"):
            table[value] *= tier
    if axis == "inhabitants":  # a revealed neighbour pulls its inhabitants
        for n in neighbors:
            if n["inhabitants"] in table and n["inhabitants"] != "none":
                table[n["inhabitants"]] *= cfg["neighbor_boost"]
    return table


def _pick(axis: str, table: dict, pin: str | int) -> str:
    value = str(pin)
    if value not in table:
        raise crawl.SiteError(f"{axis}={value}: this theme does not allow it. Allowed: {', '.join(table)}.")
    return value


def roll_recipe(seed: int, node: Node, theme: str, tier: int, pin: dict | None = None, neighbors: list[dict] | None = None) -> dict:
    """The nine axes of a node. A pin wins over the roll and over the rules; a pin that the theme vetoes raises SiteError."""
    pin = pin or {}
    tables = {axis: _table(axis, theme, tier, neighbors or []) for axis in AXES}
    recipe: dict = {}
    for axis in AXES:
        rng = random.Random(f"{seed}:{axis}:{_key(node)}")
        recipe[axis] = _pick(axis, tables[axis], pin[axis]) if axis in pin else rng.choices(list(tables[axis]), list(tables[axis].values()))[0]
    for rule in data()["rules"]:
        if all(recipe[k] == v for k, v in rule["if"].items()):
            for axis, value in rule["set"].items():
                if axis not in pin and value in tables[axis]:
                    recipe[axis] = value
    recipe["secrets"] = int(recipe["secrets"])
    return recipe


def check_pin(theme: str, tier: int, pin: dict) -> None:
    """Raise SiteError when a pin names an unknown key or a value that the theme vetoes. `theme` is the pin's own, if it has one."""
    unknown = [k for k in pin if k not in (*AXES, "name", "theme")]
    if unknown:
        raise crawl.SiteError(f"pin: unknown key {unknown[0]!r}. Use name, theme, {', '.join(AXES)}.")
    if "theme" in pin and pin["theme"] not in data()["themes"]:
        raise crawl.SiteError(f"pin: no theme {pin['theme']!r}. Themes: {', '.join(data()['themes'])}.")
    for axis in AXES:
        if axis in pin:
            _pick(axis, _table(axis, theme, tier, []), pin[axis])


def make_spec(gen: dict, node: Node, difficulty: str = DEFAULT_DIFFICULTY, neighbors: list[dict] | None = None) -> dict:
    """The spec of the place at a node: a site spec for `crawl`, with the atlas data under `spec["atlas"]`.

    `gen` is the map's gen block. `neighbors` are the specs of the revealed neighbours.
    """
    seed = gen["seed"]
    pin = dict(gen.get("pins", {}).get(_key(node), {}))
    near = [t for n in neighbors or [] if (t := theme_of_site(n["theme"]))]
    theme = pin.get("theme") or theme_at(seed, node, check_mix(gen.get("mix") or default_mix()), near, gen.get("cluster", 0))
    if theme not in data()["themes"]:
        raise crawl.SiteError(f"pin: no theme {theme!r}. Themes: {', '.join(data()['themes'])}.")
    base, tier = tier_of(node, gen["tier_cap"], difficulty)
    recipe = roll_recipe(seed, node, theme, tier, pin, [n["atlas"] for n in neighbors or []])
    spec = {
        "theme": data()["themes"][theme]["site"],
        "size": recipe["size"],
        "seed": random.Random(f"{seed}:region:{_key(node)}").randrange(1, 10**9),
        "danger": data()["tiers"][str(tier)]["danger"],
        "atlas": {"world": seed, "node": list(node), "tier": base, "effective_tier": tier, **{a: recipe[a] for a in AXES if a != "size"},
                  "exits": exits(node, gen["radius"])},
    }
    if pin.get("name"):
        spec["name"] = pin["name"]
    return spec


def place_id(map_id: str, node: Node) -> str:
    """`wilds-3_n2` for node (3, -2). A negative number takes the prefix `n`."""
    num = lambda v: f"n{-v}" if v < 0 else str(v)  # noqa: E731
    pid = f"{map_id}-{num(node[0])}_{num(node[1])}"
    if not SLUG_RE.match(pid):
        raise crawl.SiteError(f"{pid!r} is not a place id.")
    return pid


# -- layouts: hub, gallery, maze (rooms and cave are in crawl) -------------


def _room(grid, x: int, y: int, w: int, h: int) -> list[tuple[int, int]]:
    cells = [(xx, yy) for yy in range(y, y + h) for xx in range(x, x + w)]
    for cx, cy in cells:
        grid[cy][cx] = crawl.FLOOR
    return cells


def _area(cells: list[tuple[int, int]]) -> dict:
    """An area with a floor cell as its centre: the cell nearest to the mean."""
    mx, my = sum(c[0] for c in cells) / len(cells), sum(c[1] for c in cells) / len(cells)
    cx, cy = min(cells, key=lambda c: (c[0] - mx) ** 2 + (c[1] - my) ** 2)
    return {"cells": cells, "cx": cx, "cy": cy}


def _dig(grid, a: tuple[int, int], b: tuple[int, int], horizontal_first: bool) -> None:
    """An L-shaped passage from a to b."""
    corner = (b[0], a[1]) if horizontal_first else (a[0], b[1])
    for (x0, y0), (x1, y1) in ((a, corner), (corner, b)):
        for x in range(min(x0, x1), max(x0, x1) + 1):
            for y in range(min(y0, y1), max(y0, y1) + 1):
                grid[y][x] = crawl.FLOOR


def _gen_hub(rng: random.Random, w: int, h: int):
    """One big chamber in the middle, and four to six rooms around it, each joined to it."""
    grid = crawl._blank(w, h)
    hw, hh = max(7, w // 4), max(5, h // 4)
    hub = _room(grid, w // 2 - hw // 2, h // 2 - hh // 2, hw, hh)
    areas = [_area(hub)]
    spots = [(0.2, 0.2), (0.5, 0.12), (0.8, 0.2), (0.12, 0.5), (0.88, 0.5), (0.2, 0.8), (0.5, 0.88), (0.8, 0.8)]
    for fx, fy in rng.sample(spots, rng.randint(4, 6)):
        rw, rh = rng.randint(5, 8), rng.randint(4, 6)
        x, y = min(max(1, int(fx * w) - rw // 2), w - rw - 1), min(max(1, int(fy * h) - rh // 2), h - rh - 1)
        cells = _room(grid, x, y, rw, rh)
        _dig(grid, (x + rw // 2, y + rh // 2), (areas[0]["cx"], areas[0]["cy"]), rng.random() < 0.5)
        areas.append(_area(cells))
    start = max(areas[1:], key=lambda a: a["cy"])
    return grid, areas, (start["cx"], start["cy"])


def _gen_gallery(rng: random.Random, w: int, h: int):
    """A long hall across the region, with chambers above and below it on short passages."""
    grid = crawl._blank(w, h)
    y0 = h // 2
    areas = [_area(_room(grid, 2, y0 - 1, w - 4, 3))]
    x = 5
    while x < w - 8:
        cw = rng.randint(5, 7)
        for side in (-1, 1):
            if rng.random() < 0.2:
                continue
            ch = rng.randint(3, min(5, y0 - 4))
            for k in (2, 3):
                grid[y0 + side * k][x + cw // 2] = crawl.FLOOR
            areas.append(_area(_room(grid, x, y0 - 3 - ch if side < 0 else y0 + 4, cw, ch)))
        x += rng.randint(9, 11)
    return grid, areas, (3, y0)


def _gen_maze(rng: random.Random, w: int, h: int):
    """Depth-first passages on a lattice, with some walls knocked out so that there are loops."""
    grid = crawl._blank(w, h)
    unseen = {(x, y) for y in range(1, h - 1, 2) for x in range(1, w - 1, 2)}
    start: Node = (1, max(y for _, y in unseen))
    unseen.discard(start)
    grid[start[1]][start[0]] = crawl.FLOOR
    stack: list[Node] = [start]
    while stack:
        x, y = stack[-1]
        options = [(x + dx * 2, y + dy * 2) for dx, dy in DIRS.values() if (x + dx * 2, y + dy * 2) in unseen]
        if not options:
            stack.pop()
            continue
        nx, ny = rng.choice(options)
        unseen.discard((nx, ny))
        grid[(y + ny) // 2][(x + nx) // 2] = grid[ny][nx] = crawl.FLOOR
        stack.append((nx, ny))
    F = crawl.FLOOR
    walls = [(x, y) for y in range(2, h - 2) for x in range(2, w - 2) if grid[y][x] == crawl.WALL and (x + y) % 2 == 1
             and ((grid[y][x - 1] == F and grid[y][x + 1] == F) or (grid[y - 1][x] == F and grid[y + 1][x] == F))]
    for x, y in rng.sample(walls, len(walls) // 8):
        grid[y][x] = F
    keep = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == F}
    return grid, crawl.grow_areas(rng, grid, keep), start


LAYOUTS = {
    "rooms": crawl._gen_rooms,
    "cave": crawl._gen_cave,
    "glade": lambda rng, w, h: crawl._gen_cave(rng, w, h, 0.30),
    "hub": _gen_hub,
    "gallery": _gen_gallery,
    "maze": _gen_maze,
}


# -- gates, secrets, hazards ------------------------------------------------


def gate_u(world: int, a: Node, b: Node) -> float:
    """Where the gate of the edge a-b lies along the side, from 0 to 1. Both regions of the edge get the same value."""
    lo, hi = sorted((a, b))
    return random.Random(f"{world}:gate:{_key(lo)}:{_key(hi)}").random()


def _carve_gate(grid, side: str, u: float, door: bool) -> dict:
    """A gate cell on the edge of the grid, and a straight passage from it in to the first floor.

    The gate is one of the cells of the edge whose passage is at most `GATE_REACH` long. `u` picks among them.
    """
    h, w = len(grid), len(grid[0])
    dx, dy = DIRS[side]
    edge = [((w - 1 if dx > 0 else 0), y) for y in range(2, h - 2)] if dx else [(x, (h - 1 if dy > 0 else 0)) for x in range(2, w - 2)]

    def passage(x: int, y: int) -> list[tuple[int, int]] | None:
        cells = []
        for _ in range(GATE_REACH):
            x, y = x - dx, y - dy
            if not (0 < x < w - 1 and 0 < y < h - 1):
                return None
            if grid[y][x] in crawl.WALKABLE:
                return cells
            cells.append((x, y))
        return None

    options = [(c, p) for c in edge if (p := passage(*c)) is not None]
    if not options:
        raise crawl.Retry
    (x, y), cells = options[int(u * len(options))]
    for cx, cy in cells:
        grid[cy][cx] = crawl.FLOOR
    grid[y][x] = crawl.DOOR if door else crawl.FLOOR
    return {"dir": side, "x": x, "y": y}


def _carve_secret(rng: random.Random, grid) -> dict | None:
    """A closed 3 x 3 room in solid wall, behind a wall cell that touches floor. That wall cell stays `#`: it is the secret door."""
    h, w = len(grid), len(grid[0])
    spots = []
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            for dx, dy in DIRS.values():
                cx, cy = x + dx * 2, y + dy * 2
                if (grid[y][x] == crawl.WALL and grid[y - dy][x - dx] == crawl.FLOOR and 2 <= cx < w - 2 and 2 <= cy < h - 2
                        and all(grid[cy + j][cx + i] == crawl.WALL for i in range(-2, 3) for j in range(-2, 3))):
                    spots.append((x, y, cx, cy))
    if not spots:
        return None
    x, y, cx, cy = rng.choice(spots)
    cells = [(cx + i, cy + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]
    for px, py in cells:
        grid[py][px] = crawl.FLOOR
    return {"x": x, "y": y, "centre": (cx, cy)}


def _hazards(rng: random.Random, grid, size: str, keep: set[Node]) -> None:
    """A few blobs of `~` on open floor (a cell with no wall in its 8 neighbours, so a passage is never cut), never within two cells of `keep`."""
    blobs = {"small": (1, 2), "medium": (2, 4), "large": (3, 6)}[size]
    h, w = len(grid), len(grid[0])
    open_cell = lambda x, y: all(grid[y + j][x + i] == crawl.FLOOR for i in (-1, 0, 1) for j in (-1, 0, 1))  # noqa: E731
    floor = {(x, y) for y in range(1, h - 1) for x in range(1, w - 1)
             if open_cell(x, y) and not any(abs(x - kx) <= 2 and abs(y - ky) <= 2 for kx, ky in keep)}
    for _ in range(rng.randint(*blobs)):
        if not floor:
            return
        blob = {rng.choice(sorted(floor))}
        for _ in range(rng.randint(4, 10)):
            edge = {n for c in blob for n in around4(c[0], c[1], w, h) if n in floor and n not in blob}
            if not edge:
                break
            blob.add(rng.choice(sorted(edge)))
        for x, y in blob:
            grid[y][x] = HAZARD
        floor -= blob


# -- the region -------------------------------------------------------------


def _extra_pois(a: dict) -> list[dict]:
    """The points of interest that the recipe adds: loot and the landmark. `extra` goes into the saved POI."""
    cr = data()["tiers"][str(a["effective_tier"])]["loot_cr"]
    pois = []
    if a["loot"] == "cache":
        pois.append({"id": "cache", "where": "mid", "icon": "chest", "extra": {"loot": {"kind": "individual", "cr": cr}}})
    elif a["loot"] == "hoard":
        pois.append({"id": "hoard", "where": "far", "icon": "treasure", "extra": {"loot": {"kind": "hoard", "cr": cr}}})
    if a["landmark"] != "none":
        pois.append({"id": a["landmark"].replace(" ", "-"), "where": "mid", "icon": data()["landmarks"][a["landmark"]], "extra": {"landmark": a["landmark"]}})
    return pois


def _try(spec: dict, attempt: int, pois: list[dict]) -> dict:
    """One attempt at a region. Raises Retry or SiteError when it fails; the caller then takes the next sub-seed."""
    a = spec["atlas"]
    outdoor = data()["themes"][theme_of_site(spec["theme"])].get("outdoor")
    w, h = crawl.SIZES["rooms"][spec["size"]]
    rng = random.Random(f"{spec['seed']}:{attempt}")
    layout = "rooms" if attempt >= 4 and a["layout"] in ("cave", "glade") else a["layout"]
    grid, areas, entrance = LAYOUTS[layout](rng, w, h)
    grid[entrance[1]][entrance[0]] = crawl.EXIT
    node = (a["node"][0], a["node"][1])
    gates = [_carve_gate(grid, d, gate_u(a["world"], node, (node[0] + DIRS[d][0], node[1] + DIRS[d][1])), not outdoor) for d in a["exits"]]
    secrets = [s for s in (_carve_secret(rng, grid) for _ in range(a["secrets"])) if s]
    if a["hazard"] != "none" and attempt < 6:
        _hazards(rng, grid, spec["size"], {entrance, *((g["x"], g["y"]) for g in gates), *((ar["cx"], ar["cy"]) for ar in areas), *(s["centre"] for s in secrets)})
    # A secret door counts as open here: the room behind it must be reachable.
    opened = [list(r) for r in grid]
    for s in secrets:
        opened[s["y"]][s["x"]] = crawl.DOOR
    dist = flood(opened, entrance, crawl.WALKABLE)
    if any(c not in dist for c in ((x, y) for y in range(h) for x in range(w) if grid[y][x] in crawl.WALKABLE)):
        raise crawl.Retry  # a hazard cut off a cell, a gate or a room
    extra = _extra_pois(a)
    site = crawl.finish(spec, grid, areas, entrance, dist, extra + pois)
    for poi in extra:
        site["pois"][poi["id"]].update(poi["extra"])
    cr = data()["tiers"][str(a["effective_tier"])]["loot_cr"]
    for i, s in enumerate(secrets, 1):
        x, y = s["centre"]
        site["pois"][f"secret-cache-{i}"] = {"x": x, "y": y, "where": "any", "icon": "chest", "found": False, "loot": {"kind": "individual", "cr": cr}}
    site["gates"] = gates
    site["secrets"] = [{"x": s["x"], "y": s["y"]} for s in secrets]
    return site


def gen_region(spec: dict, pois: list[dict] | None = None) -> dict:
    """The site of an atlas spec: the same spec gives the same site. Raises SiteError when every attempt fails; it never returns nothing."""
    if "atlas" not in spec or theme_of_site(spec.get("theme", "")) is None:
        raise crawl.SiteError("not an atlas spec: it needs spec['atlas'] and the site theme of an atlas theme.")
    for attempt in range(ATTEMPTS):
        try:
            return _try(spec, attempt, list(pois or []))
        except (crawl.Retry, crawl.SiteError):
            continue
    raise crawl.SiteError("could not make this region; try another seed.")


# -- what the DM is told -----------------------------------------------------


def note(kind: str, thing: dict) -> str:
    """A sentence for a prompt to the DM. `wander`: a spec; `loot`: a saved POI. It names no XP and no unfound thing."""
    if kind == "loot":
        return f"roll the loot with `uv run dnd-cli loot roll --kind {thing['loot']['kind']} --cr {thing['loot']['cr']}` (leave out --type)."
    a = thing["atlas"]
    cr = data()["tiers"][str(a["effective_tier"])]["target_cr"]
    who = "no one lives here" if a["inhabitants"] == "none" else f"inhabitants: {a['inhabitants']}"
    return f"Tier {a['effective_tier']}, {who}; a foe of about CR {cr:g} fits the party."
