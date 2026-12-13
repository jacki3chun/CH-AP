using UnityEngine;
using Lib = ObjectPublicAbstractSealedLi1SoDi2ObInLi1SoUnique;

namespace CloneHeroAP;

/// <summary>
/// In AP mode, shows only the slot's unlocked songs, by hiding every other song in the game's memory: the game keeps
/// its own song folders and library loaded, so connecting, unlocking and disconnecting need no rescan. The client
/// sends the paths of the songs to show ("songs" in client_status.json: song folders and .sng files, as found in
/// Clone Hero's song folders) and the AP scores of every song of the seed ("scores", by the same paths); every other
/// song is taken out of the game's song list and put back when AP mode ends.
///
/// The game's song library (found with the lab probe, see CONTEXT.md):
/// - Lib.field_Public_Static_List_1_SongEntry_0: every song. Hiding = taking a song out of it (the checksum
///   dictionary stays as it is, so scores and lookups keep working).
/// - Lib.Method_Public_Static_Void_6(): starts a background rebuild of the filtered list
///   (field_Private_Static_List_1_SongEntry_1), ready about a frame later.
/// - Then the list's sections (headers) are rebuilt by sorting: the sort keeps a cache per sort key (cleared here)
///   and does nothing when asked for the key it has, so it sorts by another key and back.
/// - SongSelect.Method_Public_Virtual_Void_3() (what the game calls after a scan) makes the list fill as many rows as
///   it now has songs; without it, a song shown after the list was first opened gets a blank row.
/// Changes are made only while the song list is closed (an open list doesn't redraw its rows) and never during a song:
/// on the results screen (the menus are made anew after it, so a song unlocked by the song just played is in the
/// list when the player goes back), in the menus, or right after a scan.
///
/// Only on Clone Hero v1.1.0.6169: these methods are found by their obfuscated names, and the same names belong to
/// other code in other versions (in 6161, Method_Public_Static_Void_6 empties the song list). On any other version the
/// mod says it can't hide (can_hide false in mod_status.json) and the client falls back to linking the unlocked songs
/// into a folder the game is switched to (see Folders).
/// </summary>
internal class Hider
{
    internal const int Build = 6169;

    /// <summary>Whether this Clone Hero is the version the hiding was made for.</summary>
    internal static readonly bool Supported = IsSupported();

    static bool IsSupported()
    {
        var version = UnityEngine.Application.version ?? "";
        var m = System.Text.RegularExpressions.Regex.Match(version, @"^v?\d+\.\d+\.\d+\.(\d+)");  // "v1.1.0.6169-final"
        var ok = m.Success && int.Parse(m.Groups[1].Value) == Build;
        Plugin.L.LogInfo($"Clone Hero {version}: " + (ok ? "locked songs are hidden in memory" : $"locked songs are left out by rescans (hiding them in memory needs v1.1.0.{Build})"));
        return ok;
    }

    internal readonly ApScores Scores = new();  // the AP-only scores of the same songs (see Scores.cs)
    readonly List<SongEntry> aside = new();  // the hidden songs
    HashSet<string> visible;                 // paths of the songs to show (see Norm); null: not AP mode, show all
    HashSet<string> seed = new();            // paths of every song of the seed (shown or not)
    readonly Dictionary<IntPtr, string> keys = new();  // a song's path as the client names it ("" if not the seed's)
    string visibleKey = "\0off", seedKey = "";
    bool dirty, wasScanning, toldToLeave;
    int pendingFrames = -1;                  // frames waited for the filtered list, or -1
    int lastCount = -1;                      // the song list's length as last seen

    internal int Hidden => aside.Count;
    internal bool Waiting => dirty || pendingFrames >= 0;

    /// <summary>Whether the song list as it is now shows only the slot's songs (what song ends are played in).</summary>
    internal bool ApMode { get; private set; }

    /// <summary>A path as the mod compares them: full, no trailing separator, lower case.</summary>
    internal static string Norm(string path)
    {
        if (string.IsNullOrEmpty(path)) return null;
        try { path = Path.GetFullPath(path); } catch (Exception) { }
        return path.TrimEnd('\\', '/').ToLowerInvariant();
    }

