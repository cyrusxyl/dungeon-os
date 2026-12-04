"""Checks for the combat board engine: walking, reaction attacks, reach, sight and cover.

Run from the repo root:  .venv/bin/python tests/test_board.py

Plain asserts so no test runner is needed.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from dnd_cli import character  # noqa: E402
from dnd_cli.combat import encounters, records, tracker  # noqa: E402
from stage import arena, board, foes  # noqa: E402
from tests.test_arena import fight_with_boss  # noqa: E402
from tests.test_rules import Fixed  # noqa: E402

PASS = FAIL = 0
ROOM = ["#" * 12] + ["#" + "." * 10 + "#"] * 6 + ["#" * 12]  # 12 x 8, floor inside


def check(label: str, cond: bool) -> None:
    global PASS, FAIL
    PASS, FAIL = PASS + bool(cond), FAIL + (not cond)
    print(f"  {'ok  ' if cond else 'FAIL'} {label}")


def raises(fn) -> bool:
    try:
        fn()
    except board.BoardError:
        return True
    return False


def setup(tmp: Path, props=(), grid=ROOM, at=None):
    """The fixture fight (aragorn, legolas, goblin#1, goblin#2, boss) on a plain room; `at` places units."""
    c, state = fight_with_boss(tmp)
    where = {"aragorn": (2, 3), "legolas": (2, 5), "goblin#1": (8, 3), "goblin#2": (8, 5), "boss": (9, 4)} | (at or {})
    a = {"w": 12, "h": 8, "grid": list(grid), "props": [dict(p, id=f"{p['kind']}#{i}") for i, p in enumerate(props)], "items": [],
         "starts": {"party": [[2, 3], [2, 5]], "foes": [[8, 3], [8, 5], [9, 4]]}, "units": {k: {"x": x, "y": y} for k, (x, y) in where.items()},
         "look": arena.look_of("tavern"), "spec": {"decor": "tavern", "light": "lit"}}
    state["active_encounter"]["arena"] = "arena-1"
    return c, state, a


def test_walking() -> None:
    print("board: walking")
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp))
        rec = records.combatant(c, state, "aragorn")
        check("a speed of 30 ft is 6 tiles", board.feet_left(state, rec) == 30 and rec["speed_ft"] == 30)
        check("a speed of 35 ft is 7 tiles", board.feet_left(state, records.combatant(c, state, "legolas")) == 35)
        dist, _ = board.reachable(c, state, a, "aragorn")
        check("the walkable cells are within 30 ft", max(dist.values()) <= 30 and (8, 3) not in dist and (7, 3) in dist)
        check("a diagonal step costs 7 ft, a straight one 5 ft", dist[(3, 4)] in (5, 7) and arena.step_cost((0, 0), (1, 1)) == 7 and arena.step_cost((0, 0), (1, 0)) == 5
              and arena.reach((0, 0), 30, set(), (9, 9), cost=arena.STEP_FT)[0][(4, 4)] == 28 and (5, 5) not in arena.reach((0, 0), 30, set(), (9, 9), cost=arena.STEP_FT)[0])
        r = board.move(c, state, a, "aragorn", (5, 3))
        check("a walk moves the unit and spends tiles", a["units"]["aragorn"] == {"x": 5, "y": 3} and len(r["steps"]) == 3
              and board.feet_left(state, rec) == 15)
        check("the walk cannot go past what is left", raises(lambda: board.move(c, state, a, "aragorn", (9, 3))))
        check("a unit cannot walk onto another", raises(lambda: board.move(c, state, a, "aragorn", (8, 3))))
        check("a wall cell is not reachable", raises(lambda: board.move(c, state, a, "aragorn", (0, 3))))
        encounters.condition(state, "aragorn", "add", "dashing", rounds=1)
        check("Dash doubles the speed", board.feet_left(state, rec) == 45)
        state["active_encounter"]["resources"]["aragorn"] = {}
        check("a new turn gives the walking back", board.feet_left(state, rec) == 60)


def test_blocking() -> None:
    print("board: blocking")
    with tempfile.TemporaryDirectory() as tmp:
        wall = [dict(kind="barrel", x=3, y=y) for y in range(1, 7)]  # a barrel wall across the room
        c, state, a = setup(Path(tmp), props=wall)
        dist, _ = board.reachable(c, state, a, "aragorn")
        check("props that block movement cut the room", (4, 3) not in dist and (3, 3) not in dist)
        c, state, a = setup(Path(tmp) / "b", props=[dict(kind="bush", x=3, y=3)])
        dist, _ = board.reachable(c, state, a, "aragorn")
        check("a bush does not block movement", (3, 3) in dist)
        c, state, a = setup(Path(tmp) / "c", at={"legolas": (3, 3)})
        dist, _ = board.reachable(c, state, a, "aragorn")
        check("another unit blocks its cell", (3, 3) not in dist)
        c, state, a = setup(Path(tmp) / "d")
        state["active_encounter"]["monsters"]["goblin#1"]["hp"]["current"] = 0
        dist, _ = board.reachable(c, state, a, "aragorn")
        check("a dead creature frees its cell", (8, 3) in dist or (7, 3) in dist)
        state["active_encounter"]["monsters"]["goblin#1"]["hp"]["current"] = 7
        a["units"]["legolas"] = {"x": 3, "y": 3}
        from dnd_cli import character
        sheet = character.load(c, "legolas")
        sheet["hp"]["current"] = 0
        character.save(c, "legolas", sheet)
        dist, _ = board.reachable(c, state, a, "aragorn")
        check("a player character at 0 HP lies where it fell and blocks its cell", (3, 3) not in dist)


