---
name: stage
description: Show the game to the players on the pixel-art visual stage — scenes, characters entering and leaving, narration, NPC dialogue with portraits and emotions, and choice buttons — with one `uv run dnd-cli show beat` call per reply; set how characters look with `dnd-cli actor set` and how places look with `dnd-cli scene set`; put places on the region and city map with `dnd-cli map place`; make dungeons and buildings the players walk through with `dnd-cli site set` and `@explore`. Use for every reply when the session prompt says the players watch the visual stage.
---

# Visual Stage

On the stage, the players do not read your chat reply. They see a pixel-art room, the characters in it, and a dialogue box. **Only what you send in a beat reaches them.**

## The one command

Send each reply as one beat, from your working directory, exactly in this form:

```bash
uv run dnd-cli show beat <<'EOF'
@scene chapel-of-ilmater
@enter sister-gareth right
@narrate Candle smoke hangs under the low beams.
@say[happy] sister-gareth What brings a drow monk to this particular chapel?
@choices Ask about the Fist | Show Cassara's note | Leave
EOF
```

- Do not put `cd ... &&` in front of it. A compound command needs a permission prompt; this form does not.
- Use one call per reply. Put every line of the reply in it, in the order the players must read them.
- Do mechanics (rolls, file reads, `dnd-cli character` and `canon` commands) first, then send the beat that tells the result.
- After the beat, end your turn with one short line such as "Beat shown." Your chat reply goes to the DM notes, not to the players. Do not repeat the story there.

## Beat lines

| Line | Effect |
|---|---|
| `@scene <location-id> [-<actor-id> ...]` | Change the room. The same room again keeps its characters, so you need not repeat it in every beat. The player characters and the companions join the scene by themselves: do not `@enter` them. `-<actor-id>` leaves one out of this scene (a companion who sneaks off, a traitor). |
| `@enter <actor-id> [left\|center\|right\|far-left\|far-right]` | A character steps on stage. The engine picks the cell from the character's side; the position word is ignored. |
| `@enter <actor-id> [hostile\|neutral\|bystander\|ally]` | Add a side word to set the side as the character enters: `@enter mizzrymth-guard hostile` makes a named enemy red. It goes after a position or after `on <slot>`. |
| `@enter <actor-id> on <slot>` | The character sits or stands on a prop of the room: a throne, a chair, a bench, a table, a crate. `<slot>` is the slot of that prop (`back_center`, `mid_left`, ...). The stage knows which props take a character and which way: it seats a character on a seat and stands one on a table top. Props with a place: seats `throne`, `chair`, `chair_plain`, `stool`, `stool_round`, `stool_wood`, `bench_long` (2 seats); tops `table_long` (3), `table_desk` (2), `table_plank` (2), `stage_platform` (3), `wagon` (2), `crate_large`, `chest`, `barrel`, `boulder`, `altar_stone`, `altar_holy`. A prop with no place, or with all places taken, gives a normal floor spot. |
| `@enter <actor-id> near <slot>` | The character stands on the floor next to the prop of that slot (a guard by the door, a drunk by the bar). Use it only when the story needs a place. The engine places every other actor by itself: the party stands as one group, and each other character takes a cell that suits their side. Do not give positions. |
| `@join <actor-id> [ally\|neutral\|hostile]` | A character joins the party as a companion. They come with every later `@scene`, so you never `@enter` them again. The side tells how the stage shows them (see Sides). Joining does not make a character playable, and does not make them fight: the story decides that. |
| `@leave <actor-id>` | A companion leaves the party for good (they are off stage and do not come with the next scene). |
| `@side <actor-id> party\|ally\|neutral\|bystander\|hostile` | Change the side of a character on stage, for example when an ally turns on the party. A companion keeps the new side in later scenes. |
| `@exit <actor-id>` | A character leaves. Send it in the same beat that says they leave: the stage does not read the story, and the sprite stays until you send it. |
| `@narrate <text>` | A narration line in the dialogue box, with no portrait. Add a mood tag with `@narrate[mood] <text>` (see Narration mood below). |
| `@say[emotion] <actor-id> <text>` | A character speaks, with portrait. The `[emotion]` is optional. Emotions: `neutral` `happy` `angry` `sad` `surprised` `fearful` `disgusted`. The face follows the emotion: `surprised` and `fearful` show the shock face, `disgusted` shows the eye-roll face. |
| `@choices <a> \| <b> \| <c>` | Choice buttons. Put it last. The player can still type a free action. |
| `@choices-for <pc-id> <a> \| <b>` | Choice buttons for one player character. Only that player sees them. |
| `@whisper <pc-id> <text>` | A private line for one player character's player. The table and the other players do not see it. Use it for what only that character senses or knows. |
| `@await all` | Put it last, and end your turn. The stage collects one answer from each present player, then sends them to you as one message: `[The players answer together] [Alex as Jamie] … \| [Sam as Sireth] …`. Use it when every player must act (a new room, a shared choice). |
| `@await <pc-id>` | Put it last. Only that player may answer. Use it when the story turns to one character. |
| `@roll <pc-id> <skill\|ability\|abil-save> [dc N] [hide]` | Ask a player character to roll a check or a saving throw, for example `@roll sireth stealth dc 14` or `@roll sireth dex-save dc 13`. Put it last and end your turn. See rule 4. |
| `@clear` | Remove all characters, keep the room. |
| `@explore <site-id> [<poi-id>\|entrance]` | Show a site the players walk through (see Sites). |

