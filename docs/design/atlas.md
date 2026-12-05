# Endless Dungeon Atlas: decisions

Step 0 of the atlas work plan. This file maps the atlas study onto the repo. It records the owner decisions. It does not change code. The owner signs it off before step 1 starts.

Sources: the atlas handoff doc, the Theme Review (visual target), and the real code read on 2026-12-03. Python is the only generator and it is canonical. The browser prototype is a design study and a source of tables only.

## Owner decisions

Do not reopen these without asking the owner.

- Story leads. The generator fills in. The DM can pin any axis or region. A fully generated campaign stays possible.
- The atlas is a graph, not a hex map. It is the region level of `dungeon-crawl.md`.
- Crawl and arena rules stay as they are: the 15 × 9 window, fog and sight, the wall cut rule.
- 14 themes. Four are new outdoor themes: forest, marsh, shore, blight. `fungal` is shown as "Underdark". The key stays.
- Pixel sprites stay over the 3D views. There is no 3D figure art yet.
- World size is configurable. The default is bounded: a radius and a tier cap. Both come from the campaign size (see "Reachability and bounds").
- Region mix is per theme. It lives in Python, on the map.
- A node is written at reveal. It is never a hidden place. DM pins live in `map["gen"]["pins"]`, never in `map["places"]`.
- No theme clustering in step 1. Step 4 gets an optional neighbor-bias pass.
- Tier sets danger, target CR and loot tier. Difficulty shifts the effective tier.
- Travel time is one short value per map, less than one day.
- `map gen` can run on a map that already has places.
- Acts stay out of stage code. The DM calls `map gen mix=...` at an act change.
- Outdoor region edges can be a gate or an open trail edge. Support both.
- Deferred: beasts, camp theme, city theme, forge and mine merge.
- Rename the axis `faction` to `inhabitants`.
- **Approved on 2026-12-03:** the procedural top-down crawl view, and the procedural 3D arena as the Theme Review shows it.
- No commit until the owner asks.

## Map to the repo

| Atlas | Repo | Rule |
|---|---|---|
| World graph | A map file, `stage/maps/<map>.json` | One generated map is one atlas. |
| Node `{cx, cy}` | A place, `at = [2 * cx, 2 * cy]` | The `2` is `STEP` in `stage/maps.py`. A node whose `at` is taken is skipped. |
| Edge | A route | `travel` is `map["gen"]["travel"]`, one value per map. The DM can override an edge with `map route travel=`. |
| `genRegion` interior | A site, `stage/sites/<place-id>.json` | Made on first entry. A site id is its place id. |
| Region recipe | `spec["atlas"]` of the place, then of the site | See "Freeze" and "Spec keys". |
| Points of interest | `site["pois"]` | The DM adds POIs as today. The generator adds loot and landmarks as POIs. |
| Door and gate | `site["gates"]` | New. See "Gates". |
| World config | `map["gen"]` | `{seed, mix, radius, tier_cap, travel, pins}`. Tables are in `stage/data/atlas.json`. |
| Pins | `map["gen"]["pins"]` | A dict keyed `"cx,cy"`: `{name, theme, ...}`. See "Pins". |

Place ids are `<map>-<cx>_<cy>`. A negative number takes the prefix `n`, as in `wilds-3_n2`. This passes `SLUG_RE`. The name of a place is final after reveal. The DM names a node before reveal with `pin=<cx>,<cy>:name=...` (see "Pins"). Without a pin, the name comes from the id.

### Two choices that differ from the handoff

1. **A generated node is not a hidden place.** The handoff makes every node a hidden place. This design writes a place only when the party first sees its gate. Before that, the node does not exist in `places`. The map file then holds nothing secret about unrevealed nodes in `places`. The hidden state and its leak risk are gone. A story place that the DM wants hidden still uses `map place hidden=yes`, as today. The owner accepted this on 2026-12-03.
2. **No value noise for themes.** The theme of a node is a weighted draw from `gen.mix`. The draw uses a seeded hash of the node. A uniform hash makes the shares exact, so rank equalization is not needed. The old `themeAt` decision tree is not ported. This also removes the "no frozen or outdoor themes far from the start" fault, because the tree is gone.

Regions of one theme do not cluster by default. `map gen cluster=<0 to 10>` turns on the neighbour bias (step 4). The weight of a theme in the draw is its mix weight times `1 + cluster × n`, where `n` is the number of revealed neighbours of that theme. `cluster` is stored in `map["gen"]` and is off (0) by default. With it off, the shares are the mix.

