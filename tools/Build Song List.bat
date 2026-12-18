<# :
@echo off
rem Clone Hero song list builder for Archipelago: pick your songs and options in a window, and it writes
rem your player file ("Player.yaml" next to this file, or any name with Save as). It scans the "songs" folder next to it, Clone Hero's own song folders, or any
rem folder you add. Needs only Windows (PowerShell is built in).
set "CH_BAT=%~f0"
powershell -NoProfile -STA -ExecutionPolicy Bypass -Command "Invoke-Expression ([IO.File]::ReadAllText($env:CH_BAT))"
if errorlevel 1 pause
exit /b
#>

$ErrorActionPreference = 'Stop'
$GameName = 'Clone Hero'
$Here = Split-Path -Parent $env:CH_BAT
$SongsDir = Join-Path $Here 'songs'
$OutFile = Join-Path $Here 'Player.yaml'

# Instrument option value -> song.ini difficulty key ("intensity", -1 = no chart).
$InstrumentKeys = [ordered]@{
    guitar = 'diff_guitar'; bass = 'diff_bass'; rhythm = 'diff_rhythm'; coop = 'diff_guitar_coop'
    keys = 'diff_keys'; drums = 'diff_drums'; guitarghl = 'diff_guitarghl'; bassghl = 'diff_bassghl'
    rhythmghl = 'diff_rhythm_ghl'; coopghl = 'diff_guitar_coop_ghl'
}
$InstrumentNames = [ordered]@{
    guitar = 'Guitar'; bass = 'Bass'; rhythm = 'Rhythm'; coop = 'Guitar Coop'; keys = 'Keys'; drums = 'Drums'
    guitarghl = '6-Fret Guitar'; bassghl = '6-Fret Bass'; rhythmghl = '6-Fret Rhythm'; coopghl = '6-Fret Coop'
}
$InstrumentLegend = 'G Guitar, B Bass, R Rhythm, GC Guitar Coop, K Keys, D Drums, PD Pro Drums, 5D 5-Lane Drums, ' +
    '6G 6B 6R 6C 6-Fret parts, ? not listed in the song''s song.ini. Point at a song to see its levels.'

# The song scan is compiled C#: it lists song folders and reads song files in parallel, which is many times faster
# than doing it in PowerShell (most of all on external drives). It reads every instrument at once, so changing the
# instrument only filters what was read.
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

