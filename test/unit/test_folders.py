"""Checks that the client undoes the folder switch of clients before 1.0.1 (folders.LegacyFolders).
Run: python test/unit/test_folders.py (no Archipelago needed)."""
import importlib.util
import json
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "apworld" / "clone_hero"
package = types.ModuleType("clone_hero"); package.__path__ = [str(ROOT)]; sys.modules["clone_hero"] = package
for name in ("library", "folders"):
    spec = importlib.util.spec_from_file_location(f"clone_hero.{name}", ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module; spec.loader.exec_module(module)
folders = sys.modules["clone_hero.folders"]
library = sys.modules["clone_hero.library"]

failures = 0
def check(name, ok):
    global failures
    print(("ok   " if ok else "FAIL ") + name); failures += not ok


def old_switch(game: Path, cache: Path, extra: str) -> None:
    """What a client before 1.0.1 left while connected."""
    ap = game / "Archipelago Songs"
    (game / folders.HIDDEN_SONGS_NAME / "Some Song").mkdir(parents=True)
    ap.mkdir()
    (game / "settings.ini").write_text(f"[game]\ncache_file = {folders.AP_CACHE_FILE}\n[directories]\npath0 = {ap}\n"
                                       f"[other]\nkeep = 1\n", encoding="utf-8")
    (game / folders.MARKER_NAME).write_text(json.dumps({"saved_dirs": [extra], "restore": True, "hid_songs": True,
                                                        "cache_file": "songcache.bin"}), encoding="utf-8")
    (game / folders.WATCHER_NAME).write_text("# old helper", encoding="utf-8")
    (cache / folders.AP_CACHE_FILE).write_bytes(b"x")


with tempfile.TemporaryDirectory() as tmp:
    game, cache = Path(tmp) / "Clone Hero", Path(tmp) / "LocalLow"
    game.mkdir(); cache.mkdir()
    extra = str(Path(tmp) / "More Songs")
    old_switch(game, cache, extra)
    logs, running, changed = [], [True], []
    f = folders.LegacyFolders(game, game / "Archipelago Songs", cache, logs.append, running=lambda: running[0],
                              on_change=lambda: changed.append(1))

    check("old switch is pending", f.pending())
    check("library sees the hidden Songs folder", f.default_songs_dir() == game / folders.HIDDEN_SONGS_NAME)
    f.step(); f.step()
    check("waits while Clone Hero runs (one notice)", len(logs) == 1 and (game / folders.MARKER_NAME).exists())

    running[0] = False
    f.step()
    ini = game / "settings.ini"
    check("Songs folder back", (game / "Songs" / "Some Song").is_dir() and not (game / folders.HIDDEN_SONGS_NAME).exists())
    check("saved folders back", library.read_song_dirs(ini) == [Path(extra)])
    check("cache file back", library.read_ini_value(ini, "game", "cache_file") == "songcache.bin")
    check("other settings kept", library.read_ini_value(ini, "other", "keep") == "1")
    check("leftovers removed", not any(p.exists() for p in (game / folders.MARKER_NAME, game / folders.WATCHER_NAME,
                                                            cache / folders.AP_CACHE_FILE)))
    check("song paths changed once", changed == [1])
    check("nothing left to do", not f.pending())
    f.step()
    check("later polls change nothing", changed == [1])

with tempfile.TemporaryDirectory() as tmp:
    game, cache = Path(tmp) / "Clone Hero", Path(tmp) / "LocalLow"
    game.mkdir(); cache.mkdir()
    ap = game / "Archipelago Songs"
    (game / "Songs").mkdir()
    (game / "settings.ini").write_text(f"[directories]\npath0 = D:\\Songs\npath1 = {ap}\n", encoding="utf-8")
    f = folders.LegacyFolders(game, ap, cache, lambda s: None, running=lambda: False)
    f.step()
    check("AP folder alone in settings.ini removed, others kept",
          library.read_song_dirs(game / "settings.ini") == [Path("D:\\Songs")])

with tempfile.TemporaryDirectory() as tmp:
    game = Path(tmp)
    (game / "Songs").mkdir()
    (game / "settings.ini").write_text("[directories]\npath0 = \n", encoding="utf-8")
    before = (game / "settings.ini").read_bytes()
    f = folders.LegacyFolders(game, game / "Archipelago Songs", game, lambda s: None, running=lambda: False)
    f.step()
    check("clean install: nothing touched", (game / "settings.ini").read_bytes() == before and f.done)

print("all passed" if not failures else f"{failures} failed")
sys.exit(1 if failures else 0)
