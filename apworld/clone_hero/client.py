"""Clone Hero Archipelago client.

The client watches Clone Hero's scoredata.bin for results, and links the unlocked songs into an "Archipelago Songs"
folder (junctions: nothing is copied or moved). The mod (modbridge.py) shows the game only that folder while you
play a slot, switching in the game's memory (settings.ini and your Songs folder are never changed), and rescans
by itself; it also plays traps, gifts and DeathLink. AP mode lasts until /disconnect or the client closes: a
dropped connection keeps it.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any

from CommonClient import (
    ClientCommandProcessor,
    CommonContext,
    get_base_parser,
    gui_enabled,
    handle_url_arg,
    logger,
    server_loop,
)
from NetUtils import ClientStatus

from . import folders, ids, library, modbridge, playreport, progress
from .scores import ScoreFormatError, SongScores, read_scoredata

POLL_SECONDS = 2.0
AP_FOLDER_NAME = "Archipelago Songs"
CONFIG_NAME = "archipelago_client.json"
BAD_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
ITEM_SLOT = {ids.BASE_ID + s: s for s in range(1, ids.MAX_SONGS + 1)}
SETLIST_PIECE_ID = ids.ITEM_TABLE[ids.SETLIST_PIECE]
CLEAR_TOKEN_ID = ids.ITEM_TABLE[ids.CLEAR_TOKEN]
TRAP_EFFECTS = {ids.ITEM_TABLE[name]: effect for name, effect in ids.TRAPS.items()}
GIFT_EFFECTS = {ids.ITEM_TABLE[name]: effect for name, effect in ids.GIFTS.items() if effect}


class CloneHeroCommandProcessor(ClientCommandProcessor):
    ctx: "CloneHeroContext"

    def _cmd_songs(self) -> bool:
        """List this seed's songs: which are unlocked, found in your library, and their checks."""
        self.ctx.list_songs()
        return True

    def _cmd_missing(self) -> bool:
        """List this seed's songs that aren't in your library."""
        self.ctx.list_songs(missing_only=True)
        return True

    def _cmd_goal(self) -> bool:
        """Show goal progress."""
        for line in self.ctx.goal_report():
            logger.info(line)
        return True

    def _cmd_folders(self) -> bool:
        """Show the folders the client uses."""
        ctx = self.ctx
        logger.info(f"Clone Hero folder: {ctx.game_dir}")
        logger.info(f"Score data folder: {ctx.data_dir}")
        logger.info(f"Your song library: {', '.join(map(str, ctx.library_roots())) or '(none found)'}")
        logger.info(f"Unlocked songs go to: {ctx.ap_dir}")
        status = ctx.mod.status()
        if status is None:
            logger.info("Clone Hero shows: (the game or its mod isn't running)")
        else:
            logger.info(f"Clone Hero shows: {'only your unlocked songs' if status.get('ap_mode') else 'your whole library'}")
        return True

    def _cmd_library(self, *path: str) -> bool:
        """Set your song library folder(s), separated by ';'. Without a path, shows the current one."""
        if path:
            roots = [Path(p.strip().strip('"')) for p in " ".join(path).split(";") if p.strip()]
            missing = [str(p) for p in roots if not p.is_dir()]

            if missing:
                logger.error(f"Not a folder: {', '.join(missing)}")
                return False

            self.ctx.config["library"] = [str(p) for p in roots]
            self.ctx.save_config()
            self.ctx.rescan()

        logger.info(f"Song library: {', '.join(map(str, self.ctx.library_roots()))}")
        return True

    def _cmd_mod(self) -> bool:
        """Show whether the Clone Hero mod is running."""
        status = self.ctx.mod.status()

        if status:
            logger.info(f"Clone Hero mod {status.get('version')} is running: songs rescan by themselves, and "
                        f"notifications show in the game.")
        else:
            logger.info("The Clone Hero mod isn't running. Install it with \"Clone Hero AP Setup.bat\" (or rescan songs in Clone Hero yourself "
                        "after unlocks).")
        return True

    def _cmd_clear(self, *song: str) -> bool:
        """Spend a Clear Token: /clear <song number or part of its name> sends that unlocked song's Clear check.
        Without a song, shows your tokens and the songs you can use one on."""
        return self.ctx.use_clear_token(" ".join(song).strip())

    def _cmd_rescan(self) -> bool:
        """Scan your song library again (after adding songs), and have Clone Hero rescan its song list."""
        self.ctx.rescan()
        self.ctx.game_rescan_due = True
        if not self.ctx.mod.present:
            logger.info("Clone Hero rescans once it's running with the mod.")
        return True


