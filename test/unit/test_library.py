"""Checks library.scan_library: titles from song.ini and from a .sng's header, checksums only when asked for.
Run: python test/unit/test_library.py (no Archipelago needed)."""
import hashlib
import importlib.util
import os
import struct
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "apworld" / "clone_hero"
package = types.ModuleType("clone_hero"); package.__path__ = [str(ROOT)]; sys.modules["clone_hero"] = package
spec = importlib.util.spec_from_file_location("clone_hero.library", ROOT / "library.py")
library = importlib.util.module_from_spec(spec); sys.modules[spec.name] = library; spec.loader.exec_module(library)

failures = 0
def check(name, ok):
    global failures
    print(("ok   " if ok else "FAIL ") + name); failures += not ok


def make_sng(meta: dict[str, str], files: dict[str, bytes], mask: bytes) -> bytes:
    """A .sng package as the SNGPKG format lays it out (files masked)."""
    m = b"".join(struct.pack("<i", len(k.encode())) + k.encode() + struct.pack("<i", len(v.encode())) + v.encode()
                 for k, v in meta.items())
    head = b"SNGPKG" + struct.pack("<I", 1) + mask + struct.pack("<QQ", len(m), len(meta)) + m
    index_entries = []
    names = list(files)
    index_size = 16 + sum(1 + len(n.encode()) + 16 for n in names)
    start = len(head) + index_size + 8
    blobs = b""
    for n in names:
        masked = bytes(b ^ mask[i & 15] ^ (i & 0xFF) for i, b in enumerate(files[n]))
        index_entries.append(bytes([len(n.encode())]) + n.encode() + struct.pack("<QQ", len(masked), start + len(blobs)))
        blobs += masked
    index = struct.pack("<QQ", index_size - 16, len(names)) + b"".join(index_entries)
    return head + index + struct.pack("<Q", len(blobs)) + blobs


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    folder = root / "Some Folder"
    folder.mkdir()
    (folder / "song.ini").write_text("[song]\nname = Folder Song\nartist = Band\n", encoding="utf-8")
    (folder / "notes.chart").write_bytes(b"chart data")
    chart = os.urandom(5000)
    sng = make_sng({"name": "Packed Song", "artist": "Other"}, {"notes.mid": chart, "song.ogg": os.urandom(20000)},
                   os.urandom(16))
    (root / "packed.sng").write_bytes(sng)

    songs = library.scan_library([root])
    folder_song = songs.get(library.song_key("Band - Folder Song"))
    packed = songs.get(library.song_key("Other - Packed Song"))
    check("titles found", folder_song is not None and packed is not None)
    check("no checksums read during the scan", folder_song._checksums is None and packed._checksums is None)
    check("folder song checksum", folder_song.checksums == {hashlib.md5(b"chart data").hexdigest()})
    check(".sng checksums: chart and whole file",
          packed.checksums == {hashlib.md5(chart).hexdigest(), hashlib.md5(sng).hexdigest()})
    check(".sng metadata alone", library.read_sng_meta(root / "packed.sng").get("name") == "Packed Song")

print("all passed" if not failures else f"{failures} failed")
sys.exit(1 if failures else 0)
