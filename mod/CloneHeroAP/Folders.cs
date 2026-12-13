using System.Text.Json;
using UnityEngine;

namespace CloneHeroAP;

/// <summary>
/// Shows Clone Hero only the Archipelago songs while the client wants it, by switching the game's song folder list in
/// memory (settings.ini and the Songs folder are never touched):
/// - the client writes the Archipelago Songs folder to client_status.json ("songs_dir") while you're playing a slot,
///   through server drops too; it's cleared on /disconnect and when the client closes, and a client that stops
///   writing (crashed) counts as gone after a few seconds. Then the game's own folders come back.
/// - each switch is followed by a full scan (see Game.Rescan), never during a song, and not in Quickplay (the song
///   list is on screen): you're asked to go back to the main menu.
/// - a scan of the Archipelago folder also rewrites the game's song cache, which the game loads at its next start. A
///   marker file is written before that scan and removed once the game's own folders are scanned again. If the game
///   closes (or crashes) in between, the next start finds the marker and deletes the cache before the game reads it,
///   so the game scans your real folders: unless the client is still playing, then the game switches again anyway.
/// </summary>
internal class Folders
{
    static readonly string MarkerFile = Path.Combine(Bridge.Dir, "ap_songs_active.json");

    class Marker
    {
        public string Cache { get; set; }      // the game's song cache, holding the Archipelago songs
        public string ApDir { get; set; }
        public string Settings { get; set; }   // settings.ini
        public List<string> DirLines { get; set; }  // its [directories] lines before switching
    }

    string wanted;  // the Archipelago Songs folder, or null for the game's own folders
    string shown;   // what the game is set to now (null: its own folders)
    List<string> ownDirs;  // the game's folder list, saved while switched
    bool switchDue;

    internal bool Active => shown != null;
    internal string Shown => shown;  // the Archipelago Songs folder while the game shows it, else null
    internal bool SwitchDue => switchDue;

    /// <summary>Plugin load, before the game reads its song cache: undo what an Archipelago session left.</summary>
    internal static void CleanUpAtStart(string clientSongsDir)
    {
        Marker marker;
        try { marker = JsonSerializer.Deserialize<Marker>(File.ReadAllText(MarkerFile)); }
        catch (FileNotFoundException) { return; }
        catch (DirectoryNotFoundException) { return; }
        catch (Exception e) { Plugin.L.LogWarning($"Bad marker, removing it: {e.Message}"); TryDelete(MarkerFile); return; }

        if (marker == null) { TryDelete(MarkerFile); return; }

        if (!string.IsNullOrEmpty(clientSongsDir))
        {
            Plugin.L.LogInfo("Archipelago session still on: keeping the song cache");
            return;
        }

        FixSettings(marker);
        if (!string.IsNullOrEmpty(marker.Cache) && File.Exists(marker.Cache))
        {
            TryDelete(marker.Cache);
            Plugin.L.LogInfo($"Deleted the song cache from the last Archipelago session ({marker.Cache}): the game scans your songs");
        }
        TryDelete(MarkerFile);
    }

    /// <summary>If the game saved the Archipelago folder into settings.ini, puts the folders from before back.</summary>
    static void FixSettings(Marker marker)
    {
        if (string.IsNullOrEmpty(marker.Settings) || string.IsNullOrEmpty(marker.ApDir) || !File.Exists(marker.Settings)) return;
        try
        {
            var lines = File.ReadAllLines(marker.Settings);
            var (start, end) = Section(lines, "directories");
            if (start < 0) return;
            bool leaked = false;
            for (int i = start; i < end; i++)
                if (DirValue(lines[i]) is { } v && SamePath(v, marker.ApDir)) leaked = true;
            if (!leaked) return;

            var fixedLines = lines.Take(start)
                .Concat(lines.Skip(start).Take(end - start).Where(l => DirValue(l) == null))
                .Concat(marker.DirLines ?? new List<string> { "path0 = " })
                .Concat(lines.Skip(end)).ToList();
            File.WriteAllLines(marker.Settings, fixedLines);
            Plugin.L.LogInfo("Put your song folders back in settings.ini");
        }
        catch (Exception e) { Plugin.L.LogWarning($"Couldn't check settings.ini: {e.Message}"); }
    }

    /// <summary>The client's wish, every half second.</summary>
    internal void Want(string apDir)
    {
        if (string.IsNullOrEmpty(apDir)) apDir = null;
        if (apDir != wanted)
        {
            wanted = apDir;
            switchDue = !SamePath(wanted, shown);
            Plugin.L.LogInfo(wanted != null ? $"Client wants the Archipelago songs ({wanted})" : "Client gone: back to your own songs");
        }

        // The game rebuilt its folder list (Settings > Song Folders?): switch again
        if (shown != null && !switchDue && !ShowsOnly(shown))
        {
            Plugin.L.LogInfo("The game changed its song folders: switching to the Archipelago songs again");
            ownDirs = null;  // the new list is the game's own now
            shown = null;
            switchDue = wanted != null;
        }
    }

