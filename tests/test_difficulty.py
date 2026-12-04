"""Tests for the campaign difficulty setting (Story, Normal, Hard) across all rules and AI levers.

Run from the repo root:  .venv/bin/python tests/test_difficulty.py
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from core import difficulty as diff  # noqa: E402
from core.files import read_json, write_json  # noqa: E402
from dnd_cli import campaign as camp, character, creation, item as items, loot, sheet  # noqa: E402
from dnd_cli.commands import session_cmd  # noqa: E402
from dnd_cli.combat import encounters, resolve, tracker  # noqa: E402
from dnd_cli.errors import RulesError  # noqa: E402
from stage import arena, board, foes, hand  # noqa: E402
from tests.test_board import ROOM  # noqa: E402
from tests.test_creation import DATA as CREATE_DATA  # noqa: E402
from tests.test_rules import Fixed, campaign  # noqa: E402

PASS = FAIL = 0


def raises(fn, exc: type[Exception] = Exception) -> str | None:
    try:
        fn()
        return None
    except exc as e:
        return str(e)


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    PASS, FAIL = PASS + bool(cond), FAIL + (not cond)
    print(f"  {'ok  ' if cond else 'FAIL'} {label}{'' if cond or not detail else f'  ({detail})'}")


def set_difficulty(c: Path, value: str | None) -> None:
    path = c / "config.json"
    cfg = read_json(path) or {"campaign_name": "Test", "ruleset": "D&D 5e", "tone": "Heroic", "max_players": 4, "created": "2026-01-01"}
    if value is None:
        cfg.pop("difficulty", None)
    else:
        cfg["difficulty"] = value
    write_json(path, cfg, indent=2)


def add_goblin_npc(c: Path, cid: str = "gob", ac: int = 15, hp: int = 7, xp: int = 50) -> None:
    write_json(c / "world" / "npcs" / f"{cid}.json", {
        "name": "Goblin", "type": "humanoid", "armor_class": ac,
        "hp": {"current": hp, "max": hp}, "speed": "30 ft.", "xp": xp,
        "ability_scores": {"strength": 8, "dexterity": 14, "constitution": 10, "intelligence": 10, "wisdom": 8, "charisma": 8},
        "actions": [{"name": "Scimitar", "attack_bonus": 4, "damage": "1d6+2", "desc": "Melee Weapon Attack: +4 to hit, reach 5 ft."}],
    }, indent=2)


def make_arena(units: dict[str, tuple[int, int]], style: str = "aggressive") -> dict:
    return {
        "w": 12, "h": 8, "grid": list(ROOM), "props": [], "items": [],
        "starts": {"party": [[1, 3]], "foes": [[10, 3]]},
        "units": {k: {"x": x, "y": y} for k, (x, y) in units.items()},
        "look": arena.look_of("tavern"),
        "spec": {"decor": "tavern", "light": "lit", "style": style, "settings": {}},
        "control": {}, "seen": ["1" * 12] * 8,
    }


def test_config_and_campaign() -> None:
    print("difficulty: config, defaults, and create_campaign")
    check("normalize handles case and empty", diff.normalize("story") == "Story" and diff.normalize(None) == "Normal" and diff.normalize("") == "Normal")
    check("normalize rejects unknown value", raises(lambda: diff.normalize("Nightmare")) is not None)
    check("encounter_budget sums L1 party", diff.encounter_budget([1, 1]) == {"easy": 50, "medium": 100, "hard": 150, "deadly": 200})

    orig = camp.CAMPAIGNS_DIR
    with tempfile.TemporaryDirectory() as tmp:
        cdir = Path(tmp) / "campaigns"
        cdir.mkdir()
        shutil.copytree(orig / "template", cdir / "template")
        camp.CAMPAIGNS_DIR = cdir
        try:
            s_def = camp.create_campaign("Default Run")
            s_story = camp.create_campaign("Story Run", difficulty="Story")
            s_hard = camp.create_campaign("Hard Run", difficulty="hard")
            check("default difficulty is Normal", diff.for_campaign(cdir / s_def) == "Normal")
            check("Story difficulty persisted", diff.for_campaign(cdir / s_story) == "Story")
            check("Hard difficulty normalized and persisted", diff.for_campaign(cdir / s_hard) == "Hard")
            check("bad difficulty refused", raises(lambda: camp.create_campaign("Bad", difficulty="Ultra")) is not None)
            # Old campaign with no difficulty field defaults to Normal
            set_difficulty(cdir / s_def, None)
            check("old campaign without difficulty defaults to Normal", diff.for_campaign(cdir / s_def) == "Normal")
        finally:
            camp.CAMPAIGNS_DIR = orig


def test_ac_hp_and_budget_warning() -> None:
    print("difficulty: enemy AC, HP scaling, and encounter budget warning")
    with tempfile.TemporaryDirectory() as tmp:
        for mode, want_ac, want_hp in (("Story", 13, 5), ("Normal", 15, 7), ("Hard", 15, 7)):
            c = campaign(Path(tmp) / mode)
            set_difficulty(c, mode)
            add_goblin_npc(c, "gob", ac=15, hp=7, xp=50)
            state = tracker.load_state(c)
            encounters.start(c, state, ["gob"], ["aragorn"], rng=Fixed(10))
            rec = state["active_encounter"]["monsters"]["gob"]
            check(f"{mode}: goblin AC {want_ac}, HP {want_hp}", rec["ac"] == want_ac and rec["hp"]["max"] == want_hp, str((rec["ac"], rec["hp"])))

        # Story AC floor at 10 and HP min 1
        c = campaign(Path(tmp) / "floor")
        set_difficulty(c, "Story")
        add_goblin_npc(c, "weakling", ac=10, hp=1, xp=10)
        state = tracker.load_state(c)
        encounters.start(c, state, ["weakling"], ["aragorn"], rng=Fixed(10))
        rec = state["active_encounter"]["monsters"]["weakling"]
        check("Story AC never drops below 10 and HP never below 1", rec["ac"] == 10 and rec["hp"]["max"] == 1)

        # Deadly XP budget warning for L1 PC
        c = campaign(Path(tmp) / "deadly")
        set_difficulty(c, "Normal")
        sh = character.load(c, "aragorn")
        sh["level"] = 1
        character.save(c, "aragorn", sh)
        add_goblin_npc(c, "ogre_boss", ac=11, hp=59, xp=450)
        state = tracker.load_state(c)
        lines = encounters.start(c, state, ["ogre_boss"], ["aragorn"], rng=Fixed(10))
        check("exceeding Deadly XP emits a warning line", any("exceeds Deadly" in ln for ln in lines), str(lines))


def test_enemy_crits() -> None:
    print("difficulty: enemy crits (Story off, Normal off at L1 / RAW at L2+, Hard RAW)")
    with tempfile.TemporaryDirectory() as tmp:
        for mode, pc_level, want_crit in (
            ("Story", 1, False),
            ("Story", 2, False),
            ("Normal", 1, False),
            ("Normal", 2, True),
            ("Hard", 1, True),
        ):
            c = campaign(Path(tmp) / f"{mode}_{pc_level}")
            set_difficulty(c, mode)
            sh = character.load(c, "aragorn")
            sh["level"] = pc_level
            sh["hp"] = {"current": 30, "max": 30, "temp": 0}
            character.save(c, "aragorn", sh)
            add_goblin_npc(c, "gob", ac=15, hp=7)
            state = tracker.load_state(c)
            encounters.start(c, state, ["gob"], ["aragorn"], rng=Fixed(10))
            # Nat 20 attack, damage rolls 4 (normal: 4+2=6; crit: 4+4+2=10)
            lines = resolve.attack(c, state, "gob", "Scimitar", "aragorn", rng=Fixed(20, 4, 4))
            is_crit = any("CRITICAL HIT" in ln for ln in lines)
            dmg = 30 - character.load(c, "aragorn")["hp"]["current"]
            check(f"{mode} vs L{pc_level} PC: crit={want_crit}", is_crit == want_crit and dmg == (10 if want_crit else 6), str((lines[0], dmg)))

        # PC crits still work on Story
        c = campaign(Path(tmp) / "pc_story")
        set_difficulty(c, "Story")
        add_goblin_npc(c, "gob", ac=15, hp=30)
        state = tracker.load_state(c)
        encounters.start(c, state, ["gob"], ["aragorn"], rng=Fixed(10))
        lines = resolve.attack(c, state, "aragorn", "Longsword", "gob", rng=Fixed(20, 5, 5))
        check("PC nat 20 still crits on Story", any("CRITICAL HIT" in ln for ln in lines))


def test_potions_and_loot() -> None:
    print("difficulty: bonus-action potions, starting kit, and loot potion drops")
    # 5e 2024: all healing potions are bonus action
    table = read_json(REPO / "core" / "data" / "items.json")
    check("all 4 healing potions cost bonus action",
          all(table[k]["cost"] == "bonus" for k in ("potion of healing", "potion of greater healing", "potion of superior healing", "potion of supreme healing")))

    # Starting kit: Story 3, Normal 2, Hard 1
    def fetch(ep: str) -> dict:
        if ep not in CREATE_DATA:
            raise RulesError(f"missing {ep}")
        return CREATE_DATA[ep]

    with tempfile.TemporaryDirectory() as tmp:
        for mode, want_qty in (("Story", 3), ("Normal", 2), ("Hard", 1), (None, 2)):
            c = Path(tmp) / f"kit_{mode or 'missing'}"
            (c / "characters").mkdir(parents=True)
            write_json(c / "state.json", {"game_time": "Day 1", "location": "Town", "party_status": "Exploring"})
            set_difficulty(c, mode)
            creation.create(c, fetch, "hero", player="p1", name="Hero", race="elf", cls="fighter", background="acolyte",
                            scores="15,14,13,12,10,8", assign="str,dex,con,int,wis,cha", skills="athletics,survival")
            sh = character.load(c, "hero")
            row = items.find(sh, "Potion of Healing")
            check(f"{mode or 'missing'} starting kit gives {want_qty} Potions of Healing",
                  row is not None and row.quantity == want_qty, str(row))

    # Loot potion drop rates: Story > Normal > Hard
    def count_potions(kind: str, mode: str) -> int:
        return sum(1 for s in range(300) for it in loot.roll(1, kind, seed=s, difficulty=mode)["items"]
                   if (it.get("name") or "").lower() == "potion of healing")

    ind_s, ind_n, ind_h = count_potions("individual", "Story"), count_potions("individual", "Normal"), count_potions("individual", "Hard")
    hrd_s, hrd_n, hrd_h = count_potions("hoard", "Story"), count_potions("hoard", "Normal"), count_potions("hoard", "Hard")
    check("individual potion drops: Story > Normal > Hard > 0", ind_s > ind_n > ind_h > 0, str((ind_s, ind_n, ind_h)))
    check("hoard potion drops: Story > Normal > Hard", hrd_s > hrd_n > hrd_h, str((hrd_s, hrd_n, hrd_h)))
    check("beasts still drop no potions on Story", not loot.roll(1, "individual", seed=1, creature_type="beast", difficulty="Story")["items"])


def test_short_rest_floor() -> None:
    print("difficulty: short rest floor")
    def wounded_l1() -> dict:
        return {
            "name": "Pip", "class": "Rogue", "level": 1, "hp": {"current": 1, "max": 10, "temp": 0},
            "hit_dice": {"total": 1, "remaining": 0, "type": "d8"},
            "ability_scores": {"strength": 10, "dexterity": 12, "constitution": 12, "intelligence": 10, "wisdom": 10, "charisma": 10},
            "death_saves": {"successes": 0, "failures": 0},
        }

    s = wounded_l1()
    sheet.short_rest(s, 0, difficulty="Story")
    check("Story short rest at 0 hit dice heals to at least 50% max HP", s["hp"]["current"] == 5, str(s["hp"]))

    n = wounded_l1()
    sheet.short_rest(n, 0, difficulty="Normal")
    check("Normal L1 short rest at 0 hit dice gives breather heal", n["hp"]["current"] == 6, str(n["hp"]))

    h = wounded_l1()
    sheet.short_rest(h, 0, difficulty="Hard")
    check("Hard short rest at 0 hit dice heals 0", h["hp"]["current"] == 1, str(h["hp"]))


def test_foe_ai_and_retreat() -> None:
    print("difficulty: foe AI weights/flee and board Retreat")
    with tempfile.TemporaryDirectory() as tmp:
        # Story: aggressive goblin at 2/7 HP (~28%) flees (< 35%); Normal: fights on at 3/7 (> 25%) and flees at 1/7 (< 25%); Hard: fights at 1/7
        for mode, hp_cur, want_flee in (("Story", 2, True), ("Normal", 3, False), ("Normal", 1, True), ("Hard", 1, False)):
            c = campaign(Path(tmp) / f"ai_{mode}_{hp_cur}")
            set_difficulty(c, mode)
            add_goblin_npc(c, "gob", ac=15, hp=7)
            state = tracker.load_state(c)
            encounters.start(c, state, ["gob"], ["aragorn"], rng=Fixed(10))
            state["active_encounter"]["monsters"]["gob"]["hp"]["current"] = hp_cur
            state["active_encounter"]["monsters"]["gob"]["hp"]["max"] = 7
            state["active_encounter"]["current_turn"] = "gob"
            a = make_arena({"aragorn": (2, 3), "gob": (4, 3)}, style="aggressive")
            intent = foes.describe(c, state, a, "gob")
            check(f"{mode} AI at {hp_cur}/7 HP: flee={want_flee}", (intent["kind"] == "flee") == want_flee, str(intent))

        # Board Retreat distance: Story 4 tiles (20 ft), Normal/Hard 6 tiles (30 ft)
        for mode, dist_tiles, want_ok in (("Story", 3, False), ("Story", 4, True), ("Normal", 4, False), ("Normal", 6, True), ("Hard", 5, False), ("Hard", 6, True)):
            c = campaign(Path(tmp) / f"retreat_{mode}_{dist_tiles}")
            set_difficulty(c, mode)
            add_goblin_npc(c, "gob", ac=15, hp=7)
            state = tracker.load_state(c)
            encounters.start(c, state, ["gob"], ["aragorn"], rng=Fixed(10))
            state["active_encounter"]["current_turn"] = "aragorn"
            a = make_arena({"aragorn": (1, 3), "gob": (1 + dist_tiles, 3)})
            ab = next(x for x in hand.listing(c, state, a, "aragorn") if x["id"] == "retreat")
            check(f"{mode} retreat at {dist_tiles} tiles: allowed={want_ok}", (ab["why"] is None) == want_ok, str(ab["why"]))
            if want_ok:
                xp_before = character.load(c, "aragorn").get("experience_points", 0)
                out = board.retreat(c, state, a, "aragorn")
                check(f"{mode} retreat ends combat with no XP and returns DM prompt",
                      state["active_encounter"] is None and character.load(c, "aragorn").get("experience_points", 0) == xp_before and "[combat]" in out["prompt"])


def test_session_brief_budget() -> None:
    print("difficulty: session brief includes difficulty and encounter XP budget")
    with tempfile.TemporaryDirectory() as tmp:
        c = campaign(Path(tmp) / "brief")
        set_difficulty(c, "Story")
        for hero in ("aragorn", "legolas"):
            sh = character.load(c, hero)
            sh["level"] = 1
            character.save(c, hero, sh)
        text = session_cmd.brief(c)
        check("brief prints Story difficulty and target band", "Difficulty: Story (target Easy–Medium)" in text, text[:300])
        check("brief prints L1 2-PC encounter XP budget", "Easy 50, Medium 100, Hard 150, Deadly 200" in text, text[:300])


def main() -> int:
    test_config_and_campaign()
    test_ac_hp_and_budget_warning()
    test_enemy_crits()
    test_potions_and_loot()
    test_short_rest_floor()
    test_foe_ai_and_retreat()
    test_session_brief_budget()
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
