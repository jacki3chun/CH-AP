using System.Text.Json;
using UnityEngine;

namespace CloneHeroAP;

/// <summary>
/// The mailbox between the mod and the client, in %LOCALAPPDATA%/CloneHeroAP:
/// - inbox/*.json: commands from the client, one per file, handled in name order and deleted.
///   {"type": "rescan"}, {"type": "notify", "text": "...", "color": "#rrggbb" (optional)},
///   {"type": "trap" | "gift", "name": "hyperspeed", "seconds": 20, "source": "..."}, {"type": "death", "source": "..."}, {"type": "sound", "name": "cheer"}
/// - outbox/*.json: events for the client, one per file (.tmp then renamed):
///   {"type": "song_end", "title": "Artist - Name", "failed": bool, "no_fail": bool, "accuracy": 0..100,
///    "notes_hit": n, "total_notes": n, "time": unix seconds},
///   {"type": "rescan_started"}, {"type": "rescan_done"}, {"type": "songs_shown", "shown": n, "hidden": n, "missing": [paths]} (see Hider).
///   Every event has "ap_mode": whether the game showed the Archipelago songs (see Folders).
/// - mod_status.json: written every 2 seconds, so the client knows the mod is running.
/// - client_status.json: written by the client every few seconds:
///   {"time", "connected", "slot", "detail",
///    "songs": [paths of the songs to show: song folders and .sng files] (AP mode, see Hider),
///    "scores": {song path: [[instrument, difficulty, accuracy, full_combo, speed, stars, modifiers, score], ...]}
///      (every song of the seed: what the song list shows in AP mode, see ApScores),
///    "songs_dir": a folder to switch the game to instead (clients for mods that can't hide, see Folders)}.
/// </summary>
public class Bridge : MonoBehaviour
{
    public Bridge(IntPtr ptr) : base(ptr) { Instance = this; }

    static Bridge Instance;

    // CLONEHEROAP_DIR: another mailbox, for tests (a lab copy of the game that mustn't talk to the real client)
    internal static readonly string Dir = Environment.GetEnvironmentVariable("CLONEHEROAP_DIR") is { Length: > 0 } dir
        ? dir
        : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CloneHeroAP");
    static readonly string Inbox = Path.Combine(Dir, "inbox");
    static readonly string Outbox = Path.Combine(Dir, "outbox");
    static readonly string StatusFile = Path.Combine(Dir, "mod_status.json");
    static readonly string ClientStatusFile = Path.Combine(Dir, "client_status.json");
    const int ClientStaleSeconds = 10;

    float nextPoll, nextStatus;
    bool rescanPending, rescanRunning, askedForMenu;
    internal static readonly Folders Folders = new();
    readonly Hider hider = new();
    readonly Notifier notifier = new();
    Effects effects;
    Badge badge;
    float nextBadge, nextClientRead;
    ClientStatus client;

    void Start()
    {
        Directory.CreateDirectory(Inbox);

        // Commands left from before the game started are stale (the client re-sends what's still needed)
        foreach (var f in Directory.GetFiles(Inbox, "*.json"))
            TryDelete(f);
    }

