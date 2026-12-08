using System.Reflection;
using BepInEx;
using BepInEx.Unity.IL2CPP;
using HarmonyLib;
using Il2CppInterop.Runtime;
using UnityEngine;

// Spike: logs SongScan calls, and starts a full song scan whenever ap_rescan.flag appears in the game folder.
[BepInPlugin("ap.clonehero.probe", "Clone Hero AP Probe", "0.0.4")]
public class Probe : BasePlugin
{
    internal static BepInEx.Logging.ManualLogSource L;
    internal static SongScan Scanner;  // remembered when the game first uses it (at startup)

    public override void Load()
    {
        L = Log;
        var harmony = new Harmony("ap.clonehero.probe");
        var prefix = new HarmonyMethod(typeof(Probe).GetMethod(nameof(Hit), BindingFlags.Static | BindingFlags.NonPublic));
        harmony.Patch(typeof(SongScan).GetMethod("Method_Public_IEnumerator_Boolean_0"), prefix: prefix);
        AddComponent<RescanWatcher>();
        Log.LogInfo("PROBE ready: create ap_rescan.flag in the game folder to rescan.");
    }

    static void Hit(SongScan __instance, MethodBase __originalMethod, object[] __args)
    {
        Scanner = __instance;
        L.LogInfo($"HIT SongScan.{__originalMethod.Name}({string.Join(", ", __args ?? Array.Empty<object>())})");
    }
}

public class RescanWatcher : MonoBehaviour
{
    public RescanWatcher(IntPtr ptr) : base(ptr) { }

    float next;
    static readonly string Flag = Path.Combine(Paths.GameRootPath, "ap_rescan.flag");

    void Update()
    {
        if (Time.unscaledTime < next) return;
        next = Time.unscaledTime + 1f;
        if (!File.Exists(Flag)) return;
        File.Delete(Flag);

        var scan = Probe.Scanner;
        if (scan == null) { Probe.L.LogWarning("RESCAN: SongScan not seen yet"); return; }
        if (scan.isScanning) { Probe.L.LogInfo("RESCAN: already scanning"); return; }
        Probe.L.LogInfo("RESCAN: starting full scan");
        StartCoroutine(scan.Method_Public_IEnumerator_Boolean_0(true));
    }
}
