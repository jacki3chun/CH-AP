"""Undoes the folder switch of client versions before 1.0.1, which changed files on disk.

Clone Hero is now switched to the "Archipelago Songs" folder by the mod, in the game's memory only (see the mod's
Folders.cs): settings.ini and the Songs folder are never touched. Older clients instead renamed Songs to
HIDDEN_SONGS_NAME, pointed settings.ini at the Archipelago folder and its own cache file, and left a marker with the
folders to put back. LegacyFolders puts all that back once, while Clone Hero is closed (it rewrites settings.ini when
it exits), and removes the AP folder from settings.ini if it's there for any other reason.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Callable

from . import library

MARKER_NAME = "archipelago_folders.json"
WATCHER_NAME = "archipelago_restore.ps1"
HIDDEN_SONGS_NAME = "Songs (hidden by Archipelago)"
AP_CACHE_FILE = "archipelago_songcache.bin"


def clone_hero_running() -> bool:
    if sys.platform != "win32":
        return False  # can't tell: assume closed

    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Clone Hero.exe", "/NH"], capture_output=True,
                             text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return "clone hero.exe" in out.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


class LegacyFolders:
    def __init__(self, game_dir: Path, ap_dir: Path, cache_dir: Path, log: Callable[[str], None],
                 running: Callable[[], bool] = clone_hero_running,
                 on_change: Callable[[], None] = lambda: None) -> None:
        self.game_dir = game_dir
        self.ap_dir = ap_dir
        self.cache_dir = cache_dir  # where Clone Hero keeps its song cache
        self.log = log
        self.running = running
        self.on_change = on_change  # called once the Songs folder is back: song paths changed
        self.notice = ""
        self.done = False

    @property
    def settings_ini(self) -> Path:
        return self.game_dir / "settings.ini"

    @property
    def songs_dir(self) -> Path:
        return self.game_dir / "Songs"

    @property
    def hidden_songs_dir(self) -> Path:
        return self.game_dir / HIDDEN_SONGS_NAME

    @property
    def marker_path(self) -> Path:
        return self.game_dir / MARKER_NAME

    def default_songs_dir(self) -> Path:
        """Where the default Songs folder's songs are right now (still hidden until the old switch is undone)."""
        return self.hidden_songs_dir if self.hidden_songs_dir.is_dir() else self.songs_dir

    def read_marker(self) -> dict | None:
        try:
            data = json.loads(self.marker_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def saved_dirs(self) -> list[Path]:
        marker = self.read_marker()
        return [Path(p) for p in marker.get("saved_dirs", [])] if marker else []

    def _ap_in_settings(self) -> bool:
        ap = self.ap_dir.resolve()
        return any(d.resolve() == ap for d in library.read_song_dirs(self.settings_ini))

    def pending(self) -> bool:
        return (self.marker_path.exists() or self.hidden_songs_dir.exists() or self._ap_in_settings()
                or (self.game_dir / WATCHER_NAME).exists())

    def _notice(self, text: str) -> None:
        if text != self.notice:
            self.notice = text
            self.log(text)

    def step(self) -> None:
        """Called every poll until there's nothing left to undo."""
        if self.done:
            return

        if not self.pending():
            self.done = True
            return

        if self.running():
            self._notice("Your song folders were left switched by an older version of this client: they're put "
                         "back as soon as Clone Hero is closed.")
            return

        marker = self.read_marker()

        if self.hidden_songs_dir.is_dir():
            try:
                if self.songs_dir.exists():
                    if any(self.songs_dir.iterdir()):
                        self._notice(f"Both {self.songs_dir} and {self.hidden_songs_dir} have songs: move them "
                                     f"together into Songs yourself.")
                        return
                    self.songs_dir.rmdir()  # an empty one Clone Hero made while Songs was hidden

                self.hidden_songs_dir.rename(self.songs_dir)
            except OSError as e:
                self._notice(f"Couldn't put your Songs folder back yet ({e}): is a file in it open? Retrying...")
                return

        ap = self.ap_dir.resolve()
        dirs = [d for d in library.read_song_dirs(self.settings_ini) if d.resolve() != ap]

        if marker:
            dirs = [Path(p) for p in marker.get("saved_dirs", [])]

            if marker.get("cache_file"):
                library.write_ini_value(self.settings_ini, "game", "cache_file", marker["cache_file"])

        if marker or self._ap_in_settings():
            library.write_song_dirs(self.settings_ini, dirs)

        if library.read_ini_value(self.settings_ini, "game", "cache_file") == AP_CACHE_FILE:
            library.write_ini_value(self.settings_ini, "game", "cache_file", "songcache.bin")

        for leftover in (self.marker_path, self.game_dir / WATCHER_NAME, self.cache_dir / AP_CACHE_FILE):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass

        self.done = True
        self.on_change()
        self.log("Put back the song folders an older version of this client had switched: "
                 f"{', '.join(map(str, dirs)) or 'the default Songs folder'}.")
