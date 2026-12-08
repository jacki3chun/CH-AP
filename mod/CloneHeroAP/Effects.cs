using UnityEngine;
using UnityEngine.SceneManagement;

namespace CloneHeroAP;

/// <summary>
/// Traps, gifts and DeathLink during songs. Effects that arrive outside a song wait for the next one. Every change
/// eases in and out (speed, volume, mirror), and everything is put back when an effect ends or the song ends.
/// Hooks found with the lab probe: see lab/NOTES.md, "Gameplay hooks".
/// </summary>
internal class Effects
{
    const float Ramp = 2f;          // hyperspeed ease in/out, seconds
    const float HyperFactor = 2f;
    const float FlipSeconds = 0.5f;   // mirror: the card-flip turn, in and out
    const float InstantShow = 3f;     // how long instant effects stay listed under the badge
    const float FartSongLevel = 0.35f; // song volume during Fart Drums, so the farts stand out

    static readonly Dictionary<string, string> Names = new()
    {
        ["hyperspeed"] = "Hyperspeed", ["mute"] = "Mute", ["health_drain"] = "Health Drain",
        ["mirror"] = "Mirror", ["fart_drums"] = "Fart Drums", ["silly_song"] = "Silly Song",
        ["health_boost"] = "Health Boost",
    };

    class Effect
    {
        public string Name;
        public bool Gift;
        public float Length, Elapsed;
        public bool Started, Instant;
        public float Left => Mathf.Max(0, Length - Elapsed);
        public float Strength => Mathf.Clamp01(Mathf.Min(Elapsed, Left) / Ramp);  // 0 -> 1 -> 0 over the effect
    }

    readonly List<Effect> waiting = new(), active = new();
    readonly Notifier notifier;
    IntPtr song;                // the GameManager of the song being played (a new one per song or restart)
    bool failSent;
    Players players;
    readonly Dictionary<IntPtr, int> hits = new();

    public Effects(Notifier notifier) => this.notifier = notifier;

    public void Add(string kind, string name, float seconds)
    {
        if (!Names.ContainsKey(name)) { Plugin.L.LogWarning($"Unknown effect {name}"); return; }
        var instant = name is "health_drain" or "health_boost";
        waiting.Add(new Effect { Name = name, Gift = kind == "gift", Instant = instant,
                                 Length = instant ? InstantShow : Mathf.Clamp(seconds, 5, 120) });
    }

    /// <summary>DeathLink: restart the song being played. Outside a song nothing happens.</summary>
    public void Death(string source)
    {
        var gm = Game.Song;

        if (gm == null || !gm.isSongPlaying && !gm.isPaused || gm.isSongOver)
        {
            notifier.Show($"DeathLink from {source}: no song playing", "#ffb36b");
            return;
        }

        Plugin.L.LogInfo($"DeathLink from {source}: restarting the song");
        EndAll();
        try
        {
            gm.Method_Public_Void_Boolean_PDM_0(true);  // what the pause menu's Restart runs first
            SceneManager.LoadScene(SceneManager.GetActiveScene().name);
        }
        catch (Exception e) { Plugin.L.LogWarning($"Couldn't restart the song: {e.Message}"); }
    }

    /// <summary>Lines for under the badge: active effects with their time left, and the ones waiting.</summary>
    public string Lines()
    {
        var lines = new List<string>();
        foreach (var e in active)
        {
            var color = e.Gift ? "#7fd17f" : "#ff8a7a";
            lines.Add(e.Instant ? $"<color={color}>{Names[e.Name]}!</color>"
                                : $"<color={color}>{Names[e.Name]}</color>  <color=#d0d0d0>{Mathf.CeilToInt(e.Left)}s</color>");
        }
        foreach (var e in waiting)
            lines.Add($"<color=#c0a080>{Names[e.Name]}</color>  <color=#a0a0a0>next song</color>");
        return string.Join("\n", lines);
    }

    public void Tick()
    {
        var gm = Game.Song;
        var current = gm != null ? gm.Pointer : IntPtr.Zero;

        if (current != song)
        {
            EndAll();  // a new song, a restart, or back to the menus
            song = current;
            failSent = false;
            players = null;
            hits.Clear();
        }

        if (gm == null)
        {
            Audio.TickSongVolume(1f);
            return;
        }

        CheckFail(gm);

        var playing = gm.isSongPlaying && !gm.isPaused && !gm.isSongOver;
        if (!playing)
        {
            Audio.TickSongVolume(gm.isSongOver ? 1f : SongVolumeTarget());  // paused: hold where it is
            return;
        }

        players ??= Players.Find(gm);

        foreach (var e in waiting) active.Add(e);
        waiting.Clear();

        var dt = Time.unscaledDeltaTime;
        foreach (var e in active)
        {
            if (!e.Started) { e.Started = true; Start(e); }
            e.Elapsed += dt;
        }

        Apply(dt);

        foreach (var e in active.Where(e => e.Left <= 0).ToList())
        {
            active.Remove(e);
            Plugin.L.LogInfo($"Effect over: {e.Name}");
        }

        if (!active.Any(e => e.Name == "mirror")) players?.SetMirror(1f);
        if (!active.Any(e => e.Name == "hyperspeed")) players?.SetSpeed(1f);
    }