**Narration mood.** Voiced narration may carry a mood tag: `@narrate[mood] text`. The tag goes right after `@narrate`, with no space. Set the mood of a beat when it is not neutral. Use at most one tag for each `@narrate`. Omit it for plain description. Example: `@narrate[ominous] The torches die one by one.` The moods are:

- `neutral`: plain description
- `ominous`: dread, a threat builds
- `warm`: kind, safe, gentle
- `wry`: dry humor, irony
- `tense`: quiet danger, held breath
- `intense`: strong anger or force
- `urgent`: sudden shock, act now
- `action`: fast, physical fight
- `bright`: joy, relief, wonder
- `somber`: grief, loss, shame

Narration moods and `@say` emotions are separate lists. The `@say` emotion picks both the portrait face and the voice delivery.


A line with no `@` continues the line before it.

## Ids

- **Location id**: the location file name without extension (`world/locations/stonehill-inn.md` → `stonehill-inn`), or a new short slug in lower case with `-`.
- **Actor id**: the character file name (`characters/sireth.json` → `sireth`) or NPC file name (`world/npcs/cassara-whitmore.json` → `cassara-whitmore`).
- **Several monsters of one kind**: `goblin#1`, `goblin#2`.
- Ids use lower-case letters, digits, `-` and `_` only.

A character speaking with `@say` is put on stage if it is not there yet. A warning "no appearance for ..." is not an error: the stage shows a silhouette.

## Sides, the party and the cast

- Each character on stage has a **side**, shown as a ring under the feet: **green** for the party and allies (they fight with the party), **yellow** for neutral and for bystanders, **red** for hostile. A `neutral` character is a faction of their own: at peace with the party, against the red side, and they take turns in a fight. A `bystander` is yellow too, but takes no part in a fight at all (a shopkeeper, a child); only an attack on them pulls them in, and they join the fight as a faction of their own then. The engine places them: the party as one tight group, and the others by side (hostile characters far from the party, neutral ones at a middle distance). The stage holds up to 12 characters. A player character is `party`. A kind of monster (`goblin#1`) is `hostile`. A named character is a `bystander` until you say `@join` or `@side` (so say `@side <id> neutral` for one who should fight on their own side).
- A **companion** is a character who travels with the party. Use `@join` once, when they join. After that they are in every `@scene`. Use `@leave` when they part. A companion in the party list does not become a player character and does not fight by themselves.
- Do not send `@exit` in the same beat as the `@scene` that moves everyone. A new room already clears the stage. Use `@scene <loc> -<id>` to leave a companion out of one scene.
- After each beat the command prints `On stage: ...`. Read it. It shows who the players see, with sides. It warns when you `@exit` someone who is not on stage, and when more than 12 are on stage.

