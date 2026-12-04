"""Checks for the visual stage: beat parsing and the event log.

Run from the repo root:  .venv/bin/python tests/test_stage.py

Plain asserts so no test runner is needed.
"""

from __future__ import annotations

import asyncio
import io
import json
import time
import tempfile
from pathlib import Path

from dnd_cli.errors import RulesError
from stage import beat, state
from view.settings import build_dm_command

PASS = 0
FAIL = 0


def check(label: str, cond: bool) -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}")


def raises(fn, exc=beat.BeatError) -> bool:
    try:
        fn()
    except exc:
        return True
    return False


def fixture_campaign(tmp) -> Path:
    """A copy of the example campaign with its committed files (a test may have changed the checkout)."""
    import shutil
    import subprocess

    src = Path(__file__).parent / "fixtures" / "example-campaign"
    c = Path(tmp) / "camp"
    shutil.copytree(src, c, ignore=shutil.ignore_patterns("stage", ".cache"))
    for rel in subprocess.run(["git", "ls-files", "."], cwd=src, capture_output=True, text=True).stdout.split():
        got = subprocess.run(["git", "show", f"HEAD:./{rel}"], cwd=src, capture_output=True)
        if got.returncode == 0:
            (c / rel).write_bytes(got.stdout)
    return c


def test_parse() -> None:
    print("beat.parse")
    events = beat.parse(
        "@scene chapel-of-ilmater\n"
        "@enter sister-gareth right\n"
        "@narrate Candle smoke hangs\n"
        "under the low beams.\n"
        "\n"
        "@say[happy] sister-gareth What brings you here?\n"
        "@say goblin#2 Give us the coin!\n"
        "@choices Talk | Fight | Leave\n"
        "@exit sister-gareth\n"
        "@clear\n"
    )
    types = [e["type"] for e in events]
    check("all lines become events", types == ["scene", "enter", "narrate", "say", "say", "choices", "exit", "clear"])
    check("continuation joins the previous text", events[2]["text"] == "Candle smoke hangs under the low beams.")
    check("emotion is read when given", events[3]["emotion"] == "happy" and events[3]["text"] == "What brings you here?")
    check("emotion defaults to neutral", events[4]["emotion"] == "neutral" and events[4]["actor"] == "goblin#2")
    check("choices split on |", events[5]["options"] == ["Talk", "Fight", "Leave"])
    check("enter keeps position", events[1]["position"] == "right")
    check("a bare first line is narration", beat.parse("Rain falls.")[0] == {"type": "narrate", "text": "Rain falls."})
    check("narrate mood is read", beat.parse("@narrate[ominous] Dark.")[0] == {"type": "narrate", "text": "Dark.", "mood": "ominous"})
    check("no mood, no field", "mood" not in beat.parse("@narrate Dark.")[0])
    check("an emotion word is text, not emotion",
          beat.parse("@say toblen Happy to help.")[0] ==
          {"type": "say", "actor": "toblen", "emotion": "neutral", "text": "Happy to help."})
    check("say emotion is read", beat.parse("@say[angry] toblen Get out.")[0]["emotion"] == "angry")
    check("unknown emotion is an error", raises(lambda: beat.parse("@say[angery] toblen Get out.")))
    check("unknown mood is an error", raises(lambda: beat.parse("@narrate[angery] Dark.")))


def test_parse_errors() -> None:
    print("beat.parse errors")
    check("empty beat", raises(lambda: beat.parse("  \n")))
    check("unknown command", raises(lambda: beat.parse("@dance toblen")))
    check("say without text", raises(lambda: beat.parse("@say toblen")))
    check("bad id", raises(lambda: beat.parse("@enter Sister Gareth")))
    check("bad position", raises(lambda: beat.parse("@enter toblen upstairs")))
    check("unknown mood", raises(lambda: beat.parse("@narrate[spooky] Dark.")))
    check("empty mood", raises(lambda: beat.parse("@narrate[] Dark.")))
    check("one choice only", raises(lambda: beat.parse("@choices Leave")))


def test_append() -> None:
    print("beat.append")
    with tempfile.TemporaryDirectory() as tmp:
        campaign_dir = Path(tmp)
        beat.append(campaign_dir, beat.parse("@narrate One."))
        beat.append(campaign_dir, beat.parse("@narrate Two.\n@narrate Three."))
        lines = [json.loads(line) for line in beat.log_path(campaign_dir).read_text().splitlines()]
        check("appends one line per event", [e["text"] for e in lines] == ["One.", "Two.", "Three."])
        check("events of one call share a beat id", lines[1]["beat"] == lines[2]["beat"])


def test_state() -> None:
    print("state.apply")
    s = state.empty()
    for e in beat.parse(
        "@scene chapel\n@enter gareth right\n@say[angry] sireth Who are you?\n@choices A | B"
    ):
        s = state.apply(s, e)
    check("scene is set", s["scene"] == "chapel")
    check("enter keeps the given position", s["actors"]["gareth"]["position"] == "right")
    check("a speaker not on stage is put on a free spot", s["actors"]["sireth"]["position"] == "left")
    check("the speaker's emotion is kept", s["actors"]["sireth"]["emotion"] == "angry")
    check("choices are open", s["choices"]["options"] == ["A", "B"])
    s = state.apply(s, {"type": "narrate", "text": "Later."})
    check("a new story line closes the choices", s["choices"] is None)
    s = state.apply(s, {"type": "scene", "location": "street"})
    check("a new scene clears the actors", s["actors"] == {})
    s = state.apply(s, {"type": "dm_status", "status": "idle", "dm_text": "Beat shown."})
    check("DM text goes to the DM log, not the story log",
          s["dm_log"] == ["Beat shown."] and all(l.get("text") != "Beat shown." for l in s["log"]))
    check("seq counts every event", s["seq"] == 7)
    s = state.apply(state.empty(), {"type": "choices", "options": ["A", "B"]})
    s = state.apply(s, {"type": "await", "who": "all"})
    s = state.apply(s, {"type": "pc_say", "actor": "sireth", "text": "Hello."})
    check("pc_say is in the story log", s["log"][-1]["type"] == "pc_say" and s["log"][-1]["actor"] == "sireth")
    check("pc_say keeps choices and await", s["choices"] is not None and s["await"] == {"who": "all", "seq": 2})


def test_initial_prompt() -> None:
    print("build_dm_command initial_prompt")
    cmd = build_dm_command({"agent_framework": "claude", "model": "haiku"}, Path("/g"), "sid", initial_prompt="Start it's on")
    check("claude takes the prompt as a quoted positional argument", cmd[2].endswith("'Start it'\"'\"'s on'"))
    cmd = build_dm_command({"agent_framework": "agy", "model": ""}, Path("/g"), "sid", initial_prompt="Go")
    check("agy takes the prompt with -i", "-i Go" in cmd[2])


def _raises_actor(fn) -> bool:
    from stage import lpc

    try:
        fn()
    except lpc.ActorError:
        return True
    return False


def test_actors() -> None:
    print("lpc / actors")
    from stage import actors, lpc
    from stage.assets import LPC_DIR

    if not (LPC_DIR / "sheet_definitions").is_dir():
        print("  skip (LPC art not fetched; run uv run dungeon-os once)")
        return
    spec = actors.build("sireth", ["name=Sireth", "body=female", "skin=blue", "eyes=red", "elven", "robe:dark_gray", "hair_long:white"])
    for bad, want in [("tiara", "formal_tiara"), ("hat_formla", "hat_formal_crown")]:
        try:
            lpc._item(bad)
            check(f"{bad} resolves", bad == "tiara")
        except lpc.ActorError as e:
            check(f"unknown item {bad} suggests close names and a type", want in str(e) and "actor options hat" in str(e))
    try:
        lpc.validate({"items": ["hair_braid:platnum"]})
        check("a bad color is refused", False)
    except lpc.ActorError as e:
        check("a bad color names the closest first", "platnum: use platinum" in str(e))
    check("silver is an alias of platinum", lpc.validate({"items": ["hair_braid:silver"]}) is not None)
    check("build sets name and body", spec["name"] == "Sireth" and spec["body"] == "female")
    check("a known spec validates clean", lpc.validate(spec) == [])
    check("a look with no hair or headwear warns that it is bald",
          any("bald" in w for w in lpc.validate({"body": "female", "items": ["robe:dark_gray"]})))
    check("an item for the other sex is swapped for its twin",
          lpc.sex_fixed(["heads_human_male_elderly", "hair_long:white"], "female")[0] == "heads_human_female_elderly")
    notes = []
    check("a skin that does not fit the race is replaced, with a note",
          actors.build("x", ["race=drow", "skin=dark_green"], None, None, notes)["skin"] == "blue" and notes)
    check("'_' in a color matches a space", dict((i.id, c) for i, c in lpc.resolve(spec)[1])["robe"] == "dark gray")
    frame = lpc.render(spec, "down")
    check("render gives one 64x64 frame with pixels", frame.size == (64, 64) and frame.getbbox() is not None)
    check("portrait is 36x36", lpc.portrait(spec, "angry").size == (36, 36))
    check("an item for another body only warns", lpc.validate({"body": "male", "items": ["robe"]}) != [])
    try:
        lpc.validate({"body": "female", "items": ["robe:neon"]})
        check("a bad color raises", False)
    except lpc.ActorError:
        check("a bad color raises", True)
    check("later item of a type wins", lpc.normalize_items(["robe:white", "hair_bob", "robe:black"]) == ["robe:black", "hair_bob"])
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        check("goblin#2 falls back to the goblin preset", actors.load(d, "goblin#2")["name"] == "Goblin")
        actors.save(d, "goblin", {"name": "Snik", "body": "teen", "items": []})
        check("a campaign actor file beats the preset", actors.load(d, "goblin#2")["name"] == "Snik")
        check("an unknown kind has no look", actors.load(d, "stranger") is None)
    bad = [k for k, p in actors.presets().items() if lpc.validate(p)]
    check(f"every preset validates without warnings {bad}", not bad)
    root = Path(actors.ensure_dcss())
    stems = actors.dcss_monsters()
    missing = [k for k, v in actors.monster_aliases().items() if not (root / v).is_file() and v not in stems]
    check(f"every monster alias points at a tile {missing}", not missing)
    check("D&D names find a tile", all(actors.find_tile(n) for n in ["owlbear", "giant-spider", "dire-wolf", "mimic", "beholder", "young red dragon"]))
    check("size words are ignored", actors.find_tile("giant-spider") == actors.find_tile("spider"))
    from stage import creatures

    cat = creatures.catalog()
    check("every creature file exists", all((creatures.TILES_DIR / c["file"]).is_file() for c in cat.values()))
    check("every creature name points at a creature", all(v in cat for v in creatures.names().values()))
    ok = all(creatures.frame(creatures.PREFIX + cid, f).getbbox() for cid in cat for f in ("down", "up", "left", "right"))
    check("every creature draws in all four facings", ok)
    check("a left-facing creature is the right-facing one, flipped",
          list(creatures.frame("creature:lion", "left").getdata()) != list(creatures.frame("creature:lion", "right").getdata()))
    check("animals beat DCSS tiles of the same name", actors.find_tile("bear") == "creature:bear_grizzly")
    check("an animal is drawn at its size, in a square frame",
          actors._tile_frame({"tile": "creature:cow"}).size[0] == actors._tile_frame({"tile": "creature:cow"}).size[1] >= 64)
    check("a dragon has a bigger frame than a goblin",
          actors._tile_frame({"tile": actors.find_tile("dragon")}).width > actors._tile_frame({"tile": actors.find_tile("goblin")}).width)
    import io

    from PIL import Image

    portrait = Image.open(io.BytesIO(actors.png({"tile": actors.find_tile("dragon")}, "portrait")))
    check("the portrait of a huge monster stays one tile", max(portrait.size) <= 32)
    check("scale= is checked", all(_raises_actor(lambda v=v: actors.build("x", ["tile=ogre", f"scale={v}"])) for v in ("5", "huge")))
    check("scale= sets the size of a tile", actors.build("x", ["scale=2", "tile=goblin"])["scale"] == 2)
    check("a person is not matched to a monster", actors.find_tile("sister-gareth") is None)
    sizes = actors.sizes()
    bad = [k for k in sizes["stems"] if k not in stems and k not in creatures.catalog()]
    check(f"every size names a real tile {bad}", not bad)
    bad = [k for k in sizes["folders"] if k and not (root / "monster" / k).is_dir()]
    check(f"every size folder exists {bad}", not bad)
    check("every size is a known scale", all(v in actors.SCALES for v in (*sizes["stems"].values(), *sizes["folders"].values())))
    check("an alias never shadows a preset kind", not [k for k in actors.monster_aliases() if k in actors.presets()])
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        check("a preset kind with a size word gets no tile", actors.load(d, "young-goblin#1") is None)
        check("a beast with a size word gets a tile", (actors.load(d, "giant-spider#1") or {}).get("tile", "").endswith("spider.png"))


