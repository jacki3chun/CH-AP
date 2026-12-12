# Tests Build Song List.bat's song reading and YAML writing on fake folders (no window).
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File test\setup\test_songlist.ps1 [path to the .bat]
param([string]$Bat = (Join-Path $PSScriptRoot '..\..\tools\Build Song List.bat'))
$ErrorActionPreference = 'Stop'

$root = Join-Path ([IO.Path]::GetTempPath()) ("chap_songlist_test_" + [guid]::NewGuid().ToString('N'))
$here = Join-Path $root 'Release'
New-Item -ItemType Directory -Force -Path "$here\songs", "$root\Local", "$root\Other" | Out-Null
Copy-Item -LiteralPath (Resolve-Path $Bat).Path -Destination "$here\Build Song List.bat"

function New-FakeSong([string]$Dir, [string]$Ini) {
    New-Item -ItemType Directory -Force -Path $Dir | Out-Null
    [IO.File]::WriteAllText((Join-Path $Dir 'song.ini'), $Ini)
}
New-FakeSong "$here\songs\A" "[song]`nartist = Band`nname = Hit`ndiff_drums = 3`npro_drums = True`ndiff_bass = 1"
New-FakeSong "$here\songs\B" "[song]`nartist = Band`nname = No Drums`ndiff_drums = -1"
New-FakeSong "$here\songs\C" "[Song]`nartist = <color=red>Tagged</color>`nname = Song`n"
New-FakeSong "$here\songs\D\deeper" "[song]`nartist = band`nname = HIT`ndiff_drums = 5"   # duplicate title
New-FakeSong "$here\songs\Quote - Fallback" "[song]`ndiff_drums = 2"                   # name from folder
New-FakeSong "$root\Other\E" "[song]`nartist = Other`nname = Place`ndiff_drums = 6`ndiff_guitar = 2`ndiff_bass = -1"

$env:LOCALAPPDATA = "$root\Local"
$env:CH_BAT = "$here\Build Song List.bat"
$env:CH_SONGLIST_NO_UI = '1'
$script = Join-Path $root 'songlist.ps1'
Copy-Item $env:CH_BAT $script
. $script

$failures = 0
function Check([string]$Name, [bool]$Ok) {
    if ($Ok) { Write-Host "ok   $Name" } else { Write-Host "FAIL $Name" -ForegroundColor Red; $script:failures++ }
}

