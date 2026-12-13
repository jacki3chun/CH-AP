# CH-AP: Clone Hero for Archipelago

An [Archipelago](https://archipelago.gg) world for [Clone Hero](https://clonehero.net). You pick your own songs;
songs are items, and clearing them, earning stars, accuracy and full combos sends checks.

- `apworld/clone_hero` – the world and the Clone Hero Client (checks results against the game's report, keeps the slot's scores on the server, shows only unlocked songs)
- `mod/CloneHeroAP` – optional BepInEx mod: unlocked songs show up in the game by themselves, plus in-game notifications
- `tools/Clone Hero AP Setup.bat` – installs/updates/removes the apworld and the mod (double-click, Windows)
- `tools/Build Song List.bat` – pick your songs and options in a window, saves your player YAML
- `lab/` – notes and tools from reverse-engineering the mod's hooks

Player guide: [apworld/clone_hero/docs/setup_en.md](apworld/clone_hero/docs/setup_en.md).

## Building

- `python tools/build_apworld.py` → `dist/clone_hero.apworld`
- `python tools/build_release.py` → `dist/CloneHeroArchipelago-<version>.zip` (needs the .NET SDK, a Clone Hero
  with BepInEx started once for the mod's references, and the BepInEx zip in `vendor/`: the script says where to get it)

Tests: `test/setup/*.ps1` (setup and song list tools), `python test/unit/test_playreport.py` (song result cross-check), `python test/unit/test_gui.py` (tracker panel).

Status: release candidate; every instrument (guitar and drums confirmed in play), made for Clone Hero v1.1.0.6169 (the setup won't install it on older versions).

## License

MIT (see [LICENSE](LICENSE)). BepInEx is © its authors, LGPL-2.1 (`vendor/BepInEx-LICENSE.txt`); release zips
include it unmodified.
