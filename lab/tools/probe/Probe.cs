using System.Reflection;
using BepInEx;
using BepInEx.Unity.IL2CPP;
using HarmonyLib;
using UnityEngine;

// Gameplay probe (lab only): logs which gameplay methods run (first few calls of each, then counts) and the game's
// state (song playing/paused/over, song time, health) so we can find hooks for traps, gifts and DeathLink.
[BepInPlugin("ap.clonehero.gameprobe", "Clone Hero AP Gameplay Probe", "0.12.0")]
public class Probe : BasePlugin
{
    internal static BepInEx.Logging.ManualLogSource L;
    static readonly Dictionary<string, int> Hits = new();

    static readonly Type[] Targets =
    {
        // Flow classes only: hooking the per-frame player/highway classes crashes the game at startup
        typeof(GameManager), typeof(PauseMenu), typeof(EndOfSong), typeof(DrumEndOfSongOptionsMenu), typeof(Countdown),
    };

    static readonly HashSet<string> Skip = new() { "Update", "LateUpdate", "FixedUpdate", "OnGUI", ".ctor", ".cctor" };

    public override void Load()
    {
        L = Log;
        var harmony = new Harmony("ap.clonehero.gameprobe");
        var prefix = new HarmonyMethod(typeof(Probe).GetMethod(nameof(Hit), BindingFlags.Static | BindingFlags.NonPublic));
        int ok = 0, failed = 0;

        foreach (var type in Targets)
        {
            foreach (var m in type.GetMethods(BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly))
            {
                if (m.Name.StartsWith("get_") || m.Name.StartsWith("set_") || Skip.Contains(m.Name) || m.IsGenericMethod
                    || m.IsAbstract || m.ContainsGenericParameters)
                    continue;
                try { harmony.Patch(m, prefix: prefix); ok++; }
                catch (Exception e) { failed++; Log.LogWarning($"can't patch {type.Name}.{m.Name}: {e.Message}"); }
            }
        }

        AddComponent<Watcher>();
        Log.LogInfo($"GAMEPROBE patched {ok} methods ({failed} failed)");
    }

    static void Hit(MethodBase __originalMethod, object[] __args)
    {
        var key = $"{__originalMethod.DeclaringType?.Name}.{__originalMethod.Name}";
        Hits.TryGetValue(key, out var n);
        Hits[key] = ++n;

        if (n <= 3)
            L.LogInfo($"HIT {key}({string.Join(", ", __args ?? Array.Empty<object>())}) #{n} t={Watcher.SongTime:F1}");
        else if (n == 100 || n == 1000 || n == 10000)
            L.LogInfo($"HOT {key} x{n}");
    }
}

public class Watcher : MonoBehaviour
{
    public Watcher(IntPtr ptr) : base(ptr) { }

    internal static double SongTime;
    float next;
    string lastState = "";

    static readonly string CmdFile = Path.Combine(BepInEx.Paths.GameRootPath, "probe_cmd.txt");
    float shakeUntil;
    Transform shakeCam;
    Vector3 shakeHome;

    // Volume fades: never jump, never go above the player's own level (saved at the first fade)
    static int savedStream = -1, savedSample = -1;
    float fadeFrom, fadeTo, fadeStart, fadeLength;
    bool fading, fadeSamples;

    void StartFade(float toFraction, bool samples, float seconds)
    {
        if (savedStream < 0) { savedStream = Bass.BASS_GetConfig(5); savedSample = Bass.BASS_GetConfig(4); }
        fadeFrom = Bass.BASS_GetConfig(5) / (float)Math.Max(1, savedStream);
        fadeTo = Mathf.Clamp01(toFraction);
        fadeStart = Time.unscaledTime;
        fadeLength = seconds;
        fadeSamples = samples;
        fading = true;
    }

