# Clone Hero Setup Guide

## What you need
- [Clone Hero](https://clonehero.net/) v1.0 or newer, with your songs.
- [Archipelago](https://archipelago.gg/) 0.6.4 or newer.
- The Clone Hero Archipelago download (`CloneHeroArchipelago-<version>.zip`). Unzip it anywhere.

## Installing
Double-click **Clone Hero AP Setup.bat** from the download:
- **Archipelago**: click *Install apworld*. It finds Archipelago by itself (or use *Browse*).
- **Clone Hero**: pick your Clone Hero (installs from the Clone Hero Launcher are listed; *Browse* for others), close
  the game, and click *Install* under **Mod**. The mod is optional but recommended: with it, unlocked songs show up in
  the game by themselves and you get notifications in the game. Without it, you rescan songs yourself
  (Settings > General > Scan Songs) after unlocks.
- The first start of Clone Hero after installing the mod takes a minute or two (and needs internet) while BepInEx,
  the mod loader, sets itself up.

To update, download the new zip and run its setup. *Turn off* starts Clone Hero without mods; *Uninstall* removes
only what the setup added, never your game, songs or scores. Some antivirus programs flag BepInEx's `winhttp.dll`:
it's the loader that starts the mod inside the game.

The mod is tested with Clone Hero v1.1.0.6161 (the setup says whether yours is). On another version it may not load,
but it won't harm the game: the client then falls back to manual rescans. `/mod` in the client shows whether the mod
is running.

## Making your YAML
1. Double-click `Build Song List.bat` from the download. It finds the songs in Clone Hero's song folders, the
   `songs` folder next to it, or any folder you add with *Add folder*.
2. Tick the songs you want (search, the drums difficulty filter and *Select shown* help), set your slot name and
   the options, and click *Save*. It writes `Player.yaml` next to it (*Save as* picks another name or place). Every
   other option is in the file too, with a short explanation, if you want to edit it by hand.
3. Give the file to your host. Opening the builder again loads the file you saved last.

Song names in the YAML must match "Artist - Name" as your library shows them: that is how the client finds them.

## How it plays
Songs are numbered slots ("Song 1", "Song 2", ...): the client shows which real song each slot is.
You start with a few songs unlocked; clearing them, reaching star counts, accuracy or full combos on the chosen
instrument and difficulty sends checks. Other players find your other songs.

Pick your instrument with `instrument`: guitar, bass, rhythm, coop, keys, drums (every drums mode counts) or the
6-fret parts (guitarghl, bassghl, rhythmghl, coopghl). Scores only count on that instrument.

## Traps, gifts and DeathLink
These need the mod (see Installing). Traps and gifts that arrive outside a song wait for the next one; the corner
badge in the game lists what's active and what's waiting.

- **Traps** (`trap_chance`, `trap_types`, `trap_duration`): Hyperspeed (notes and highway speed up), Mute (the song
  fades out), Health Drain (your rock meter drops; it can't fail you by itself), Mirror (the highway flips left to
  right, your drums don't), Fart Drums (every note you hit makes a noise), Silly Song (a silly tune replaces the song).
  Volume changes always fade, and nothing ever plays louder than your own song volume.
- **Gifts** (`gift_chance`, `gift_types`): Health Boost fills your rock meter. A Clear Token is spent in the client:
  `/clear <song>` sends an unlocked song's Clear check without playing it (`/clear` alone lists your tokens and songs).
- **DeathLink** (`death_link`, `death_link_amnesty`): failing a song sends a death to everyone else with DeathLink
  (after the forgiven fails, if any), and when someone else dies, the song you're playing restarts.
- **No Fail:** with No Fail off, finishing a song clears it. With No Fail on, the song always plays to the end, and
  finishing under `clear_minimum_accuracy` (85% by default) counts as a fail: no Clear check, and a DeathLink. Without
  the mod the client can't tell the two apart, so every clear needs that accuracy.

**Your own sounds:** put files in `%LOCALAPPDATA%\CloneHeroAP\sounds` (`.wav`, `.mp3` or `.ogg`) to replace the
built-in ones: `fart.mp3` (or `fart1.wav`, `fart2.wav`... picked at random) for Fart Drums, `silly.mp3` for Silly
Song. Quiet lead-ins are skipped. Restart Clone Hero after adding them.

## Playing
1. Close Clone Hero. Open the Archipelago Launcher, start **Clone Hero Client** and connect to the room.
2. The client switches Clone Hero to your Archipelago songs by itself: unlocked songs are linked (not copied) into
   `Documents\Clone Hero\Archipelago Songs`, and since Clone Hero always reads `Documents\Clone Hero\Songs`, that
   folder is renamed to `Songs (hidden by Archipelago)` while you play. Nothing is copied or deleted.
3. Start Clone Hero and play. Each time songs unlock, rescan songs in Clone Hero (Settings > General > Scan Songs).
4. Results are read from Clone Hero's score file when a song ends, and checks are sent automatically.
5. `/disconnect` or closing the client puts everything back. If Clone Hero is still open then, it's put back as soon
   as Clone Hero closes. A dropped connection changes nothing. If anything is interrupted, opening the client again
   puts things back.

If the client doesn't find your songs, point it at their folder with `/library <folder>`.

Client commands: `/songs` (which real song each slot is), `/missing`, `/goal`, `/clear`, `/folders`, `/library`, `/rescan`,
`/use_ap_folder` and `/restore_folders` (do the switch by hand).

With **Existing Scores: ignore** (the default), the client remembers your scores the first time you connect. A song
you've played before needs a new best on your instrument at the chosen difficulty for star, accuracy and full combo checks;
any new play of it is enough for its Clear check.