    void Start(Effect e)
    {
        Plugin.L.LogInfo($"Effect: {e.Name} ({e.Length:F0}s)");
        switch (e.Name)
        {
            case "health_drain":
                players?.ForEachEngine(engine => engine.field_Protected_Single_0 = Mathf.Max(0.1f, engine.field_Protected_Single_0 - 0.5f));
                break;
            case "health_boost":
                players?.ForEachEngine(engine => engine.field_Protected_Single_0 = 1f);
                break;
        }
    }

    float SongVolumeTarget()
    {
        var target = 1f;
        foreach (var e in active)
        {
            var on = e.Left > 1.5f;  // fade back during the last 1.5 s
            if (e.Name is "mute" or "silly_song" && on) target = 0f;
            else if (e.Name == "fart_drums" && on) target = Mathf.Min(target, FartSongLevel);  // so the farts stand out
        }
        return target;
    }

    void Apply(float dt)
    {
        Audio.TickSongVolume(SongVolumeTarget());

        var silly = active.FirstOrDefault(e => e.Name == "silly_song");
        if (silly != null) Audio.Loop("silly", Mathf.Clamp01(Mathf.Min(silly.Elapsed, silly.Left) / 1.5f));
        else Audio.StopLoop();

        var hyper = active.Where(e => e.Name == "hyperspeed").Select(e => e.Strength).DefaultIfEmpty(0).Max();
        if (hyper > 0) players?.SetSpeed(1 + (HyperFactor - 1) * hyper * hyper * (3 - 2 * hyper));

        // Mirror: turn like a card (width 1 -> 0 -> -1) at the start, and back at the end
        var mirror = active.FirstOrDefault(e => e.Name == "mirror");
        if (mirror != null) players?.SetMirror(Mathf.Cos(Mathf.PI * Mathf.Clamp01(Mathf.Min(mirror.Elapsed, mirror.Left) / FlipSeconds)));

        if (active.Any(e => e.Name == "fart_drums")) FartOnHits();
    }

    void FartOnHits()
    {
        players?.ForEachEngine(engine =>
        {
            var count = engine.field_Public_Int32_6;  // notes hit so far
            if (hits.TryGetValue(engine.Pointer, out var last) && count > last)
                Audio.Play("fart", $"fart{UnityEngine.Random.Range(1, 5)}", 1f);
            hits[engine.Pointer] = count;
        });
    }

    /// <summary>When a song ends (finished or failed), tells the client how: the client decides clears and DeathLink.</summary>
    void CheckFail(GameManager gm)
    {
        if (failSent || !gm.isSongOver || players == null) return;
        failSent = true;  // once per song

        // A fail ends the song early with an empty rock meter (No Fail never ends early)
        var failed = gm.songTime < gm.songLength - 2 && players.MinHealth() < 0.05f;
        var noFail = players.NoFail();
        var accuracy = players.Accuracy();
        var (hit, total) = players.Notes();
        var title = SongTitle(gm);
        Plugin.L.LogInfo($"Song over: {title}, t={gm.songTime:F1}/{gm.songLength:F1}, failed={failed}, no fail={noFail}, accuracy={accuracy}% ({players.Counts()})");

        Bridge.WriteEvent(new Dictionary<string, object>
        {
            ["type"] = "song_end", ["title"] = title, ["failed"] = failed, ["no_fail"] = noFail, ["accuracy"] = accuracy,
            ["notes_hit"] = hit, ["total_notes"] = total, ["time"] = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0,
        });
    }

    /// <summary>"Artist - Name", as in the player's song list.</summary>
    static string SongTitle(GameManager gm)
    {
        try
        {
            var song = gm.song;
            return song == null ? "" : $"{song.field_Public_String_1} - {song.field_Public_String_0}";
        }
        catch (Exception) { return ""; }
    }

    void EndAll()
    {
        if (active.Count > 0) Plugin.L.LogInfo("Song ended: effects stopped");
        players?.SetSpeed(1f);
        players?.SetMirror(1f);
        active.Clear();
        Audio.StopLoop();
        Audio.TickSongVolume(1f);  // fades back if it was lowered
    }

    /// <summary>The song's players, and the bits of each that effects change.</summary>
    class Players
    {
        readonly List<(BasePlayer player, NoteSpeed notes, float notesBase, float scrollBase, float beatBase)> list = new();

        public static Players Find(GameManager gm)
        {
            var result = new Players();
            if (gm.playerObjects == null) return result;

            foreach (var p in gm.playerObjects)
            {
                if (p == null) continue;
                try
                {
                    var notes = FindRenderer(p.transform.root, p);
                    result.list.Add((p, notes, notes != null ? notes.Get() : 0, p.highwayScroll != null ? p.highwayScroll.field_Private_Single_1 : 0,
                                     p.beatRenderer != null ? p.beatRenderer.field_Private_Single_0 : 0));
                }
                catch (Exception e) { Plugin.L.LogWarning($"Player setup: {e.Message}"); }
            }
            return result;
        }

