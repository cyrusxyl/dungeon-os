"""The combat board in a real browser: the picture, a click to walk, a click to attack, the reaction question.

Run from the repo root:  .venv/bin/python tests/visual_arena.py [screenshot-dir]
(or `tests/run_all.py --visual`). Needs Google Chrome and a built web UI (`npm run build` in stage/web).

It starts the stage on a temp copy of the example campaign, starts a fight on a board, drives headless Chrome over
the DevTools protocol, and asserts on the stage state and on what the page shows. It skips (exit 0) without Chrome.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).parent))

import uvicorn  # noqa: E402
import websockets  # noqa: E402

from dnd_cli import character  # noqa: E402
from dnd_cli.combat import tracker  # noqa: E402
from stage import arena, atlas, beat, board  # noqa: E402
from stage.server import create_app  # noqa: E402
from test_rules import campaign, fight  # noqa: E402
from visual_roll_window import Page, check, click_starting, free_port  # noqa: E402
import visual_roll_window as base  # noqa: E402


def iso_size(a: dict) -> tuple[int, int]:
    """The logical size of the isometric canvas of an arena (see lib/iso.ts `geometry`)."""
    return (a["w"] + a["h"]) * 32 + 16, 118 + (a["w"] + a["h"]) * 16 + 36


async def click_cell(page: Page, canvas: str, a: dict, cell) -> None:
    """A click on the ground centre of a board cell. The rectangle is read each time: the hand below the board changes the canvas size."""
    rect = await page.eval(f"(() => {{ const r = {canvas}.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")
    width, height = iso_size(a)
    lx, ly = a["h"] * 32 + 8 + (cell[0] - cell[1]) * 32, 118 + (cell[0] + cell[1]) * 16 + 16
    for kind in ("mousePressed", "mouseReleased"):
        await page.call("Input.dispatchMouseEvent", type=kind, x=rect[0] + lx / width * rect[2], y=rect[1] + ly / height * rect[3], button="left", clickCount=1)


async def tap_cell(page: Page, canvas: str, a: dict, cell) -> None:
    """A tap on the ground centre of a cell with no pointer move before it, as on a phone: the click goes straight to the board.
    (A mouse press moves the pointer first, which starts the area preview: if the preview answers before the release, the tap would cast.)"""
    width, height = iso_size(a)
    lx, ly = a["h"] * 32 + 8 + (cell[0] - cell[1]) * 32, 118 + (cell[0] + cell[1]) * 16 + 16
    await page.eval(f"(() => {{ const c = {canvas}, r = c.getBoundingClientRect(); c.dispatchEvent(new MouseEvent('click', "
                    f"{{ bubbles: true, clientX: r.left + {lx} / {width} * r.width, clientY: r.top + {ly} / {height} * r.height }})); }})()")


async def board_checks(page: Page, c: Path, arena_id: str) -> None:
    beat.append(c, [{"type": "arena", "arena": arena_id}, {"type": "dm_status", "status": "idle"}])
    await asyncio.sleep(2.5)
    await page.shot("arena-start")
    canvas = "document.querySelector('canvas[aria-label^=\"The board\"]')"
    check("the board is on the stage", await page.eval(f"Boolean({canvas})"))
    first = arena.load(c, arena_id)
    check("the canvas has the isometric size of the room, drawn twice as large", await page.eval(f"[{canvas}.width, {canvas}.height]") == [n * 2 for n in iso_size(first)])
    check("the turn bar still shows the order", "Aragorn" in await page.eval("document.querySelector('[aria-label=\"Turn order\"]')?.innerText || ''"))

    state = tracker.load_state(c)
    a = arena.load(c, arena_id)
    ax, ay = board.pos(a, "aragorn")
    dist, _ = board.reachable(c, state, a, "aragorn")
    target = next(cell for cell, n in dist.items() if n == 10)
    await click_cell(page, canvas, a, target)
    await asyncio.sleep(1.5)
    now = board.pos(arena.load(c, arena_id), "aragorn")
    await page.shot("arena-walked")
    check("a click on a blue cell walked aragorn there", now == target and now != (ax, ay), f"{(ax, ay)} -> {now}, wanted {target}")
    left = await page.eval("document.body.innerText.match(/(\\d+) ft left/)?.[1] ?? ''")
    check("the page says how many feet are left", left == "20", left)

    far = arena.load(c, arena_id)
    wall = next((cx, cy) for cy in range(far["h"]) for cx in range(far["w"]) if far["grid"][cy][cx] == "#")
    await click_cell(page, canvas, far, wall)
    await asyncio.sleep(0.5)
    txt = await page.eval("document.body.innerText")
    await page.shot("arena-wall")
    check("a click on a wall says why it cannot be done", "cannot walk there" in txt)

    # a creature next to aragorn: a click on it attacks with the weapon that reaches it
    a = arena.load(c, arena_id)
    ax, ay = board.pos(a, "aragorn")
    free = next(cell for cell in ((ax + 1, ay), (ax + 1, ay + 1), (ax, ay + 1), (ax - 1, ay), (ax, ay - 1)) if cell not in arena.blocked_cells(a)
                and cell not in board.occupied(c, tracker.load_state(c), a))
    a["units"]["goblin#1"] = {"x": free[0], "y": free[1]}
    arena.save(c, arena_id, a)
    beat.append(c, [{"type": "arena_updated", "arena": arena_id}])
    await asyncio.sleep(1)
    hand = "document.querySelector('[aria-label=\"Your hand\"]')"
    await page.shot("arena-hand")
    check("the hand shows the pips and the abilities", await page.eval(f"Boolean({hand}) && {hand}.innerText.includes('Action') && {hand}.innerText.includes('Dash')"))
    await page.eval(f"[...{hand}.querySelectorAll('button')].find(b => b.title.startsWith('Reach') || b.title.startsWith('Range'))?.click()")
    await asyncio.sleep(0.6)
    targets = await page.eval("document.querySelector('[aria-label^=\"Targets for\"]')?.innerText || ''")
    check("a weapon opens the list of targets with distance and odds", "Goblin" in targets and " ft" in targets and "odds" in targets, targets)
    await page.eval("[...document.querySelectorAll('[aria-label^=\"Targets for\"] button')].find(b => b.textContent.trim() === 'Cancel')?.click()")
    await asyncio.sleep(0.4)
    check("Cancel closes the list and spends nothing", not await page.eval("Boolean(document.querySelector('[aria-label^=\"Targets for\"]'))")
          and not tracker.load_state(c)["active_encounter"]["resources"].get("aragorn", {}).get("action"))
    inner = await page.eval(f"{hand}.innerText")
    check("a pinned potion is in the hand, a rope with no profile is not", "Potion of healing" in inner and "Rope" not in inner)
    await page.eval(f"[...{hand}.querySelectorAll('button')].find(b => b.textContent.includes('Items'))?.click()")
    await asyncio.sleep(0.4)
    await page.shot("arena-items")
    drawer = await page.eval("document.querySelector('[aria-label=\"Items\"]')?.innerText || ''")
    check("the Items drawer lists the potion with its count and a Use button", "Potion of healing" in drawer and "x2" in drawer and "Use" in drawer, drawer)
    await page.eval("[...document.querySelectorAll('[aria-label=\"Items\"] button')].find(b => b.textContent.trim() === 'Use')?.click()")
    await asyncio.sleep(0.5)
    check("Use opens the list of who can get it", "Aragorn" in await page.eval("document.querySelector('[aria-label^=\"Targets for\"]')?.innerText || ''"))
    await page.eval("[...document.querySelectorAll('[aria-label^=\"Targets for\"] button')].find(b => b.textContent.trim() === 'Cancel')?.click()")
    await asyncio.sleep(0.3)
    await page.eval(f"[...{hand}.querySelectorAll('button')].find(b => b.textContent.includes('Improvise'))?.click()")
    await asyncio.sleep(0.5)
    await page.shot("arena-improvise")
    check("Improvise opens a box for the words", await page.eval("Boolean(document.querySelector('form[aria-label=\"Improvise\"] input'))"))
    await page.eval("[...document.querySelectorAll('form[aria-label=\"Improvise\"] button')].find(b => b.textContent.trim() === 'Cancel')?.click()")
    await asyncio.sleep(0.4)
    check("Cancel closes the box", not await page.eval("Boolean(document.querySelector('form[aria-label=\"Improvise\"]'))"))

    await click_cell(page, canvas, a, free)
    await asyncio.sleep(1.5)
    await page.shot("arena-attacked")
    check("a click on a creature attacked it: the action is spent", tracker.load_state(c)["active_encounter"]["resources"].get("aragorn", {}).get("action") is True)

    check("after the attack the weapon says the action is used", "The action is used." in await page.eval(f"{hand}?.innerText || ''"))

    # a reaction question for aragorn
    a = arena.load(c, arena_id)
    a["pending"] = {"type": "react", "who": "aragorn", "against": "goblin#1", "path": [[free[0], free[1]]], "asked_at": time.time()}
    arena.save(c, arena_id, a)
    beat.append(c, [{"type": "arena_updated", "arena": arena_id}])
    await asyncio.sleep(1.2)
    await page.shot("arena-reaction")
    text = await page.eval("document.body.innerText")
    check("the player is asked about a reaction attack", "Take an opportunity attack?" in text and "Skip" in text)
    await click_starting(page, "Skip")  # the button counts down: "Skip (10)"
    await asyncio.sleep(1.2)
    check("the answer closes the question", arena.load(c, arena_id)["pending"] is None and "Take an opportunity attack?" not in await page.eval("document.body.innerText"))


async def foe_turns(page: Page, c: Path, arena_id: str) -> None:
    before = {u: board.pos(arena.load(c, arena_id), u) for u in ("goblin#1", "goblin#2")}
    await page.click("End turn")
    await asyncio.sleep(1)
    await page.click("End turn")
    await asyncio.sleep(1)
    check("End turn passes the turn to the next character, then to the creatures",
          tracker.load_state(c)["active_encounter"]["current_turn"] in ("goblin#1", "goblin#2", "aragorn"))
    for _ in range(40):
        enc = tracker.load_state(c)["active_encounter"]
        if enc["current_turn"] == "aragorn" and enc["round"] == 2:
            break
        await asyncio.sleep(0.5)
    await page.shot("arena-foes-played")
    now = {u: board.pos(arena.load(c, arena_id), u) for u in ("goblin#1", "goblin#2")}
    check("the stage played the goblins: at least one walked", now != before, f"{before} -> {now}")
    check("the stage stopped at the next player character, in round 2", enc["current_turn"] == "aragorn" and enc["round"] == 2)
    check("the feed shows what the goblins did", len(await page.eval("[...document.querySelectorAll('[aria-label=\"What just happened\"] li')].map(l => l.innerText)")) >= 1)


async def aim_checks(page: Page, c: Path, arena_id: str) -> None:
    """An area spell on a phone: the first tap shows what the area covers, a tap on the same cell casts."""
    for who in ("aragorn", "legolas"):
        sheet = character.load(c, who)
        sheet["hp"] = {"current": 200, "max": 200}
        if who == "aragorn":
            sheet["level"] = 5
            sheet["spellcasting"] = {"ability": "intelligence", "spell_save_dc": 13, "spell_attack_bonus": 5, "spells_known": ["fireball"],
                                     "spell_slots": {"3": {"max": 1, "remaining": 1}}}
        character.save(c, who, sheet)
    state = tracker.load_state(c)
    for rec in state["active_encounter"]["monsters"].values():
        rec["hp"] = {"current": 200, "max": 200}
    state["active_encounter"]["resources"]["aragorn"] = {}
    tracker.save_state(c, state)
    beat.append(c, [{"type": "arena_updated", "arena": arena_id}, {"type": "dm_status", "status": "idle"}])
    await page.call("Page.reload")  # the roll windows of the creatures' turns are queued: a reload starts clean
    await asyncio.sleep(3)
    canvas = "document.querySelector('canvas[aria-label^=\"The board\"]')"
    await page.eval("[...document.querySelectorAll('[aria-label=\"Your hand\"] button')].find(b => b.textContent.includes('Fireball'))?.click()")
    await asyncio.sleep(0.6)
    check("an area spell asks for a cell on the board", "to aim Fireball" in await page.eval("document.body.innerText"))
    a = arena.load(c, arena_id)
    cell = board.pos(a, "goblin#1")
    await tap_cell(page, canvas, a, cell)
    await asyncio.sleep(1.2)
    await page.shot("arena-aim")
    check("a long hand does not widen the page: nothing scrolls sideways and the party panel stays on screen",
          await page.eval("document.documentElement.scrollWidth <= window.innerWidth + 1 && document.querySelector('[aria-label=\"Your hand\"]').getBoundingClientRect().right <= window.innerWidth + 1"))
    sheet = character.load(c, "aragorn")
    check("the first tap shows the area and does not cast", "same cell again" in await page.eval("document.body.innerText")
          and sheet["spellcasting"]["spell_slots"]["3"]["remaining"] == 1 and not tracker.turn_used(tracker.load_state(c), "aragorn")["action"])
    await tap_cell(page, canvas, a, cell)
    await asyncio.sleep(1.5)
    check("a tap on the same cell casts: the slot and the action are spent", character.load(c, "aragorn")["spellcasting"]["spell_slots"]["3"]["remaining"] == 0
          and tracker.turn_used(tracker.load_state(c), "aragorn")["action"])


async def dark_room(page: Page, c: Path, arena_id: str) -> None:
    a = arena.load(c, arena_id)
    a["spec"]["light"] = "dark"
    a["seen"] = ["0" * a["w"] for _ in range(a["h"])]
    arena.save(c, arena_id, a)
    board.refresh_sight(c, tracker.load_state(c), a)
    arena.save(c, arena_id, a)
    beat.append(c, [{"type": "arena_updated", "arena": arena_id}])
    await asyncio.sleep(1.5)
    await page.shot("arena-dark")
    view = await page.eval(f"fetch('/api/arena/{arena_id}', {{headers: {{'X-Device': localStorage.getItem('dungeon-device')}}}}).then(r => r.json()).then(v => JSON.stringify({{blank: v.grid.join('').split(' ').length - 1, units: v.units.length}}))")
    check("a fight in the dark: part of the map is blank and the board still shows", json.loads(view)["blank"] > 0 and await page.eval("Boolean(document.querySelector('canvas'))"))


async def theme_gallery(page: Page, c: Path, arena_id: str) -> None:
    """The tile sheet of every atlas theme as the server serves it (wall row, floor row, door row): one screenshot each."""
    for name, t in atlas.data()["themes"].items():
        a = arena.load(c, arena_id)
        a["look"] = arena.look_of(t["site"])
        arena.save(c, arena_id, a)
        js = f"""new Promise(res => {{
          const img = new Image();
          img.onload = () => {{
            const cv = document.createElement('canvas'); cv.width = img.width; cv.height = img.height;
            const g = cv.getContext('2d'); g.drawImage(img, 0, 0);
            const row = y => {{ const d = g.getImageData(0, y, img.width, 32).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n; }};
            document.getElementById('theme-shot')?.remove();
            img.id = 'theme-shot'; img.style.cssText = 'position:fixed;left:20px;top:20px;z-index:99;background:#222;image-rendering:pixelated;width:' + img.width * 4 + 'px';
            document.body.append(img);
            res(JSON.stringify({{walls: row(0), floors: row(32)}}));
          }};
          img.src = '/asset/arena/{arena_id}.png?theme={name}';
        }})"""
        pixels = json.loads(await page.eval(js))
        await asyncio.sleep(0.3)
        await page.shot(f"arena-theme-{name}")
        check(f"the {name} look ({t['site']}) draws wall and floor tiles", pixels["walls"] > 500 and pixels["floors"] > 500, str(pixels))
    await page.eval("document.getElementById('theme-shot')?.remove()")


async def mean_colour(page: Page) -> list[int]:
    """The mean colour of the board canvas where it is drawn and not black: a theme with a look has its own mean."""
    js = """(() => { const cv = document.querySelector('canvas[aria-label^="The board"]'); const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
      let r = 0, g = 0, b = 0, n = 0; for (let i = 0; i < d.length; i += 4) if (d[i + 3] > 0 && d[i] + d[i + 1] + d[i + 2] > 60) { r += d[i]; g += d[i + 1]; b += d[i + 2]; n++; }
      return JSON.stringify(n ? [Math.round(r / n), Math.round(g / n), Math.round(b / n)] : [0, 0, 0]); })()"""
    return json.loads(await page.eval(js))


async def gl_base(page: Page, c: Path, arena_id: str) -> None:
    """The GL base layer (preference `gl`): every atlas theme draws its own floor and walls; with WebGL2 missing the 2D tiles stay."""
    a = arena.load(c, arena_id)
    a["spec"]["light"] = "lit"
    arena.save(c, arena_id, a)
    board.refresh_sight(c, tracker.load_state(c), a)
    arena.save(c, arena_id, a)
    plain = await mean_colour(page)
    await page.eval("localStorage.setItem('dungeon-gameplay', JSON.stringify({ gl: true }))")
    await page.call("Page.reload")
    await asyncio.sleep(3.5)
    means: dict[str, list[int]] = {}
    for name, t in atlas.data()["themes"].items():
        a = arena.load(c, arena_id)
        a["spec"]["theme"] = t["site"]
        arena.save(c, arena_id, a)
        beat.append(c, [{"type": "arena_updated", "arena": arena_id}])
        await asyncio.sleep(1.2)
        means[t["site"]] = await mean_colour(page)
        await page.shot(f"arena-gl-{name}")
        check(f"the GL base draws the {name} room ({t['site']})", sum(means[t["site"]]) > 60 and means[t["site"]] != plain, f"{means[t['site']]} (2D {plain})")
    check("a forest is greener than a crypt, and a volcano redder than an ice cave", means["forest"][1] > means["forest"][2] and means["crypt"][2] > means["crypt"][1] and means["volcano"][0] > means["volcano"][2] and means["ice_cave"][2] > means["ice_cave"][0], str({k: means[k] for k in ("forest", "crypt", "volcano", "ice_cave")}))
    check("the board keeps its isometric size", await page.eval("document.querySelector('canvas[aria-label^=\"The board\"]').width") == iso_size(arena.load(c, arena_id))[0] * 2)
    # No WebGL2: the page draws the pixel tiles and says nothing is wrong.
    script = await page.call("Page.addScriptToEvaluateOnNewDocument", source="const get = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (k, ...r) { return k === 'webgl2' ? null : get.call(this, k, ...r) }")
    await page.call("Page.reload")
    await asyncio.sleep(3.5)
    fallback = await mean_colour(page)
    check("without WebGL2 the room still draws, with the 2D tiles", sum(fallback) > 60, str(fallback))
    await page.call("Page.removeScriptToEvaluateOnNewDocument", identifier=script["identifier"])
    await page.eval("localStorage.removeItem('dungeon-gameplay')")
    await page.call("Page.reload")
    await asyncio.sleep(3)


async def phone_checks(page: Page, c: Path, arena_id: str) -> None:
    """A room in the isometric view is wider than a phone: the board shrinks to 3/4 at most, then scrolls inside its own box (the page never scrolls sideways)."""
    await page.call("Emulation.setDeviceMetricsOverride", width=360, height=740, deviceScaleFactor=2, mobile=True)
    await page.eval("localStorage.setItem('dungeon-hand', JSON.stringify({ scene: true, layout: 'auto' }))")  # a phone hides the scene until asked
    await page.call("Page.reload")
    await asyncio.sleep(3)
    await page.shot("arena-phone")
    canvas = "document.querySelector('canvas[aria-label^=\"The board\"]')"
    wide = await page.eval(f"{canvas}.getBoundingClientRect().width") or 0
    box = await page.eval(f"{canvas}.parentElement.getBoundingClientRect().width") or 0
    natural = await page.eval(f"{canvas}.width / 2")
    check("on a phone the board box fits the screen and the board is at least 3/4 size", 0 < box <= 360 and wide >= 0.74 * natural and await page.eval("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), f"{box} {wide} {natural}")
    check("on a phone nothing scrolls sideways", await page.eval("document.documentElement.scrollWidth <= window.innerWidth + 1"))
    await page.eval("localStorage.removeItem('dungeon-hand')")
    await page.call("Emulation.setDeviceMetricsOverride", width=1500, height=950, deviceScaleFactor=1, mobile=False)


def main() -> int:
    if not shutil.which("google-chrome"):
        print("skipped: Google Chrome is not installed")
        return 0
    if not (REPO / "stage" / "web" / "dist" / "index.html").exists():
        print("skipped: build the web UI first (npm run build in stage/web)")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="visual-arena-"))
    c = campaign(tmp)
    state = fight(c)
    tracker.save_state(c, state)
    sheet = character.load(c, "aragorn")
    sheet["inventory"] = [{"name": "Potion of healing", "quantity": 2}, {"name": "Rope", "quantity": 1}]
    character.save(c, "aragorn", sheet)
    board.start(c, state, ["layout=open", "seed=3"], {})
    tracker.save_state(c, state)
    arena_id = state["active_encounter"]["arena"]
    port, debug = free_port(), free_port()
    app = create_app(campaign_dir=c, dm_command=["sleep", "3600"])
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    chrome = subprocess.Popen(
        ["google-chrome", "--headless=new", f"--remote-debugging-port={debug}", "--no-sandbox", "--window-size=1500,950", "--hide-scrollbars",
         "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", f"--user-data-dir={tmp / 'chrome'}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.5)
        tabs = None
        for _ in range(50):
            try:
                tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{debug}/json").read())
                break
            except OSError:
                time.sleep(0.2)
        tab = next(t for t in tabs if t["type"] == "page")

        async def run() -> None:
            async with websockets.connect(tab["webSocketDebuggerUrl"], max_size=None) as ws:
                page = Page(ws)
                await page.call("Page.enable")
                await page.call("Emulation.setDeviceMetricsOverride", width=1500, height=950, deviceScaleFactor=1, mobile=False)
                await page.call("Page.navigate", url=f"http://127.0.0.1:{port}/")
                await asyncio.sleep(2.5)
                await page.click("Play here")
                await asyncio.sleep(1)
                await page.click("Play all free")
                await asyncio.sleep(1.2)
                os.environ["DUNGEON_STAGE_LOG"] = str(beat.log_path(c))
                await board_checks(page, c, arena_id)
                await foe_turns(page, c, arena_id)
                await aim_checks(page, c, arena_id)
                await dark_room(page, c, arena_id)
                await theme_gallery(page, c, arena_id)
                await gl_base(page, c, arena_id)
                await phone_checks(page, c, arena_id)
        asyncio.run(run())
    finally:
        chrome.terminate()
        server.should_exit = True
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    return 1 if base.FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
