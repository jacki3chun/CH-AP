"""Turns scoredata.bin into checks and goal progress. No networking here, so it can be tested on its own."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import ids
from .scores import Score, SongScores

# Instrument option value -> Clone Hero instrument numbers in scoredata.bin. The numbers are the game's own instrument
# list (StrikeCore): Guitar 0, Bass 1, Rhythm 2, GuitarCoop 3, SixFretGuitar 4, SixFretBass 5, Drums 6, Keys 7, Band 8,
# ProDrums 9, SixFretRhythm 10, SixFretGuitarCoop 11. Confirmed: guitar 0; a drums player's file has 9 (most), 8, 6.
INSTRUMENT_OPTION_NAMES = {0: "guitar", 1: "bass", 2: "rhythm", 3: "coop", 4: "keys", 5: "drums", 6: "guitarghl",
                           7: "bassghl", 8: "rhythmghl", 9: "coopghl", 99: "any"}
INSTRUMENT_IDS: dict[str, set[int]] = {
    "guitar": {0},
    "bass": {1},
    "rhythm": {2},
    "coop": {3},
    "keys": {7},
    "drums": {6, 8, 9},
    "guitarghl": {4},
    "bassghl": {5},
    "rhythmghl": {10},
    "coopghl": {11},
}

GOAL_SETLIST, GOAL_CLEARS, GOAL_STARS, GOAL_FULL_COMBOS = 0, 1, 2, 3
EXISTING_IGNORE = 0


@dataclass
class SongResult:
    """The best qualifying results on one song."""
    cleared: bool = False
    stars: int = 0
    accuracy: int = 0
    full_combo: bool = False


@dataclass
class Rules:
    instrument: str = "any"
    difficulty: int = 3
    harder_counts: bool = True
    minimum_speed: int = 100
    ignore_existing: bool = True
    songs_visible: bool = False
    clear_min_accuracy: int = 0
    accuracy_check: int = 0
    checks: list[int] = field(default_factory=lambda: [ids.CHECK_CLEAR])
    goal: int = GOAL_SETLIST
    goal_stars: int = 5
    goal_count: int = 1
    pieces_required: int = 0

    @classmethod
    def from_slot_data(cls, data: dict) -> "Rules":
        return cls(
            instrument=INSTRUMENT_OPTION_NAMES.get(int(data.get("instrument", 99)), "any"),
            difficulty=int(data.get("difficulty", 3)),
            harder_counts=bool(data.get("harder_difficulties_count", True)),
            minimum_speed=int(data.get("minimum_speed", 100)),
            ignore_existing=int(data.get("existing_scores", EXISTING_IGNORE)) == EXISTING_IGNORE,
            songs_visible=int(data.get("song_visibility", 0)) == 1,
            clear_min_accuracy=int(data.get("clear_minimum_accuracy", 0)),
            accuracy_check=int(data.get("accuracy_check", 0)),
            checks=[int(c) for c in data.get("checks", [ids.CHECK_CLEAR])],
            goal=int(data.get("goal", GOAL_SETLIST)),
            goal_stars=int(data.get("goal_stars", 5)),
            goal_count=int(data.get("goal_count", 1)),
            pieces_required=int(data.get("setlist_pieces_required", 0)),
        )

    @property
    def instrument_known(self) -> bool:
        return self.instrument == "any" or self.instrument in INSTRUMENT_IDS

    def qualifies(self, score: Score) -> bool:
        return self.qualifies_play(score.instrument, score.difficulty, score.speed)

    def qualifies_play(self, instrument: int | None, difficulty: int | None, speed: int) -> bool:
        """Instrument, difficulty (0 easy .. 3 expert) and speed (percent) meet the slot's rules."""
        if self.instrument != "any" and self.instrument in INSTRUMENT_IDS:
            if instrument not in INSTRUMENT_IDS[self.instrument]:
                return False

        if difficulty is None:
            return False

        if difficulty != self.difficulty and not (self.harder_counts and difficulty > self.difficulty):
            return False

        return speed >= self.minimum_speed


# Baseline: scores when the player first connected. {checksum: [play_count, [[instrument, difficulty, accuracy,
# full_combo, speed, stars, modifiers, score], ...]]}, as saved in the server's data storage.
Baseline = dict[str, list]


def make_baseline(scores: dict[str, SongScores]) -> Baseline:
    return {
        checksum: [song.play_count, [score_row(s) for s in song.scores]]
        for checksum, song in scores.items()
    }


def score_row(s: Score) -> list[int]:
    return [s.instrument, s.difficulty, s.accuracy, int(s.full_combo), s.speed, s.stars, s.modifiers, s.score]


# AP scores: the plays made in this Archipelago slot, kept in the server's data storage by the client, in the same
# shape as a Baseline: {checksum: [play_count, [row, ...]]}, one row per instrument, difficulty and speed with the best
# of each value over those plays. With a mod that shows them (Clone Hero v1.1.0.6169), they replace scoredata.bin:
# the song list shows only them and checks come only from them (plays outside the slot never count).
ApScores = dict[str, list]