    void TickFade()
    {
        if (!fading) return;
        var k = Mathf.Clamp01((Time.unscaledTime - fadeStart) / fadeLength);
        var f = Mathf.Lerp(fadeFrom, fadeTo, k * k * (3 - 2 * k));
        Bass.BASS_SetConfig(5, (int)(savedStream * f));
        if (fadeSamples) Bass.BASS_SetConfig(4, (int)(savedSample * f));
        if (k >= 1) { fading = false; Probe.L.LogInfo($"fade done: stream {Bass.BASS_GetConfig(5)}, sample {Bass.BASS_GetConfig(4)} (saved {savedStream}/{savedSample})"); }
    }

    // Hyperspeed ramp: notes, highway texture and beat lines together, eased over `hyperLength` seconds
    float hyperBase = -1, hyperFrom = 1, hyperTo = 1, hyperStart, hyperLength;
    bool hyperRamping;

    void TickHyper()
    {
        if (!hyperRamping) return;
        var gm = GameManager.field_Private_Static_GameManager_0;
        if (gm == null || gm.playerObjects == null || gm.playerObjects.Length == 0) { hyperRamping = false; return; }
        var p = gm.playerObjects[0];
        var k = Mathf.Clamp01((Time.unscaledTime - hyperStart) / hyperLength);
        var speed = hyperBase * Mathf.Lerp(hyperFrom, hyperTo, k * k * (3 - 2 * k));
        var notes = FindRenderer(p.transform.root);
        if (notes != null) notes.noteSpeed = speed;
        p.highwayScroll.field_Private_Single_1 = speed;
        p.beatRenderer.field_Private_Single_0 = speed;
        if (k >= 1) { hyperRamping = false; Probe.L.LogInfo($"hyper done: {speed}"); }
    }

    void Update()
    {
        TickFade();
        TickHyper();
        if (shakeCam != null)
        {
            if (Time.unscaledTime < shakeUntil) shakeCam.localPosition = shakeHome + (Vector3)(UnityEngine.Random.insideUnitCircle * 0.15f);
            else { shakeCam.localPosition = shakeHome; shakeCam = null; }
        }

        if (File.Exists(CmdFile))
        {
            string[] lines;
            try { lines = File.ReadAllLines(CmdFile); File.Delete(CmdFile); } catch { lines = Array.Empty<string>(); }
            foreach (var line in lines) if (line.Trim().Length > 0) RunCommand(line.Trim());
        }

        if (Time.unscaledTime < next) return;
        next = Time.unscaledTime + 1f;

        try
        {
            var gm = GameManager.field_Private_Static_GameManager_0;
            if (gm == null) { Report("no GameManager"); return; }

            SongTime = gm.songTime;
            var state = $"loaded={gm.songLoaded} playing={gm.isSongPlaying} paused={gm.isPaused} over={gm.isSongOver} length={gm.songLength:F0}";
            Report(state);

            if (gm.isSongPlaying && gm.playerObjects != null && gm.playerObjects.Length > 0)
            {
                var p = gm.playerObjects[0];
                var h = p.healthContainer;
                Probe.L.LogInfo($"STATE t={gm.songTime:F1} player={p.GetIl2CppType().Name} input={p.inputEnabled} " +
                                $"health={(h != null ? h.field_Private_Single_0 : -1):F3} hs={HealthContainer.field_Private_Static_Single_0:F3}/{HealthContainer.field_Private_Static_Single_1:F3}");
            }
        }
        catch (Exception e)
        {
            Report($"watcher error: {e.GetType().Name} {e.Message}");
        }
    }

    static object Target(BasePlayer p, string which) => which switch
    {
        "engine" => p.engine,
        "profile" => p.player,
        "player" => p,
        "health" => p.healthContainer,
        "sp" => p.spBar,
        "scroll" => p.highwayScroll,
        "brutal" => p.brutalFader,
        "gm" => GameManager.field_Private_Static_GameManager_0,
        "notes" => FindRenderer(p.transform.root),
        "beat" => p.beatRenderer,
        "song" => GameManager.field_Private_Static_GameManager_0.song,
        _ => null,
    };

