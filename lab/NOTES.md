# Mod feasibility spike (2026-12-07)

Target: Clone Hero v1.1.0.6161 (Unity 2022.3.62f2, IL2CPP, metadata v31, Beebyte obfuscator).
Lab copy: `lab/CloneHero` (the GitHub release zip). It runs in **portable mode**: data in `PlayerData/` (settings,
Songs) and `GameData/` (scores), so it never touches the real install.

## Works
- BepInEx 6.0.0-be.793 (IL2CPP, win-x64) loads; interop assemblies generate in `BepInEx/interop`. Game code is in
  `CloneHero.dll` and `StrikeCore.dll`. Type names are readable (SongScan, SongPathsManager, EndOfSong, ...);
  member names are obfuscated and show up as Il2CppInterop's signature-based names.
- Harmony hooks on game methods work (all 22 SongScan methods patched).
- Injected MonoBehaviours work (ClassInjector via `AddComponent<T>`), with Update() polling a flag file.
- **Song rescan:** `SongScan.Method_Public_IEnumerator_Boolean_0(bool fullScan)` is the scan coroutine: the game
  calls it with false at startup (load cache) and true from Settings > General > Scan Songs. Starting it from a
  plugin (`StartCoroutine(scan.Method_Public_IEnumerator_Boolean_0(true))`) rescans and the song list updates.
  The SongScan instance is captured from a Harmony prefix on that method when the game first calls it.

## Doesn't work / watch out
- Il2CppInterop's `XrefScanner.XrefScan` crashes the game natively (any method): don't use it. Method pointers
  and code bytes are readable, so a custom scanner (Iced is in BepInEx/core) is possible if needed.
- Reading string literals referenced by a method before it has run crashes (they're lazily initialized).
- `Object.FindObjectOfType<T>` is stripped from this build ("Method unstripping failed").
- Obfuscated names are regenerated every build (~4,100 changed between 6142 and 6161), and Il2CppInterop's
  generated names (Method_Public_IEnumerator_Boolean_0) can shift when signatures change. The mod should find its
  targets by type + signature (+ behaviour), and be re-checked with the probe on each Clone Hero update.
- Leaderboards use session validation and replay upload; the mod must not touch them, and should keep AP play
  off the leaderboards.

## Tools
- `tools/dump`: dumps an interop assembly's types/fields/methods to text (Mono.Cecil).
- `tools/probe`: the spike plugin (`dotnet build -c Release` deploys to the lab's BepInEx/plugins).

## Gameplay hooks for traps / gifts / DeathLink (2026-12-07, probe in lab/tools/probe, v0.8)

Hooking every method of the per-frame classes (HighwayScroll, BasePlayer, DrumsPlayer, ...) crashes the game at
startup; GameManager / PauseMenu / EndOfSong / Countdown are safe to hook.

- State: `GameManager.field_Private_Static_GameManager_0` (null outside gameplay); `songLoaded`, `isSongPlaying`,
  `isPaused`, `isSongOver`, `songTime`, `songLength`, `playerObjects[]` (BasePlayer; drums = DrumsPlayer).
- Window focus loss pauses the game (`OnApplicationFocus(false)` -> pause menu).
- Fail: `isSongOver` becomes true while health is ~0 (`GameManager.Method_Public_Void_3` runs twice, Countdown
  methods too); a fail shows the same end screen as a finished song.
- Health (rock meter): `player.engine.field_Protected_Single_0` (0..~1, writable; it keeps working after a change).
  `player.engine` is `ObjectPublicAbstractDoBoDoInBoObDoInSiBoUnique` in StrikeCore.dll (reference it). Notes hit
  counter: engine `field_Public_Int32_1` / `_5` / `_6` (all equal while hitting everything), score `prop_Int32_2`.
- Restart (works, = pause menu Restart): `gm.Method_Public_Void_Boolean_PDM_0(true)` then
  `SceneManager.LoadScene(SceneManager.GetActiveScene().name)`. (`(false)` is the quit path.)
- Hyperspeed (works, looks right only when all three change together; all 7 by default here):
  `DrumsNoteRenderer.noteSpeed`, `player.highwayScroll.field_Private_Single_1` (texture scroll, rate = value/6),
  `player.beatRenderer.field_Private_Single_0` (beat lines). The note renderer: walk the hierarchy from
  `player.transform.root` with `GetComponent(Il2CppType.Of<DrumsNoteRenderer>())`: `GetComponentInChildren<T>` is
  stripped. `noteZPosFarLimit` (7.87) = where notes appear (short-highway trap candidate, not yet confirmed).
- Audio: Clone Hero uses BASS (`Clone Hero_Data/Plugins/x86_64/bass.dll`). `BASS_SetConfig(5 = GVOL_STREAM, 0..10000)`
  mutes the song stems (player's level was 3400: save it and restore exactly; always fade, ~1.5 s smoothstep, the user
  found jumps painful in headphones); `4 = GVOL_SAMPLE` affects the other sounds.
- Earthquake: moving `player.mainCamera.transform.localPosition` randomly (0.15 units every frame) works but felt
  too shaky: use a smaller, smooth (Perlin) sway with ease in/out.
- Short highway: changing `noteZPosFarLimit` mid-song shows nothing noticeable (probably read when notes spawn).
- Hyperspeed ramp: easing all three values over 2 s (smoothstep) instead of jumping; the user asked for gradual changes.
- Not working: `BrutalFader.isBrutalMode = true` alone shows nothing. Star power value not found yet (`SPBar.field_Private_Single_0` = -1).
- Highway far end on screen: project `player.highwayScroll.field_Private_SpriteRenderer_0.bounds` corners with
  `player.mainCamera.WorldToScreenPoint` (y 838 of 1440 here); the mod puts notifications 60 px above it.

### Note counters (engine, same on guitar and drums)

- `engine.field_Public_Int32_6`: notes hit. `engine.field_Protected_Int32_1`: notes in the chart (a chord is one).
- Results-screen accuracy = hits * 100 / notes, truncated (31/40 showed 77%).
- Checked on guitar with singles, chords, sustains, HOPOs, taps, open notes and a solo: each counts as one note (31/38 showed 81%).
- `engine.field_Public_Int32_10` counts misses *and* overstrums: it can exceed the note count, don't use it for accuracy.
- `engine.field_Public_Int32_1` is the current streak.
- No Fail on: `player.healthContainer` is inactive. Song title: `gm.song.field_Public_String_0` (name), `_1` (artist).