class CloneHeroContext(CommonContext):
    game = ids.GAME
    items_handling = 0b111
    want_slot_data = True
    command_processor = CloneHeroCommandProcessor

    def __init__(self, server_address: str | None, password: str | None, game_dir: str | None,
                 data_dir: str | None) -> None:
        super().__init__(server_address, password)
        self.game_dir = Path(game_dir) if game_dir else library.default_game_dir()
        self.data_dir = Path(data_dir) if data_dir else library.default_data_dir()
        self.ap_dir = self.game_dir / AP_FOLDER_NAME
        self.config: dict[str, Any] = self._load_config()
        self.mod = modbridge.ModBridge()
        self.mod_seen = False
        # AP mode: the mod shows the game only the Archipelago Songs folder. On from connecting to a slot until
        # /disconnect or closing the client (a dropped connection keeps it); the folder is only sent once its links
        # are right (ap_ready), so the game never scans a half-made folder.
        self.ap_mode = False
        self.ap_ready = False
        self.warned_no_mod = False
        # Clone Hero should rescan once the Archipelago Songs folder is right: after connecting, when the mod (the
        # game) starts, whichever comes second, and whenever songs are added or removed. Sent from poll().
        self.game_rescan_due = False
        self.folders = folders.LegacyFolders(self.game_dir, self.ap_dir, self.data_dir, logger.info,
                                             on_change=self._on_folders_changed)

        self.slot_data: dict[str, Any] = {}
        self.rules = progress.Rules()
        self.songs: list[str] = []  # slot N is songs[N - 1]
        self.goal_song = ""
        self.library: dict[str, library.LibrarySong] = {}

        self.scores: dict[str, SongScores] = {}
        self.scores_stamp: tuple[float, int] | None = None
        self.score_error = ""
        self.baseline: progress.Baseline | None = None
        self.baseline_loaded = False
        # Scores of each song when it unlocked ("goal" for the goal song): earlier plays don't count
        self.unlock_snaps: dict[str, progress.Baseline] = {}
        self.snaps_loaded = False

        self.unlocked: set[int] = set()
        self.pieces = 0
        self.items_notified: int | None = None
        self.links_dirty = True
        self.goal_sent = False

        # Traps, gifts and DeathLink
        self.pending_effects: list[dict] = []  # waiting for the mod (Clone Hero closed)
        self.tokens_used = 0
        self.tokens_loaded = False
        self.fails = 0  # song fails since the last death sent (DeathLink amnesty)
        # Songs survived with No Fail off ("1".."N", "goal"): cleared whatever the accuracy (needs the mod)
        self.survived: set[str] = set()
        # Song-end events from the mod waiting for the game's own report to confirm them: [(deadline, event)]
        self.unconfirmed: list[tuple[float, dict]] = []

    # ---- Paths and config ----

    @property
    def settings_ini(self) -> Path:
        return self.game_dir / "settings.ini"

    @property
    def scoredata_path(self) -> Path:
        return self.data_dir / "scoredata.bin"

    @property
    def config_path(self) -> Path:
        return self.game_dir / CONFIG_NAME

    def _load_config(self) -> dict[str, Any]:
        try:
            return json.loads(self.config_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}

    def save_config(self) -> None:
        try:
            self.config_path.write_text(json.dumps(self.config, indent=2), encoding="utf-8")
        except OSError as e:
            logger.warning(f"Couldn't save {self.config_path}: {e}")

    def library_roots(self) -> list[Path]:
        """Where your songs are: the folders set with /library, else Clone Hero's song folders (minus ours, or the
        ones saved while switched), plus the default Songs folder Clone Hero always scans (wherever it is now)."""
        if self.config.get("library"):
            dirs = [Path(p) for p in self.config["library"]]
        else:
            ap = self.ap_dir.resolve()
            dirs = [d for d in library.read_song_dirs(self.settings_ini) if d.resolve() != ap]
            dirs = dirs or self.folders.saved_dirs()

        songs = self.folders.default_songs_dir()  # (hidden by an older client until that's undone)
        visible = self.folders.songs_dir.resolve()
        dirs = [songs if d.resolve() == visible else d for d in dirs]

        if all(d.resolve() != songs.resolve() for d in dirs):
            dirs.append(songs)

        return dirs

    def _on_folders_changed(self) -> None:
        if self.slot_data:
            self.rescan()

    @property
    def baseline_key(self) -> str:
        return f"clone_hero_baseline_{self.team}_{self.slot}"

    @property
    def unlocks_key(self) -> str:
        return f"clone_hero_unlocks_{self.team}_{self.slot}"

    @property
    def survived_key(self) -> str:
        return f"clone_hero_survived_{self.team}_{self.slot}"

    @property
    def tokens_key(self) -> str:
        return f"clone_hero_tokens_used_{self.team}_{self.slot}"

    # ---- Connection ----

    async def server_auth(self, password_requested: bool = False) -> None:
        if password_requested and not self.password:
            await super().server_auth(password_requested)

        await self.get_username()
        await self.send_connect()

    def on_package(self, cmd: str, args: dict) -> None:
        if cmd == "Connected":
            self.slot_data = args.get("slot_data", {}) or {}
            self.rules = progress.Rules.from_slot_data(self.slot_data)
            self.songs = list(self.slot_data.get("songs", []))
            self.goal_song = str(self.slot_data.get("goal_song", ""))
            self.goal_sent = False
            self.baseline = None
            self.baseline_loaded = False
            self.unlock_snaps = {}
            self.snaps_loaded = False
            self.links_dirty = True
            self.items_notified = None  # the first ReceivedItems after connecting is everything so far: no popups
            self.game_rescan_due = True  # the game's song cache may be from another session
            self.rescan()
            if not self.ap_mode:
                self.ap_mode = True
                self.ap_ready = False
                self.warned_no_mod = False

            if not self.rules.instrument_known:
                logger.warning(f"The client doesn't know how Clone Hero records {self.rules.instrument} yet: "
                               f"scores on any instrument will count.")

            self.tokens_loaded = False
            self.survived = set()
            self.fails = 0
            self.mod.clear_events()  # fails from before connecting don't count
            asyncio.create_task(self.update_death_link(bool(self.slot_data.get("death_link"))))
            asyncio.create_task(self.send_msgs([{"cmd": "Get",
                                                 "keys": [self.baseline_key, self.unlocks_key, self.tokens_key,
                                                          self.survived_key]}]))
            self.refresh_tracker(rebuild=True)
        elif cmd == "ReceivedItems":
            self._on_items()
        elif cmd == "Retrieved":
            keys = args.get("keys", {})

            if self.baseline_key in keys:
                self._on_baseline(keys[self.baseline_key])

            if self.unlocks_key in keys:
                value = keys[self.unlocks_key]
                self.unlock_snaps = value if isinstance(value, dict) else {}
                self.snaps_loaded = True

            if self.survived_key in keys:
                value = keys[self.survived_key]
                self.survived |= {str(k) for k in value} if isinstance(value, dict) else set()

            if self.tokens_key in keys:
                value = keys[self.tokens_key]
                self.tokens_used = value if isinstance(value, int) else 0
                self.tokens_loaded = True

    def _on_baseline(self, value: Any) -> None:
        if isinstance(value, dict):
            self.baseline = value
            self.baseline_loaded = True
            return

        # First connection to this seed: remember the scores as they are now
        self._read_scores(force=True)

        if self.score_error and not self.scores:
            logger.warning(f"No scores read yet ({self.score_error}): every score from now on counts.")

        self.baseline = progress.make_baseline(self.scores)
        self.baseline_loaded = True
        asyncio.create_task(self.send_msgs([{
            # "default" only writes if nothing is saved yet, so a second client can't overwrite the first baseline
            "cmd": "Set", "key": self.baseline_key, "default": self.baseline, "want_reply": False,
            "operations": [{"operation": "default", "value": None}],
        }]))

        if self.rules.ignore_existing:
            logger.info("Saved your current scores: songs you've played before need a new best to send checks.")

    def _on_items(self) -> None:
        self._notify_received()
        unlocked = {ITEM_SLOT[i.item] for i in self.items_received if i.item in ITEM_SLOT}
        pieces = sum(1 for i in self.items_received if i.item == SETLIST_PIECE_ID)

        for slot in sorted(unlocked - self.unlocked):
            if self.unlocked or len(unlocked) <= 10:  # don't flood the log on reconnect
                logger.info(f"Unlocked Song {slot}: {self.song_title(slot)}")

        if self.goal_song and pieces != self.pieces and self.rules.pieces_required:
            if pieces >= self.rules.pieces_required > self.pieces:
                logger.info(f"Setlist complete! The goal song is unlocked: {self.goal_song}")
                self.mod.notify(f"Setlist complete! Goal song unlocked: {self.goal_song}", "#ff9be0")
            elif pieces < self.rules.pieces_required:
                logger.info(f"Setlist Pieces: {pieces}/{self.rules.pieces_required}")

                if pieces > self.pieces and self.unlocked:
                    self.mod.notify(f"Setlist Pieces: {pieces}/{self.rules.pieces_required}", "#ff9be0")

        if unlocked != self.unlocked or pieces != self.pieces:
            self.links_dirty = True

        self.unlocked = unlocked
        self.pieces = pieces

    # ---- Songs ----

    def song_title(self, slot: int) -> str:
        return self.songs[slot - 1] if 0 < slot <= len(self.songs) else f"Song {slot}"

    def find_song(self, title: str) -> library.LibrarySong | None:
        return self.library.get(library.song_key(title)) if title else None

    def rescan(self) -> None:
        roots = self.library_roots()
        self.library = library.scan_library(roots, skip=self.ap_dir)
        self.links_dirty = True
        logger.info(f"Found {len(self.library)} songs in {', '.join(map(str, roots))}.")

        if self.songs:
            missing = [t for t in self.songs + ([self.goal_song] if self.goal_song else []) if not self.find_song(t)]

            if missing:
                logger.warning(f"{len(missing)} of this seed's songs aren't in your library (see /missing). "
                               f"Set the right folder with /library.")

    def goal_unlocked(self) -> bool:
        return bool(self.goal_song) and self.pieces >= self.rules.pieces_required

    def sync_links(self) -> None:
        """Makes the Archipelago Songs folder hold exactly the unlocked songs."""
        self.links_dirty = False
        wanted: dict[str, library.LibrarySong] = {}
        shown = range(1, len(self.songs) + 1) if self.rules.songs_visible else self.unlocked

        for slot in shown:
            song = self.find_song(self.song_title(slot))

            if song:
                wanted[self._link_name(f"{slot:03d}", song)] = song

        if self.goal_song and (self.goal_unlocked() or self.rules.songs_visible):
            song = self.find_song(self.goal_song)

            if song:
                wanted[self._link_name("Goal", song)] = song

        try:
            self.ap_dir.mkdir(parents=True, exist_ok=True)
            existing = {p.name: p for p in self.ap_dir.iterdir()}
        except OSError as e:
            logger.error(f"Can't use {self.ap_dir}: {e}")
            return

        added = removed = 0

        for name, path in existing.items():
            if name not in wanted:
                try:
                    library.unlink_song(path)
                    removed += 1
                except OSError as e:
                    logger.warning(f"Couldn't remove {path}: {e}")

        for name, song in wanted.items():
            if name in existing and not library.links_to(existing[name], song.path):
                try:  # stale: the song moved (Songs was hidden or restored since)
                    library.unlink_song(existing[name])
                    del existing[name]
                except OSError as e:
                    logger.warning(f"Couldn't replace {existing[name]}: {e}")

            if name not in existing:
                try:
                    library.link_song(song, self.ap_dir / name)
                    added += 1
                except OSError as e:
                    logger.error(f"Couldn't add {song.title} to {self.ap_dir}: {e}")

        if added or removed:
            self.game_rescan_due = True
            change = ", ".join(t for t in (f"added {added}" if added else "", f"removed {removed}" if removed else "") if t)
            if self.mod.present:
                logger.info(f"{AP_FOLDER_NAME}: {change} song(s).")
            else:
                logger.info(f"{AP_FOLDER_NAME}: {change} song(s). Rescan songs in Clone Hero to see them.")

    def linked_count(self) -> int:
        """Songs in the Archipelago Songs folder (what Clone Hero shows while switched)."""
        try:
            return sum(1 for _ in self.ap_dir.iterdir())
        except OSError:
            return 0

    @staticmethod
    def _link_name(prefix: str, song: library.LibrarySong) -> str:
        name = BAD_FILENAME_CHARS.sub("_", f"{prefix} {song.title}").rstrip(". ")[:120]
        return name + (song.path.suffix if song.is_sng else "")

    # ---- Clone Hero's song folders ----

    async def disconnect(self, allow_autoreconnect: bool = False) -> None:
        if not allow_autoreconnect and self.ap_mode:  # /disconnect, not a dropped connection
            self.leave_ap_mode()

        await super().disconnect(allow_autoreconnect)

    def leave_ap_mode(self) -> None:
        self.ap_mode = False
        self.ap_ready = False
        self.mod.write_client_status(False)  # right away: the mod switches back without waiting for a poll

        if self.mod.present:
            logger.info("Clone Hero goes back to your whole song library.")

    async def shutdown(self) -> None:
        self.ap_mode = False
        self.mod.write_client_status(False)
        await super().shutdown()

    # ---- Scores, checks and goal ----

    def _read_scores(self, force: bool = False) -> bool:
        """Re-reads scoredata.bin if it changed. True if new scores were read."""
        try:
            stat = self.scoredata_path.stat()
        except OSError:
            self.score_error = f"{self.scoredata_path} not found: finish a song in Clone Hero first"
            return False

        stamp = (stat.st_mtime, stat.st_size)

        if stamp == self.scores_stamp and not force:
            return False

        try:
            self.scores = read_scoredata(self.scoredata_path)
        except ScoreFormatError as e:
            # Clone Hero may be writing it: try again next time, and only complain if it stays broken
            if self.score_error != str(e):
                self.score_error = str(e)
                logger.debug(f"Couldn't read scoredata.bin: {e}")
            return False
        except OSError:
            return False

        self.scores_stamp = stamp
        self.score_error = ""
        return True

    def result_for(self, title: str, snap_key: str) -> progress.SongResult:
        song = self.find_song(title)
        result = progress.SongResult()

        if song:
            result = progress.song_result(song.checksums, self.scores, self.baseline, self.rules,
                                          self.unlock_snaps.get(snap_key))

        if snap_key in self.survived:  # finished with No Fail off: a clear, whatever the accuracy
            result.cleared = True

        return result

    async def take_unlock_snapshots(self) -> None:
        """Records the scores of newly unlocked songs, so only plays from now on count for them."""
        new: dict[str, progress.Baseline] = {}
        wanted = [(str(slot), self.song_title(slot)) for slot in self.unlocked]

        if self.goal_unlocked():
            wanted.append(("goal", self.goal_song))

        for key, title in wanted:
            song = self.find_song(title)

            if key not in self.unlock_snaps and song:
                new[key] = progress.snapshot(song.checksums, self.scores)

        if new:
            self.unlock_snaps.update(new)
            await self.send_msgs([{"cmd": "Set", "key": self.unlocks_key, "default": {}, "want_reply": False,
                                   "operations": [{"operation": "update", "value": new}]}])

    def completed_locations(self) -> set[int]:
        done: set[int] = set()

        for slot in self.unlocked:
            result = self.result_for(self.song_title(slot), str(slot))

            for check in progress.completed_checks(result, self.rules):
                done.add(ids.LOCATION_TABLE[ids.song_location(slot, check)])

        return done

    def _goal_status(self) -> tuple[bool, list[str]]:
        rules = self.rules

        if rules.goal == progress.GOAL_SETLIST:
            pieces_ok = self.pieces >= rules.pieces_required
            cleared = pieces_ok and progress.meets_goal(self.result_for(self.goal_song, "goal"), rules)
            return pieces_ok and cleared, [
                f"Setlist Pieces: {self.pieces}/{rules.pieces_required}",
                f"Goal song: {self.goal_song if pieces_ok else '(locked)'}: {'cleared' if cleared else 'not cleared'}",
            ]

        met = sum(1 for slot in self.unlocked
                  if progress.meets_goal(self.result_for(self.song_title(slot), str(slot)), rules))
        what = {progress.GOAL_CLEARS: "Songs cleared", progress.GOAL_STARS: f"Songs with {rules.goal_stars}+ stars",
                progress.GOAL_FULL_COMBOS: "Songs full combo'd"}.get(rules.goal, "Songs")
        return met >= rules.goal_count, [f"{what}: {met}/{rules.goal_count}"]

    def goal_report(self) -> list[str]:
        if not self.slot_data:
            return ["Not connected."]

        done, lines = self._goal_status()
        return lines + (["Goal complete!"] if done else [])

    def list_songs(self, missing_only: bool = False) -> None:
        if not self.songs:
            logger.info("Not connected.")
            return

        total = len(self.rules.checks)

        for slot, title in enumerate(self.songs, 1):
            found = self.find_song(title) is not None

            if missing_only and found:
                continue

            done = sum(1 for c in self.rules.checks
                       if ids.LOCATION_TABLE[ids.song_location(slot, c)] in self.checked_locations)
            state = "unlocked" if slot in self.unlocked else "locked"
            logger.info(f"Song {slot}: {title} [{state}, {done}/{total} checks]{'' if found else ' NOT IN LIBRARY'}")

        if self.goal_song and (not missing_only or not self.find_song(self.goal_song)):
            state = "unlocked" if self.goal_unlocked() else "locked"
            logger.info(f"Goal song: {self.goal_song} [{state}]{'' if self.find_song(self.goal_song) else ' NOT IN LIBRARY'}")

    def on_print_json(self, args: dict) -> None:
        super().on_print_json(args)

        try:
            self._notify_item(args)
        except Exception as e:  # a notification must never break the client
            logger.debug(f"Couldn't make a notification: {e}")

    def _notify_received(self) -> None:
        """In-game popups for items this slot received since the last time, with real names for songs."""
        if self.items_notified is None:
            self.items_notified = len(self.items_received)
            return

        for item in self.items_received[self.items_notified:]:
            try:
                name = self.item_names.lookup_in_slot(item.item, self.slot)

                if item.item in ITEM_SLOT:
                    name = f"{name}: {self.song_title(ITEM_SLOT[item.item])}"

                sender = self.player_names.get(item.player, str(item.player))
                trap = item.item in TRAP_EFFECTS
                color = "#ff7a6b" if trap else "#ffd24d"

                if item.player == self.slot:
                    self.mod.notify(f"Found {name}", color)
                else:
                    self.mod.notify(f"Received {name} from {sender}", color)

                if trap:
                    self.queue_effect("trap", TRAP_EFFECTS[item.item], sender)
                elif item.item in GIFT_EFFECTS:
                    self.queue_effect("gift", GIFT_EFFECTS[item.item], sender)
                elif item.item == CLEAR_TOKEN_ID:
                    logger.info(f"Got a Clear Token: /clear <song> sends an unlocked song's Clear check "
                                f"({self.tokens_left()} left).")
            except Exception as e:  # a notification must never break the client
                logger.debug(f"Couldn't make a notification: {e}")

        self.items_notified = len(self.items_received)

    def _notify_item(self, args: dict) -> None:
        """In-game popups for items this slot sent to other players (received items come from _notify_received)."""
        if args.get("type") != "ItemSend" or not self.slot:
            return

        item = args["item"]
        item_id, sender = (item["item"], item["player"]) if isinstance(item, dict) else (item.item, item.player)
        receiver, sender = int(args["receiving"]), int(sender)

        if sender != self.slot or receiver == self.slot:
            return

        name = self.item_names.lookup_in_slot(item_id, receiver)
        self.mod.notify(f"Sent {name} to {self.player_names.get(receiver, receiver)}", "#9ecbff")

    # ---- Traps, gifts, Clear Tokens and DeathLink ----

    def queue_effect(self, kind: str, name: str, source: str) -> None:
        self.pending_effects.append({"kind": kind, "name": name, "source": source,
                                     "seconds": float(self.slot_data.get("trap_duration", 20))})

        if not self.mod.present and len(self.pending_effects) == 1:
            logger.info("Traps and gifts wait for the Clone Hero mod: they play once Clone Hero is running.")

    def send_effects(self) -> None:
        while self.pending_effects and self.mod.present:
            e = self.pending_effects[0]

            if not self.mod.effect(e["kind"], e["name"], e["seconds"], e["source"]):
                break

            self.pending_effects.pop(0)

    def tokens_left(self) -> int:
        received = sum(1 for i in self.items_received if i.item == CLEAR_TOKEN_ID)
        return max(0, received - self.tokens_used)

    def use_clear_token(self, query: str) -> bool:
        if not self.slot_data:
            logger.info("Not connected.")
            return False

        if not self.tokens_loaded:
            logger.info("Still loading your tokens, try again in a moment.")
            return False

        open_slots = [slot for slot in sorted(self.unlocked)
                      if ids.LOCATION_TABLE[ids.song_location(slot, ids.CHECK_CLEAR)] not in self.checked_locations]
        left = self.tokens_left()

        if not query:
            logger.info(f"Clear Tokens: {left}.")

            for slot in open_slots:
                logger.info(f"  {slot}: {self.song_title(slot)}")

            if not open_slots:
                logger.info("Every unlocked song is already cleared.")
            return True

        if left < 1:
            logger.info("You have no Clear Tokens.")
            return False

        if query.isdigit():
            matches = [slot for slot in open_slots if slot == int(query)]
        else:
            matches = [slot for slot in open_slots if query.casefold() in self.song_title(slot).casefold()]

        if len(matches) != 1:
            logger.info(f"{'No' if not matches else 'More than one'} unlocked, uncleared song matches {query!r}: "
                        f"use its number (/clear shows them).")
            return False

        slot = matches[0]
        self.tokens_used += 1
        asyncio.create_task(self.send_msgs([{"cmd": "Set", "key": self.tokens_key, "default": 0, "want_reply": False,
                                             "operations": [{"operation": "add", "value": 1}]}]))
        asyncio.create_task(self.check_locations({ids.LOCATION_TABLE[ids.song_location(slot, ids.CHECK_CLEAR)]}))
        logger.info(f"Used a Clear Token on {self.song_title(slot)} ({left - 1} left).")
        return True

    def on_deathlink(self, data: dict) -> None:
        super().on_deathlink(data)
        source = str(data.get("source", "someone"))
        cause = str(data.get("cause") or "")  # (CommonContext already logs the death)

        if self.mod.death(source, cause):
            self.mod.notify(f"DeathLink from {source}!", "#ff7a6b")
        else:
            logger.info("(The Clone Hero mod isn't running, so nothing restarts.)")

    def slot_key_for(self, title: str) -> str | None:
        """The unlocked slot ("3", or "goal") playing this song, if any."""
        key = library.song_key(title)

        if self.goal_song and library.song_key(self.goal_song) == key and self.goal_unlocked():
            return "goal"

        for slot in self.unlocked:
            if library.song_key(self.song_title(slot)) == key:
                return str(slot)

        return None

    async def handle_mod_events(self) -> None:
        """Song ends reported by the mod, acted on once the game's own report agrees (see playreport)."""
        now = time.time()

        for event in self.mod.events():
            kind = event.get("type")
            shown_ap = event.get("ap_mode", True)  # (mods before 1.0.1 don't say)
            if kind == "song_end":
                if shown_ap:
                    self.unconfirmed.append((now + playreport.REPORT_WAIT, event))
                else:
                    logger.info(f"Played {event.get('title') or 'a song'} while Clone Hero showed your whole "
                                f"library: it doesn't count.")
            elif kind == "rescan_started":
                logger.info("Clone Hero is rescanning its songs..." if shown_ap
                            else "Clone Hero is rescanning your whole song library...")
            elif kind == "rescan_done":
                logger.info(f"Clone Hero's song list is updated: it shows your {self.linked_count()} unlocked song(s)."
                            if shown_ap else "Clone Hero shows your whole song library again.")

        waiting = []

        for deadline, event in self.unconfirmed:
            found = playreport.read_report(self.game_dir / playreport.REPORT_FILE)
            report, written = found if found else (None, 0.0)
            play, why = playreport.check(event, report, written)

            if play:
                await self.song_ended(play)
            elif now < deadline:
                waiting.append((deadline, event))  # the game may not have written its report yet
            else:
                title = event.get("title") or "the song"
                logger.warning(f"Couldn't confirm how {title} went ({why}): it doesn't count either way, "
                               f"no DeathLink sent.")
                self.mod.notify("Couldn't confirm the result: no DeathLink", "#ffb36b")

        self.unconfirmed = waiting

    async def song_ended(self, play: playreport.Play) -> None:
        """A play the mod and the game agree on."""
        minimum = self.rules.clear_min_accuracy
        counts = f"{play.notes_hit}/{play.total_notes} notes, {play.accuracy}%"

        if play.bot:
            logger.info(f"{play.title} was played by the bot ({counts}): it doesn't count.")
            return

        if play.failed:
            await self.song_failed(play.title or "a song")
            return

        key = self.slot_key_for(play.title)
        counts_here = key is not None and self.rules.qualifies_play(play.instrument, play.difficulty, play.speed)

        if not counts_here:
            logger.info(f"Finished {play.title} ({counts}): not one of your unlocked songs with your settings.")
        elif play.no_fail and play.accuracy < minimum:
            logger.info(f"Finished {play.title} with No Fail on ({counts}, under {minimum}%): that's a fail.")
            self.mod.notify(f"{play.accuracy}% with No Fail: under {minimum}%, that's a fail", "#ffb36b")
            await self.song_failed(play.title)
        elif play.no_fail:
            logger.info(f"Finished {play.title} with No Fail on ({counts}).")
        elif key not in self.survived:
            self.survived.add(key)
            await self.send_msgs([{"cmd": "Set", "key": self.survived_key, "default": {}, "want_reply": False,
                                   "operations": [{"operation": "update", "value": {key: True}}]}])
            logger.info(f"Survived {play.title} without No Fail ({counts}): cleared.")

    async def song_failed(self, song: str) -> None:
        """DeathLink for a failed song (after the forgiven fails)."""
        if "DeathLink" not in self.tags:
            return

        amnesty = int(self.slot_data.get("death_link_amnesty", 0))
        self.fails += 1

        if self.fails > amnesty:
            self.fails = 0
            name = self.player_names.get(self.slot, "Someone")
            await self.send_death(f"{name} failed {song} in Clone Hero.")
            logger.info(f"You failed {song}: DeathLink sent.")
            self.mod.notify("DeathLink sent!", "#ff7a6b")
        else:
            left = amnesty - self.fails + 1
            logger.info(f"You failed {song}: {left} more fail(s) before a DeathLink.")
            self.mod.notify(f"Failed! {left} more before a DeathLink", "#ffb36b")

    def _status_detail(self) -> str:
        if not self.songs:
            return ""

        detail = f"{len(self.unlocked)}/{len(self.songs)} songs"

        if self.goal_song and self.rules.pieces_required:
            detail += f" · Setlist {min(self.pieces, self.rules.pieces_required)}/{self.rules.pieces_required}"

        return detail

    async def poll(self) -> None:
        self.folders.step()
        self.refresh_tracker()
        songs_dir = str(self.ap_dir) if self.ap_mode and self.ap_ready else ""

        if self.slot and self.slot_data:
            self.mod.write_client_status(True, self.player_names.get(self.slot, ""), self._status_detail(), songs_dir)
        else:
            self.mod.write_client_status(False, songs_dir=songs_dir)

        if self.ap_mode and not self.mod.present and not self.warned_no_mod:
            self.warned_no_mod = True
            logger.info("Start Clone Hero (with the mod installed by \"Clone Hero AP Setup.bat\"): it then shows only "
                        "your unlocked songs. Without the mod it shows your whole library.")

        if self.mod.present != self.mod_seen:
            self.mod_seen = not self.mod_seen
            logger.info("Clone Hero mod connected: songs will rescan by themselves." if self.mod_seen
                        else "Clone Hero mod disconnected (Clone Hero closed?).")

            if self.mod_seen:
                self.game_rescan_due = True  # the game loaded its song cache, which may be from another session
                if self.slot:
                    self.mod.notify("Connected to Archipelago", "#7fd17f")

        if not self.slot or not self.slot_data:
            return

        self.send_effects()
        await self.handle_mod_events()

        if self.links_dirty:
            self.sync_links()

        if self.ap_mode and not self.ap_ready and not self.links_dirty:
            self.ap_ready = True  # the folder is right: the mod switches to it (and rescans) on its own
            self.game_rescan_due = False

        # One rescan once the folder is right; the mod holds it until the game's own startup load is done
        # (the mod reports when the rescan starts and when it's done: see handle_mod_events)
        if self.game_rescan_due and not self.links_dirty and self.mod.present:
            self.game_rescan_due = False
            self.mod.rescan()

        if not (self.baseline_loaded and self.snaps_loaded):
            return

        self._read_scores()
        await self.take_unlock_snapshots()
        new = self.completed_locations() - self.checked_locations

        if new:
            await self.check_locations(new)

        if not self.goal_sent and self._goal_status()[0]:
            self.goal_sent = True
            await self.send_msgs([{"cmd": "StatusUpdate", "status": ClientStatus.CLIENT_GOAL}])
            logger.info("Goal complete!")
            self.mod.notify("Goal complete!", "#ff9be0")

    def make_gui(self):
        from . import gui
        return gui.make_gui(super().make_gui())

    def refresh_tracker(self, rebuild: bool = False) -> None:
        ui = self.ui
        if ui is None or not hasattr(ui, "tracker"):
            return
        try:
            ui.build_tracker() if rebuild else ui.update_tracker()
        except Exception as e:  # the panel must never break the client
            logger.debug(f"Tracker panel: {e}", exc_info=True)


