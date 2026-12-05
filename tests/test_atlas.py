"""Tests for the atlas generator (stage/atlas.py, docs/design/atlas.md): determinism, reachability, vetoes, pins, shares, tiers.

Run from the repo root:  .venv/bin/python tests/test_atlas.py
"""

from __future__ import annotations

import random
import sys
import tempfile
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from core import difficulty as diff  # noqa: E402
from core.files import write_json  # noqa: E402
from stage import arena, atlas, crawl  # noqa: E402
from stage.arena import flood  # noqa: E402
from stage.beat import SLUG_RE  # noqa: E402

PASS = FAIL = 0
THEMES = list(atlas.data()["themes"])
SEEDS = 500


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    PASS, FAIL = PASS + bool(cond), FAIL + (not cond)
    print(f"  {'ok  ' if cond else 'FAIL'} {label}{'' if cond or not detail else f'  ({detail})'}")


def raises(fn, exc: type[Exception] = crawl.SiteError) -> bool:
    try:
        fn()
    except exc:
        return True
    return False


def gen(seed: int = 1, mix: dict | None = None, pins: dict | None = None, radius: int = 5, tier_cap: int = 4) -> dict:
    return {"seed": seed, "mix": mix or {}, "radius": radius, "tier_cap": tier_cap, "travel": "4 hours", "pins": pins or {}}


def ring(d: int) -> list[tuple[int, int]]:
    """The nodes at Manhattan distance d from the origin."""
    return [(x, d - abs(x)) for x in range(-d, d + 1)] + ([(x, -(d - abs(x))) for x in range(-d + 1, d)] if d else [])


def test_tables() -> None:
    print("tables")
    cfg = atlas.data()
    check("14 atlas themes", len(THEMES) == 14)
    check("site themes are one to one", len({t["site"] for t in cfg["themes"].values()}) == 14 and all(atlas.theme_of_site(t["site"]) == n for n, t in cfg["themes"].items()))
    check("the default mix is the shares", sum(atlas.default_mix().values()) == 101 and all(2 < v < 11 for v in atlas.default_mix().values()))
    ok = True
    for theme in THEMES:
        for tier in range(1, 5):
            for axis in atlas.AXES:
                table = atlas._table(axis, theme, tier, [])
                ok = ok and bool(table) and sum(table.values()) > 0 and all(v > 0 for v in table.values())
                ok = ok and set(table) <= set(cfg["base"][axis]) | set(cfg["themes"][theme].get(axis, {}))
    check("every axis of every theme has weight above 0 at every tier", ok)
    check("every landmark has an icon", all(v == "none" or v in cfg["landmarks"] for t in cfg["themes"].values() for v in t.get("landmark", {})))
    icons = crawl.data()["icons"]
    check("landmark icons exist in crawl.json", all(i in icons for i in cfg["landmarks"].values()))
    check("tiers use known danger levels", all(t["danger"] in crawl.DANGER for t in cfg["tiers"].values()))
    check("size table", [cfg["sizes"][k]["radius"] for k in ("XS", "S", "M", "L", "XL", "none")] == [1, 2, 3, 5, 8, 4])


def test_theme_data() -> None:
    print("theme data (step 2)")
    cfg, ar = atlas.data()["themes"], arena.arena_data()
    sites = [t["site"] for t in cfg.values()]
    check("every atlas theme has a site theme in crawl.json", all(s in arena.themes() for s in sites))
    counts = {s: arena.tile_counts(s) for s in sites}
    check("every site theme has real wall and floor tiles", all(c["walls"] > 0 and c["floors"] > 0 for c in counts.values()), str(counts))
    check("the new themes have shape odds and a decor family", all(s in ar["shapes"] and s in ar["site_decor"] for s in ("swamp", "shore", "blight")))
    outdoor = {t["site"] for t in cfg.values() if t.get("outdoor")}
    check("the outdoor themes have an open shell, the rest a walled one", set(ar["open_themes"]) == outdoor)
    check("the outdoor themes use forest props", all(ar["site_decor"][s] == "forest" for s in outdoor))
    check("the new themes have block looks", all(s in ar["blocks"] for s in ("swamp", "shore", "blight")))
    for name, t in cfg.items():
        site = atlas.gen_region(atlas.make_spec(gen(seed=2, mix={name: 1}), (1, 1)))
        img = crawl.render_full(site)
        colours = len(img.convert("RGB").getcolors(maxcolors=10**6) or [])
        check(f"the site preview of {name} ({t['site']}) draws floors and walls", img.size == (len(site["grid"][0]) * 32, len(site["grid"]) * 32) and colours > 20, str(colours))