    void Update()
    {
        var now = Time.unscaledTime;
        notifier.Tick(now);
        effects ??= new Effects(notifier);

        try { effects.Tick(); }
        catch (Exception e) { Plugin.L.LogWarning($"Effects: {e.Message}"); }

        if (now >= nextBadge)
        {
            nextBadge = now + 0.25f;
            badge ??= new Badge(Plugin.BadgeCorner);
            if (now >= nextClientRead) { nextClientRead = now + 1f; client = ReadClientStatus(); }
            badge.Show(client, effects.Lines());
        }

        if (now >= nextPoll)
        {
            nextPoll = now + 0.5f;
            ReadInbox();
            client = ReadClientStatus();
            try { Folders.Want(client?.SongsDir); }
            catch (Exception e) { Plugin.L.LogWarning($"Folders: {e.Message}"); }
            var songs = client?.Songs;  // AP mode by hiding (null: not AP mode, or an older client switching folders)
            hider.Want(songs, client?.Scores?.Keys);
            hider.Scores.Want(songs != null ? client.Scores : null, client?.ScoresKey);
        }

        try
        {
            if (hider.Tick() is { } wait) notifier.Show(wait, "#ffd66b");
        }
        catch (Exception e) { Plugin.L.LogWarning($"Hiding songs: {e}"); }

        if (rescanRunning && !Game.IsScanning)
        {
            rescanRunning = false;
            Folders.ScanDone();
            notifier.Show(Folders.Active ? "Song list updated" : "Showing your whole song library", "#7fd17f");
            Plugin.L.LogInfo("Rescan done");
            WriteEvent(new Dictionary<string, object> { ["type"] = "rescan_done" });
        }

        if ((rescanPending || Folders.SwitchDue) && !rescanRunning)
            StartScan();

        if (now >= nextStatus)
        {
            nextStatus = now + 2f;
            WriteStatus();
        }
    }

    /// <summary>Switches folders if due and rescans, once the game is in a safe place for it.</summary>
    void StartScan()
    {
        var blocked = Game.ScanBlocked();
        if (blocked == Game.Blocker.SongList)
        {
            if (!askedForMenu)
            {
                askedForMenu = true;
                notifier.Show("Go back to the main menu to update your song list", "#ffd66b");
                Plugin.L.LogInfo("Rescan waits for the main menu");
            }
            return;
        }
        if (blocked != Game.Blocker.None) return;  // scanning already, in a song, or the game isn't ready yet

        try { Folders.Apply(); }
        catch (Exception e) { Plugin.L.LogWarning($"Folders: {e.Message}"); }

        if (!Game.Rescan()) return;
        askedForMenu = false;
        rescanPending = false;
        rescanRunning = true;
        Plugin.L.LogInfo(Folders.Active ? "Rescanning: Archipelago songs" : "Rescanning: your own songs");
        notifier.Show(Folders.Active ? "Loading your Archipelago songs..."
                                     : "Loading your whole song library: a big one takes a while", "#ffd66b");
        WriteEvent(new Dictionary<string, object> { ["type"] = "rescan_started" });
    }

    void ReadInbox()
    {
        string[] files;
        try { files = Directory.GetFiles(Inbox, "*.json"); }
        catch (IOException) { return; }

        Array.Sort(files, StringComparer.Ordinal);

        foreach (var file in files)
        {
            string text;
            try { text = File.ReadAllText(file); }
            catch (IOException) { continue; }  // still being written: next time

            TryDelete(file);

            try { Handle(JsonDocument.Parse(text).RootElement); }
            catch (Exception e) { Plugin.L.LogWarning($"Bad command {Path.GetFileName(file)}: {e.Message}"); }
        }
    }

    void Handle(JsonElement cmd)
    {
        switch (cmd.GetProperty("type").GetString())
        {
            case "rescan":
                rescanPending = true;
                break;
            case "trap":
            case "gift":
                effects.Add(cmd.GetProperty("type").GetString(), cmd.GetProperty("name").GetString(),
                            cmd.TryGetProperty("seconds", out var sec) ? (float)sec.GetDouble() : 20f);
                break;
            case "death":
                effects.Death(cmd.TryGetProperty("source", out var src) ? src.GetString() : "someone");
                break;
            case "sound":  // a sound played once, now (Applause: "cheer")
                var sound = cmd.TryGetProperty("name", out var sn) ? sn.GetString() : null;
                if (!string.IsNullOrEmpty(sound) && System.Text.RegularExpressions.Regex.IsMatch(sound, "^[a-z]+$"))
                    Audio.Play(sound, sound);
                break;
            case "notify":
                var color = cmd.TryGetProperty("color", out var c) ? c.GetString() : null;
                notifier.Show(cmd.GetProperty("text").GetString(), color);
                break;
            default:
                Plugin.L.LogWarning($"Unknown command: {cmd}");
                break;
        }
    }

