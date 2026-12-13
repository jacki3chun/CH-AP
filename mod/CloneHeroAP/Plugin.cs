using System.Reflection;
using BepInEx;
using BepInEx.Unity.IL2CPP;

namespace CloneHeroAP;

/// <summary>
/// Clone Hero side of the Archipelago integration. Talks to the Clone Hero Archipelago client through files in
/// %LOCALAPPDATA%/CloneHeroAP (see Bridge): the client asks for song rescans and in-game notifications.
/// </summary>
[BepInPlugin(Guid, "Clone Hero Archipelago", Version)]
public class Plugin : BasePlugin
{
    public const string Guid = "ap.clonehero";
    public const string Version = "1.0.2";

    internal static BepInEx.Logging.ManualLogSource L;
    internal static BadgeCorner BadgeCorner = BadgeCorner.BottomLeft;

    public override void Load()
    {
        L = Log;
        // Before the game reads its song cache (about when its first scene loads)
        try { Folders.CleanUpAtStart(Bridge.ReadClientStatus()?.SongsDir); }
        catch (Exception e) { Log.LogWarning($"Start-up clean-up: {e.Message}"); }

        if (!Game.Init())
            Log.LogError("Couldn't find Clone Hero's song scan: rescans won't work with this Clone Hero version.");

        BadgeCorner = Config.Bind("Display", "Badge", BadgeCorner.BottomLeft,
            "Where the small Archipelago label shows on screen (Hidden to turn it off).").Value;

        if (Hider.Supported)
        {
            try { ApScores.Patch(new HarmonyLib.Harmony(Guid)); }
            catch (Exception e) { Log.LogError($"Couldn't hook the game's score saving: {e.Message}"); }
        }

        AddComponent<Bridge>();
        Log.LogInfo($"Clone Hero Archipelago {Version} loaded. Mailbox: {Bridge.Dir}");
    }
}

/// <summary>Everything that touches Clone Hero's own (obfuscated) code, found by type and signature.</summary>
internal static class Game
{
    // Settings > General > Scan Songs runs SongScan's scan coroutine with fullScan = true. Which methods wrap it
    // changes between versions (v1.1.0.6169 starts it without going through any SongScan method we can hook), but
    // the coroutine itself is the same compiler-made class in every version: a nested IEnumerator with "__4__this"
    // (the SongScan) and "fullScan". A rescan makes one of those and starts it on the game's SongScan, as the game does.
    static readonly Type ScanRoutine = typeof(SongScan).GetNestedTypes()
        .FirstOrDefault(t => t.GetProperty("fullScan")?.PropertyType == typeof(bool)
                             && t.GetProperty("__4__this")?.PropertyType == typeof(SongScan)
                             && t.GetConstructor(new[] { typeof(int) }) != null);

    static SongScan scanner;
    static float nextLookup;

    internal static bool Init()
    {
        if (ScanRoutine == null) return false;
        Plugin.L.LogInfo($"Song scan routine: SongScan/{ScanRoutine.Name}");
        return true;
    }

    /// <summary>Clone Hero's song scanner (its SongScan component), or null before the game made it.</summary>
    internal static SongScan Scanner
    {
        get
        {
            if (scanner != null && !scanner.WasCollected) return scanner;
            scanner = null;
            if (UnityEngine.Time.unscaledTime < nextLookup) return null;
            nextLookup = UnityEngine.Time.unscaledTime + 1f;
            scanner = UnityEngine.Object.FindObjectOfType<SongScan>();
            if (scanner != null) Plugin.L.LogInfo("Found the song scanner");
            return scanner;
        }
    }

    internal static bool IsScanning => Scanner is { } s && s.isScanning;

    internal enum Blocker { None, NotReady, Scanning, InSong, SongList }

    /// <summary>Whether a rescan can start now: never during a song, and not while the song list is on screen
    /// (Quickplay), whose list would go stale under the player.</summary>
    internal static Blocker ScanBlocked()
    {
        var s = Scanner;
        if (s == null || GlobalVariables.instance == null) return Blocker.NotReady;
        if (s.isScanning) return Blocker.Scanning;
        var gm = GameManager.field_Private_Static_GameManager_0;
        if (gm != null && gm.gameObject.activeInHierarchy) return Blocker.InSong;
        var list = s.songSelect;
        if (list != null && list.gameObject.activeInHierarchy) return Blocker.SongList;
        return Blocker.None;
    }

    /// <summary>Starts a full song scan, like Settings > General > Scan Songs. False if it can't right now (the game
    /// hasn't made its scanner yet, or it's scanning already: its own startup load included).</summary>
    internal static bool Rescan()
    {
        var s = Scanner;
        if (s == null || ScanRoutine == null || s.isScanning) return false;

        var routine = Activator.CreateInstance(ScanRoutine, 0);
        ScanRoutine.GetProperty("__4__this")!.SetValue(routine, s);
        ScanRoutine.GetProperty("fullScan")!.SetValue(routine, true);
        s.StartCoroutine(((Il2CppInterop.Runtime.InteropTypes.Il2CppObjectBase)routine).Cast<Il2CppSystem.Collections.IEnumerator>());
        return true;
    }

    /// <summary>A font the game already uses, for our notifications.</summary>
    internal static TMPro.TMP_FontAsset Font =>
        Scanner != null && Scanner.mainText != null ? Scanner.mainText.font : TMPro.TMP_Settings.defaultFontAsset;

    /// <summary>The game's GameManager while a song is loaded (the gameplay screen), else null.</summary>
    internal static GameManager Song
    {
        get
        {
            var gm = GameManager.field_Private_Static_GameManager_0;
            return gm != null && gm.songLoaded ? gm : null;
        }
    }

    /// <summary>Screen height (pixels from the bottom) of the far end of the highest highway, or null.</summary>
    internal static float? HighwayTopY()
    {
        try
        {
            var gm = Song;
            if (gm == null || gm.playerObjects == null) return null;
            float? top = null;

            foreach (var player in gm.playerObjects)
            {
                var sprite = player?.highwayScroll?.field_Private_SpriteRenderer_0;
                var camera = player?.mainCamera;
                if (sprite == null || camera == null) continue;

                var b = sprite.bounds;
                for (int i = 0; i < 8; i++)
                {
                    var corner = new UnityEngine.Vector3(
                        (i & 1) == 0 ? b.min.x : b.max.x, (i & 2) == 0 ? b.min.y : b.max.y, (i & 4) == 0 ? b.min.z : b.max.z);
                    var point = camera.WorldToScreenPoint(corner);
                    if (point.z > 0 && (top == null || point.y > top)) top = point.y;
                }
            }

            return top;
        }
        catch (Exception e)
        {
            Plugin.L.LogDebug($"HighwayTopY: {e.Message}");
            return null;
        }
    }
}
