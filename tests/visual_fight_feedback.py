"""What a fight shows around a roll, in a real browser: HP waits for the roll window, a target in the list is ringed on the board.

Run from the repo root:  .venv/bin/python tests/visual_fight_feedback.py [screenshot-dir]
Needs Google Chrome and a built web UI (`npm run build` in stage/web). It skips (exit 0) without them.
"""

from __future__ import annotations

import asyncio
import re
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
from dnd_cli.combat import encounters, resolve, tracker  # noqa: E402
from stage import arena, beat, board  # noqa: E402
from stage.server import create_app  # noqa: E402
from test_rules import Fixed, campaign, fight  # noqa: E402
from visual_roll_window import Page, check, free_port  # noqa: E402
import visual_roll_window as base  # noqa: E402

MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = shutil.which("google-chrome") or (MAC_CHROME if Path(MAC_CHROME).exists() else None)
CANVAS = "document.querySelector('canvas[aria-label^=\"The board\"]')"
# The ring colour of a pointed-at target (#ffd24a) as pixels on the board.
def pixels(r: int, g: int, b: int) -> str:
    return f"(() => {{ const c = {CANVAS}; const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i] === {r} && d[i + 1] === {g} && d[i + 2] === {b}) n++; return n }})()"


RING = f"(() => {{ const c = {CANVAS}; const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i] === 255 && d[i + 1] === 210 && d[i + 2] === 74) n++; return n }})()"


NUMBER = pixels(255, 107, 94)  # the damage number (#ff6b5e)


async def move_to(page: Page, selector: str) -> None:
    r = await page.eval(f"(() => {{ const r = {selector}.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2] }})()")
    await page.call("Input.dispatchMouseEvent", type="mouseMoved", x=r[0], y=r[1])


async def rolling(page: Page) -> bool:
    """The roll window of a fight sits in the strip under the board."""
    return bool(await page.eval("Boolean(document.querySelector('.dice-pop'))"))


async def hp_of(page: Page, who: str) -> str:
    return await page.eval(f"(document.querySelector('[aria-label=\"Turn order\"] li[title^=\"{who}:\"]')?.title || '').split(': ')[1]?.split(' HP')[0] || ''")


async def scenarios(page: Page, c: Path, arena_id: str) -> None:
    beat.append(c, [{"type": "arena", "arena": arena_id}, {"type": "dm_status", "status": "idle"}])
    await asyncio.sleep(2.5)
    state = tracker.load_state(c)
    a = arena.load(c, arena_id)
    ax, ay = board.pos(a, "aragorn")
    free = next(cell for cell in ((ax + 1, ay), (ax + 1, ay + 1), (ax, ay + 1), (ax - 1, ay), (ax, ay - 1)) if cell not in arena.blocked_cells(a)
                and cell not in board.occupied(c, state, a))
    a["units"]["goblin#1"] = {"x": free[0], "y": free[1]}
    arena.save(c, arena_id, a)
    beat.append(c, [{"type": "arena_updated", "arena": arena_id}])
    await asyncio.sleep(1)

    print("a target in the list is ringed on the board")
    check("the Longsword card is clicked", await base.click_card(page, "Longsword"))
    await asyncio.sleep(0.6)
    before = await page.eval(RING)
    await move_to(page, "[...document.querySelectorAll('[aria-label^=\"Targets for\"] button')].find(b => b.textContent.includes('· 5 ft') && !b.disabled)")
    await asyncio.sleep(0.5)
    await page.shot("target-ringed")
    check("no ring before the pointer is on a target", before == 0, str(before))
    check("the ring shows when the pointer is on the goblin next to Aragorn", await page.eval(RING) > 20, str(await page.eval(RING)))
    await page.call("Input.dispatchMouseEvent", type="mouseMoved", x=5, y=5)
    await asyncio.sleep(0.5)
    check("and goes when it leaves", await page.eval(RING) == 0)
    await page.eval("[...document.querySelectorAll('[aria-label^=\"Targets for\"] button')].find(b => b.textContent.trim() === 'Cancel')?.click()")

    print("HP waits for the roll window")
    before = await hp_of(page, "Aragorn")
    state = tracker.load_state(c)
    os.environ["DUNGEON_STAGE_LOG"] = str(beat.log_path(c))  # the server clears it after its own board calls
    resolve.attack(c, state, "goblin#1", "scimitar", "aragorn", rng=Fixed(20, 3, 4), cost=None, catch_up=False, secret=False)
    tracker.save_state(c, state)
    after = f"{character.load(c, 'aragorn')['hp']['current']}/{character.load(c, 'aragorn')['hp']['max']}"
    beat.append(c, [{"type": "dm_status", "status": "busy"}])
    await asyncio.sleep(0.4)
    beat.append(c, [{"type": "dm_status", "status": "idle"}, {"type": "arena_updated", "arena": arena_id}])
    await asyncio.sleep(1.2)
    await page.shot("hp-held")
    check("the sheet lost HP", after != before, f"{before} -> {after}")
    check("the roll window is open", await rolling(page))
    check("the turn bar still shows the HP from before the roll", await hp_of(page, "Aragorn") == before, f"{await hp_of(page, 'Aragorn')} vs {before}")
    early = 0  # the damage number must not show while the window is open
    late = 0
    for _ in range(200):
        open_ = await rolling(page)
        n = await page.eval(NUMBER)
        if open_:
            early += n
        elif n:
            late = n
            await page.shot("blow")
            break
        await asyncio.sleep(0.1)
    check("no damage number on the board while the roll window is open", early == 0, str(early))
    check("when the window closes, the damage number floats over the target", late > 0, str(late))
    await asyncio.sleep(1.5)
    check("it fades after a moment", await page.eval(NUMBER) == 0)
    await page.shot("hp-shown")
    check("when the window closes the bar shows the new HP", await hp_of(page, "Aragorn") == after, f"{await hp_of(page, 'Aragorn')} vs {after}")