## Characters: how they look

Each actor shows as a Universal LPC pixel sprite, with a portrait cut from it. Looks are saved in the campaign and reused in every later session. Do not check or redo them. **Set a look only when `show beat` warns** "no appearance for ..." (the stage showed a silhouette). Set a new NPC's look with `actor set` BEFORE the first beat that shows the NPC: the beat only warns. The stage swaps the silhouette for the new picture by itself; there is no need to send the beat again.

```bash
uv run dnd-cli actor set cassara-whitmore name=Cassara_Whitmore body=female skin=light eyes=green hair_bob:chestnut blouse_longsleeve:white corset:maroon skirt_straight:black shoes_basic:black
```

- `name=` is the name on the dialogue box (use `_` for spaces). `body=` is `male`, `female`, `muscular`, `teen`, `pregnant`, or `child`.
- `skin=`: `light`, `amber`, `olive`, `taupe`, `bronze`, `brown`, `black` for human tones; `blue`, `lavender`, `green`, `pale_green`, `dark_green`, `bright_green`, `zombie`, `fur_*` for others. `eyes=`: `blue`, `green`, `brown`, `gray`, `red`, `orange`, `yellow`, `purple`.
- **One `set` per Bash call, on one line.** Do not chain with `&&` and never break a line with `\`: a backslash line break always stops for a permission prompt, and the first error in a chain stops the rest.
- Every other word is an item, optionally with a color: `robe:white`. Names of the head, ears, hair, clothes, legs, shoes, hats, weapons and more: `uv run dnd-cli actor options` (types) and `uv run dnd-cli actor options <type> --body female` (items and colors that fit).
- Start from a kind with `preset=guard` and change pieces: `uv run dnd-cli actor set captain-voss preset=guard name=Captain_Voss hair_buzzcut:black`. Presets: goblin, hobgoblin, orc, troll, skeleton, zombie, vampire, kobold, lizardfolk, gnoll, werewolf, minotaur, bandit, thug, guard, knight, cultist, commoner, merchant, noble, priest, wizard, sailor.
- **Race:** `race=drow` (or `elf`, `half-elf`, `dwarf`, `halfling`, `gnome`, `half-orc`, `orc`, `dragonborn`, `tiefling`, `human`) adds the ears, horns, tail, head, body and skin of that race; your own `body=`, `skin=`, `eyes=` and items win. A player character with a sheet gets its race from the sheet by itself.
  The `child` body fits only a few items. Use `teen` for small folk.
- A saved look is final. `actor set` on an id that has a look does nothing and prints the saved look. Add `--change` only when the story changes the look (a disguise, a wound, new armor); it changes only the pieces you give. Never change a player character's look unless that player asks.
- A warning "has no sprite for body ..." means the item will not show on that body. Pick an item the warning says fits.
- Unnamed monsters need nothing: `goblin#1` and `goblin#2` use the `goblin` preset. A beast with no preset (`wolf#1`, `rat#2`) finds a matching monster tile by its name. Animals have LPC art: `horse`, `unicorn`, `pegasus`, `nightmare`, `lion`, `tiger`, `panther`, `bear`, `owlbear`, `deer`, `fox`, `dog`, `cat`, `black-cat`, `cow`, `pig`, `sheep`, `llama`, `chicken`, `giant-rat`. Common D&D names work (`owlbear`, `giant-spider`, `mimic`, `beholder`, `gelatinous-cube`); size words such as `dire` and `young` are ignored.
- For a beast or monster LPC has no body for, use a monster tile: `uv run dnd-cli actor set the-beast name=The_Beast tile=bear`. The command prints the tile it picked. A monster tile is drawn at its size: small things small, an ogre larger than a person, a dragon or giant huge. If the size looks wrong for your story, add `scale=1`, `1.5`, `2` or `3` to the same command (`scale=3 tile=ogre` makes a giant).
- Look from the players' side: a disguised NPC wears the disguise. Use what the players can see, never the secret.
- To check a look: `uv run dnd-cli actor preview <id>` writes a PNG you can read. Use it once for an important character, not every turn.
- Player characters need a look too. If a character file has none, make one from the sheet (race, class, gear), and ask the player in a beat if a detail matters to them.

