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
