# Tests Clone Hero AP Setup.bat's install logic on fake folders (no window, nothing outside a temp folder).
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File test\setup\test_setup.ps1 [path to release folder]
param([string]$Release = (Join-Path $PSScriptRoot '..\..\dist\release'))
$ErrorActionPreference = 'Stop'

$root = Join-Path ([IO.Path]::GetTempPath()) ("chap_setup_test_" + [guid]::NewGuid().ToString('N'))
$game = Join-Path $root 'Games\Clone Hero'
$ap = Join-Path $root 'Archipelago'
New-Item -ItemType Directory -Force -Path "$game\Clone Hero_Data", $ap, "$root\Local", "$root\Roaming\net.clonehero\ch_launcher" | Out-Null
'exe' | Set-Content "$game\Clone Hero.exe"
'not the real one' | Set-Content "$game\GameAssembly.dll"
'{"version": "v9.9.9-test"}' | Set-Content "$game\Clone Hero_Data\version.json"
'exe' | Set-Content "$ap\ArchipelagoLauncher.exe"
@{ installs = @(@{ directoryPath = $game }, @{ directoryPath = "$root\missing" }) } | ConvertTo-Json -Depth 3 |
    Set-Content "$root\Roaming\net.clonehero\ch_launcher\game_installs.json"
$gameFiles = @(Get-ChildItem -LiteralPath $game -Recurse -Force | ForEach-Object FullName)

$env:LOCALAPPDATA = "$root\Local"
$env:APPDATA = "$root\Roaming"
$env:CH_BAT = (Resolve-Path (Join-Path $Release 'Clone Hero AP Setup.bat')).Path
$env:CH_SETUP_NO_UI = '1'
$script = Join-Path $root 'setup.ps1'
Copy-Item $env:CH_BAT $script
. $script

$failures = 0
function Check([string]$Name, [bool]$Ok) {
    if ($Ok) { Write-Host "ok   $Name" } else { Write-Host "FAIL $Name" -ForegroundColor Red; $script:failures++ }
}
function Has([string]$Rel) { Test-Path -LiteralPath (Join-Path $game $Rel) }