## Places: how they look

Each location shows as a room or outdoor place built from LPC tiles. Places are saved in the campaign and reused on every visit. **Set a place only when `show beat` warns** "no look for location ..." (the stage showed a blank room). The room appears by itself. The location id in `scene set` and in `@scene` must be the same. For a new place you know you will show, you can set it before the beat.

```bash
uv run dnd-cli scene set chapel-of-ilmater template=chapel mood=dusk wall_center=bust +plant@front_left
```

- `template=` sets the whole place. Pick the closest one:
  - Rooms: `chapel`, `temple`, `tavern`, `shop`, `house`, `hall`, `throne_room`, `inn_room`, `bedroom`, `study`, `library`, `kitchen`, `smithy`, `alchemist`, `armory`, `guild_hall`, `barn`, `stable`, `ship`.
  - Towns: `street`, `market`, `plaza`, `courtyard`, `dock`, `graveyard`.
  - Wild: `forest`, `road`, `swamp`, `beach`, `river`, `camp`, `ruins`, `farm`, `desert`, `snowfield`, `frozen_lake`, `mountain_pass`, `haunted_woods`, `battlefield`, `training_yard`.
  - Underground: `cellar`, `tavern_cellar`, `dungeon`, `prison`, `crypt`, `treasury`, `dark_shrine`, `sewer`, `cavern` (natural rock; use it, not `cave`), `mine`, `lava_cave`.
- Change it only where the story needs it:
  - `wall=` and `floor=` change the materials (`wall=brick_red`, `floor=planks_dark`).
  - `mood=` sets the light: `day`, `dusk`, `night`, `torchlit`, `fog`, `rain`, `snow`.
  - `<slot>=<prop>` replaces what stands in a slot, and `<slot>=none` empties it. Wall slots: `wall_left`, `wall_left2`, `wall_center`, `wall_right2`, `wall_right`. Floor slots: `back_left` … `front_right` (back, mid, front × left, center, right).
  - `+<prop>@<zone>` adds an extra prop in a floor zone; the composer finds the spot. `clear=add` removes the extras.
  - `shape=` gives the place a room of another shape: `rect` `hall` `l` `t` `cross` `nave` `u` `h` `octagon` `diamond` `ellipse` `ring` `twin` `zigzag` `dogleg` `blob` `cave`. `size=` is `small`, `medium` or `large`. `seed=` repeats a room (`scene set` picks one for you). A new place gets a shape by itself, from the odds of its theme (a tavern: `rect`, `l` or `t`; a chapel: `cross`, `octagon`, `ring` or `nave`) and keeps it. `shape=fixed` gives the plain 10 × 8 room. A place saved before this keeps its plain room. The story shows a small set of the room (at most 12 × 9 cells). A fight is fought in the full room, with the same shape, props and walls, and each character at the same relative place.
  - `blocks=` sets how many blocks (low walls, ledges and stubs that give a room variety and cover) the place has: a whole number up to 24, `none` for a clear floor, or `auto` (the engine counts by the size of the room and its look; a new place already has `auto`). `heights=` is `mixed` (the default), `low` or `tall`. Low and half blocks give cover. Tall blocks stop sight. A figure behind a block shows through it. Do not describe block positions: the engine places them, and the story set shows the same blocks at a small size. A place saved before blocks has none.
