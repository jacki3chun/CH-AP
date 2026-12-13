"""Cross-checks how a song went before anything acts on it (a DeathLink, a clear).

Two independent readings of the same play must agree:
- the mod's, taken from the game's note counters the moment the song ends (an outbox "song_end" event);
- the game's own report, scorestats.json, which Clone Hero writes next to settings.ini after every song.
scoredata.bin can't be a third: it only keeps the best play per chart, so a worse play leaves no trace there.
No networking here, so it can be tested on its own.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import library

REPORT_FILE = "scorestats.json"
# The game writes the report a moment after the song ends: how long to wait for it
REPORT_WAIT = 15.0
# How much older than the mod's event the report may look (clock and write timing slack)
REPORT_SLACK = 5.0

# scorestats.json instrument names -> instrument numbers, as in scoredata.bin (see progress.INSTRUMENT_IDS)
INSTRUMENT_NUMBERS = {
    "Guitar": 0, "Bass": 1, "Rhythm": 2, "GuitarCoop": 3, "SixFretGuitar": 4, "SixFretBass": 5, "Drums": 6,
    "Keys": 7, "Band": 8, "ProDrums": 9, "SixFretRhythm": 10, "SixFretGuitarCoop": 11,
}
DIFFICULTY_NUMBERS = {"Easy": 0, "Medium": 1, "Hard": 2, "Expert": 3}


@dataclass
class Play:
    """A play both readings agree on."""
    title: str
    failed: bool
    no_fail: bool
    would_have_failed: bool  # No Fail on and the rock meter emptied at some point (the song played on)
    notes_hit: int
    total_notes: int
    instrument: int | None
    difficulty: int | None
    speed: int
    bot: bool
    checksum: str = ""  # lowercase hex MD5 of the chart, as in scoredata.bin
    score: int = 0
    stars: int = 0
    full_combo: bool = False

    @property
    def accuracy(self) -> int:
        """As the results screen shows it: truncated."""
        return self.notes_hit * 100 // self.total_notes if self.total_notes > 0 else 0


def read_report(path: Path) -> tuple[dict, float] | None:
    """The game's last-play report and when it was written, or None if missing or unreadable."""
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")), path.stat().st_mtime
    except (OSError, ValueError):
        return None


def check(event: dict, report: dict | None, written: float = 0.0) -> tuple[Play | None, str]:
    """(play, "") when the mod's event and the game's report agree; else (None, why not).

    A report written before the event (minus some slack) is from an earlier song: wait for the new one."""
    if report is None:
        return None, "the game's report (scorestats.json) is missing"

    event_time = float(event.get("time") or 0)

    if event_time and written < event_time - REPORT_SLACK:
        return None, "the game's report is from an earlier song"

    players = report.get("players") or []

    if not players:
        return None, "the game's report has no player"

    player = players[0]
    title = str(event.get("title") or "")
    report_title = f"{report.get('artist_name', '')} - {report.get('song_name', '')}"

    if library.song_key(title) != library.song_key(report_title):
        return None, f"the mod says {title!r} but the game's report says {report_title!r}"

    mod_counts = (int(event.get("notes_hit", -1)), int(event.get("total_notes", -1)))
    game_counts = (int(player.get("notes_hit", -2)), int(player.get("total_notes", -2)))

    if mod_counts != game_counts:
        return None, f"notes hit disagree: mod {mod_counts[0]}/{mod_counts[1]}, game {game_counts[0]}/{game_counts[1]}"

    if game_counts[1] <= 0:
        return None, "the song has no notes"

    no_fail = bool(player.get("no_fail"))

    if bool(event.get("no_fail")) != no_fail:
        return None, f"No Fail disagrees: mod {bool(event.get('no_fail'))}, game {no_fail}"

    # When the rock meter emptied (ms), or -1. With No Fail on the song plays on, so it only says it would have failed
    emptied = float(player.get("failed_in_run_time", -1)) >= 0
    failed = emptied and not no_fail

    if bool(event.get("failed")) != failed:
        return None, f"failed disagrees: mod {bool(event.get('failed'))}, game {failed}"

    return Play(
        title=title, failed=failed, no_fail=no_fail, would_have_failed=emptied and no_fail, notes_hit=game_counts[0], total_notes=game_counts[1],
        instrument=INSTRUMENT_NUMBERS.get(str(player.get("instrument", ""))),
        difficulty=DIFFICULTY_NUMBERS.get(str(player.get("difficulty", ""))),
        speed=int(report.get("playback_speed", 100) or 100),
        bot=bool(player.get("is_bot")),
        checksum=str(report.get("checksum") or "").lower(),
        score=int(player.get("score", 0) or 0),
        stars=int(player.get("stars", 0) or 0),
        full_combo=bool(player.get("is_fc")),
    ), ""
