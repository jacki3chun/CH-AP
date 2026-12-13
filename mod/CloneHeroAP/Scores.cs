using HarmonyLib;
using ScoreSet = ObjectPublicObDi2UIObByBoObByBoUnique;          // a song's scores (SongEntry.scores)
using ScoreRow = ValueTypePublicSealedObInObBoByInUIByBoInUnique;  // one instrument's best score
using Instrument = EnumPublicSealedvaGuBaRhSiGuDrSiKePrUnique;
using Difficulty = EnumPublicSealedvaNoEaMeHaExCo7vUnique;
using ScoreFiles = ObjectPrivateInStBoStLiBo1StObStUnique;

namespace CloneHeroAP;

/// <summary>
/// In AP mode the song list shows only the scores made in this Archipelago slot (like a story mode), and they come
/// back after restarting Clone Hero: the client keeps them on the Archipelago server and sends them in
/// client_status.json ("scores": {song path: [[instrument, difficulty, accuracy, full_combo, speed, stars, modifiers,
/// score], ...]}, every song of the seed). Each of those songs gets a score object made from its rows in place of its
/// own; the game's own objects are put back when AP mode ends.
///
/// While the swapped objects are in place the game must not save its score files (it would write the AP scores over
/// the player's own): the save after a song (ScoreFiles.Method_Public_Static_Void_2, which also writes scoresext.bin)
/// is skipped. A play in AP mode still shows in the list right away (the game adds it to the swapped object), and
/// the client records it from the game's report (scorestats.json, still written). Found in the lab on 6169, see
/// CONTEXT.md. Never touch ScoreSet's dictionary field from C#: interop throws TypeInitializationException.
/// </summary>
internal class ApScores
{
    class Swap
    {
        public SongEntry Song;
        public ScoreSet Real;  // the game's own (may be null: never played)
        public ScoreSet Fake;
    }

    readonly Dictionary<IntPtr, Swap> swapped = new();
    Dictionary<string, List<int[]>> wanted;  // null: the game's own scores
    string wantedKey = "";
    bool dirty;
    float nextSync;

    /// <summary>Whether the game's score saving is hooked: without it, scores are never swapped (the game would save
    /// the AP scores over the player's own).</summary>
    internal static bool Ready { get; private set; }

    /// <summary>While true, the game's score files aren't saved (see the Harmony patch below).</summary>
    internal static bool Blocking { get; private set; }

    internal static void Patch(Harmony harmony)
    {
        var save = typeof(ScoreFiles).GetMethod(nameof(ScoreFiles.Method_Public_Static_Void_2), Type.EmptyTypes);
        harmony.Patch(save, prefix: new HarmonyMethod(typeof(ApScores).GetMethod(nameof(BeforeSave),
            System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.NonPublic)));
        Ready = true;
    }

    static bool BeforeSave()
    {
        if (!Blocking) return true;
        Plugin.L.LogInfo("Score files not saved: Archipelago scores are kept by the client");
        return false;
    }

    /// <summary>The client's rows by link name, or null outside AP mode (or from a client that doesn't send them).
    /// key: the same data as text, to see changes cheaply.</summary>
    internal void Want(Dictionary<string, List<int[]>> rows, string key)
    {
        key = rows == null ? "\0off" : key ?? "";
        if (key == wantedKey) return;
        wantedKey = key;
        wanted = rows;
        dirty = true;
    }