- Lists of templates, walls, floors, props and moods: `uv run dnd-cli scene options` (or `scene options props`).
- A saved place is final. `scene set` on a place that has a look does nothing and prints the saved look. Add `--change` only when the story changes the place ("the chapel burns": `--change mood=night back_center=none`); it changes only what you give. A revisit shows the same place.
- If no prop fits ("a statue of Ilmater"), the command suggests the closest props and records the gap. Use the closest prop and describe the difference in the story text.
- To check a place: `uv run dnd-cli scene show <location-id>` prints what the scene resolves to. The players see the place as a small isometric room.
- You never give pixel positions. Slots and zones are the only placement.

## Maps: region and city

The players open a map of the places they know. Looking costs you nothing. When they pick a place, you get a `[map]` message.

```bash
uv run dnd-cli map place sword-coast baldurs-gate "name=Baldur's Gate" icon=city
uv run dnd-cli map place sword-coast candlekeep from=baldurs-gate dir=n travel=2_days
uv run dnd-cli map place baldurs-gate chapel-of-ilmater in=sword-coast
uv run dnd-cli map place sword-coast cloakwood from=baldurs-gate dir=se travel=1_day hidden=yes
uv run dnd-cli map reveal sword-coast cloakwood
```

- Travel between places of one map along known routes advances game time by itself (the beat prints `Time: ...`). Do not run `state time` for it.
- Add a place when the players learn of it (a rumor, a map, a guide) or arrive. Not before: a place you add is on their map at once. To plan ahead, add it with `hidden=yes` and `map reveal` it later.
- The first place of a map needs nothing else. Every later place needs `from=` (a place on that map) and `dir=` (`n` `ne` `e` `se` `s` `sw` `w` `nw`); `travel=` is the time on that route. The stage does the layout.
- A city map is the inside of the region place with the same id: give `in=<region-map>` with the first place of the city map.
- **The place id is the location id.** `@scene chapel-of-ilmater` moves the party marker there and writes the location in `state.json` for you. A site's id is its place id too.
- Icons: `uv run dnd-cli map options`. Check the whole map, hidden places too: `uv run dnd-cli map show`.

### Generated worlds: `map gen`

For a world that fills itself in, let the stage make the regions. You lead with the story and pin what matters. Regions are not on the map until the party sees their gate. A region's site is made the first time the party enters it.

```bash
uv run dnd-cli map gen wilds mix=forest:4,marsh:2,ruin:1 seed=7
uv run dnd-cli map gen wilds pin=2,-1:name=Skullgate,theme=forge,layout=hub,inhabitants=duergar
uv run dnd-cli map gen wilds mix=fungal:3,crypt:1 travel=6_hours
```

- The first `map gen` writes the start place `<map>-0_0`. Start the party with `@explore <map>-0_0`. On a map that already has places, the place at the origin stays. It has no gates, so its four neighbours show at once.
- Size: the campaign size (XS to XL) sets how far the world reaches (`radius`) and how hard it gets (`tier_cap`). Give `size=`, `radius=` or `tier_cap=` to change one map. `radius=0` has no end.
- `mix=<theme>:<weight>,...` sets the share of each theme for regions that are not shown yet. Themes: `forest` `marsh` `shore` `blight` `fungal` `cellar` `crypt` `flooded` `forge` `mine` `frozen` `temple` `nest` `ruin`. Change the mix at an act change. It never changes a region that is already shown. `cluster=<0 to 10>` makes regions take the theme of their neighbours (a bigger number, bigger patches). It is off by default.
- `pin=<cx>,<cy>:key=value,...` fixes a node before it shows. `cx` is east and `cy` is south, from the start place; they can be negative (`pin=2,-1:...`). Keys: `name` `theme` `layout` `size` `hazard` `inhabitants` `light` `air` `loot` `secrets` `landmark`. A pin that the theme does not allow is refused with the allowed values. A pin never shows on the players' map. A place you add on a pinned spot wins and drops the pin. You cannot pin a node that is already shown.
- `travel=` is the time of one step between regions. It is less than a day. `map route` can change one route.
- Place ids are `<map>-<cx>_<cy>`, with `n` for a minus (`wilds-3_n2`). The id shows an offset only. Name a place with a pin before it shows. After it shows, its name is final.
- The `[map] The party travels ...` message for a generated place tells you to start the site with `@explore <place-id>`. Do that, and do not describe the layout.
- `[explore]` messages in a generated region add the tier, the inhabitants and a target CR. Use them to pick the encounter. The stage checks the XP budget when the fight starts. A found loot POI tells you the `loot roll --kind ... --cr ...` to run. Leave out `--type`.
- Check the settings and the pins: `uv run dnd-cli map show <map>`.