## Layout and generator reuse

`stage/crawl.py` already has `_gen_rooms` and `_gen_cave`. Do not port the prototype versions of these two layouts.

- `rooms`: reuse `_gen_rooms`.
- `cave` and `glade`: reuse `_gen_cave`. Add one parameter, the wall density. The default stays 0.45. A glade uses 0.30.
- `hub`, `gallery`, `maze`: new functions in `stage/atlas.py`.

Check the prototype `rooms` and `cave` code for features that `crawl.py` lacks before step 1. Port only the missing features.

Seeds follow the repo pattern: `random.Random(f"{seed}:{tag}:{node}")` for each purpose. This is a pure function of its inputs, so the visit order does not matter. Do not write a copy of the prototype `u01` hash.

## One grid alphabet

The atlas generator writes the crawl alphabet plus one char.

| Char | Meaning | Walk | Blocks sight |
|---|---|---|---|
| `#` | wall | no | yes |
| `.` | floor | yes | no |
| `+` | closed door | opens | yes |
| `'` | open door | yes | no |
| `<` | entrance and exit | yes | no |
| `~` | hazard (the kind is `spec["atlas"]["hazard"]`: water, lava, spores, rubble, pits) | no | no |

- `~` has the same meaning as in the arena. It is the only new char in the crawl.
- The arena alphabet does not change: `# . d ~ -`. Its rules differ (a door is not closed, there is a void), so a merge would change the rules. The two alphabets already agree on `#`, `.` and `~`.
- The prototype chars (`D , " * S m $ W ^ o b !`) are not kept. A door becomes `+`. A secret door is `#` in the grid and an entry in `site["secrets"]`. It turns into `+` when found. Loot, landmarks, traps and mushrooms are POIs. Grass, mud and sand are tile looks of the theme, not chars.
- The GL step reads both alphabets through one TypeScript function `cellKind(c)`.

## Themes: 14 atlas themes to the site themes

The pairs are one to one. The atlas theme is then known from the site theme, so the spec needs no extra field. The map is data in `stage/data/atlas.json`.

| Atlas theme | Site theme | Entry |
|---|---|---|
| forest | forest | exists |
| marsh | swamp | **new**: floor `dungeon/floor/swamp`, wall `dungeon/trees/mangrove` |
| shore | shore | **new**: floor `dungeon/floor/sand`, wall `dungeon/wall/shoals_wall` |
| blight | blight | **new**: floor `dungeon/floor/grey_dirt`, wall `dungeon/wall/undead` |
| fungal (Underdark) | crystal | exists (glow look) |
| cellar | dungeon | exists |
| crypt | crypt | exists |
| flooded | sewer | exists |
| forge | volcano | exists |
| mine | mine | exists |
| frozen | ice_cave | exists |
| temple | temple | exists |
| nest | lair | exists |
| ruin | overgrown | exists |

- The three new tile choices are a first guess from the DCSS files that exist. Step 2 checks them by eye.
- A new site theme also needs: `site_decor` in `arena.json` (use `forest`, else outdoor fights get columns), a `shapes` row (use the `forest` odds), and a `shell` of `open`. Today `source_of` gives every site `shell = "room"`, which adds doors. Add a list `open_themes` in `arena.json` for this.
- The `style` field of a site theme (`rooms`, `cave`, `building`) is used only by the DM path (`site set`). An atlas site takes its layout from the recipe.
- Unused by the atlas, kept for the DM: castle, house, tavern, manor, tomb, palace, hive, hell, tower, cave.
- `SKILL.md` for the stage lists the themes. Step 2 adds the three new ones there.

## Secrecy rule

- The server owns every layout. The browser never generates a region and never gets `gen`, a seed, or a spec.
- `/api/map` sends only places that are known. `maps.view` already picks a fixed list of fields. Do not add `spec` to that list.
- `/api/site` sends only seen cells and found POIs. Secret doors and unfound loot show as wall and as nothing.
- The view sends a gate only when its cell is seen. A seen gate is a revealed place, so the view may give its place id.
- `map["gen"]` and `map["gen"]["pins"]` never leave the server. A pin can hold a name and a theme, so it is secret until its node is revealed.
- What the id tells the DM: the offset of the node from the origin (`wilds-3_n2` is 3 east, 2 north). It tells nothing about the theme or the recipe. The party can see the same offset on the map (`at`). So the id leaks nothing.
- The GL grid is built only from `view()` cells.
- A prompt to the DM never names an unrevealed node, an unseen cell or an unfound POI. The console drawer shows these prompts.
- Test: walk a generated map and assert that no response has an unrevealed id, an unseen cell, or the key `gen` or `spec`.