def test_determinism() -> None:
    print("determinism")
    g = gen(seed=42, radius=0)
    nodes = [(x, y) for x in range(-4, 5) for y in range(-4, 5)]
    a = {n: atlas.make_spec(g, n) for n in nodes}
    b = {n: atlas.make_spec(g, n) for n in reversed(nodes)}
    check("a spec does not depend on the visit order", a == b)
    spec = a[(2, -1)]
    check("the same spec gives the same site", atlas.gen_region(spec) == atlas.gen_region(spec))
    check("another seed gives another grid", atlas.gen_region(spec)["grid"] != atlas.gen_region(atlas.make_spec(gen(seed=43, radius=0), (2, -1)))["grid"])
    check("the world seed changes the spec", atlas.make_spec(gen(seed=1), (1, 1)) != atlas.make_spec(gen(seed=2), (1, 1)))


def reach_problem(site: dict) -> str | None:
    """Why a site fails the reach rules: every floor cell, gate and POI reachable; hazards and secrets as designed."""
    grid = site["grid"]
    h, w = len(grid), len(grid[0])
    entrance = tuple(site["entrance"])
    closed = flood([list(r) for r in grid], entrance, crawl.WALKABLE)
    opened = [list(r) for r in grid]
    for s in site["secrets"]:
        if grid[s["y"]][s["x"]] != crawl.WALL:
            return "a secret door is not #"
        opened[s["y"]][s["x"]] = crawl.DOOR
    dist = flood(opened, entrance, crawl.WALKABLE)
    walkable = [(x, y) for y in range(h) for x in range(w) if grid[y][x] in crawl.WALKABLE]
    if any(c not in dist for c in walkable):
        return "a floor cell is cut off"
    if any((g["x"], g["y"]) not in dist for g in site["gates"]):
        return "a gate is cut off"
    for pid, p in site["pois"].items():
        if (p["x"], p["y"]) not in dist or grid[p["y"]][p["x"]] != crawl.FLOOR:
            return f"POI {pid} is cut off or not on floor"
    if len(closed) != len(dist) - 10 * len(site["secrets"]):
        return "a secret room is open without its door"
    if any(c not in "#.+'<~" for row in grid for c in row):
        return "a char outside the alphabet"
    return None


def test_reach() -> None:
    print(f"reachability: {SEEDS} seeds x {len(THEMES)} themes")
    bad, layouts, hazard_cells = [], Counter(), 0
    for seed in range(SEEDS):
        for i, theme in enumerate(THEMES):
            g = gen(seed=seed, mix={theme: 1})
            spec = atlas.make_spec(g, [(1, 0), (0, -2), (-2, 1), (3, 0), (0, 0), (-1, -3), (2, 2)][(seed + i) % 7])
            site = atlas.gen_region(spec)
            layouts[spec["atlas"]["layout"]] += 1
            hazard_cells += sum(row.count(atlas.HAZARD) for row in site["grid"])
            problem = reach_problem(site)
            if problem:
                bad.append((seed, theme, problem))
    check("every floor cell, gate and POI is reachable", not bad, str(bad[:3]))
    check("all six layouts occur", set(layouts) == {"rooms", "cave", "glade", "hub", "gallery", "maze"}, str(layouts))
    check("hazards occur", hazard_cells > 0)