def test_scenes() -> None:
    print("scenes")
    from stage import scenes
    from stage.assets import TILES_DIR

    if not (TILES_DIR / "walls").is_dir():
        print("  skip (tiles not fetched; run uv run dungeon-os once)")
        return
    check("every template makes an isometric room", all(scenes.room({"template": name})["grid"] for name in scenes.catalog()["templates"]))
    cat = scenes.catalog()
    bad = []
    for name in cat["props"]:
        try:
            scenes.prop_image(name)
        except Exception as e:  # a bad sheet, path or rect
            bad.append(f"{name}: {e}")
    check(f"every prop loads {bad}", not bad)
    flat = [n for n, p in cat["props"].items() if "rect" in p and p["rect"][2] * p["rect"][3] == 0]
    check("no prop has an empty rect", not flat)
    empty = [n for n in cat["props"] if scenes.prop_image(n).getchannel("A").getbbox() is None]
    check(f"no prop is fully transparent {empty}", not empty)
    surfaces = [(s, c, r) for s in (*cat["floors"], *cat["grounds"]) for c in range(2) for r in range(2)]
    check("every floor and ground makes a tile", all(scenes.surface_tile(s, c, r).size == (scenes.T, scenes.T) for s, c, r in surfaces))
    check("every wall makes a tile", all(scenes._wall_tile(w, 1, 0, 9).size == (scenes.T, scenes.T * scenes.WALL_ROWS) for w in cat["walls"]))
    check("every mood renders, and the room carries it", all(scenes.room({"template": "street", "mood": m})["mood"] == m for m in cat["moods"]))
    from PIL import Image
    from stage import pose

    stand = [n for n, p in cat["props"].items() if p.get("stand")]
    off = []
    for n in stand:
        spec = {"template": "hall", "slots": {**{s: None for s in scenes.SLOTS}, "mid_center": n}}
        alpha = scenes.prop_image(n).getchannel("A")
        entry = scenes.stand_points(spec)[0]
        for sx, sy in entry["points"]:
            if not alpha.getpixel((sx, sy)):
                off.append(n)
        if (entry["x"], entry["y"]) != (7, 5):
            off.append(f"{n} cell")
    check(f"every stand point lies on opaque pixels of its prop {off}", not off)
    frame = Image.new("RGBA", (64, 64))
    frame.paste((200, 50, 50, 255), (22, 13, 42, 63))
    from stage import actors as _actors
    skill = (Path(__file__).resolve().parent.parent / "game" / ".claude" / "skills" / "stage" / "SKILL.md").read_text()
    missing = [n for n in stand if f"`{n}`" not in skill]
    check(f"the DM skill names every prop with a stand point {missing}", not missing)
    spec = {"body": "male", "skin": "light", "items": []}
    standing = Image.open(io.BytesIO(_actors.png(spec, "full", None, None, "right"))).convert("RGBA")
    seated = Image.open(io.BytesIO(_actors.png(spec, "full", None, None, "right", "sit"))).convert("RGBA")
    check("pose=sit draws a seated person, and a pose it does not know is standing",
          seated.tobytes() != standing.tobytes() and _actors.png(spec, "full", None, None, "right", "dance") == _actors.png(spec, "full", None, None, "right"))
    for facing in ("down", "up", "left", "right"):
        box = pose.sit(frame, facing).getchannel("A").getbbox()
        check(f"a seated actor facing {facing} is not taller than a standing one", box[3] <= 63 and box[1] == 13)
    skill = (Path(__file__).resolve().parent.parent / "game" / ".claude" / "skills" / "stage" / "SKILL.md").read_text()
    missing = [n for n in (*cat["templates"], *cat["moods"]) if f"`{n}`" not in skill]
    check(f"the DM skill names every template and mood {missing}", not missing)
    spec = scenes.build(["template=chapel", "mood=dusk", "wall_center=bust", "+barrel@back-right"], None)
    check("build keeps template, mood, slot and extra",
          spec["template"] == "chapel" and spec["mood"] == "dusk"
          and spec["slots"] == {"wall_center": "bust"} and spec["add"] == [["barrel", "back_right"]])
    spec = scenes.build(["back_left=none", "clear=add"], spec)
    check("a second build changes only what it names",
          spec["mood"] == "dusk" and spec["slots"]["back_left"] is None and spec["add"] == [])
    check("an emptied slot is gone from the resolved scene", scenes.resolve(spec)["slots"]["back_left"] is None)
    for bad, label in [(["template=palace"], "unknown template"), (["template=chapel", "wall=gold"], "unknown wall"),
                       (["template=chapel", "mood=spooky"], "unknown mood"), (["template=chapel", "+cow@back_left"], "unknown prop"),
                       (["template=chapel", "+barrel@upstairs"], "unknown zone"), (["mood=night"], "no template on a new scene")]:
        try:
            scenes.resolve(scenes.build(bad, None))
            check(f"{label} raises", False)
        except scenes.SceneError:
            check(f"{label} raises", True)
    try:
        scenes.resolve(scenes.build(["template=chapel", "+statue_of_ilmater@back_left"], None))
    except scenes.UnknownProp as e:
        check("an unknown prop names itself for the gap log", e.prop == "statue_of_ilmater")


def test_hook_allow() -> None:
    print("hook allows only dnd-cli and roll, in any shape")
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stage"))
    import hook

    ok = hook.allowed_command
    check("a plain dnd-cli command", ok("uv run dnd-cli check sireth stealth --dc 12"))
    check("a roll with a secret comment", ok("uv run roll 1d20+5 -v  # secret"))
    check("two commands joined with &&", ok("uv run dnd-cli attack a sword b && uv run dnd-cli encounter next"))
    check("a backslash line break", ok("uv run dnd-cli show beat \\\n  --text hi"))
    check("separate lines", ok("uv run dnd-cli state time +2h\nuv run roll 1d6"))
    check("quoted text with ; and && stays one argument", ok("uv run dnd-cli show beat --text 'Wait; run && hide'"))
    check("another program is refused", not ok("rm -rf /"))
    check("a second command that is not ours is refused", not ok("uv run dnd-cli get monsters/goblin; rm -rf /"))
    check("a pipe to another program is refused", not ok("uv run dnd-cli list monsters | sh"))
    check("a substitution is refused", not ok("uv run dnd-cli show beat --text $(id)") and not ok("uv run dnd-cli x `id`"))
    check("a redirect is refused", not ok("uv run dnd-cli list monsters > /etc/x") and not ok("uv run dnd-cli list monsters 2>&1"))
    check("a background job is refused", not ok("uv run dnd-cli list monsters & sleep 9"))
    check("another uv run is refused", not ok("uv run python -c 'print(1)'") and not ok("uv run --with evil dnd-cli x"))
    check("a variable prefix is refused", not ok("X=1 uv run dnd-cli list monsters"))
    check("an empty or broken command is refused", not ok("") and not ok("uv run dnd-cli 'open"))


def test_rolls() -> None:
    print("dice hook / roll state")
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stage"))
    import hook

    out = {"stdout": "Rolled: 2d6: [6, 4]\nAdding: 10 + 3 = 13\n13\n"}
    e = hook.roll_event({"tool_input": {"command": "uv run roll 2d6+3 -v"}, "tool_response": out})
    check("a roll gives expr, total and faces",
          e == {"type": "roll", "expr": "2d6+3", "total": 13, "dice": [{"die": "2d6", "faces": [6, 4]}]})
    check("a # secret roll stays behind the screen",
          hook.roll_event({"tool_input": {"command": "uv run roll 1d20 -v  # secret"}, "tool_response": out}) is None)
    check("other commands are not rolls", hook.roll_event({"tool_input": {"command": "ls"}, "tool_response": out}) is None)
    check("plain-text tool output works too",
          hook.roll_event({"tool_input": {"command": "uv run roll 1d20 -v"}, "tool_output": "Rolled: 1d20: [20]\n20"})["total"] == 20)
    s = state.apply(state.empty(), e)
    check("the state keeps the roll", s["rolls"][-1]["total"] == 13 and s["rolls"][-1]["seq"] == 1)
    for _ in range(state.ROLL_LIMIT + 2):
        s = state.apply(s, {**e, "detail": {"kind": "check"}})
    check("the roll queue is short and keeps the detail", len(s["rolls"]) == state.ROLL_LIMIT and s["rolls"][-1]["detail"] == {"kind": "check"})

    print("agy hook payloads")
    check("agy PreInvocation means busy", hook.from_agy("PreInvocation", {})[0] == "UserPromptSubmit")
    check("agy Stop stays Stop when idle", hook.from_agy("Stop", {"fullyIdle": True})[0] == "Stop")
    check("agy Stop is ignored while not idle", hook.from_agy("Stop", {"fullyIdle": False})[0] == "")
    name, data = hook.from_agy("PreToolUse", {"toolCall": {"name": "run_command", "args": {"CommandLine": "uv run dnd-cli scene set x"}}})
    check("agy run_command reads as a Bash command",
          name == "PreToolUse" and hook.activity_label(data["tool_name"], data["tool_input"]) == "Painting the scene")


def test_local_only() -> None:
    print("server: local browser tab only")
    from stage.server import request_allowed

    local = {"host": "127.0.0.1:8000"}
    check("same-origin websocket is allowed", request_allowed("websocket", "GET", {**local, "origin": "http://127.0.0.1:8000"}))
    check("a websocket from another site is refused", not request_allowed("websocket", "GET", {**local, "origin": "https://evil.example"}))
    check("a websocket from another local port is refused", not request_allowed("websocket", "GET", {**local, "origin": "http://127.0.0.1:9999"}))
    check("a JSON POST from the tab is allowed",
          request_allowed("http", "POST", {**local, "origin": "http://127.0.0.1:8000", "content-type": "application/json"}))
    check("a text/plain POST is refused", not request_allowed("http", "POST", {**local, "content-type": "text/plain"}))
    check("a foreign Host (DNS rebinding) is refused", not request_allowed("http", "GET", {"host": "evil.example:8000"}))
    check("a GET with no Origin (page load, image) is allowed", request_allowed("http", "GET", {"host": "localhost:8000"}))

    # A home server: the owner names the hosts the browser may use (--allow-host).
    import asyncio

    from stage.server import LOCAL_HOSTS, LocalOnly

    pi = frozenset(LOCAL_HOSTS) | {"192.168.1.217", "pi.example.ts.net"}
    home = {"host": "192.168.1.217:3842"}
    check("an allowed host is accepted", request_allowed("http", "GET", home, pi))
    check("an allowed host is not accepted by default", not request_allowed("http", "GET", home))
    check("an allowed host is matched in any case", request_allowed("http", "GET", {"host": "PI.example.ts.net"}, pi))
    check("same-origin websocket on an allowed host is accepted",
          request_allowed("websocket", "GET", {**home, "origin": "http://192.168.1.217:3842"}, pi))
    check("an Origin from another allowed host is refused",
          not request_allowed("websocket", "GET", {**home, "origin": "http://pi.example.ts.net:3842"}, pi))
    check("a foreign Host is still refused with allowed hosts", not request_allowed("http", "GET", {"host": "evil.example:3842"}, pi))


    from view import launch

    class Probe:
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def connect(self, addr): self.addr = addr
        def getsockname(self): return ("192.168.1.50", 5555)

    real_socket, real_name = launch.socket.socket, launch.socket.gethostname
    launch.socket.socket, launch.socket.gethostname = Probe, lambda: "pi4"
    try:
        check("--lan allows the address, the name and the .local name", launch.lan_hosts() == ["192.168.1.50", "pi4", "pi4.local"])

        def no_route(*a):
            raise OSError("no route")
        Probe.connect = no_route
        check("--lan without a network route still allows the names", launch.lan_hosts() == ["pi4", "pi4.local"])
    finally:
        launch.socket.socket, launch.socket.gethostname = real_socket, real_name

    async def run_middleware(hosts, host):
        seen = []

        async def inner(scope, receive, send):
            seen.append(True)

        async def send(msg):
            seen.append(msg.get("status"))

        scope = {"type": "http", "method": "GET", "headers": [(b"host", host.encode())]}
        await LocalOnly(inner, hosts)(scope, None, send)
        return seen

    check("the middleware passes an allowed host", asyncio.run(run_middleware(pi, "192.168.1.217:3842")) == [True])
    check("the middleware answers 403 to a foreign host", asyncio.run(run_middleware(pi, "evil.example:3842")) == [403, None])


def _site(theme="dungeon", pois=(("altar", "far", "altar"),), seed=7, danger="none"):
    from stage import crawl

    spec = {"theme": theme, "size": "small", "seed": seed, "danger": danger}
    return crawl.generate(spec, [{"id": i, "where": w, "icon": c} for i, w, c in pois])


def test_crawl() -> None:
    print("sites: generator, sight, walking")
    from stage import arena, crawl

    ok = True
    for theme in ("dungeon", "house", "cave"):
        for seed in range(25):
            site = _site(theme, (("a", "near", "chest"), ("b", "mid", "chest"), ("c", "far", "chest"), ("d", "entrance", "chest")), seed)
            grid = site["grid"]
            dist = crawl._flood(grid, tuple(site["entrance"]))
            floors = [(x, y) for y, r in enumerate(grid) for x, c in enumerate(r) if c in crawl.WALKABLE]
            ok &= all(c in dist for c in floors)
            ok &= all(grid[p["y"]][p["x"]] == crawl.FLOOR and (p["x"], p["y"]) in dist for p in site["pois"].values())
    check("every floor cell and POI can be reached, POIs never on a wall or door", ok)
    for theme in crawl.themes():
        _site(theme, (("a", "far", "chest"),), 1)
        assert crawl.atlas_png(theme)
    check("every theme makes a site and an atlas", True)
    check("every icon is a tile", all(crawl.icon_png(name) for name in crawl.data()["icons"]))
    check("every icon word points at an icon", all(v in crawl.data()["icons"] for v in crawl.data()["icon_words"].values()))
    check("the same seed gives the same layout", _site(seed=3)["grid"] == _site(seed=3)["grid"])
    site = _site(pois=(("near-thing", "near", "chest"), ("far-thing", "far", "chest")))
    area = lambda pid: site["area_of"][site["pois"][pid]["y"]][site["pois"][pid]["x"]]  # noqa: E731
    depth = lambda pid: site["areas"][area(pid)]["depth"]  # noqa: E731
    check("a far POI is deeper than a near one", depth("far-thing") > depth("near-thing"))

    site = _site()
    crawl.arrive(site)
    check("arrival puts the party at the entrance", site["party"] == site["entrance"])
    view = crawl.view("crypt", site)
    hidden = all(c == " " for row, srow in zip(view["cells"], site["seen"]) for c, s in zip(row, srow) if s == "0")
    check("the view has no unseen cell", hidden and any(c == " " for row in view["cells"] for c in row))
    check("the view has no unfound POI", view["pois"] == [] and "altar" not in json.dumps(view))
    check("the view has no layout secrets", not {"grid", "areas", "area_of", "spec"} & set(view))

    # Walk toward the altar along the true path: it is found and the walk stops there.
    altar = site["pois"]["altar"]
    dist = crawl._flood(site["grid"], (altar["x"], altar["y"]))
    path, cur = [], tuple(site["party"])
    while dist[cur]:
        cur = min((n for n in arena.around4(*cur, len(site["grid"][0]), len(site["grid"])) if n in dist), key=dist.get)
        path.append(cur)
    result = crawl.walk(site, path)
    check("a newly seen POI stops the walk", result["stopped"] == "poi" and result["pois"] == ["altar"]
          and len(result["path"]) < len(path))
    check("a found POI is in the view", [p["id"] for p in crawl.view("crypt", site)["pois"]] == ["altar"])
    check("the prompt names the found POI and how to resume",
          "altar" in crawl.prompt_found("crypt", site, ["altar"]) and "@explore crypt" in crawl.prompt_found("crypt", site, ["altar"]))
    check("walking into a wall is blocked", crawl.walk(site, [(0, 0)])["stopped"] == "blocked")
    check("a click path uses seen cells only", crawl.path_to(site, (altar["x"], altar["y"])) is not None
          or site["seen"][altar["y"]][altar["x"]] == "0")

    site = _site(pois=(), danger="high")
    crawl.arrive(site)
    grid = site["grid"]
    door = next((x, y) for y, r in enumerate(grid) for x, c in enumerate(r) if c == crawl.DOOR)
    d = crawl._flood(grid, door)
    path, cur = [], tuple(site["party"])
    while d[cur]:
        cur = min((n for n in arena.around4(*cur, len(grid[0]), len(grid)) if n in d), key=d.get)
        path.append(cur)
    result = crawl.walk(site, path, roll=lambda n: 1)
    check("walking into a closed door opens it", result["stopped"] is None and site["grid"][door[1]][door[0]] == crawl.OPEN)
    site2 = _site(pois=(), danger="high")
    crawl.arrive(site2)
    hits = []
    far = max(range(len(site2["areas"])), key=lambda i: site2["areas"][i]["depth"])
    target = (site2["areas"][far]["cx"], site2["areas"][far]["cy"])
    d = crawl._flood(site2["grid"], target)
    path, cur = [], tuple(site2["party"])
    while d[cur]:
        cur = min((n for n in arena.around4(*cur, len(site2["grid"][0]), len(site2["grid"])) if n in d), key=d.get)
        path.append(cur)
    result = crawl.walk(site2, path, roll=lambda n: hits.append(n) or 0)
    check("only first entry into a new area rolls (not the entrance area); a hit stops the walk",
          result["stopped"] == "wander" and hits == [3])

    is_actor = lambda k: k == "goblin"  # noqa: E731
    spec, new = crawl.build(["theme=crypt", "poi=goblin-camp@mid", "poi=old-well@near", "poi=thing@far:goblin"], None, is_actor)
    check("icons are guessed from the id", [p["icon"] for p in new] == ["goblin", "well", "goblin"])
    check("buildings default to no danger", crawl.build(["theme=house"], None, is_actor)[0]["danger"] == "none")
    for bad, label in [(["theme=moon"], "unknown theme"), (["theme=crypt", "poi=x@deep"], "bad depth"),
                       (["theme=crypt", "poi=x@far:dragonz"], "unknown icon"), (["size=small"], "no theme")]:
        try:
            crawl.build(bad, None, is_actor)
            check(f"{label} is refused", False)
        except crawl.SiteError:
            check(f"{label} is refused", True)
    try:
        crawl.build(["theme=cave"], spec, is_actor)
        check("a saved layout never changes", False)
    except crawl.SiteError:
        check("a saved layout never changes", True)


