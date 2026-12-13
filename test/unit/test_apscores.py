"""Checks the AP scores kept by the client (progress.record_play and friends) and the report fields they come from.
Run: python test/unit/test_apscores.py (no Archipelago needed)."""
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "apworld" / "clone_hero"
package = types.ModuleType("clone_hero"); package.__path__ = [str(ROOT)]; sys.modules["clone_hero"] = package
for name in ("ids", "scores", "progress", "library", "playreport"):
    spec = importlib.util.spec_from_file_location(f"clone_hero.{name}", ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module; spec.loader.exec_module(module)
progress = sys.modules["clone_hero.progress"]
playreport = sys.modules["clone_hero.playreport"]
ids = sys.modules["clone_hero.ids"]

failures = 0
def check(name, ok):
    global failures
    print(("ok   " if ok else "FAIL ") + name); failures += not ok

# The report gives what a row needs
report = {"checksum": "E9391A3349CCD5C20DA188AD05201567", "song_name": "Probe B", "artist_name": "Lab", "playback_speed": 100,
          "players": [{"instrument": "Guitar", "difficulty": "Expert", "no_fail": False, "notes_hit": 31, "total_notes": 38,
                       "is_bot": False, "failed_in_run_time": -1, "score": 2614, "stars": 2, "is_fc": False}]}
event = {"title": "Lab - Probe B", "failed": False, "no_fail": False, "notes_hit": 31, "total_notes": 38, "time": 0}
play, why = playreport.check(event, report, 0)
check("report read", play is not None and play.checksum == "e9391a3349ccd5c20da188ad05201567" and play.score == 2614
      and play.stars == 2 and not play.full_combo and play.accuracy == 81)

# Recording plays: best of each value per instrument/difficulty/speed, play count up
row = progress.play_row(0, 3, 81, False, 100, 2, 2614)
e = progress.record_play(None, row)
check("first play", e == [1, [[0, 3, 81, 0, 100, 2, 0, 2614]]])
e = progress.record_play(e, progress.play_row(0, 3, 70, True, 100, 3, 2000))
check("second play merges best values", e == [2, [[0, 3, 81, 1, 100, 3, 0, 2614]]])
e = progress.record_play(e, progress.play_row(0, 2, 99, False, 100, 5, 9000))
check("other difficulty: own row", e[0] == 3 and len(e[1]) == 2)
check("input entry not changed", progress.record_play(e, row) is not e and e[0] == 3)

# Server copy and local copy merged
a = [2, [[0, 3, 81, 0, 100, 2, 0, 2614]]]
b = [1, [[0, 3, 90, 0, 100, 4, 0, 3000]], ]
m = progress.merge_entries(a, b)
check("merge keeps best and max plays", m == [2, [[0, 3, 90, 0, 100, 4, 0, 3000]]])
check("merge with nothing", progress.merge_entries(None, a) == a and progress.merge_entries(a, None) == a)

# Checks from AP scores: everything in the store counts (no baseline, no snapshot)
rules = progress.Rules(instrument="guitar", difficulty=3, checks=[ids.CHECK_CLEAR] + list(ids.CHECK_STARS.values()))
songs = progress.ap_song_scores({"e9391a33": [2, [[0, 3, 81, 0, 100, 3, 0, 2614]]], "bad": "x"})
result = progress.song_result({"e9391a33"}, songs, None, rules, None)
check("AP scores give the result", result.cleared and result.stars == 3 and "bad" not in songs)
check("only qualifying plays count",
      not progress.song_result({"x"}, progress.ap_song_scores({"x": [1, [[0, 1, 99, 1, 100, 7, 0, 9]]]}), None, rules).cleared)

print("all passed" if not failures else f"{failures} failed")
sys.exit(1 if failures else 0)