    internal static ClientStatus ReadClientStatus()
    {
        try
        {
            var root = JsonDocument.Parse(File.ReadAllText(ClientStatusFile)).RootElement;
            var time = root.GetProperty("time").GetDouble();
            if (DateTimeOffset.UtcNow.ToUnixTimeSeconds() - time > ClientStaleSeconds)
                return null;  // the client stopped (closed or crashed)

            return new ClientStatus
            {
                Connected = root.TryGetProperty("connected", out var c) && c.GetBoolean(),
                Slot = root.TryGetProperty("slot", out var s) ? s.GetString() : null,
                Detail = root.TryGetProperty("detail", out var d) ? d.GetString() : null,
                SongsDir = root.TryGetProperty("songs_dir", out var sd) ? sd.GetString() : null,
                Songs = root.TryGetProperty("songs", out var v) && v.ValueKind == JsonValueKind.Array
                    ? v.EnumerateArray().Select(x => Hider.Norm(x.GetString())).Where(x => x != null).Distinct().ToList()
                    : null,
                Scores = root.TryGetProperty("scores", out var sc) && sc.ValueKind == JsonValueKind.Object ? ReadScores(sc) : null,
                ScoresKey = root.TryGetProperty("scores", out var sk) ? sk.GetRawText() : null,
            };
        }
        catch (Exception)
        {
            return null;
        }
    }

    static Dictionary<string, List<int[]>> ReadScores(JsonElement scores)
    {
        var result = new Dictionary<string, List<int[]>>(StringComparer.OrdinalIgnoreCase);
        foreach (var song in scores.EnumerateObject())
        {
            if (song.Value.ValueKind != JsonValueKind.Array) continue;
            var path = Hider.Norm(song.Name);
            if (path == null) continue;
            result[path] = song.Value.EnumerateArray()
                .Where(r => r.ValueKind == JsonValueKind.Array)
                .Select(r => r.EnumerateArray().Select(x => x.TryGetInt32(out var n) ? n : 0).ToArray())
                .ToList();
        }
        return result;
    }

    static void WriteStatus()
    {
        var status = new Dictionary<string, object>
        {
            ["version"] = Plugin.Version,
            ["time"] = DateTimeOffset.UtcNow.ToUnixTimeSeconds(),
            ["pid"] = Environment.ProcessId,
            ["scanner_ready"] = Game.Scanner != null,
            ["scanning"] = Game.IsScanning,
            ["ap_mode"] = Folders.Active || Instance?.hider.ApMode == true,
            ["can_hide"] = Hider.Supported,  // hides locked songs itself: the client links every song of the seed
            ["ap_scores"] = ApScores.Ready,  // shows the client's scores in AP mode and doesn't save the game's then
        };

        try
        {
            var tmp = StatusFile + ".tmp";
            File.WriteAllText(tmp, JsonSerializer.Serialize(status));
            File.Move(tmp, StatusFile, true);
        }
        catch (IOException) { }
    }

    /// <summary>An event for the client.</summary>
    internal static void WriteEvent(Dictionary<string, object> data)
    {
        try
        {
            Directory.CreateDirectory(Outbox);
            data["ap_mode"] = Folders.Active || Instance?.hider.ApMode == true;
            var name = Path.Combine(Outbox, $"{DateTime.UtcNow.Ticks:D20}_{Guid.NewGuid():N}");
            File.WriteAllText(name + ".tmp", JsonSerializer.Serialize(data));
            File.Move(name + ".tmp", name + ".json");
        }
        catch (IOException e) { Plugin.L.LogWarning($"Couldn't write an event: {e.Message}"); }
    }

    void OnDestroy() => Audio.Restore();

    static void TryDelete(string file)
    {
        try { File.Delete(file); }
        catch (IOException) { }
    }
}