def test_maps() -> None:
    print("maps: places, reveals, travel")
    from stage import maps

    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        maps.place(c, "coast", "city", ["icon=city", "name=Big_City"])
        maps.place(c, "coast", "tower", ["from=city", "dir=n", "travel=2_days"])
        maps.place(c, "coast", "ruin", ["from=tower", "dir=e", "travel=1_day"])
        maps.place(c, "coast", "lair", ["from=city", "dir=e", "travel=3_days", "hidden=yes"])
        maps.place(c, "city", "inn", ["in=coast", "icon=tavern"])
        m = maps.load(c, "coast")
        check("dir= lays places out on a grid", m["places"]["tower"]["at"] == [0, -2])
        view = maps.view(m, "coast", "city")
        check("a hidden place is not in the view", "lair" not in json.dumps(view))
        check("the city map is inside its place", maps.load(c, "city")["in"] == "coast" and maps.load(c, "city")["name"] == "Big City")
        for args, label in [(("coast", "inn", []), "a place id on two maps"), (("coast", "x", ["from=city"]), "no dir"),
                            (("nope", "y", ["in=coast"]), "in= without a parent place")]:
            try:
                maps.place(c, *args)
                check(f"{label} is refused", False)
            except maps.MapError:
                check(f"{label} is refused", True)
        try:
            maps.place(c, "nope", "y", ["in=coast"])
        except maps.MapError as e:
            check("in= error says what in= is", "id of the parent map" in str(e) and "map place coast nope" in str(e))
        from dnd_cli.commands.map_cmd import _summary
        check("map show works on routes with no known key", "city - tower 2 days" in _summary("coast", maps.load(c, "coast"))
              and "city - lair 3 days hidden" in _summary("coast", maps.load(c, "coast")))
        maps.reveal(c, "coast", "lair")
        check("reveal shows the place and its route", "lair" in json.dumps(maps.view(maps.load(c, "coast"), "coast", None)))
        found = maps.all_maps(c)
        check("visit returns the map", maps.visit(c, found, "inn") == "city")
        place = {"map": "city", "place": "inn"}
        check("the level chain goes up", [l["id"] for l in maps.chain(found, None, place)] == ["city", "coast"])
        check("here on a parent map is the place that holds the party", maps.here(found, "coast", None, place) == "city")
        check("a site level sits on top of the chain", [l["id"] for l in maps.chain(found, "crypt", place)] == ["crypt", "city", "coast"])
        prompt = maps.travel_prompt(maps.load(c, "coast"), "city", "ruin")
        check("travel takes the known route and names the arrival scene",
              "Big City → Tower → Ruin" in prompt and "2 days, 1 day" in prompt and "@scene ruin" in prompt)


def run_beat(c: Path, text: str) -> tuple[str, str]:
    """Send beat text to `show beat` for campaign `c`. Result: (stdout, stderr)."""
    import contextlib
    import sys as _sys
    from dnd_cli.commands import show_cmd

    out, err = io.StringIO(), io.StringIO()
    _sys.stdin = io.StringIO(text)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            show_cmd.execute_beat(str(c), None)
    finally:
        _sys.stdin = _sys.__stdin__
    return out.getvalue(), err.getvalue()


def test_placement() -> None:
    print("the server places actors and keeps the cells")
    from stage import scenes
    from stage.server import Stage

    e = beat.parse("@enter guard near mid_center\n@enter clerk on back_center")
    check("@enter near a slot", e[0] == {"type": "enter", "actor": "guard", "near": "mid_center"} and raises(lambda: beat.parse("@enter x near nowhere")))
    s = state.apply(state.empty(), {"type": "scene", "location": "hall", "party": ["sireth"]})
    check("a scene brings actors with no cell: the server places them", "cell" not in s["actors"]["sireth"])
    check("@walk is gone: an old DM may write it, and it does nothing", beat.parse("@walk gareth patrol\n@narrate Hi.") == beat.parse("@narrate Hi."))
    old_walk = state.apply(state.apply(s, {"type": "enter", "actor": "gareth"}), {"type": "walk", "actor": "gareth", "walk": "wander"})
    check("an old walk event in a log changes nothing", "walk" not in old_walk["actors"]["gareth"])
    fallen = {**old_walk, "actors": {**old_walk["actors"], "gareth": {**old_walk["actors"]["gareth"], "down": True, "cell": [3, 3]}}}
    check("@enter stands a fallen actor up where it lay", "down" not in state.apply(fallen, {"type": "enter", "actor": "gareth"})["actors"]["gareth"]
          and state.apply(fallen, {"type": "enter", "actor": "gareth"})["actors"]["gareth"]["cell"] == [3, 3])
    placed = state.apply(s, {"type": "place", "scene": "hall", "cells": {"sireth": {"cell": [3, 4], "facing": "right"}, "gone": {"cell": [1, 1], "facing": "down"}}})
    check("a place event sets the cell and the facing, for actors on stage only",
          placed["actors"]["sireth"]["cell"] == [3, 4] and placed["actors"]["sireth"]["facing"] == "right" and "gone" not in placed["actors"])
    check("a place event for another scene is ignored", "cell" not in state.apply(s, {"type": "place", "scene": "road", "cells": {"sireth": {"cell": [3, 4], "facing": "down"}}})["actors"]["sireth"])
    check("the same room again keeps the cells", state.apply(placed, {"type": "scene", "location": "hall"})["actors"]["sireth"]["cell"] == [3, 4])
    check("a new room clears them", "cell" not in state.apply(placed, {"type": "scene", "location": "road", "party": ["sireth"]})["actors"]["sireth"])
    check("entering again to set a side does not move the actor", state.apply(placed, {"type": "enter", "actor": "sireth", "side": "ally"})["actors"]["sireth"]["cell"] == [3, 4])
    check("entering again with a new place places again", "cell" not in state.apply(placed, {"type": "enter", "actor": "sireth", "near": "back_center"})["actors"]["sireth"])

    with tempfile.TemporaryDirectory() as tmp:
        c = fixture_campaign(tmp)
        scenes.save(c, "hall", {"template": "tavern", "slots": {}, "add": [], "mood": "day", "shape": "h", "seed": 2})
        beat.append(c, [{"type": "scene", "location": "hall", "party": ["a", "b", "c"], "companions": [{"id": "ilvuur", "side": "ally"}]},
                        {"type": "enter", "actor": "goblin#1"}, {"type": "enter", "actor": "gareth"}])
        st = Stage(c, ["cat"])
        st.fold(st.read_new_events())
        st.settle()
        actors_now = st.state["actors"]
        check("settle gives every actor a cell and a facing", len(actors_now) == 6 and all("cell" in a and "facing" in a for a in actors_now.values()))
        before = {k: tuple(v["cell"]) for k, v in actors_now.items()}
        st.settle()
        check("settle again changes nothing and logs nothing new", {k: tuple(v["cell"]) for k, v in st.state["actors"].items()} == before
              and sum('"place"' in line for line in st.log_path.read_text().splitlines()) == 1)
        check("the live seq is the seq a replay of the log gives (the place event is folded once)", st.state["seq"] == state.replay(st.log_path)["seq"])
        later = Stage(c, ["cat"])
        later.fold(later.read_new_events())
        later.settle()
        check("a restart folds the same cells from the log", {k: tuple(v["cell"]) for k, v in later.state["actors"].items()} == before)
        beat.append(c, [{"type": "enter", "actor": "sister-gareth"}])
        st.fold(st.read_new_events())
        st.settle()
        check("a late actor is placed and the others stay", all(tuple(st.state["actors"][k]["cell"]) == v for k, v in before.items()) and "cell" in st.state["actors"]["sister-gareth"])
        check("the room of a scene with no look is a bare room", Stage(c, ["cat"]).room_of("nowhere")["grid"] == ["." * 14] * 11)
        hall = scenes.room(scenes.load(c, "hall"))
        empty = next(z for z in scenes.ZONES if not any(p["slot"] == z for p in hall["props"]))
        held = next(p["slot"] for p in hall["props"])
        _, err = run_beat(c, f"@scene hall\n@enter x near {empty}\n@enter y on {empty}\n@enter z near {held}")
        check("a slot that holds nothing is a warning for the DM, not a silent no-op", f"x near {empty}" in err and f"y on {empty}" in err)
        check("a slot that holds something is not warned about", f"z near {held}" not in err)
        check("a resent beat is still caught after a place event", beat.last_beat(st.log_path) != [])


def test_roster() -> None:
    print("companions, sides and props")

    e = beat.parse("@join ilvuur\n@join qorlia neutral\n@side ilvuur hostile\n@leave qorlia\n@scene hall -ilvuur -qorlia\n@enter ilvuur on back-right")
    check("@join defaults to ally", e[0] == {"type": "join", "actor": "ilvuur", "side": "ally"})
    check("@join takes a side", e[1]["side"] == "neutral")
    check("@side, @leave", e[2] == {"type": "side", "actor": "ilvuur", "side": "hostile"} and e[3] == {"type": "leave", "actor": "qorlia"})
    check("@scene lists who stays out", e[4] == {"type": "scene", "location": "hall", "without": ["ilvuur", "qorlia"]})
    check("@enter on a slot", e[5] == {"type": "enter", "actor": "ilvuur", "on": "back_right"})
    e = beat.parse("@enter guard hostile\n@enter x on back_center ally\n@enter y right neutral")
    check("@enter takes a side word", e[0]["side"] == "hostile" and e[1] == {"type": "enter", "actor": "x", "on": "back_center", "side": "ally"}
          and e[2]["position"] == "right" and e[2]["side"] == "neutral")
    check("a named enemy entered as hostile is red", state.apply(state.empty(), e[0])["actors"]["guard"]["side"] == "hostile")
    check("a speaker who is not on stage gets the side the event carries",
          state.apply(state.empty(), {"type": "say", "actor": "ilvuur", "text": "Hi", "side": "ally"})["actors"]["ilvuur"]["side"] == "ally")
    for bad, label in [("@join ilvuur party", "a companion is not party"), ("@side ilvuur", "@side needs a side"), ("@join", "@join needs an id"),
                       ("@enter x on nowhere", "unknown slot"), ("@enter x on", "on needs a slot"), ("@scene hall ilvuur", "scene word without a dash"),
                       ("@leave", "@leave needs an id")]:
        check(f"bad line: {label}", raises(lambda b=bad: beat.parse(b)))

    s = state.apply(state.empty(), {"type": "scene", "location": "hall", "party": ["sireth"],
                                    "companions": [{"id": "ilvuur", "side": "ally"}, {"id": "qorlia", "side": "neutral"}], "without": ["qorlia"]})
    check("a scene brings the party and the companions, minus those left out",
          {k: v["side"] for k, v in s["actors"].items()} == {"sireth": "party", "ilvuur": "ally"})
    check("a scene of the same room still sends out who the DM names",
          "ilvuur" not in state.apply(s, {"type": "scene", "location": "hall", "without": ["ilvuur"]})["actors"])
    s = state.apply(s, {"type": "enter", "actor": "goblin#1"})
    check("a kind of monster is hostile and a named one a bystander", s["actors"]["goblin#1"]["side"] == "hostile"
          and state.apply(s, {"type": "enter", "actor": "gareth"})["actors"]["gareth"]["side"] == "bystander")
    s = state.apply(s, {"type": "side", "actor": "ilvuur", "side": "hostile"})
    check("@side changes the ring", s["actors"]["ilvuur"]["side"] == "hostile")
    check("entering again keeps the side", state.apply(s, {"type": "enter", "actor": "ilvuur", "position": "left"})["actors"]["ilvuur"]["side"] == "hostile")
    check("@leave takes a companion off the stage", "ilvuur" not in state.apply(s, {"type": "leave", "actor": "ilvuur"})["actors"])
    s = state.apply(s, {"type": "enter", "actor": "arbiter", "on": "back_center"})
    check("@enter on keeps the slot", s["actors"]["arbiter"]["on"] == "back_center")

    run = run_beat

    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        (c / "state.json").write_text('{"party_members": ["sireth"]}')
        out, _ = run(c, "@join ilvuur\n@scene road\n@enter goblin#1")
        check("@join saves the roster in state.json", beat.companions(c) == [{"id": "ilvuur", "side": "ally"}])
        check("the beat prints who is on stage", "On stage: sireth (party), ilvuur (ally), goblin#1 (hostile)" in out)
        scene = next(json.loads(l) for l in beat.log_path(c).read_text().splitlines() if '"scene"' in l)
        check("the scene event carries the companions", scene["companions"] == [{"id": "ilvuur", "side": "ally"}] and scene["party"] == ["sireth"])
        out, _ = run(c, "@scene hall")
        check("the next scene brings the companion by itself", "sireth (party), ilvuur (ally)" in out and "goblin" not in out)
        out, err = run(c, "@scene cellar -ilvuur\n@exit goblin#1")
        check("@scene -<id> leaves a companion out", "ilvuur" not in out and beat.companions(c) == [{"id": "ilvuur", "side": "ally"}])
        check("an exit of someone who is not on stage warns", "goblin#1 is not on stage" in err)
        out, _ = run(c, "@scene cellar -ilvuur\n@say ilvuur Wait for me.")
        check("a companion left out who then speaks has the companion's ring", "ilvuur (ally)" in out)
        run(c, "@side ilvuur neutral\n@enter ilvuur on back_right")
        check("@side changes the roster", beat.companions(c) == [{"id": "ilvuur", "side": "neutral"}])
        from dnd_cli.combat import tracker

        tracker.save_state(c, tracker.load_state(c))
        check("the roster survives another command that saves state.json", beat.companions(c) == [{"id": "ilvuur", "side": "neutral"}])
        out, _ = run(c, "@leave ilvuur")
        check("@leave drops the companion for good", beat.companions(c) == [] and "ilvuur" not in out)
        run(c, "@scene attic")
        _, err = run(c, "@enter a#1\n@enter a#2\n@enter a#3\n@enter a#4\n@enter a#5\n@enter a#6\n@enter a#7\n@enter a#8\n@enter a#9\n@enter a#10\n@enter a#11\n@enter a#12")
        check("more than 12 actors warns", "13 actors are on stage" in err)