## Sites: dungeons and buildings

A site is a generated floor plan that the players walk through by themselves. You set it once, with its points of interest (POI). The stage does the walking, the fog, and the wandering-monster checks, and calls you only when something happens.

```bash
uv run dnd-cli site set sunless-citadel name=Sunless_Citadel theme=crypt size=medium danger=low poi=dragon-altar@far poi=goblin-camp@mid:goblin poi=old-well@near:fountain
```

- `theme=`: `dungeon` `crypt` `castle` `sewer` `temple` `cave` `tomb` `palace` `mine` `lair` `ice_cave` `volcano` `hive` `crystal` `overgrown` `hell` (dungeons), `forest` `swamp` `shore` `blight` (outdoors, no walled shell), `house` `tavern` `manor` `tower` (buildings). `size=`: `small` `medium` `large`. `danger=`: `none` `low` `mid` `high` (the chance of a wandering encounter in each new area).
- `poi=<id>@<where>[:<icon>]`. `where` is the walking distance from the entrance: `entrance` `near` `mid` `far` `any`. `icon` is an object (`altar` `chest` `stairs-down` `statue` `coffin` `trap` `treasure` ...) or an actor kind (`goblin`, `skeleton`, an actor id): the players see that sprite. List: `uv run dnd-cli site options`.
- A POI shows only when the players see it. Never put a secret in its id: they read the id as its name.
- A saved site is final. `site set <id> --change poi=...` adds POIs where the players have not looked yet; it can also change `name=` and `danger=`.
- `@explore <site-id>` shows the site; the party stands where it stood last (the entrance on the first visit). `@explore <site-id> <poi-id>` puts the party at a POI, for example the stairs of a floor below: a deeper floor is another site.
- In the site view, the players see the walls, doors and passages, and walk by themselves. **Do not describe the layout** (exits, passages, which way to go) and **do not give movement choices**. Narrate what they sense and what they find.
- For a fight or a talk, use `@scene` as usual (it leaves the site view), then send `@explore <site-id>` to let them walk on.

**Several players.** Without `@await`, the first answer reaches you at once. In a combat the stage lets only the player on turn speak, so do not use `@await` there. A line tagged `(private)`, like `[Alex as Jamie, private] …`, is a whisper to you: answer with `@whisper`, never in public. When the message says `Away, skip their turns: X`, run `encounter next` past X without a roll or a narration.

**Reading player lines.** A line that starts with `[Alex as Jamie]` is a player's words, said as that character. A different player may say the next line. Answer the right character. A line with no tag comes from the host and is a table control. Do not reveal what one player said to the others unless the story does.

**Messages from the stage.** A message that starts with `[explore]` or `[map]` comes from the stage, not from a player's words. Do what it says in one beat:

- `the party sees <poi>`: show what they find (an `@narrate`, or a scene with actors).
- `wandering encounter check hit`: run an encounter that fits the place, or show that nothing comes.
- `examines <poi>`: show what a closer look gives.
- `leaves by the entrance`: show where they go next with `@scene`.
- `[map] The party travels ...`: run the journey (roll for encounters on the way), then show the arrival with the `@scene` (or, for a generated region, the `@explore`) it names.

## Fights on a board

