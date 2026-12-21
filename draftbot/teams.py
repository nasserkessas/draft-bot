"""Read and parse draft teams from the league's team channels.

Teams are read fresh from Discord every time (never cached), because rosters
change during the season.

Expected format (one team per message; blank/logo messages are ignored):

    Borscht (@good kid, m.A.A.d borscht [MWGA])
    Roaring Moon (T)
    Ogerpon-Cornerstone
    Iron Bundle (Z)
    ...
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

import discord

# Zero-width / invisible characters Discord users frequently paste in.
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
_HEADER_RE = re.compile(r"^(?P<name>.+?)\s*\(\s*(?P<handle>(?:<@!?\d+>|@).*)\)\s*$")
_MENTION_RE = re.compile(r"<@!?(\d+)>")
_MARKDOWN_RE = re.compile(r"^(?:#{1,3}\s+|[-*>]\s+|\d+\.\s+)|\*\*|__|~~|`")
_MARKER_RE = re.compile(r"\(\s*([TZ])\s*\)", re.IGNORECASE)


@dataclass
class TeamMember:
    name: str  # as written in the channel, markers stripped
    tera_captain: bool = False
    z_captain: bool = False


@dataclass
class Team:
    coach: str
    handle: str
    channel: str
    members: list[TeamMember] = field(default_factory=list)
    user_id: int | None = None  # from an @mention in the header
    names: list[str] = field(default_factory=list)  # that user's Discord names


def _clean(line: str) -> str:
    line = line.translate(_INVISIBLE).replace("\u00a0", " ").strip()
    return _MARKDOWN_RE.sub("", line).strip()


def parse_member(line: str) -> TeamMember:
    markers = {m.upper() for m in _MARKER_RE.findall(line)}
    name = _MARKER_RE.sub("", line).strip()
    return TeamMember(name=name, tera_captain="T" in markers, z_captain="Z" in markers)


def parse_teams(text: str, channel: str = "") -> list[Team]:
    """Parse every team block in a message. Blocks are separated by blank lines."""
    teams: list[Team] = []
    block: list[str] = []

    def flush():
        if len(block) >= 2:
            m = _HEADER_RE.match(block[0])
            coach, handle = (m["name"].strip(), m["handle"].strip().lstrip("@")) if m else (block[0], "")
            mention = _MENTION_RE.fullmatch(handle)
            members = [parse_member(l) for l in block[1:]]
            teams.append(Team(coach, "" if mention else handle, channel, [x for x in members if x.name],
                              user_id=int(mention[1]) if mention else None))
        block.clear()

    for raw in text.splitlines():
        line = _clean(raw)
        if line:
            block.append(line)
        else:
            flush()
    flush()
    return teams


async def fetch_teams(guild: discord.Guild, channel_names: list[str]) -> list[Team]:
    teams: list[Team] = []
    # Channel names may carry a decorative prefix, e.g. "📋・spatial-teams".
    channels = [c for c in guild.text_channels if any(c.name == n or c.name.endswith(n) for n in channel_names)]
    for channel in channels:
        async for msg in channel.history(limit=None, oldest_first=True):
            if not msg.content:
                continue
            users = {u.id: u for u in msg.mentions}
            for team in parse_teams(msg.content, channel.name):
                if (u := users.get(team.user_id)) is not None:
                    team.names = list({u.name, u.display_name, getattr(u, "global_name", None) or u.name})
                    team.handle = team.handle or u.display_name
                teams.append(team)
    return teams


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def find_team(teams: list[Team], query: str) -> Team | None:
    """Match by coach name or @handle: exact first, then a unique prefix/substring."""
    if mention := _MENTION_RE.fullmatch(query.strip()):
        uid = int(mention[1])
        return next((t for t in teams if t.user_id == uid), None)
    q = _norm(query.lstrip("@"))
    if not q:
        return None

    def keys(t: Team) -> list[str]:
        return [k for k in (_norm(t.coach), _norm(t.handle), *map(_norm, t.names)) if k]

    for primary in (True, False):  # coach name first, then Discord names
        exact = [t for t in teams if (keys(t)[:1] if primary else keys(t)).count(q)]
        if exact:
            return exact[0]
    for test in (str.startswith, lambda a, b: b in a):
        hits = [t for t in teams if any(test(k, q) for k in keys(t))]
        if len(hits) == 1:
            return hits[0]
    # Autocorrect typos ("borsht" -> Borscht). Short queries need a closer match.
    by_key = {k: t for t in teams for k in keys(t)}
    cutoff = 0.8 if len(q) <= 3 else 0.6
    close = difflib.get_close_matches(q, list(by_key), n=1, cutoff=cutoff)
    return by_key[close[0]] if close else None