def test_vetoes_and_rules() -> None:
    print("vetoes and rules")
    bad, lava = [], set()
    for seed in range(120):
        for theme in THEMES:
            for tier in range(1, 5):
                r = atlas.roll_recipe(seed, (seed % 5 - 2, 1), theme, tier)
                for axis in atlas.AXES:
                    if str(r[axis]) not in atlas._table(axis, theme, tier, []):
                        bad.append((theme, tier, axis, r[axis]))
                if r["hazard"] == "lava":
                    lava.add(theme)
                if r["hazard"] == "lava" and r["air"] != "heat":
                    bad.append((theme, "lava needs heat"))
                if r["hazard"] == "spores" and r["air"] != "spore haze":
                    bad.append((theme, "spores need haze"))
                if tier < 2 and r["inhabitants"] == "undead" and theme not in ("crypt", "frozen", "blight", "marsh"):
                    bad.append((theme, "undead at tier 1"))
    check("a rolled value is never vetoed", not bad, str(bad[:3]))
    check("lava only in the forge", lava == {"forge"}, str(lava))
    check("hoards grow with tier", sum(atlas.roll_recipe(s, (1, 1), "ruin", 4)["loot"] == "hoard" for s in range(400))
          > sum(atlas.roll_recipe(s, (1, 1), "ruin", 1)["loot"] == "hoard" for s in range(400)))
    n = {"inhabitants": "duergar"}
    boosted = sum(atlas.roll_recipe(s, (1, 1), "mine", 2, neighbors=[n])["inhabitants"] == "duergar" for s in range(600))
    plain = sum(atlas.roll_recipe(s, (1, 1), "mine", 2)["inhabitants"] == "duergar" for s in range(600))
    check("a revealed neighbour pulls its inhabitants", boosted > plain)


def test_pins() -> None:
    print("pins")
    pin = {"layout": "maze", "size": "small", "hazard": "lava", "inhabitants": "myconids", "light": "daylit", "air": "foul",
           "loot": "hoard", "secrets": 2, "landmark": "none", "name": "Skullgate", "theme": "forge"}
    # Several of these values are vetoed for the forge. The command refuses them; check_pin and roll_recipe raise SiteError.
    check("a vetoed pin value raises", raises(lambda: atlas.check_pin("forge", 1, {"layout": "maze"})))
    check("a pin on an unknown key raises", raises(lambda: atlas.check_pin("forge", 1, {"colour": "red"})))
    check("a pin on an unknown theme raises", raises(lambda: atlas.check_pin("forge", 1, {"theme": "moon"})))
    check("make_spec refuses a vetoed pin", raises(lambda: atlas.make_spec(gen(pins={"1,0": pin}), (1, 0))))
    ok_pin = {"layout": "hub", "size": "large", "hazard": "lava", "inhabitants": "cultists", "light": "glowing", "air": "draft",
              "loot": "hoard", "secrets": 2, "landmark": "none", "name": "Skullgate", "theme": "forge"}
    spec = atlas.make_spec(gen(pins={"1,0": ok_pin}, mix={"forest": 1}), (1, 0))
    a = spec["atlas"]
    check("a pin wins over the mix and the roll", spec["theme"] == "volcano" and a["layout"] == "hub" and spec["size"] == "large" and a["secrets"] == 2)
    check("a pin survives the rules (lava with a pinned air)", a["hazard"] == "lava" and a["air"] == "draft")
    check("a pin sets the name", spec["name"] == "Skullgate")
    site = atlas.gen_region(spec)
    check("a pinned region is made", reach_problem(site) is None and len(site["secrets"]) <= 2)
    survive = all(atlas.make_spec(gen(seed=s, pins={"0,2": {"air": "heat", "hazard": "lava", "theme": "forge"}}), (0, 2))["atlas"]["air"] == "heat" for s in range(60))
    check("a pin survives over 60 seeds", survive)
    check("a pin for another node does not apply", "name" not in atlas.make_spec(gen(pins={"1,0": ok_pin}), (0, 1)))