async def xp_scenario(page: Page, c: Path) -> None:
    print("XP and progress to the next level")
    for who, xp in (("aragorn", 1000), ("legolas", 2700)):  # both are level 3: the next level starts at 2700
        sheet = character.load(c, who)
        sheet["experience_points"] = xp
        character.save(c, who, sheet)
    beat.append(c, [{"type": "dm_status", "status": "busy"}])
    await asyncio.sleep(0.4)
    beat.append(c, [{"type": "dm_status", "status": "idle"}])
    await asyncio.sleep(1.5)
    await page.shot("xp")
    bars = await page.eval("[...document.querySelectorAll('[aria-label=Experience]')].map(e => e.innerText.replace(/\\s+/g, ' '))")
    check("each party card shows XP over the next level", any("XP 1000/2700" in b for b in bars) and any("XP 2700/2700" in b for b in bars), str(bars))
    check("only the character with enough XP has the badge", [("Level up ready" in b) for b in bars] == [False, True], str(bars))


async def death_scenario(page: Page, c: Path) -> None:
    print("a downed character's turn rolls its death save and passes")
    sheet = character.load(c, "aragorn")
    sheet["hp"]["current"] = 0
    sheet["death_saves"] = {"successes": 1, "failures": 1}
    character.save(c, "aragorn", sheet)
    beat.append(c, [{"type": "dm_status", "status": "busy"}])
    await asyncio.sleep(0.4)
    beat.append(c, [{"type": "dm_status", "status": "idle"}])
    await asyncio.sleep(2.5)
    await page.shot("death-save")
    bar = await page.eval("document.querySelector('[aria-label=\"Turn order\"]')?.innerText || ''")
    check("the feed shows the death save and the turn has passed", "Death Saving Throw" in bar and "Legolas's turn" in bar, bar.replace("\n", " | "))
    pips = await page.eval("[...document.querySelectorAll('[aria-label^=\"Death saves\"]')].map(e => e.getAttribute('aria-label'))")
    marks = [int(n) for n in re.findall(r"\d+", pips[0])] if len(pips) == 1 else []  # the die is random: one more mark than the two it had
    check("the party card shows one more death-save mark (none if the die was a 20: back up)", sum(marks) == 3 or pips == [], str(pips))


