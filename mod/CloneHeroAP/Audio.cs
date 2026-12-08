using System.Runtime.InteropServices;
using UnityEngine;

namespace CloneHeroAP;

/// <summary>
/// Sound for traps, through the BASS library Clone Hero itself plays audio with (Clone Hero_Data/Plugins/x86_64).
/// The song's volume is only ever lowered from the player's own level and always faded: never a jump, never louder.
/// </summary>
internal static class Audio
{
    const int GVolStream = 5;  // BASS_CONFIG_GVOL_STREAM: the song stems
    const uint SampleLoop = 4, SampleOverPos = 0x20000;
    const uint AttribVol = 2;
    const float FadeSeconds = 1.5f;

    [DllImport("bass")] static extern bool BASS_SetConfig(int option, int value);
    [DllImport("bass")] static extern int BASS_GetConfig(int option);
    [DllImport("bass")] static extern uint BASS_SampleLoad(bool mem, IntPtr file, ulong offset, uint length, uint max, uint flags);
    const uint Unicode = 0x80000000;  // BASS_UNICODE: the file name is UTF-16

    /// <summary>The player's own sounds: files named like a sound ("fart.mp3", "fart2.wav", "silly.ogg") replace it.</summary>
    internal static readonly string CustomDir = Path.Combine(Bridge.Dir, "sounds");
    static readonly string[] Extensions = { ".wav", ".mp3", ".ogg" };
    static readonly Dictionary<string, List<uint>> custom = new();
    [DllImport("bass")] static extern uint BASS_SampleGetChannel(uint handle, uint flags);
    [DllImport("bass")] static extern bool BASS_ChannelPlay(uint handle, bool restart);
    [DllImport("bass")] static extern bool BASS_ChannelStop(uint handle);
    [DllImport("bass")] static extern bool BASS_ChannelSetAttribute(uint handle, uint attrib, float value);
    [DllImport("bass")] static extern int BASS_ErrorGetCode();
    [DllImport("bass")] static extern bool BASS_SampleGetInfo(uint handle, ref SampleInfo info);
    [DllImport("bass")] static extern bool BASS_SampleGetData(uint handle, byte[] buffer);
    [DllImport("bass")] static extern bool BASS_ChannelSetPosition(uint handle, ulong pos, uint mode);

    [StructLayout(LayoutKind.Sequential)]
    struct SampleInfo
    {
        public uint freq; public float volume, pan; public uint flags, length, max, origres, chans, mingap, mode3d;
        public float mindist, maxdist; public uint iangle, oangle; public float outvol; public uint vam, priority;
    }

    static readonly Dictionary<uint, ulong> starts = new();  // sample -> byte offset where the sound really starts

    static readonly Dictionary<string, uint> samples = new();
    static int savedLevel = -1;  // the player's song volume, saved when we first lower it
    static float level = 1f;     // our current multiplier of it
    static uint loopChannel;

    /// <summary>The player's own song volume, 0..1 (what our sounds are kept under).</summary>
    static float PlayerLevel => (savedLevel >= 0 ? savedLevel : BASS_GetConfig(GVolStream)) / 10000f;

    /// <summary>Eases the song volume toward `target` (0..1 of the player's level). Call every frame.</summary>
    public static void TickSongVolume(float target)
    {
        target = Mathf.Clamp01(target);

        if (savedLevel < 0)
        {
            if (target >= 1f) return;  // nothing to do: don't touch the game's volume at all
            savedLevel = BASS_GetConfig(GVolStream);
            level = 1f;
        }

        level = Mathf.MoveTowards(level, target, Time.unscaledDeltaTime / FadeSeconds);
        var eased = level * level * (3 - 2 * level);
        BASS_SetConfig(GVolStream, (int)(savedLevel * eased));

        if (level >= 1f)
        {
            BASS_SetConfig(GVolStream, savedLevel);  // exactly the player's level again
            savedLevel = -1;
        }
    }

    /// <summary>Puts the player's volume back now (when the mod is unloading).</summary>
    public static void Restore()
    {
        if (savedLevel >= 0) BASS_SetConfig(GVolStream, savedLevel);
        savedLevel = -1;
        StopLoop();
    }

    /// <summary>Plays a sound once, at the player's song volume: a random one of the player's files for it
    /// (CustomDir/name*.wav|mp3|ogg), else the built-in `fallback` (Sounds/fallback.wav).</summary>
    public static void Play(string name, string fallback, float gain = 0.8f)
    {
        var mine = Custom(name, 0);
        var sample = mine.Count > 0 ? mine[UnityEngine.Random.Range(0, mine.Count)] : Sample(fallback, 0);
        if (sample == 0) return;
        var channel = BASS_SampleGetChannel(sample, 0);
        if (channel == 0) return;
        BASS_ChannelSetAttribute(channel, AttribVol, Mathf.Clamp01(PlayerLevel * gain));
        if (starts.TryGetValue(sample, out var start) && start > 0) BASS_ChannelSetPosition(channel, start, 0);
        BASS_ChannelPlay(channel, false);
    }