try {
    # Folders
    Check 'songs folder has songs' (Test-HasSongs $SongsDir)
    Check 'empty folder has none' (-not (Test-HasSongs "$root\Local"))
    $start = @(Get-StartFolders)
    Check 'start folders: the songs folder next to the bat' ($start.Count -eq 1 -and $start[0].Path -eq $SongsDir -and $start[0].Checked)
    Save-Folders @([pscustomobject]@{ Path = "$root\Other"; Checked = $false }, [pscustomobject]@{ Path = "$root\gone"; Checked = $true })
    $start = @(Get-StartFolders)
    Check 'start folders: remembered ones win, missing ones dropped' ($start.Count -eq 1 -and $start[0].Path -eq "$root\Other" -and -not $start[0].Checked)

    # Library
    $lib = Read-Library @($SongsDir, "$root\Other")
    $titles = @($lib.Songs | ForEach-Object Title)
    Check 'titles' ((($titles | Sort-Object) -join '|') -eq 'Band - Hit|Other - Place|Quote - Fallback|Tagged - Song')
    Check 'no drums chart left out' ($lib.Stats.NoChart -eq 1)
    Check 'duplicate left out' ($lib.Stats.Duplicates -eq 1)
    Check 'drums level read' (($lib.Songs | Where-Object Title -eq 'Other - Place').Level -eq 6)
    Check 'unknown level is null' ($null -eq ($lib.Songs | Where-Object Title -eq 'Tagged - Song').Level)
    Check 'instruments: letters' (($lib.Songs | Where-Object Title -eq 'Other - Place').Instruments -eq 'G D')
    Check 'instruments: pro drums' (($lib.Songs | Where-Object Title -eq 'Band - Hit').Instruments -eq 'B PD')
    Check 'instruments: unknown' (($lib.Songs | Where-Object Title -eq 'Tagged - Song').Instruments -eq '?')
    Check 'instruments: levels in the tooltip' (($lib.Songs | Where-Object Title -eq 'Band - Hit').Detail -eq "Bass: level 1`nPro Drums: level 3")
    $guitar = Read-Library @("$root\Other") 'guitar'
    Check 'guitar: level from diff_guitar' (@($guitar.Songs).Count -eq 1 -and $guitar.Songs[0].Level -eq 2)
    $bass = Read-Library @("$root\Other") 'bass'
    Check 'bass: no chart left out' (@($bass.Songs).Count -eq 0 -and $bass.Stats.NoChart -eq 1)

    # YAML round trip, with awkward titles
    $songs = @('Band - Hit', 'AC/DC - "Quoted" \ Back', "Ünïcödé - It's: #1", 'Brackets - [Live] {2}')
    $opts = @{ difficulty = 'easy'; song_count = 0; star_checks = @('1 Star', '7 Stars'); full_combo_checks = $false; goal_song = 'Band - Hit'; minimum_speed = '90' }
    Write-PlayerYaml $OutFile 'Tester{number}' $songs $opts
    $back = Read-PlayerYaml $OutFile
    Check 'yaml: slot' ($back.Slot -eq 'Tester{number}')
    Check 'yaml: songs' ((@($back.Songs) -join '|') -eq ($songs -join '|'))
    Check 'yaml: choice' ($back.Options['difficulty'] -eq 'easy')
    Check 'yaml: number' ($back.Options['song_count'] -eq '0')
    Check 'yaml: list' ((@($back.Options['star_checks']) -join '|') -eq '1 Star|7 Stars')
    Check 'yaml: bool' ($back.Options['full_combo_checks'] -eq 'false')
    Check 'yaml: string' ($back.Options['goal_song'] -eq 'Band - Hit')
    Check 'yaml: kept other option' ($back.Options['minimum_speed'] -eq '90')
    Check 'yaml: defaults written' ($back.Options['goal_stars'] -eq '5' -and $back.Options['existing_scores'] -eq 'ignore')
    $text = [IO.File]::ReadAllText($OutFile)
    Check 'yaml: has explanations' ($text -match '# With No Fail on: lowest accuracy')
    Check 'yaml: no BOM' ([IO.File]::ReadAllBytes($OutFile)[0] -ne 0xEF)
    Check 'yaml: default name Player.yaml' ((Split-Path $OutFile -Leaf) -eq 'Player.yaml')
    Check 'yaml: no folder paths in it' (-not $text.Contains($SongsDir) -and -not $text.Contains($env:USERNAME))
    Check 'start file: Player.yaml without a saved one' ((Get-StartFile) -eq $OutFile)
    Save-State 'last_file' "$root\Other\Mine.yaml"; 'x' | Set-Content "$root\Other\Mine.yaml"
    Check 'start file: the last saved one' ((Get-StartFile) -eq "$root\Other\Mine.yaml")
    Check 'state: folders kept next to last_file' (@(Get-StartFolders)[0].Path -eq "$root\Other")

    Write-PlayerYaml $OutFile 'Tester' @('Band - Hit') @{}
    Check 'yaml: previous kept as .bak' ((Read-PlayerYaml "$OutFile.bak").Songs.Count -eq 4)

    # A hand-edited file in other YAML styles
    [IO.File]::WriteAllText($OutFile, @"
name: Hand
game: Clone Hero
Clone Hero:
  song_list:
  - 'Single - Quoted'
  -   "Double - Quoted"
  star_checks:
    - 3 Stars
  goal: stars   # comment
"@)
    $hand = Read-PlayerYaml $OutFile
    Check 'hand yaml: songs' ((@($hand.Songs) -join '|') -eq 'Single - Quoted|Double - Quoted')
    Check 'hand yaml: block list' ((@($hand.Options['star_checks']) -join '|') -eq '3 Stars')
    Check 'hand yaml: trailing comment' ($hand.Options['goal'] -eq 'stars')

    # Does the generator accept what we write? (parse with Python's YAML, as Archipelago does)
    Write-PlayerYaml $OutFile 'Tester' $songs $opts
    cmd /c 'python -c "import yaml" 2>nul'
    if ($LASTEXITCODE) { Write-Host 'skip python yaml check (no PyYAML)' } else {
    $py = & python -c "import sys, yaml; d = yaml.safe_load(open(sys.argv[1], encoding='utf-8')); o = d['Clone Hero']; print(d['name'], len(o['song_list']), o['song_list'][1], o['star_checks'], o['full_combo_checks'], o['goal_song'])" $OutFile 2>&1
    Check "python yaml parses it: $py" ("$py" -eq 'Tester 4 AC/DC - "Quoted" \ Back [''1 Star'', ''7 Stars''] False Band - Hit')
    }
} finally {
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}

if ($failures) { Write-Host "$failures failed" -ForegroundColor Red; exit 1 }
Write-Host 'all passed'