    /// <summary>Called by Hider when it's safe (not in a song, not scanning) with every song the game has, shown or
    /// hidden, and how to get a song's path as the client names it ("" or null: not one of the seed's songs).</summary>
    internal void Sync(IEnumerable<SongEntry> songs, Func<SongEntry, string> songKey, bool force)
    {
        if (!force && !dirty && UnityEngine.Time.unscaledTime < nextSync) return;
        nextSync = UnityEngine.Time.unscaledTime + 1f;

        if (wanted == null || !Ready)
        {
            if (swapped.Count > 0) RestoreAll();
            Blocking = false;
            dirty = false;
            return;
        }

        Blocking = true;
        int made = 0;
        foreach (var song in songs)
        {
            var name = songKey(song);
            if (string.IsNullOrEmpty(name) || !wanted.ContainsKey(name)) continue;

            var have = swapped.TryGetValue(song.Pointer, out var s);
            if (have && !dirty && song.scores != null && song.scores.Pointer == s.Fake.Pointer) continue;

            var real = have ? s.Real : song.scores;
            var fake = Build(song, real, wanted.TryGetValue(name, out var rows) ? rows : null);
            song.scores = fake;
            swapped[song.Pointer] = new Swap { Song = song, Real = real, Fake = fake };
            made++;
        }
        if (made > 0) Plugin.L.LogInfo($"Archipelago scores: {made} song(s) updated");
        dirty = false;
    }

    /// <summary>A scan makes new song entries (with the game's own scores): the old swaps are gone with them.</summary>
    internal void Forget()
    {
        RestoreAll(quiet: true);
        dirty = true;
    }

    void RestoreAll(bool quiet = false)
    {
        var fakes = new HashSet<IntPtr>();
        foreach (var s in swapped.Values)
        {
            fakes.Add(s.Fake.Pointer);
            try
            {
                if (s.Song != null && !s.Song.WasCollected && s.Song.scores != null && s.Song.scores.Pointer == s.Fake.Pointer)
                    s.Song.scores = s.Real;
            }
            catch (Exception) { }  // the entry is gone (a scan replaced it)
        }

        // The game keeps every score object it saves in a list: make sure none of ours is in it
        var list = ScoreFiles.field_Public_Static_List_1_ObjectPublicObDi2UIObByBoObByBoUnique_0;
        int removed = 0;
        for (int i = list == null ? -1 : list.Count - 1; i >= 0; i--)
            if (list[i] != null && fakes.Contains(list[i].Pointer)) { list.RemoveAt(i); removed++; }

        if (swapped.Count > 0 && !quiet) Plugin.L.LogInfo($"Your own scores are back ({swapped.Count} song(s))" + (removed > 0 ? $", {removed} taken off the save list" : ""));
        swapped.Clear();
    }

    static ScoreSet Build(SongEntry song, ScoreSet real, List<int[]> rows)
    {
        var set = new ScoreSet();
        set.field_Public_ValueTypePublicSealedInByByByByByByByByByUnique_0 = real != null
            ? real.field_Public_ValueTypePublicSealedInByByByByByByByByByUnique_0
            : song.checksum;
        if (rows == null) return set;

        // One row per instrument shows: the best score of each
        int added = 0;
        foreach (var r in rows.Where(r => r.Length >= 8).GroupBy(r => r[0]).Select(g => g.OrderByDescending(r => r[7]).First()))
        {
            var v = new ScoreRow();
            v.field_Public_EnumPublicSealedvaGuBaRhSiGuDrSiKePrUnique_0 = (Instrument)r[0];
            v.field_Public_EnumPublicSealedvaNoEaMeHaExCo7vUnique_0 = (Difficulty)r[1];
            v.field_Public_Byte_1 = (byte)Math.Clamp(r[2], 0, 100);  // accuracy
            v.field_Public_Boolean_0 = r[3] != 0;                    // full combo
            v.field_Public_Int16_0 = (short)Math.Clamp(r[4], 0, short.MaxValue);  // speed
            v.field_Public_Byte_0 = (byte)Math.Clamp(r[5], 0, 7);    // stars
            v.field_Public_UInt32_0 = (uint)Math.Max(r[6], 0);       // modifiers
            v.field_Public_Int32_0 = r[7];
            v.field_Public_Int32_1 = r[7];                           // the score the list shows
            set.Method_Public_Void_ValueTypePublicSealedObInObBoByInUIByBoInUnique_0(v);
            added++;
        }
        if (added > 0) set.field_Public_UInt16_0 = 1;  // play count
        return set;
    }
}