        /// <summary>The note speed of one player's note renderer (drums, 5-fret or 6-fret: the same field on each).</summary>
        public sealed class NoteSpeed
        {
            public Func<float> Get;
            public Action<float> Set;
        }

        static NoteSpeed AsSpeed(Component c, BasePlayer owner)
        {
            if (c.TryCast<DrumsNoteRenderer>() is { } d && Owns(d.basePlayer, owner))
                return new NoteSpeed { Get = () => d.noteSpeed, Set = v => d.noteSpeed = v };
            if (c.TryCast<GuitarNoteRenderer>() is { } g && Owns(g.basePlayer, owner))
                return new NoteSpeed { Get = () => g.noteSpeed, Set = v => g.noteSpeed = v };
            if (c.TryCast<GHLNoteRenderer>() is { } h && Owns(h.basePlayer, owner))
                return new NoteSpeed { Get = () => h.noteSpeed, Set = v => h.noteSpeed = v };
            return null;
        }

        static bool Owns(BasePlayer p, BasePlayer owner) => p == null || p.Pointer == owner.Pointer;

        static readonly Il2CppSystem.Type[] RendererTypes =
        {
            Il2CppInterop.Runtime.Il2CppType.Of<DrumsNoteRenderer>(),
            Il2CppInterop.Runtime.Il2CppType.Of<GuitarNoteRenderer>(),
            Il2CppInterop.Runtime.Il2CppType.Of<GHLNoteRenderer>(),
        };

        // GetComponentInChildren<T> is stripped in this build: walk the hierarchy
        static NoteSpeed FindRenderer(Transform t, BasePlayer owner)
        {
            foreach (var type in RendererTypes)
            {
                var c = t.GetComponent(type);
                if (c != null && AsSpeed(c, owner) is { } found) return found;
            }
            for (int i = 0; i < t.childCount; i++)
            {
                var found = FindRenderer(t.GetChild(i), owner);
                if (found != null) return found;
            }
            return null;
        }

        /// <summary>Notes, highway texture and beat lines must change together, or they look out of step.</summary>
        public void SetSpeed(float factor)
        {
            foreach (var (player, notes, notesBase, scrollBase, beatBase) in list)
            {
                if (notes == null || notesBase <= 0) continue;  // no renderer found: leave it alone
                try
                {
                    notes.Set(notesBase * factor);
                    if (player.highwayScroll != null) player.highwayScroll.field_Private_Single_1 = scrollBase * factor;
                    if (player.beatRenderer != null) player.beatRenderer.field_Private_Single_0 = beatBase * factor;
                }
                catch (Exception) { }
            }
        }

        public void ForEachEngine(Action<ObjectPublicAbstractDoBoDoInBoObDoInSiBoUnique> action)
        {
            foreach (var (player, _, _, _, _) in list)
            {
                try { if (player.engine != null) action(player.engine); }
                catch (Exception) { }
            }
        }

        /// <summary>No Fail hides the rock meter.</summary>
        public bool NoFail()
        {
            foreach (var (player, _, _, _, _) in list)
            {
                try
                {
                    var meter = player.healthContainer;
                    if (meter == null || !meter.gameObject.activeInHierarchy) return true;
                }
                catch (Exception) { }
            }
            return false;
        }

        /// <summary>The first player's accuracy, as the results screen shows it (out of every note in the chart).</summary>
        public int Accuracy()
        {
            foreach (var (player, _, _, _, _) in list)
            {
                try
                {
                    var engine = player.engine;
                    if (engine == null) continue;
                    // Notes hit / notes in the chart (a chord is one note), truncated like the results screen
                    int hits = engine.field_Public_Int32_6, total = engine.field_Protected_Int32_1;
                    return total > 0 ? (int)(100L * hits / total) : 0;
                }
                catch (Exception) { }
            }
            return 0;
        }

        /// <summary>Notes hit and notes in the chart, of the first player (-1 if unknown).</summary>
        public (int hit, int total) Notes()
        {
            foreach (var (player, _, _, _, _) in list)
            {
                try { if (player.engine is { } e) return (e.field_Public_Int32_6, e.field_Protected_Int32_1); }
                catch (Exception) { }
            }
            return (-1, -1);
        }

        public string Counts() => Notes() is var (h, t) && t >= 0 ? $"{h}/{t} notes" : "no counts";

        public float MinHealth()
        {
            var min = 1f;
            ForEachEngine(e => min = Mathf.Min(min, e.field_Protected_Single_0));
            return min;
        }

        /// <summary>Horizontal scale of each player's highway (notes, lanes, pads): 1 normal, -1 mirrored.</summary>
        public void SetMirror(float x)
        {
            foreach (var (player, _, _, _, _) in list)
            {
                try
                {
                    var t = player.transform;
                    var scale = t.localScale;
                    if (Mathf.Approximately(scale.x, x)) continue;
                    scale.x = x;
                    t.localScale = scale;
                }
                catch (Exception) { }
            }
        }
    }
}