def test_shares() -> None:
    print("theme shares")
    mix = {"forest": 4, "mine": 2, "crypt": 1}
    for label, dists in (("0 to 10", range(0, 11)), ("50 to 60", range(50, 61))):
        counts: Counter = Counter()
        total = 0
        for seed in range(12 if label == "0 to 10" else 1):
            for d in dists:
                for n in ring(d):
                    counts[atlas.theme_at(seed, n, mix)] += 1
                    total += 1
        shares = {t: 100 * counts[t] / total for t in mix}
        want = {t: 100 * w / sum(mix.values()) for t, w in mix.items()}
        check(f"a 4:2:1 mix holds at distance {label}", set(counts) == set(mix) and all(abs(shares[t] - want[t]) <= 3 for t in mix), str(shares))
        counts = Counter()
        total = 0
        for seed in range(12 if label == "0 to 10" else 1):
            for d in dists:
                for n in ring(d):
                    counts[atlas.theme_at(seed, n, atlas.default_mix())] += 1
                    total += 1
        mix14 = atlas.default_mix()
        check(f"the default mix holds at distance {label} (all 14 themes, within 3 points)",
              all(abs(100 * counts[t] / total - 100 * mix14[t] / 101) <= 3 for t in THEMES))
    check("a bad mix raises", raises(lambda: atlas.check_mix({"moon": 1})) and raises(lambda: atlas.check_mix({"forest": 0})) and raises(lambda: atlas.check_mix({"forest": -1})))


def test_mix_and_cluster() -> None:
    print("region mix (step 4)")
    nodes = [(x, y) for x in range(-22, 23) for y in range(-22, 23)]  # 2,025 nodes
    for label, mix in (("the default mix", atlas.default_mix()), ("a 5:3:1:1 mix", {"forest": 5, "mine": 3, "crypt": 1, "temple": 1})):
        counts = Counter(atlas.theme_at(17, n, mix) for n in nodes)
        want = {t: 100 * w / sum(mix.values()) for t, w in mix.items()}
        check(f"{label} holds over {len(nodes)} nodes within 3 points", set(counts) <= set(mix) and all(abs(100 * counts[t] / len(nodes) - want[t]) <= 3 for t in mix),
              str({t: round(100 * counts[t] / len(nodes), 1) for t in mix}))
    check("a theme with weight 0 never shows", "temple" not in {atlas.theme_at(s, (s, 1), {"temple": 0, "mine": 1}) for s in range(200)})
    check("cluster 0 is the plain draw", all(atlas.theme_at(3, n, atlas.default_mix(), ["mine", "mine"], 0) == atlas.theme_at(3, n, atlas.default_mix()) for n in nodes[:300]))

    def world(cluster: float) -> tuple[float, Counter]:
        """Reveal radius 14 from the origin outwards; the share of adjacent pairs with one theme, and the theme counts."""
        g = gen(seed=5, radius=0)
        g["cluster"] = cluster
        specs: dict = {}
        for n in sorted((n for n in nodes if atlas.in_bounds(n, 14)), key=lambda n: (abs(n[0]) + abs(n[1]), n)):
            around = [specs[m] for m in ((n[0] + 1, n[1]), (n[0] - 1, n[1]), (n[0], n[1] + 1), (n[0], n[1] - 1)) if m in specs]
            specs[n] = atlas.make_spec(g, n, neighbors=around)
        same = [specs[n]["theme"] == specs[m]["theme"] for n in specs for m in ((n[0] + 1, n[1]), (n[0], n[1] + 1)) if m in specs]
        return sum(same) / len(same), Counter(s["theme"] for s in specs.values())
    off, _ = world(0)
    on, counts = world(4)
    check("the bias makes regions of one theme touch more often", on > off + 0.1, f"{off:.2f} -> {on:.2f}")
    check("with the bias on, every theme still shows", len(counts) >= 12, str(len(counts)))


