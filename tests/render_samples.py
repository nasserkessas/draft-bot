"""Offline check: parse sample teams, resolve every Pokémon, render graphics to an output dir."""
import asyncio, sys
from pathlib import Path
from draftbot.teams import parse_teams, find_team
from draftbot.pokedata import PokeData
from draftbot.render import Entry, render_matchup, render_moves, render_speed, render_types
from draftbot.moves import team_moves

async def main(out: Path):
    teams = parse_teams((Path(__file__).parent / "sample_teams.txt").read_text())
    print(len(teams), "teams")
    pd = PokeData()
    try:
        for t in teams:
            mons = await pd.get_many([m.name for m in t.members])
            for m, p in zip(t.members, mons):
                flag = "".join(c for c, on in (("T", m.tera_captain), ("Z", m.z_captain)) if on)
                print(f"  {t.coach:12} {m.name:22} {flag:2} -> " + (f"[{p.display}] {p.slug} {p.types} spe={p.speed} sprite={'y' if p.sprite_path else 'N'}" if p else "MISSING"))
        async def entries(t):
            return [Entry(m, p) for m, p in zip(t.members, await pd.get_many([m.name for m in t.members]))]
        you, opp = find_team(teams, "borscht"), find_team(teams, "prince")
        (out / "matchup.png").write_bytes(render_matchup(you, await entries(you), opp, await entries(opp)).read())
        (out / "types.png").write_bytes(render_types(you, await entries(you)).read())
        (out / "speed.png").write_bytes(render_speed(you, await entries(you)).read())
        ye = await entries(you)
        (out / "moves.png").write_bytes(render_moves(you, ye, team_moves(ye)).read())
    finally:
        await pd.close()

asyncio.run(main(Path(sys.argv[1])))
