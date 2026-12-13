"""Builds the player download: dist/CloneHeroArchipelago-<version>.zip (and the same files in dist/release/).

    Clone Hero AP Setup.bat     install / update / uninstall the apworld and the mod
    Build Song List.bat         makes a YAML: pick songs and options in a window
    songs/                      optional: songs to list (it also finds Clone Hero's own song folders)
    README.txt
    LICENSE.txt                 MIT, for this project
    files/clone_hero.apworld
    files/CloneHeroAP.dll
    files/BepInEx-...zip        bundled BepInEx (LGPL-2.1, license next to it)
    files/BepInEx-LICENSE.txt

Needs the .NET SDK and a Clone Hero with BepInEx started once (lab/CloneHero by default, or GAME_DIR), for the
mod's references.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
OUT = DIST / "release"
MOD = ROOT / "mod" / "CloneHeroAP"
VENDOR = ROOT / "vendor"

# The BepInEx build the mod is tested with. Download it once into vendor/ (not kept in git); checked by hash.
BEPINEX_URL = ("https://builds.bepinex.dev/projects/bepinex_be/793/"
               "BepInEx-Unity.IL2CPP-win-x64-6.0.0-be.793%2Bdbc82f0.zip")
BEPINEX_FILE = "BepInEx-Unity.IL2CPP-win-x64-6.0.0-be.793.zip"
BEPINEX_SHA256 = "5b63d7d0e92a2448ccd13b738ff95ff1cc1026c6d718555d4df8e6c824953ac4"

README = """Clone Hero Archipelago
======================

1. Double-click "Clone Hero AP Setup.bat".
   - Archipelago: click "Install apworld" (get Archipelago first from https://archipelago.gg).
   - Clone Hero: pick your Clone Hero, then click "Install" under Mod. The mod is needed to play: it shows the game
     only your unlocked songs and rescans by itself. It needs Clone Hero v1.1 or newer.
   Close Clone Hero before installing. The first start of Clone Hero after installing the mod takes a minute or two.
   More than one Clone Hero on your PC? Pick the one you actually start (usually the Clone Hero Launcher's), not an
   old standalone copy: the setup shows each one's version.

2. Make your options file: double-click "Build Song List.bat". It finds the songs in Clone Hero's song folders
   (or in the "songs" folder here, or any folder you add), lets you tick the ones to play and set the options, and
   saves "Player.yaml" next to it. Give that file to your host.

3. Play: open the Archipelago Launcher, start "Clone Hero Client" and connect.

To remove everything, use Uninstall in the setup. It only removes what it added: never your game, songs or scores.

The mod uses BepInEx (https://github.com/BepInEx/BepInEx), included unmodified under the LGPL-2.1
(files/BepInEx-LICENSE.txt).
"""


SONGS_NOTE = """Optional. Build Song List.bat lists the songs in this folder (song folders with a song.ini, or .sng
files, in any subfolders). If it's empty, it offers the songs in Clone Hero's own song folders instead, and you can
add any other folder in its window. You don't need to copy your songs here.
"""


def get_bepinex() -> Path:
    path = VENDOR / BEPINEX_FILE

    if not path.exists():
        sys.exit(f"BepInEx isn't in vendor/ yet (it's not kept in git). Download it from\n  {BEPINEX_URL}\n"
                 f"and save it as {path}")

    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != BEPINEX_SHA256:
        sys.exit(f"{path} has the wrong SHA-256 ({digest}): download it again.")

    return path


def crlf(text: str) -> bytes:
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")


def main() -> None:
    subprocess.run([sys.executable, str(ROOT / "tools" / "build_apworld.py")], check=True)

    env = dict(os.environ)
    build = ["dotnet", "build", str(MOD), "-c", "Release", "-v", "q", "-nologo", "-p:Deploy=false"]
    if env.get("GAME_DIR"):
        build.append(f"-p:GameDir={env['GAME_DIR']}")
    subprocess.run(build, check=True)
    dll = MOD / "bin" / "Release" / "net6.0" / "CloneHeroAP.dll"

    bepinex = get_bepinex()

    files = OUT / "files"
    files.mkdir(parents=True, exist_ok=True)

    # Empty it file by file (the folder itself may be open in Explorer)
    for path in sorted(OUT.rglob("*"), reverse=True):
        try:
            path.unlink() if path.is_file() else path.rmdir()
        except OSError as e:
            if path.is_file():
                sys.exit(f"Can't replace {path}: {e}. Close the setup if it's running from there.")
    files.mkdir(parents=True, exist_ok=True)

    for bat in ("Clone Hero AP Setup.bat", "Build Song List.bat"):
        (OUT / bat).write_bytes(crlf((ROOT / "tools" / bat).read_text(encoding="utf-8")))
    (OUT / "README.txt").write_bytes(crlf(README))
    (OUT / "LICENSE.txt").write_bytes(crlf((ROOT / "LICENSE").read_text(encoding="utf-8")))
    (OUT / "songs").mkdir(exist_ok=True)
    (OUT / "songs" / "Put songs here (optional).txt").write_bytes(crlf(SONGS_NOTE))
    shutil.copy2(DIST / "clone_hero.apworld", files)
    shutil.copy2(dll, files)
    shutil.copy2(bepinex, files)
    shutil.copy2(VENDOR / "BepInEx-LICENSE.txt", files)

    world = json.loads((ROOT / "apworld" / "clone_hero" / "archipelago.json").read_text(encoding="utf-8"))
    archive = DIST / f"CloneHeroArchipelago-{world['world_version']}.zip"

    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(OUT.rglob("*")):
            if path.is_file():
                z.write(path, Path("Clone Hero Archipelago") / path.relative_to(OUT))

    print(f"Wrote {archive} ({archive.stat().st_size // 1_000_000} MB)")


if __name__ == "__main__":
    main()
