"""Finds the player's songs on disk: title ("Artist - Name"), where the song is, and its chart checksums.

Titles are built exactly like tools/Build Song List.bat and tools/build_song_list.py build them, so the names in a
YAML match. scoredata.bin identifies songs by the MD5 of the chart file, so each song keeps the MD5s of its
notes.chart / notes.mid.
"""
from __future__ import annotations

import hashlib
import os
import re
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

TAG_RE = re.compile(r"<[^<>]*>")
CHART_NAMES = ("notes.chart", "notes.mid")


@dataclass
class LibrarySong:
    title: str
    path: Path  # song folder, or the .sng file
    _checksums: set[str] | None = field(default=None, repr=False)

    @property
    def is_sng(self) -> bool:
        return self.path.is_file()

    @property
    def checksums(self) -> set[str]:
        """MD5s of the song's charts (and of the whole .sng), worked out the first time they're needed: reading them
        for a whole library is slow (a .sng is read in full), and only the seed's songs need them."""
        if self._checksums is None:
            self._checksums = song_checksums(self.path)
        return self._checksums

    @checksums.setter
    def checksums(self, value: set[str]) -> None:
        self._checksums = set(value)


def song_checksums(path: Path) -> set[str]:
    try:
        if path.is_file():
            data = path.read_bytes()
            _meta, charts = read_sng(path, data)
            return {hashlib.md5(c).hexdigest() for c in charts.values()} | {hashlib.md5(data).hexdigest()}

        lower = {f.name.lower(): f for f in path.iterdir() if f.is_file()}
        return {hashlib.md5(lower[c].read_bytes()).hexdigest() for c in CHART_NAMES if c in lower}
    except (OSError, ValueError, struct.error) as e:
        print(f"Couldn't read {path}: {e}", file=sys.stderr)
        return set()


def song_key(title: str) -> str:
    """How titles are compared: case and spacing don't matter."""
    return " ".join(title.split()).casefold()


def clean(text: str) -> str:
    return " ".join(TAG_RE.sub("", text).split())


