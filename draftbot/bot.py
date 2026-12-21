"""Discord bot: /matchup and /types for the draft league."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re

import aiohttp

import discord
from discord import app_commands
from dotenv import load_dotenv

from .pokedata import CACHE, PokeData
from .moves import team_moves
from .render import Entry, render_matchup, render_moves, render_speed, render_types
from .teams import Team, fetch_teams, find_team

load_dotenv()
log = logging.getLogger("draftbot")

TEAM_CHANNELS = [c.strip() for c in os.getenv("TEAM_CHANNELS", "spatial-teams,temporal-teams").split(",") if c.strip()]
GUILD_ID = os.getenv("GUILD_ID")  # optional: sync commands instantly to one server
COACHES_FILE = CACHE / "coaches.json"


def _conference(channel: str) -> str:
    for name in TEAM_CHANNELS:
        if channel.endswith(name):
            return name.removesuffix("-teams").title()
    return channel


class DraftBot(discord.Client):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True  # needed to read the team channels
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.poke = PokeData()
        # Coach names for autocomplete only; commands always read teams fresh.
        self.coaches: list[dict] = self._load_coaches()
        self._refresh_task: asyncio.Task | None = None

    @staticmethod
    def _load_coaches() -> list[dict]:
        try:
            return json.loads(COACHES_FILE.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    def _team_guild(self) -> discord.Guild | None:
        return self.get_guild(int(GUILD_ID)) if GUILD_ID else (self.guilds[0] if self.guilds else None)

    async def refresh_coaches(self) -> None:
        guild = self._team_guild()
        if guild is None:
            return
        teams = await fetch_teams(guild, TEAM_CHANNELS)
        self.coaches = [
            {"coach": t.coach, "names": t.names, "user_id": t.user_id, "conference": _conference(t.channel),
             "size": len(t.members)}
            for t in teams
        ]
        COACHES_FILE.parent.mkdir(parents=True, exist_ok=True)
        COACHES_FILE.write_text(json.dumps(self.coaches, indent=1, ensure_ascii=False), encoding="utf-8")
        log.info("Stored %d coaches in %s", len(self.coaches), COACHES_FILE)

    def schedule_refresh(self, delay: float = 5) -> None:
        """Refresh the coach list shortly after a change in a team channel (debounced)."""
        if self._refresh_task and not self._refresh_task.done():
            self._refresh_task.cancel()

        async def later():
            await asyncio.sleep(delay)
            await self.refresh_coaches()

        self._refresh_task = asyncio.create_task(later())

    async def on_ready(self) -> None:
        log.info("Logged in as %s", self.user)
        await self.refresh_coaches()

    def _is_team_channel(self, channel_id: int) -> bool:
        ch = self.get_channel(channel_id)
        return bool(ch and any(ch.name.endswith(n) for n in TEAM_CHANNELS))

    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
        if self._is_team_channel(payload.channel_id):
            self.schedule_refresh()

    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        if self._is_team_channel(payload.channel_id):
            self.schedule_refresh()

    async def on_message(self, message: discord.Message) -> None:
        if self._is_team_channel(message.channel.id):
            self.schedule_refresh()

    async def setup_hook(self) -> None:
        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

    async def close(self) -> None:
        await self.poke.close()
        await super().close()


bot = DraftBot()


async def _entries(team: Team) -> tuple[list[Entry], list[str]]:
    mons = await bot.poke.get_many([m.name for m in team.members])
    entries = [Entry(member, mon) for member, mon in zip(team.members, mons)]
    missing = [e.member.name for e in entries if e.mon is None]
    return entries, missing


async def _lookup(interaction: discord.Interaction, *names: str) -> list[Team] | None:
    teams = await fetch_teams(interaction.guild, TEAM_CHANNELS)
    found, unknown = [], []
    for name in names:
        team = find_team(teams, name)
        (found if team else unknown).append(team or name)
    if unknown:
        coaches = ", ".join(sorted(t.coach for t in teams)) or "none found"
        await interaction.followup.send(
            f"Couldn't find a team for **{', '.join(unknown)}**.\nCoaches: {coaches}", ephemeral=True
        )
        return None
    return found


async def coach_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    q = "".join(c for c in current.lower() if c.isalnum())

    def score(c: dict) -> int | None:
        keys = ["".join(ch for ch in k.lower() if ch.isalnum()) for k in [c["coach"], *c["names"]]]
        if not q:
            return 0
        if any(k.startswith(q) for k in keys):
            return 0
        if any(q in k for k in keys):
            return 1
        return None

    ranked = sorted(
        ((s, c) for c in bot.coaches if (s := score(c)) is not None),
        key=lambda sc: (sc[0], sc[1]["coach"].lower()),
    )
    if not ranked and q:  # nothing contains the text: suggest the closest spellings
        import difflib
        names = {c["coach"].lower(): c for c in bot.coaches}
        ranked = [(2, names[n]) for n in difflib.get_close_matches(current.lower(), list(names), n=5, cutoff=0.4)]
    return [
        app_commands.Choice(name=f"{c['coach']} ({c['conference']})"[:100], value=c["coach"])
        for _, c in ranked[:25]
    ]


def _safe_filename(*parts: str) -> str:
    stem = "_".join(re.sub(r"[^A-Za-z0-9-]+", "", p) or "team" for p in parts)
    return f"{stem}.png"


async def _send_image(interaction: discord.Interaction, img, filename: str, content: str | None) -> None:
    """Upload the graphic, retrying if the connection drops mid-upload."""
    for attempt in range(3):
        img.seek(0)
        try:
            await interaction.followup.send(content=content, file=discord.File(img, filename))
            return
        except (aiohttp.ClientError, ConnectionError, asyncio.TimeoutError) as e:
            if attempt == 2:
                raise
            log.warning("Upload failed (%s), retrying", e)
            await asyncio.sleep(1 + attempt)


def _missing_note(missing: list[str]) -> str | None:
    if not missing:
        return None
    return "Couldn't find on PokéAPI (add to `data/aliases.json`): " + ", ".join(missing)


@bot.tree.command(description="Show a matchup graphic between two coaches' teams")
@app_commands.describe(player="Your coach name", opponent="Opponent's coach name")
@app_commands.autocomplete(player=coach_autocomplete, opponent=coach_autocomplete)
@app_commands.guild_only()
async def matchup(interaction: discord.Interaction, player: str, opponent: str):
    await interaction.response.defer(thinking=True)
    teams = await _lookup(interaction, player, opponent)
    if not teams:
        return
    you, opp = teams
    (you_e, miss1), (opp_e, miss2) = [await _entries(t) for t in (you, opp)]
    img = render_matchup(you, you_e, opp, opp_e)
    await _send_image(interaction, img, _safe_filename("matchup", you.coach, "vs", opp.coach),
                      _missing_note(miss1 + miss2))


@bot.tree.command(description="Show a type effectiveness chart for a coach's team")
@app_commands.describe(player="Coach name")
@app_commands.autocomplete(player=coach_autocomplete)
@app_commands.guild_only()
async def types(interaction: discord.Interaction, player: str):
    await interaction.response.defer(thinking=True)
    teams = await _lookup(interaction, player)
    if not teams:
        return
    team = teams[0]
    entries, missing = await _entries(team)
    img = render_types(team, entries)
    await _send_image(interaction, img, _safe_filename("types", team.coach), _missing_note(missing))


@bot.tree.command(description="Show a coach's speed tiers")
@app_commands.describe(player="Coach name")
@app_commands.autocomplete(player=coach_autocomplete)
@app_commands.guild_only()
async def speed(interaction: discord.Interaction, player: str):
    await interaction.response.defer(thinking=True)
    teams = await _lookup(interaction, player)
    if not teams:
        return
    team = teams[0]
    entries, missing = await _entries(team)
    img = render_speed(team, entries)
    await _send_image(interaction, img, _safe_filename("speed", team.coach), _missing_note(missing))


@bot.tree.command(description="Show a coach's hazards, removal, recovery, pivots, priority and other key moves")
@app_commands.describe(player="Coach name")
@app_commands.autocomplete(player=coach_autocomplete)
@app_commands.guild_only()
async def moves(interaction: discord.Interaction, player: str):
    await interaction.response.defer(thinking=True)
    teams = await _lookup(interaction, player)
    if not teams:
        return
    team = teams[0]
    entries, missing = await _entries(team)
    img = render_moves(team, entries, team_moves(entries))
    await _send_image(interaction, img, _safe_filename("moves", team.coach), _missing_note(missing))


@bot.tree.error
async def on_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    log.exception("Command failed", exc_info=error)
    msg = "Something went wrong generating that graphic."
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set DISCORD_TOKEN in .env")
    bot.run(token, root_logger=True)


if __name__ == "__main__":
    main()