    /// <summary>Right before a scan: points the game at the wanted folders.</summary>
    internal void Apply()
    {
        if (!switchDue) return;
        switchDue = false;
        var paths = GlobalVariables.instance?.uniqueSongPaths;
        if (paths == null) { Plugin.L.LogWarning("No song folder list to switch"); return; }

        if (wanted != null)
        {
            if (shown == null) ownDirs = Copy(paths);
            WriteMarker(wanted);  // before the scan rewrites the cache
            paths.Clear();
            paths.Add(wanted);
            shown = wanted;
            Plugin.L.LogInfo($"Song folders: {wanted}");
        }
        else
        {
            if (ownDirs != null)
            {
                paths.Clear();
                foreach (var d in ownDirs) paths.Add(d);
            }
            shown = null;
            ownDirs = null;
            Plugin.L.LogInfo("Song folders: the game's own");
        }
    }

    /// <summary>A scan finished: if it was of the game's own folders, the cache is right again.</summary>
    internal void ScanDone()
    {
        if (shown == null) TryDelete(MarkerFile);
    }

    bool ShowsOnly(string dir)
    {
        var paths = GlobalVariables.instance?.uniqueSongPaths;
        return paths == null || (paths.Count == 1 && SamePath(paths[0], dir));
    }

    static void WriteMarker(string apDir)
    {
        try
        {
            var data = Path.GetDirectoryName(GlobalVariables.instance.defaultSongPath);
            var settings = data != null ? Path.Combine(data, "settings.ini") : null;
            string cacheName = "songcache.bin";
            List<string> dirLines = null;
            if (settings != null && File.Exists(settings))
            {
                var lines = File.ReadAllLines(settings);
                var (gs, ge) = Section(lines, "game");
                for (int i = Math.Max(gs, 0); gs >= 0 && i < ge; i++)
                {
                    var kv = lines[i].Split('=', 2);
                    if (kv.Length == 2 && kv[0].Trim().Equals("cache_file", StringComparison.OrdinalIgnoreCase) && kv[1].Trim().Length > 0)
                        cacheName = kv[1].Trim();
                }
                var (ds, de) = Section(lines, "directories");
                if (ds >= 0) dirLines = lines.Skip(ds).Take(de - ds).Where(l => DirValue(l) != null).ToList();
            }

            var marker = new Marker
            {
                Cache = Path.Combine(Application.persistentDataPath, cacheName),
                ApDir = apDir,
                Settings = settings,
                DirLines = dirLines,
            };
            Directory.CreateDirectory(Bridge.Dir);
            File.WriteAllText(MarkerFile + ".tmp", JsonSerializer.Serialize(marker));
            File.Move(MarkerFile + ".tmp", MarkerFile, true);
        }
        catch (Exception e) { Plugin.L.LogWarning($"Couldn't write the marker: {e.Message}"); }
    }

    // ---- helpers ----

    static List<string> Copy(Il2CppSystem.Collections.Generic.List<string> list)
    {
        var copy = new List<string>();
        for (int i = 0; i < list.Count; i++) copy.Add(list[i]);
        return copy;
    }

    /// <summary>[start, end) of a section's lines (after its header), or (-1, -1).</summary>
    static (int, int) Section(string[] lines, string name)
    {
        int start = -1;
        for (int i = 0; i < lines.Length; i++)
        {
            var t = lines[i].Trim();
            if (!t.StartsWith('[') || !t.EndsWith(']')) continue;
            if (start >= 0) return (start, i);
            if (t[1..^1].Trim().Equals(name, StringComparison.OrdinalIgnoreCase)) start = i + 1;
        }
        return start >= 0 ? (start, lines.Length) : (-1, -1);
    }

    /// <summary>The folder of a "pathN = folder" line, or null for any other line.</summary>
    static string DirValue(string line)
    {
        var kv = line.Split('=', 2);
        if (kv.Length != 2) return null;
        var key = kv[0].Trim();
        return key.StartsWith("path", StringComparison.OrdinalIgnoreCase) && key.Length > 4 && key[4..].All(char.IsDigit)
            ? kv[1].Trim() : null;
    }

    internal static bool SamePath(string a, string b)
    {
        if (a == null || b == null) return a == b;
        try { a = Path.GetFullPath(a); b = Path.GetFullPath(b); } catch (Exception) { }
        return string.Equals(a.TrimEnd('\\', '/'), b.TrimEnd('\\', '/'), StringComparison.OrdinalIgnoreCase);
    }

    static void TryDelete(string file)
    {
        try { File.Delete(file); }
        catch (Exception) { }
    }
}