    /// <summary>What the client wants (every half second): the paths of the songs to show (null: not AP mode, show
    /// everything) and of every song of the seed (to find their entries for the AP scores). Already normalized.</summary>
    internal void Want(IReadOnlyCollection<string> shown, IEnumerable<string> seedPaths)
    {
        var key = shown == null ? "\0off" : string.Join("\n", shown.OrderBy(n => n, StringComparer.Ordinal));
        var all = new HashSet<string>(seedPaths ?? Enumerable.Empty<string>());
        if (shown != null) all.UnionWith(shown);
        var newSeedKey = string.Join("\n", all.OrderBy(n => n, StringComparer.Ordinal));

        if (newSeedKey != seedKey)
        {
            seedKey = newSeedKey;
            seed = all;
            keys.Clear();  // looked up again against the new seed
        }
        if (key == visibleKey) return;

        visibleKey = key;
        visible = shown == null ? null : new HashSet<string>(shown);
        dirty = true;
        toldToLeave = false;
    }

    /// <summary>Every frame. Returns a message for the player when a change waits for the song list to close.</summary>
    internal string Tick()
    {
        if (!Supported) return null;
        if (InSong()) return null;  // nothing at all during a song (not even lookups): the results screen is fine
        // Not before the game's first scan or cache load has begun. The scanner is part of the menus, which the game
        // makes again after each song: on the results screen there's none, and that's the best time to show a song
        // just unlocked (the song list is made anew from the changed library when the player goes back to it).
        if (Game.Scanner != null) seenScanner = true;
        else if (!seenScanner || !OnResults()) return null;

        var master = Lib.field_Public_Static_List_1_SongEntry_0;
        if (master == null) return null;

        // A scan (or the game's startup load) makes a new song list: what was set aside is gone with the old one
        if (Game.IsScanning)
        {
            if (!wasScanning) { wasScanning = true; aside.Clear(); keys.Clear(); pendingFrames = -1; Scores.Forget(); ApMode = false; }
            return null;
        }
        if (wasScanning) { wasScanning = false; aside.Clear(); keys.Clear(); dirty = true; lastCount = master.Count; }
        if (master.Count != lastCount)
        {
            if (lastCount >= 0) { aside.Clear(); keys.Clear(); ApMode = false; }  // rebuilt by the game some other way
            lastCount = master.Count;
            dirty = true;
        }

        Scores.Sync(AllSongs(master), SeedKey, force: false);

        if (pendingFrames >= 0)
        {
            FinishRefresh();
            return null;
        }
        if (!dirty) return null;

        if (ListOpen())
        {
            if (toldToLeave) return null;
            if (!WouldChange(master)) { dirty = false; ApMode = visible != null; return null; }
            toldToLeave = true;
            return "New songs show up when you leave the song list";
        }

        Apply(master);
        lastCount = master.Count;
        return null;
    }

    bool WouldChange(Il2CppSystem.Collections.Generic.List<SongEntry> master)
    {
        for (int i = 0; i < master.Count; i++)
            if (!Shows(master[i])) return true;
        foreach (var e in aside)
            if (Shows(e)) return true;
        return false;
    }

    void Apply(Il2CppSystem.Collections.Generic.List<SongEntry> master)
    {
        dirty = false;
        toldToLeave = false;
        ApMode = visible != null;
        if (!WouldChange(master)) { ReportMissing(master, false); return; }
        var started = System.Diagnostics.Stopwatch.StartNew();

        var all = new List<SongEntry>(master.Count + aside.Count);
        for (int i = 0; i < master.Count; i++) all.Add(master[i]);
        all.AddRange(aside);
        aside.Clear();

        master.Clear();
        foreach (var e in all)
        {
            if (Shows(e)) master.Add(e);
            else aside.Add(e);
        }

        Lib.Method_Public_Static_Void_6();  // rebuild the filtered list (in the background)
        pendingFrames = 0;

        Plugin.L.LogInfo($"Song list: showing {master.Count}, hiding {aside.Count} ({started.ElapsedMilliseconds} ms)");
        ReportMissing(master, true);
    }

    string missingReported = "";