def test_tier() -> None:
    print("tier, danger, loot")
    check("tier of the origin and the first ring", atlas.tier_of((0, 0), 4) == (1, 1) and atlas.tier_of((1, 0), 4) == (1, 1))
    check("tier grows with the Manhattan distance", [atlas.tier_of((d, 0), 4)[0] for d in range(1, 7)] == [1, 2, 3, 4, 4, 4])
    check("the tier cap holds", atlas.tier_of((9, 9), 2) == (2, 2))
    check("Difficulty shifts the tier, clamped", atlas.tier_of((3, 0), 4, "Story") == (3, 2) and atlas.tier_of((3, 0), 4, "Hard") == (3, 4)
          and atlas.tier_of((1, 0), 4, "Story") == (1, 1) and atlas.tier_of((4, 0), 4, "Hard") == (4, 4))
    spec = atlas.make_spec(gen(), (3, 0), "Hard")
    check("the spec holds the effective tier and its danger", spec["atlas"]["tier"] == 3 and spec["atlas"]["effective_tier"] == 4 and spec["danger"] == "high")
    xp = {0.25: 50, 1: 200, 4: 1100, 8: 3900}
    lowest = {1: 1, 2: 3, 3: 5, 4: 9}
    tiers = atlas.data()["tiers"]
    check("one foe of the target CR is under Deadly for a party of 4 at the lowest level",
          all(xp[tiers[str(t)]["target_cr"]] < diff.encounter_budget([lowest[t]] * 4)["deadly"] for t in range(1, 5)))
    check("loot CR falls in the loot tiers", all(1 <= tiers[str(t)]["loot_cr"] <= 16 for t in range(1, 5)))
    got = {}
    for seed in range(300):
        s = atlas.make_spec(gen(seed=seed, mix={"crypt": 1}), (0, 3))
        if s["atlas"]["loot"] != "sparse":
            got[s["atlas"]["loot"]] = atlas.gen_region(s)["pois"][s["atlas"]["loot"]]["loot"]
    check("a cache is an individual roll and a hoard a hoard roll, at the tier's loot CR",
          got == {"cache": {"kind": "individual", "cr": 6}, "hoard": {"kind": "hoard", "cr": 6}}, str(got))
    check("sparse places no loot POI", all("cache" not in s["pois"] and "hoard" not in s["pois"]
                                           for s in (atlas.gen_region(atlas.make_spec(gen(seed=i, pins={"1,0": {"loot": "sparse"}}), (1, 0))) for i in range(20))))


def test_world() -> None:
    print("world size and bounds")
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        check("no config: the no-size column", atlas.limits(c) == {"radius": 4, "tier_cap": 4} and atlas.limits(None) == {"radius": 4, "tier_cap": 4})
        write_json(c / "config.json", {"campaign_name": "T"})
        check("no size key: the no-size column", atlas.limits(c) == {"radius": 4, "tier_cap": 4})
        for size, want in (("xs", 1), ("S", 2), ("m", 3), ("L", 5), ("XL", 8)):
            write_json(c / "config.json", {"size": size})
            check(f"size {size}", atlas.limits(c)["radius"] == want)
        write_json(c / "config.json", {"size": "huge"})
        check("an unknown size falls back", atlas.limits(c) == {"radius": 4, "tier_cap": 4})
    nodes = {n for d in range(0, 20) for n in ring(d) if atlas.in_bounds(n, 3)}
    check("radius 3 has 25 nodes, radius 1 has 5, radius 8 has 145", len(nodes) == 25
          and sum(atlas.in_bounds(n, 1) for d in range(3) for n in ring(d)) == 5 and sum(atlas.in_bounds(n, 8) for d in range(12) for n in ring(d)) == 145)
    check("radius 0 is no bound", atlas.in_bounds((500, -900), 0))
    check("the tip of the diamond has one exit, back to the origin side", atlas.exits((3, 0), 3) == ["w"])
    check("the origin has four exits and every node has one", len(atlas.exits((0, 0), 1)) == 4 and all(atlas.exits(n, 3) for n in nodes))