## Freeze on first reveal

- **Reveal means the place is written to `places` at sight.** A node is revealed when the party sees one of the gates of a known site that leads to it. The place is `known: true` from its first write.
- At reveal, the server does these steps in order: it draws the theme from the mix (a pin for this node wins), rolls the recipe (the axes), reads the specs of the neighbours that are already revealed, applies the pin, and writes the result into the place as `spec`. The route is written at the same time, with the map travel time.
- A later change of `mix`, `radius`, `tier_cap` or a pin changes only nodes that are not revealed yet.
- `map gen pin=` on a revealed node is an error that says so. A pin on a node outside the radius is also an error.
- On first entry, `crawl.generate` reads `place["spec"]` only. It reads no neighbour. It makes the site, and the site keeps the same `spec`.
- After the site file exists, the layout never changes. This is the rule `crawl.build` already enforces for `theme=`, `size=` and `seed=`.
- A pin is applied after the rules, so a pin always survives. The command refuses a pin value that the theme vetoes. A vetoed value never appears in a rolled axis, even when all weights are zero (that case raises an error in the table check, not at run time).
- The generator never returns nothing. It raises `SiteError` when all attempts fail.

## Gates

- `site["gates"]` is a list of `{dir, x, y}`. A gate is a cell on the region edge. A walled region has a door cell there. An open trail edge has a floor cell there.
- Both sides of an edge agree on the gate cell, because its position is a hash of the edge. No side reads the other.
- When a gate cell is seen, the node behind it is revealed (see "Freeze").
- Walking onto a gate offers the existing "Travel to ...?" confirm. The server then sends the existing `[map]` travel prompt. The DM stays in the loop, and the rule "looking is free" holds.
- Entry puts the party on the entrance cell `<` of the new site, not on the gate it came through. A DM beat `@explore <place-id>` makes the site if it does not exist and the place has a `spec`. This is the one new branch in the beat handler.
- The travel prompt must send the DM to `@explore`. Today `maps.travel_prompt()` (`stage/maps.py:217`) always says "show the arrival with `@scene {dest}`". For a place that has `spec["atlas"]` it must say `@explore {dest}`. Then the site is made on first entry. A place without `spec` keeps `@scene`.

## Pins

- The DM pins a node with `map gen <map> pin=<cx>,<cy>:name=...,theme=...`. The other pin keys are the recipe axes (`layout`, `size`, `hazard`, `light`, `air`, `inhabitants`, `loot`, `secrets`, `landmark`). `theme` is an atlas theme.
- The pin goes into `map["gen"]["pins"]["cx,cy"]`. It never goes into `places`. The map file `places` stays free of unrevealed nodes.
- A pin always survives the rules. A pin with a value that the theme vetoes is an error at the command.
- A story place that must exist at a fixed spot and be visible is still `map place`.
- A pin and a place on one `at`: the place wins. `map gen pin=` on an `at` that a place holds is refused with a warning. A later `map place` on the `at` of an unrevealed pin drops the pin with a warning.
- `map gen` on a map that has places is allowed. The origin is the place at `[0, 0]`. If the map has no place there, `map gen` writes the start place `<map>-0_0` at `[0, 0]`. A story place at the origin has no site with gates, so `map gen` shows its four neighbours at once. Pin and node numbers are plain integers, `-1` is allowed (`pin=2,-1:theme=forge`). The `n` prefix is only for place ids. `map gen size=XS..XL` sets the radius and tier cap for one map. `radius=` and `tier_cap=` win over it. A node whose `at` is taken by a place is skipped: no region is made there. `map gen` also changes `mix` at an act change. It never rewrites a revealed node.

## Spec keys

`crawl.build()` raises on a token key that it does not know. It keeps extra keys that are already stored in a spec, because it starts from `dict(current)`. So the DM tokens of `site set` stay as they are: `theme`, `size`, `seed`, `danger`, `name`, `poi`. The atlas stores its data under one key:

- `spec["atlas"] = {world, node: [cx, cy], exits, tier, effective_tier, layout, hazard, light, air, inhabitants, loot, secrets, landmark}`.
- `world` is the world seed (it fixes the gate cells). `exits` are the sides that lead to a node in bounds, so `crawl.generate` reads only the spec.
- `theme`, `size`, `seed` and `danger` of the site spec are set from the atlas values, so every existing reader keeps working. `danger` comes from the effective tier.
- `site show` and `site preview` print the `atlas` key. A test checks that `build()` keeps it on `--change`.
- No new DM token is needed for step 3.

