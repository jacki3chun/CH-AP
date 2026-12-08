#!/usr/bin/env python3
"""Build the Clone Hero song list for an Archipelago player YAML from a Songs folder.

Scans a folder (recursively) for Clone Hero songs, either folders with a song.ini or
.sng packages, and writes a player YAML whose song_list names every song found.
The generator never needs the song files: the list is just "Artist - Name" strings,
which the CH Client matches against the local library during play.

Examples:
    python build_song_list.py "C:/Users/me/Documents/Clone Hero/Songs"
    python build_song_list.py Songs --instrument drums --min-intensity 3 -o CloneHero.yaml
    python build_song_list.py Songs --list            # print the songs found, no YAML

Standard library only, so it runs anywhere Python 3.8+ is installed.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

GAME_NAME = "Clone Hero"

# Instrument option value -> song.ini difficulty key ("intensity", -1 = no chart).
INSTRUMENT_KEYS = {
    "guitar": "diff_guitar",
    "bass": "diff_bass",
    "rhythm": "diff_rhythm",
    "coop": "diff_guitar_coop",
    "keys": "diff_keys",
    "drums": "diff_drums",
    "guitarghl": "diff_guitarghl",
    "bassghl": "diff_bassghl",
}

TAG_RE = re.compile(r"<[^<>]*>")  # Clone Hero rich-text tags, e.g. <color=#ff0000>


@dataclass
class Song:
    artist: str
    name: str
    path: Path
    meta: dict = field(default_factory=dict)

    @property
    def title(self) -> str:
        return f"{self.artist} - {self.name}" if self.artist else self.name

    def intensity(self, instrument: str) -> int | None:
        """Chart difficulty for the instrument: -1 means no chart, None means unknown."""
        raw = self.meta.get(INSTRUMENT_KEYS[instrument])
        if raw is None:
            return None
        try:
            return int(float(raw))
        except ValueError:
            return None


def clean(text: str) -> str:
    return " ".join(TAG_RE.sub("", text).split())


def read_text(path: Path) -> str:
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")  # older charts are often Windows-1252


def parse_ini(path: Path) -> dict:
    """Tolerant song.ini reader: keys of the [song] section, lowercased."""
    meta: dict[str, str] = {}
    in_song = True  # some files omit the section header
    for line in read_text(path).splitlines():
        line = line.strip()
        if not line or line[0] in ";#":
            continue
        if line.startswith("[") and line.endswith("]"):
            in_song = line[1:-1].strip().lower() == "song"
            continue
        if in_song and "=" in line:
            key, _, value = line.partition("=")
            meta.setdefault(key.strip().lower(), value.strip())
    return meta


def parse_sng(path: Path) -> dict:
    """Metadata of a .sng package (SNGPKG format; only the metadata block is read)."""
    with path.open("rb") as f:
        header = f.read(6 + 4 + 16 + 8 + 8)
        if len(header) < 42 or header[:6] != b"SNGPKG":
            raise ValueError("not a .sng file")
        _length, count = struct.unpack_from("<QQ", header, 26)
        meta: dict[str, str] = {}
        for _ in range(count):
            (klen,) = struct.unpack("<i", f.read(4))
            key = f.read(klen).decode("utf-8", "replace")
            (vlen,) = struct.unpack("<i", f.read(4))
            value = f.read(vlen).decode("utf-8", "replace")
            meta.setdefault(key.strip().lower(), value.strip())
    return meta


def song_from(meta: dict, path: Path, fallback: str) -> Song:
    artist = clean(meta.get("artist", ""))
    name = clean(meta.get("name", ""))
    if not name:  # fall back on the "Artist - Name" folder/file naming convention
        guess_artist, sep, guess_name = fallback.partition(" - ")
        artist, name = (artist or guess_artist.strip(), guess_name.strip()) if sep else (artist, fallback.strip())
    return Song(artist, name, path, meta)


def scan(root: Path) -> tuple[list[Song], list[str]]:
    songs: list[Song] = []
    problems: list[str] = []
    for ini in sorted(root.rglob("*")):
        try:
            if ini.is_file() and ini.name.lower() == "song.ini":
                songs.append(song_from(parse_ini(ini), ini.parent, ini.parent.name))
            elif ini.is_file() and ini.suffix.lower() == ".sng":
                songs.append(song_from(parse_sng(ini), ini, ini.stem))
        except (OSError, ValueError, struct.error) as e:
            problems.append(f"{ini}: {e}")
    return songs, problems


def select(songs: list[Song], args) -> tuple[list[Song], list[str]]:
    kept: dict[str, Song] = {}
    skipped: list[str] = []
    for song in songs:
        if args.instrument:
            level = song.intensity(args.instrument)
            if level is not None and level < 0:
                skipped.append(f"{song.title}: no {args.instrument} chart")
                continue
            if level is None and args.strict:
                skipped.append(f"{song.title}: {args.instrument} chart unknown")
                continue
            if args.min_intensity is not None and (level is None or level < args.min_intensity):
                skipped.append(f"{song.title}: {args.instrument} intensity {level} < {args.min_intensity}")
                continue
            if args.max_intensity is not None and level is not None and level > args.max_intensity:
                skipped.append(f"{song.title}: {args.instrument} intensity {level} > {args.max_intensity}")
                continue
        key = song.title.casefold()
        if key in kept:
            skipped.append(f"{song.title}: duplicate of {kept[key].path}")
            continue
        kept[key] = song
    return sorted(kept.values(), key=lambda s: s.title.casefold()), skipped


def quote(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)  # a JSON string is a valid YAML double-quoted scalar


def render_yaml(songs: list[Song], args) -> str:
    lines = [
        f"# {GAME_NAME} player settings, built by tools/build_song_list.py from:",
        f"#   {args.songs.resolve()}",
        f"# {len(songs)} songs. Remove any you don't want; names must match \"Artist - Name\" in your library.",
        "",
        f"name: {args.player}",
        f"game: {GAME_NAME}",
        "",
        f"{GAME_NAME}:",
    ]
    if args.instrument == "drums":
        lines.append("  instrument: drums")
    lines.append("  song_list:")
    lines += [f"    - {quote(s.title)}" for s in songs]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("songs", type=Path, help="Clone Hero Songs folder (scanned recursively)")
    p.add_argument("-o", "--output", type=Path, help="write the YAML here (default: print it)")
    p.add_argument("--player", default="Player{number}", help="slot name for the YAML (default: %(default)s)")
    p.add_argument("--instrument", choices=sorted(INSTRUMENT_KEYS), default="drums",
                   help="keep only songs charted for it (default: %(default)s, the only one the apworld supports)")
    p.add_argument("--min-intensity", type=int, help="with --instrument: lowest chart difficulty (0-6) to keep")
    p.add_argument("--max-intensity", type=int, help="with --instrument: highest chart difficulty (0-6) to keep")
    p.add_argument("--strict", action="store_true", help="with --instrument: drop songs whose chart is unknown")
    p.add_argument("--list", action="store_true", help="just list the songs found")
    p.add_argument("-v", "--verbose", action="store_true", help="explain every skipped song")
    args = p.parse_args(argv)

    if not args.songs.is_dir():
        p.error(f"not a folder: {args.songs}")
    if (args.min_intensity is not None or args.max_intensity is not None or args.strict) and not args.instrument:
        p.error("--min-intensity, --max-intensity and --strict need --instrument")

    found, problems = scan(args.songs)
    songs, skipped = select(found, args)

    if args.list:
        for s in songs:
            extra = f"  [{args.instrument} {s.intensity(args.instrument)}]" if args.instrument else ""
            print(f"{s.title}{extra}")
    else:
        text = render_yaml(songs, args)
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)

    print(f"{len(found)} songs found, {len(songs)} kept, {len(skipped)} skipped.", file=sys.stderr)
    for line in (skipped if args.verbose else []) + problems:
        print(f"  {line}", file=sys.stderr)
    return 0 if songs else 1


if __name__ == "__main__":
    sys.exit(main())
