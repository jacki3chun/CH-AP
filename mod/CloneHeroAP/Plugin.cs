using System.Reflection;
using BepInEx;
using BepInEx.Unity.IL2CPP;
using HarmonyLib;

namespace CloneHeroAP;

/// <summary>
/// Clone Hero side of the Archipelago integration. Talks to the Clone Hero Archipelago client through files in
/// %LOCALAPPDATA%/CloneHeroAP (see Bridge): the client asks for song rescans and in-game notifications.
/// </summary>
[BepInPlugin(Guid, "Clone Hero Archipelago", Version)]
public class Plugin : BasePlugin
{
    public const string Guid = "ap.clonehero";
    public const string Version = "1.0.0";

    internal static BepInEx.Logging.ManualLogSource L;
    internal static BadgeCorner BadgeCorner = BadgeCorner.BottomLeft;

    public override void Load()
    {
        L = Log;
        var harmony = new Harmony(Guid);

        if (!Game.Hook(harmony))
            Log.LogError("Couldn't find Clone Hero's song scanner: rescans won't work with this Clone Hero version.");

        BadgeCorner = Config.Bind("Display", "Badge", BadgeCorner.BottomLeft,
            "Where the small Archipelago label shows on screen (Hidden to turn it off).").Value;

        AddComponent<Bridge>();
        Log.LogInfo($"Clone Hero Archipelago {Version} loaded. Mailbox: {Bridge.Dir}");
    }
}

/// <summary>Everything that touches Clone Hero's own (obfuscated) code, found by type and signature.</summary>
internal static class Game
{
    /// <summary>Clone Hero's song scanner, remembered the first time the game uses it (at startup).</summary>
    internal static SongScan Scanner;
    static MethodInfo scanMethod;

    internal static bool Hook(Harmony harmony)
    {
        // The scan coroutine: IEnumerator X(bool fullScan). Several methods share that signature; the game's own is
        // the one Il2CppInterop doesn't flag as possibly dead (no _PDM_). Called with false at startup (load the
        // cache) and true by Settings > General > Scan Songs.
        var candidates = typeof(SongScan).GetMethods(BindingFlags.Instance | BindingFlags.Public | BindingFlags.DeclaredOnly)
            .Where(m => m.ReturnType == typeof(Il2CppSystem.Collections.IEnumerator)
                        && m.GetParameters().Length == 1 && m.GetParameters()[0].ParameterType == typeof(bool)
                        && !m.Name.Contains("_PDM_"))
            .ToList();

        if (candidates.Count != 1)
        {
            Plugin.L.LogWarning($"Expected 1 scan method, found {candidates.Count}: {string.Join(", ", candidates.Select(m => m.Name))}");
            if (candidates.Count == 0) return false;
        }

        scanMethod = candidates[0];
        harmony.Patch(scanMethod, prefix: new HarmonyMethod(typeof(Game).GetMethod(nameof(OnScan), BindingFlags.Static | BindingFlags.NonPublic)));
        Plugin.L.LogInfo($"Song scanner: SongScan.{scanMethod.Name}");
        return true;
    }

    static void OnScan(SongScan __instance, bool __0)
    {
        Scanner = __instance;
        Plugin.L.LogInfo(__0 ? "Song scan started (full)" : "Song list loading");
    }

    internal static bool IsScanning => Scanner != null && Scanner.isScanning;

    /// <summary>Starts a full song scan, like Settings > General > Scan Songs. False if it can't right now.</summary>
    internal static bool Rescan(UnityEngine.MonoBehaviour host)
    {
        if (Scanner == null || scanMethod == null || Scanner.isScanning) return false;
        var routine = (Il2CppSystem.Collections.IEnumerator)scanMethod.Invoke(Scanner, new object[] { true });
        host.StartCoroutine(routine);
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