async def thrown_scenario(page: Page, c: Path, arena_id: str) -> None:
    print("a thrown weapon lies on the board")
    sheet = character.load(c, "aragorn")
    sheet["weapons"].append({"name": "Dart", "item": "Dart", "attack_bonus": 4, "damage": "1d4+2", "damage_type": "piercing", "properties": ["finesse", "thrown"], "equipped": True})
    sheet["inventory"].append({"name": "Dart", "quantity": 1})
    character.save(c, "aragorn", sheet)
    state = tracker.load_state(c)
    a = arena.load(c, arena_id)
    ax, ay = board.pos(a, "aragorn")
    far = next(cell for d in (3, 2, 4) for cell in ((ax + d, ay), (ax, ay + d), (ax - d, ay), (ax, ay - d))
               if 0 <= cell[0] < a["w"] and 0 <= cell[1] < a["h"] and cell not in arena.blocked_cells(a) and cell not in board.occupied(c, state, a))
    a["units"]["goblin#2"] = {"x": far[0], "y": far[1]}
    lines = board.attack(c, state, a, "aragorn", "Dart", "goblin#2", rng=Fixed(15, 3))
    arena.save(c, arena_id, a)
    tracker.save_state(c, state)
    beat.append(c, [{"type": "arena_updated", "arena": arena_id}])
    await asyncio.sleep(2)
    await page.shot("thrown")
    items = await page.eval(f"fetch('/api/arena/{arena_id}').then(r => r.json()).then(v => v.items.filter(i => i.name === 'Dart').map(i => i.name + '@' + i.x + ',' + i.y))")
    check("the dart is an item of the board the browser gets, next to the goblin", len(items) == 1 and items[0].startswith("Dart@")
          and arena.cheb(tuple(int(n) for n in items[0][5:].split(",")), far) == 1, f"{items} {lines[:1]}")


async def note_scenario(page: Page) -> None:
    print("a refusal stays on the board long enough to read")
    await base.click_card(page, "Shove")  # the shove used the bonus action: the card is off, and says why
    await asyncio.sleep(6)
    note = await page.eval("[...document.querySelectorAll('span')].map(e => e.textContent).find(t => t.includes('bonus action is used')) || ''")
    check("the reason is still shown six seconds later (it was gone after four)", "bonus action is used" in note, note)


async def feed_scenario(page: Page, c: Path) -> None:
    print("the newest line of the feed is whole")
    text = "Aragorn shoves Guard: 3 against 11. Nowhere to go, so the Guard is knocked prone and cannot stand again until it spends half of its movement"
    beat.append(c, [{"type": "feed", "text": text}])
    await asyncio.sleep(1)
    await page.shot("feed-wrap")
    cut = await page.eval("(() => { const li = [...document.querySelectorAll('[aria-label=\"What just happened\"] li')].at(-1); return li ? [li.textContent, li.scrollWidth > li.clientWidth, li.getBoundingClientRect().height] : null })()")
    check("the newest line shows all its words, on more than one line", cut and cut[0] == text and not cut[1] and cut[2] > 24, str(cut))


async def condition_scenario(page: Page, c: Path, arena_id: str) -> None:
    print("a condition shows as a chip under the unit")
    chip = pixels(255, 179, 71)  # the chip colour (#ffb347)
    before = await page.eval(chip)
    state = tracker.load_state(c)
    encounters.condition(state, "goblin#2", "add", "prone")
    tracker.save_state(c, state)
    beat.append(c, [{"type": "arena_updated", "arena": arena_id}])
    await asyncio.sleep(1.5)
    await page.shot("condition-chip")
    after = await page.eval(chip)
    check("no chip without a condition, a chip after prone", before == 0 and after > 40, f"{before} -> {after}")


async def shove_scenario(page: Page, c: Path, arena_id: str) -> None:
    print("a shove has a roll window, and its result floats over the target")
    grey = pixels(216, 216, 216)  # the word of a shove the target holds (#d8d8d8)
    state = tracker.load_state(c)
    state["active_encounter"]["resources"]["aragorn"] = {}
    a = arena.load(c, arena_id)
    board.require_turn(state, "aragorn")
    os.environ["DUNGEON_STAGE_LOG"] = str(beat.log_path(c))
    board.shove(c, state, a, "aragorn", "goblin#1", rng=Fixed(1, 20))  # Aragorn rolls a 1: the goblin holds its ground
    tracker.save_state(c, state)
    arena.save(c, arena_id, a)
    os.environ.pop("DUNGEON_STAGE_LOG", None)
    beat.append(c, [{"type": "arena_updated", "arena": arena_id}])
    early, late = 0, 0
    for _ in range(200):
        open_ = await rolling(page)
        n = await page.eval(grey)
        if open_:
            early += n
        elif n:
            late = n
            await page.shot("shove-holds")
            break
        await asyncio.sleep(0.1)
    check("the roll window has opened for the shove", early == 0 and late > 0, f"{early} {late}")
    check("when it closes the word floats over the goblin", late > 0, str(late))