    // GetComponentInChildren<T> is stripped: walk the hierarchy with GetComponent(Il2CppType)
    static DrumsNoteRenderer FindRenderer(Transform t)
    {
        var c = t.GetComponent(Il2CppInterop.Runtime.Il2CppType.Of<DrumsNoteRenderer>());
        if (c != null) return c.Cast<DrumsNoteRenderer>();
        for (int i = 0; i < t.childCount; i++)
        {
            var found = FindRenderer(t.GetChild(i));
            if (found != null) return found;
        }
        return null;
    }

    static bool flippedCam;

    static void LogTree(Transform t, int depth)
    {
        if (depth > 3) return;
        Probe.L.LogInfo($"TREE {new string(' ', depth * 2)}{t.name} scale={t.localScale} pos={t.localPosition}");
        for (int i = 0; i < t.childCount; i++) LogTree(t.GetChild(i), depth + 1);
    }

    static void Dump(object obj, string label)
    {
        if (obj == null) { Probe.L.LogInfo($"DUMP {label}: null"); return; }
        Probe.L.LogInfo($"DUMP {label}: {obj.GetType().FullName}");
        for (var t = obj.GetType(); t != null && t != typeof(Il2CppSystem.Object) && t != typeof(object); t = t.BaseType)
        {
            foreach (var prop in t.GetProperties(System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.DeclaredOnly))
            {
                if (prop.GetIndexParameters().Length > 0 || !prop.CanRead) continue;
                var pt = prop.PropertyType;
                if (!(pt.IsPrimitive || pt.IsEnum || pt == typeof(string))) continue;
                object v;
                try { v = prop.GetValue(obj); } catch (Exception e) { v = "!" + e.GetType().Name; }
                Probe.L.LogInfo($"  {t.Name}.{prop.Name} : {pt.Name} = {v}");
            }
        }
    }