    /// <summary>Tells the client which of the songs it asked for the game doesn't have (not in its song folders, or
    /// not scanned yet), with what shows now: always after a change, else only when the missing ones change.</summary>
    void ReportMissing(Il2CppSystem.Collections.Generic.List<SongEntry> master, bool changed)
    {
        var missing = new List<string>();
        if (visible != null)
        {
            var found = new HashSet<string>();
            for (int i = 0; i < master.Count; i++) found.Add(SeedKey(master[i]));
            missing = visible.Where(v => !found.Contains(v)).OrderBy(v => v, StringComparer.Ordinal).ToList();
        }

        var key = string.Join("\n", missing);
        if (!changed && key == missingReported) return;
        if (missing.Count > 0 && key != missingReported)
            Plugin.L.LogInfo($"{missing.Count} song(s) the client asked for aren't in the game's songs: {string.Join(", ", missing.Take(3))}");
        missingReported = key;

        Bridge.WriteEvent(new Dictionary<string, object>
        {
            ["type"] = "songs_shown", ["shown"] = master.Count, ["hidden"] = aside.Count, ["missing"] = missing.Take(20).ToList(),
        });
    }

    /// <summary>Once the filtered list is rebuilt: the sections, then the rows.</summary>
    void FinishRefresh()
    {
        var filtered = Lib.field_Private_Static_List_1_SongEntry_1;
        var ready = filtered != null && filtered.Count == Lib.Method_Public_Static_List_1_SongEntry_Boolean_0(false).Count;
        if (!ready && ++pendingFrames < 120) return;
        if (!ready) Plugin.L.LogWarning("The game's filtered song list didn't update: sorting anyway");
        pendingFrames = -1;

        var cache = Lib.field_Private_Static_Il2CppReferenceArray_1_List_1_ObjectPublicStLi1SoBoInStInInUnique_0;
        for (int i = 0; cache != null && i < cache.Length; i++) cache[i] = null;
        var key = Lib.prop_String_0;
        if (string.IsNullOrEmpty(key)) key = "Song";
        Lib.Method_Public_Static_Void_String_0(key == "Artist" ? "Song" : "Artist");
        Lib.Method_Public_Static_Void_String_0(key);

        var list = Game.Scanner?.songSelect;
        if (list != null && !list.WasCollected) list.Method_Public_Virtual_Void_3();
    }

    IEnumerable<SongEntry> AllSongs(Il2CppSystem.Collections.Generic.List<SongEntry> master)
    {
        for (int i = 0; i < master.Count; i++) yield return master[i];
        foreach (var e in aside) yield return e;
    }

    /// <summary>Whether a song shows: everything outside AP mode, else only the songs the client named.</summary>
    bool Shows(SongEntry e) => visible == null || visible.Contains(SeedKey(e));

    /// <summary>The song's path as the client names it if it's one of the seed's songs, else "" (or null outside AP
    /// mode). The client names a song folder or a .sng file; the game knows a song by its folder and its chart file.</summary>
    string SeedKey(SongEntry e)
    {
        if (visible == null && seed.Count == 0) return null;
        if (keys.TryGetValue(e.Pointer, out var key)) return key;

        key = "";
        var chart = e.ChartPath;
        foreach (var candidate in new[] { e.folderPath, chart, string.IsNullOrEmpty(chart) ? null : Path.GetDirectoryName(chart) })
        {
            var n = Norm(candidate);
            if (n != null && seed.Contains(n)) { key = n; break; }
        }
        keys[e.Pointer] = key;
        return key;
    }

    static bool seenScanner;

    /// <summary>The results screen: the song's over and the menus aren't there yet.</summary>
    static bool OnResults()
    {
        var gm = GameManager.field_Private_Static_GameManager_0;
        return gm != null && !gm.WasCollected && gm.gameObject.activeInHierarchy && gm.isSongOver;
    }

    static bool InSong()
    {
        var gm = GameManager.field_Private_Static_GameManager_0;
        return gm != null && gm.gameObject.activeInHierarchy && !gm.isSongOver;
    }

    static bool ListOpen()
    {
        var list = Game.Scanner?.songSelect;
        return list != null && !list.WasCollected && list.gameObject.activeInHierarchy;
    }
}