namespace CloneHeroAP {
    public static class SongListWin {
        [DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
        [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    }

    // One song file as read from disk, with every instrument's level.
    public class SongInfo {
        public string Title, Key, Root, Instruments, Detail;
        public Dictionary<string, string> Meta;

        // The chart level from song.ini (key such as "diff_drums"): -1 = no chart, null = not listed.
        public object Level(string iniKey) {
            string raw; double value;
            if (Meta.TryGetValue(iniKey, out raw) && double.TryParse(raw, System.Globalization.NumberStyles.Float,
                    System.Globalization.CultureInfo.InvariantCulture, out value)) {
                return (int)Math.Round(value, MidpointRounding.ToEven);
            }
            return null;
        }
        public bool Flag(string key) {
            string raw;
            return Meta.TryGetValue(key, out raw) && (raw.Trim().Equals("true", StringComparison.OrdinalIgnoreCase) || raw.Trim() == "1");
        }
    }

    public class ScanResult {
        public List<SongInfo> Songs = new List<SongInfo>();
        public List<string> Problems = new List<string>();
    }

    // The songs one instrument can play: duplicates (same title) and songs without its chart left out.
    public class SongRow {
        public string Title, Key, Folder, Instruments, Detail;
        public object Level;
    }
    public class Selection {
        public List<SongRow> Songs = new List<SongRow>();
        public int NoChart, Duplicates;
    }

    public static class SongScanner {
        static int found, read;
        public static int Found { get { return found; } }
        public static int Read { get { return read; } }

        static readonly ParallelOptions Options = new ParallelOptions { MaxDegreeOfParallelism = 8 };
        static readonly Regex Tags = new Regex("<[^<>]*>"), Spaces = new Regex(@"\s+");

        // Letter, name and song.ini key of each part, in the order the Instruments column lists them.
        static readonly string[,] Parts = {
            { "G", "Guitar", "diff_guitar" }, { "B", "Bass", "diff_bass" }, { "R", "Rhythm", "diff_rhythm" },
            { "GC", "Guitar Coop", "diff_guitar_coop" }, { "K", "Keys", "diff_keys" }, { "D", "Drums", "diff_drums" },
            { "6G", "6-Fret Guitar", "diff_guitarghl" }, { "6B", "6-Fret Bass", "diff_bassghl" },
            { "6R", "6-Fret Rhythm", "diff_rhythm_ghl" }, { "6C", "6-Fret Coop", "diff_guitar_coop_ghl" },
        };

        public static Task<ScanResult> ScanAsync(string root) {
            return Task.Factory.StartNew(() => Scan(root), CancellationToken.None, TaskCreationOptions.LongRunning, TaskScheduler.Default);
        }

        public static ScanResult Scan(string root) {
            found = 0; read = 0;
            List<string> files = FindSongFiles(root);
            var songs = new SongInfo[files.Count];
            var problems = new string[files.Count];
            Parallel.For(0, files.Count, Options, i => {
                try { songs[i] = ReadSong(files[i], root); }
                catch (Exception e) { problems[i] = files[i] + ": " + e.Message; }
                Interlocked.Increment(ref read);
            });
            var result = new ScanResult();
            for (int i = 0; i < files.Count; i++) {
                if (songs[i] != null) result.Songs.Add(songs[i]);
                if (problems[i] != null) result.Problems.Add(problems[i]);
            }
            return result;
        }

        // song.ini and .sng files under root, in the order the old PowerShell scan gave them (a folder's files, then
        // each subfolder in turn), so the same copy of a duplicate wins. Folders are listed a level at a time, each
        // level in parallel; folders that can't be read are skipped.
        public static List<string> FindSongFiles(string root) {
            var listed = new Dictionary<string, KeyValuePair<List<string>, List<string>>>(StringComparer.OrdinalIgnoreCase);
            var level = new List<string> { root };
            for (int depth = 0; level.Count > 0 && depth < 64; depth++) {
                var current = level;
                var dirs = new List<string>[current.Count];
                var hits = new List<string>[current.Count];
                Parallel.For(0, current.Count, Options, i => {
                    var d = new List<string>(); var h = new List<string>();
                    try {
                        foreach (FileSystemInfo entry in new DirectoryInfo(current[i]).EnumerateFileSystemInfos()) {
                            if ((entry.Attributes & FileAttributes.Directory) != 0) d.Add(entry.FullName);
                            else if (entry.Name.Equals("song.ini", StringComparison.OrdinalIgnoreCase) ||
                                     entry.Extension.Equals(".sng", StringComparison.OrdinalIgnoreCase)) h.Add(entry.FullName);
                        }
                    } catch (Exception) { }
                    dirs[i] = d; hits[i] = h;
                    Interlocked.Add(ref found, h.Count);
                });
                level = new List<string>();
                for (int i = 0; i < current.Count; i++) {
                    if (listed.ContainsKey(current[i])) continue;  // a link back to a folder already listed
                    listed[current[i]] = new KeyValuePair<List<string>, List<string>>(hits[i], dirs[i]);
                    level.AddRange(dirs[i]);
                }
            }

            var result = new List<string>();
            var stack = new Stack<string>();
            var done = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            stack.Push(root);
            while (stack.Count > 0) {
                string dir = stack.Pop();
                KeyValuePair<List<string>, List<string>> entry;
                if (!done.Add(dir) || !listed.TryGetValue(dir, out entry)) continue;
                result.AddRange(entry.Key);
                for (int i = entry.Value.Count - 1; i >= 0; i--) stack.Push(entry.Value[i]);
            }
            return result;
        }

        public static SongInfo ReadSong(string file, string root) {
            Dictionary<string, string> meta; string fallback;
            if (Path.GetFileName(file).Equals("song.ini", StringComparison.OrdinalIgnoreCase)) {
                meta = ParseIni(ReadText(file));
                fallback = Path.GetFileName(Path.GetDirectoryName(file));
            } else {
                meta = ReadSng(file);
                fallback = Path.GetFileNameWithoutExtension(file);
            }

            string artist = Clean(Get(meta, "artist")), name = Clean(Get(meta, "name"));
            if (name.Length == 0) {  // fall back on the "Artist - Name" folder/file naming convention
                int dash = fallback.IndexOf(" - ", StringComparison.Ordinal);
                if (dash >= 0) {
                    if (artist.Length == 0) artist = fallback.Substring(0, dash).Trim();
                    name = fallback.Substring(dash + 3).Trim();
                } else name = fallback.Trim();
            }
            var song = new SongInfo { Meta = meta, Root = root };
            song.Title = artist.Length > 0 ? artist + " - " + name : name;
            song.Key = Spaces.Replace(song.Title, " ").Trim().ToLowerInvariant();
            Describe(song);
            return song;
        }

        // The Instruments column ("G B PD") and its tooltip (each part's level).
        static void Describe(SongInfo song) {
            var letters = new List<string>(); var lines = new List<string>();
            for (int i = 0; i < Parts.GetLength(0); i++) {
                object level = song.Level(Parts[i, 2]);
                if (level == null || (int)level < 0) continue;
                string letter = Parts[i, 0], name = Parts[i, 1];
                if (letter == "D") {
                    if (song.Flag("five_lane_drums")) { letter = "5D"; name = "5-Lane Drums"; }
                    else if (song.Flag("pro_drums")) { letter = "PD"; name = "Pro Drums"; }
                }
                letters.Add(letter);
                lines.Add(name + ": level " + level);
            }
            song.Instruments = letters.Count > 0 ? string.Join(" ", letters) : "?";
            song.Detail = lines.Count > 0 ? string.Join("\n", lines) : "Its song.ini doesn't list its instruments.";
        }

        public static Selection Select(ScanResult[] parts, string iniKey) {
            var selection = new Selection();
            var seen = new HashSet<string>();
            foreach (ScanResult part in parts) {
                foreach (SongInfo s in part.Songs) {
                    object level = s.Level(iniKey);
                    if (level != null && (int)level < 0) { selection.NoChart++; continue; }
                    if (!seen.Add(s.Key)) { selection.Duplicates++; continue; }
                    selection.Songs.Add(new SongRow { Title = s.Title, Key = s.Key, Folder = s.Root, Level = level,
                        Instruments = s.Instruments, Detail = s.Detail });
                }
            }
            return selection;
        }

        static string Get(Dictionary<string, string> meta, string key) { string v; return meta.TryGetValue(key, out v) ? v : null; }

        static string Clean(string text) {  // strip <color=...> style tags
            if (text == null) return "";
            return Spaces.Replace(Tags.Replace(text, ""), " ").Trim();
        }

        public static string ReadText(string file) {
            byte[] bytes = File.ReadAllBytes(file);
            if (bytes.Length >= 2 && bytes[0] == 0xFF && bytes[1] == 0xFE) return Encoding.Unicode.GetString(bytes, 2, bytes.Length - 2);
            if (bytes.Length >= 2 && bytes[0] == 0xFE && bytes[1] == 0xFF) return Encoding.BigEndianUnicode.GetString(bytes, 2, bytes.Length - 2);
            try { return new UTF8Encoding(false, true).GetString(bytes).TrimStart((char)0xFEFF); }
            catch (DecoderFallbackException) { return Encoding.GetEncoding(1252).GetString(bytes); }  // older charts are often Windows-1252
        }

        public static Dictionary<string, string> ParseIni(string text) {
            var meta = new Dictionary<string, string>();
            bool inSong = true;  // some files omit the section header
            foreach (string raw in text.Split('\n')) {
                string line = raw.Trim();
                if (line.Length == 0 || line[0] == ';' || line[0] == '#') continue;
                if (line[0] == '[' && line[line.Length - 1] == ']') {
                    inSong = line.Substring(1, line.Length - 2).Trim().Equals("song", StringComparison.OrdinalIgnoreCase);
                    continue;
                }
                int eq = line.IndexOf('=');
                if (inSong && eq > 0) {
                    string key = line.Substring(0, eq).Trim().ToLowerInvariant();
                    if (!meta.ContainsKey(key)) meta[key] = line.Substring(eq + 1).Trim();
                }
            }
            return meta;
        }

        // SNGPKG: magic(6) version(u32) xorMask(16) metadataLength(u64) metadataCount(u64), then key/value pairs.
        public static Dictionary<string, string> ReadSng(string file) {
            var meta = new Dictionary<string, string>();
            using (var reader = new BinaryReader(File.OpenRead(file))) {
                if (Encoding.ASCII.GetString(reader.ReadBytes(6)) != "SNGPKG") throw new InvalidDataException("not a .sng file");
                reader.ReadBytes(4 + 16 + 8);
                ulong count = reader.ReadUInt64();
                if (count > 10000) throw new InvalidDataException("bad .sng header");
                for (ulong i = 0; i < count; i++) {
                    string key = Encoding.UTF8.GetString(ReadChunk(reader)).Trim().ToLowerInvariant();
                    string value = Encoding.UTF8.GetString(ReadChunk(reader)).Trim();
                    if (!meta.ContainsKey(key)) meta[key] = value;
                }
            }
            return meta;
        }

        static byte[] ReadChunk(BinaryReader reader) {
            int length = reader.ReadInt32();
            if (length < 0 || length > 1 << 20) throw new InvalidDataException("bad .sng metadata");
            return reader.ReadBytes(length);
        }
    }
}
'@


$StateFile = Join-Path $env:LOCALAPPDATA 'CloneHeroAP\songlist.json'

# ---------------------------------------------------------------- YAML

# Every option, in the order the YAML lists them, with its default and explanation (from the apworld's options.py).
$OptionDefs = @(
    @{ Key = 'song_count'; Default = 30; Help = 'How many songs from your list this seed uses, picked at random. 0 uses them all (up to 500).' }
    @{ Key = 'starting_songs'; Default = 3; Help = 'Songs unlocked from the start (1-20). The rest are items.' }
    @{ Key = 'instrument'; Default = 'drums'; Help = 'The instrument scores must be on: guitar, bass, rhythm, coop, keys, drums (every drums mode), or the 6-fret guitarghl, bassghl, rhythmghl, coopghl.' }
    @{ Key = 'difficulty'; Default = 'expert'; Help = 'The difficulty scores must be on: easy, medium, hard or expert.' }
    @{ Key = 'harder_difficulties_count'; Default = $true; Help = 'Scores on a harder difficulty than the one above also count.' }
    @{ Key = 'minimum_speed'; Default = 100; Help = 'Lowest song speed, in percent (10-100), a score may be played at to count.' }
    @{ Key = 'existing_scores'; Default = 'ignore'; Help = 'Scores you already had before this seed. ignore: on songs played before, a check needs a new best. count: old scores count as soon as a song unlocks.' }
    @{ Key = 'song_visibility'; Default = 'hidden'; Help = 'hidden: Clone Hero only shows the songs you have unlocked. visible: every song of the seed shows from the start, but nothing counts until a song is unlocked (honor mode).' }
    @{ Key = 'clear_minimum_accuracy'; Default = 85; Help = 'With No Fail on: lowest accuracy (percent of notes hit) for a clear; finishing under it counts as a fail (DeathLink too). With No Fail off, finishing is a clear. Without the mod, every clear needs it. 0: finishing is always enough.' }
    @{ Key = 'star_checks'; Default = @('3 Stars', '5 Stars'); Help = 'A check for reaching each of these star counts on a song: "1 Star", "2 Stars" ... "7 Stars".' }
    @{ Key = 'accuracy_check'; Default = 0; Help = 'A check for reaching this accuracy (percent of notes hit) on a song. 0: no accuracy check.' }
    @{ Key = 'full_combo_checks'; Default = $true; Help = 'A check for a full combo on each song.' }
    @{ Key = 'full_combo_rewards'; Default = 'excluded'; Help = 'excluded: full combo checks never hold progression (you never need one). normal: they hold anything. priority: always progression.' }
    @{ Key = 'high_star_rewards'; Default = 'excluded'; Help = 'For the 6 Stars and 7 Stars checks. excluded: they never hold progression (you never need one). normal: they hold anything. priority: always progression.' }
    @{ Key = 'goal'; Default = 'setlist'; Help = 'setlist: find Setlist Pieces to unlock the goal song, then clear it. clears / stars / full_combos: reach that on goal_song_count songs.' }
    @{ Key = 'goal_song'; Default = ''; Help = '(setlist goal) The goal song, "Artist - Name" from your list. Empty: a random one.' }
    @{ Key = 'setlist_pieces'; Default = 10; Help = '(setlist goal) How many Setlist Pieces are in the item pool (1-100).' }
    @{ Key = 'setlist_pieces_required'; Default = 80; Help = '(setlist goal) Percent of the Setlist Pieces needed to unlock the goal song.' }
    @{ Key = 'goal_song_count'; Default = 15; Help = '(clears, stars and full_combos goals) How many songs must reach the goal. 0: every song in the seed.' }
    @{ Key = 'goal_stars'; Default = 5; Help = '(stars goal) Stars needed on each song (1-7).' }
    @{ Key = 'trap_chance'; Default = 20; Help = 'Percent of the filler items that are traps (0-100). Traps need the mod: they hit during your current song, or the next one.' }
    @{ Key = 'trap_types'; Default = @('Hyperspeed Trap', 'Mute Trap', 'Health Drain Trap', 'Mirror Trap', 'Fart Drums Trap', 'Silly Song Trap'); Help = 'The traps that can show up: Hyperspeed, Mute, Health Drain, Mirror, Fart Drums and Silly Song (each name ends in " Trap").' }
    @{ Key = 'trap_duration'; Default = 20; Help = 'How long each trap lasts, in seconds (5-60).' }
    @{ Key = 'gift_chance'; Default = 15; Help = 'Percent of the filler items that are gifts (0-100).' }
    @{ Key = 'gift_types'; Default = @('Health Boost', 'Clear Token', 'Combo Shield', 'Score Bonus'); Help = 'Health Boost fills your rock meter. Clear Token: /clear <song> in the client sends an unlocked song''s Clear check. Combo Shield: your next missed note doesn''t break your combo. Score Bonus: every point in your next song counts 25% more. (All but Clear Token need the mod.)' }
    @{ Key = 'hint_chance'; Default = 15; Help = 'Percent of the filler items that are Song Hints (0-100): each shows where one of your missing songs is (then your missing Setlist Pieces), as a hint everyone sees.' }
    @{ Key = 'death_link'; Default = $false; Help = 'DeathLink: failing a song kills everyone else with DeathLink, and their deaths restart your song. Needs the mod.' }
    @{ Key = 'death_link_amnesty'; Default = 0; Help = '(DeathLink) How many of your fails are forgiven before one sends a death (0-20).' }
)

function ConvertTo-YamlString([string]$Text) {
    return '"' + ($Text -replace '\\', '\\' -replace '"', '\"') + '"'
}

function ConvertFrom-YamlValue([string]$Text) {
    $t = $Text.Trim()
    if ($t.Length -ge 2 -and $t[0] -eq '"' -and $t[-1] -eq '"') { return [regex]::Replace($t.Substring(1, $t.Length - 2), '\\(.)', '$1') }
    if ($t.Length -ge 2 -and $t[0] -eq "'" -and $t[-1] -eq "'") { return $t.Substring(1, $t.Length - 2) -replace "''", "'" }
    $hash = $t.IndexOf(' #')
    if ($hash -ge 0) { $t = $t.Substring(0, $hash).Trim() }
    return $t
}

function Format-YamlValue($Value) {
    if ($Value -is [bool]) { if ($Value) { return 'true' } else { return 'false' } }
    if ($Value -is [array]) { return '[' + (($Value | ForEach-Object { ConvertTo-YamlString $_ }) -join ', ') + ']' }
    if ($Value -is [string]) { if ($Value -eq '' -or $Value -match '[:#"''\[\]{},]|^\s|\s$') { return ConvertTo-YamlString $Value } }
    return [string]$Value
}

function Get-SongKey([string]$Title) { return (($Title -replace '\s+', ' ').Trim()).ToLowerInvariant() }

# Reads a YAML written by this tool (or edited by hand in the same layout): slot name, songs and option values.
function Read-PlayerYaml([string]$Path) {
    $result = @{ Slot = $null; Songs = New-Object System.Collections.ArrayList; Options = @{} }
    if (-not (Test-Path -LiteralPath $Path)) { return $null }

    $inGame = $false
    $listKey = $null
    foreach ($line in [IO.File]::ReadAllLines($Path)) {
        if ($line -match '^\s*#' -or -not $line.Trim()) { continue }
        if ($line -match '^name:\s*(.*)$') { $result.Slot = ConvertFrom-YamlValue $Matches[1]; $inGame = $false; continue }
        if ($line -match '^(\S.*):\s*$') { $inGame = (ConvertFrom-YamlValue $Matches[1]) -eq $GameName; $listKey = $null; continue }
        if ($line -match '^\S') { $inGame = $false; continue }
        if (-not $inGame) { continue }

        if ($listKey -and $line -match '^\s+-\s+(.*)$') {
            $item = ConvertFrom-YamlValue $Matches[1]
            if ($listKey -eq 'song_list') { [void]$result.Songs.Add($item) }
            else { $result.Options[$listKey] = @($result.Options[$listKey]) + $item }
            continue
        }

        if ($line -match '^\s+(\w+):\s*(.*)$') {
            $key, $raw = $Matches[1], $Matches[2].Trim()
            $listKey = $null
            if ($raw -eq '' -or $raw -eq '[]') {
                $listKey = $key
                if ($key -ne 'song_list') { $result.Options[$key] = @() }
            } elseif ($raw.StartsWith('[')) {
                $result.Options[$key] = @([regex]::Matches($raw, '"((?:[^"\\]|\\.)*)"|''([^'']*)''|([^,\[\]\s][^,\[\]]*)') |
                    ForEach-Object { ConvertFrom-YamlValue $_.Value })
            } else {
                $result.Options[$key] = ConvertFrom-YamlValue $raw
            }
        }
    }
    return $result
}

function Write-PlayerYaml([string]$Path, [string]$Slot, $Titles, [hashtable]$Options) {
    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add("# $GameName player settings, made with 'Build Song List.bat'.")
    $lines.Add("# Song names must match `"Artist - Name`" as your library shows them: that's how the client finds them.")
    $lines.Add('')
    $lines.Add("name: $(Format-YamlValue $Slot)")
    $lines.Add("game: $GameName")
    $lines.Add('')
    $lines.Add("${GameName}:")
    $lines.Add("  # Your songs ($(@($Titles).Count)).")
    $lines.Add('  song_list:')
    foreach ($title in $Titles) { $lines.Add('    - ' + (ConvertTo-YamlString $title)) }

    foreach ($def in $OptionDefs) {
        $value = if ($Options.ContainsKey($def.Key)) { $Options[$def.Key] } else { $def.Default }
        $lines.Add('')
        $lines.Add("  # $($def.Help)")
        $lines.Add("  $($def.Key): $(Format-YamlValue $value)")
    }

    if (Test-Path -LiteralPath $Path) { Copy-Item -LiteralPath $Path -Destination "$Path.bak" -Force }
    [IO.File]::WriteAllText($Path, (($lines -join "`r`n") + "`r`n"), (New-Object Text.UTF8Encoding($false)))
}

# ---------------------------------------------------------------- song folders

function Test-HasSongs([string]$Dir) {
    if (-not $Dir -or -not (Test-Path -LiteralPath $Dir -PathType Container)) { return $false }
    return [bool](Get-ChildItem -LiteralPath $Dir -Recurse -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -ieq 'song.ini' -or $_.Extension -ieq '.sng' } | Select-Object -First 1)
}

# Clone Hero's own song folders: the default Songs folder (renamed while the Archipelago client is connected) and
# the folders set in its settings, minus the client's "Archipelago Songs" (links to songs found elsewhere anyway).
function Get-CloneHeroSongDirs {
    $chDir = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Clone Hero'
    $dirs = New-Object System.Collections.ArrayList
    foreach ($name in 'Songs', 'Songs (hidden by Archipelago)') { [void]$dirs.Add((Join-Path $chDir $name)) }

    $ini = Join-Path $chDir 'settings.ini'
    if (Test-Path -LiteralPath $ini) {
        $section = ''
        foreach ($line in [IO.File]::ReadAllLines($ini)) {
            $t = $line.Trim()
            if ($t -match '^\[(.+)\]$') { $section = $Matches[1].ToLower() }
            elseif ($section -eq 'directories' -and $t -match '^path\d+\s*=\s*(.+)$') { [void]$dirs.Add($Matches[1].Trim()) }
        }
    }

    return @($dirs | Where-Object { (Split-Path $_ -Leaf) -ne 'Archipelago Songs' } | Select-Object -Unique |
        Where-Object { Test-HasSongs $_ })
}

# The folders to offer: the ones remembered from last time, else the "songs" folder next to this file if it has
# songs, else Clone Hero's song folders. Each is @{ Path; Checked }.
function Get-StartFolders {
    if (Test-Path -LiteralPath $StateFile) {
        try {
            $saved = @((Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json).folders |
                Where-Object { $_.path -and (Test-Path -LiteralPath $_.path) } |
                ForEach-Object { [pscustomobject]@{ Path = [string]$_.path; Checked = [bool]$_.checked } })
            if ($saved.Count) { return $saved }
        } catch { }
    }

    if (Test-HasSongs $SongsDir) { return @([pscustomobject]@{ Path = $SongsDir; Checked = $true }) }
    return @(Get-CloneHeroSongDirs | ForEach-Object { [pscustomobject]@{ Path = $_; Checked = $true } })
}

function Read-State {
    try { return Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json } catch { return $null }
}

function Save-State([string]$Key, $Value) {
    $state = Read-State
    if (-not $state) { $state = [pscustomobject]@{} }
    $state | Add-Member -NotePropertyName $Key -NotePropertyValue $Value -Force
    New-Item -ItemType Directory -Force -Path (Split-Path $StateFile) | Out-Null
    $state | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $StateFile -Encoding UTF8
}

function Save-Folders($Folders) {
    Save-State 'folders' @($Folders | ForEach-Object { @{ path = $_.Path; checked = $_.Checked } })
}

# The file to load and save: the one saved last time (if it's still there), else Player.yaml next to this file.
function Get-StartFile {
    $last = [string](Read-State).last_file
    if ($last -and (Test-Path -LiteralPath $last)) { return $last }
    return $OutFile
}

# Every playable song under the folders for one instrument: Title, Key, Level (the instrument's chart difficulty,
# $null if unknown), Folder, Instruments and Detail (the Instruments tooltip). Songs without a chart for the instrument
# are left out, and so are duplicate titles (the first one wins).
function Read-Library($Roots, [string]$Instrument = 'drums') {
    $parts = @(foreach ($root in $Roots) { [CloneHeroAP.SongScanner]::Scan([string]$root) })
    return Select-Library $parts $Instrument
}

# The same from folder scans already made (one ScanResult per folder).
function Select-Library($Parts, [string]$Instrument) {
    $selection = [CloneHeroAP.SongScanner]::Select([CloneHeroAP.ScanResult[]]@($Parts), $InstrumentKeys[$Instrument])
    $problems = @(foreach ($p in $Parts) { $p.Problems })
    return @{ Songs = @($selection.Songs); Stats = @{ NoChart = $selection.NoChart; Duplicates = $selection.Duplicates; Problems = $problems } }
}

if ($env:CH_SONGLIST_NO_UI) { return }  # tests load the functions above without the window

# ---------------------------------------------------------------- window

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()

# Only the window should show: hide the console this runs in.
[void][CloneHeroAP.SongListWin]::ShowWindow([CloneHeroAP.SongListWin]::GetConsoleWindow(), 0)
trap {
    [void][Windows.Forms.MessageBox]::Show("Something went wrong: $($_.Exception.Message)", 'Build Song List', 'OK', 'Error')
    exit 0
}

$script:File = Get-StartFile
$previous = Read-PlayerYaml $script:File

$form = New-Object Windows.Forms.Form
$form.Text = 'Clone Hero song list for Archipelago'
$form.ClientSize = New-Object Drawing.Size(1000, 750)
$form.MinimumSize = New-Object Drawing.Size(900, 700)
$form.StartPosition = 'CenterScreen'
$form.Font = New-Object Drawing.Font('Segoe UI', 9.5)

function Add-Control($Parent, $Control, [int]$Left, [int]$Top, [int]$Width, [int]$Height = 0) {
    $Control.Left = $Left; $Control.Top = $Top; $Control.Width = $Width
    if ($Height) { $Control.Height = $Height }
    $Parent.Controls.Add($Control); return $Control
}
function New-Text([string]$Text) { $l = New-Object Windows.Forms.Label; $l.Text = $Text; $l.AutoSize = $false; return $l }
function New-ButtonControl([string]$Text) { $b = New-Object Windows.Forms.Button; $b.Text = $Text; $b.Height = 28; return $b }

# --- folders
$folderGroup = Add-Control $form (New-Object Windows.Forms.GroupBox) 12 8 976 128
$folderGroup.Text = 'Song folders to scan'; $folderGroup.Anchor = 'Top,Left,Right'
$folderList = Add-Control $folderGroup (New-Object Windows.Forms.CheckedListBox) 12 22 790 96
$folderList.CheckOnClick = $true; $folderList.Anchor = 'Top,Left,Right'
$addFolder = Add-Control $folderGroup (New-ButtonControl 'Add folder...') 812 22 150
$removeFolder = Add-Control $folderGroup (New-ButtonControl 'Remove') 812 54 150
$scanButton = Add-Control $folderGroup (New-ButtonControl 'Scan') 812 88 150
foreach ($b in $addFolder, $removeFolder, $scanButton) { $b.Anchor = 'Top,Right' }

# --- songs
$songGroup = Add-Control $form (New-Object Windows.Forms.GroupBox) 12 142 618 550
$songGroup.Text = 'Songs (tick the ones to play)'; $songGroup.Anchor = 'Top,Bottom,Left,Right'
[void](Add-Control $songGroup (New-Text 'Search') 12 26 50)
$search = Add-Control $songGroup (New-Object Windows.Forms.TextBox) 64 23 150
[void](Add-Control $songGroup (New-Text 'Instrument') 222 26 72)
$instrumentBox = New-Object Windows.Forms.ComboBox; $instrumentBox.DropDownStyle = 'DropDownList'
$instrumentBox.Items.AddRange([object[]]@($InstrumentNames.get_Values()))
$instrumentBox = Add-Control $songGroup $instrumentBox 294 23 120
[void](Add-Control $songGroup (New-Text 'level at least') 424 26 80)
$minLevel = Add-Control $songGroup (New-Object Windows.Forms.NumericUpDown) 506 23 50
$minLevel.Minimum = 0; $minLevel.Maximum = 6
$selectAll = Add-Control $songGroup (New-ButtonControl 'Select all') 12 54 120
$selectNone = Add-Control $songGroup (New-ButtonControl 'Select none') 138 54 120
$countLabel = Add-Control $songGroup (New-Text '') 270 59 340
$countLabel.Anchor = 'Top,Left,Right'

$table = New-Object Data.DataTable
[void]$table.Columns.Add('Play', [bool])
[void]$table.Columns.Add('Song', [string])
[void]$table.Columns.Add('Instruments', [string])
[void]$table.Columns.Add('Folder', [string])
[void]$table.Columns.Add('Key', [string])
[void]$table.Columns.Add('Level', [int])      # the chosen instrument's level, for the level filter
[void]$table.Columns.Add('Detail', [string])  # the Instruments tooltip
[void]$table.Columns.Add('Picked', [bool])    # Play as it was at the last click on the Play header (its sort)
$HiddenColumns = 'Key', 'Level', 'Detail', 'Picked'
$view = New-Object Data.DataView($table)

$grid = Add-Control $songGroup (New-Object Windows.Forms.DataGridView) 12 88 594 450
$grid.Anchor = 'Top,Bottom,Left,Right'
$grid.AllowUserToAddRows = $false; $grid.AllowUserToDeleteRows = $false; $grid.RowHeadersVisible = $false
$grid.SelectionMode = 'FullRowSelect'; $grid.AutoSizeColumnsMode = 'Fill'; $grid.BackgroundColor = [Drawing.SystemColors]::Window
$grid.DataSource = $view
$grid.Add_DataBindingComplete({
    if (-not $grid.Columns['Key'].Visible) { return }
    foreach ($name in $HiddenColumns) { $grid.Columns[$name].Visible = $false }
    foreach ($name in 'Song', 'Instruments', 'Folder') { $grid.Columns[$name].ReadOnly = $true }
    $grid.Columns['Play'].SortMode = 'Programmatic'
    $grid.Columns['Play'].ToolTipText = 'Click to sort the ticked songs first (click again: last)'
    $grid.Columns['Instruments'].ToolTipText = $InstrumentLegend
    $grid.Columns['Play'].FillWeight = 12; $grid.Columns['Song'].FillWeight = 100
    $grid.Columns['Instruments'].FillWeight = 26; $grid.Columns['Folder'].FillWeight = 40
})
$grid.Add_CellToolTipTextNeeded({
    param($sender, $e)
    if ($e.RowIndex -ge 0 -and $grid.Columns[$e.ColumnIndex].Name -eq 'Instruments') {
        $e.ToolTipText = [string]$grid.Rows[$e.RowIndex].Cells['Detail'].Value
    }
})
$grid.Add_CurrentCellDirtyStateChanged({ if ($grid.IsCurrentCellDirty) { [void]$grid.CommitEdit('Commit') } })
$grid.Add_CellValueChanged({ Update-Count })

# --- options
$optGroup = Add-Control $form (New-Object Windows.Forms.GroupBox) 638 142 350 550
$optGroup.Text = 'Options'; $optGroup.Anchor = 'Top,Bottom,Right'
$script:row = 0
function Add-Option([string]$Label, $Control, [int]$Width = 150) {
    $top = 24 + $script:row * 31
    [void](Add-Control $optGroup (New-Text $Label) 12 ($top + 3) 178)
    [void](Add-Control $optGroup $Control 190 $top $Width)
    $script:row++
    return $Control
}
function New-Combo($Items) { $c = New-Object Windows.Forms.ComboBox; $c.DropDownStyle = 'DropDownList'; $c.Items.AddRange([object[]]$Items); return $c }
function New-Number([int]$Min, [int]$Max) { $n = New-Object Windows.Forms.NumericUpDown; $n.Minimum = $Min; $n.Maximum = $Max; return $n }

$slotBox = Add-Option 'Player name (required)' (New-Object Windows.Forms.TextBox)
$tips = New-Object Windows.Forms.ToolTip
$tips.SetToolTip($slotBox, 'Your player name in the room: the name you connect with in the Clone Hero Client. Must be unique among the players.')
# Grey hint text inside the empty box (EM_SETCUEBANNER)
Add-Type -Namespace ChSongList -Name Native -MemberDefinition '[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr h, int msg, IntPtr w, string l);'
$slotBox.Add_HandleCreated({ [void][ChSongList.Native]::SendMessage($slotBox.Handle, 0x1501, [IntPtr]1, 'your name in the room') })
$difficultyBox = Add-Option 'Difficulty' (New-Combo @('easy', 'medium', 'hard', 'expert'))
$countBox = Add-Option 'Songs in the seed (0 = all)' (New-Number 0 500) 70
$startBox = Add-Option 'Starting songs' (New-Number 1 20) 70
$visibilityBox = Add-Option 'Song visibility' (New-Combo @('hidden', 'visible'))
$accuracyBox = Add-Option 'Clear needs accuracy (%)' (New-Number 0 100) 70

[void](Add-Control $optGroup (New-Text 'Star checks') 12 (27 + $script:row * 31) 178)
$starBoxes = @()
for ($i = 1; $i -le 7; $i++) {
    $cb = New-Object Windows.Forms.CheckBox; $cb.Text = "$i"; $cb.AutoSize = $true
    $starBoxes += Add-Control $optGroup $cb (190 + (($i - 1) % 4) * 38) (24 + $script:row * 31 + [math]::Floor(($i - 1) / 4) * 22) 36
}
$script:row += 2
$fcBox = New-Object Windows.Forms.CheckBox; $fcBox.Text = 'Full combo checks'; $fcBox.AutoSize = $true
[void](Add-Control $optGroup $fcBox 12 (24 + $script:row * 31) 170)
$deathBox = New-Object Windows.Forms.CheckBox; $deathBox.Text = 'DeathLink'; $deathBox.AutoSize = $true
[void](Add-Control $optGroup $deathBox 190 (24 + $script:row * 31) 140); $script:row++
$trapBox = Add-Option 'Traps / gifts (% of filler)' (New-Number 0 100) 70
$giftBox = Add-Control $optGroup (New-Number 0 100) 270 (24 + ($script:row - 1) * 31) 70

$goalBox = Add-Option 'Goal' (New-Combo @('setlist', 'clears', 'stars', 'full_combos'))
$goalSongBox = Add-Option 'Goal song (empty = random)' (New-Object Windows.Forms.ComboBox)
$goalSongBox.DropDownWidth = 420
$piecesBox = Add-Option 'Setlist Pieces' (New-Number 1 100) 70
$requiredBox = Add-Option 'Pieces needed (%)' (New-Number 1 100) 70
$goalCountBox = Add-Option 'Goal song count (0 = all)' (New-Number 0 500) 70
$goalStarsBox = Add-Option 'Goal stars' (New-Number 1 7) 70
$note = Add-Control $optGroup (New-Text 'Every other option is in the saved file, explained.') 12 (28 + $script:row * 31) 326 20
$note.ForeColor = [Drawing.Color]::DimGray

function Update-GoalFields {
    $goal = [string]$goalBox.SelectedItem
    foreach ($box in $goalSongBox, $piecesBox, $requiredBox) { $box.Enabled = ($goal -eq 'setlist') }
    $goalCountBox.Enabled = ($goal -ne 'setlist')
    $goalStarsBox.Enabled = ($goal -eq 'stars')
}
$goalBox.Add_SelectedIndexChanged({ Update-GoalFields })

# --- bottom
$saveButton = Add-Control $form (New-ButtonControl 'Save') 12 706 110 32
$saveAsButton = Add-Control $form (New-ButtonControl 'Save as...') 128 706 110 32
$openButton = Add-Control $form (New-ButtonControl 'Show file') 244 706 110 32
$status = Add-Control $form (New-Text '') 364 712 624 36
foreach ($c in $saveButton, $saveAsButton, $openButton, $status) { $c.Anchor = 'Bottom,Left' }
$status.Anchor = 'Bottom,Left,Right'

# ---------------------------------------------------------------- behaviour

$script:Options = @{}
$script:Missing = @()

function Get-Option([string]$Key) {
    if ($previous -and $previous.Options.ContainsKey($Key)) { return $previous.Options[$Key] }
    return ($OptionDefs | Where-Object { $_.Key -eq $Key }).Default
}
function Set-Number($Box, $Value) { $n = 0; if ([int]::TryParse([string]$Value, [ref]$n)) { $Box.Value = [math]::Min($Box.Maximum, [math]::Max($Box.Minimum, $n)) } }
function Set-Choice($Box, $Value) { $i = $Box.Items.IndexOf([string]$Value); if ($i -lt 0) { $i = 0 }; $Box.SelectedIndex = $i }
function Test-True($Value) { return [string]$Value -in @('True', 'true', '1', 'yes', 'on') }

$slotBox.Text = if ($previous -and $previous.Slot) { $previous.Slot } else { '' }
Set-Choice $difficultyBox (Get-Option 'difficulty')
$script:Instrument = [string](Get-Option 'instrument')
if (-not $InstrumentNames.Contains($script:Instrument)) { $script:Instrument = 'drums' }
$instrumentBox.SelectedIndex = @($InstrumentNames.get_Keys()).IndexOf($script:Instrument)
Set-Number $countBox (Get-Option 'song_count')
Set-Number $startBox (Get-Option 'starting_songs')
Set-Choice $visibilityBox (Get-Option 'song_visibility')
Set-Number $accuracyBox (Get-Option 'clear_minimum_accuracy')
$stars = @(Get-Option 'star_checks')
for ($i = 1; $i -le 7; $i++) { $starBoxes[$i - 1].Checked = $stars -contains $(if ($i -eq 1) { '1 Star' } else { "$i Stars" }) }
$fcBox.Checked = Test-True (Get-Option 'full_combo_checks')
$deathBox.Checked = Test-True (Get-Option 'death_link')
Set-Number $trapBox (Get-Option 'trap_chance')
Set-Number $giftBox (Get-Option 'gift_chance')
Set-Choice $goalBox (Get-Option 'goal')
$goalSongBox.Text = [string](Get-Option 'goal_song')
Set-Number $piecesBox (Get-Option 'setlist_pieces')
Set-Number $requiredBox (Get-Option 'setlist_pieces_required')
Set-Number $goalCountBox (Get-Option 'goal_song_count')
Set-Number $goalStarsBox (Get-Option 'goal_stars')
Update-GoalFields

foreach ($f in Get-StartFolders) { [void]$folderList.Items.Add($f.Path, $f.Checked) }

function Get-Folders {
    $list = @()
    for ($i = 0; $i -lt $folderList.Items.Count; $i++) {
        $list += [pscustomobject]@{ Path = [string]$folderList.Items[$i]; Checked = $folderList.GetItemChecked($i) }
    }
    return $list
}

# The grid keeps the row with focus in an open edit: the table only sees its tick once that edit is ended.
# Without this the top row (focused at start) could stay ticked in the saved list while showing unticked.
function Complete-GridEdit {
    [void]$grid.EndEdit()
    $form.BindingContext.get_Item($view).EndCurrentEdit()  # get_Item: an index of $view would be unrolled
}

function Update-Count {
    Complete-GridEdit
    $selected = [int]$table.Compute('Count(Song)', 'Play = true')
    $countLabel.Text = "$selected selected of $($table.Rows.Count) songs ($($view.Count) shown)"
}

function Update-Filter {
    $parts = @()
    $text = $search.Text.Trim()
    if ($text) { $parts += "Song LIKE '%" + (($text -replace "'", "''") -replace '([\[\]\*%])', '[$1]') + "%'" }
    if ($minLevel.Value -gt 0) { $parts += "Level >= $([int]$minLevel.Value)" }
    $view.RowFilter = $parts -join ' AND '

    # Without a filter the buttons act on every song: say so
    if ($parts.Count) { $selectAll.Text = 'Select shown'; $selectNone.Text = 'Unselect shown' }
    else { $selectAll.Text = 'Select all'; $selectNone.Text = 'Select none' }
    Update-Count
}
$search.Add_TextChanged({ Update-Filter })
$minLevel.Add_ValueChanged({ Update-Filter })

# Scans are kept per folder: ticking folders on and off or changing the instrument doesn't read the disk again.
# The Scan button reads every ticked folder again.
$script:Scans = @{}

function Invoke-Scan([switch]$Again) {
    Complete-GridEdit
    $roots = @(Get-Folders | Where-Object Checked | ForEach-Object Path)
    Save-Folders (Get-Folders)
    if ($Again) { $script:Scans = @{} }

    $todo = @($roots | Where-Object { -not $script:Scans.ContainsKey($_) })
    if ($todo.Count) {
        $busy = @($folderGroup, $songGroup, $saveButton, $saveAsButton)
        foreach ($c in $busy) { $c.Enabled = $false }
        $form.UseWaitCursor = $true
        try {
            foreach ($root in $todo) {
                $task = [CloneHeroAP.SongScanner]::ScanAsync($root)
                while (-not $task.Wait(100)) {
                    $status.Text = "Scanning $root... $([CloneHeroAP.SongScanner]::Read) of $([CloneHeroAP.SongScanner]::Found) songs read."
                    [Windows.Forms.Application]::DoEvents()
                }
                $script:Scans[$root] = $task.Result
            }
        } finally {
            foreach ($c in $busy) { $c.Enabled = $true }
            $form.UseWaitCursor = $false
        }
    }
    Show-Library
}

# Fills the song table from the folder scans, for the chosen instrument.
function Show-Library {
    Complete-GridEdit
    $roots = @(Get-Folders | Where-Object Checked | ForEach-Object Path)

    # Keep what's ticked now; on the first scan, what the saved YAML had (or everything, without one)
    $wanted = @{}
    if ($table.Rows.Count) {
        foreach ($r in $table.Rows) { if ($r['Play']) { $wanted[$r['Key']] = $true } }
    } elseif ($previous -and $previous.Songs.Count) {
        foreach ($t in $previous.Songs) { $wanted[(Get-SongKey $t)] = $true }
    }
    $selectEverything = -not $table.Rows.Count -and -not ($previous -and $previous.Songs.Count)

    $library = Select-Library @($roots | Where-Object { $script:Scans.ContainsKey($_) } | ForEach-Object { $script:Scans[$_] }) $script:Instrument

    $table.BeginLoadData()
    $table.Rows.Clear()
    foreach ($s in $library.Songs) {
        $level = if ($null -eq $s.Level) { [DBNull]::Value } else { $s.Level }
        [void]$table.Rows.Add(($selectEverything -or $wanted.ContainsKey($s.Key)), $s.Title, $s.Instruments, $s.Folder, $s.Key, $level, $s.Detail, $false)
    }
    $table.EndLoadData()
    $view.Sort = 'Song ASC'
    if ($grid.Columns['Play']) { $grid.Columns['Play'].HeaderCell.SortGlyphDirection = 'None' }

    $found = @{}; foreach ($s in $library.Songs) { $found[$s.Key] = $true }
    $script:Missing = @($wanted.Keys | Where-Object { -not $found.ContainsKey($_) })

    $notes = @("Found $($library.Songs.Count) songs with a $($InstrumentNames[$script:Instrument].ToLower()) chart.")
    if ($library.Stats.NoChart) { $notes += "$($library.Stats.NoChart) without one left out." }
    if ($library.Stats.Duplicates) { $notes += "$($library.Stats.Duplicates) duplicates left out." }
    if ($library.Stats.Problems.Count) { $notes += "$($library.Stats.Problems.Count) couldn't be read." }
    if ($script:Missing.Count) { $notes += "$($script:Missing.Count) songs from your saved list aren't in these folders." }
    $status.Text = $notes -join ' '
    Update-Filter
}

$scanButton.Add_Click({ Invoke-Scan -Again })
$instrumentBox.Add_SelectedIndexChanged({
    $script:Instrument = @($InstrumentNames.get_Keys())[$instrumentBox.SelectedIndex]
    if ($script:Ready) { Show-Library }
})
$folderList.Add_ItemCheck({ $form.BeginInvoke([Action]{ Invoke-Scan }) | Out-Null })

$addFolder.Add_Click({
    $dialog = New-Object Windows.Forms.FolderBrowserDialog
    $dialog.Description = 'Pick a folder with Clone Hero songs (subfolders are scanned too)'
    if ($dialog.ShowDialog() -eq 'OK') {
        $existing = @(Get-Folders | ForEach-Object Path)
        if ($existing -notcontains $dialog.SelectedPath) { [void]$folderList.Items.Add($dialog.SelectedPath, $true) }
        Invoke-Scan
    }
})

$removeFolder.Add_Click({
    if ($folderList.SelectedIndex -ge 0) { $folderList.Items.RemoveAt($folderList.SelectedIndex); Invoke-Scan }
})

function Set-ShownPlay([bool]$Value) {
    Complete-GridEdit
    foreach ($r in @($view)) { $r['Play'] = $Value }
    Update-Count
}
$selectAll.Add_Click({ Set-ShownPlay $true })
$selectNone.Add_Click({ Set-ShownPlay $false })

# Clicking the Play header sorts the ticked songs first (again: last). The order is taken at the click, so songs don't
# jump around while you tick them.
$grid.Add_ColumnHeaderMouseClick({
    param($sender, $e)
    $play = $grid.Columns['Play'].HeaderCell
    if ($grid.Columns[$e.ColumnIndex].Name -ne 'Play') { $play.SortGlyphDirection = 'None'; return }
    Complete-GridEdit
    $tickedFirst = $play.SortGlyphDirection -ne 'Descending'
    $view.Sort = 'Song ASC'
    foreach ($r in $table.Rows) { $r['Picked'] = $r['Play'] }
    $view.Sort = if ($tickedFirst) { 'Picked DESC, Song ASC' } else { 'Picked ASC, Song ASC' }
    foreach ($c in $grid.Columns) { $c.HeaderCell.SortGlyphDirection = 'None' }
    $play.SortGlyphDirection = if ($tickedFirst) { 'Descending' } else { 'Ascending' }
})

$goalSongBox.Add_DropDown({
    Complete-GridEdit
    $goalSongBox.Items.Clear()
    [void]$goalSongBox.Items.Add('')
    foreach ($r in $table.Select('Play = true', 'Song ASC')) { [void]$goalSongBox.Items.Add($r['Song']) }
})

function Save-PlayerFile([string]$Path) {
    Complete-GridEdit
    $titles = @($table.Select('Play = true', 'Song ASC') | ForEach-Object { $_['Song'] })
    $problems = @()
    if (-not $slotBox.Text.Trim()) { $problems += 'Enter your player name: the name you will connect to the room with.' }
    if (-not $titles.Count) { $problems += 'Tick at least one song.' }
    elseif ($startBox.Value -ge $titles.Count) { $problems += "Starting songs ($($startBox.Value)) must be fewer than the songs you ticked ($($titles.Count))." }
    $goalSong = $goalSongBox.Text.Trim()
    if ($goalBox.SelectedItem -eq 'setlist' -and $goalSong -and -not ($titles | Where-Object { (Get-SongKey $_) -eq (Get-SongKey $goalSong) })) {
        $problems += "The goal song isn't one of the ticked songs."
    }
    if ($problems.Count) { [void][Windows.Forms.MessageBox]::Show(($problems -join "`r`n"), 'Build Song List', 'OK', 'Warning'); return }

    if ($script:Missing.Count) {
        $answer = [Windows.Forms.MessageBox]::Show("$($script:Missing.Count) songs from your saved list aren't in the scanned folders, so they'll be left out. Save anyway?",
            'Build Song List', 'YesNo', 'Question')
        if ($answer -ne 'Yes') { return }
    }

    $options = @{}
    if ($previous) { foreach ($k in $previous.Options.Keys) { $options[$k] = $previous.Options[$k] } }  # keep hand edits
    $options['instrument'] = $script:Instrument
    $options['difficulty'] = [string]$difficultyBox.SelectedItem
    $options['song_count'] = [int]$countBox.Value
    $options['starting_songs'] = [int]$startBox.Value
    $options['song_visibility'] = [string]$visibilityBox.SelectedItem
    $options['clear_minimum_accuracy'] = [int]$accuracyBox.Value
    $options['star_checks'] = @(for ($i = 1; $i -le 7; $i++) { if ($starBoxes[$i - 1].Checked) { if ($i -eq 1) { '1 Star' } else { "$i Stars" } } })
    $options['full_combo_checks'] = [bool]$fcBox.Checked
    $options['death_link'] = [bool]$deathBox.Checked
    $options['trap_chance'] = [int]$trapBox.Value
    $options['gift_chance'] = [int]$giftBox.Value
    $options['goal'] = [string]$goalBox.SelectedItem
    $options['goal_song'] = $goalSong
    $options['setlist_pieces'] = [int]$piecesBox.Value
    $options['setlist_pieces_required'] = [int]$requiredBox.Value
    $options['goal_song_count'] = [int]$goalCountBox.Value
    $options['goal_stars'] = [int]$goalStarsBox.Value

    $hadFile = Test-Path -LiteralPath $Path
    Write-PlayerYaml $Path $slotBox.Text.Trim() $titles $options
    $script:File = $Path
    Save-State 'last_file' $Path
    $script:Missing = @()
    $status.Text = "Saved $($titles.Count) songs to $Path" + $(if ($hadFile) { ' (the previous version is kept as .bak).' } else { '.' })
}

$saveButton.Add_Click({ Save-PlayerFile $script:File })

$saveAsButton.Add_Click({
    $dialog = New-Object Windows.Forms.SaveFileDialog
    $dialog.Filter = 'Archipelago player file (*.yaml)|*.yaml|All files|*.*'
    $dialog.InitialDirectory = Split-Path $script:File
    $dialog.FileName = Split-Path $script:File -Leaf
    if ($dialog.ShowDialog() -eq 'OK') { Save-PlayerFile $dialog.FileName }
})

$openButton.Add_Click({
    if (Test-Path -LiteralPath $script:File) { Start-Process explorer.exe "/select,`"$script:File`"" }
    else { Start-Process explorer.exe "`"$(Split-Path $script:File)`"" }
})

$form.Add_Shown({ $form.Activate(); $script:Ready = $true; Invoke-Scan })
[void]$form.ShowDialog()