async def game_loop(ctx: CloneHeroContext) -> None:
    while not ctx.exit_event.is_set():
        try:
            await ctx.poll()
        except Exception as e:  # keep going after a bad read
            logger.exception(f"Error reading Clone Hero's files: {e}")

        await asyncio.sleep(POLL_SECONDS)


def launch(*launch_args: str) -> None:
    import Utils

    Utils.init_logging("CloneHeroClient", exception_logger="Client")

    async def main(args) -> None:
        ctx = CloneHeroContext(args.connect, args.password, args.game_dir, args.data_dir)
        ctx.server_task = asyncio.create_task(server_loop(ctx), name="ServerLoop")

        if gui_enabled:
            ctx.run_gui()

        ctx.run_cli()
        task = asyncio.create_task(game_loop(ctx), name="GameLoop")
        await ctx.exit_event.wait()
        ctx.server_address = None
        await ctx.shutdown()
        task.cancel()

    parser = get_base_parser(description="Clone Hero Archipelago client.")
    parser.add_argument("--game-dir", default=None, help="Clone Hero's Documents folder (with settings.ini)")
    parser.add_argument("--data-dir", default=None, help="folder with scoredata.bin")
    parser.add_argument("url", default="", type=str, nargs="?", help="Archipelago connection url")
    args = handle_url_arg(parser.parse_args(launch_args), parser=parser)
    asyncio.run(main(args))
