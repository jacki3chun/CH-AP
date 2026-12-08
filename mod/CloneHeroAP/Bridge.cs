using System.Text.Json;
using UnityEngine;

namespace CloneHeroAP;

/// <summary>
/// The mailbox between the mod and the client, in %LOCALAPPDATA%/CloneHeroAP:
/// - inbox/*.json: commands from the client, one per file, handled in name order and deleted.
///   {"type": "rescan"} or {"type": "notify", "text": "...", "color": "#rrggbb" (optional)}
/// - mod_status.json: written every 2 seconds, so the client knows the mod is running.
/// - client_status.json: written by the client every few seconds: {"time", "connected", "slot", "detail"}.
/// </summary>
public class Bridge : MonoBehaviour
{
    public Bridge(IntPtr ptr) : base(ptr) { }

    internal static readonly string Dir =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CloneHeroAP");
    static readonly string Inbox = Path.Combine(Dir, "inbox");
    static readonly string StatusFile = Path.Combine(Dir, "mod_status.json");
    static readonly string ClientStatusFile = Path.Combine(Dir, "client_status.json");
    const int ClientStaleSeconds = 10;

    float nextPoll, nextStatus;
    bool rescanPending, rescanRunning;
    readonly Notifier notifier = new();
    Badge badge;
    float nextBadge;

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

        if (now >= nextBadge)
        {
            nextBadge = now + 1f;
            badge ??= new Badge(Plugin.BadgeCorner);
            badge.Show(ReadClientStatus());
        }

        if (now >= nextPoll)
        {
            nextPoll = now + 0.5f;
            ReadInbox();
        }

        if (rescanRunning && !Game.IsScanning)
        {
            rescanRunning = false;
            notifier.Show("Song list updated", "#7fd17f");
        }

        if (rescanPending && Game.Rescan(this))
        {
            rescanPending = false;
            rescanRunning = true;
            Plugin.L.LogInfo("Rescanning songs for Archipelago");
        }

        if (now >= nextStatus)
        {
            nextStatus = now + 2f;
            WriteStatus();
        }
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
            case "notify":
                var color = cmd.TryGetProperty("color", out var c) ? c.GetString() : null;
                notifier.Show(cmd.GetProperty("text").GetString(), color);
                break;
            default:
                Plugin.L.LogWarning($"Unknown command: {cmd}");
                break;
        }
    }

    static ClientStatus ReadClientStatus()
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
            };
        }
        catch (Exception)
        {
            return null;
        }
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
        };

        try
        {
            var tmp = StatusFile + ".tmp";
            File.WriteAllText(tmp, JsonSerializer.Serialize(status));
            File.Move(tmp, StatusFile, true);
        }
        catch (IOException) { }
    }

    static void TryDelete(string file)
    {
        try { File.Delete(file); }
        catch (IOException) { }
    }
}