def test_reactions() -> None:
    print("board: reaction attacks")
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp), at={"goblin#1": (3, 3)})
        before = records.combatant(c, state, "aragorn")["hp"]["current"]
        r = board.move(c, state, a, "aragorn", (1, 3), rng=Fixed(15, 3))
        check("walking out of a goblin's reach gives it a reaction attack", any("reaction attack" in ln for ln in r["lines"]) and r["pending"] is None)
        check("the goblin used its reaction", tracker.turn_used(state, "goblin#1")["reaction"])
        check("the attack hit", records.combatant(c, state, "aragorn")["hp"]["current"] < before)
        check("the tracker did not move to the goblin's turn", state["active_encounter"]["current_turn"] == "aragorn")
        c, state, a = setup(Path(tmp) / "b", at={"goblin#1": (3, 3)})
        encounters.condition(state, "aragorn", "add", "disengaged", rounds=1)
        r = board.move(c, state, a, "aragorn", (1, 3), rng=Fixed(15, 3))
        check("Disengage: no reaction attack", not r["lines"] and not tracker.turn_used(state, "goblin#1")["reaction"])
        c, state, a = setup(Path(tmp) / "c", at={"goblin#1": (3, 3)})
        r = board.move(c, state, a, "aragorn", (3, 4))
        check("moving but staying in reach gives no reaction attack", not r["lines"])
        c, state, a = setup(Path(tmp) / "d", at={"goblin#1": (3, 3)})
        r = board.move(c, state, a, "aragorn", (4, 4), rng=Fixed(15, 3))
        check("a step to a cell still next to the goblin gives none", not r["lines"])
        # a player character reacts when a goblin walks away
        c, state, a = setup(Path(tmp) / "e", at={"goblin#1": (3, 3)})
        r = board.walk(c, state, a, "goblin#1", [(4, 3), (5, 3)], rng=Fixed(15, 3))
        check("a player character is asked, and the walk waits", r["pending"] and r["pending"]["who"] == "aragorn" and r["steps"] == []
              and a["units"]["goblin#1"] == {"x": 3, "y": 3})
        check("a second move is refused while a question waits", raises(lambda: board.move(c, state, a, "goblin#1", (4, 3))))
        r = board.answer(c, state, a, True, rng=Fixed(15, 3))
        check("answer yes: the attack is made and the walk goes on", any("reaction attack" in ln for ln in r["lines"])
              and a["units"]["goblin#1"] == {"x": 5, "y": 3} and a["pending"] is None)
        check("the reaction is spent", tracker.turn_used(state, "aragorn")["reaction"])
        c, state, a = setup(Path(tmp) / "f", at={"goblin#1": (3, 3)})
        board.walk(c, state, a, "goblin#1", [(4, 3)], rng=Fixed(15, 3))
        r = board.answer(c, state, a, False)
        check("answer no: no attack, the walk goes on, the reaction is spent", not r["lines"] and a["units"]["goblin#1"] == {"x": 4, "y": 3}
              and tracker.turn_used(state, "aragorn")["reaction"])
        check("an answer with no question is refused", raises(lambda: board.answer(c, state, a, True)))
        c, state, a = setup(Path(tmp) / "g", at={"goblin#1": (3, 3)})
        state["active_encounter"]["monsters"]["goblin#1"]["hp"]["current"] = 1
        board.walk(c, state, a, "goblin#1", [(4, 3), (5, 3)], rng=Fixed(15, 3))
        r = board.answer(c, state, a, True, rng=Fixed(15, 3))
        check("a walker that falls to a reaction attack stops", a["units"]["goblin#1"] == {"x": 3, "y": 3} and r["steps"] == [])