def read_text(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")

    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def parse_ini(text: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    in_song = True

    for line in text.splitlines():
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


def make_title(meta: dict[str, str], fallback: str) -> str:
    artist = clean(meta.get("artist", ""))
    name = clean(meta.get("name", ""))

    if not name:
        guess_artist, sep, guess_name = fallback.partition(" - ")

        if sep:
            artist = artist or guess_artist.strip()
            name = guess_name.strip()
        else:
            name = fallback.strip()

    return f"{artist} - {name}" if artist else name


def read_sng_meta(path: Path) -> dict[str, str]:
    """Only the metadata of a .sng package: it's at the start, so only that much of the file is read."""
    with open(path, "rb") as f:
        head = f.read(42)

        if head[:6] != b"SNGPKG" or len(head) < 42:
            raise ValueError("not a .sng file")

        (length, _count) = struct.unpack_from("<QQ", head, 26)

        if length > 16 * 1024 * 1024:
            raise ValueError("metadata too large")

        data = head + f.read(length)

    meta, _charts = read_sng(path, data, charts=False)
    return meta


def read_sng(path: Path, data: bytes | None = None, charts: bool = True) -> tuple[dict[str, str], dict[str, bytes]]:
    """Metadata and chart files of a .sng package (SNGPKG). Unverified against Clone Hero's own checksums."""
    data = path.read_bytes() if data is None else data

    if data[:6] != b"SNGPKG":
        raise ValueError("not a .sng file")

    mask = data[10:26]
    _length, count = struct.unpack_from("<QQ", data, 26)
    offset = 42
    meta: dict[str, str] = {}

    for _ in range(count):
        (klen,) = struct.unpack_from("<i", data, offset)
        key = data[offset + 4:offset + 4 + klen].decode("utf-8", "replace")
        offset += 4 + klen
        (vlen,) = struct.unpack_from("<i", data, offset)
        value = data[offset + 4:offset + 4 + vlen].decode("utf-8", "replace")
        offset += 4 + vlen
        meta.setdefault(key.strip().lower(), value.strip())

    if not charts:
        return meta, {}

    _length, count = struct.unpack_from("<QQ", data, offset)
    offset += 16
    files: dict[str, bytes] = {}

    for _ in range(count):
        nlen = data[offset]
        name = data[offset + 1:offset + 1 + nlen].decode("utf-8", "replace")
        offset += 1 + nlen
        size, start = struct.unpack_from("<QQ", data, offset)
        offset += 16

        if name.lower() in CHART_NAMES:
            files[name.lower()] = unmask(data[start:start + size], mask)

    return meta, files


def unmask(raw: bytes, mask: bytes) -> bytes:
    """A .sng file's bytes: each one XORed with mask[i % 16] ^ (i % 256), which repeats every 256 bytes. Done on
    whole numbers at a time (much faster than byte by byte in Python)."""
    key = bytes(mask[i & 15] ^ (i & 0xFF) for i in range(256))
    full = key * (len(raw) // 256 + 1)
    return (int.from_bytes(raw, "little") ^ int.from_bytes(full[:len(raw)], "little")).to_bytes(len(raw), "little")


def scan_library(roots: list[Path], skip: Path | None = None) -> dict[str, LibrarySong]:
    """Every song under the roots, by song_key(title). The first one found wins on duplicate titles. Only titles are
    read here: checksums when first asked for (LibrarySong.checksums)."""
    songs: dict[str, LibrarySong] = {}
    skip = skip.resolve() if skip else None

    for root in roots:
        if not root.is_dir():
            continue

        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            here = Path(dirpath)

            if skip and here.name.lower() == skip.name.lower() and here.resolve() == skip:
                dirnames.clear()
                continue

            lower = {f.lower(): f for f in filenames}

            try:
                if "song.ini" in lower:
                    meta = parse_ini(read_text((here / lower["song.ini"]).read_bytes()))
                    song = LibrarySong(make_title(meta, here.name), here)
                    songs.setdefault(song_key(song.title), song)

                for f in filenames:
                    if f.lower().endswith(".sng"):
                        path = here / f
                        song = LibrarySong(make_title(read_sng_meta(path), path.stem), path)
                        songs.setdefault(song_key(song.title), song)
            except (OSError, ValueError, struct.error) as e:
                print(f"Couldn't read {here}: {e}", file=sys.stderr)

    return songs


# ---- Clone Hero's folders ----

def documents_dir() -> Path:
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)  # CSIDL_PERSONAL

            if buf.value:
                return Path(buf.value)
        except Exception:
            pass

    return Path.home() / "Documents"


def default_game_dir() -> Path:
    """Documents/Clone Hero: settings.ini and the default Songs folder."""
    return documents_dir() / "Clone Hero"


def default_data_dir() -> Path:
    """Where scoredata.bin lives."""
    if sys.platform == "win32":
        return Path(os.environ.get("USERPROFILE", Path.home())) / "AppData" / "LocalLow" / "srylain Inc_" / "Clone Hero"

    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "com.srylain.CloneHero"

    return Path.home() / ".config" / "unity3d" / "srylain Inc_" / "Clone Hero"


def read_song_dirs(settings_ini: Path) -> list[Path]:
    """The song folders set in Clone Hero's settings.ini ([directories] path0, path1, ...)."""
    if not settings_ini.is_file():
        return []

    dirs: list[Path] = []
    section = ""

    for line in read_text(settings_ini.read_bytes()).splitlines():
        line = line.strip()

        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
        elif section == "directories" and "=" in line:
            key, _, value = line.partition("=")

            if re.fullmatch(r"path\d+", key.strip().lower()) and value.strip():
                dirs.append(Path(value.strip()))

    return dirs


def write_song_dirs(settings_ini: Path, dirs: list[Path]) -> None:
    """Replaces the [directories] section of settings.ini. Clone Hero must be closed, or it overwrites this."""
    lines = read_text(settings_ini.read_bytes()).splitlines() if settings_ini.is_file() else []
    out: list[str] = []
    section = ""
    written = False
    new = [f"path{i} = {d}" for i, d in enumerate(dirs)] or ["path0 = "]

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            out.append(line)

            if section == "directories":
                out += new
                written = True

            continue

        if section == "directories" and re.match(r"\s*path\d+\s*=", line, re.I):
            continue

        out.append(line)

    if not written:
        out += ["", "[directories]", *new]

    settings_ini.write_text("\n".join(out) + "\n", encoding="utf-8")


def link_song(song: LibrarySong, link: Path) -> None:
    """Makes song visible at link without copying it: a junction for folders (no admin rights needed on Windows),
    a hard link (or a copy, across drives) for .sng files."""
    if song.is_sng:
        try:
            os.link(song.path, link)
        except OSError:
            import shutil

            shutil.copy2(song.path, link)
    elif sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(song.path.resolve()), str(link))
    else:
        os.symlink(song.path.resolve(), link, target_is_directory=True)


def unlink_song(link: Path) -> None:
    """Removes a link made by link_song, never the song it points to."""
    if is_junction(link):  # also when broken (its target moved): never follows it
        os.rmdir(link)
    elif link.is_symlink():
        link.unlink()
    elif link.is_file():
        link.unlink()


def is_junction(path: Path) -> bool:
    try:
        return bool(os.lstat(path).st_file_attributes & 0x400) and not path.is_symlink()  # REPARSE_POINT
    except (AttributeError, OSError):
        return False


def links_to(link: Path, target: Path) -> bool:
    """Whether a link made by link_song still leads to target."""
    try:
        if link.is_file():
            return link.exists()  # hard link or copy: always fine

        return os.path.normcase(os.path.realpath(link)) == os.path.normcase(os.path.realpath(target))
    except OSError:
        return False


def read_ini_value(ini: Path, section: str, key: str) -> str | None:
    if not ini.is_file():
        return None

    current = ""

    for line in read_text(ini.read_bytes()).splitlines():
        stripped = line.strip()

        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1].strip().lower()
        elif current == section and "=" in stripped:
            k, _, v = stripped.partition("=")

            if k.strip().lower() == key:
                return v.strip()

    return None


def write_ini_value(ini: Path, section: str, key: str, value: str) -> None:
    """Sets one key, adding it (and its section) if missing. Clone Hero must be closed, or it overwrites this."""
    lines = read_text(ini.read_bytes()).splitlines() if ini.is_file() else []
    out: list[str] = []
    current = ""
    done = False

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("[") and stripped.endswith("]"):
            if current == section and not done:
                out.append(f"{key} = {value}")
                done = True

            current = stripped[1:-1].strip().lower()
        elif current == section and "=" in stripped and stripped.partition("=")[0].strip().lower() == key:
            if not done:
                out.append(f"{key} = {value}")
                done = True
            continue

        out.append(line)

    if not done:
        if current != section:
            out += ["", f"[{section}]"]
        out.append(f"{key} = {value}")

    ini.write_text("\n".join(out) + "\n", encoding="utf-8")