def test_explore_beat() -> None:
    print("@explore and map position")
    from dnd_cli.commands import show_cmd
    from stage import crawl, maps

    events = beat.parse("@explore crypt\n@explore crypt stairs-down")
    check("@explore parses", events == [{"type": "explore", "site": "crypt"}, {"type": "explore", "site": "crypt", "at": "stairs-down"}])
    s = state.empty()
    for e in [{"type": "scene", "location": "inn"}, {"type": "at", "map": "city", "place": "inn"}, {"type": "explore", "site": "crypt"}]:
        s = state.apply(s, e)
    check("the state knows the site and the place", s["explore"] == "crypt" and s["place"] == {"map": "city", "place": "inn"})
    check("@scene leaves the site", state.apply(s, {"type": "scene", "location": "x"})["explore"] is None)
    fight = state.apply(s, {"type": "arena", "arena": "arena-1"})
    check("@scene in a fight keeps the board", state.apply(fight, {"type": "scene", "location": "x"})["arena"] == "arena-1")
    check("arena_end ends the board", state.apply(state.apply(fight, {"type": "scene", "location": "x"}), {"type": "arena_end"})["arena"] is None)
    room = state.apply(state.apply(state.empty(), {"type": "scene", "location": "inn"}), {"type": "enter", "actor": "pc"})
    check("@scene of the same place keeps who is on stage",
          "pc" in state.apply(room, {"type": "scene", "location": "inn"})["actors"])
    check("@scene of a new place starts empty", not state.apply(room, {"type": "scene", "location": "road"})["actors"])

    import io
    import sys as _sys
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        maps.place(c, "city", "crypt", [])
        (c / "state.json").write_text('{"location": "somewhere"}')
        site = _site(pois=(("stairs-down", "far", "stairs-down"),))
        crawl.save(c, "crypt", site)
        _sys.stdin = io.StringIO("@explore crypt stairs-down\n")
        rc = show_cmd.execute_beat(str(c), None)
        _sys.stdin = _sys.__stdin__
        lines = [json.loads(l) for l in beat.log_path(c).read_text().splitlines()]
        site = crawl.load(c, "crypt")
        p = site["pois"]["stairs-down"]
        check("@explore <site> <poi> puts the party at the POI", rc == 0 and site["party"] == [p["x"], p["y"]])
        check("a site that is a place moves the map marker", lines[1]["type"] == "at" and lines[1]["place"] == "crypt")
        _sys.stdin = io.StringIO("@explore crypt stairs-down\n")
        show_cmd.execute_beat(str(c), None)
        _sys.stdin = _sys.__stdin__
        check("a resent beat is not shown twice", len(beat.log_path(c).read_text().splitlines()) == len(lines))
        check("state.json follows the map", json.loads((c / "state.json").read_text())["location"] == "Crypt, City")


def test_session_brief() -> None:
    print("session brief")
    from dnd_cli.commands.session_cmd import brief

    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        (c / "characters").mkdir()
        (c / "players").mkdir()
        (c / "state.json").write_text('{"location": "Inn"}')
        (c / "characters" / "aria.json").write_text('{"name": "Aria", "class": "Fighter", "level": 2, "hp": {"current": 5, "max": 12, "temp": 0}}')
        text = brief(c)
        check("the brief has state, party and HP", '"location":"Inn"' in text and "Aria" in text and "HP 5/12" in text)
        check("the brief says what to do when canon or the story bible is missing",
              "canon init" in text and "Campaign Story Bible" in text)


def test_cli_defaults_and_races() -> None:
    print("cli defaults, races")
    import os
    from dnd_cli.commands import canon_cmd, show_cmd
    from stage import actors

    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp) / "camp"
        (c / "stage").mkdir(parents=True)
        (c / "canon.json").write_text('{"last_session_written": 4}')
        os.environ["DUNGEON_STAGE_LOG"] = str(c / "stage" / "events.ndjson")
        try:
            check("a command without --campaign gets the stage campaign", show_cmd.stage_campaign_dir(None) == c)
            check("a canon session command without --session gets the current session",
                  canon_cmd._session({"last_session_written": 4}, None) == 5 and canon_cmd._session({}, None) == 1
                  and canon_cmd._session({"last_session_written": 4}, 2) == 2)
        finally:
            del os.environ["DUNGEON_STAGE_LOG"]
    drow = actors.build("x", ["race=drow", "eyes=green"], None)
    check("race= adds features; the DM's own settings win",
          drow["skin"] == "blue" and drow["eyes"] == "green" and "elven" in drow["items"])
    check("race heads follow the body", "heads_lizard_female" in actors.build("x", ["body=female"], None, "dragonborn")["items"])
    check("a sheet's race text maps to a race", actors.race_of("Drow (High Elf)") == "drow" and actors.race_of("Half-Elf") == "half-elf")


HOST_DEVICE = "host-device-0000000000"


