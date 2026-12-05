"""Tests for the atlas on maps and sites (docs/design/atlas.md): map gen, reveal on sight, lazy sites, secrecy, prompts.

Run from the repo root:  .venv/bin/python tests/test_atlas_maps.py
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from core.files import write_json  # noqa: E402
from dnd_cli.commands import show_cmd  # noqa: E402
from stage import atlas, crawl, maps  # noqa: E402
from tests.test_stage import HOST_DEVICE, api, fixture_campaign  # noqa: E402

PASS = FAIL = 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    PASS, FAIL = PASS + bool(cond), FAIL + (not cond)
    print(f"  {'ok  ' if cond else 'FAIL'} {label}{'' if cond or not detail else f'  ({detail})'}")


def err(fn) -> str | None:
    try:
        fn()
    except (maps.MapError, crawl.SiteError) as e:
        return str(e)
    return None


def see_gates(c: Path, site_id: str, site: dict, which: list[str] | None = None) -> None:
    """Mark gate cells as seen (the party has looked at them) and save."""
    rows = [list(r) for r in site["seen"]]
    for g in site["gates"]:
        if which is None or g["dir"] in which:
            rows[g["y"]][g["x"]] = "1"
    site["seen"] = ["".join(r) for r in rows]
    crawl.save(c, site_id, site)


def test_gen_command() -> None:
    print("map gen")
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        m = maps.gen(c, "wilds", ["seed=7"])
        g = m["gen"]
        check("no size key: the no-size column", (g["radius"], g["tier_cap"]) == (4, 4) and g["seed"] == 7 and g["travel"] == "4 hours")
        check("the start place is written at the origin, known, with a spec", list(m["places"]) == ["wilds-0_0"]
              and m["places"]["wilds-0_0"]["at"] == [0, 0] and m["places"]["wilds-0_0"]["known"] and m["places"]["wilds-0_0"]["spec"]["atlas"]["node"] == [0, 0])
        check("only the start place exists: no node is written before it is seen", len(m["places"]) == 1 and m["routes"] == [])
        check("the map file holds the gen block", maps.load(c, "wilds")["gen"]["seed"] == 7)
        write_json(c / "config.json", {"size": "xl"})
        check("the campaign size sets the radius", maps.gen(c, "big", [])["gen"]["radius"] == 8)
        check("size= overrides the campaign size", maps.gen(c, "small", ["size=S"])["gen"]["radius"] == 2
              and maps.gen(c, "small2", ["size=s", "radius=5"])["gen"]["radius"] == 5)
        check("tier_cap= and radius=0 (no bound)", maps.gen(c, "endless", ["radius=0", "tier_cap=2"])["gen"] == {**maps.load(c, "endless")["gen"], "radius": 0, "tier_cap": 2})
        for bad in ("size=huge", "size=none", "radius=x", "tier_cap=9", "seed=-1", "colour=red", "mix=moon:1", "mix=forest", "mix=forest:0"):
            check(f"a bad token {bad!r} is refused with a message", bool(err(lambda: maps.gen(c, "bad", [bad]))))
        check("a refused command leaves no map", maps.load(c, "bad") is None)
        check("travel under one day is accepted and stored", maps.gen(c, "t1", ["travel=23_hours"])["gen"]["travel"] == "23 hours"
              and maps.gen(c, "t2", ["travel=90m"])["gen"]["travel"] == "90m")
        for bad in ("1_day", "2_days", "36_hours", "soon"):
            check(f"travel={bad} is refused", bool(err(lambda: maps.gen(c, "t3", [f"travel={bad}"]))))
        check("cluster is off by default and is stored when given", "cluster" not in maps.load(c, "wilds")["gen"]
              and maps.gen(c, "wilds", ["cluster=2.5"])["gen"]["cluster"] == 2.5 and maps.gen(c, "wilds", ["cluster=0"])["gen"]["cluster"] == 0)
        for bad in ("cluster=11", "cluster=-1", "cluster=lots"):
            check(f"{bad} is refused", bool(err(lambda: maps.gen(c, "wilds", [bad]))))
        m = maps.gen(c, "mixed", ["mix=forest:4,shore:2"])
        check("mix is stored as weights", m["gen"]["mix"] == {"forest": 4.0, "shore": 2.0})
        before = json.dumps(m["places"])
        m = maps.gen(c, "mixed", ["mix=mine:1", "travel=2_hours"])
        check("a second gen changes the settings and keeps the places", m["gen"]["mix"] == {"mine": 1.0} and m["gen"]["travel"] == "2 hours"
              and json.dumps(m["places"]) == before and m["gen"]["seed"] == maps.load(c, "mixed")["gen"]["seed"])


def test_pins() -> None:
    print("pins")
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        maps.gen(c, "wilds", ["seed=3", "size=M", "pin=1,0:name=Skull_Gate,theme=forge,layout=hub"])
        m = maps.load(c, "wilds")
        check("a pin is stored in gen.pins", m["gen"]["pins"] == {"1,0": {"name": "Skull Gate", "theme": "forge", "layout": "hub"}})
        check("a pin never goes into places", set(m["places"]) == {"wilds-0_0"} and "Skull" not in json.dumps(m["places"]))
        check("a pin outside the radius is refused", "outside the radius" in (err(lambda: maps.gen(c, "wilds", ["pin=9,9:theme=forge"])) or ""))
        check("a vetoed pin value is refused", "does not allow" in (err(lambda: maps.gen(c, "wilds", ["pin=0,1:theme=forge,layout=maze"])) or ""))
        check("a pin with an unknown key is refused", bool(err(lambda: maps.gen(c, "wilds", ["pin=0,1:colour=red"]))))
        check("a bad pin form is refused", bool(err(lambda: maps.gen(c, "wilds", ["pin=oops"]))))
        check("a refused pin changes nothing", maps.load(c, "wilds")["gen"]["pins"] == m["gen"]["pins"])
        maps.gen(c, "wilds", ["pin=1,0:"])
        check("an empty pin clears it", maps.load(c, "wilds")["gen"]["pins"] == {})
        maps.gen(c, "wilds", ["pin=1,0:name=Skull_Gate,theme=forge,layout=hub,hazard=lava,air=draft"])
        site = crawl.generate(maps.load(c, "wilds")["places"]["wilds-0_0"]["spec"], [])
        see_gates(c, "wilds-0_0", site, ["e"])
        maps.reveal_gates(c, "wilds-0_0", site)
        m = maps.load(c, "wilds")
        spec = m["places"]["wilds-1_0"]["spec"]
        check("a pin shapes the node when it shows: name, theme, axes", m["places"]["wilds-1_0"]["name"] == "Skull Gate" and spec["theme"] == "volcano"
              and spec["atlas"]["layout"] == "hub" and spec["atlas"]["hazard"] == "lava" and spec["atlas"]["air"] == "draft")
        check("a used pin is removed from gen", "1,0" not in m["gen"]["pins"])
        check("a pin on a node that shows is refused", "place already holds" in (err(lambda: maps.gen(c, "wilds", ["pin=1,0:theme=crypt"])) or ""))
        maps.gen(c, "wilds", ["pin=0,1:theme=crypt"])
        m = maps.place(c, "wilds", "story", ["from=wilds-0_0", "dir=s", "name=Story"])
        check("a place on the spot of a pin drops the pin and says so", m["places"]["story"]["at"] == [0, 2] and "0,1" not in maps.load(c, "wilds")["gen"]["pins"]
              and "dropped" in m["_note"])
        maps.gen(c, "wilds", ["mix=forest:1", "pin=-1,0:layout=glade"])
        check("a pin that fits the mix is accepted", "-1,0" in maps.load(c, "wilds")["gen"]["pins"])
        maps.gen(c, "wilds", ["mix=crypt:1"])  # the glade pin is now vetoed for the drawn theme
        site = crawl.generate(maps.load(c, "wilds")["places"]["wilds-0_0"]["spec"], [])
        see_gates(c, "wilds-0_0", site, ["w"])
        maps.reveal_gates(c, "wilds-0_0", site)
        node = maps.load(c, "wilds")["places"]["wilds-n1_0"]["spec"]["atlas"]
        check("a pin that the mix vetoed since falls back to a roll, no crash", node["layout"] != "glade")


def test_existing_places() -> None:
    print("map gen on a map with places")
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        maps.place(c, "wilds", "camp", ["name=Camp"])
        maps.place(c, "wilds", "gate", ["from=camp", "dir=e", "travel=1_day"])  # at [2, 0]: a story place on node (1, 0)
        m = maps.gen(c, "wilds", ["seed=5", "size=S"])
        check("the story place at the origin stays", m["places"]["camp"]["at"] == [0, 0] and "spec" not in m["places"]["camp"])
        check("no start place is added over it", not any(pid.endswith("-0_0") for pid in m["places"]))
        check("a story place has no gates: its four neighbours show", {p["at"][0] // 2 for p in m["places"].values()} >= {-1, 0, 1}
              and {"wilds-0_n1", "wilds-0_1", "wilds-n1_0"} <= set(m["places"]))
        check("the node under the story place is skipped", "wilds-1_0" not in m["places"] and m["places"]["gate"]["at"] == [2, 0])
        check("the routes of the shown neighbours start at the story place", all(r["a"] == "camp" and r["travel"] == "4 hours" for r in m["routes"] if r["b"].startswith("wilds-")))
        check("the old route of the story place is kept", {"a": "camp", "b": "gate", "travel": "1 day"} in m["routes"])
        before = json.dumps(m["places"], sort_keys=True)
        maps.gen(c, "wilds", ["mix=forest:1"])
        check("a second gen never rewrites a shown node", json.dumps(maps.load(c, "wilds")["places"], sort_keys=True) == before)
        check("gen on a map without the radius room (XS) shows only what fits", len(maps.gen(c, "tiny", ["size=XS"])["places"]) == 1)


def test_reveal_and_sites() -> None:
    print("reveal on sight, lazy sites")
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        m = maps.gen(c, "wilds", ["seed=11", "size=M", "mix=crypt:1"])
        spec = m["places"]["wilds-0_0"]["spec"]
        check("a place carries no site until it is entered", crawl.load(c, "wilds-0_0") is None and maps.spec_of(maps.all_maps(c), "wilds-0_0") == spec)
        site = crawl.generate(spec, [])
        check("crawl.generate makes the region from the spec", site == atlas.gen_region(spec) and site["gates"])
        crawl.save(c, "wilds-0_0", site)
        check("a gate that is not seen shows nothing", maps.reveal_gates(c, "wilds-0_0", site) is None and len(maps.load(c, "wilds")["places"]) == 1)
        see_gates(c, "wilds-0_0", site, ["e", "n"])
        check("seen gates show their nodes and routes", maps.reveal_gates(c, "wilds-0_0", site) == "wilds"
              and set(maps.load(c, "wilds")["places"]) == {"wilds-0_0", "wilds-1_0", "wilds-0_n1"})
        m = maps.load(c, "wilds")
        route = next(r for r in m["routes"] if r["b"] == "wilds-1_0")
        check("a node shows known and not visited, with the map's travel time", m["places"]["wilds-1_0"]["known"] and not m["places"]["wilds-1_0"]["visited"]
              and route == {"a": "wilds-0_0", "b": "wilds-1_0", "travel": "4 hours"})
        check("the place has a spec and tier from its distance", m["places"]["wilds-1_0"]["spec"]["atlas"]["tier"] == 1 and m["places"]["wilds-1_0"]["at"] == [2, 0])
        check("showing again changes nothing", maps.reveal_gates(c, "wilds-0_0", site) is None)
        frozen = json.dumps(m["places"]["wilds-1_0"], sort_keys=True)
        maps.gen(c, "wilds", ["mix=forest:1", "seed=99"])
        see_gates(c, "wilds-0_0", site, ["s", "w"])
        maps.reveal_gates(c, "wilds-0_0", site)
        m = maps.load(c, "wilds")
        check("a changed mix or seed never changes a shown node", json.dumps(m["places"]["wilds-1_0"], sort_keys=True) == frozen)
        check("the new nodes follow the new mix", all(m["places"][p]["spec"]["theme"] == "forest" for p in ("wilds-0_1", "wilds-n1_0")))
        site2 = crawl.generate(m["places"]["wilds-1_0"]["spec"], [])
        crawl.save(c, "wilds-1_0", site2)
        west = next(g for g in site2["gates"] if g["dir"] == "w")
        see_gates(c, "wilds-1_0", site2, ["w"])
        maps.reveal_gates(c, "wilds-1_0", site2)
        check("a node seen from two sides keeps one place and gets the second route", sum(p["at"] == [0, 0] for p in maps.load(c, "wilds")["places"].values()) == 1
              and maps.route_between(maps.load(c, "wilds"), "wilds-1_0", "wilds-0_0") is not None and west)
        edge = maps.gen(c, "edge", ["size=XS", "seed=2"])
        s = crawl.generate(edge["places"]["edge-0_0"]["spec"], [])
        see_gates(c, "edge-0_0", s)
        maps.reveal_gates(c, "edge-0_0", s)
        e = maps.load(c, "edge")
        check("XS: the start region and its four neighbours, no more", set(e["places"]) == {"edge-0_0", "edge-1_0", "edge-0_n1", "edge-0_1", "edge-n1_0"})
        for pid in list(e["places"])[1:]:
            t = crawl.generate(e["places"][pid]["spec"], [])
            see_gates(c, pid, t)
            maps.reveal_gates(c, pid, t)
        check("the radius stops the world", len(maps.load(c, "edge")["places"]) == 5)
        # a story site in the map: no gates, nothing shows
        story = crawl.generate({"theme": "dungeon", "size": "small", "seed": 1}, [])
        check("a site with no atlas shows nothing", maps.reveal_gates(c, "wilds-0_0", {**story, "gates": []}) is None)
        check("walk stops on a gate", walk_stops_on_gate())


def walk_stops_on_gate() -> bool:
    spec = atlas.make_spec({"seed": 4, "mix": {"forest": 1}, "radius": 3, "tier_cap": 3, "pins": {}}, (0, 0))
    site = crawl.generate(spec, [])
    gate = site["gates"][0]
    dx, dy = atlas.DIRS[gate["dir"]]
    site["party"] = [gate["x"] - dx, gate["y"] - dy]
    site["seen"] = ["1" * len(site["grid"][0])] * len(site["grid"])
    result = crawl.walk(site, [(gate["x"], gate["y"])], roll=lambda n: 1)
    return result["stopped"] == "gate" and site["party"] == [gate["x"], gate["y"]]


def test_prompts() -> None:
    print("prompts")
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        m = maps.gen(c, "wilds", ["seed=5", "mix=crypt:1"])
        m["places"]["wilds-0_0"]["spec"]["atlas"].update(loot="hoard", inhabitants="undead", landmark="none", effective_tier=3)
        maps.save(c, "wilds", m)
        spec = m["places"]["wilds-0_0"]["spec"]
        site = crawl.generate(spec, [])
        wander = crawl.prompt_wander("wilds-0_0", site)
        check("the wander prompt has the tier, the inhabitants and the target CR", "Tier 3" in wander and "undead" in wander and "CR 4" in wander)
        check("the wander prompt names no XP", not re.search(r"\bxp\b|budget", wander.lower()))
        found = crawl.prompt_found("wilds-0_0", site, ["hoard"])
        check("the found prompt gives the loot roll values and leaves out --type", "--kind hoard --cr 6" in found and "leave out --type" in found)
        plain = crawl.generate({"theme": "dungeon", "size": "small", "seed": 2, "danger": "low"}, [{"id": "chest", "where": "far", "icon": "chest"}])
        check("a DM site prompt is as before", "Tier" not in crawl.prompt_wander("x", plain) and "loot roll" not in crawl.prompt_found("x", plain, ["chest"]))
        found_ids = " ".join(p for p in site["pois"] if site["pois"][p].get("loot"))
        check("the found prompt names only the POIs it is given", "secret-cache" not in found and bool(found_ids))
        maps.place(c, "wilds", "story", ["from=wilds-0_0", "dir=s"])
        mm = maps.load(c, "wilds")
        check("the travel prompt says @explore for a generated place", "`@explore wilds-0_0`" in maps.travel_prompt(mm, "story", "wilds-0_0") and "@scene" not in maps.travel_prompt(mm, "story", "wilds-0_0"))
        check("the travel prompt says @scene for a story place", "`@scene story`" in maps.travel_prompt(mm, "wilds-0_0", "story"))


def test_secrecy_api() -> None:
    print("secrecy: /api/map and /api/site")
    from stage.server import create_app

    with tempfile.TemporaryDirectory() as tmp:
        c = fixture_campaign(tmp)
        m = maps.gen(c, "wilds", ["seed=21", "size=M", "pin=0,1:name=Hidden_Keep,theme=crypt"])
        site = crawl.generate(m["places"]["wilds-0_0"]["spec"], [])
        crawl.save(c, "wilds-0_0", site)
        every = {atlas.place_id("wilds", (x, y)) for x in range(-3, 4) for y in range(-3, 4) if atlas.in_bounds((x, y), 3)}

        async def routes():
            app = create_app(None)
            stage = await app.state.table.start(c, ["cat"])
            stage.seats.claim(HOST_DEVICE, "aragorn", "Alex")
            stage.state["dm"] = {"status": "idle"}
            sent = []

            async def fake(text):
                sent.append(text)
            stage.submit = fake
            stage.state["explore"] = "wilds-0_0"
            stage.state["place"] = {"map": "wilds", "place": "wilds-0_0"}

            def clean(body, label):
                text = json.dumps(body)
                shown = set(maps.load(c, "wilds")["places"])  # the nodes that are written: the party has seen them
                leaks = [pid for pid in every - shown - {"wilds-0_0"} if pid in text] + [k for k in ("gen", "spec", "secrets", "atlas", "pins", "mix", "seed", "loot", "landmark") if f'"{k}"' in text]
                check(f"{label}: no unrevealed id, no pin name, no gen/spec/secret key", not leaks and "Hidden Keep" not in text, str(leaks))

            status, body = await api(app, "GET", "/api/map/wilds")
            check("the map has its start place", status == 200 and [p["id"] for p in body["places"]] == ["wilds-0_0"])
            clean(body, "the map at the start")
            status, body = await api(app, "GET", "/api/site/wilds-0_0")
            check("the site opens at the entrance", status == 200 and body["party"] == site["entrance"])
            unseen = sum(row.count(" ") for row in body["cells"])
            check("unseen cells are blank, and no gate or secret door shows before it is seen", unseen > 0 and body["gates"] == [])
            clean(body, "the site at the start")
            real = crawl.load(c, "wilds-0_0")
            secret_rooms = {(p["x"], p["y"]) for pid, p in real["pois"].items() if pid.startswith("secret-cache")}
            check("an unfound POI and a secret room are not in the view", all((p["x"], p["y"]) not in secret_rooms for p in body["pois"])
                  and all(body["cells"][s["y"]][s["x"]] in " #" for s in real["secrets"]))
            # walk toward an east gate: the walk reveals it when it comes into sight
            real = crawl.load(c, "wilds-0_0")
            gate = next(g for g in real["gates"] if g["dir"] == "e")
            real["party"] = [gate["x"] - 3, gate["y"]] if real["grid"][gate["y"]][gate["x"] - 3] != "#" else real["party"]
            see_gates(c, "wilds-0_0", real, ["e"])
            status, body = await api(app, "POST", "/api/site/wilds-0_0/move", {"dir": "up"})
            status, body = await api(app, "GET", "/api/site/wilds-0_0")
            check("a seen gate shows its place id", any(g["dir"] == "e" and g["to"] == "wilds-1_0" and g["map"] == "wilds" for g in body["gates"]) if status == 200 else False, str(body.get("gates")))
            check("only seen gates show", all(real["seen"][g["y"]][g["x"]] == "1" for g in body["gates"]) and len(body["gates"]) <= len(real["gates"]))
            clean(body, "the site with a seen gate")
            status, body = await api(app, "GET", "/api/map/wilds")
            ids = {p["id"] for p in body["places"]}
            check("the map shows the node behind the seen gate and no other", ids == {"wilds-0_0", "wilds-1_0"}, str(ids))
            clean(body, "the map after a reveal")
            status, body = await api(app, "POST", "/api/map/travel", {"map": "wilds", "to": "wilds-1_0"})
            check("the gate's travel confirm sends the travel prompt with @explore", status == 200 and sent and "`@explore wilds-1_0`" in sent[-1], str(sent[-1:]))
            status, body = await api(app, "POST", "/api/map/travel", {"map": "wilds", "to": "wilds-0_1"})
            check("a node that is not shown cannot be travelled to", status == 400)

        asyncio.run(routes())


def test_explore_makes_the_site() -> None:
    print("@explore makes the site on first entry")
    with tempfile.TemporaryDirectory() as tmp:
        c = fixture_campaign(tmp)
        maps.gen(c, "wilds", ["seed=8", "size=S"])
        beat_file = Path(tmp) / "beat.txt"
        beat_file.write_text("@explore wilds-0_0\n")
        check("there is no site yet", crawl.load(c, "wilds-0_0") is None)
        code = show_cmd._beat(c, str(beat_file))
        site = crawl.load(c, "wilds-0_0")
        check("the beat made the site from the place's spec and put the party in", code == 0 and site is not None and site["party"] == site["entrance"]
              and site["spec"] == maps.load(c, "wilds")["places"]["wilds-0_0"]["spec"])
        site["seen"] = ["1" * len(r) for r in site["grid"]]
        crawl.save(c, "wilds-0_0", site)
        site2 = crawl.load(c, "wilds-0_0")
        show_cmd._beat(c, str(beat_file))
        check("a second @explore keeps the layout", crawl.load(c, "wilds-0_0")["grid"] == site2["grid"])
        check("the place is visited", maps.load(c, "wilds")["places"]["wilds-0_0"]["visited"])
        beat_file.write_text("@explore nowhere\n")
        check("an unknown site still warns, not crashes", show_cmd._beat(c, str(beat_file)) == 0)


def main() -> int:
    test_gen_command()
    test_pins()
    test_existing_places()
    test_reveal_and_sites()
    test_prompts()
    test_secrecy_api()
    test_explore_makes_the_site()
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