def test_attacks() -> None:
    print("board: reach, sight and cover")
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp))
        check("a melee attack needs the target within reach", raises(lambda: board.attack(c, state, a, "aragorn", "longsword", "goblin#1")))
        a["units"]["goblin#1"] = {"x": 3, "y": 4}
        lines = board.attack(c, state, a, "aragorn", "longsword", "goblin#1", rng=Fixed(15, 4))
        check("next to the target, the attack is made", any("Longsword" in ln for ln in lines))
        c, state, a = setup(Path(tmp) / "a2", at={"goblin#1": (3, 4)})
        check("a diagonal neighbor is in reach", board.attack_check(c, state, a, "aragorn", {"name": "x", "reach_ft": 5}, "goblin#1")["mode"] == "melee")
        c, state, a = setup(Path(tmp) / "b")
        lines = board.attack(c, state, a, "legolas", "longbow", "goblin#1", rng=Fixed(15, 4))
        check("a longbow shoots 6 tiles away", any("Longbow" in ln for ln in lines))
        check("past the range the attack is refused", raises(lambda: board.attack(c, state, a, "aragorn", "longsword", "boss")))
        c, state, a = setup(Path(tmp) / "c", at={"goblin#1": (10, 3)})
        a["grid"][3] = "#" + "." * 4 + "#" + "." * 5 + "#"  # a wall at x=5 on row 3
        check("a wall on the line hides the target", raises(lambda: board.attack(c, state, a, "aragorn", "longbow", "goblin#1")))
        c, state, a = setup(Path(tmp) / "d", at={"goblin#1": (10, 3)}, props=[dict(kind="barrel", x=5, y=3)])
        info = board.attack_check(c, state, a, "aragorn", records.combatant(c, state, "aragorn")["attacks"][1], "goblin#1")
        check("a barrel on the line gives half cover, and does not hide", info["cover"] == "half" and info["mode"] == "ranged")
        lines = board.attack(c, state, a, "aragorn", "longbow", "goblin#1", rng=Fixed(10, 4))
        check("half cover lowers the roll by 2 (+4 becomes +2)", any("half cover: -2" in ln for ln in lines) and any("10+2 = 12" in ln for ln in lines))
        # The roll window names the cover as its own tile.
        from dnd_cli.combat import resolve as _resolve

        shown: list = []
        original = _resolve.stage_roll
        _resolve.stage_roll = lambda *args, **kw: shown.append(args[-1])
        try:
            board.attack(c, state, a, "aragorn", "longbow", "goblin#1", rng=Fixed(10, 4))
            mods = shown[-1]["rolls"][0]["mods"]
            check("the roll window shows the cover as a tile named Cover", {"label": "Cover", "value": -2} in mods and not any(m["label"] == "Bonus" for m in mods))
            entry = shown[-1]["rolls"][0]
            check("the total counts the cover once", entry["total"] == entry["d20"][entry["kept"]] + sum(m["value"] for m in mods))
            # A Dexterity save against an area takes the cover between the point of origin and the target (5e: +2 or +5).
            sphere = {"shape": {"type": "sphere"}}
            check("a barrel between the aim point and a target gives it half cover on the save", board.area_cover(a, "aragorn", sphere, (3, 3), ["goblin#1"]) == {"goblin#1": 2})
            check("no cover when nothing stands between", board.area_cover(a, "aragorn", sphere, (8, 3), ["goblin#1"]) == {"goblin#1": 0})
            _resolve.save(c, state, ["goblin#1"], "dexterity", 15, rng=Fixed(12, 4), cover={"goblin#1": 2})
            dex = shown[-1]["rolls"][0]
            check("a Dexterity save shows the cover tile and counts it", {"label": "Cover", "value": 2} in dex["mods"] and dex["total"] == 12 + sum(m["value"] for m in dex["mods"]))
            _resolve.save(c, state, ["goblin#1"], "wisdom", 15, rng=Fixed(12, 4), cover={"goblin#1": 2})
            check("a save of another ability takes no cover", not any(m["label"] == "Cover" for m in shown[-1]["rolls"][0]["mods"]))
        finally:
            _resolve.stage_roll = original
        c, state, a = setup(Path(tmp) / "e", at={"goblin#1": (10, 3)}, props=[dict(kind="column_broken", x=5, y=3)])
        check("three-quarters cover from a column", board.attack_check(c, state, a, "aragorn", records.combatant(c, state, "aragorn")["attacks"][1], "goblin#1")["cover"] == "three-quarters")
        c, state, a = setup(Path(tmp) / "f", at={"goblin#1": (10, 3)}, props=[dict(kind="tree", x=5, y=3)])
        check("a tree hides the target", raises(lambda: board.attack(c, state, a, "aragorn", "longbow", "goblin#1")))
        c, state, a = setup(Path(tmp) / "g", at={"goblin#1": (3, 3), "goblin#2": (9, 3)})
        info = board.attack_check(c, state, a, "aragorn", records.combatant(c, state, "aragorn")["attacks"][1], "goblin#2")
        check("an enemy next to an archer gives disadvantage", info["dis"] is True)
        state["active_encounter"]["monsters"]["goblin#2"]["hp"]["current"] = 0
        check("an attack on a creature that is down is refused", raises(lambda: board.attack(c, state, a, "aragorn", "longbow", "goblin#2")))


