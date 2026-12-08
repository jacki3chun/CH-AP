"""Checks playreport's cross-check of the mod's song-end event against the game's scorestats.json.
Run: python test/unit/test_playreport.py (no Archipelago needed)."""
import copy
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "apworld" / "clone_hero"
package = types.ModuleType("clone_hero"); package.__path__ = [str(ROOT)]; sys.modules["clone_hero"] = package
for name in ("library", "playreport"):
    spec = importlib.util.spec_from_file_location(f"clone_hero.{name}", ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module; spec.loader.exec_module(module)
playreport = sys.modules["clone_hero.playreport"]

# Trimmed from a real scorestats.json (v1.1.0.6161) after a 31/38 guitar play with No Fail on
REPORT = {
    "game_version": "v1.1.0.6161-final", "checksum": "95843F1D6FE2AC4BD16D36460FFC690B", "song_name": "Short Song",
    "artist_name": "Test", "playback_speed": 100,
    "players": [{"instrument": "Guitar", "difficulty": "Expert", "no_fail": True, "notes_hit": 31, "total_notes": 38,
                 "is_bot": False, "failed_in_run_time": -1}],
}
EVENT = {"type": "song_end", "title": "Test - Short Song", "failed": False, "no_fail": True, "accuracy": 81,
         "notes_hit": 31, "total_notes": 38, "time": 1000.0}

failures = 0
def check(name, ok):
    global failures
    print(("ok   " if ok else "FAIL ") + name); failures += not ok

play, why = playreport.check(EVENT, REPORT, written=1001.0)
check("agreeing readings give a play", play is not None and why == "")
check("accuracy truncated like the results screen", play.accuracy == 81)
check("instrument and difficulty mapped", (play.instrument, play.difficulty, play.speed) == (0, 3, 100))
check("no fail and not failed", play.no_fail and not play.failed and not play.bot)

def variant(event_changes=None, player_changes=None, report_changes=None, written=1001.0):
    e = dict(EVENT, **(event_changes or {})); r = copy.deepcopy(REPORT); r.update(report_changes or {})
    r["players"][0].update(player_changes or {})
    return playreport.check(e, r, written)

check("hits disagree -> nothing", variant(event_changes={"notes_hit": 30})[0] is None)
check("totals disagree -> nothing", variant(player_changes={"total_notes": 40})[0] is None)
check("no fail disagrees -> nothing", variant(event_changes={"no_fail": False})[0] is None)
check("failed disagrees -> nothing", variant(event_changes={"no_fail": False}, player_changes={"no_fail": False, "failed_in_run_time": 12.5})[0] is None)
nf_empty, why = variant(player_changes={"failed_in_run_time": 13765})
check("No Fail on, meter emptied: not a fail, would have failed", nf_empty is not None and not nf_empty.failed and nf_empty.would_have_failed)
check("other song -> nothing", variant(report_changes={"song_name": "Other"})[0] is None)
check("old report -> nothing (wait)", "earlier song" in variant(written=900.0)[1])
check("missing report -> nothing", playreport.check(EVENT, None)[0] is None)
check("no notes -> nothing", variant(event_changes={"notes_hit": 0, "total_notes": 0},
                                     player_changes={"notes_hit": 0, "total_notes": 0})[0] is None)
failed, _ = variant(event_changes={"failed": True, "no_fail": False}, player_changes={"failed_in_run_time": 12.5, "no_fail": False})
check("a fail both agree on", failed is not None and failed.failed)
check("bot play flagged", variant(player_changes={"is_bot": True})[0].bot)
check("title case and spacing ignored", variant(event_changes={"title": "test - short  song"})[0] is not None)

print("all passed" if not failures else f"{failures} failed")
sys.exit(1 if failures else 0)
