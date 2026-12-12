"""The client's side of the mailbox shared with the Clone Hero mod (mod/CloneHeroAP, Bridge.cs).

Folder: %LOCALAPPDATA%/CloneHeroAP
- inbox/*.json: commands for the mod, one per file (written to a .tmp and renamed, so the mod never reads half a file)
- mod_status.json: written by the mod every 2 seconds while Clone Hero runs
- client_status.json: written by the client every poll, for the mod's on-screen badge, with the Archipelago Songs
  folder ("songs_dir") while a slot is being played: the mod shows the game only that folder (see Folders.cs)
- outbox/*.json: events from the mod (a song failed, ...), one per file, same .tmp-then-rename; the client deletes
  them after reading
"""
from __future__ import annotations

import itertools
import json
import os
import sys
import time
from pathlib import Path

STALE_SECONDS = 10
_counter = itertools.count()


def default_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "CloneHeroAP"

    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "CloneHeroAP"


class ModBridge:
    def __init__(self, folder: Path | None = None) -> None:
        self.dir = folder or default_dir()

    @property
    def inbox(self) -> Path:
        return self.dir / "inbox"

    def status(self) -> dict | None:
        """The mod's last status, or None if it isn't running (no status in the last few seconds)."""
        try:
            data = json.loads((self.dir / "mod_status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

        if not isinstance(data, dict) or time.time() - float(data.get("time", 0)) > STALE_SECONDS:
            return None

        return data

    @property
    def present(self) -> bool:
        return self.status() is not None

    def send(self, command: dict) -> bool:
        """Queues a command for the mod. Only while it's running: the mod drops old commands when it starts."""
        if not self.present:
            return False

        try:
            self.inbox.mkdir(parents=True, exist_ok=True)
            name = f"{time.time_ns():020d}_{next(_counter):06d}"
            tmp = self.inbox / f"{name}.tmp"
            tmp.write_text(json.dumps(command), encoding="utf-8")
            tmp.replace(self.inbox / f"{name}.json")
            return True
        except OSError:
            return False

    def write_client_status(self, connected: bool, slot: str = "", detail: str = "", songs_dir: str = "") -> None:
        """Tells the mod whether the client is connected (shown in the game's corner), and which folder the game
        should show ("" for the game's own). Works without the mod too."""
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / "client_status.json.tmp"
            tmp.write_text(json.dumps({"time": time.time(), "connected": connected, "slot": slot, "detail": detail,
                                       "songs_dir": songs_dir}), encoding="utf-8")
            tmp.replace(self.dir / "client_status.json")
        except OSError:
            pass

    @property
    def outbox(self) -> Path:
        return self.dir / "outbox"

    def events(self) -> list[dict]:
        """The mod's new events, oldest first (and removes them)."""
        try:
            files = sorted(self.outbox.glob("*.json"))
        except OSError:
            return []

        events = []

        for path in files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                path.unlink()
            except (OSError, ValueError):
                try:
                    path.unlink()
                except OSError:
                    pass
                continue

            if isinstance(data, dict):
                events.append(data)

        return events

    def clear_events(self) -> None:
        """Drops events left over from before (a fail while the client was closed doesn't count)."""
        self.events()

    def effect(self, kind: str, name: str, seconds: float = 0, source: str = "") -> bool:
        """A trap or gift for the mod to play: now during a song, else at the start of the next one."""
        return self.send({"type": kind, "name": name, "seconds": seconds, "source": source})

    def death(self, source: str, cause: str = "") -> bool:
        """DeathLink: restart the song being played."""
        return self.send({"type": "death", "source": source, "cause": cause})

    def rescan(self) -> bool:
        return self.send({"type": "rescan"})

    def notify(self, text: str, color: str | None = None) -> bool:
        command = {"type": "notify", "text": text}

        if color:
            command["color"] = color

        return self.send(command)
