# Draft League Bot

Discord bot that reads draft teams from the team channels and draws:

- `/matchup <player> <opponent>`: both rosters with Tera (yellow) and Z (green) captains highlighted, plus each side's speed tiers. Speed cells are shaded on a 0–200 scale, darker for faster.
- `/speed <player>`: the team's speed tiers: base Speed (coloured on the doc's red→yellow→cyan scale) and level 100 Speed with 0 EVs, 252 EVs, and 252 EVs + nature.
- `/moves <player>`: which team members get Entry Hazards, Hazard Removal, Healing, Momentum, Item Removal, Status, Priority, Disruption and Screens moves.
  Categories and their order are exactly the doc's own tables for the format in `MOVES_FORMAT` (default Gen 9 NatDex), stored in `data/moves.json`.
  VGC Support and Speed Control are left out, except Trick Room and Tailwind, which are listed under Disruption.
- `/types <player>`: the "Detailed Type Matchups" grid for one team, with STAB and Weak rows.

The layout, colours, display names and Weak formula follow [Techno's Prep Doc](https://docs.google.com/spreadsheets/d/1jE1-X7RrL-_M-5c5ymJ7Kl9pq8HHJeCSS7q8GZkCl7Y/edit).
The Weak score for each attacking type is:
`−2 if nobody resists, −1 if exactly one resists; +1 per 0.5×, +2 per 0.25×/0.125×/0×; −1 per 2×, −2 per 4×/8×`.

Teams are read fresh from `#spatial-teams` and `#temporal-teams` on every command.
Types, base speed and abilities come from [PokéAPI](https://pokeapi.co). Sprites are Pokémon Showdown's gen5 set, the same source the prep doc uses, with PokéAPI as a fallback. Everything is cached in `data/cache/`.

## Setup

1. In the [Discord Developer Portal](https://discord.com/developers/applications), create an application and add a bot.
   - Under **Bot**, turn on **Message Content Intent** (needed to read the team posts).
   - Under **OAuth2 → URL Generator**, tick the `bot` and `applications.commands` scopes and the
     *View Channels*, *Read Message History*, *Send Messages* and *Attach Files* permissions. Open the URL to invite the bot.
2. Install and run:
   ```bash
   uv venv && uv pip install -r requirements.txt   # or: python -m venv .venv && .venv/bin/pip install -r requirements.txt
   cp .env.example .env                            # then fill in DISCORD_TOKEN (and GUILD_ID)
   .venv/bin/python -m draftbot.bot
   ```

## Team post format

One team per message (the blank logo messages between them are ignored):

```
Borscht (@good kid, m.A.A.d borscht [MWGA])
Roaring Moon (T)
Iron Bundle (Z)
Mega Mawile
Hisuian Electrode
...
```

Players can be looked up by coach name, Discord username/display name, or an @mention. Typing a command shows an
autocomplete list of coaches, and small typos are corrected (`borsht` → Borscht).

Coach names for autocomplete are read on startup and saved to `data/cache/coaches.json`. They refresh automatically a few seconds after
any message in a team channel is posted, edited or deleted. The commands themselves always read the teams fresh.

## Data files you can edit

| File | Purpose |
|---|---|
| `data/dex_names.json` | Display name → Showdown sprite id, taken from the prep doc's Dex tab. Coaches' names are matched to it, so `Ogerpon-Cornerstone` displays as `Ogerpon-C`. |
| `data/aliases.json` | Map a name the bot can't resolve to a PokéAPI slug (e.g. `"ogerpon-c": "ogerpon-cornerstone-mask"`). |
| `data/ability_immunities.json` | Abilities that grant type immunities (Levitate → Ground, etc.). |
| `data/ability_overrides.json` | Force which ability a Pokémon uses for immunities (e.g. `"emolga": "motor-drive"`). By default all of a Pokémon's **non-hidden** abilities count. |

Name handling is automatic for `Mega X`, `Mega X X/Y`, `Alolan/Galarian/Hisuian/Paldean X`, base species with a default form
(`Landorus` → `landorus-incarnate`), partial forms (`Ogerpon-Cornerstone`) and small typos.
If something still can't be found, the bot says so under the image.

## Testing offline

`.venv/bin/python -m tests.render_samples <output-dir>` parses `tests/sample_teams.txt`, resolves every Pokémon and
writes `matchup.png` (Borscht vs Prince) and `types.png` (Borscht) to the output directory.