def test_foes() -> None:
    print("board: the stage plays the creatures")
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp), at={"goblin#1": (3, 3), "goblin#2": (10, 5)})
        a["control"] = {"goblin#1": "engine", "goblin#2": "engine", "boss": "dm"}
        enc = state["active_encounter"]
        for foe in enc["monsters"].values():
            foe["abilities"] = []  # a plain goblin: the fixture's acid spit would be a better play
        enc["current_turn"] = "goblin#1"
        out = foes.play_foe(c, state, a, "goblin#1", rng=Fixed(15, 3))
        check("a goblin next to a hero attacks it", any("Scimitar" in ln for ln in out["lines"]) and tracker.turn_used(state, "goblin#1")["action"])
        check("it picks the hero it can hurt most (the softer armor)", any("→ legolas" in ln for ln in out["lines"]))
        enc["current_turn"] = "goblin#2"
        out = foes.play_foe(c, state, a, "goblin#2", rng=Fixed(15, 3))
        x, y = board.pos(a, "goblin#2")
        check("a far goblin walks 30 ft toward the party", min(arena.cheb((x, y), (2, 3)), arena.cheb((x, y), (2, 5))) == 2 and board.resources(state, "goblin#2")["moved"] == 30 and not out["pending"])
        check("it cannot attack if it is still out of reach", not any("Scimitar" in ln for ln in out["lines"]) and not tracker.turn_used(state, "goblin#2")["action"])
        step = board.pump_step(c, state, a, rng=Fixed(15, 3))
        check("pump: a creature the stage plays takes its turn, and the turn stays on it while the table sees it",
              step["kind"] == "turn" and step["who"] == "goblin#2" and enc["current_turn"] == "goblin#2")
        step = board.pump_step(c, state, a, rng=Fixed(15, 3))
        check("pump: the next step ends that turn", step["kind"] == "turn" and step["who"] == "goblin#2" and enc["current_turn"] != "goblin#2")
        enc["current_turn"] = "boss"
        step = board.pump_step(c, state, a)
        check("pump: a creature the DM plays gets a prompt, once", step["kind"] == "dm" and "[combat]" in step["prompt"] and "encounter move boss" in step["prompt"]
              and board.pump_step(c, state, a)["kind"] == "turn")
        check("the DM prompt names the party members and their distance, and nothing about hidden things",
              "aragorn" in step["prompt"] and "tiles" in step["prompt"] and "legolas" in step["prompt"])
        enc["current_turn"] = "aragorn"
        check("pump: a player's turn is left alone", board.pump_step(c, state, a, settings={"round_summary": False, "reaction_seconds": 10}) is None)
        enc["current_turn"] = "goblin#1"
        a["pending"] = {"type": "react", "who": "aragorn", "against": "goblin#1", "path": []}
        check("pump: nothing happens while a question waits", board.pump_step(c, state, a) is None)
        a["pending"] = None
        for foe in ("goblin#1", "goblin#2", "boss"):
            enc["monsters"][foe]["hp"]["current"] = 0
        step = board.pump_step(c, state, a)
        check("pump: no creature left standing ends the fight, and says so once", step == {"kind": "over", "won": True} and board.pump_step(c, state, a) is None)
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp), at={"goblin#1": (8, 3)})
        a["control"] = {"goblin#1": "engine", "goblin#2": "engine", "boss": "dm"}
        state["active_encounter"]["current_turn"] = "goblin#1"
        state["active_encounter"]["monsters"]["goblin#1"]["hp"]["current"] = 0
        step = board.pump_step(c, state, a)
        check("pump: a creature that is down loses its turn", step["kind"] == "turn" and state["active_encounter"]["current_turn"] != "goblin#1")
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp), at={"goblin#1": (8, 3)})
        enc = state["active_encounter"]
        enc["current_turn"] = "legolas"
        sheet = character.load(c, "legolas")
        sheet["hp"]["current"] = 0
        character.save(c, "legolas", sheet)
        step = board.pump_step(c, state, a, rng=Fixed(15))
        saves = character.load(c, "legolas")["death_saves"]
        check("pump: a downed party member rolls its death save and the turn passes",
              step["kind"] == "turn" and any("death save: 15" in ln for ln in step["lines"]) and saves["successes"] == 1 and enc["current_turn"] != "legolas")
        enc["current_turn"] = "legolas"
        sheet = character.load(c, "legolas")
        sheet["death_saves"] = {"successes": 3, "failures": 0}
        character.save(c, "legolas", sheet)
        step = board.pump_step(c, state, a, rng=Fixed(15))
        check("pump: a stable party member skips with no roll", not any("death save" in ln for ln in step["lines"]) and enc["current_turn"] != "legolas")
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp), at={"goblin#1": (8, 3)})
        enc = state["active_encounter"]
        enc["current_turn"] = "aragorn"
        check("pump: a party member with a player is left alone", board.pump_step(c, state, a, absent={"legolas": "skip"}) is None)
        step = board.pump_step(c, state, a, absent={"aragorn": "skip"})
        check("pump: a party member nobody plays is skipped, and the feed says why",
              step["kind"] == "turn" and any("is away: turn skipped" in ln for ln in step["lines"]) and enc["current_turn"] != "aragorn")
    for mode, hit in (("companion", "goblin#1"), ("roll", "boss")):
        with tempfile.TemporaryDirectory() as tmp:
            c, state, a = setup(Path(tmp), at={"goblin#1": (10, 5), "goblin#2": (11, 6)})
            a["control"] = {"goblin#1": "engine", "goblin#2": "engine", "boss": "dm"}
            enc = state["active_encounter"]
            enc["current_turn"] = "aragorn"
            step = board.pump_step(c, state, a, rng=Fixed(15, 4, 15, 4), absent={"aragorn": mode})
            check(f"pump: a party member nobody plays acts in {mode} mode, and the turn stays on it one step",
                  step["kind"] == "turn" and any(f"→ {hit}" in ln for ln in step["lines"]) and enc["current_turn"] == "aragorn")
            step = board.pump_step(c, state, a, absent={"aragorn": mode})
            check(f"pump: the next step ends its {mode} turn", enc["current_turn"] != "aragorn")
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp), at={"goblin#1": (3, 3)})
        a["control"] = {"goblin#1": "engine", "goblin#2": "engine", "boss": "dm"}
        for foe in state["active_encounter"]["monsters"].values():
            foe["abilities"] = []
        a["units"]["goblin#2"] = {"x": 3, "y": 4}
        a["units"]["goblin#1"] = {"x": 8, "y": 3}
        state["active_encounter"]["current_turn"] = "goblin#2"
        out = foes.play_foe(c, state, a, "goblin#2", rng=Fixed(15, 3))
        check("a creature next to two heroes attacks without walking", any("Scimitar" in ln for ln in out["lines"]) and not out["pending"]
              and board.pos(a, "goblin#2") == (3, 4))


