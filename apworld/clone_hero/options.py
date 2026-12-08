from dataclasses import dataclass

from Options import (
    Choice,
    DefaultOnToggle,
    FreeText,
    OptionGroup,
    OptionList,
    OptionSet,
    PerGameCommonOptions,
    Range,
    StartInventoryPool,
)

from .ids import MAX_SONGS

STAR_KEYS = [f"{n} Stars" if n > 1 else "1 Star" for n in range(1, 8)]


# ---- Songs ----

class SongList(OptionList):
    """Your songs, as "Artist - Name" exactly as Clone Hero shows them. Build it from your songs folder with
    'Build Song List.bat'. The client finds each one in your library by name."""

    display_name = "Song List"
    default = []


class SongCount(Range):
    """How many songs from your list this seed uses, picked at random. 0 uses them all (up to 500)."""

    display_name = "Song Count"
    range_start = 0
    range_end = MAX_SONGS
    default = 30


class StartingSongs(Range):
    """Songs unlocked from the start. The rest are items."""

    display_name = "Starting Songs"
    range_start = 1
    range_end = 20
    default = 3


class Instrument(Choice):
    """The instrument scores must be on. Only drums for now: other instruments come once the client can tell them
    apart in Clone Hero's score file. Every drums mode counts."""

    display_name = "Instrument"
    option_drums = 5
    default = 5


class Difficulty(Choice):
    """The difficulty scores must be on."""

    display_name = "Difficulty"
    option_easy = 0
    option_medium = 1
    option_hard = 2
    option_expert = 3
    default = 3


class HarderDifficultiesCount(DefaultOnToggle):
    """Scores on a harder difficulty than the one above also count."""

    display_name = "Harder Difficulties Count"


class MinimumSpeed(Range):
    """Lowest song speed, in percent, a score may be played at to count."""

    display_name = "Minimum Speed"
    range_start = 10
    range_end = 100
    default = 100


class ExistingScores(Choice):
    """What to do with scores you already had before this seed.
    ignore: the client remembers your scores when you first connect. On songs you've played before, a check needs a
    new best on the instrument and difficulty (any new play is enough for the Clear check).
    count: your old scores count, so songs you've already mastered send their checks as soon as they unlock."""

    display_name = "Existing Scores"
    option_ignore = 0
    option_count = 1
    default = 0


class SongVisibility(Choice):
    """hidden: Clone Hero only shows the songs you've unlocked. With the mod they appear by themselves; without it,
    you rescan songs in Clone Hero after each unlock.
    visible: every song of the seed is in Clone Hero from the start, so you scan once. Locked songs can be played, but
    nothing counts until a song is unlocked (honor mode: please stick to your unlocked songs)."""

    display_name = "Song Visibility"
    option_hidden = 0
    option_visible = 1
    default = 0


# ---- Checks ----

class StarChecks(OptionSet):
    """A check for reaching each of these star counts on a song (on top of the check for clearing it)."""

    display_name = "Star Checks"
    valid_keys = STAR_KEYS
    default = {"3 Stars", "5 Stars"}


class ClearMinimumAccuracy(Range):
    """Lowest accuracy (percent of notes hit) that counts as clearing a song. Stops No Fail from clearing songs you
    didn't play. 0: finishing the song is enough."""

    display_name = "Clear Minimum Accuracy"
    range_start = 0
    range_end = 100
    default = 50


class AccuracyCheck(Range):
    """A check for reaching this accuracy (percent of notes hit) on a song. 0: no accuracy check."""

    display_name = "Accuracy Check"
    range_start = 0
    range_end = 100
    default = 0


class FullComboChecks(DefaultOnToggle):
    """A check for a full combo on each song."""

    display_name = "Full Combo Checks"


class FullComboRewards(Choice):
    """normal: full combo checks hold anything.
    priority: full combo checks always hold progression, so they're worth chasing.
    excluded: full combo checks never hold progression, so you never need one to progress."""

    display_name = "Full Combo Rewards"
    option_normal = 0
    option_priority = 1
    option_excluded = 2
    default = 0


# ---- Goal ----

class Goal(Choice):
    """setlist: find Setlist Pieces to unlock the goal song, then clear it.
    clears: clear Goal Song Count songs.
    stars: get Goal Stars on Goal Song Count songs.
    full_combos: full combo Goal Song Count songs."""

    display_name = "Goal"
    option_setlist = 0
    option_clears = 1
    option_stars = 2
    option_full_combos = 3
    default = 0


class GoalSong(FreeText):
    """(setlist goal) The goal song, "Artist - Name" from your song list. Leave empty for a random one.
    The goal song is never a regular song: it has no checks and only unlocks with Setlist Pieces."""

    display_name = "Goal Song"
    default = ""


class SetlistPieces(Range):
    """(setlist goal) How many Setlist Pieces are in the item pool."""

    display_name = "Setlist Pieces"
    range_start = 1
    range_end = 100
    default = 10


class SetlistPiecesRequired(Range):
    """(setlist goal) Percent of the Setlist Pieces needed to unlock the goal song."""

    display_name = "Setlist Pieces Required"
    range_start = 1
    range_end = 100
    default = 80


class GoalSongCount(Range):
    """(clears, stars and full_combos goals) How many songs must reach the goal. 0: every song in the seed."""

    display_name = "Goal Song Count"
    range_start = 0
    range_end = MAX_SONGS
    default = 15


class GoalStars(Range):
    """(stars goal) Stars needed on each song."""

    display_name = "Goal Stars"
    range_start = 1
    range_end = 7
    default = 5


@dataclass
class CloneHeroOptions(PerGameCommonOptions):
    start_inventory_from_pool: StartInventoryPool
    song_list: SongList
    song_count: SongCount
    starting_songs: StartingSongs
    instrument: Instrument
    difficulty: Difficulty
    harder_difficulties_count: HarderDifficultiesCount
    minimum_speed: MinimumSpeed
    existing_scores: ExistingScores
    song_visibility: SongVisibility
    clear_minimum_accuracy: ClearMinimumAccuracy
    star_checks: StarChecks
    accuracy_check: AccuracyCheck
    full_combo_checks: FullComboChecks
    full_combo_rewards: FullComboRewards
    goal: Goal
    goal_song: GoalSong
    setlist_pieces: SetlistPieces
    setlist_pieces_required: SetlistPiecesRequired
    goal_song_count: GoalSongCount
    goal_stars: GoalStars


option_groups = [
    OptionGroup("Songs", [SongList, SongCount, StartingSongs, Instrument, Difficulty, HarderDifficultiesCount,
                          MinimumSpeed, ExistingScores, SongVisibility]),
    OptionGroup("Checks", [ClearMinimumAccuracy, StarChecks, AccuracyCheck, FullComboChecks, FullComboRewards]),
    OptionGroup("Goal", [Goal, GoalSong, SetlistPieces, SetlistPiecesRequired, GoalSongCount, GoalStars]),
]