    void RunCommand(string line)
    {
        Probe.L.LogInfo($"CMD {line}");
        try
        {
            var parts = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
            var gm = GameManager.field_Private_Static_GameManager_0;
            var p = gm != null && gm.playerObjects != null && gm.playerObjects.Length > 0 ? gm.playerObjects[0] : null;

            switch (parts[0])
            {
                case "restart":   // what the pause menu's Restart runs, then reload the gameplay scene
                    gm.Method_Public_Void_Boolean_PDM_0(true);
                    UnityEngine.SceneManagement.SceneManager.LoadScene(UnityEngine.SceneManagement.SceneManager.GetActiveScene().name);
                    break;
                case "reload":    // scene reload only
                    Probe.L.LogInfo($"scene = {UnityEngine.SceneManagement.SceneManager.GetActiveScene().name}");
                    UnityEngine.SceneManagement.SceneManager.LoadScene(UnityEngine.SceneManagement.SceneManager.GetActiveScene().name);
                    break;
                case "brutal":
                    p.brutalFader.isBrutalMode = parts.Length < 2 || parts[1] != "off";
                    Probe.L.LogInfo($"brutal = {p.brutalFader.isBrutalMode}");
                    break;
                case "shake":
                    shakeCam = p.mainCamera.transform;
                    shakeHome = shakeCam.localPosition;
                    shakeUntil = Time.unscaledTime + 3f;
                    break;
                case "hyper":  // hyper <multiplier> <seconds>
                {
                    var notes = FindRenderer(p.transform.root);
                    if (hyperBase < 0) hyperBase = notes.noteSpeed;
                    hyperFrom = notes.noteSpeed / hyperBase;
                    hyperTo = float.Parse(parts[1], System.Globalization.CultureInfo.InvariantCulture);
                    hyperLength = parts.Length > 2 ? float.Parse(parts[2], System.Globalization.CultureInfo.InvariantCulture) : 2f;
                    hyperStart = Time.unscaledTime;
                    hyperRamping = true;
                    break;
                }
                case "flip":  // flip player|cam|neck : mirror horizontally (again to undo)
                    if (parts[1] == "player")
                    {
                        var sc = p.transform.localScale; sc.x = -sc.x; p.transform.localScale = sc;
                        Probe.L.LogInfo($"player scale {p.transform.localScale}");
                    }
                    else if (parts[1] == "neck")
                    {
                        var t = p.highwayScroll.transform.parent;
                        var sc = t.localScale; sc.x = -sc.x; t.localScale = sc;
                        Probe.L.LogInfo($"{t.name} scale {t.localScale}");
                    }
                    else
                    {
                        var cam = p.mainCamera;
                        flippedCam = !flippedCam;
                        cam.ResetProjectionMatrix();
                        if (flippedCam) cam.projectionMatrix = cam.projectionMatrix * Matrix4x4.Scale(new Vector3(-1, 1, 1));
                        Probe.L.LogInfo($"camera flipped {flippedCam}");
                    }
                    break;
                case "tree":  // log the player's transform hierarchy
                    LogTree(p.transform, 0);
                    break;
                case "fail":  // what runs when a song fails (seen twice in the fail logs)
                    gm.Method_Public_Void_3();
                    Probe.L.LogInfo("called the fail method");
                    break;
                case "meter":  // is the rock meter shown? (hidden with No Fail on)
                {
                    var h = p.healthContainer;
                    Probe.L.LogInfo($"meter: container {(h == null ? "null" : $"active={h.gameObject.activeInHierarchy} self={h.gameObject.activeSelf}")}, " +
                                    $"red={(h?.redBar != null ? h.redBar.activeInHierarchy : false)}");
                    break;
                }
                case "fade":  // fade <fraction of the player's level 0..1> [samples] : over 1.5 s
                    StartFade(float.Parse(parts[1], System.Globalization.CultureInfo.InvariantCulture), parts.Length > 2, 1.5f);
                    break;
                case "vol":   // BASS global stream volume 0..10000 (BASS_CONFIG_GVOL_STREAM = 5); also samples (4)
                {
                    int before = Bass.BASS_GetConfig(5), beforeS = Bass.BASS_GetConfig(4);
                    Bass.BASS_SetConfig(5, int.Parse(parts[1]));
                    if (parts.Length > 2) Bass.BASS_SetConfig(4, int.Parse(parts[2]));
                    Probe.L.LogInfo($"vol stream {before} -> {Bass.BASS_GetConfig(5)}, sample {beforeS} -> {Bass.BASS_GetConfig(4)}");
                    break;
                }
                case "dump":
                    foreach (var which in parts.Skip(1)) Dump(Target(p, which), which);
                    break;
                case "set":  // set <target> <property> <value>
                {
                    var obj = Target(p, parts[1]);
                    var prop = obj.GetType().GetProperty(parts[2]);
                    var value = Convert.ChangeType(parts[3], prop.PropertyType, System.Globalization.CultureInfo.InvariantCulture);
                    var before = prop.GetValue(obj);
                    prop.SetValue(obj, value);
                    Probe.L.LogInfo($"set {parts[1]}.{parts[2]}: {before} -> {prop.GetValue(obj)}");
                    break;
                }
                default:
                    Probe.L.LogWarning($"unknown command {parts[0]}");
                    break;
            }
        }
        catch (Exception e)
        {
            Probe.L.LogWarning($"CMD failed: {e.GetType().Name} {e.Message}");
        }
    }

    void Report(string state)
    {
        if (state == lastState) return;
        lastState = state;
        Probe.L.LogInfo($"GAME {state}");
    }
}

static class Bass
{
    [System.Runtime.InteropServices.DllImport("bass")] public static extern bool BASS_SetConfig(int option, int value);
    [System.Runtime.InteropServices.DllImport("bass")] public static extern int BASS_GetConfig(int option);
}