    /// <summary>Starts a looping sound (one at a time); `volume` 0..1 of the player's level, change it every frame.</summary>
    public static void Loop(string name, float volume)
    {
        if (loopChannel == 0)
        {
            var mine = Custom(name, SampleLoop);
            loopChannel = mine.Count > 0 ? BASS_SampleGetChannel(mine[0], 0) : Channel(name, SampleLoop);
            if (loopChannel == 0) return;
            BASS_ChannelSetAttribute(loopChannel, AttribVol, 0f);
            BASS_ChannelPlay(loopChannel, true);
        }

        BASS_ChannelSetAttribute(loopChannel, AttribVol, Mathf.Clamp01(PlayerLevel * volume));
    }

    public static void StopLoop()
    {
        if (loopChannel != 0) BASS_ChannelStop(loopChannel);
        loopChannel = 0;
    }

    static List<uint> Custom(string name, uint flags)
    {
        var key = $"{name}:{flags}";
        if (custom.TryGetValue(key, out var list)) return list;
        custom[key] = list = new List<uint>();

        try
        {
            if (!Directory.Exists(CustomDir)) return list;
            foreach (var file in Directory.GetFiles(CustomDir).OrderBy(f => f, StringComparer.OrdinalIgnoreCase))
            {
                var fileName = Path.GetFileNameWithoutExtension(file);
                if (!Extensions.Contains(Path.GetExtension(file).ToLowerInvariant())
                    || !fileName.StartsWith(name, StringComparison.OrdinalIgnoreCase)
                    || fileName.Length > name.Length && !char.IsDigit(fileName[name.Length]) && fileName[name.Length] is not ('_' or '-' or ' '))
                    continue;

                var path = Marshal.StringToHGlobalUni(file);
                try
                {
                    var sample = BASS_SampleLoad(false, path, 0, 0, 4, flags | SampleOverPos | Unicode);
                    if (sample != 0) { list.Add(sample); FindStart(sample, Path.GetFileName(file)); }
                    Plugin.L.LogInfo(sample != 0 ? $"Using your sound {Path.GetFileName(file)} for {name}"
                                                 : $"Couldn't load {Path.GetFileName(file)}: BASS error {BASS_ErrorGetCode()}");
                }
                finally { Marshal.FreeHGlobal(path); }
            }
        }
        catch (Exception e) { Plugin.L.LogWarning($"Custom sounds: {e.Message}"); }

        return list;
    }

    static uint Channel(string name, uint flags)
    {
        var sample = Sample(name, flags);
        return sample == 0 ? 0 : BASS_SampleGetChannel(sample, 0);
    }

    static uint Sample(string name, uint flags)
    {
        var key = $"{name}:{flags}";
        if (!samples.TryGetValue(key, out var sample))
        {
            samples[key] = sample = Load(name, flags);
            if (sample != 0) FindStart(sample, name);
        }
        return sample;
    }

    /// <summary>Skips the quiet lead-in (MP3s start with a bit of silence): plays start ~2 ms before the first
    /// clearly audible moment.</summary>
    static void FindStart(uint sample, string label)
    {
        try
        {
            var info = new SampleInfo();
            if (!BASS_SampleGetInfo(sample, ref info) || info.length == 0) return;
            var data = new byte[info.length];
            if (!BASS_SampleGetData(sample, data)) return;

            int width = (info.flags & 1) != 0 ? 1 : (info.flags & 256) != 0 ? 4 : 2;
            int frame = width * (int)Math.Max(1, info.chans);
            float Read(int i) => width == 1 ? (data[i] - 128) / 128f : width == 4 ? BitConverter.ToSingle(data, i) : BitConverter.ToInt16(data, i) / 32768f;

            float peak = 0;
            for (int i = 0; i + width <= data.Length; i += width) peak = Math.Max(peak, Math.Abs(Read(i)));
            if (peak <= 0) return;

            for (int i = 0; i + width <= data.Length; i += width)
            {
                if (Math.Abs(Read(i)) < peak * 0.05f) continue;
                var firstFrame = i / frame;
                var back = (int)(info.freq * 0.002f);
                var start = (ulong)Math.Max(0, firstFrame - back) * (ulong)frame;
                starts[sample] = start;
                if (start > 0) Plugin.L.LogInfo($"Sound {label}: skipping the first {start * 1000.0 / frame / info.freq:F0} ms (quiet)");
                return;
            }
        }
        catch (Exception e) { Plugin.L.LogDebug($"FindStart {label}: {e.Message}"); }
    }

    static uint Load(string name, uint flags)
    {
        using var stream = typeof(Audio).Assembly.GetManifestResourceStream($"Sounds.{name}.wav");
        if (stream == null) { Plugin.L.LogWarning($"No sound {name}"); return 0; }

        using var memory = new MemoryStream();
        stream.CopyTo(memory);
        var bytes = memory.ToArray();
        var handle = GCHandle.Alloc(bytes, GCHandleType.Pinned);

        try
        {
            // BASS copies the sound into the sample, so the bytes can go after this
            var sample = BASS_SampleLoad(true, handle.AddrOfPinnedObject(), 0, (uint)bytes.Length, 4, flags | SampleOverPos);
            if (sample == 0) Plugin.L.LogWarning($"Couldn't load sound {name}: BASS error {BASS_ErrorGetCode()}");
            return sample;
        }
        finally
        {
            handle.Free();
        }
    }
}