def test_gates_and_ids() -> None:
    print("gates, ids")
    a, b = (2, 1), (3, 1)
    check("both sides of an edge get the same gate value", atlas.gate_u(7, a, b) == atlas.gate_u(7, b, a) and atlas.gate_u(7, a, b) != atlas.gate_u(8, a, b))
    spec = atlas.make_spec(gen(radius=3), (3, 0))
    site = atlas.gen_region(spec)
    check("a gate for every exit, none out of bounds", sorted(g["dir"] for g in site["gates"]) == sorted(spec["atlas"]["exits"]) and "e" not in spec["atlas"]["exits"])
    h, w = len(site["grid"]), len(site["grid"][0])
    edge = {"n": lambda g: g["y"] == 0, "s": lambda g: g["y"] == h - 1, "w": lambda g: g["x"] == 0, "e": lambda g: g["x"] == w - 1}
    check("a gate lies on its side of the grid", all(edge[g["dir"]](g) for g in site["gates"]))
    outdoor = atlas.make_spec(gen(radius=3, mix={"forest": 1}), (1, 0))
    indoor = atlas.make_spec(gen(radius=3, mix={"crypt": 1}), (1, 0))
    cell = lambda s: (lambda site: {site["grid"][g["y"]][g["x"]] for g in site["gates"]})(atlas.gen_region(s))  # noqa: E731
    check("an open edge is floor and a walled edge is a door", cell(outdoor) == {"."} and cell(indoor) == {"+"})
    check("place ids", atlas.place_id("wilds", (3, -2)) == "wilds-3_n2" and atlas.place_id("wilds", (-1, 0)) == "wilds-n1_0" and SLUG_RE.match(atlas.place_id("wilds", (-12, 5))))


def test_failure_and_reuse() -> None:
    print("failure, reuse of crawl")
    spec = atlas.make_spec(gen(seed=3, mix={"crypt": 1}), (1, 1))
    saved = dict(atlas.LAYOUTS)

    def always_fail(rng, w, h):
        raise crawl.Retry

    try:
        for name in atlas.LAYOUTS:
            atlas.LAYOUTS[name] = always_fail
        check("gen_region raises SiteError when every attempt fails", raises(lambda: atlas.gen_region(spec)))
    finally:
        atlas.LAYOUTS.update(saved)
    check("a spec that is not an atlas spec raises", raises(lambda: atlas.gen_region({"theme": "crypt", "size": "small", "seed": 1})))
    try:
        atlas.LAYOUTS["cave"] = always_fail
        cave = atlas.make_spec(gen(seed=4, mix={"fungal": 1}, pins={"1,1": {"layout": "cave", "hazard": "none"}}), (1, 1))
        site = atlas.gen_region(cave)
        check("a cave that fails falls back to rooms", reach_problem(site) is None)
    finally:
        atlas.LAYOUTS.update(saved)
    rng_a, rng_b = random.Random("x"), random.Random("x")
    open_cave, wall_cave = crawl._gen_cave(rng_a, 44, 30, 0.30)[0], crawl._gen_cave(rng_b, 44, 30)[0]
    check("a glade has fewer walls than a cave", sum(r.count("#") for r in open_cave) < sum(r.count("#") for r in wall_cave))
    site = crawl.generate({"theme": "dungeon", "size": "small", "seed": 9}, [])
    check("crawl.generate still works", reach_problem({**site, "gates": [], "secrets": []}) is None)
    check("a region keeps the DM's POIs", "dragon" in atlas.gen_region(spec, [{"id": "dragon", "where": "far", "icon": "mark"}])["pois"])
    check("build keeps the atlas key of a saved spec", crawl.build(["name=Gate"], spec, lambda _: False)[0]["atlas"] == spec["atlas"])


def main() -> int:
    test_tables()
    test_theme_data()
    test_determinism()
    test_reach()
    test_vetoes_and_rules()
    test_pins()
    test_shares()
    test_mix_and_cluster()
    test_tier()
    test_world()
    test_gates_and_ids()
    test_failure_and_reuse()
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