async def call(app, method, target, body=None, device=HOST_DEVICE):
    """One request straight into the ASGI app (no httpx needed): (status, content type, bytes)."""
    path, _, query = target.partition("?")
    data = json.dumps(body).encode() if body is not None else b""
    headers = [(b"host", b"localhost"), (b"content-type", b"application/json")]
    if device:
        headers.append((b"x-device", device.encode()))
    scope = {"type": "http", "method": method, "path": path, "query_string": query.encode(), "headers": headers,
             "scheme": "http", "http_version": "1.1"}
    out = {"body": b""}
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            await asyncio.sleep(10)
        sent = True
        return {"type": "http.request", "body": data, "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            out["status"] = msg["status"]
            out["type"] = dict(msg["headers"]).get(b"content-type", b"").decode()
        else:
            out["body"] += msg.get("body", b"")
    await app(scope, receive, send)
    return out["status"], out["type"], out["body"]

async def api(app, method, target, body=None, device=HOST_DEVICE):
    status, _, raw = await call(app, method, target, body, device)
    return status, json.loads(raw)


def test_creator() -> None:
    print("creator: first prompt, snapshot, queue, routes")
    import asyncio
    import sys

    from stage import server
    from stage.server import Stage, create_app, stage_first_prompt

    sys.path.insert(0, str(Path(__file__).parent))
    import test_creation as tc

    def camp(tmp, config=None, story=False, sheets=()):
        c = Path(tmp) / f"c{len(list(Path(tmp).iterdir()))}"
        (c / "characters").mkdir(parents=True)
        (c / "config.json").write_text(json.dumps(config or {}))
        (c / "state.json").write_text("{}")
        if story:
            (c / "dm_story.md").write_text("secret")
        for i in sheets:
            (c / "characters" / f"{i}.json").write_text("{}")
        return c

    with tempfile.TemporaryDirectory() as tmp:
        world = stage_first_prompt(camp(tmp, {"pitch": "Dwarf miners", "party": "create"}))
        check("no story bible: new world, no beat, no characters, no name, World ready",
              "worldbuilding" in world and "Dwarf miners" in world and "Show no beat" in world
              and "Make no characters" in world and "player name" in world and 'World ready.' in world)
        pre = stage_first_prompt(camp(tmp, {"pitch": "Karlach and Wyll, level 7", "party": "premade"}))
        check("premade: world, then the characters from the pitch", "Karlach and Wyll" in pre and "character new" in pre
              and "level-up" in pre and "--asi" in pre and "actor set" in pre and "World ready" not in pre
              and "do not run `canon init`" in pre and "race=drow" in pre and "world/" in pre)
        check("the story exists, no sheets: wait on the creation screen",
              "creation screen" in stage_first_prompt(camp(tmp, {"party": "create"}, story=True)))
        check("the story exists, premade, no sheets: the normal prompt",
              "session brief" in stage_first_prompt(camp(tmp, {"party": "premade"}, story=True)))
        normal = stage_first_prompt(camp(tmp, {}, story=True, sheets=["a"]))
        check("the story and a sheet: the normal prompt", "session brief" in normal and "show beat" in normal)
        check("every prompt is one paragraph", all("\n" not in x for x in (world, pre, normal)))

        c = camp(tmp, {"party": "create"})
        st = Stage(c, ["cat"])
        snap = lambda: st.snapshot()["state"]
        check("no sheets: creating, party_mode create", snap()["creating"] is True and snap()["party_mode"] == "create")
        (c / "characters" / "a.json").write_text("{}")
        check("the first sheet does not close the creator", snap()["creating"] is True)
        st.close_creator()
        check("done: one prompt for the first party", snap()["creating"] is False and len(st.pending) == 1
              and "first beat" in st.pending.pop())
        check("a restart with a sheet: not creating", Stage(c, ["cat"]).snapshot()["state"]["creating"] is False)
        st.open_creator()
        check("opened: creating", snap()["creating"] is True)
        st.close_creator()
        check("no new character: no prompt", st.pending == [] and snap()["creating"] is False)
        (c / "characters" / "b.json").write_text("{}")
        st.open_creator()
        (c / "characters" / "c.json").write_text("{}")
        st.close_creator()
        check("a joiner: one prompt, new id only, level-up", len(st.pending) == 1 and "`c`" in st.pending[0]
              and "`b`" not in st.pending[0] and "level-up" in st.pending[0] and "\n" not in st.pending[0])
        c2 = camp(tmp, {"party": "create"})
        st2 = Stage(c2, ["cat"])
        (c2 / "characters" / "x.json").write_text("{}")
        st2.close_creator()
        check("first party: open the first scene", "first beat" in st2.pending[0] and "level-up" not in st2.pending[0])
        c3 = camp(tmp, {"party": "create"})
        (c3 / "stage" / "scenes").mkdir(parents=True)
        (c3 / "stage" / "scenes" / "old.json").write_text("{}")
        time.sleep(0.02)
        (c3 / "stage" / "scenes" / "start.json").write_text("{}")
        st3 = Stage(c3, ["cat"])
        (c3 / "characters" / "x.json").write_text("{}")
        st3.close_creator()
        st3.fold(st3.read_new_events())
        check("Begin shows the newest scene with the party at once",
              st3.state["scene"] == "start" and "x" in st3.state["actors"])
        st3.open_creator()
        (c3 / "characters" / "y.json").write_text("{}")
        before = st3.log_path.read_text()
        st3.close_creator()
        check("a joiner does not reset the scene", st3.log_path.read_text() == before)
        c4 = camp(tmp, {"party": "create"})
        st4 = Stage(c4, ["cat"])
        check("a new party is the first-party phase", st4.initial is True and st4.snapshot()["state"]["new_party"] is True)
        st4.open_creator("a" * 16)
        (c4 / "characters" / "p.json").write_text("{}")
        st4.open_creator("b" * 16)
        (c4 / "characters" / "q.json").write_text("{}")
        check("a second creator joins the phase without resetting what counts as new", st4.seen_ids == [] and st4.creators == {"a" * 16, "b" * 16})
        st4.leave_creator("a" * 16, False)
        st4.leave_creator("b" * 16, False)
        check("phones finishing do not start the adventure", st4.opened and not st4.pending)
        check("the host does, with one prompt naming both", st4.leave_creator("h" * 16, True) and len(st4.pending) == 1
              and "`p`" in st4.pending[0] and "`q`" in st4.pending[0])
        pm = Stage(camp(tmp, {"party": "premade"}), ["cat"])
        check("premade with no sheets: not creating", pm.snapshot()["state"]["creating"] is False
              and pm.snapshot()["state"]["party_mode"] == "premade")

        async def queue():
            q = Stage(camp(tmp), ["cat"])
            sent = []

            async def fake(text):
                sent.append(text)
                q.state["dm"] = {"status": "busy"}
            q.submit = fake
            q.pending = ["one", "two"]
            q.state["dm"] = {"status": "busy"}
            task = asyncio.ensure_future(q.tail())
            await asyncio.sleep(0.4)
            check("the queue waits while the DM is busy", sent == [])
            q.state["dm"] = {"status": "idle"}
            await asyncio.sleep(0.4)
            check("one prompt per idle, never two at once", sent == ["one"])
            q.state["dm"] = {"status": "idle"}
            await asyncio.sleep(0.4)
            task.cancel()
            check("the next prompt follows the next idle", sent == ["one", "two"] and q.pending == [])
        asyncio.run(queue())

        async def routes():
            saved = server.fetch
            try:
                server.fetch = lambda ep: (_ for _ in ()).throw(RulesError("down"))
                app = create_app(None)
                await app.state.table.start(camp(tmp, {"party": "create"}), ["cat"])
                status, r = await api(app, "GET", "/api/creation/options")
                check("options: 503 with the message when the API is down", status == 503 and "cannot be reached" in r["error"])
                await app.state.table.stop()
                server.fetch = tc.fetch
                c = camp(tmp, {"party": "create"})
                app = create_app(None)
                stage = await app.state.table.start(c, ["cat"])
                await api(app, "GET", "/api/me")  # the first device is the host
                status, r = await api(app, "GET", "/api/creation/options")
                check("options: served and memoized", status == 200 and r["classes"][0]["index"] == "fighter")
                look = {"race": "elf", "body": "female", "skin": "light", "eyes": "green", "hair": "hair_long:blonde"}
                body = {"player_name": "Cyrus", "name": "Lyra Moon", "race": "elf", "subrace": "", "class": "fighter",
                        "background": "acolyte", "background_skills": [], "scores": [15, 14, 13, 12, 10, 8],
                        "assign": ["str", "dex", "con", "int", "wis", "cha"], "bonus_abilities": [],
                        "skills": ["athletics", "survival"], "cantrips": [], "spells": [],
                        "equipment": ["longsword", "longsword", "shield", "explorers-pack"], "alignment": "Neutral Good",
                        "personality_traits": "Calm", "ideals": "Truth", "bonds": "Home", "flaws": "Proud",
                        "backstory": "Born far away.", "hooks": {"past": "the old mentor", "problem": "a debt"}, "look": look}
                post = lambda path, b: api(app, "POST", path, b)
                status, r = await post("/api/creation/character", body)
                check("character: id and lines", status == 200 and r["id"] == "lyra-moon"
                      and r["lines"][0].startswith("Lyra Moon: Elf Fighter 1") and len(r["lines"]) == 1)
                sheet = json.loads((c / "characters" / "lyra-moon.json").read_text())
                inv = {i["name"]: i["quantity"] for i in sheet["inventory"]}
                check("sheet: story fields, hooks, equipment quantity",
                      sheet["bonds"] == "Home" and sheet["backstory"] == "Born far away." and sheet["hooks"]["past"] == "the old mentor"
                      and inv["Longsword"] == 2)
                spec = json.loads((c / "stage" / "actors" / "lyra-moon.json").read_text())
                check("the look is saved: race, picks, class outfit",
                      spec["body"] == "female" and spec["eyes"] == "green" and "hair_long:blonde" in spec["items"]
                      and "elven" in spec["items"] and "chainmail" in spec["items"] and spec["name"] == "Lyra Moon")
                check("player file and party", (c / "players" / "cyrus.json").exists()
                      and "lyra-moon" in json.loads((c / "state.json").read_text())["party_members"])
                check("the stage hears about the look", "actor_updated" in (c / "stage" / "events.ndjson").read_text())
                status, r = await post("/api/creation/character", body)
                check("a second character of the same name gets -2", r["id"] == "lyra-moon-2")
                (c / "stage" / "actors" / "npc-zed.json").write_text('{"name": "Zed", "body": "male", "items": []}')
                status, r = await post("/api/creation/character", {**body, "name": "Npc Zed"})
                check("an id taken by an NPC look gets -2", status == 200 and r["id"] == "npc-zed-2")
                status, r = await post("/api/creation/character", {**body, "name": "Bad", "skills": ["athletics"]})
                check("a bad choice is 400 and writes nothing", status == 400 and "picks 2" in r["error"]
                      and not (c / "characters" / "bad.json").exists())
                status, r = await post("/api/creation/character", {**body, "name": "Hal", "race": "half-elf",
                                                                   "bonus_abilities": ["strength", "constitution"]})
                check("full-name bonus abilities work", status == 200)
                status, r = await post("/api/creation/character", {**body, "name": "Sam", "background": "sage",
                                                                   "background_bonus": ["con+2", "int+1"]})
                sam = json.loads((c / "characters" / "sam.json").read_text()) if status == 200 else {}
                check("a 2024 background: the list reaches build and replaces the race bonus",
                      status == 200 and sam["ability_scores"]["constitution"] == 15 and sam["ability_scores"]["dexterity"] == 14)
                status, r = await post("/api/creation/character", {**body, "name": "Sue", "background": "sage"})
                check("a 2024 background with no bonus is 400 and writes nothing",
                      status == 400 and "--background-bonus" in r["error"] and not (c / "characters" / "sue.json").exists())
                status, r = await post("/api/creation/character", {**body, "name": "Odd", "look": {**look, "race": "ent"}})
                check("a bad look is 400 and writes nothing", status == 400 and not (c / "characters" / "odd.json").exists())
                stage.seen_ids = []
                status, r = await post("/api/creation/done", {})
                check("done: creating false, one prompt", r == {"ok": True} and len(stage.pending) == 1
                      and "lyra-moon" in stage.pending[0])
                status, r = await post("/api/creation/open", {})
                check("open: creating true", r == {"ok": True} and stage.snapshot()["state"]["creating"] is True)
                q = "race=elf&body=female&skin=light&eyes=green&hair=hair_long:blonde&class=wizard"
                status, kind, png = await call(app, "GET", f"/asset/look.png?{q}")
                check("look preview is a PNG and saves nothing", status == 200 and png[:4] == b"\x89PNG"
                      and not (c / "stage" / "actors" / "preview.json").exists())
                check("look preview 404 for an unknown race", (await call(app, "GET", "/asset/look.png?race=ent"))[0] == 404)
                status, r = await api(app, "POST", "/api/game/start", {"new_name": "x", "party": "premade"})
                check("game start: premade needs a pitch", status == 400)
                await app.state.table.stop()
            finally:
                server.fetch = saved
        asyncio.run(routes())


def test_notices() -> None:
    print("inventory notices: only the owner, never on first sight")
    from dnd_cli import character, sheet
    from dnd_cli import item as items
    from stage.server import Stage

    with tempfile.TemporaryDirectory() as tmp:
        c = fixture_campaign(tmp)
        st = Stage(c, ["cat"])
        check("first sight sets the baseline and says nothing", st.inventory_notices() == [] and set(st.holdings) == {"aragorn", "legolas"})
        check("an unchanged sheet says nothing", st.inventory_notices() == [])
        sh = character.load(c, "legolas")
        items.add(sh, "Rope", 2)
        sheet.gold(sh, 15)
        character.save(c, "legolas", sh)
        got = st.inventory_notices()
        check("a gain names the item, the count and the gold", len(got) == 1 and got[0]["who"] == "legolas"
              and set(got[0]["lines"]) == {"+Rope ×2", "+15 gp"})
        time.sleep(0.02)  # notices compare file mtimes, and a fast save can land in the same clock tick
        sh = character.load(c, "legolas")
        items.remove(sh, "Rope", 1)
        character.save(c, "legolas", sh)
        check("a loss shows a minus", [n["lines"] for n in st.inventory_notices()] == [["−Rope"]])
        st.fold(got)
        st.seats.claim("a" * 16, "legolas", "Alex")
        st.seats.claim("b" * 16, "aragorn", "Sam")
        check("the owner's snapshot has the notice", st.snapshot("a" * 16)["state"]["notices"][0]["lines"] == got[0]["lines"])
        check("another player's snapshot does not", st.snapshot("b" * 16)["state"]["notices"] == [] and st.snapshot(None)["state"]["notices"] == [])


def test_seats() -> None:
    print("seats and host: who may do what")

    import asyncio

    from dnd_cli.combat import tracker
    from stage.seats import SeatError, Seats, sid
    from stage.server import create_app

    seats = Seats()
    check("no host at first", not seats.is_host("a" * 16))
    check("the first device to ask is the host", seats.ensure_host("a" * 16) and not seats.ensure_host("b" * 16))
    seats.claim("a" * 16, "aragorn", "Alex")
    check("a seat is taken", seats.owns("a" * 16, "aragorn") and not seats.owns("b" * 16, "aragorn"))
    check("a second device cannot take it", raises(lambda: seats.claim("b" * 16, "aragorn", "Sam"), SeatError))
    check("one device may hold two seats", seats.claim("a" * 16, "legolas") is None and seats.mine("a" * 16) == ["aragorn", "legolas"])
    check("a device cannot free another's seat", raises(lambda: seats.release("b" * 16, "aragorn"), SeatError))
    seats.claim("b" * 16, "gimli", "Sam")
    seats.release("a" * 16, "gimli")  # the host frees a seat
    check("the host frees any seat", "gimli" not in seats.owners)
    seats.set_away("a" * 16, "aragorn", True)
    check("away is kept, and cleared with the seat", seats.public()["seats"][0]["away"] is True)
    check("an away seat skips by default, and a seat with a player has no mode", seats.absent("aragorn") == "skip" and seats.absent("legolas") is None)
    seats.set_mode("a" * 16, "aragorn", "companion")
    check("the mode is kept per character, and shows in the seat list", seats.absent("aragorn") == "companion" and seats.public()["seats"][0]["mode"] == "companion")
    check("an unknown mode is refused", raises(lambda: seats.set_mode("a" * 16, "aragorn", "nap"), SeatError))
    check("only the owner or host sets the mode", raises(lambda: seats.set_mode("c" * 16, "aragorn", "roll"), SeatError))
    seats.release("a" * 16, "aragorn")
    check("a freed seat is not away", "aragorn" not in seats.away)
    check("the public view has no device token", "a" * 16 not in json.dumps(seats.public()) and sid("a" * 16) == seats.public()["host"])
    check("a wrong host code is refused", raises(lambda: seats.take_host("b" * 16, "WXYZ" if seats.code != "WXYZ" else "ABCD"), SeatError))
    old = seats.code
    seats.take_host("b" * 16, old.lower())
    check("the right code gives the host over, once", seats.is_host("b" * 16) and seats.code != old)

    import stage.seats as seats_module

    now = [1000.0]
    real_time, seats_module.time = seats_module.time, type("T", (), {"monotonic": staticmethod(lambda: now[0])})
    try:
        locked = Seats()
        locked.ensure_host("a" * 16)
        for _ in range(5):
            raises(lambda: locked.take_host("b" * 16, "????"), SeatError)
        good = locked.code
        check("five wrong codes lock the door, even for the right code", raises(lambda: locked.take_host("b" * 16, good), SeatError) and locked.is_host("a" * 16))
        now[0] += 61
        locked.take_host("b" * 16, good)
        check("the door opens again after a minute", locked.is_host("b" * 16))
    finally:
        seats_module.time = real_time

    with tempfile.TemporaryDirectory() as tmp:
        c = fixture_campaign(tmp)
        st = tracker.load_state(c)
        st["active_encounter"] = {"type": "combat", "round": 1, "participants": ["aragorn", "legolas"], "current_turn": "aragorn",
                                  "initiative_order": [{"name": "aragorn", "initiative": 15, "bonus": 1}, {"name": "legolas", "initiative": 5, "bonus": 3}],
                                  "conditions": {}, "monsters": {}}
        tracker.save_state(c, st)
        A, B, G = "device-alex-00000000", "device-sam-000000000", "device-guest-0000000"

        async def routes():
            app = create_app(None)
            stage = await app.state.table.start(c, ["cat"])
            sent = []

            async def fake(text):
                sent.append(text)
            stage.submit = fake
            stage.state["dm"] = {"status": "idle"}
            get = lambda path, d=A: api(app, "GET", path, device=d)

            def set_turn(cid):
                st = tracker.load_state(c)
                st["active_encounter"]["current_turn"] = cid
                tracker.save_state(c, st)
            post = lambda path, b, d=A: api(app, "POST", path, b, device=d)

            status, r = await api(app, "GET", "/api/me", device=None)
            check("no device id: refused", status == 403)
            status, r = await api(app, "GET", "/api/me", device="short")
            check("a bad device id: refused", status == 403)
            status, r = await get("/api/me")
            check("the first device is the host and sees the code", status == 200 and r["host"] and len(r["host_code"]) == 4)
            code = r["host_code"]
            status, r = await get("/api/me", B)
            check("the second device is a guest with no code", not r["host"] and r["host_code"] is None and r["sid"] == sid(B))
            check("the snapshot names the host by sid, not by token",
                  stage.snapshot()["state"]["host"] == sid(A) and A not in json.dumps(stage.snapshot()))

            status, r = await post("/api/action", {"who": "aragorn", "action": "dash"})
            check("no seat: no action", status == 403)
            status, r = await post("/api/seat/claim", {"who": "aragorn", "name": "Alex"})
            check("a seat is claimed", status == 200 and stage.seats.owns(A, "aragorn"))
            status, r = await post("/api/seat/claim", {"who": "aragorn", "name": "Sam"}, B)
            check("a taken seat is refused", status == 403 and "Alex" in r["error"])
            status, r = await post("/api/seat/claim", {"who": "../x"}, B)
            check("a seat for no character is 404", status == 404)
            status, r = await post("/api/action", {"who": "aragorn", "action": "dash"}, B)
            check("another player cannot act for the character", status == 403 and not sent)
            status, r = await post("/api/end-turn", {"who": "aragorn"}, B)
            check("another player cannot end the turn", status == 403)
            status, r = await post("/api/resource", {"who": "aragorn", "name": "Second Wind"}, B)
            check("another player cannot spend a resource", status == 403)
            status, r = await post("/api/effects", {"who": "aragorn", "from": "aragorn", "effect": "bless"}, B)
            check("another player cannot cast for the owner", status == 403)
            status, r = await post("/api/action", {"who": "aragorn", "action": "dash"})
            check("the owner acts", status == 200 and sent)

            status, r = await post("/api/input", {"text": "I open the door"}, G)
            check("a guest with no seat cannot talk to the DM", status == 403)
            sent.clear()
            await post("/api/input", {"text": "I open the door"})
            check("a player's line is tagged with player and character", sent == ["[Alex as Aragorn] I open the door"])

            def said() -> list[str]:
                path = beat.log_path(c)
                return [e["text"] for e in map(json.loads, path.read_text().splitlines()) if e.get("type") == "pc_say"] if path.exists() else []
            before = said()
            check("a plain action is not a spoken line", before == [])
            await post("/api/input", {"text": '"Hold the line!" I raise my shield'})
            check("only the quoted words are a spoken line", said() == ["Hold the line!"])
            await post("/api/input", {"text": "\u201cFor Gondor\u201d and \"now\""})
            check("curly and straight quotes both count", said()[1:] == ["For Gondor now"])
            await post("/api/input", {"text": 'Say "no" to the guard', "choice": True})
            check("a choice-button click is never a spoken line", len(said()) == 2)
            await post("/api/input", {"text": 'I whisper "the key is hidden"', "whisper": True})
            check("a whisper to the DM is never a spoken line", len(said()) == 2)
            await post("/api/input", {"text": 'End the session "now"', "as_host": True})
            check("a host line is never a spoken line", len(said()) == 2)
            stage.state["dm"] = {"status": "busy"}
            status, r = await post("/api/input", {"text": 'I say "hello"'})
            check("a line while the DM is busy is refused and not logged", status == 409 and len(said()) == 2)
            stage.state["dm"] = {"status": "idle"}
            await post("/api/input", {"text": 'I say "hello"'})
            check("a spoken line is logged once", said()[2:] == ["hello"])
            sent.clear()
            await post("/api/seat/claim", {"who": "legolas", "name": "Alex"})
            set_turn("legolas")
            status, r = await post("/api/input", {"text": "hi", "who": "gimli"})
            check("a line for a character that is not yours is refused", status == 403)
            status, r = await post("/api/input", {"text": "hi", "who": "legolas"})
            check("with two seats the player says which one", status == 200 and sent == ["[Alex as Legolas] hi"])
            set_turn("aragorn")
            status, r = await post("/api/input", {"text": 'I say "my turn"', "who": "legolas"})
            check("a line out of turn is refused and not logged", status == 409 and "my turn" not in said())
            await post("/api/seat/release", {"who": "legolas"})

            for path in ("/api/game/save", "/api/restart", "/api/game/quit"):
                status, r = await post(path, {}, B)
                check(f"a guest cannot use {path}", status == 403)
            status, r = await post("/api/game/start", {"campaign": "x"}, B)
            check("a guest cannot start another game", status == 403)
            status, r = await post("/api/settings", {"agent_framework": "claude"}, B)
            check("a guest cannot change settings", status == 403)
            import view.settings as vs
            real_path = vs.SETTINGS_PATH
            with tempfile.TemporaryDirectory() as tmp_settings:
                vs.SETTINGS_PATH = Path(tmp_settings) / "settings.json"
                try:
                    status, r = await post("/api/settings", {"voice": False, "voice_parts": {"npc": False}})
                    check("the host saves voice during a game", status == 200 and r["settings"]["voice"] is False
                          and r["settings"]["voice_parts"]["npc"] is False)
                    check("a voice-only save keeps framework and model",
                          r["settings"]["agent_framework"] == vs.DEFAULTS["agent_framework"] and r["settings"]["model"] == vs.DEFAULTS["model"])
                    status, r = await post("/api/settings", {"agent_framework": "claude", "model": "opus"})
                    check("the DM cannot change during a game", status == 409 and "End the session" in r["error"])
                    status, r = await post("/api/settings", {"model": "opus"})
                    check("the model cannot change during a game", status == 409)
                    check("a refused save changes nothing", vs.load_settings()["model"] == vs.DEFAULTS["model"])
                finally:
                    vs.SETTINGS_PATH = real_path
            status, r = await post("/api/campaign/delete", {"campaign": "x"}, B)
            check("a guest cannot delete a campaign", status == 403)
            status, r = await post("/api/game/load", {"campaign": "x", "save": "y"}, B)
            check("a guest cannot load a save", status == 403)
            status, r = await post("/api/creation/done", {}, B)
            check("a guest cannot close another's creator", status == 403)
            status, r = await post("/api/site/x/move", {"dir": "n"}, G)
            check("a guest with no seat cannot walk the party", status == 403)
            status, r = await post("/api/map/travel", {"map": "x", "to": "y"}, G)
            check("a guest with no seat cannot travel", status == 403)

            async def socket(path, device):
                """Open a websocket straight on the app; the messages the server sent."""
                sent_msgs = []
                inbox = [{"type": "websocket.connect"}]

                async def receive():
                    if inbox:
                        return inbox.pop(0)
                    return {"type": "websocket.disconnect", "code": 1000}

                async def send(msg):
                    sent_msgs.append(msg)
                scope = {"type": "websocket", "path": path, "query_string": f"d={device}".encode(), "scheme": "ws",
                         "headers": [(b"host", b"localhost")], "subprotocols": []}
                await app(scope, receive, send)
                return sent_msgs
            closed = [m for m in await socket("/ws/pty", B) if m["type"] == "websocket.close"]
            check("a guest's console socket is closed (1008)", closed and closed[0]["code"] == 1008)
            check("the host's console socket stays open", not [m for m in await socket("/ws/pty", A) if m["type"] == "websocket.close" and m.get("code") == 1008])
            status, r = await post("/api/host/claim", {"code": "ZZZZ" if code != "ZZZZ" else "AAAA"}, B)
            check("a wrong host code is refused", status == 403 and stage.seats.is_host(A))
            status, r = await post("/api/host/claim", {"code": code}, B)
            check("the table screen takes the host with the code", status == 200 and stage.seats.is_host(B) and not stage.seats.is_host(A))
            status, r = await post("/api/game/save", {}, A)
            check("the old host is a guest now", status == 403)
            status, r = await post("/api/seat/release", {"who": "aragorn"}, B)
            check("the new host frees a seat", status == 200 and not stage.seats.owns(A, "aragorn"))
            status, r = await post("/api/action", {"who": "aragorn", "action": "dash"}, B)
            check("the host has no seat by being host", status == 403)

            status, r = await post("/api/seat/claim", {"who": "aragorn", "name": "Sam"}, B)
            status, r = await post("/api/seat/away", {"who": "aragorn", "away": True}, G)
            check("only the owner or host sets away", status == 403)
            status, r = await post("/api/seat/away", {"who": "aragorn", "away": True}, B)
            check("away shows to everyone", status == 200 and stage.snapshot()["state"]["seats"][0]["away"] is True)
            status, r = await post("/api/seat/mode", {"who": "aragorn", "mode": "roll"}, G)
            check("only the owner or host sets the mode", status == 403)
            status, r = await post("/api/seat/mode", {"who": "aragorn", "mode": "roll"}, B)
            check("the mode shows to everyone", status == 200 and stage.snapshot()["state"]["seats"][0]["mode"] == "roll")
            status, r = await post("/api/creation/open", {}, B)
            check("the host opens the creator", status == 200 and stage.creators == {B} and stage.opened)
            status, r = await post("/api/creation/open", {}, A)
            check("a second device opens it too", status == 200 and stage.creators == {A, B})
            status, r = await post("/api/creation/done", {}, G)
            check("a device that is not creating cannot close it", status == 403)
            status, r = await post("/api/creation/done", {}, A)
            check("a joiner who leaves does not close it while another is creating", status == 200 and stage.opened and stage.creators == {B})
            status, r = await post("/api/creation/done", {}, B)
            check("the last creator closes a joiner phase", status == 200 and not stage.opened and not stage.creators)
            await post("/api/creation/open", {}, A)
            status, r = await post("/api/creation/done", {"force": True}, G)
            check("force is for the host only", status == 403 and stage.opened)
            status, r = await post("/api/creation/done", {"force": True}, B)
            check("the host closes a creator that a dead phone left open", status == 200 and not stage.opened and not stage.creators)

            # The first party: phones are creators, only the host starts the adventure.
            stage.opened, stage.initial = True, True
            stage.seen_ids = []
            await post("/api/creation/open", {}, A)
            await post("/api/creation/open", {}, G)
            snap = stage.snapshot(B)["state"]
            check("the snapshot lists the creators by sid and says it is the first party", snap["creators"] == sorted([sid(A), sid(G)]) and snap["new_party"] is True)
            await post("/api/creation/done", {}, A)
            await post("/api/creation/done", {}, G)
            check("in the first party, phones finishing do not start the adventure", stage.opened and not stage.creators)
            status, r = await post("/api/creation/done", {"force": True}, B)
            check("the host starts it", not stage.opened)
            stage.initial = False

            # What a seated device reads: the table follows the furthest.
            status, r = await post("/api/read", {"seq": 3}, G)
            check("a device with no seat cannot report a line", status == 403 and stage.shown_seq() is None)
            await post("/api/seat/claim", {"who": "legolas", "name": "Alex"}, A)
            await post("/api/read", {"seq": 4}, A)
            await post("/api/read", {"seq": 9}, B)  # B plays aragorn
            await post("/api/read", {"seq": 6}, A)
            check("the table shows the furthest line the seated devices read", stage.snapshot(G)["state"]["shown_seq"] == 9)
            await post("/api/seat/release", {"who": "aragorn"}, B)
            check("a device that gave up its seat no longer counts", stage.snapshot(G)["state"]["shown_seq"] == 6)
            await post("/api/seat/claim", {"who": "aragorn", "name": "Sam"}, B)
            status, r = await post("/api/read", {"seq": "x"}, A)
            check("a bad line number is refused", status == 400)
            await post("/api/seat/release", {"who": "legolas"}, A)

            sent.clear()
            await post("/api/input", {"text": "End the session now", "as_host": True}, B)
            check("a host control reaches the DM untagged", sent == ["End the session now"])
            sent.clear()
            await post("/api/input", {"text": "hello", "as_host": True}, A)
            check("a guest cannot send untagged lines", sent == [])
            await post("/api/seat/claim", {"who": "legolas", "name": "Alex"}, A)
            set_turn("legolas")
            await post("/api/input", {"text": "hello", "as_host": True}, A)
            check("as_host from a non-host stays tagged", sent == ["[Alex as Legolas] hello"])
            await app.state.table.stop()
        asyncio.run(routes())


def test_clean_line() -> None:
    print("a player's line cannot drive the DM terminal")
    from stage.server import clean_line

    check("plain text is kept", clean_line("I open the door.") == "I open the door.")
    check("white space collapses to one line", clean_line("a\n\tb   c\r\nd") == "a b c d")
    check("Ctrl-C and Esc do not reach the terminal", clean_line("hi\x03 there\x1b[2J") == "hi there [2J")
    check("DEL and the C1 range are removed", clean_line("a\x7fb\x9bc") == "a b c")
    check("accents and emoji are kept", clean_line("café \u2694") == "café \u2694")


def test_table_talk() -> None:
    print("several players: whispers, awaited answers, turn rules")
    import asyncio

    from dnd_cli.combat import tracker
    from stage.server import create_app

    check("@whisper parses and continues on the next line", beat.parse("@whisper cassara A key.\nIt bears your sigil.") == [
        {"type": "whisper", "who": "cassara", "text": "A key. It bears your sigil."}])
    check("@choices-for names the player character", beat.parse("@choices-for sireth Grab it | Leave it") == [
        {"type": "choices", "who": "sireth", "options": ["Grab it", "Leave it"]}])
    check("@await takes all or a character", [e["who"] for e in beat.parse("@await all\n@await sireth")] == ["all", "sireth"])
    check("bad table-talk lines are refused", all(raises(lambda t=t: beat.parse(t)) for t in (
        "@whisper cassara", "@whisper", "@choices-for sireth One", "@choices-for", "@await")))
    s = state.apply(state.empty(), {"type": "whisper", "who": "cassara", "text": "A key."})
    check("a whisper is private state, not log", s["private"] == [{"who": "cassara", "text": "A key.", "seq": 1}] and s["log"] == [])
    s = state.apply(s, {"type": "await", "who": "all"})
    check("an await survives a busy DM and a whisper", s["await"]["who"] == "all"
          and state.apply(s, {"type": "dm_status", "status": "busy"})["await"] is not None
          and state.apply(s, {"type": "whisper", "who": "x", "text": "y"})["await"] is not None)
    check("the DM's story, or the answers going out, end the await", all(state.apply(s, e)["await"] is None for e in (
        {"type": "narrate", "text": "x"}, {"type": "say", "actor": "a", "text": "x"}, {"type": "scene", "location": "x"}, {"type": "await_done"})))
    check("an await at the end of a beat stays", [state.apply(state.empty(), e) for e in beat.parse("@narrate Hi\n@await all")][-1]["await"] is not None
          and state.apply(state.apply(state.empty(), {"type": "narrate", "text": "Hi"}), {"type": "await", "who": "all"})["await"]["who"] == "all")
    check("targeted choices keep who", state.apply(state.empty(), {"type": "choices", "who": "sireth", "options": ["a", "b"]})["choices"]["who"] == "sireth")
    detail = {"kind": "attack", "title": "Scimitar", "subtitle": "Attack Roll · Goblin 1 → Aragorn", "target": {"label": "Armor Class", "value": 15},
              "rolls": [{"name": "Goblin 1", "total": 17, "outcome": "hit"}], "damage": [{"type": "slashing", "expr": "1d6+2", "faces": [3], "total": 5}]}
    f = state.apply(state.empty(), {"type": "roll", "expr": "x", "total": 17, "dice": [], "detail": detail})["feed"]
    check("an attack roll goes to the log with its hit and damage", f[0]["text"] == "Scimitar · Attack Roll · Goblin 1 → Aragorn: Goblin 1 17 (hit) vs Armor Class 15 — 5 slashing damage")
    f = state.apply(state.empty(), {"type": "roll", "expr": "2d6", "total": 7, "dice": []})["feed"]
    check("a plain roll goes to the log", f[0]["text"] == "Rolled 2d6: 7")
    f = state.apply(state.empty(), {"type": "feed", "text": "Initiative: A 12"})["feed"]
    check("a feed line goes to the log", f[0]["text"] == "Initiative: A 12" and len(f) == 1)
    hidden = {**detail, "target": None}
    check("a hidden target (a monster's AC or a hidden DC) is not in the log", "vs" not in state.roll_text({"type": "roll", "detail": hidden}))
    n = state.apply(state.empty(), {"type": "notice", "who": "cassara", "lines": ["+1 Rope"], "id": 5})
    check("a notice is private state, capped", n["notices"] == [{"who": "cassara", "lines": ["+1 Rope"], "id": 5}] and n["log"] == []
          and len(state.apply(n, {"type": "notice", "who": "x", "lines": [], "id": 6}) ["notices"]) == 2)

    with tempfile.TemporaryDirectory() as tmp:
        c = fixture_campaign(tmp)
        A, B, G = "device-alex-00000000", "device-sam-000000000", "device-guest-0000000"

        async def routes():
            app = create_app(None)
            stage = await app.state.table.start(c, ["cat"])
            sent = []

            async def fake(text):
                sent.append(text)
            stage.submit = fake
            post = lambda path, b, d=A: api(app, "POST", path, b, device=d)
            await api(app, "GET", "/api/me", device=A)  # A is the host
            stage.seats.claim(A, "aragorn", "Alex")
            stage.seats.claim(B, "legolas", "Sam")
            idle = lambda: stage.fold([{"type": "dm_status", "status": "idle"}])
            busy = lambda: stage.fold([{"type": "dm_status", "status": "busy"}])
            idle()

            stage.fold([{"type": "whisper", "who": "legolas", "text": "A key."},
                        {"type": "choices", "who": "legolas", "options": ["Take", "Leave"]},
                        {"type": "dm_status", "status": "idle", "dm_text": "secret DM notes"}])
            a, b, nobody = (stage.snapshot(d)["state"] for d in (A, B, None))
            check("a whisper reaches only its player", b["private"][0]["text"] == "A key." and a["private"] == [] and nobody["private"] == [])
            check("targeted choices reach only their player", b["choices"]["options"] == ["Take", "Leave"] and a["choices"] is None and nobody["choices"] is None)
            check("the DM's log reaches only the host", a["dm_log"] == ["secret DM notes"] and b["dm_log"] == [] and nobody["dm_log"] == [])
            check("the public log holds no whisper", all("key" not in json.dumps(x).lower() for x in (a["log"], b["log"])))

            stage.fold([{"type": "await", "who": "all"}])
            status, r = await post("/api/input", {"text": "I search"}, B)
            check("an answer is held while others are awaited", status == 200 and r.get("queued") and sent == [])
            aw = stage.snapshot(A)["state"]["awaiting"]
            check("everyone sees who answered, not what", aw == {"who": "all", "waiting": ["aragorn"], "answered": ["legolas"]}
                  and "I search" not in json.dumps(stage.snapshot(A)))
            await post("/api/input", {"text": "I guard"}, A)
            check("the last answer sends one prompt with both players", len(sent) == 1 and "answer together" in sent[0]
                  and "[Sam as Legolas] I search" in sent[0] and "[Alex as Aragorn] I guard" in sent[0] and not stage.intents)
            check("the await ends when the answers go out", stage.snapshot(A)["state"]["awaiting"] is None)
            busy()

            sent.clear(); idle()
            stage.fold([{"type": "await", "who": "all"}])
            await post("/api/input", {"text": "I wait"}, B)
            status, r = await post("/api/send-now", {}, G)
            check("a guest cannot force the answers", status == 403)
            status, r = await post("/api/send-now", {}, A)
            check("the host sends what was collected", status == 200 and len(sent) == 1 and "[Sam as Legolas] I wait" in sent[0] and "Alex" not in sent[0])
            idle()
            status, r = await post("/api/send-now", {}, A)
            check("nothing to send is refused", status == 409)

            sent.clear()
            stage.fold([{"type": "await", "who": "all"}])
            await post("/api/input", {"text": "I scout"}, B)
            await post("/api/seat/away", {"who": "aragorn", "away": True}, A)
            check("an away player is not awaited: the last answer goes out", len(sent) == 1 and "[Sam as Legolas] I scout" in sent[0]
                  and "Away, skip their turns: Aragorn" in sent[0])
            await post("/api/seat/away", {"who": "aragorn", "away": False}, A)
            busy(); idle()

            sent.clear()
            stage.fold([{"type": "await", "who": "all"}])
            await post("/api/input", {"text": "I hold"}, B)
            status, r = await post("/api/input", {"text": "psst", "whisper": True}, B)
            check("a whisper under an awaited round goes out, and keeps the answers held",
                  status == 200 and sent == ["[Sam as Legolas, private] psst"] and stage.intents == {"legolas": "I hold"})
            busy(); idle()
            check("the DM going busy and idle keeps the await and the held answer", stage.state["await"] is not None and stage.intents == {"legolas": "I hold"})
            sent.clear()
            await post("/api/input", {"text": "I guard"}, A)
            check("then the last answer sends both together", len(sent) == 1 and "I hold" in sent[0] and "I guard" in sent[0])
            stage.fold([{"type": "narrate", "text": "The door opens."}])
            idle()

            stage.seats.owners["aragorn"] = B  # solo: one device plays both characters
            sent.clear()
            stage.fold([{"type": "await", "who": "all"}])
            await post("/api/input", {"text": "we go in", "who": "legolas"}, B)
            check("one device with two seats answers once", len(sent) == 1 and "[Sam as Legolas] we go in" in sent[0]
                  and stage.snapshot(B)["state"]["awaiting"] is None)
            stage.seats.owners["aragorn"] = A
            stage.fold([{"type": "narrate", "text": "x"}])
            idle()

            stage.seats.claim(G, "gimli", "Gus")
            stage.fold([{"type": "await", "who": "gimli"}])
            stage.seats.release(G, "gimli")
            sent.clear()
            status, r = await post("/api/input", {"text": "free"}, B)
            check("an awaited character nobody plays locks no one out", status == 200 and sent == ["[Sam as Legolas] free"])
            stage.fold([{"type": "narrate", "text": "x"}])

            sent.clear()
            stage.fold([{"type": "await", "who": "aragorn"}])
            status, r = await post("/api/input", {"text": "me first"}, B)
            check("only the awaited player may answer", status == 409 and "waits for Aragorn" in r["error"] and sent == [])
            status, r = await post("/api/input", {"text": "psst", "whisper": True}, B)
            check("a whisper to the DM is always allowed", status == 200 and sent == ["[Sam as Legolas, private] psst"])
            status, r = await post("/api/input", {"text": "my answer"}, A)
            check("the awaited player answers at once, tagged", status == 200 and sent[-1] == "[Alex as Aragorn] my answer"
                  and stage.state["await"] is None)
            busy(); idle()

            stage.state["dm"] = {"status": "busy"}
            status, r = await post("/api/input", {"text": "now?"}, A)
            check("a busy DM refuses a line", status == 409)
            idle()

            st = tracker.load_state(c)
            st["active_encounter"] = {"type": "combat", "round": 1, "participants": ["aragorn", "legolas"], "current_turn": "aragorn",
                                      "initiative_order": [{"name": "aragorn", "initiative": 15, "bonus": 1}, {"name": "legolas", "initiative": 5, "bonus": 3}],
                                      "conditions": {}, "monsters": {}}
            tracker.save_state(c, st)
            sent.clear()
            status, r = await post("/api/input", {"text": "I shoot"}, B)
            check("in a combat only the player on turn may speak", status == 409 and "Aragorn's turn" in r["error"])
            status, r = await post("/api/input", {"text": "psst", "whisper": True}, B)
            check("but anyone may whisper to the DM", status == 200)
            status, r = await post("/api/input", {"text": "I swing"}, A)
            check("the player on turn speaks", status == 200 and sent[-1] == "[Alex as Aragorn] I swing")

            await post("/api/seat/away", {"who": "legolas", "away": True}, B)
            sent.clear()
            status, r = await post("/api/end-turn", {"who": "aragorn"}, A)
            check("an away player's turn is skipped", status == 200 and any("Legolas is away" in x for x in r["lines"])
                  and tracker.load_state(c)["active_encounter"]["current_turn"] == "aragorn" and "Away, skip their turns: Legolas" in sent[-1])
            await app.state.table.stop()
        asyncio.run(routes())


def test_activity() -> None:
    print("dm activity feed")
    import hook
    import io
    import os
    import sys as _sys
    label = hook.activity_label
    check("skills", label("Skill", {"skill": "worldbuilding"}) == "Studying the art of worldbuilding"
          and label("Skill", {"skill": "stage"}) == "Rehearsing the stagecraft"
          and label("Skill", {"skill": "character-creation"}) == "Opening the rulebooks"
          and label("Skill", {"skill": "combat"}) is None)
    check("files", label("Write", {"file_path": "/g/campaigns/x/dm_story.md"}) == "Writing the story bible"
          and label("Edit", {"file_path": "/g/campaigns/x/world/locations/A.md"}) == "Writing the lore"
          and label("Write", {"file_path": "/tmp/x.py"}) is None)
    for cmd, want in [
        ("uv run dnd-cli session brief 2>&1 | head -50", "Reading the campaign notes"),
        ('uv run dnd-cli canon add-villain "The Envoy" "Recruit"', "Casting the villains"),
        ('uv run dnd-cli canon add-clock "The Envoy" "Gate" 6', "Winding the villain clocks"),
        ('uv run dnd-cli canon add-fact DM "A seal"', "Pinning down the facts"),
        ('uv run dnd-cli canon touch-clock "Voss" "Leak"', "Pinning down the facts"),
        ("uv run dnd-cli scene set druid-clearing template=forest", "Painting the scene"),
        ("uv run dnd-cli map place underdark deepvale-settlement name=D", "Drawing the map"),
        ("uv run dnd-cli actor set minthara name=Minthara", "Dressing the cast"),
        ("uv run dnd-cli site set crypt theme=dungeon", "Digging the dungeon"),
        ("uv run dnd-cli character new minthara --player cyrus --campaign menzoberranzan", "Rolling up the party"),
        ("uv run dnd-cli character level-up minthara --campaign menzoberranzan", "Levelling the party"),
        ("uv run dnd-cli character show halsin", "Reading the character sheets"),
        ("uv run dnd-cli quest add x", "Weaving the plot threads"),
        ("uv run dnd-cli attack goblin", "Checking the rules"),
        ("uv run dnd-cli get races/elf --fields subraces", "Looking up the rules"),
        ("uv run dnd-cli search subraces --name drow", "Looking up the rules"),
        ("uv run dnd-cli session end --appeared x <<'EOF'", "Writing the session record"),
        ("dnd-cli state set location=x", None),
        ("uv run dnd-cli show beat <<'EOF'\n@scene x", None),
        ("uv run roll 1d20 -v", None),
        ("ls -la campaigns", None),
    ]:
        check(f"label: {cmd[:40]!r}", label("Bash", {"command": cmd}) == want)
    check("a label is short", all(len(v) <= 40 for v in list(hook.SKILLS.values()) + [x[1] for x in hook.CLI_LABELS]))

    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "events.ndjson"
        os.environ["DUNGEON_STAGE_LOG"] = str(log)
        try:
            for payload in [{"hook_event_name": "PreToolUse", "tool_name": "Skill", "tool_input": {"skill": "stage"}},
                            {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}}]:
                _sys.stdin = io.StringIO(json.dumps(payload))
                hook.main()
        finally:
            _sys.stdin = _sys.__stdin__
            del os.environ["DUNGEON_STAGE_LOG"]
        check("hook writes dm_activity, skips the trivial call",
              [json.loads(l) for l in log.read_text().splitlines()] == [{"type": "dm_activity", "text": "Rehearsing the stagecraft"}])

    s = state.empty()
    check("activity starts empty", s["activity"] == [])
    for t in ["a", "a", "b"]:
        s = state.apply(s, {"type": "dm_activity", "text": t})
    check("fold drops a consecutive duplicate", s["activity"] == ["a", "b"])
    for i in range(20):
        s = state.apply(s, {"type": "dm_activity", "text": str(i)})
    check("fold keeps the last 12", len(s["activity"]) == 12 and s["activity"][-1] == "19")
    check("busy keeps it", state.apply(s, {"type": "dm_status", "status": "busy"})["activity"] == s["activity"])
    check("idle clears it", state.apply(s, {"type": "dm_status", "status": "idle"})["activity"] == [])
    check("exited clears it", state.apply(s, {"type": "dm_status", "status": "exited"})["activity"] == [])


