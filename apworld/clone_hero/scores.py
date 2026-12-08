"""Reader for Clone Hero's scoredata.bin (file version 0x01346541; confirmed on v1.1.0.6161).

Location: %USERPROFILE%/AppData/LocalLow/srylain Inc_/Clone Hero/scoredata.bin

Layout (little-endian), worked out from a 909-song file whose MD5s matched the chart files on disk:

    u32  version            0x01346541
    u32  song_count
    song_count x:
        16 bytes  checksum   MD5 of the song's chart file (notes.chart / notes.mid)
        u8        score_count
        u8        play_count (wraps at 255?)
        u16       unknown    always 0 so far
        score_count x (16 bytes):
            u16   instrument  see progress.INSTRUMENT_IDS (the game's instrument list)
            u8    difficulty  0 easy, 1 medium, 2 hard, 3 expert
            u8    accuracy    percent of notes hit, rounded
            u8    full_combo  1 = full combo
            u16   speed       percent
            u8    stars       0..7
            u8    modifiers   flags? 0, 1, 2 seen (2 = no fail?)
            3     unknown     always 0 so far
            i32   score

scoresext.bin (version 0x01350183) has the same songs and instruments with 11-byte extra entries: not needed.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

SCOREDATA_VERSION = 0x01346541

# Names are in progress.INSTRUMENT_IDS and playreport.INSTRUMENT_NUMBERS.
INSTRUMENTS: dict[int, str] = {}


@dataclass(frozen=True)
class Score:
    instrument: int
    difficulty: int
    accuracy: int
    full_combo: bool
    speed: int
    stars: int
    modifiers: int
    score: int


@dataclass(frozen=True)
class SongScores:
    checksum: str  # lowercase hex MD5
    play_count: int
    scores: tuple[Score, ...]


class ScoreFormatError(ValueError):
    pass


def parse_scoredata(data: bytes) -> dict[str, SongScores]:
    if len(data) < 8:
        raise ScoreFormatError("file too short")

    version, count = struct.unpack_from("<II", data, 0)

    if version != SCOREDATA_VERSION:
        raise ScoreFormatError(f"unknown scoredata version {version:#x}")

    songs: dict[str, SongScores] = {}
    offset = 8

    try:
        for _ in range(count):
            checksum = data[offset:offset + 16].hex()
            score_count, play_count = data[offset + 16], data[offset + 17]
            offset += 20
            scores = []

            for _ in range(score_count):
                instrument, difficulty, accuracy, fc, speed, stars, modifiers = struct.unpack_from("<HBBBHBB", data, offset)
                (score,) = struct.unpack_from("<i", data, offset + 12)
                scores.append(Score(instrument, difficulty, accuracy, fc == 1, speed, stars, modifiers, score))
                offset += 16

            songs[checksum] = SongScores(checksum, play_count, tuple(scores))
    except (IndexError, struct.error) as e:
        raise ScoreFormatError(f"truncated at byte {offset}") from e

    if offset != len(data):
        raise ScoreFormatError(f"{len(data) - offset} unexpected bytes at the end")

    return songs


def read_scoredata(path: Path) -> dict[str, SongScores]:
    return parse_scoredata(Path(path).read_bytes())
