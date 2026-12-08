"""Switches Clone Hero's song folders to "Archipelago Songs" while connected, and back afterwards.

Clone Hero always scans Documents/Clone Hero/Songs on top of the folders in settings.ini, so while switched that
folder is renamed to HIDDEN_SONGS_NAME (nothing is copied or deleted). Clone Hero rewrites settings.ini with its own
copy of the folders when it exits, so files are only changed while Clone Hero is closed. A marker file records the folders to put back; while it exists, Clone Hero is switched:
- connect: switch (waiting for Clone Hero to close if it's open)
- /disconnect or closing the client: restore. If Clone Hero is open, a hidden helper waits for it to exit and
  restores then, unless the client connects again first (the marker's "restore" flag is cleared).
- a lost connection changes nothing (the client reconnects by itself)
- the client starting with the marker present: restore (repairs an interrupted session)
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
# While switched Clone Hero keeps its song list in its own cache, so your library's cache is untouched
AP_CACHE_FILE = "archipelago_songcache.bin"
DEFAULT_CACHE_FILE = "songcache.bin"

AP, LIBRARY = "ap", "library"

WATCHER_SCRIPT = r"""
param([string]$Settings, [string]$Marker)
# Written by the Clone Hero Archipelago client: puts back your song folders once Clone Hero has closed.
while (Get-Process -Name 'Clone Hero' -ErrorAction SilentlyContinue) { Start-Sleep -Seconds 2 }
Start-Sleep -Seconds 1
if (-not (Test-Path -LiteralPath $Marker)) { exit }
$m = [IO.File]::ReadAllText($Marker) | ConvertFrom-Json
if (-not $m.restore) { exit }
if ($m.hid_songs) {
    $game = Split-Path -Parent $Marker
    $songs = Join-Path $game 'Songs'
    $hidden = Join-Path $game 'Songs (hidden by Archipelago)'
    if (Test-Path -LiteralPath $hidden) {
        if (Test-Path -LiteralPath $songs) {
            if (Get-ChildItem -LiteralPath $songs -Force | Select-Object -First 1) { exit }  # not empty: leave it to the client
            Remove-Item -LiteralPath $songs -Force
        }
        Rename-Item -LiteralPath $hidden -NewName 'Songs'
    }
}
$new = @()
$i = 0
foreach ($d in @($m.saved_dirs)) { if ($d) { $new += "path$i = $d"; $i++ } }
if (-not $new) { $new = @('path0 = ') }
$out = New-Object System.Collections.Generic.List[string]
$section = ''
$written = $false
if (Test-Path -LiteralPath $Settings) {
    foreach ($line in [IO.File]::ReadAllLines($Settings)) {
        $t = $line.Trim()
        if ($t.StartsWith('[') -and $t.EndsWith(']')) {
            $section = $t.Substring(1, $t.Length - 2).Trim().ToLowerInvariant()
            $out.Add($line)
            if ($section -eq 'directories') { foreach ($n in $new) { $out.Add($n) }; $written = $true }
            continue
        }
        if ($section -eq 'directories' -and $line -match '^\s*path\d+\s*=') { continue }
        if ($section -eq 'game' -and $m.cache_file -and $line -match '^\s*cache_file\s*=') { $out.Add("cache_file = $($m.cache_file)"); continue }
        $out.Add($line)
    }
}
if (-not $written) { $out.Add(''); $out.Add('[directories]'); foreach ($n in $new) { $out.Add($n) } }
[IO.File]::WriteAllText($Settings, (($out -join "`n") + "`n"), (New-Object Text.UTF8Encoding($false)))
Remove-Item -LiteralPath $Marker -Force
"""


def clone_hero_running() -> bool:
    if sys.platform != "win32":
        return False  # can't tell: assume closed

    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Clone Hero.exe", "/NH"], capture_output=True,
                             text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return "clone hero.exe" in out.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


class FolderSwitcher:
    def __init__(self, game_dir: Path, ap_dir: Path, log: Callable[[str], None],
                 running: Callable[[], bool] = clone_hero_running,
                 on_change: Callable[[], None] = lambda: None) -> None:
        self.game_dir = game_dir
        self.ap_dir = ap_dir
        self.log = log
        self.running = running
        self.on_change = on_change  # called after Songs is hidden or restored: song paths changed
        self.watcher_started = False
        self.waiting_notice = ""
        # A marker left from an earlier session means Clone Hero is still switched: put it back
        self.wanted: str | None = LIBRARY if self.marker_path.exists() else None

    @property
    def settings_ini(self) -> Path:
        return self.game_dir / "settings.ini"

    @property
    def songs_dir(self) -> Path:
        return self.game_dir / "Songs"

    @property
    def hidden_songs_dir(self) -> Path:
        return self.game_dir / HIDDEN_SONGS_NAME

    def default_songs_dir(self) -> Path:
        """Where the default Songs folder's songs are right now."""
        return self.hidden_songs_dir if self.hidden_songs_dir.is_dir() else self.songs_dir

    def _songs_visible(self) -> bool:
        try:
            return self.songs_dir.is_dir() and any(self.songs_dir.iterdir())
        except OSError:
            return False

    def _hide_songs(self) -> bool:
        if not self._songs_visible():
            return True

        if self.hidden_songs_dir.exists():
            self.log(f"Can't hide your Songs folder: {self.hidden_songs_dir} already exists. Move its songs back into "
                     f"Songs (or delete it if it's empty) and reconnect.")
            return False

        try:
            self.songs_dir.rename(self.hidden_songs_dir)
            return True
        except OSError as e:
            self._notice(f"Couldn't hide your Songs folder yet ({e}): is a file in it open? Retrying...")
            return False

    def _unhide_songs(self) -> bool:
        if not self.hidden_songs_dir.is_dir():
            return True

        try:
            if self.songs_dir.exists():
                if any(self.songs_dir.iterdir()):
                    self._notice(f"Both {self.songs_dir} and {self.hidden_songs_dir} have songs: move them together "
                                 f"into Songs yourself, then type /restore_folders.")
                    return False

                self.songs_dir.rmdir()  # an empty one Clone Hero made while Songs was hidden

            self.hidden_songs_dir.rename(self.songs_dir)
            return True
        except OSError as e:
            self._notice(f"Couldn't put your Songs folder back yet ({e}): is a file in it open? Retrying...")
            return False

    @property
    def marker_path(self) -> Path:
        return self.game_dir / MARKER_NAME

    def read_marker(self) -> dict | None:
        try:
            data = json.loads(self.marker_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def write_marker(self, data: dict) -> None:
        self.marker_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def saved_dirs(self) -> list[Path]:
        marker = self.read_marker()
        return [Path(p) for p in marker.get("saved_dirs", [])] if marker else []

    def want(self, mode: str) -> None:
        if mode != self.wanted:
            self.wanted = mode
            self.waiting_notice = ""
            self.watcher_started = False

    def _is_ap_only(self) -> bool:
        dirs = library.read_song_dirs(self.settings_ini)
        return len(dirs) == 1 and dirs[0].resolve() == self.ap_dir.resolve()

    def _notice(self, text: str) -> None:
        if text != self.waiting_notice:
            self.waiting_notice = text
            self.log(text)

    def step(self) -> None:
        """Moves towards the wanted state. Called every poll, and once on shutdown."""
        marker = self.read_marker()

        if self.wanted == AP:
            if marker and marker.get("restore"):
                marker["restore"] = False  # cancels a helper still waiting from a previous disconnect
                self.write_marker(marker)

            if (marker and self._is_ap_only() and not self._songs_visible()
                    and library.read_ini_value(self.settings_ini, "game", "cache_file") == AP_CACHE_FILE):
                return

            if self.running():
                self._notice("Close Clone Hero so the client can switch it to your Archipelago songs: "
                             "it happens by itself once Clone Hero is closed.")
                return

            if not marker:
                ap = self.ap_dir.resolve()
                current = [d for d in library.read_song_dirs(self.settings_ini) if d.resolve() != ap]
                cache = library.read_ini_value(self.settings_ini, "game", "cache_file") or DEFAULT_CACHE_FILE
                marker = {"saved_dirs": [str(d) for d in current], "restore": False,
                          "cache_file": DEFAULT_CACHE_FILE if cache == AP_CACHE_FILE else cache}
                self.write_marker(marker)

            if not self._hide_songs():
                return

            if self.hidden_songs_dir.is_dir() and not marker.get("hid_songs"):
                marker["hid_songs"] = True
                self.write_marker(marker)

            self.ap_dir.mkdir(parents=True, exist_ok=True)
            library.write_song_dirs(self.settings_ini, [self.ap_dir])
            library.write_ini_value(self.settings_ini, "game", "cache_file", AP_CACHE_FILE)
            self.on_change()
            self.waiting_notice = ""
            self.log(f"Clone Hero now shows only your Archipelago songs ({self.ap_dir}). Start it and play!")

        elif self.wanted == LIBRARY:
            if not marker:
                return

            if self.running():
                if not self.watcher_started:
                    marker["restore"] = True
                    self.write_marker(marker)
                    self.watcher_started = self._start_watcher()
                    self.log("Your song folders come back as soon as Clone Hero closes."
                             if self.watcher_started else
                             "Close Clone Hero and open this client again to get your song folders back.")
                return

            if not self._unhide_songs():
                return

            saved = [Path(p) for p in marker.get("saved_dirs", [])]
            library.write_song_dirs(self.settings_ini, saved)

            if marker.get("cache_file"):
                library.write_ini_value(self.settings_ini, "game", "cache_file", marker["cache_file"])

            self.marker_path.unlink(missing_ok=True)
            self.on_change()
            self.waiting_notice = ""
            self.log("Restored Clone Hero's song folders: "
                     f"{', '.join(map(str, saved)) or 'the default Songs folder'}.")

    def _start_watcher(self) -> bool:
        if sys.platform != "win32":
            return False

        script = self.game_dir / WATCHER_NAME

        try:
            script.write_text(WATCHER_SCRIPT, encoding="utf-8")
            # Its own hidden console (DETACHED_PROCESS would leave PowerShell without one, and it quits)
            flags = 0x00000200 | 0x08000000  # CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
            subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                              "-File", str(script), "-Settings", str(self.settings_ini), "-Marker",
                              str(self.marker_path)], creationflags=flags, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            return False
