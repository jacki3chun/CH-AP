# Clone Hero Setup Guide

## What you need
- [Clone Hero](https://clonehero.net/) v1.0 or newer, with your songs.
- [Archipelago](https://archipelago.gg/) 0.6.4 or newer.
- The Clone Hero Archipelago download (`CloneHeroArchipelago-<version>.zip`). Unzip it anywhere.

## Installing
Double-click **Clone Hero AP Setup.bat** from the download:
- **Archipelago**: click *Install apworld*. It finds Archipelago by itself (or use *Browse*).
- **Clone Hero**: pick your Clone Hero (installs from the Clone Hero Launcher are listed; *Browse* for others), close
  the game, and click *Install* under **Mod**. The mod is needed to play: it shows Clone Hero only your unlocked
  songs (new ones appear without a rescan), and plays notifications, traps, gifts and DeathLink in the game.
  It needs Clone Hero v1.1.0.6169 or newer: update older versions with the Clone Hero Launcher.
- **More than one Clone Hero on your PC?** Install the mod into the one you actually start. An old standalone copy
  (for example in `C:\Program Files\Clone Hero`) is easy to pick by mistake: the setup lists each copy with its
  version, so check it shows the one from the Clone Hero Launcher. If you don't play the old copy anymore, deleting
  it avoids the mix-up (your songs and scores are in Documents and AppData, not in the game folder).
- The first start of Clone Hero after installing the mod takes a minute or two (and needs internet) while BepInEx,
  the mod loader, sets itself up.

To update, download the new zip and run its setup. *Turn off* starts Clone Hero without mods; *Uninstall* removes
only what the setup added, never your game, songs or scores. Some antivirus programs flag BepInEx's `winhttp.dll`:
it's the loader that starts the mod inside the game.

The mod is made for Clone Hero v1.1.0.6169 (the setup says whether yours is) and won't install on older versions. On
a newer version it may not load, but it won't harm the game. `/mod` in the client shows whether the mod is running: if it isn't, Clone
Hero shows your whole library instead of only your unlocked songs.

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
- **Gifts** (`gift_chance`, `gift_types`): Health Boost fills your rock meter. A Combo Shield waits until a combo of
  10 or more notes breaks, then puts it back (the miss still counts, so no full combo). A Score Bonus makes every point
  of your next finished song count 25% more, so higher stars get easier. A Clear Token is spent in the client:
  `/clear <song>` sends an unlocked song's Clear check without playing it (`/clear` alone lists your tokens and songs).
  Unused Combo Shields and Score Bonuses are lost when you close the game.
- **Song Hints** (`hint_chance`): each one shows where one of your songs is in the multiworld (a free hint everyone
  can see); once every song is found, it shows a Setlist Piece instead.
- **Applause** is the plain filler item: the crowd cheers, nothing else.
- **DeathLink** (`death_link`, `death_link_amnesty`): failing a song sends a death to everyone else with DeathLink
  (after the forgiven fails, if any), and when someone else dies, the song you're playing restarts.
- **No Fail:** with No Fail off, finishing a song clears it. With No Fail on, the song always plays to the end, and
  finishing under `clear_minimum_accuracy` (85% by default) counts as a fail: no Clear check, and a DeathLink. Without
  the mod the client can't tell the two apart, so every clear needs that accuracy.

**Your own sounds:** put files in `%LOCALAPPDATA%\CloneHeroAP\sounds` (`.wav`, `.mp3` or `.ogg`) to replace the
built-in ones: `fart.mp3` (or `fart1.wav`, `fart2.wav`... picked at random) for Fart Drums, `silly.mp3` for Silly
Song. Quiet lead-ins are skipped. Restart Clone Hero after adding them.

## Playing
1. Open the Archipelago Launcher, start **Clone Hero Client** and connect to the room. Start Clone Hero (with the
   mod) before or after: either order works.
2. Clone Hero keeps your library as it is: the mod hides every song except this slot's unlocked ones, in the game's
   memory, so connecting, unlocking and leaving need no rescan. Your songs must be in Clone Hero's song folders
   (Settings > General > Song Folders), where Clone Hero finds them. Your `settings.ini` and `Songs` folder are
   never changed. Nothing changes during a song; if the song list is open when a song unlocks, it shows up once you
   leave the list.
3. When a song ends, the client checks the result with the game's own report and sends the checks. Like a story
   mode, the song list shows only the scores you made in this slot: they're kept on the Archipelago server, so they
   come back after restarting Clone Hero or on another PC. Your own scores are untouched: while your Archipelago
   songs show, Clone Hero doesn't save scores to its own files, and they all come back when you leave.
4. `/disconnect` or closing the client brings your whole library and your own scores back right away. A dropped
   connection changes nothing; if you finish a song before it's back, the client counts it once it reconnects (only
   the last song: the game only reports its last play).

The client reads your song library when it starts and connects; with thousands of songs this takes a little while
(the client says when it's done). If it doesn't find your songs, point it at Clone Hero's song folder with
`/library <folder>`. A song the game doesn't have (outside its song folders) is reported in the client.

Client commands: `/songs` (which real song each slot is), `/missing`, `/goal`, `/clear`, `/folders`, `/library`, `/rescan`.

Only plays made while connected to your slot count, so **Existing Scores** has no effect with the mod on Clone Hero
v1.1.0.6169: your scores from before the seed never send checks. (Without the mod, with **ignore**, the default, the
client remembers your scores the first time you connect, and a song you've played before needs a new best for its
star, accuracy and full combo checks.)