def test_party() -> None:
    print("the party comes with @scene")
    import io
    import sys as _sys
    from dnd_cli.commands import show_cmd

    def show(c: Path, text: str) -> list[dict]:
        time.sleep(0.01)  # a beat id is the millisecond: two beats in one tick would merge
        _sys.stdin = io.StringIO(text)
        try:
            show_cmd.execute_beat(str(c), None)
        finally:
            _sys.stdin = _sys.__stdin__
        return [json.loads(l) for l in beat.log_path(c).read_text().splitlines()]

    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)
        (c / "characters").mkdir()
        for n in ("zed", "amy", "bob", "cat", "dan", "eve"):
            (c / "characters" / f"{n}.json").write_text("{}")
        lines = show(c, "@scene inn\n@narrate Hi.")
        check("no party_members: the sheets, sorted, max 4", lines[0]["party"] == ["amy", "bob", "cat", "dan"])
        (c / "state.json").write_text('{"party_members": ["zed", "amy"]}')
        lines = show(c, "@scene road")
        check("party_members wins", lines[-1]["party"] == ["zed", "amy"])
        n = len(show(c, "@scene road"))
        check("a resent beat is still caught", n == len(lines))
    with tempfile.TemporaryDirectory() as tmp:
        check("no party, no key", "party" not in show(Path(tmp), "@scene inn")[0])

    from stage import scenes as _scenes
    check("the loading room has a picture with every desk icon", _scenes.room_png(_scenes.FILLER, _scenes.FILLER_STUFF)[:4] == b"\x89PNG"
          and len(_scenes.room(_scenes.FILLER, _scenes.FILLER_STUFF)["stuff"]) == len(_scenes.FILLER_STUFF)
          and all((Path(__import__("stage.assets", fromlist=["x"]).ensure_dcss()) / "item" / p).exists()
                  for p, *_ in _scenes.FILLER_STUFF))
    s = state.apply(state.empty(), {"type": "scene", "location": "inn", "party": ["zed", "amy"]})
    check("the state seeds the actors", s["actors"]["zed"]["position"] == "left" and s["actors"]["amy"]["position"] == "right")
    s2 = state.apply(s, {"type": "enter", "actor": "gareth"})
    check("an NPC takes the next free slot", s2["actors"]["gareth"]["position"] == "center")
    check("same room keeps who is there", state.apply(s2, {"type": "scene", "location": "inn", "party": ["zed", "amy"]})["actors"] == s2["actors"])
    check("@exit removes a PC", "zed" not in state.apply(s, {"type": "exit", "actor": "zed"})["actors"])
    check("@enter center moves a PC", state.apply(s, {"type": "enter", "actor": "zed", "position": "center"})["actors"]["zed"]["position"] == "center")
    check("an old event has no party", state.apply(state.empty(), {"type": "scene", "location": "inn"})["actors"] == {})


