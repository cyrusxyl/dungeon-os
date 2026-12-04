"""Items on the board: the abilities a character gets from its inventory, and the objects that lie on a tile.

An inventory row has a profile when it is in core/data/items.json or carries a `profile` of its own (a DM ruling that was
saved). A profile gives the row an ability in the format of dnd_cli/abilities.py. Using it removes one from the sheet.
Other rows have no card: the player uses them with Improvise. See docs/design/combat-board.md, section 6.
"""

from __future__ import annotations

from pathlib import Path

from dnd_cli import character, dice, item as items
from dnd_cli.combat import records, tracker, wounds
from stage import arena, board


def object_free(state: dict, cid: str) -> bool:
    """Each turn has one free object interaction (pick up, hand over, draw). A new turn clears it."""
    return not state["active_encounter"].get("resources", {}).get(cid, {}).get("object")


def listing(sheet: dict, rec: dict) -> list[dict]:
    """One ability for each inventory row that has a profile."""
    return [ab for it in items.items(sheet) if (ab := it.ability(rec))]


def ally_targets(campaign_dir: Path, state: dict, a: dict, cid: str) -> list[dict]:
    """Who a healing item can go to: the user and each friend next to them."""
    here, out = board.pos(a, cid), []
    for other in a["units"]:
        if tracker.team_of(state, other) != tracker.team_of(state, cid):
            continue
        dist = arena.cheb(here, board.pos(a, other)) * board.TILE_FT
        out.append({"id": other, "name": records.combatant(campaign_dir, state, other)["name"], "dist_ft": dist, "ok": dist <= board.TILE_FT,
                    "why": None if dist <= board.TILE_FT else "Not next to you."})
    return out


def pickups(state: dict, a: dict, cid: str) -> list[dict]:
    """The objects the character can pick up: one next to it for a free object interaction a turn, or a thrown weapon on its own tile
    (that costs only the walk there)."""
    here, free = board.pos(a, cid), object_free(state, cid)
    return [{"id": f"pickup:{i['id']}", "name": f"Pick up {i['name']}", "cost": "free", "kind": "pickup", "source": "board",
             "text": "Walk onto it" if i.get("dropped") else "Free object interaction", "stat": "",
             "why": None if free or i.get("dropped") else "The free object interaction of this turn is used."}
            for i in a["items"] if arena.cheb(here, (i["x"], i["y"])) <= (0 if i.get("dropped") else 1)]


def consume(campaign_dir: Path, cid: str, name: str) -> None:
    sh = character.load(campaign_dir, cid)
    items.remove(sh, name, 1)
    character.save(campaign_dir, cid, sh)


def heal(campaign_dir: Path, state: dict, a: dict, cid: str, ab: dict, target: str | None, rng=None) -> list[str]:
    """Drink or pour a healing item: the user or a creature next to them gets the dice. The checks come first, then the action is spent."""
    if target not in {t["id"] for t in ally_targets(campaign_dir, state, a, cid)}:
        raise board.BoardError("give it to yourself or a friend.")
    if arena.cheb(board.pos(a, cid), board.pos(a, target)) > 1:
        raise board.BoardError("Not next to you.")
    board.spend_ability(campaign_dir, state, cid, ab)
    amount, _ = dice.roll(ab["heal"], rng)
    name = records.combatant(campaign_dir, state, cid)["name"]
    who = records.combatant(campaign_dir, state, target)["name"]
    board.note(a, f"{name} used {ab['name']} on {'themselves' if target == cid else who}")
    return [f"{cid} uses {ab['name']} on {target}.", wounds.heal(campaign_dir, state, target, amount)]


def pick_up(campaign_dir: Path, state: dict, a: dict, cid: str, pick_id: str) -> list[str]:
    obj = next((i for i in a["items"] if f"pickup:{i['id']}" == pick_id), None)
    if obj is None or arena.cheb(board.pos(a, cid), (obj["x"], obj["y"])) > (0 if obj.get("dropped") else 1):
        raise board.BoardError("there is nothing like that within reach." if not (obj and obj.get("dropped")) else "walk onto it first.")
    if not obj.get("dropped") and not object_free(state, cid):
        raise board.BoardError("The free object interaction of this turn is used.")
    sh = character.load(campaign_dir, cid)
    items.add(sh, obj["name"], 1)
    if (w := obj.get("weapon")) and not any(x["name"] == w["name"] for x in sh["weapons"]):
        sh["weapons"].append(w)  # a thrown weapon is an attack again
    character.save(campaign_dir, cid, sh)
    a["items"].remove(obj)
    if not obj.get("dropped"):
        state["active_encounter"].setdefault("resources", {}).setdefault(cid, {})["object"] = True
    board.note(a, f"{records.combatant(campaign_dir, state, cid)['name']} picked up {obj['name']}")
    return [f"{cid} picks up {obj['name']}."]