try {
    # Finding things
    $installs = @(Get-CloneHeroInstalls)
    Check 'launcher install found, missing one skipped' ($installs.Count -eq 1 -and $installs[0].Path -eq $game -and $installs[0].Source -eq 'Clone Hero Launcher')
    Check 'game version read' ((Get-GameVersion $game) -eq 'v9.9.9-test')
    Check 'unknown build is not tested' (-not (Test-TestedBuild $game))
    Check 'v1.1+ build can use the mod' (Test-ModCapable $game)
    $old = Join-Path $root 'Games\Old Clone Hero'
    New-Item -ItemType Directory -Force -Path $old | Out-Null
    'exe' | Set-Content "$old\Clone Hero.exe"
    Check 'old build (no GameAssembly.dll): no mod, no error' (-not (Test-ModCapable $old) -and -not (Test-TestedBuild $old))
    $older = Join-Path $root 'Games\Older v1.1'
    New-Item -ItemType Directory -Force -Path "$older\Clone Hero_Data" | Out-Null
    'exe' | Set-Content "$older\Clone Hero.exe"; 'dll' | Set-Content "$older\GameAssembly.dll"
    '{"version": "v1.1.0.6161-final"}' | Set-Content "$older\Clone Hero_Data\version.json"
    Check 'v1.1 before 6169: no mod' (-not (Test-ModCapable $older))
    '{"version": "v1.1.0.6170-final"}' | Set-Content "$older\Clone Hero_Data\version.json"
    Check 'newer build: mod allowed, not tested' ((Test-ModCapable $older) -and -not (Test-TestedBuild $older))
    Check 'not running' (-not (Test-GameRunning $game))
    Check 'bundled mod version' ((Get-DllVersion (Get-Bundled 'CloneHeroAP.dll')) -match '^\d+\.\d+\.\d+$')
    Check 'bundled apworld version' ((Get-ApworldVersion (Get-Bundled 'clone_hero.apworld')) -match '^\d+\.\d+\.\d+$')

    # apworld
    $state = Get-SetupState; $state | Add-Member -NotePropertyName ap_dir -NotePropertyValue $ap -Force; Save-SetupState $state
    Check 'remembered Archipelago folder wins' ((Find-Archipelago) -eq $ap)
    Check 'apworld not installed' ($null -eq (Get-ApworldVersion (Get-InstalledApworld $ap)))
    Install-Apworld $ap | Out-Null
    Check 'apworld installed' ((Get-ApworldVersion (Get-InstalledApworld $ap)) -eq (Get-ApworldVersion (Get-Bundled 'clone_hero.apworld')))

    # Clean install
    $s = Get-ModState $game
    Check 'clean game: nothing installed' (-not $s.Installed -and -not $s.HasBepInEx -and -not $s.On)
    $msg = Install-Mod $game
    $s = Get-ModState $game
    Check 'install: mod, BepInEx, loader' ($s.Installed -and $s.HasBepInEx -and $s.On -and $s.OwnsBepInEx)
    Check 'install: first-start notice' ($msg -like '*first start*')
    Check 'install: BepInEx version' ($s.BepInExVersion -eq $BepInExVersion)
    Check 'install: dotnet + doorstop' ((Has 'dotnet') -and (Has 'doorstop_config.ini') -and (Has '.doorstop_version'))
    Check 'install: no changelog.txt' (-not (Has 'changelog.txt'))
    Check 'install: console off' ((Get-Content (Join-Path $game 'BepInEx\config\BepInEx.cfg') -Raw) -match 'Enabled = false')
    Check 'install: record' ((Read-InstallRecord $game).owns_bepinex -eq $true)

    # Off / on
    Set-ModOn $game $false | Out-Null
    $s = Get-ModState $game
    Check 'off: loader renamed' (-not $s.On -and $s.Off)
    Set-ModOn $game $true | Out-Null
    $s = Get-ModState $game
    Check 'on: loader back' ($s.On -and -not $s.Off)

    # Update / reinstall keeps the user's BepInEx config
    Add-Content (Join-Path $game 'BepInEx\config\BepInEx.cfg') '# user edit'
    Set-ModOn $game $false | Out-Null
    $msg = Install-Mod $game
    Check 'reinstall: quick (no first-start notice)' ($msg -eq 'Installed.')
    Check 'reinstall: turns mods back on' ((Get-ModState $game).On)
    Check 'reinstall: config kept' ((Get-Content (Join-Path $game 'BepInEx\config\BepInEx.cfg') -Raw) -match 'user edit')

    # Uninstall with another plugin, keeping BepInEx
    New-Item -ItemType Directory -Force (Join-Path $game 'BepInEx\plugins\OtherMod') | Out-Null
    Check 'other plugins listed' ((Get-OtherPlugins $game) -contains 'OtherMod')
    Uninstall-Mod $game $false | Out-Null
    Check 'uninstall (keep): mod gone, BepInEx + other mod stay' (-not (Has 'BepInEx\plugins\CloneHeroAP') -and (Has 'BepInEx\plugins\OtherMod') -and (Has 'winhttp.dll'))

    # Reinstall on top of our kept BepInEx, then full uninstall
    Install-Mod $game | Out-Null
    Check 'reinstall over kept BepInEx' ((Get-ModState $game).Installed)
    Uninstall-Mod $game $true | Out-Null
    $left = @(Get-ChildItem -LiteralPath $game -Recurse -Force | ForEach-Object FullName)
    $diff = @(Compare-Object $gameFiles $left)
    $diff | ForEach-Object { Write-Host "     $($_.SideIndicator) $($_.InputObject)" }
    Check 'full uninstall: exactly the original game files remain' ($diff.Count -eq 0)

    # Someone else's BepInEx, different version: refuse
    New-Item -ItemType Directory -Force (Join-Path $game 'BepInEx\core') | Out-Null
    'fake' | Set-Content (Join-Path $game 'BepInEx\core\BepInEx.Unity.IL2CPP.dll')
    'fake' | Set-Content (Join-Path $game 'BepInEx\core\BepInEx.Core.dll')
    $refused = $false
    try { Install-Mod $game | Out-Null } catch { $refused = $_.Exception.Message -like '*different BepInEx*' }
    Check 'foreign BepInEx (other version): refused' $refused
    Check 'foreign BepInEx: untouched' (-not (Has 'BepInEx\plugins\CloneHeroAP') -and -not (Has 'winhttp.dll'))
    Remove-Item -LiteralPath (Join-Path $game 'BepInEx') -Recurse -Force

    # Someone else's BepInEx, same version: add the mod only, and leave BepInEx on uninstall
    $zip = [IO.Compression.ZipFile]::OpenRead((Get-Bundled 'BepInEx-*.zip'))
    try {
        New-Item -ItemType Directory -Force (Join-Path $game 'BepInEx\core') | Out-Null
        foreach ($name in 'BepInEx/core/BepInEx.Core.dll', 'BepInEx/core/BepInEx.Unity.IL2CPP.dll', 'winhttp.dll') {
            [IO.Compression.ZipFileExtensions]::ExtractToFile($zip.GetEntry($name), (Join-Path $game $name), $true)
        }
    } finally { $zip.Dispose() }
    Install-Mod $game | Out-Null
    $s = Get-ModState $game
    Check 'foreign BepInEx (same version): mod added, not owned' ($s.Installed -and -not $s.OwnsBepInEx)
    Check 'foreign BepInEx: no dotnet copied over it' (-not (Has 'dotnet'))
    Uninstall-Mod $game $true | Out-Null
    Check 'foreign BepInEx: uninstall leaves it' ((Has 'BepInEx\core\BepInEx.Core.dll') -and (Has 'winhttp.dll') -and -not (Has 'BepInEx\plugins\CloneHeroAP'))
} finally {
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}

if ($failures) { Write-Host "$failures failed" -ForegroundColor Red; exit 1 }
Write-Host 'all passed'