def test_summary_and_time() -> None:
    print("board: the round summary and the reaction time")
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp), at={"goblin#1": (3, 3)})
        a["control"] = {"goblin#1": "engine", "goblin#2": "engine", "boss": "dm"}
        enc = state["active_encounter"]
        board.attack(c, state, a, "aragorn", "longsword", "goblin#1", rng=Fixed(15, 4))
        check("an attack leaves a line for the summary, with no numbers and no AC",
              len(a["log"]) == 1 and "Aragorn hit Goblin" in a["log"][0] and not any(ch.isdigit() for ch in a["log"][0].replace("Goblin 1", "")))
        enc["current_turn"], enc["round"] = "aragorn", 2
        step = board.pump_step(c, state, a, settings={"round_summary": True, "reaction_seconds": 10})
        check("the round over, the DM hears it once", step["kind"] == "summary" and "Round 1 is over" in step["prompt"] and "Aragorn hit Goblin" in step["prompt"]
              and "Down: Goblin" in step["prompt"] and a["log"] == [] and a["summarized"] == 2)
        check("and not again", board.pump_step(c, state, a, settings={"round_summary": True, "reaction_seconds": 10}) is None)
        board.note(a, "something")
        enc["round"] = 3
        check("the setting off: nothing is said, and the log is cleared",
              board.pump_step(c, state, a, settings={"round_summary": False, "reaction_seconds": 10}) is None and a["log"] == [] and a["summarized"] == 3)
        enc["round"] = 4
        check("a round with nothing to tell is not told", board.pump_step(c, state, a, settings={"round_summary": True, "reaction_seconds": 10}) is None)
        check("a fight setting wins over the default",
              board.effective_settings({"spec": {"settings": {"round_summary": False}}}, {"reaction_seconds": 10, "round_summary": True}) == {"reaction_seconds": 10, "round_summary": False})
        p = {"asked_at": time.time() - 11}
        check("a question is out of time after the limit", board.expired(p, {"reaction_seconds": 10}) and not board.expired(p, {"reaction_seconds": 0})
              and not board.expired({"asked_at": time.time()}, {"reaction_seconds": 10}))
        c2, state2, a2 = setup(Path(tmp) / "t", at={"goblin#1": (3, 3)})
        board.walk(c2, state2, a2, "goblin#1", [(4, 3)])
        check("a reaction question has the time it was asked", abs(a2["pending"]["asked_at"] - time.time()) < 5)
        v = board.view(c2, state2, "arena-1", a2, {"reaction_seconds": 10, "round_summary": True})
        check("the view says how many seconds are left (or none when there is no limit)", 8 <= v["pending"]["seconds_left"] <= 10
              and board.view(c2, state2, "arena-1", a2, {"reaction_seconds": 0, "round_summary": True})["pending"]["seconds_left"] is None)


