"""Campaign difficulty rules: Story, Normal (default), Hard.

One table of numbers read by the rules engine and the stage AI. Old campaigns with no `difficulty`
in `config.json` default to Normal.
"""

from __future__ import annotations

from pathlib import Path

from core.files import read_json

LEVELS = ("Story", "Normal", "Hard")
DEFAULT = "Normal"
_BY_LOWER = {name.lower(): name for name in LEVELS}

# Per-difficulty levers. `None` on an AI weight means keep the style weight from stage/data/arena.json.
RULES: dict[str, dict] = {
    "Story": {
        "ac_delta": -2,
        "hp_scale": 0.75,
        "enemy_crits": "off",
        "ai_kill": 0.0,
        "ai_weak": 0.0,
        "ai_flee_below": 0.35,
        "starting_potions": 3,
        "potion_drop": {"individual": 0.35, "hoard": 0.70},
        "short_rest_floor": 0.5,
        "retreat_tiles": 4,
        "budget_band": "Easy–Medium",
    },
    "Normal": {
        "ac_delta": 0,
        "hp_scale": 1.0,
        "enemy_crits": "no_l1",
        "ai_kill": 2.0,
        "ai_weak": 0.0,
        "ai_flee_below": 0.25,
        "starting_potions": 2,
        "potion_drop": {"individual": 0.20, "hoard": 0.40},
        "short_rest_floor": 0.0,
        "retreat_tiles": 6,
        "budget_band": "Medium–Hard",
    },
    "Hard": {
        "ac_delta": 0,
        "hp_scale": 1.0,
        "enemy_crits": "raw",
        "ai_kill": None,
        "ai_weak": None,
        "ai_flee_below": None,
        "starting_potions": 1,
        "potion_drop": {"individual": 0.10, "hoard": 0.20},
        "short_rest_floor": 0.0,
        "retreat_tiles": 6,
        "budget_band": "Hard–Deadly",
    },
}

# 5e DMG XP thresholds per PC level (index = level - 1): (Easy, Medium, Hard, Deadly).
XP_THRESHOLDS: tuple[tuple[int, int, int, int], ...] = (
    (25, 50, 75, 100),        # L1
    (50, 100, 150, 200),      # L2
    (75, 150, 225, 400),      # L3
    (125, 250, 375, 500),     # L4
    (250, 500, 750, 1100),    # L5
    (300, 600, 900, 1400),    # L6
    (350, 750, 1100, 1700),   # L7
    (450, 900, 1400, 2100),   # L8
    (550, 1100, 1600, 2400),  # L9
    (600, 1200, 1900, 2800),  # L10
    (800, 1600, 2400, 3600),  # L11
    (1000, 2000, 3000, 4500), # L12
    (1100, 2200, 3400, 5100), # L13
    (1250, 2500, 3800, 5700), # L14
    (1400, 2800, 4300, 6400), # L15
    (1600, 3200, 4800, 7200), # L16
    (2000, 3900, 5900, 8800), # L17
    (2100, 4200, 6300, 9500), # L18
    (2400, 4900, 7300, 10900),# L19
    (2800, 5700, 8500, 12700),# L20
)


def normalize(value: str | None) -> str:
    """Validate and normalize a difficulty name (case-insensitive). Empty/None -> Normal."""
    if value is None or not str(value).strip():
        return DEFAULT
    hit = _BY_LOWER.get(str(value).strip().lower())
    if hit is None:
        raise ValueError(f"difficulty must be one of {', '.join(LEVELS)}, not {value!r}.")
    return hit


def for_campaign(campaign_dir: Path | None) -> str:
    """Difficulty of a campaign from its config.json. Missing or unknown -> Normal."""
    if campaign_dir is None:
        return DEFAULT
    cfg = read_json(campaign_dir / "config.json") or {}
    val = cfg.get("difficulty")
    if not isinstance(val, str):
        return DEFAULT
    return _BY_LOWER.get(val.strip().lower(), DEFAULT)


def rules(source: str | Path | None) -> dict:
    """The RULES dict for a difficulty name or campaign directory."""
    name = for_campaign(source) if isinstance(source, Path) else normalize(source)
    return RULES[name]


def encounter_budget(levels: list[int]) -> dict[str, int]:
    """Summed 5e Easy/Medium/Hard/Deadly XP thresholds for a party's levels."""
    totals = [0, 0, 0, 0]
    for lvl in levels:
        row = XP_THRESHOLDS[max(0, min(len(XP_THRESHOLDS) - 1, int(lvl) - 1))]
        for i in range(4):
            totals[i] += row[i]
    return {"easy": totals[0], "medium": totals[1], "hard": totals[2], "deadly": totals[3]}


def count_multiplier(count: int) -> float:
    """5e DMG encounter multiplier by number of hostile monsters."""
    if count <= 1:
        return 1.0
    if count == 2:
        return 1.5
    if count <= 6:
        return 2.0
    if count <= 10:
        return 2.5
    if count <= 14:
        return 3.0
    return 4.0
