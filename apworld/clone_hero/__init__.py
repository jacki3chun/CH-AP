import logging
import math
from typing import Any, ClassVar, TextIO

from BaseClasses import Item, ItemClassification, Location, LocationProgressType, Region, Tutorial
from Options import OptionError
from worlds.AutoWorld import WebWorld, World
from worlds.LauncherComponents import Component, Type, components, launch_subprocess

from . import ids
from .options import CloneHeroOptions, option_groups

logger = logging.getLogger("Clone Hero")


def launch_client(*args: str) -> None:
    from .client import launch

    launch_subprocess(launch, name="CloneHeroClient", args=args)


components.append(Component("Clone Hero Client", func=launch_client, component_type=Type.CLIENT))


class CloneHeroItem(Item):
    game = ids.GAME


class CloneHeroLocation(Location):
    game = ids.GAME


class CloneHeroWebWorld(WebWorld):
    theme = "partyTime"
    option_groups = option_groups
    tutorials = [
        Tutorial(
            "Setup Guide",
            "How to set up Clone Hero for Archipelago.",
            "English",
            "setup_en.md",
            "setup/en",
            ["clone-hero-ap contributors"],
        ),
    ]


class CloneHeroWorld(World):
    """Clone Hero, the free rhythm game. Bring your own song list: songs unlock as items, and clearing them,
    earning stars and full combos sends checks."""

    game = ids.GAME
    web = CloneHeroWebWorld()
    options_dataclass = CloneHeroOptions
    options: CloneHeroOptions
    topology_present = False

    item_name_to_id: ClassVar[dict[str, int]] = ids.ITEM_TABLE
    location_name_to_id: ClassVar[dict[str, int]] = ids.LOCATION_TABLE
    item_name_groups: ClassVar[dict[str, set[str]]] = {
        "Songs": {ids.song_item(s) for s in range(1, ids.MAX_SONGS + 1)},
        "Traps": set(ids.TRAPS),
        "Gifts": set(ids.GIFTS),
        "Hints": {ids.SONG_HINT},
    }

    @property
    def setlist_goal(self) -> bool:
        return self.options.goal == self.options.goal.option_setlist

    def generate_early(self) -> None:
        library = self._unique_songs()

        if not library:
            raise OptionError(f"{self.player_name}: song_list is empty. Build it with 'Build Song List.bat'.")

        # The setlist goal song comes out of the library first: it never gets checks or an item
        self.goal_song = ""

        if self.setlist_goal:
            wanted = self.options.goal_song.value.strip()

            if wanted:
                matches = [s for s in library if s.casefold() == wanted.casefold()]

                if not matches:
                    raise OptionError(f"{self.player_name}: goal_song {wanted!r} is not in song_list")

                self.goal_song = matches[0]
            else:
                self.goal_song = self.random.choice(library)

            library.remove(self.goal_song)

            if not library:
                raise OptionError(f"{self.player_name}: the setlist goal needs at least 2 songs in song_list")

        count = self.options.song_count.value or ids.MAX_SONGS
        count = min(count, len(library), ids.MAX_SONGS)

        # Slot N (1-based) plays self.songs[N - 1]
        self.songs: list[str] = self.random.sample(library, count)
        self.starting_slots: list[int] = sorted(self.random.sample(range(1, count + 1),
                                                                   min(self.options.starting_songs.value, count)))

        self.checks: list[int] = [ids.CHECK_CLEAR]
        self.checks += sorted(ids.CHECK_STARS[int(k.split()[0])] for k in self.options.star_checks.value)

        if self.options.accuracy_check.value:
            self.checks.append(ids.CHECK_ACCURACY)

        if self.options.full_combo_checks:
            self.checks.append(ids.CHECK_FULL_COMBO)

        self.goal_count = min(self.options.goal_song_count.value or count, count)
        self.pieces_total = 0
        self.pieces_required = 0

        locations = count * len(self.checks)
        song_items = count - len(self.starting_slots)

        # Hard checks (full combos, 6 and 7 stars) can be kept from holding progression (excluded, the default:
        # you never need a near-perfect play to progress) or made to hold it (priority).
        hard = []

        if self.options.full_combo_checks:
            hard.append((ids.CHECK_FULL_COMBO, self.options.full_combo_rewards, "full combos", "full_combo_rewards"))

        for stars in (7, 6):
            if ids.CHECK_STARS[stars] in self.checks:
                hard.append((ids.CHECK_STARS[stars], self.options.high_star_rewards, f"{stars} stars",
                             "high_star_rewards"))

        excluded = sum(1 for _, rewards, _, _ in hard if rewards == rewards.option_excluded)
        easy_spots = count * (len(self.checks) - excluded)  # checks that may hold song unlocks and Setlist Pieces

        if self.setlist_goal:
            asked = self.options.setlist_pieces.value
            # Fewer Setlist Pieces rather than pieces on hard checks; hard checks only if not even one fits otherwise
            self.pieces_total = min(asked, easy_spots - song_items)

            if self.pieces_total < 1:
                self.pieces_total = min(asked, locations - song_items)

            if self.pieces_total < 1:
                raise OptionError(f"{self.player_name}: no room for Setlist Pieces. Add songs or checks per song, "
                                  f"or start with fewer songs.")

            if self.pieces_total < asked:
                logger.warning(f"{self.player_name}: only room for {self.pieces_total} Setlist Pieces "
                               f"(asked for {asked}) on checks that don't need a near-perfect play")

            self.pieces_required = max(1, math.ceil(self.pieces_total * self.options.setlist_pieces_required.value / 100))

        # The other checks must hold every song unlock and Setlist Piece: if they can't, as many hard checks as fit
        # are excluded, full combos first, then 7 stars, then 6 stars
        self.progress_types: dict[int, LocationProgressType] = {}
        open_checks = len(self.checks)

        for check, rewards, what, option in hard:
            if rewards == rewards.option_priority:
                self.progress_types[check] = LocationProgressType.PRIORITY
            elif rewards == rewards.option_excluded:
                if count * (open_checks - 1) >= song_items + self.pieces_total:
                    self.progress_types[check] = LocationProgressType.EXCLUDED
                    open_checks -= 1
                else:
                    logger.warning(f"{self.player_name}: too few other checks to keep progression off {what}, "
                                   f"using {option}: normal for them")

    def _unique_songs(self) -> list[str]:
        seen: set[str] = set()
        songs: list[str] = []

        for raw in self.options.song_list.value:
            title = " ".join(str(raw).split())

            if title and title.casefold() not in seen:
                seen.add(title.casefold())
                songs.append(title)

        return songs

    def create_regions(self) -> None:
        menu = Region("Menu", self.player, self.multiworld)
        library = Region("Song Library", self.player, self.multiworld)
        self.multiworld.regions += [menu, library]
        menu.connect(library)

        for slot in range(1, len(self.songs) + 1):
            item = ids.song_item(slot)

            for check in self.checks:
                name = ids.song_location(slot, check)
                location = CloneHeroLocation(self.player, name, ids.LOCATION_TABLE[name], library)
                location.access_rule = lambda state, item=item: state.has(item, self.player)

                if check in self.progress_types:
                    location.progress_type = self.progress_types[check]

                library.locations.append(location)

        goal = CloneHeroLocation(self.player, "Goal", None, library)
        goal.place_locked_item(CloneHeroItem(ids.VICTORY, ItemClassification.progression, None, self.player))

        if self.setlist_goal:
            goal.access_rule = lambda state: state.has(ids.SETLIST_PIECE, self.player, self.pieces_required)
        else:
            song_items = [ids.song_item(s) for s in range(1, len(self.songs) + 1)]
            goal.access_rule = lambda state: state.has_from_list(song_items, self.player, self.goal_count)

        library.locations.append(goal)

    def create_item(self, name: str) -> CloneHeroItem:
        # (filler, like Song Hints and gifts: they may sit on excluded checks, which tight song lists need)
        if name in (ids.FILLER, ids.SONG_HINT) or name in ids.GIFTS:
            classification = ItemClassification.filler
        elif name in ids.TRAPS:
            classification = ItemClassification.trap
        elif name == ids.SETLIST_PIECE:
            classification = ItemClassification.progression_skip_balancing
        else:
            classification = ItemClassification.progression

        return CloneHeroItem(name, classification, ids.ITEM_TABLE[name], self.player)

    def get_filler_item_name(self) -> str:
        return ids.FILLER

    def create_items(self) -> None:
        for slot in self.starting_slots:
            self.multiworld.push_precollected(self.create_item(ids.song_item(slot)))

        pool = [self.create_item(ids.song_item(s)) for s in range(1, len(self.songs) + 1) if s not in self.starting_slots]
        locations = len(self.songs) * len(self.checks)

        # The first unlock is never hard to get: a song unlock on a starting song's Clear check, so finishing your
        # first song always opens another (otherwise a small solo game can hang on a 7-star or full combo check)
        if pool:
            first = pool.pop(self.random.randrange(len(pool)))
            slot = self.random.choice(self.starting_slots)
            self.get_location(ids.song_location(slot, ids.CHECK_CLEAR)).place_locked_item(first)
            locations -= 1

        pool += [self.create_item(ids.SETLIST_PIECE) for _ in range(self.pieces_total)]
        pool += [self.create_item(self._filler_or_extra()) for _ in range(locations - len(pool))]
        self.multiworld.itempool += pool

    def _filler_or_extra(self) -> str:
        """A filler slot: a trap, a gift or plain filler, by the trap and gift chances."""
        traps = sorted(self.options.trap_types.value)
        gifts = sorted(self.options.gift_types.value)
        roll = self.random.random() * 100

        if traps and roll < self.options.trap_chance.value:
            return self.random.choice(traps)

        if gifts and roll < self.options.trap_chance.value + self.options.gift_chance.value:
            return self.random.choice(gifts)

        if roll < self.options.trap_chance.value + self.options.gift_chance.value + self.options.hint_chance.value:
            return ids.SONG_HINT

        return ids.FILLER

    def set_rules(self) -> None:
        self.multiworld.completion_condition[self.player] = lambda state: state.has(ids.VICTORY, self.player)

    def fill_slot_data(self) -> dict[str, Any]:
        options = self.options.as_dict(
            "instrument", "difficulty", "harder_difficulties_count", "minimum_speed", "existing_scores", "song_visibility",
            "clear_minimum_accuracy", "accuracy_check", "goal",
            "goal_stars", "trap_duration", "death_link", "death_link_amnesty",
        )
        return {
            **options,
            "songs": self.songs,  # slot N is songs[N - 1]
            "checks": self.checks,
            "goal_song": self.goal_song,
            "goal_count": self.goal_count,
            "setlist_pieces_required": self.pieces_required,
            "hints": self._hint_spots(),
        }

    def _hint_spots(self) -> list[list[int]]:
        """[player, location ID, item ID] of where this slot's song unlocks are (in random order), then its Setlist
        Pieces: what Song Hints reveal, first to last, skipping the ones already found (see the client)."""
        songs, pieces = [], []

        for location in self.multiworld.get_locations():
            item = location.item

            if item is None or item.player != self.player or location.address is None:
                continue

            if item.name == ids.SETLIST_PIECE:
                pieces.append([location.player, location.address, item.code])
            elif item.name in self.item_name_groups["Songs"]:
                songs.append([location.player, location.address, item.code])

        self.random.shuffle(songs)
        self.random.shuffle(pieces)
        return songs + pieces

    def write_spoiler(self, spoiler_handle: TextIO) -> None:
        spoiler_handle.write(f"\n\nClone Hero songs for {self.player_name}:\n")

        if self.goal_song:
            spoiler_handle.write(f"  Goal song: {self.goal_song} ({self.pieces_required} of {self.pieces_total} "
                                 f"Setlist Pieces)\n")

        for slot, title in enumerate(self.songs, 1):
            start = " (starting)" if slot in self.starting_slots else ""
            spoiler_handle.write(f"  Song {slot}: {title}{start}\n")