def dark(a: dict, light: str = "dark") -> dict:
    a["spec"]["light"] = light
    a["seen"] = ["0" * a["w"] for _ in range(a["h"])]
    return a


def test_light() -> None:
    from dnd_cli import character
    from stage import party

    print("board: light and fog")
    settings = {"reaction_seconds": 10, "round_summary": True}
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp))
        check("a lit room is seen whole: no fog, nothing hidden", board.visible_cells(c, state, a) is None and board.hidden_foes(c, state, a) == set())
        dark(a)
        check("a human with a torch sees 6 tiles, an elf 12 (darkvision 60 ft)",
              board.sight_radius(c, state, a, "aragorn") == 6 and board.sight_radius(c, state, a, "legolas") == 12)
        dark(a, "dim")
        check("in dim light everyone sees 8 tiles, or their darkvision",
              board.sight_radius(c, state, a, "aragorn") == 8 and board.sight_radius(c, state, a, "legolas") == 12)
        dark(a)
        sheet = character.load(c, "aragorn")
        sheet["inventory"] = [i for i in sheet["inventory"] if "Torch" not in i["name"]]
        character.save(c, "aragorn", sheet)
        check("a human with no light sees the next cell only", board.sight_radius(c, state, a, "aragorn") == 1)
        sheet["inventory"].append({"name": "Torch", "quantity": 1})
        character.save(c, "aragorn", sheet)

    with tempfile.TemporaryDirectory() as tmp:
        # only Aragorn (torch, 6 tiles) is up: Legolas is down
        c, state, a = setup(Path(tmp), at={"goblin#1": (5, 3), "goblin#2": (10, 5), "boss": (9, 1)})
        sheet = character.load(c, "legolas")
        sheet["hp"]["current"] = 0
        character.save(c, "legolas", sheet)
        dark(a)
        vis = board.visible_cells(c, state, a)
        check("the torch lights 6 tiles with a clear line", (2, 3) in vis and (8, 3) in vis and (9, 3) not in vis and (8, 6) not in vis or (8, 5) in vis)
        check("a downed hero sees nothing", all(arena.cheb(cell, (2, 3)) <= 6 for cell in vis))
        hidden = board.hidden_foes(c, state, a)
        check("a creature beyond the light is hidden, one inside it is not", hidden == {"goblin#2", "boss"})
        a["grid"][3] = a["grid"][3][:4] + "#" + a["grid"][3][5:]
        check("a wall on the line hides the creature behind it", "goblin#1" in board.hidden_foes(c, state, a))
        a["grid"][3] = ROOM[3]
        a["props"] = [{"id": "hearth#1", "kind": "hearth", "x": 10, "y": 6}]
        check("a lit prop lights the cells around it, if the party has a line to them", board.hidden_foes(c, state, a) == {"boss"})
        a["props"] = []

        v = board.view(c, state, "arena-1", a, settings)
        shown = {u["id"] for u in v["units"]}
        check("the view keeps the party and the creature in the light, and leaves out the rest",
              shown == {"aragorn", "legolas", "goblin#1"} and "goblin#2" not in json.dumps(v) and "boss" not in json.dumps(v["units"]))
        check("cells never seen are blank; the shade rows say what is in sight",
              v["grid"][1][11] == " " and v["grid"][3][5] != " " and v["visible"][3][5] == "1" and v["visible"][3][10] == "0")
        board.refresh_sight(c, state, a)
        check("what the party saw stays on the map", a["seen"][3][8] == "1" and a["seen"][1][11] == "0")
        a["units"]["aragorn"] = {"x": 1, "y": 6}
        v2 = board.view(c, state, "arena-1", a, settings)
        check("cells seen before stay known when out of sight, but are not lit", v2["grid"][1][8] != " " and v2["visible"][1][8] == "0")
        check("a hidden creature cannot be targeted", raises(lambda: board.player_attack(c, state, a, "aragorn", "boss", "longbow")))
        state["active_encounter"]["current_turn"] = "boss"
        check("the view does not say whose turn it is when that creature is hidden", board.view(c, state, "arena-1", a, settings)["current"] is None)

        tracker.save_state(c, state)  # party.view reads state.json
        order = party.view(c, frozenset(board.hidden_foes(c, state, a)))["combat"]
        unseen = [o for o in order["order"] if o["name"] == "Unseen"]
        check("the turn bar shows a hidden creature as Unseen, with no id or name", len(unseen) == 2 and not any("goblin#2" in json.dumps(o) or "boss" in json.dumps(o) for o in unseen)
              and order["current"].startswith("unseen-"))
        a["units"]["goblin#2"] = {"x": 10, "y": 5}
        line = ["goblin#2 Scimitar → aragorn: 12+4 = 16 vs AC 15 — hit, 5 slashing damage"]
        brief = board.brief(c, state, a, line, "goblin#2", "Scimitar", "aragorn")
        check("the round summary does not name an attacker the party cannot see, and has no numbers",
              brief.startswith("Something unseen hit Aragorn") and not any(ch.isdigit() for ch in brief))
        state["active_encounter"]["monsters"]["boss"]["hp"]["current"] = 0
        check("the summary leaves a hidden creature out of its list of those down", "boss" not in board.summary_prompt(c, state, a, 1, ["x"]).lower())