async def area_scenario(page: Page, c: Path, arena_id: str) -> None:
    print("an area spell shows what each creature took")
    await asyncio.sleep(2.5)  # the word of the shove before has faded
    grey = pixels(216, 216, 216)
    state = tracker.load_state(c)
    os.environ["DUNGEON_STAGE_LOG"] = str(beat.log_path(c))
    resolve.save(c, state, ["goblin#1", "goblin#2"], "dexterity", 13, damage_expr="2d6", damage_type="fire", rng=Fixed(3, 3, 1, 20), attacker="aragorn")
    tracker.save_state(c, state)
    os.environ.pop("DUNGEON_STAGE_LOG", None)
    beat.append(c, [{"type": "arena_updated", "arena": arena_id}])
    early, red, saved = 0, 0, 0
    for _ in range(300):
        open_ = await rolling(page)
        r, g = await page.eval(NUMBER), await page.eval(grey)
        if open_:
            early += r + g
        elif r or g:
            red, saved = max(red, r), max(saved, g)
            if red and saved:
                await page.shot("area-blows")
                break
        await asyncio.sleep(0.1)
    check("nothing floats while the save window is open", early == 0, str(early))
    check("then the goblin that failed shows its damage and the one that saved shows Saved", red > 0 and saved > 0, f"{red} {saved}")


async def seat_mode_scenario(page: Page) -> None:
    print("a seat chooses what the stage does when nobody plays it")
    pick = """(() => { const s = document.querySelector('select[aria-label="When nobody plays you"]'); if (!s) return null;
        Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(s, 'roll'); s.dispatchEvent(new Event('change', { bubbles: true })); return s.options.length })()"""
    check("each seat has the three choices, and skip is the first", await page.eval("document.querySelector('select[aria-label=\"When nobody plays you\"]')?.value") == "skip")
    check("a choice is sent", await page.eval(pick) == 3)
    await asyncio.sleep(1.2)
    await page.shot("seat-mode")
    modes = await page.eval("[...document.querySelectorAll('select[aria-label=\"When nobody plays you\"]')].map(s => s.value)")
    check("the choice comes back from the server and stays", modes[0] == "roll", str(modes))


def main() -> int:
    if not CHROME:
        print("skipped: Google Chrome is not installed")
        return 0
    if not (REPO / "stage" / "web" / "dist" / "index.html").exists():
        print("skipped: build the web UI first (npm run build in stage/web)")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="visual-feedback-"))
    c = campaign(tmp)
    state = fight(c)
    tracker.save_state(c, state)
    board.start(c, state, ["layout=open", "seed=3"], {})
    tracker.save_state(c, state)
    arena_id = state["active_encounter"]["arena"]
    port, debug = free_port(), free_port()
    app = create_app(campaign_dir=c, dm_command=["sleep", "3600"])
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    chrome = subprocess.Popen(
        [CHROME, "--headless=new", f"--remote-debugging-port={debug}", "--no-sandbox", "--window-size=1500,950", "--hide-scrollbars",
         f"--user-data-dir={tmp / 'chrome'}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
                await scenarios(page, c, arena_id)
                await thrown_scenario(page, c, arena_id)
                await shove_scenario(page, c, arena_id)
                await area_scenario(page, c, arena_id)
                await condition_scenario(page, c, arena_id)
                await feed_scenario(page, c)
                await note_scenario(page)
                await xp_scenario(page, c)
                await seat_mode_scenario(page)
                await death_scenario(page, c)
        asyncio.run(run())
    finally:
        chrome.terminate()
        server.should_exit = True
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    return 1 if base.FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