def record_play(entry: list | None, row: list[int]) -> list:
    """entry ([play_count, rows] or None) with one more play: row's best values merged into the row for the same
    instrument, difficulty and speed."""
    plays, rows = (int(entry[0]), [list(r) for r in entry[1]]) if entry else (0, [])
    row = [int(v) for v in row]

    for r in rows:
        if r[0] == row[0] and r[1] == row[1] and r[4] == row[4]:
            r[2] = max(r[2], row[2])  # accuracy
            r[3] = max(r[3], row[3])  # full combo
            r[5] = max(r[5], row[5])  # stars
            r[6] = r[6] if r[7] >= row[7] else row[6]  # modifiers of the best score
            r[7] = max(r[7], row[7])  # score
            break
    else:
        rows.append(row)

    return [min(plays + 1, 65535), rows]


def merge_entries(a: list | None, b: list | None) -> list | None:
    """Two copies of a song's AP scores (the server's and the client's own) as one."""
    if not a or not b:
        return a or b

    merged = [max(int(a[0]), int(b[0])), [list(r) for r in a[1]]]

    for row in b[1]:
        plays = merged[0]
        merged = record_play(merged, row)
        merged[0] = plays

    return merged


def ap_song_scores(store: ApScores) -> dict[str, SongScores]:
    """The AP scores as scoredata.bin's are read (for song_result)."""
    songs = {}

    for checksum, entry in store.items():
        try:
            rows = tuple(Score(int(r[0]), int(r[1]), int(r[2]), bool(r[3]), int(r[4]), int(r[5]), int(r[6]), int(r[7]))
                         for r in entry[1])
            songs[checksum] = SongScores(checksum, int(entry[0]), rows)
        except (TypeError, ValueError, IndexError):
            continue

    return songs


def play_row(instrument: int, difficulty: int, accuracy: int, full_combo: bool, speed: int, stars: int,
             score: int) -> list[int]:
    return [instrument, difficulty, accuracy, int(full_combo), speed, stars, 0, score]


def song_result(checksums: set[str], scores: dict[str, SongScores], baseline: Baseline | None, rules: Rules,
                unlock_snapshot: Baseline | None = None) -> SongResult:
    """Best qualifying results across a song's chart checksums.

    baseline: scores when the player first connected to the seed. unlock_snapshot: scores when this song unlocked.
    - A score already there when the song unlocked was made while it was locked (honor mode) or before the seed:
      it only counts if it's from before the seed and existing_scores is count.
    - A newer score counts, unless existing_scores is ignore and it's from before the seed.
    - A score that doesn't count can still clear the song if it was played again since (play count went up), as
      long as that score met the clear accuracy: the score file only keeps the best play, so a later play that
      didn't beat it leaves no other trace.
    """
    result = SongResult()

    for checksum in checksums:
        song = scores.get(checksum)

        if not song:
            continue

        initial = baseline.get(checksum) if baseline is not None else None
        initial_rows = [list(r) for r in initial[1]] if initial else []
        snap = unlock_snapshot.get(checksum) if unlock_snapshot is not None else None
        snap_rows = [list(r) for r in snap[1]] if snap else []

        if snap is not None:
            played_since = (song.play_count - int(snap[0])) % 256 > 0
        elif rules.ignore_existing and initial is not None:
            played_since = (song.play_count - int(initial[0])) % 256 > 0
        else:
            played_since = True

        for score in song.scores:
            if not rules.qualifies(score):
                continue

            row = score_row(score)
            pre_seed = initial is not None and row in initial_rows

            if snap is not None and row in snap_rows:
                counts = pre_seed and not rules.ignore_existing
            else:
                counts = not (rules.ignore_existing and pre_seed)

            # A failed play is saved with a score of 0: never a clear
            good_enough = score.accuracy >= rules.clear_min_accuracy and score.score > 0

            if not counts:
                result.cleared = result.cleared or (played_since and good_enough)
                continue

            result.cleared = result.cleared or good_enough
            result.stars = max(result.stars, score.stars)
            result.accuracy = max(result.accuracy, score.accuracy)
            result.full_combo = result.full_combo or score.full_combo

    return result


def snapshot(checksums: set[str], scores: dict[str, SongScores]) -> Baseline:
    """A song's scores right now, for unlock snapshots. Charts without a score are recorded as [0, []]."""
    return {c: ([scores[c].play_count, [score_row(s) for s in scores[c].scores]] if c in scores else [0, []])
            for c in checksums}


def completed_checks(result: SongResult, rules: Rules) -> list[int]:
    done = []

    for check in rules.checks:
        if check == ids.CHECK_CLEAR:
            ok = result.cleared
        elif check in ids.CHECK_STARS.values():
            ok = result.stars >= check
        elif check == ids.CHECK_ACCURACY:
            ok = rules.accuracy_check > 0 and result.accuracy >= rules.accuracy_check
        elif check == ids.CHECK_FULL_COMBO:
            ok = result.full_combo
        else:
            ok = False

        if ok:
            done.append(check)

    return done


def meets_goal(result: SongResult, rules: Rules) -> bool:
    if rules.goal == GOAL_STARS:
        return result.stars >= rules.goal_stars

    if rules.goal == GOAL_FULL_COMBOS:
        return result.full_combo

    return result.cleared