## Tier, danger, CR and loot

- The distance from the origin is Manhattan: `abs(cx) + abs(cy)`. This is the same metric as the radius, so the tier rings match the radius diamond.
- The base tier of a node is `clamp(distance, 1, tier_cap)`.
- The effective tier is the base tier plus the Difficulty shift (Story -1, Normal 0, Hard +1), clamped to `[1, tier_cap]`. It is rolled once, at reveal, and frozen in the spec. The DM can change the Difficulty setting later. This changes only nodes that are not revealed yet.
- The effective tier sets three values from this table in `atlas.json`:

| Tier | Party level | `danger` | `target_cr` | `loot_cr` |
|---|---|---|---|---|
| 1 | 1-2 | low | 0.25 | 1 |
| 2 | 3-4 | low | 1 | 3 |
| 3 | 5-8 | mid | 4 | 6 |
| 4 | 9-12+ | high | 8 | 11 |

- Checked against the code: `danger` values are the keys of `DANGER` in `stage/crawl.py` (`low` 1 in 8, `mid` 1 in 5, `high` 1 in 3). `loot_cr` falls in the tiers of `core/data/loot.json` (`max_cr` 4, 10, 16): tiers 1 and 2 share the first loot tier, tier 3 uses the second, tier 4 the third.
- Party level is a guide for the DM prompt. The generator does not read the party.
- **Wandering prompt.** `crawl.prompt_wander()` (`stage/crawl.py:511`) sends only the danger. For an atlas site it also sends the effective tier, the inhabitants and the target CR. It does not name the XP budget. The existing check in `dnd_cli/combat/encounters.py` (`_budget_warning`) stays the only XP check. It compares the adjusted XP with the Deadly threshold of the party levels. It does not depend on Difficulty (Difficulty only appears in its message). The Difficulty shift is counted once, in the effective tier. If the CR cue and the check disagree, the check wins. Step 1 test: one foe of `target_cr` stays under Deadly for a party of 4 at the lowest level of that tier. The warning still fires when a low-level party wanders into a high-tier node. That is intended.
- **Loot.** The loot axis uses the existing `loot roll` (`--kind individual|hoard`, `--cr N`). No second loot table. `sparse` places no loot POI. `cache` is a loot POI with `kind individual`. `hoard` is a loot POI with `kind hoard`. The CR is the target CR of the effective tier. The found-POI prompt tells the DM the two values to pass, and tells it to omit `--type`. A `--type` such as `beast` in a vermin region would return "carries no treasure" from `loot.json`. The Difficulty potion drop rates then apply, because `loot.roll` reads the difficulty.

## Inhabitants

- The atlas axis `faction` is called `inhabitants`. The values are `none, vermin, goblins, bandits, cultists, undead, myconids, duergar`.
- Nothing in the repo has this axis yet. No existing code is renamed.
- `dnd_cli/world.py` `faction` is reputation with a named group. It is a different thing and it stays. Do not use the word `faction` in `atlas.py`, so the two do not mix.

## Reachability and bounds

- Every floor cell and every POI is reachable from the entrance. `crawl.generate` already tests the floor cells. Add the POIs, and treat `~` as not walkable.
- A hazard may not cut off a gate, the hook, or loot. Reject the attempt, then retry the next sub-seed.
- Bounded world: a node is valid when `abs(cx) + abs(cy) <= radius`.
- The defaults come from the campaign size in `config.json`. Do not add separate world-size knobs to New Game.

| Size | XS | S | M | L | XL | No size |
|---|---|---|---|---|---|---|
| radius | 1 | 2 | 3 | 5 | 8 | 4 |
| tier cap | 1 | 2 | 3 | 4 | 4 | 4 |
| nodes | 5 | 13 | 25 | 61 | 145 | 41 |

- `map gen radius=` and `tier_cap=` override the size default for one map.
- Endless stays an option: `radius=0` means no bound. The tier cap still holds.
- Contract with the campaign length task: `config.json` key `size`, values `XS`, `S`, `M`, `L`, `XL` (read without regard to case, stored in upper case). The default for a new campaign is `M`. That task adds the key and the New Game choice. A missing key (an old campaign) means the "no size" column. The atlas reads the key with this fallback and adds no key of its own. The repo has no `size` key today (checked 2026-12-03).
- Travel time: `map gen travel=<duration>` sets one value for the map, for example `4 hours`. `map gen` checks it with `dnd_cli.world.parse_duration(value)`. A result of `world.DAY` or more is an error. `world.travel()` shows the long-rest reminder at one day or more. Do not write a second duration parser. The default is `4 hours`.

