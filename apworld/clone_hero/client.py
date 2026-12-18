"""Clone Hero Archipelago client.

Results: with a mod from 1.0.2 (Clone Hero v1.1.0.6169) the client keeps the slot's own scores ("AP scores") on the
server, from each song end the mod reports and the game's report confirms; the mod shows only those in the song list
and keeps the game from saving its own score files meanwhile. With older mods it reads Clone Hero's scoredata.bin.

The client links the seed's songs into an "Archipelago Songs"
folder (junctions: nothing is copied or moved). The mod (modbridge.py) shows the game only that folder while you
play a slot, switching in the game's memory (settings.ini and your Songs folder are never changed), and rescans
by itself; it also plays traps, gifts and DeathLink. Mods from 1.0.2 hide the locked songs in the game's memory, so
every song of the seed is linked once and unlocking one needs no rescan; for older mods only the unlocked songs are
linked. AP mode lasts until /disconnect or the client closes: a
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
SONG_HINT_ID = ids.ITEM_TABLE[ids.SONG_HINT]
APPLAUSE_ID = ids.ITEM_TABLE[ids.FILLER]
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
        self.library_ready = False  # read in the background (see rescan): links and checks wait for it
        self.library_task: asyncio.Task | None = None
        self.library_again = False

        self.scores: dict[str, SongScores] = {}
        self.scores_stamp: tuple[float, int] | None = None
        self.score_error = ""
        self.baseline: progress.Baseline | None = None
        self.baseline_loaded = False
        # Scores of each song when it unlocked ("goal" for the goal song): earlier plays don't count
        self.unlock_snaps: dict[str, progress.Baseline] = {}
        self.snaps_loaded = False
        # AP scores (see progress.ApScores): with a mod that shows them, the only scores that count. Kept on the
        # server; plays made while it can't be reached are merged in when it can.
        self.ap_scores_on = bool(self.config.get("mod_scores", False))
        self.ap_store: progress.ApScores = {}
        self.ap_store_loaded = False
        self.ap_store_slot: tuple | None = None  # (seed, team, slot) the store belongs to
        self.mod_scores: dict[str, list] | None = None  # the AP scores last sent to the mod (link name -> rows)
        self.mod_visible: list[str] | None = None  # the song paths last sent to the mod to show
        self.warned_missing: list[str] = []
        # Set to run the next poll now instead of after POLL_SECONDS: a song unlocked on the results screen must reach
        # the game before the player goes back to the song list (an open list can't change)
        self.poll_now = asyncio.Event()

        self.unlocked: set[int] = set()
        self.pieces = 0
        self.items_notified: int | None = None
        self.links_dirty = True
        # Link every song of the seed (the mod hides the locked ones) or only the unlocked ones (mods before 1.0.2)
        self.link_all = bool(self.config.get("mod_hides", False))
        self.goal_sent = False

        # Traps, gifts and DeathLink
        self.pending_effects: list[dict] = []  # waiting for the mod (Clone Hero closed)
        self.tokens_used = 0
        self.tokens_loaded = False
        self.hints_used: list[int] = []  # Song Hints used: indexes into slot_data["hints"] (-1: nothing left to hint)
        self.hints_loaded = False
        self.fails = 0  # song fails since the last death sent (DeathLink amnesty)
        # Songs survived with No Fail off ("1".."N", "goal"): cleared whatever the accuracy (needs the mod)
        self.survived: set[str] = set()
        # Song-end events from the mod waiting for the game's own report to confirm them: [(deadline, event)]
        self.unconfirmed: list[tuple[float, dict]] = []
        # Song ends from while the server couldn't be reached (Clone Hero stays in AP mode then): looked at once
        # connected again, against the game's report, which only has the last play
        self.offline_ends: list[dict] = []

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
    def scores_key(self) -> str:
        return f"clone_hero_scores_{self.team}_{self.slot}"

    @property
    def survived_key(self) -> str:
        return f"clone_hero_survived_{self.team}_{self.slot}"

    @property
    def tokens_key(self) -> str:
        return f"clone_hero_tokens_used_{self.team}_{self.slot}"

    @property
    def hints_key(self) -> str:
        return f"clone_hero_song_hints_{self.team}_{self.slot}"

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
            self.ap_store_loaded = False
            owner = (self.seed_name, self.team, self.slot)
            if owner != self.ap_store_slot:  # another slot: its own scores (a reconnect keeps plays not yet saved)
                self.ap_store_slot = owner
                self.game_rescan_due = not self.link_all  # (switching folders) the game's cache may be from elsewhere
                self.ap_store = {}
                self.mod_scores = None
            self.links_dirty = True
            self.items_notified = None  # the first ReceivedItems after connecting is everything so far: no popups
            self.rescan()
            if not self.ap_mode:
                self.ap_mode = True
                self.ap_ready = False
                self.warned_no_mod = False

            if not self.rules.instrument_known:
                logger.warning(f"The client doesn't know how Clone Hero records {self.rules.instrument} yet: "
                               f"scores on any instrument will count.")

            self.tokens_loaded = False
            self.hints_loaded = False
            self.survived = set()
            self.fails = 0
            # Fails from before connecting don't count; songs finished in AP mode while the server couldn't be
            # reached do (recorded, never a DeathLink: see check_offline_ends)
            self.offline_ends += [e for e in self.mod.events() if e.get("type") == "song_end" and e.get("ap_mode")]
            asyncio.create_task(self.update_death_link(bool(self.slot_data.get("death_link"))))
            asyncio.create_task(self.send_msgs([{"cmd": "Get",
                                                 "keys": [self.baseline_key, self.unlocks_key, self.tokens_key,
                                                          self.survived_key, self.scores_key, self.hints_key]}]))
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

            if self.scores_key in keys:
                self._on_ap_store(keys[self.scores_key])

            if self.tokens_key in keys:
                value = keys[self.tokens_key]
                self.tokens_used = value if isinstance(value, int) else 0
                self.tokens_loaded = True

            if self.hints_key in keys:
                value = keys[self.hints_key]
                self.hints_used = [int(i) for i in value if isinstance(i, int)] if isinstance(value, list) else []
                self.hints_loaded = True
                self.use_song_hints()

    def _on_ap_store(self, value: Any) -> None:
        """The AP scores saved on the server, merged with plays recorded here that it doesn't have yet."""
        server = value if isinstance(value, dict) else {}
        missing = {}

        for checksum, entry in self.ap_store.items():
            merged = progress.merge_entries(server.get(checksum), entry)

            if merged != server.get(checksum):
                missing[checksum] = merged

        self.ap_store = {**server, **missing}
        self.ap_store_loaded = True

        if missing:
            asyncio.create_task(self.save_ap_scores(missing))

    async def save_ap_scores(self, entries: dict[str, list]) -> None:
        await self.send_msgs([{"cmd": "Set", "key": self.scores_key, "default": {}, "want_reply": False,
                               "operations": [{"operation": "update", "value": entries}]}])

    def ap_scores_for_mod(self) -> dict[str, list]:
        """Song path -> score rows for the mod to show, for every song of the seed. A song without AP scores whose
        star checks were sent anyway (before AP scores, or with a Clear Token) shows those stars."""
        shown: dict[str, list] = {}
        instrument = min(progress.INSTRUMENT_IDS.get(self.rules.instrument, {0}))

        for slot, song in self.seed_songs(everything=True):
            rows = [list(r) for c in song.checksums if c in self.ap_store for r in self.ap_store[c][1]]

            if not rows and slot:
                stars = max((n for n in ids.CHECK_STARS.values()
                             if ids.LOCATION_TABLE[ids.song_location(slot, n)] in self.checked_locations), default=0)
                if stars:
                    rows = [progress.play_row(instrument, self.rules.difficulty, 0, False, 100, stars, 0)]

            shown[str(song.path)] = rows

        return shown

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

        if self.rules.ignore_existing and not self.ap_scores_on:  # (AP scores: earlier scores never count anyway)
            logger.info("Saved your current scores: songs you've played before need a new best to send checks.")

    def _on_items(self) -> None:
        self.poll_now.set()
        self._notify_received()
        self.use_song_hints()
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
        """Reads the song library again, in the background (a big library takes a while; the window stays usable).
        Links and checks wait for it (library_ready)."""
        if self.library_task and not self.library_task.done():
            self.library_again = True  # asked again meanwhile: once more when this one ends
            return

        self.library_ready = False
        self.library_task = asyncio.create_task(self._read_library())

    async def _read_library(self) -> None:
        while True:
            self.library_again = False
            roots = self.library_roots()
            titles = self.songs + ([self.goal_song] if self.goal_song else [])
            logger.info("Reading your song library (with thousands of songs this can take a minute)...")
            started = time.monotonic()

            def read() -> dict[str, library.LibrarySong]:
                songs = library.scan_library(roots, skip=self.ap_dir)
                for title in titles:  # the seed's songs need their checksums: worked out here, not in the loop
                    song = songs.get(library.song_key(title))
                    if song:
                        _ = song.checksums
                return songs

            try:
                found = await asyncio.to_thread(read)
            except Exception as e:  # keep the old library rather than none
                logger.error(f"Couldn't read your song library: {e}")
                found = self.library

            if not self.library_again:
                break

        self.library = found
        self.library_ready = True
        self.links_dirty = True
        logger.info(f"Found {len(self.library)} songs in {', '.join(map(str, roots))} "
                    f"({time.monotonic() - started:.0f} s).")

        if self.songs:
            missing = [t for t in self.songs + ([self.goal_song] if self.goal_song else []) if not self.find_song(t)]

            if missing:
                logger.warning(f"{len(missing)} of this seed's songs aren't in your library (see /missing). "
                               f"Set the right folder with /library.")

    def goal_unlocked(self) -> bool:
        return bool(self.goal_song) and self.pieces >= self.rules.pieces_required

    def seed_songs(self, everything: bool) -> list[tuple[int, library.LibrarySong]]:
        """(slot, song) for the songs that show in Clone Hero (unlocked, or all with songs_visible), or with
        everything, every song of the seed; slot 0 is the goal song. Songs not in the library are left out."""
        found = []
        shown = range(1, len(self.songs) + 1) if everything or self.rules.songs_visible else sorted(self.unlocked)

        for slot in shown:
            song = self.find_song(self.song_title(slot))

            if song:
                found.append((slot, song))

        if self.goal_song and (everything or self.goal_unlocked() or self.rules.songs_visible):
            song = self.find_song(self.goal_song)

            if song:
                found.append((0, song))

        return found

    def visible_paths(self) -> list[str]:
        """Paths of the songs the mod should show (it hides every other song)."""
        return sorted({str(song.path) for _, song in self.seed_songs(everything=False)})

    def seed_links(self) -> dict[str, library.LibrarySong]:
        """Link name -> song for the Archipelago Songs folder (only with mods that can't hide songs): the songs that
        show in Clone Hero."""
        return {self._link_name("Goal" if slot == 0 else f"{slot:03d}", song): song
                for slot, song in self.seed_songs(everything=False)}

    def sync_links(self) -> None:
        """Makes the Archipelago Songs folder hold exactly the songs to show, for mods that can't hide songs. With
        one that can, the game keeps its own song folders and the folder is emptied (links from earlier versions)."""
        self.links_dirty = False
        wanted = {} if self.link_all else self.seed_links()

        if self.link_all and not self.ap_dir.exists():
            return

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

        if self.link_all:
            if removed:
                logger.info(f"Removed the {removed} song link(s) from {self.ap_dir}: it isn't needed anymore.")
            return

        if added or removed:
            self.game_rescan_due = True
            change = ", ".join(t for t in (f"added {added}" if added else "", f"removed {removed}" if removed else "") if t)
            if self.mod.present:
                logger.info(f"{AP_FOLDER_NAME}: {change} song(s).")
            else:
                logger.info(f"{AP_FOLDER_NAME}: {change} song(s). Rescan songs in Clone Hero to see them.")

    def linked_count(self) -> int:
        """Songs in the Archipelago Songs folder (what Clone Hero scans while switched)."""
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

        if song and self.ap_scores_on:  # only plays made in this slot are in there: they all count
            result = progress.song_result(song.checksums, self.scores, None, self.rules, None)
        elif song:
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

                if item.item == APPLAUSE_ID:
                    self.mod.sound("cheer")
                    name = f"{name} (just for fun)"

                if item.item == SONG_HINT_ID:
                    pass  # the hint itself is announced by use_song_hints
                elif item.player == self.slot:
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

    def use_song_hints(self) -> None:
        """Each Song Hint received reveals, as a server hint everyone sees, where one of this slot's missing songs is
        (then a missing Setlist Piece): the next spot of slot_data["hints"] whose item isn't found yet. Which ones were
        used is kept on the server, so each hint is used once."""
        if not self.slot or not self.slot_data or not self.hints_loaded:
            return

        spots = [s for s in self.slot_data.get("hints") or [] if isinstance(s, list) and len(s) >= 3]
        received = sum(1 for i in self.items_received if i.item == SONG_HINT_ID)
        found = {(i.player, i.location) for i in self.items_received}
        used = list(self.hints_used)

        while len(used) < received:
            index = next((n for n, (player, location, _item) in enumerate(spots)
                          if n not in used and (player, location) not in found), -1)
            used.append(index)

            if index < 0:
                logger.info("Song Hint: every song and Setlist Piece of yours is found already.")
                self.mod.notify("Song Hint: everything of yours is found already!", "#9bd8ff")
                continue

            player, location, item = spots[index]
            what = self.item_names.lookup_in_slot(item, self.slot)

            if item in ITEM_SLOT:
                what = f"{what} ({self.song_title(ITEM_SLOT[item])})"

            where = f"{self.player_names.get(player, str(player))}'s " \
                    f"{self.location_names.lookup_in_slot(location, player)}"
            logger.info(f"Song Hint: {what} is at {where}.")
            self.mod.notify(f"Song Hint: {what} is at {where}", "#9bd8ff")
            # A real hint: the server allows it for locations that hold this slot's own items
            asyncio.create_task(self.send_msgs([{"cmd": "CreateHints", "player": player, "locations": [location]}]))

        if used != self.hints_used:
            self.hints_used = used
            asyncio.create_task(self.send_msgs([{"cmd": "Set", "key": self.hints_key, "default": [], "want_reply": False,
                                                 "operations": [{"operation": "replace", "value": used}]}]))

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
                if not shown_ap:
                    logger.info("Clone Hero shows your whole song library again.")
                elif self.link_all:
                    logger.info("Clone Hero's song list is updated.")
                else:
                    logger.info(f"Clone Hero's song list is updated: it shows your {self.linked_count()} unlocked "
                                f"song(s).")
            elif kind == "songs_shown" and shown_ap:
                logger.info(f"Clone Hero shows {event.get('shown', 0)} of your songs and hides "
                            f"{event.get('hidden', 0)} (the rest of your library and the locked ones).")
                missing = [str(m) for m in event.get("missing") or []]

                if missing and missing != self.warned_missing:
                    self.warned_missing = missing
                    logger.warning(f"Clone Hero doesn't have {len(missing)} of your unlocked song(s): "
                                   f"{', '.join(missing[:5])}{'...' if len(missing) > 5 else ''}. It only has songs in "
                                   f"its own song folders (Settings > General > Song Folders): add their folder there "
                                   f"and use Scan Songs, or /rescan here.")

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

    async def check_offline_ends(self) -> None:
        """Songs finished while the server couldn't be reached. The game's report (scorestats.json) only has the
        last play, so only the last of them can be confirmed; the others are lost."""
        ends, self.offline_ends = self.offline_ends, []
        found = playreport.read_report(self.game_dir / playreport.REPORT_FILE)
        report, written = found if found else (None, 0.0)
        play, why = playreport.check(ends[-1], report, written)

        if play:
            logger.info(f"While the server couldn't be reached you finished {play.title}:")
            await self.song_ended(play, offline=True)
        else:
            logger.warning(f"Couldn't confirm how {ends[-1].get('title') or 'a song'} went while the server couldn't "
                           f"be reached ({why}): it doesn't count.")

        if len(ends) > 1:
            titles = ", ".join(str(e.get("title") or "?") for e in ends[:-1])
            logger.warning(f"Also played while the server couldn't be reached, but the game only reports its last "
                           f"song, so these don't count: {titles}.")

    async def song_ended(self, play: playreport.Play, offline: bool = False) -> None:
        """A play the mod and the game agree on. offline: finished while the server couldn't be reached (recorded,
        but never a DeathLink: that moment has passed)."""
        minimum = self.rules.clear_min_accuracy
        counts = f"{play.notes_hit}/{play.total_notes} notes, {play.accuracy}%"

        if play.bot:
            logger.info(f"{play.title} was played by the bot ({counts}): it doesn't count.")
            return

        if play.failed:
            if offline:
                logger.info(f"You failed {play.title} ({counts}): no DeathLink, it was while the server couldn't be reached.")
            else:
                await self.song_failed(play.title or "a song")
            return

        key = self.slot_key_for(play.title)
        counts_here = key is not None and self.rules.qualifies_play(play.instrument, play.difficulty, play.speed)

        if key is not None and self.ap_scores_on:
            await self.record_ap_play(play)

        if not counts_here:
            logger.info(f"Finished {play.title} ({counts}): not one of your unlocked songs with your settings.")
        elif play.no_fail and play.accuracy < minimum:
            logger.info(f"Finished {play.title} with No Fail on ({counts}, under {minimum}%): that's a fail.")
            if not offline:
                self.mod.notify(f"{play.accuracy}% with No Fail: under {minimum}%, that's a fail", "#ffb36b")
                await self.song_failed(play.title)
        elif play.no_fail:
            logger.info(f"Finished {play.title} with No Fail on ({counts}).")
        elif key not in self.survived:
            self.survived.add(key)
            await self.send_msgs([{"cmd": "Set", "key": self.survived_key, "default": {}, "want_reply": False,
                                   "operations": [{"operation": "update", "value": {key: True}}]}])
            logger.info(f"Survived {play.title} without No Fail ({counts}): cleared.")

    async def record_ap_play(self, play: playreport.Play) -> None:
        """Keeps a finished play of a seed song in the AP scores (the game doesn't save it: see the mod's ApScores)."""
        if not play.checksum or play.instrument is None or play.difficulty is None:
            logger.debug(f"Play of {play.title} not recorded: the game's report lacks its chart or instrument")
            return

        row = progress.play_row(play.instrument, play.difficulty, play.accuracy, play.full_combo, play.speed,
                                play.stars, play.score)
        entry = progress.record_play(self.ap_store.get(play.checksum), row)
        self.ap_store[play.checksum] = entry
        self.scores = progress.ap_song_scores(self.ap_store)
        await self.save_ap_scores({play.checksum: entry})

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
        hides = self.mod.can_hide()

        if hides is not None and hides != self.link_all:  # a newer (or older) mod: link the songs it needs
            self.link_all = hides
            self.config["mod_hides"] = hides
            self.save_config()
            self.links_dirty = True

        shows_scores = self.mod.can_show_scores()

        if shows_scores is not None and shows_scores != self.ap_scores_on:
            self.ap_scores_on = shows_scores
            self.config["mod_scores"] = shows_scores
            self.save_config()
            self.scores_stamp = None  # read scoredata.bin again if going back to it

        in_ap = self.ap_mode and self.ap_ready
        # A mod that hides songs gets the paths of the songs to show (the game keeps its own folders); an older one
        # is switched to the Archipelago Songs folder
        songs_dir = str(self.ap_dir) if in_ap and not self.link_all else ""
        # (while the library is being read again, the last list sent stays: an empty library would hide every song)
        if not (in_ap and self.link_all):
            self.mod_visible = None
        elif self.library_ready:
            self.mod_visible = self.visible_paths()
        visible = self.mod_visible
        # The AP scores the game shows. While the server can't be reached (or its copy isn't loaded yet after
        # reconnecting) the last ones sent stay: without them the mod would put the game's own scores back and let
        # it save again in the middle of the slot.
        if in_ap and self.ap_scores_on and self.slot and self.ap_store_loaded and self.library_ready:
            self.mod_scores = self.ap_scores_for_mod()
        elif not (in_ap and self.ap_scores_on):
            self.mod_scores = None
        ap_scores = self.mod_scores

        if self.slot and self.slot_data:
            self.mod.write_client_status(True, self.player_names.get(self.slot, ""), self._status_detail(), songs_dir,
                                         visible, ap_scores)
        else:
            self.mod.write_client_status(False, songs_dir=songs_dir, songs=visible, scores=ap_scores)

        if self.ap_mode and not self.mod.present and not self.warned_no_mod:
            self.warned_no_mod = True
            logger.info("Start Clone Hero (with the mod installed by \"Clone Hero AP Setup.bat\"): it then shows only "
                        "your unlocked songs. Without the mod it shows your whole library.")

        if self.mod.present != self.mod_seen:
            self.mod_seen = not self.mod_seen
            logger.info("Clone Hero mod connected: songs will rescan by themselves." if self.mod_seen
                        else "Clone Hero mod disconnected (Clone Hero closed?).")

            if self.mod_seen:
                self.game_rescan_due = not self.link_all  # (switching folders) the cache may be from another session
                if self.slot:
                    self.mod.notify("Connected to Archipelago", "#7fd17f")

        if not self.slot or not self.slot_data:
            return

        self.send_effects()
        await self.handle_mod_events()

        if not self.library_ready:
            return  # still reading the library: links made now would leave out every song

        if self.links_dirty:
            self.sync_links()

        # (with AP scores, not before they're loaded: the game would show and save its own scores meanwhile)
        if self.ap_mode and not self.ap_ready and not self.links_dirty and (self.ap_store_loaded or not self.ap_scores_on):
            self.ap_ready = True  # the songs are known: the mod hides the others (or switches to the folder)
            self.game_rescan_due = False

        # One rescan once the folder is right; the mod holds it until the game's own startup load is done
        # (the mod reports when the rescan starts and when it's done: see handle_mod_events)
        if self.game_rescan_due and not self.links_dirty and self.mod.present:
            self.game_rescan_due = False
            self.mod.rescan()

        if self.ap_scores_on:
            if not self.ap_store_loaded:
                return
            if self.offline_ends:
                await self.check_offline_ends()
            self.scores = progress.ap_song_scores(self.ap_store)
        else:
            if not (self.baseline_loaded and self.snaps_loaded):
                return
            if self.offline_ends:
                await self.check_offline_ends()  # (the score itself is in scoredata.bin: this only clears)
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

        try:
            await asyncio.wait_for(ctx.poll_now.wait(), POLL_SECONDS)
        except asyncio.TimeoutError:
            pass
        ctx.poll_now.clear()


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