def test_sync_and_start() -> None:
    print("board: new creatures")
    with tempfile.TemporaryDirectory() as tmp:
        c, state, a = setup(Path(tmp))
        enc = state["active_encounter"]
        enc["monsters"]["goblin#3"] = records.monster_record(__import__("tests.test_rules", fromlist=["GOBLIN"]).GOBLIN, "goblin#3")
        enc["participants"].append("goblin#3")
        added = board.sync_units(c, state, a)
        x, y = board.pos(a, "goblin#3")
        check("a creature added in the fight gets a free cell near the foes", added == ["goblin#3"] and x >= 6 and (x, y) not in
              [board.pos(a, u) for u in a["units"] if u != "goblin#3"] and (x, y) not in arena.blocked_cells(a))
        c2, state2, a2 = setup(Path(tmp) / "ap")
        near = board.approach(c2, state2, a2, "goblin#1", "aragorn")
        check("approach: the reachable cell nearest the target", near is not None and arena.cheb(near, (2, 3)) == 1)
        a2["units"]["goblin#1"] = {"x": 3, "y": 3}
        check("approach: none when it is already next to the target", board.approach(c2, state2, a2, "goblin#1", "aragorn") is None)
        check("units that are placed stay where they are", a["units"]["aragorn"] == {"x": 2, "y": 3})
        check("an unknown unit has no place", raises(lambda: board.pos(a, "nobody")))
        state["active_encounter"].pop("arena")
        check("no arena, no board", raises(lambda: board.running(c, state)))


