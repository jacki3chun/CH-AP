"""Checks the tracker panel's row model (gui.py) against a fake client: which rows show, their colors and the tapped
song's lines. Run: python test/unit/test_gui.py (no Archipelago or Kivy needed)."""
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "apworld" / "clone_hero"
package = types.ModuleType("clone_hero"); package.__path__ = [str(ROOT)]; sys.modules["clone_hero"] = package
for name in ("ids", "progress", "gui"):
    spec = importlib.util.spec_from_file_location(f"clone_hero.{name}", ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module; spec.loader.exec_module(module)
ids, progress, gui = (sys.modules[f"clone_hero.{n}"] for n in ("ids", "progress", "gui"))

failures = 0
def check(name, ok):
    global failures
    print(("ok   " if ok else "FAIL ") + name); failures += not ok


class FakeCtx:
    def __init__(self, goal_song=""):
        self.rules = progress.Rules(checks=[ids.CHECK_CLEAR, 3, 5, ids.CHECK_ACCURACY], accuracy_check=90,
                                    clear_min_accuracy=85, pieces_required=4)
        self.songs = ["A - One", "B - Two", "C - Three"]
        self.goal_song = goal_song
        self.unlocked = {1, 3}
        self.pieces = 1
        self.checked_locations = {ids.LOCATION_TABLE[ids.song_location(1, c)] for c in self.rules.checks}
        self.checked_locations.add(ids.LOCATION_TABLE[ids.song_location(3, ids.CHECK_CLEAR)])
        self.finished_game = False
        self.in_library = {"A - One", "B - Two"}
        self.results = {"C - Three": progress.SongResult(cleared=True, stars=4, accuracy=87)}

    def goal_unlocked(self):
        return bool(self.goal_song) and self.pieces >= self.rules.pieces_required

    def find_song(self, title):
        return object() if title in self.in_library else None

    def result_for(self, title, key):
        return self.results.get(title, progress.SongResult())


ctx = FakeCtx()
rows = gui.song_rows(ctx, show_locked=False)
check("unlocked songs only", [r.slot for r in rows] == [1, 3])
check("song 1 complete and green", rows[0].complete and rows[0].color() == gui.DONE)
check("song 3 missing from library: red", rows[1].color() == gui.MISSING)
check("song 3 cells", rows[1].done == {ids.CHECK_CLEAR: True, 3: False, 5: False, ids.CHECK_ACCURACY: False})

rows = gui.song_rows(ctx, show_locked=True)
check("show locked adds song 2, unlit", [r.slot for r in rows] == [1, 2, 3] and rows[1].color() is None)

ctx.in_library.add("C - Three")
row = gui.song_rows(ctx, False)[1]
check("song 3 in library: orange", row.color() == gui.UNLOCKED)
lines = gui.song_details(ctx, row)
check("details: best play", "Best so far: cleared, 4 stars, 87%" in lines[1])
check("details: open checks", any("3 stars (best: 4)" in l for l in lines) and any("90% accuracy (best: 87%)" in l for l in lines)
      and not any("clear it" in l for l in lines))
locked = gui.song_details(ctx, gui.song_rows(ctx, True)[1])
check("details: locked song names its item", 'waiting for the "Song 2" item' in locked[1])

ctx = FakeCtx(goal_song="G - Goal")
rows = gui.song_rows(ctx, False)
check("locked goal song hidden", rows[0].slot == 1)
rows = gui.song_rows(ctx, True)
check("locked goal song shown first when showing locked", rows[0].slot == gui.GOAL_SLOT and rows[0].color() is None)
check("locked goal details: pieces", "4 Setlist Pieces (you have 1)" in gui.song_details(ctx, rows[0])[2])
ctx.pieces = 4; ctx.in_library.add("G - Goal")
row = gui.song_rows(ctx, False)[0]
check("unlocked goal song: purple", row.slot == gui.GOAL_SLOT and row.color() == gui.GOAL)
ctx.results["G - Goal"] = progress.SongResult(cleared=True)
check("cleared goal song: green", gui.song_rows(ctx, False)[0].color() == gui.DONE)

check("labels", [gui.check_label(c, ctx.rules) for c in ctx.rules.checks] == ["Clear", "3 Stars", "5 Stars", "90%"])
check("rules line", gui.rules_line(progress.Rules(instrument="drums", difficulty=2)) ==
      "Drums · Hard+ · 100% speed or faster")

print("all passed" if not failures else f"{failures} failed")
sys.exit(1 if failures else 0)