def test_player_actions() -> None:
    print("roll requests, party view, and the player's own actions")
    import asyncio

    from dnd_cli import character, effects
    from dnd_cli.combat import encounters, records, tracker
    from stage import party
    from stage.server import create_app

    check("@roll parses", beat.parse("@roll sireth stealth dc 14") == [{"type": "roll_request", "who": "sireth", "what": "stealth", "dc": 14}])
    check("@roll can hide the DC", beat.parse("@roll sireth dex-save 13 hide")[0] == {
        "type": "roll_request", "who": "sireth", "what": "dex-save", "dc": 13, "hide": True})
    check("@roll needs a check", raises(lambda: beat.parse("@roll sireth")))
    check("@roll refuses an unknown word", raises(lambda: beat.parse("@roll sireth stealth easy")))
    s = state.apply(state.empty(), {"type": "roll_request", "who": "sireth", "what": "stealth", "dc": 14, "beat": "1"})
    check("the state holds the request, without the beat id", s["roll_request"] == {"who": "sireth", "what": "stealth", "dc": 14, "seq": 1})
    check("a roll, a narration or a new scene ends the request", all(
        state.apply(s, e)["roll_request"] is None for e in (
            {"type": "roll", "expr": "x", "total": 1, "dice": []}, {"type": "narrate", "text": "x"}, {"type": "scene", "location": "x"},
            {"type": "roll_done"})))
    check("a roll keeps the detail", state.apply(s, {"type": "roll", "expr": "x", "total": 1, "dice": [], "detail": {"kind": "check"}})["rolls"][-1]["detail"] == {"kind": "check"})

    with tempfile.TemporaryDirectory() as tmp:
        c = fixture_campaign(tmp)

        view = party.view(c)
        legolas = next(x for x in view["characters"] if x["id"] == "legolas")
        check("no combat: nothing used, no order", view["combat"] is None and not legolas["in_combat"]
              and legolas["turn"] == {"action": False, "bonus": False, "reaction": False})
        check("the card lists the common actions, with the reason one is off",
              {a["id"] for a in legolas["actions"]} >= {"attack", "dash", "disengage", "dodge", "help", "hide", "shove"}
              and next(a for a in legolas["actions"] if a["id"] == "attack")["why"] == "No one here to attack"
              and next(a for a in legolas["actions"] if a["id"] == "hide")["why"] is None)
        check("every character can punch, and the weapons come with their damage",
              [a["name"] for a in legolas["attacks"]][-1] == "Unarmed Strike")
        check("nobody in the party can give a bonus, so none is on offer", legolas["offers"] == [])
        check("the sheet's abilities, skills and slots reach the view",
              legolas["abilities"]["dexterity"]["mod"] == 3 and legolas["spell"]["slots"]["1"]["max"] == 3
              and next(k for k in legolas["skills"] if k["name"] == "Survival")["prof"] == 1)
        check("a ranger has no class resource at level 3; a fighter has", legolas["resources"] == [] and
              [r["name"] for r in next(x for x in view["characters"] if x["id"] == "aragorn")["resources"]] == ["Second Wind", "Action Surge"])
        check("the effect presets come with the view", {e["id"] for e in view["effects"]} >= {"guidance", "bless", "advantage"})
        sheet = json.loads((c / "characters" / "legolas.json").read_text())
        sheet["level"], sheet["experience_points"] = 3, 1000
        (c / "characters" / "legolas.json").write_text(json.dumps(sheet))
        xp = next(x for x in party.view(c)["characters"] if x["id"] == "legolas")["xp"]
        check("the view has the XP, this level's start, the next one's and a level-up flag", xp == {"points": 1000, "floor": 900, "next": 2700, "ready": False})
        sheet["experience_points"] = 2700
        (c / "characters" / "legolas.json").write_text(json.dumps(sheet))
        check("enough XP for the next level sets the flag", next(x for x in party.view(c)["characters"] if x["id"] == "legolas")["xp"]["ready"])

        st = tracker.load_state(c)
        st["active_encounter"] = {"type": "combat", "round": 2, "participants": ["aragorn", "goblin#1", "legolas"], "current_turn": "aragorn",
                                  "initiative_order": [{"name": "aragorn", "initiative": 15, "bonus": 1}, {"name": "goblin#1", "initiative": 9, "bonus": 2},
                                                       {"name": "legolas", "initiative": 5, "bonus": 3}],
                                  "conditions": {"aragorn": [{"condition": "poisoned"}]}, "monsters": {"goblin#1": {"id": "goblin#1", "kind": "monster", "name": "Goblin", "hp": {"current": 7, "max": 7}, "ac": 15,
                                                                                         "mods": {}, "attacks": []}}}
        tracker.spend_turn(st, "aragorn", "bonus")
        tracker.save_state(c, st)
        view = party.view(c)
        aragorn = next(x for x in view["characters"] if x["id"] == "aragorn")
        check("combat: the order, the turn and what is used", view["combat"]["current"] == "aragorn"
              and view["combat"]["order"][1] == {"id": "goblin#1", "name": "Goblin 1", "initiative": 9, "pc": False,
                                                   "team": "hostile", "health": "unhurt", "conditions": []}
              and aragorn["turn"] == {"action": False, "bonus": True, "reaction": False} and aragorn["in_combat"]
              and aragorn["conditions"] == [{"name": "poisoned", "stance": False}])
        check("a monster's HP and AC never reach the view", "7" not in json.dumps(view["combat"]) and "\"ac\"" not in json.dumps(view["combat"])
              and "monsters" not in json.dumps(view))
        st["active_encounter"]["monsters"]["goblin#1"]["hp"]["current"] = 3
        tracker.save_state(c, st)
        check("how hurt a creature is shows as a band: bloodied at half, near death at a quarter, down at 0",
              [party.view(c)["combat"]["order"][1]["health"]] == ["bloodied"] and all(
                  records.health_band({"hp": {"current": cur, "max": 8}}) == band
                  for cur, band in ((8, "unhurt"), (7, "injured"), (4, "bloodied"), (2, "near death"), (0, "down"))))
        st["active_encounter"]["monsters"]["goblin#1"]["hp"]["current"] = 7
        tracker.save_state(c, st)
        check("a new turn gives the actions back", encounters.next_turn(c, st) and st["active_encounter"]["resources"]["goblin#1"] == {})

        async def routes():
            app = create_app(None)
            stage = await app.state.table.start(c, ["cat"])
            for who in ("aragorn", "legolas"):
                stage.seats.claim(HOST_DEVICE, who, "Alex")  # the test device plays both
            post = lambda path, b: api(app, "POST", path, b)
            stage.state["dm"] = {"status": "busy"}
            status, r = await post("/api/effects", {"who": "aragorn", "op": "add", "effect": "bless"})
            check("a busy DM refuses a change", status == 409)
            stage.state["dm"] = {"status": "idle"}
            status, r = await post("/api/effects", {"who": "aragorn", "effect": "bless"})
            check("a bonus nobody can give is refused", status == 400 and effects.active(c, "aragorn") == [])
            status, r = await post("/api/effects", {"who": "../x", "effect": "bless"})
            check("an unknown character is refused", status == 404)
            ranger = character.load(c, "legolas")
            ranger["spellcasting"]["spells_known"].append("Guidance")
            character.save(c, "legolas", ranger)
            status, r = await post("/api/effects", {"who": "aragorn", "from": "legolas", "effect": "guidance"})
            check("a caster cannot cast out of turn", status == 400 and effects.active(c, "aragorn") == [])
            sent = []

            async def fake(text):
                sent.append(text)
            stage.submit = fake
            status, r = await post("/api/turn", {"who": "aragorn", "kind": "action"})
            check("the used-or-free toggle is gone", status == 404)
            status, r = await post("/api/action", {"who": "aragorn", "action": "dash"})
            check("Dash is a condition for a round, spends the action, and the DM is told",
                  status == 200 and tracker.load_state(c)["active_encounter"]["resources"]["aragorn"]["action"] is True
                  and any(x["condition"] == "dashing" for x in tracker.load_state(c)["active_encounter"]["conditions"]["aragorn"])
                  and sent and "aragorn takes the Dash action" in sent[-1])
            status, r = await post("/api/action", {"who": "aragorn", "action": "dodge"})
            check("a spent action is refused", status == 400 and "used" in r["error"])
            for bad in ("abc", 1.5):
                status, r = await post("/api/action", {"who": "aragorn", "action": "dash", "amount": bad})
                check(f"a bad amount {bad!r} is a 400, not a crash", status == 400 and "whole number" in r["error"])
            status, r = await post("/api/action", {"who": "legolas", "action": "dash"})
            check("out of turn is refused", status == 400 and "not your turn" in r["error"])
            status, r = await post("/api/action", {"who": "aragorn", "action": "fly"})
            check("an unknown action is refused", status == 400)
            n = len(sent)
            st = tracker.load_state(c)
            tracker.spend_turn(st, "aragorn", "bonus", False)
            tracker.save_state(c, st)
            stage.state["dm"] = {"status": "busy"}
            status, r = await post("/api/action", {"who": "aragorn", "action": "shove", "target": "goblin#1"})
            check("a busy DM refuses an action", status == 409)
            stage.state["dm"] = {"status": "idle"}
            status, r = await post("/api/action", {"who": "aragorn", "action": "shove", "target": "goblin#1"})
            req = stage.state["roll_request"] or {}
            check("Shove asks the player for an Athletics roll, and nothing goes to the DM yet",
                  status == 200 and req["what"] == "athletics" and req["title"] == "Shove" and req["hide"] and "goblin#1" in req["note"]
                  and "dc" not in stage.snapshot()["state"]["roll_request"] and len(sent) == n)
            status, r = await post("/api/roll", {})
            check("the roll tells the DM what it was for", status == 200 and "goblin#1" in sent[-1] and "Athletics" in sent[-1])
            status, r = await post("/api/end-turn", {"who": "legolas"})
            check("only the creature whose turn it is can end it", status == 400)
            status, r = await post("/api/end-turn", {"who": "aragorn"})
            check("End Turn moves the tracker and tells the DM to run the creature",
                  status == 200 and tracker.load_state(c)["active_encounter"]["current_turn"] == "goblin#1"
                  and "ends their turn" in sent[-1] and "goblin#1's turn: run it" in sent[-1])
            check("a new turn has all three free", tracker.load_state(c)["active_encounter"]["resources"]["goblin#1"] == {})
            st = tracker.load_state(c)
            st["active_encounter"]["current_turn"] = "legolas"
            tracker.save_state(c, st)
            status, r = await post("/api/effects", {"who": "aragorn", "from": "legolas", "effect": "guidance"})
            check("a caster on their turn gives a bonus and spends the action", status == 200 and effects.active(c, "aragorn") == ["guidance"]
                  and tracker.load_state(c)["active_encounter"]["resources"]["legolas"]["action"] is True)
            effects.remove(c, "aragorn", "guidance")
            st["active_encounter"]["current_turn"] = "aragorn"
            tracker.save_state(c, st)
            from test_rules import GOBLIN
            st = tracker.load_state(c)
            st["active_encounter"]["monsters"]["goblin#1"] = records.monster_record(GOBLIN, "goblin#1")
            tracker.spend_turn(st, "aragorn", "action", False)
            tracker.save_state(c, st)
            status, r = await post("/api/action", {"who": "aragorn", "action": "attack", "target": "goblin#1", "weapon": "Longsword"})
            check("an attack from the card tells the DM to describe the wound, with no numbers",
                  status == 200 and "goblin#1 now looks" in sent[-1] and "no numbers" in sent[-1]
                  and tracker.load_state(c)["active_encounter"]["resources"]["aragorn"]["action"] is True)
            effects.add(c, "aragorn", "bless")  # the DM's own `effect add`
            status, r = await post("/api/resource", {"who": "aragorn", "name": "Second Wind"})
            check("a class resource is spent", status == 200 and json.loads((c / "characters" / "aragorn.json").read_text())["resources_used"] == {"Second Wind": 1})
            status, r = await post("/api/resource", {"who": "aragorn", "name": "Rage"})
            check("an unknown resource is refused", status == 400)

            status, r = await post("/api/roll", {})
            check("no request: no roll", status == 409)
            events = [{"type": "roll_request", "who": "aragorn", "what": "athletics", "dc": 14, "name": "Aragorn"}]
            beat.append(c, events)
            stage.fold(stage.read_new_events())
            status, r = await post("/api/roll", {"skip": ["bless"]})
            hidden = {"type": "roll_request", "who": "aragorn", "what": "athletics", "dc": 17, "hide": True, "name": "Aragorn"}
            stage.fold([hidden])
            check("a hidden DC is not in the snapshot, but the server still has it",
                  "dc" not in stage.snapshot()["state"]["roll_request"] and stage.state["roll_request"]["dc"] == 17)
            stage.fold([events[0]])
            check("the roll is made and the DM is told", status == 200 and sent and "Aragorn rolled" in sent[-1] and "Athletics" in sent[-1] and "vs DC 14" in sent[-1])
            stage.fold(stage.read_new_events())
            check("the stage shows the roll with its breakdown", stage.state["roll_request"] is None
                  and stage.state["rolls"][-1]["detail"]["rolls"][0]["who"] == "aragorn")
            check("an effect left off the roll is still there", effects.active(c, "aragorn") == ["bless"])
            status, r = await post("/api/roll", {})
            check("a second click rolls nothing", status == 409)

            # Inspiration: a failed roll can be rolled again.
            def ask(dc):
                stage.fold([{"type": "roll_request", "who": "aragorn", "what": "athletics", "dc": dc, "hide": dc == 99, "name": "Aragorn"}])

            def points(n):
                sheet = character.load(c, "aragorn")
                sheet["inspiration"] = n
                character.save(c, "aragorn", sheet)
            points(0)
            n = len(sent)
            ask(99)
            status, r = await post("/api/roll", {})
            check("a failed roll with no inspiration goes to the DM at once", status == 200 and len(sent) == n + 1 and not stage.state["reroll_offer"])
            points(1)
            ask(1)
            n = len(sent)
            status, r = await post("/api/roll", {})
            check("a passed roll goes to the DM even with inspiration", status == 200 and len(sent) == n + 1 and not stage.state["reroll_offer"])
            effects.add(c, "aragorn", "guidance")
            ask(99)
            n = len(sent)
            status, r = await post("/api/roll", {})
            offer = stage.state["reroll_offer"] or {}
            check("a failed roll with inspiration is held: the DM hears nothing, the player is offered a reroll",
                  status == 200 and r.get("reroll") and len(sent) == n and offer.get("left") == 1 and offer["lines"])
            shown = stage.snapshot()["state"]["reroll_offer"]
            check("the offer in the snapshot has neither the DC nor the first lines", shown["who"] == "aragorn" and "dc" not in shown and "lines" not in shown)
            check("the roll spent Guidance", "guidance" not in effects.active(c, "aragorn"))
            status, r = await post("/api/roll", {})
            check("a roll is not possible while the offer waits", status == 409)
            status, r = await post("/api/roll/reroll", {"use": True})
            check("the reroll spends the point, has Guidance again, and the DM hears both rolls with the second final",
                  status == 200 and len(sent) == n + 1 and character.load(c, "aragorn")["inspiration"] == 0 and "First roll" in sent[-1]
                  and "is final" in sent[-1] and "guidance" in sent[-1].split("is final")[1] and stage.state["reroll_offer"] is None)
            status, r = await post("/api/roll/reroll", {"use": True})
            check("a reroll is offered once", status == 409)
            points(1)
            ask(99)
            n = len(sent)
            await post("/api/roll", {})
            status, r = await post("/api/roll/reroll", {"use": False})
            check("keeping the roll costs nothing and the DM hears the first roll only",
                  status == 200 and len(sent) == n + 1 and character.load(c, "aragorn")["inspiration"] == 1 and "First roll" not in sent[-1]
                  and stage.state["reroll_offer"] is None)
            status, r = await api(app, "GET", "/api/spell/..%2Fx")
            check("a bad spell index is refused", status == 404)
            await app.state.table.stop()
        asyncio.run(routes())