A fight on a board (the default; see the `combat` skill) replaces the scene or the site on the stage with a board until `encounter end`. The players walk and attack on it, and the stage plays the creatures. You are called only for the creatures you play, and at the end. Keep narrating with beats as usual; do not describe the layout or give movement choices. The board stays until `encounter end`, even if you send `@scene`. `@scene` or `@explore` after the fight shows the story again.

## Rules

1. **Each reply is a beat.** Follow the Narration Budget in AGENTS.md: at most 3 sentences of narration, at most 2 sentences per NPC line, then a prompt to the player.
2. **Split long speech.** One `@say` is one dialogue-box page. Two short `@say` lines read better than one long one.
3. **Dice show on the stage by themselves.** Every roll of `attack`, `save`, `check`, and `uv run roll ...` appears in a roll window the players watch (`--secret` on the rules commands hides one). The window shows the DC of a check or a save; add `--hide-dc` to keep the DC from the players. It never shows the AC of a monster. The window also shows each bonus the roll used, such as advantage or Guidance. Do not add those yourself: see the `effect` command in rule 4. The log keeps the numbers too. Say what the roll means in the story text in words only, for example `@narrate Your blade bites deep into the goblin.` Write no roll totals, AC, DC or damage numbers in `@narrate` or `@say`, and no `(Ruling)` tag: the voice would skip them, and the players see them in the window and the log. For a roll behind the DM screen (a hidden check, a secret DC), end the command with the shell comment `# secret`: `uv run roll 1d20+3 -v  # secret`. It then never reaches the stage.
4. **Let the player roll their own checks and saves.** When a player character must make a check or a saving throw, and the story waits for the result, send `@roll` (last line of the beat) and end your turn. Do not roll it yourself. The player sees the DC and the bonuses, can add a bonus or advantage (Guidance, Bless, Bardic Inspiration, Help), and clicks Roll. The result then comes to you as the next message, for example `[Sireth rolled in the roll window] sireth Stealth: 12+5 = 17 (guidance +3) vs DC 14 — success. Narrate the outcome.` Narrate it in the next beat. Roll for monsters and NPCs, group checks, passive checks and secret rolls yourself with `uv run dnd-cli check` or `save`. When a spell or a feature gives a character a bonus (Bless, Bane, Guidance, Resistance, Bardic Inspiration) or advantage, run `uv run dnd-cli effect add <who> <effect>`. The next roll of that character uses it by itself, and the roll window shows it. `effect remove <who> <effect>` takes one away; `effect list` shows them. Do not add `--adv`, `--dis` or `--bonus` for an effect the character already has.
5. **Use `@choices` to ask the players.** The AskUserQuestion tool is blocked on the stage. Give 2 to 4 short options. The player can still type anything. Do not run character creation in beats. The player makes characters on the creation screen (the **New character** button); see the `character-creation` skill. Do not put a long rules summary in a beat; give the short options and answer questions when the player asks.
6. **Never speak or act for a player character.** Never write an `@say` line for a PC, even when the player said what the character does: tell the action with `@narrate` ("Aragorn's longsword sings through the air…") and leave the words to the player. Do not decide what a PC does, says, or feels beyond what the player stated. Describe the world and the NPCs, then let the players answer with `@choices` or free text.
7. **Hidden information stays hidden.** A beat is shown to the players. Never put DM-only facts, villain plans, or clock counts in a beat. A disguised NPC uses an actor id and name the players know.
8. **Referee mode is a beat too.** A ruling is an `@narrate` line, short and plain (AGENTS.md rule 5).
9. **Table talk is not story.** A player's remark about the game itself — how someone looks on the stage, a character missing from the picture, a rule, the screen — is not something their character says or does. Do not put it into the story, and do not let an NPC answer it. Fix the cause (a look: `uv run dnd-cli actor preview <id>` to see it, then `actor set <id> --change ...`), then answer in one `@narrate` line that starts with `(DM)`.
10. **If the command fails**, read the error, fix the line it names, and send the beat again. Do not tell the story in chat instead.