## Edits to other docs

Step 0 lists these edits. Do them after the owner signs off.

### `docs/design/isometric-view.md`

- Decision 6 and "Do not": replace "There are no shading settings" with "The 2D renderer has no shading settings. The GL base layer (atlas step 5) has its own lights, set by the region recipe."
- Goal, bullet 2 ("The art does not change"): add "The GL base layer is a second look for terrain and walls. It is behind a preference. The 2D view stays the fallback."
- Decision 8: replace "the dungeon crawl view is not in this plan" with "The crawl view is in `atlas.md`. The owner approved a procedural top-down crawl view on 2026-12-03."
- Status header: it says "built, not committed". The file is committed. Correct the line.
- New section "GL base layer": point to `atlas.md`. Say that GL draws terrain and walls only, once, into the base canvas. Props and sprites stay in the depth-sorted `Thing` list.

### `docs/design/dungeon-crawl.md`

- "Look", bullet 1: replace the DCSS-tile sentence with: "The 2D view draws 32 px top-down DCSS tiles. A GL view can draw the same cells as procedural tiles. It is chosen by a preference. The party marker and the POIs are always sprites."
- Section 2 "DM commands": add `map gen`. Note that `site set` cannot change a saved site, and that a place made by `map gen` has its layout set at first entry.
- "Data": add `spec`, `gates` and `secrets`. Add `~` to the grid chars.
- Section 1 "Data": add the `gen` block of a map and the optional `spec` of a place.
- Add one rule: "A generated node is revealed when the party sees its gate."
- Section 1 "Party position" and the travel prompt example: say that a place with a generated site is shown with `@explore`.
- Section 2 "Walking": add `inhabitants`, the tier and the target CR to the wandering-encounter prompt.
- Core rule 1 ("The DM reveals"): add "or a gate that the party sees".

## Effort and risks

| Step | Size | Why |
|---|---|---|
| 1 Python generator | L | Nine axes, tables, three new layouts, landmarks, reachability with POIs, tier tables, tests over 500 seeds × 14 themes. Shrinks if `rooms` and `cave` are reused. |
| 2 Theme data | S | Three new site themes, a few `arena.json` rows, a visual check. Tile choice needs an eye pass. |
| 3 Maps and sites | M (upper end) | `map gen` with `pin=`, `mix=`, `radius=`, `tier_cap=`, `travel=`; size read; reveal on sight; lazy site make; `gates`; `~` in the crawl; `travel_prompt` and `prompt_wander` changes; loot values in the found prompt; secrecy tests. |
| 4 Region mix | S | A weighted draw, plus the optional neighbor-bias pass. The test is 2,000 nodes within 3 points of the mix, with the bias off. |
| 5 GL base layer | L | A new TypeScript module, a ported 30 KB shader, fog and dim, context loss, a time budget, screenshot tests. |

Main risks:

1. **Cut walls in GL.** `buildBase` in `iso.ts` returns the base canvas and the cut-wall `rims`. The rims draw in depth order with units. GL must leave the cut walls out of the base and draw them as rims. Fog (`style.dim`) is a per-cell 2D shade, and GL must copy it.
2. **Two sources of a layout.** `crawl.generate` and `atlas.py` both make grids. Keep one entry point. Import `atlas` inside the function, as `arena.py` does for `scenes`. A top-level import is circular, because `SiteError` lives in `crawl.py`.
3. **Tuning.** The prototype thresholds were tuned with its own hash. A different hash gives different shares. Step 1 re-tunes with the Python audit. JS fixtures can check statistics only. They cannot match grids, because the hash differs.
4. **Phone cost of the shader.** Render once into the cached base. Use 1× on coarse pointers. Fall back to 2D over the time budget.
5. **Place collisions.** DM places and generated nodes share one lattice. The skip rule above covers it. Test it.
6. **Prototype claims not checked.** The "fix before porting" faults and the shader cost figures come from the handoff. This review read the repo, not the prototype.

## Open questions

All earlier questions are answered and are in the decisions above. These three do not block step 1.

1. Arena from a site: the handoff says the fight is in the area where the party stands. The arena today ignores the site layout. This is step 6 and is deferred.
2. 3D water is one blue, and the forge floor looks blocky from above. A pass before step 5?
3. New monster art later: better procedural figures, a local model with a cache, or hand-made sprites?