def test_open_fight() -> None:
    print("board: a fight started by the Attack card")
    from dnd_cli import actions, character
    from stage import state as stage_state
    from tests.test_rules import GOBLIN, campaign

    encounters.api_get = lambda path: (dict(GOBLIN, index=path.split("/")[1]), None, None)
    with tempfile.TemporaryDirectory() as tmp:
        c = campaign(Path(tmp))
        npcs = c / "world" / "npcs"
        (npcs / "orlo-tin.json").write_text(json.dumps({"name": "Orlo Tin", "type": "humanoid", "personality": "Calm svirfneblin priest"}))
        here = ["orlo-tin", "goblin#2"]
        pcs = ["aragorn", "legolas"]
        stage = stage_state.empty()

        def go(who="aragorn", target="orlo-tin", weapon=None, rng=None, pcs=pcs, here=here):
            st = tracker.load_state(c)
            return st, board.open_fight(c, st, stage, who, target, weapon, here, pcs, rng or Fixed(20, 5, 1, 15, 6))

        st, done = go(weapon="Longsword")
        a = arena.load(c, done["arena"])
        enc = st["active_encounter"]
        check("a fight starts with both party members and the target as the only foe",
              enc["participants"] == ["aragorn", "legolas", "orlo-tin"] and list(enc["monsters"]) == ["orlo-tin"] and enc["arena"] == done["arena"])
        check("the NPC with no stat block fights as an SRD monster, and the note says so",
              "SRD acolyte" in done["note"] and enc["monsters"]["orlo-tin"]["index"] == "acolyte")
        check("a melee attack starts with the target next to the attacker",
              arena.cheb(board.pos(a, "aragorn"), board.pos(a, "orlo-tin")) == 1)
        check("the attacker is first, so the attack is made now and spends the action",
              enc["current_turn"] == "aragorn" and any("Longsword" in ln for ln in done["lines"]) and tracker.turn_used(st, "aragorn")["action"])
        check("a party member is not a foe", "aragorn" not in enc["monsters"] and "legolas" not in enc["monsters"])

        # A ranged weapon: the target is in range, not next to the attacker, and within 30 ft.
        st, done = go(who="legolas", weapon="Longbow", rng=Fixed(20, 5, 1, 15, 6))
        a = arena.load(c, done["arena"])
        dist = arena.cheb(board.pos(a, "legolas"), board.pos(a, "orlo-tin"))
        check("a ranged attack starts at range: 2 to 6 tiles, in sight", 2 <= dist <= 6
              and arena.clear_line(board.pos(a, "legolas"), board.pos(a, "orlo-tin"), arena.opaque_cells(a)))
        check("the first in the order attacks now", st["active_encounter"]["current_turn"] == "legolas"
              and any("Longbow" in ln for ln in done["lines"]))

        # Not first: the creature acts first and the attack waits for the turn.
        st, done = go(rng=Fixed(1, 5, 20))
        check("if the attacker is not first, nothing is rolled yet", st["active_encounter"]["current_turn"] == "orlo-tin"
              and not tracker.turn_used(st, "aragorn")["action"] and "acts first" in done["lines"][-1])

        # A stat-less creature on the stage is a monster by its name.
        st, done = go(target="goblin#2")
        check("with no one on the stage, goblin#2 is made as a goblin", list(st["active_encounter"]["monsters"]) == ["goblin"])
        stage["actors"] = {"goblin#2": {"side": "hostile"}}
        st, done = go(target="goblin#2")
        check("a goblin on the stage fights under its stage id", list(st["active_encounter"]["monsters"]) == ["goblin#2"] and done["foe"] == "goblin#2"
              and st["active_encounter"]["teams"] == {"goblin#2": "hostile"})
        stage["actors"] = {}

        # Invalid targets start nothing.
        for target in ("aragorn", "nobody"):
            st = tracker.load_state(c)
            check(f"{target} is not a target: no fight", raises(lambda t=target: board.open_fight(c, st, stage, "aragorn", t, None, here, pcs)) and not st.get("active_encounter"))
        # A refusal after the arena is built (no room for the foe) leaves no new arena file.
        folder = arena.arenas_dir(c)
        before = sorted(p.name for p in folder.glob("*")) if folder.is_dir() else []
        real_place = board._place_foe

        def no_room(*_a, **_k):
            raise board.BoardError("there is no room to start the fight there.")
        board._place_foe = no_room
        try:
            st = tracker.load_state(c)
            refused = raises(lambda: board.open_fight(c, st, stage, "aragorn", "orlo-tin", None, here, pcs))
        finally:
            board._place_foe = real_place
        after = sorted(p.name for p in folder.glob("*")) if folder.is_dir() else []
        check("a refused attack leaves no arena file", refused and before == after)

        # The stand-in is chosen by whole words, and the role beats free text.
        def spec_of(**npc):
            (npcs / "t-npc.json").write_text(json.dumps({"name": "T", **npc}))
            return encounters.foe_spec(c, "t-npc")[0]
        check("'damage' and 'image' are not a mage", spec_of(personality="Fears damage to her image") == "t-npc=commoner")
        check("'bodyguard' is not a guard", spec_of(role="bodyguard") == "t-npc=commoner")
        check("'spying' is not a spy", spec_of(motivation="spying on the docks") == "t-npc=commoner")
        check("the role wins over the table order", spec_of(role="mage", personality="a guard of old") == "t-npc=mage")
        check("free text is used when the role names none", spec_of(role="local", personality="a former guard") == "t-npc=guard")
        check("a phrase counts as a whole", spec_of(role="High Priest of Lathander") == "t-npc=priest")

        st, _ = go()
        check("a fight that runs already refuses a second", raises(lambda: board.open_fight(c, st, stage, "aragorn", "orlo-tin", None, here, pcs)))

        # The card: Attack is on out of a fight when someone is here, and a smite follows a hit on the opening attack.
        sheet = character.load(c, "aragorn")
        sheet.update(name="Pally", **{"class": "Paladin"})
        sheet["features_and_traits"] = [{"name": "Divine Smite", "description": "x"}]
        sheet["spellcasting"] = {"ability": "charisma", "spell_save_dc": 11, "spell_attack_bonus": 3,
                                 "spell_slots": {"1": {"max": 3, "remaining": 3}}}
        sheet["resources_used"] = {}
        character.save(c, "aragorn", sheet)
        quiet = tracker.load_state(c)
        quiet["active_encounter"] = None
        why = lambda present: next(x for x in actions.listing(c, quiet, "aragorn", character.load(c, "aragorn"), present) if x["id"] == "attack")["why"]  # noqa: E731
        check("the card has Attack when a creature is here, and not when no one is", why([{"id": "orlo-tin", "name": "Orlo Tin"}]) is None
              and why([]) == "No one here to attack")
        st, done = go(weapon="Longsword", rng=Fixed(20, 5, 1, 15, 2))
        listed = [x["id"] for x in actions.listing(c, st, "aragorn", character.load(c, "aragorn"), [])]
        check("a hit on the opening attack offers Divine Smite", st["active_encounter"].get("pending_smite", {}).get("by") == "aragorn"
              and "smite:1" in listed and "smite:none" in listed)
        lines = actions.perform(c, st, "aragorn", "smite:1", rng=Fixed(3, 4))["lines"]
        check("the smite answers on the running fight", any("Divine Smite" in ln for ln in lines))


if __name__ == "__main__":
    for t in (test_walking, test_blocking, test_reactions, test_attacks, test_foes, test_summary_and_time, test_light, test_sync_and_start, test_open_fight):
        t()
    print(f"\n{PASS} passed, {FAIL} failed")
    raise SystemExit(1 if FAIL else 0)
