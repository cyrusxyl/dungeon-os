"""map command - region and city maps: places, routes, and what the players know"""

import sys

from dnd_cli.commands.show_cmd import notify_stage, run_stage
from stage import crawl, maps


def _updated(campaign_dir, map_id: str) -> None:
    notify_stage(campaign_dir, {"type": "map_updated", "map": map_id})


def _summary(map_id: str, m: dict) -> str:
    lines = [f"{map_id}: {m['name']}" + (f" (inside {m['in']})" if m.get("in") else "")]
    if g := m.get("gen"):
        mix = ", ".join(f"{k}:{v:g}" for k, v in g["mix"].items()) or "default"
        lines.append(f"  gen: seed {g['seed']}, radius {g['radius']}, tier cap {g['tier_cap']}, travel {g['travel']}, mix {mix}" + (f", cluster {g['cluster']:g}" if g.get("cluster") else "")
                     + "".join(f"\n  pin {k}: {pin}" for k, pin in g["pins"].items()))
    for pid, p in m["places"].items():
        state = "visited" if p["visited"] else "known" if p["known"] else "hidden"
        lines.append(f"  {pid} {p['icon']} at {p['at']} {state}")
    for r in m["routes"]:
        both = m["places"][r["a"]]["known"] and m["places"][r["b"]]["known"]
        lines.append(f"  {r['a']} - {r['b']} {r['travel'] or ''}{'' if both else ' hidden'}")
    return "\n".join(lines)


def execute_place(campaign, map_id: str, place_id: str, tokens: list[str]) -> int:
    def go(campaign_dir):
        m = maps.place(campaign_dir, map_id, place_id, tokens)
        _updated(campaign_dir, map_id)
        p = m["places"][place_id]
        print(f"Placed {place_id} on {map_id} at {p['at']} ({'known' if p['known'] else 'hidden'}).")
        if m.get("_note"):
            print(m["_note"])
        return 0
    return run_stage(campaign, go, maps.MapError)


def execute_gen(campaign, map_id: str, tokens: list[str]) -> int:
    def go(campaign_dir):
        m = maps.gen(campaign_dir, map_id, tokens)
        _updated(campaign_dir, map_id)
        print(_summary(map_id, m))
        print("The regions appear on the players' map when the party sees their gates. "
              f"Start the party with `@explore {map_id}-0_0` (the site is made on first entry).")
        return 0
    return run_stage(campaign, go, maps.MapError, crawl.SiteError)


def execute_route(campaign, map_id: str, a: str, b: str, tokens: list[str]) -> int:
    def go(campaign_dir):
        travel = next((t.split("=", 1)[1] for t in tokens if t.startswith("travel=")), "")
        maps.route(campaign_dir, map_id, a, b, travel)
        _updated(campaign_dir, map_id)
        print(f"Route {a} - {b} is known.")
        return 0
    return run_stage(campaign, go, maps.MapError)


def execute_reveal(campaign, map_id: str, place_id: str) -> int:
    def go(campaign_dir):
        maps.reveal(campaign_dir, map_id, place_id)
        _updated(campaign_dir, map_id)
        print(f"{place_id} is now on the players' map.")
        return 0
    return run_stage(campaign, go, maps.MapError)


def execute_show(campaign, map_id: str | None) -> int:
    def go(campaign_dir):
        found = maps.all_maps(campaign_dir)
        if map_id is None:
            print("\n".join(_summary(k, v) for k, v in found.items()) or "No maps yet.")
            return 0
        if map_id not in found:
            print(f"No map {map_id!r}. Maps: {', '.join(found) or 'none'}.", file=sys.stderr)
            return 1
        print(_summary(map_id, found[map_id]))
        return 0
    return run_stage(campaign, go, maps.MapError)


def execute_options() -> int:
    print("Usage: uv run dnd-cli map place <map-id> <place-id> [name=<Name_With_Underscores>] [icon=<icon>] "
          "[from=<place-id> dir=<n|ne|e|se|s|sw|w|nw> travel=<2_days>] [in=<parent-map-id>] [hidden=yes]")
    print("  in= is the id of the parent map. That map must already hold a place with the same id as this map.")
    print("  Example: map place the-grove old-oak from=gate dir=n   (map the-grove is the place the-grove on map region)")
    print("       uv run dnd-cli map gen <map-id> [size=XS|S|M|L|XL] [radius=<n>] [tier_cap=<1-4>] [seed=<n>] "
          "[mix=forest:4,mine:2] [cluster=<0-10>] [travel=<4_hours>] [pin=<cx>,<cy>:name=<Name>,theme=<theme>,layout=...]")
    print("  Regions are made as the party sees their gates. The size comes from the campaign unless you give size=. A pin fixes a node before it shows.")
    print("       uv run dnd-cli map route <map-id> <place-a> <place-b> [travel=<3_days>]")
    print("       uv run dnd-cli map reveal <map-id> <place-id>")
    print("Icons: " + ", ".join(crawl.data()["icons"]))
    return 0