def test_attack_opens_a_fight() -> None:
    print("the Attack card out of a fight starts one")
    import asyncio

    from dnd_cli.combat import encounters, tracker
    from stage import arena as stage_arena, board, party
    from stage.server import create_app
    from test_rules import GOBLIN

    encounters.api_get = lambda path: (dict(GOBLIN, index=path.split("/")[1]), None, None)
    with tempfile.TemporaryDirectory() as tmp:
        c = fixture_campaign(tmp)
        (c / "world" / "npcs" / "orlo-tin.json").write_text(json.dumps({"name": "Orlo Tin", "personality": "A calm priest"}))

        async def routes():
            app = create_app(None)
            stage = await app.state.table.start(c, ["cat"])
            stage.seats.claim(HOST_DEVICE, "aragorn", "Alex")
            stage.state["dm"] = {"status": "idle"}
            sent = []

            async def fake(text):
                sent.append(text)
            stage.submit = fake
            post = lambda path, b: api(app, "POST", path, b)
            stage.fold([{"type": "scene", "location": "gatehall", "party": ["aragorn", "legolas"]}, {"type": "enter", "actor": "orlo-tin"}])
            view = party.view(c, present=[{"id": "orlo-tin", "name": "Orlo Tin"}])
            attack = next(a for a in next(x for x in view["characters"] if x["id"] == "aragorn")["actions"] if a["id"] == "attack")
            check("the card lists Attack with the creatures here as targets", attack["why"] is None and attack["target"] == "enemy"
                  and view["present"] == [{"id": "orlo-tin", "name": "Orlo Tin"}])
            status, r = await post("/api/action", {"who": "aragorn", "action": "attack", "target": "nobody", "weapon": "Longsword"})
            check("a target that is not here starts no fight", status == 400 and not tracker.load_state(c).get("active_encounter") and not sent)
            status, r = await post("/api/action", {"who": "aragorn", "action": "attack", "target": "legolas", "weapon": "Longsword"})
            check("a party member is no target", status == 400 and not tracker.load_state(c).get("active_encounter"))
            status, r = await post("/api/action", {"who": "aragorn", "action": "attack", "target": "orlo-tin", "weapon": "Longsword"})
            check("an attack on a bystander asks for confirmation and starts nothing yet", status == 409 and r.get("confirm") and "bystander" in r["error"]
                  and not tracker.load_state(c).get("active_encounter") and not sent)
            status, r = await post("/api/action", {"who": "aragorn", "action": "attack", "target": "orlo-tin", "weapon": "Longsword", "confirm": True})
            enc = tracker.load_state(c)["active_encounter"]
            a = stage_arena.load(c, enc["arena"])
            check("the server starts the fight with the party in the order and the target as the foe",
                  status == 200 and {"aragorn", "legolas"} <= set(enc["participants"]) and list(enc["monsters"]) == ["orlo-tin"]
                  and all(o["initiative"] for o in enc["initiative_order"]))
            check("the bystander is drawn in as a faction of its own, at war with the party", enc["teams"] == {"orlo-tin": "neutral"} and tracker.enemies(tracker.load_state(c), "aragorn", "orlo-tin"))
            check("a melee weapon starts the target next to the attacker",
                  stage_arena.cheb(board.pos(a, "aragorn"), board.pos(a, "orlo-tin")) == 1)
            check("the DM is told, with the stat block assumption", sent and "[Aragorn attacked Orlo Tin and combat started]" in sent[-1]
                  and "SRD acolyte" in sent[-1])
            await app.state.table.stop()
        asyncio.run(routes())


if __name__ == "__main__":
    test_parse()
    test_parse_errors()
    test_append()
    test_state()
    test_initial_prompt()
    test_actors()
    test_scenes()
    test_hook_allow()
    test_rolls()
    test_activity()
    test_party()
    test_player_actions()
    test_attack_opens_a_fight()
    test_seats()
    test_notices()
    test_clean_line()
    test_table_talk()
    test_local_only()
    test_crawl()
    test_maps()
    test_explore_beat()
    test_roster()
    test_placement()
    test_session_brief()
    test_cli_defaults_and_races()
    test_creator()
    print(f"\n{PASS} passed, {FAIL} failed")
    raise SystemExit(1 if FAIL else 0)
