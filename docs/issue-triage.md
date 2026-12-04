# Issue triage (2026-12-03)

Rank: by user impact, then risk of leaving it, then size. Size: S, M or L. "Fixed" means a commit on this branch.

| Rank | Issue | Size | Reason |
|---|---|---|---|
| 1 | #41 No character card on some turns | M | Players cannot act. Not reproduced. Skipped: needs a repro first. First step: `useHand` error text and logging in `hand_read`. |
| 2 | #42 Shove does not move or prone | S | A core action looks broken. Fixed: no room to push gives prone, the outcome goes to the feed. The player's push-or-prone pick is not built (see Questions). |
| 3 | #37 HP spoils the roll; no target highlight | M | Hurts every fight. Skipped: web only, needs a shared "rolling" signal and a browser check. |
| 4 | #19 Area attack draws in a bystander with no question | S | Unwanted fights. Fixed: one question for the whole area. |
| 5 | #7 Roll window stuck on "Wait for the DM" | M | Blocks a roll. Skipped: needs a real browser to confirm. |
| 6 | #26 Old cells.json can overlay a newer scene | M | Wrong positions after a restore. Skipped: needs a stamp format (see Questions). |
| 7 | #18 Hit chance 5% low with a +1 weapon | S | Wrong information. Fixed. |
| 8 | #38 Attack and damage animation | L | Feature. Needs new roll fields and canvas work. |
| 9 | #40 Death-save prompt for a downed character | M | Low priority by the issue. Web only. |
| 10 | #39 XP and level progress in the UI | M | Feature. Data exists. |
| 11 | #6 audit repair: recompute totals | S | Looks already done: `audit.fix` calls `sheet.retotal`. Skipped: the owner should check and close. |
| 12 | #30 Same perk twice toggles together | S | Rare. Web grouping. |
| 13 | #31 Tests for gear and equip CLI | M | Tests only. |
| 14 | #8 Test pc_say logging; run web lint | S | Tests only. Web lint now passes in `scripts/check`. |
| 15 | #32, #13 Test flakes | M | Cannot reproduce. Skipped: needs repeated runs. All suites passed here. |
| 16 | #24, #23, #22 Refactors (confirm flow, `is_foe`, bystander as unit) | M | No user impact now. #22 changes the data model. |
| 17 | #33 Typed Item layer | L | Large refactor. The design is decided in the issue. |
| 18 | #21 Custom factions | M | Needs a DM verb: design call. |
| 19 | #25 Down pose sprite | M | Art. |
| 20 | #16 BG3 licence check | S | Human task: read Larian's terms. Not code. |
| 21 | #10 Match perks to BG3 | L | Needs #16 and a pak reader. |
| 22 | #3 Home server | L | On hold until the hardware exists. |
| 23 | #2, #1 BG3 races, first perk list | L | P4. #1 may be done (`stage/data/perks.json` exists). |

## Second pass: #43 to #48

Branch `sal/wf3afe396-d`. Same rank rule. #37 to #42 are fixed on main; #41 is fixed by `Fix #41: attack without reach or range`.

| Rank | Issue | Size | Reason |
|---|---|---|---|
| 1 | #47 Downed character stalls the fight | S | Blocks every fight with a downed PC. Fixed: the stage rolls the death save and ends the turn. The optional "roll it myself" setting is not built (no new settings). |
| 2 | #44 Party member with no player stalls the fight | S | Blocks the fight. Fixed: the stage skips an away or ownerless PC, with a feed line. Not built: the per-seat options (play as NPC, timeout). See Questions. |
| 3 | #48 Turn bar skips enemy turns | S | Wrong information every round. Fixed: root cause was one pump step that played and ended the turn together. The turn now stays on the creature for one more step. |
| 4 | #46 Opportunity attack plays after the walk | S | Wrong order on screen. Fixed: the board holds cells while a roll plays, so the walk starts after the attack. The rules order on the server was already right. |
| 5 | #43 Action feedback gaps (Shove, Hide, spells, Improvise, Rage) | L | Eight separate requests. Skipped: design call, see Questions. |
| 6 | #45 Thrown weapons: animation, label, dropped item | L | Needs a prop and pick-up model for items on the ground. Skipped: design call, see Questions. |

## Questions for the owner

- #44: when nobody plays a party member, which default do you want: skip the turn (built), or the stage plays it like a companion (attack, heal)? Per seat or one rule for the table? Should the player take control back at any time?
- #43: which of the eight items first? Cheapest are: let the newest feed line wrap, send Hide, spell and End-turn lines to the feed, and show condition icons on the board. A Shove roll window needs a "contest" roll kind.
- #45: should a thrown weapon stay on the ground as a prop that a character can pick up? Who picks it up, and does it cost movement or an action? Do returning weapons (a hammer) need a flag in the item data?


- #42: should a won Shove let the player pick push or prone (UI choice)? Now: push if there is room, else prone.
- #26: stamp `cells.json` with the log `seq` or with a byte offset? Which log line counts as a match?
- #21: what verb should the DM use for a faction pair?

## Not checked

- #44: the seat wiring in `board_step` (seats to `absent`) has no test. `pump_step` itself has.
- #46: no browser check of the order (attack, then walk). The hold is tested on the data only (`check/arena.check.ts`). The old browser suites pass.
- #47: the death-save turn bar text from #40 is not reachable on a board now (the turn passes in one step). It still shows in a fight the DM runs.

- #41, #7, #37: no real browser run.
- #19: only the hand path (`hand.act`) asks. I did not check other callers of `use_zone`.
