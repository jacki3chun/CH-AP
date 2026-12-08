"""Clone Hero Archipelago client.

No game mod: the client watches Clone Hero's scoredata.bin for results, and shows unlocked songs to the game by
linking them into an "Archipelago Songs" folder (junctions: nothing is copied or moved). While connected, Clone
Hero is switched to that folder (see folders.py); rescan songs in Clone Hero after each unlock.
"""
from __future__ import annotations

import asyncio
import json
import re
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

from . import folders, ids, library, modbridge, progress
from .scores import ScoreFormatError, SongScores, read_scoredata

POLL_SECONDS = 2.0
AP_FOLDER_NAME = "Archipelago Songs"
CONFIG_NAME = "archipelago_client.json"
BAD_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
ITEM_SLOT = {ids.BASE_ID + s: s for s in range(1, ids.MAX_SONGS + 1)}
SETLIST_PIECE_ID = ids.ITEM_TABLE[ids.SETLIST_PIECE]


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
        logger.info(f"Clone Hero reads songs from: "
                    f"{', '.join(map(str, library.read_song_dirs(ctx.settings_ini))) or '(default Songs folder)'}")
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

    def _cmd_rescan(self) -> bool:
        """Scan your song library again (after adding songs)."""
        self.ctx.rescan()
        return True

    def _cmd_use_ap_folder(self) -> bool:
        """Switch Clone Hero to the Archipelago Songs folder now (done by itself when you connect)."""
        self.ctx.folders.want(folders.AP)
        self.ctx.folders.step()
        return True

    def _cmd_restore_folders(self) -> bool:
        """Put back your own song folders now (done by itself when you disconnect or close the client)."""
        self.ctx.folders.want(folders.LIBRARY)
        self.ctx.folders.step()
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
        self.folders = folders.FolderSwitcher(self.game_dir, self.ap_dir, logger.info, on_change=self._on_folders_changed)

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
            return json.loads(self.config_path.read_text(encoding="utf-8"))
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

        songs = self.folders.default_songs_dir()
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
            self.rescan()
            self.folders.want(folders.AP)

            if not self.rules.instrument_known:
                logger.warning(f"The client doesn't know how Clone Hero records {self.rules.instrument} yet: "
                               f"scores on any instrument will count.")

            asyncio.create_task(self.send_msgs([{"cmd": "Get", "keys": [self.baseline_key, self.unlocks_key]}]))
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

        added = 0

        for name, path in existing.items():
            if name not in wanted:
                try:
                    library.unlink_song(path)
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

        if added:
            if self.mod.rescan():
                logger.info(f"Added {added} song(s) to {AP_FOLDER_NAME}: Clone Hero is rescanning.")
            else:
                logger.info(f"Added {added} song(s) to {AP_FOLDER_NAME}: rescan songs in Clone Hero to see them.")

    @staticmethod
    def _link_name(prefix: str, song: library.LibrarySong) -> str:
        name = BAD_FILENAME_CHARS.sub("_", f"{prefix} {song.title}").rstrip(". ")[:120]
        return name + (song.path.suffix if song.is_sng else "")

    # ---- Clone Hero's song folders ----

    async def disconnect(self, allow_autoreconnect: bool = False) -> None:
        if not allow_autoreconnect:  # /disconnect, not a dropped connection
            self.folders.want(folders.LIBRARY)

        await super().disconnect(allow_autoreconnect)

    async def shutdown(self) -> None:
        self.mod.write_client_status(False)
        self.folders.want(folders.LIBRARY)

        try:
            self.folders.step()
        except OSError as e:
            logger.warning(f"Couldn't restore Clone Hero's song folders: {e}")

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

        if not song:
            return progress.SongResult()

        return progress.song_result(song.checksums, self.scores, self.baseline, self.rules,
                                    self.unlock_snaps.get(snap_key))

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

                if item.player == self.slot:
                    self.mod.notify(f"Found {name}", "#ffd24d")
                else:
                    self.mod.notify(f"Received {name} from {self.player_names.get(item.player, item.player)}",
                                    "#ffd24d")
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

    def _status_detail(self) -> str:
        if not self.songs:
            return ""

        detail = f"{len(self.unlocked)}/{len(self.songs)} songs"

        if self.goal_song and self.rules.pieces_required:
            detail += f" · Setlist {min(self.pieces, self.rules.pieces_required)}/{self.rules.pieces_required}"

        return detail

    async def poll(self) -> None:
        self.folders.step()

        if self.slot and self.slot_data:
            self.mod.write_client_status(True, self.player_names.get(self.slot, ""), self._status_detail())
        else:
            self.mod.write_client_status(False)

        if self.mod.present != self.mod_seen:
            self.mod_seen = not self.mod_seen
            logger.info("Clone Hero mod connected: songs will rescan by themselves." if self.mod_seen
                        else "Clone Hero mod disconnected (Clone Hero closed?).")

            if self.mod_seen and self.slot:
                self.mod.notify("Connected to Archipelago", "#7fd17f")
                self.mod.rescan()  # songs may have unlocked while Clone Hero was closed

        if not self.slot or not self.slot_data:
            return

        if self.links_dirty:
            self.sync_links()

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

    def run_gui(self) -> None:
        from kvui import GameManager

        class CloneHeroManager(GameManager):
            logging_pairs = [("Client", "Archipelago")]
            base_title = "Clone Hero Archipelago Client"

        self.ui = CloneHeroManager(self)
        self.ui_task = asyncio.create_task(self.ui.async_run(), name="UI")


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
