<# :
@echo off
rem Clone Hero Archipelago setup: installs, updates and removes the apworld and the Clone Hero mod.
rem Double-click it. Needs only Windows (PowerShell is built in). Keep the "files" folder next to it.
set "CH_BAT=%~f0"
powershell -NoProfile -STA -ExecutionPolicy Bypass -Command "Invoke-Expression ([IO.File]::ReadAllText($env:CH_BAT))"
if errorlevel 1 pause
exit /b
#>

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem

$Here = Split-Path -Parent $env:CH_BAT
$FilesDir = Join-Path $Here 'files'
$ModName = 'CloneHeroAP'
$RecordName = 'CloneHeroAP_install.json'
$BepInExVersion = '6.0.0-be.793'
$StateDir = Join-Path $env:LOCALAPPDATA 'CloneHeroAP'
$StateFile = Join-Path $StateDir 'setup.json'

# Clone Hero builds the mod was tested on: SHA-256 of GameAssembly.dll -> version.
$TestedBuilds = @{
    'e210d669446fdfde8cdda96419cbbde7e97e1fce18e462453fff01aca25af9fe' = 'v1.1.0.6169'
}
# The oldest Clone Hero the mod works with (it hides locked songs with code found in this build)
$MinBuild = 6169
$MinVersion = 'v1.1.0.6169'

# What BepInEx puts next to Clone Hero.exe. Removed on uninstall only if this setup installed BepInEx.
$BepInExItems = @('BepInEx', 'dotnet', 'winhttp.dll', 'winhttp.dll.disabled', 'doorstop_config.ini', '.doorstop_version')

# ---------------------------------------------------------------- bundled files

function Get-Bundled([string]$Filter) {
    $file = Get-ChildItem -LiteralPath $FilesDir -Filter $Filter -File -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $file) { throw "Missing files\$Filter next to this setup. Download the full Clone Hero Archipelago zip again." }
    return $file.FullName
}

function Get-DllVersion([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    return ([Diagnostics.FileVersionInfo]::GetVersionInfo($Path).ProductVersion -split '\+')[0]
}

function Get-ApworldVersion([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $zip = [IO.Compression.ZipFile]::OpenRead($Path)
    try {
        $entry = $zip.Entries | Where-Object { $_.FullName -match '(^|/)archipelago\.json$' } | Select-Object -First 1
        if (-not $entry) { return 'unknown' }
        $reader = New-Object IO.StreamReader($entry.Open())
        try { return [string](($reader.ReadToEnd() | ConvertFrom-Json).world_version) } finally { $reader.Dispose() }
    } finally { $zip.Dispose() }
}

# ---------------------------------------------------------------- remembered choices

function Get-SetupState {
    if (Test-Path -LiteralPath $StateFile) {
        try { return Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json } catch { }
    }
    return [pscustomobject]@{ ap_dir = $null; game_dirs = @(); selected = $null }
}

function Save-SetupState($State) {
    New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
    $State | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $StateFile -Encoding UTF8
}

# ---------------------------------------------------------------- Archipelago

function Test-ArchipelagoDir([string]$Dir) {
    return $Dir -and (Test-Path -LiteralPath (Join-Path $Dir 'ArchipelagoLauncher.exe'))
}

function Find-Archipelago {
    $state = Get-SetupState
    if (Test-ArchipelagoDir $state.ap_dir) { return $state.ap_dir }

    $keys = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*'
    foreach ($app in Get-ItemProperty $keys -ErrorAction SilentlyContinue) {
        if ($app.DisplayName -like 'Archipelago*' -and $app.InstallLocation) {
            $dir = $app.InstallLocation.TrimEnd('\')
            if (Test-ArchipelagoDir $dir) { return $dir }
        }
    }

    foreach ($dir in "$env:ProgramData\Archipelago", "$env:LOCALAPPDATA\Programs\Archipelago") {
        if (Test-ArchipelagoDir $dir) { return $dir }
    }
    return $null
}

function Get-InstalledApworld([string]$ApDir) {
    return Join-Path $ApDir 'custom_worlds\clone_hero.apworld'
}

function Install-Apworld([string]$ApDir) {
    $target = Get-InstalledApworld $ApDir
    New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
    Copy-Item -LiteralPath (Get-Bundled 'clone_hero.apworld') -Destination $target -Force
    $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -like 'Archipelago*' })
    if ($running.Count) { return 'Installed. Close and reopen Archipelago to load it.' }
    return 'Installed.'
}

# ---------------------------------------------------------------- Clone Hero

function Test-GameDir([string]$Dir) {
    return $Dir -and (Test-Path -LiteralPath (Join-Path $Dir 'Clone Hero.exe'))
}

function Get-CloneHeroInstalls {
    $found = [ordered]@{}
    $launcher = Join-Path $env:APPDATA 'net.clonehero\ch_launcher\game_installs.json'

    if (Test-Path -LiteralPath $launcher) {
        try {
            foreach ($install in (Get-Content -LiteralPath $launcher -Raw | ConvertFrom-Json).installs) {
                $dir = [string]$install.directoryPath
                if ((Test-GameDir $dir) -and -not $found.Contains($dir.ToLower())) {
                    $found[$dir.ToLower()] = [pscustomobject]@{ Path = $dir; Source = 'Clone Hero Launcher' }
                }
            }
        } catch { }
    }

    foreach ($dir in @((Get-SetupState).game_dirs)) {
        if ((Test-GameDir $dir) -and -not $found.Contains($dir.ToLower())) {
            $found[$dir.ToLower()] = [pscustomobject]@{ Path = $dir; Source = 'added' }
        }
    }
    return @($found.Values)
}

function Get-GameVersion([string]$Game) {
    $file = Join-Path $Game 'Clone Hero_Data\version.json'
    try { return [string](Get-Content -LiteralPath $file -Raw | ConvertFrom-Json).version } catch { return 'unknown version' }
}

# The build number in version.json ("v1.1.0.6169-final" -> 6169), or $null when there is none
function Get-GameBuild([string]$Game) {
    if ((Get-GameVersion $Game) -match '^v?\d+\.\d+\.\d+\.(\d+)') { return [int]$Matches[1] }
    return $null
}

# The mod needs Clone Hero v1.1.0.6169 or newer: older v1.1 builds have the same code under other names, and builds
# before v1.1 (no GameAssembly.dll) can't load it at all
function Test-ModCapable([string]$Game) {
    if (-not (Test-Path -LiteralPath (Join-Path $Game 'GameAssembly.dll'))) { return $false }
    $build = Get-GameBuild $Game
    return $null -eq $build -or $build -ge $MinBuild
}

function Test-TestedBuild([string]$Game) {
    if (-not (Test-ModCapable $Game)) { return $false }
    $hash = (Get-FileHash -LiteralPath (Join-Path $Game 'GameAssembly.dll') -Algorithm SHA256).Hash.ToLower()
    return $TestedBuilds.ContainsKey($hash)
}

function Test-GameRunning([string]$Game) {
    $exe = [IO.Path]::GetFullPath((Join-Path $Game 'Clone Hero.exe'))
    foreach ($p in Get-Process -Name 'Clone Hero' -ErrorAction SilentlyContinue) {
        try { if ($p.Path -and ([IO.Path]::GetFullPath($p.Path) -eq $exe)) { return $true } } catch { return $true }
    }
    return $false
}

function Read-InstallRecord([string]$Game) {
    $file = Join-Path $Game $RecordName
    if (Test-Path -LiteralPath $file) {
        try { return Get-Content -LiteralPath $file -Raw | ConvertFrom-Json } catch { }
    }
    return $null
}

function Get-ModDll([string]$Game) { return Join-Path $Game "BepInEx\plugins\$ModName\$ModName.dll" }

function Get-ModState([string]$Game) {
    $dll = Get-ModDll $Game
    $record = Read-InstallRecord $Game
    return [pscustomobject]@{
        Installed      = Test-Path -LiteralPath $dll
        Version        = Get-DllVersion $dll
        On             = Test-Path -LiteralPath (Join-Path $Game 'winhttp.dll')
        Off            = Test-Path -LiteralPath (Join-Path $Game 'winhttp.dll.disabled')
        HasBepInEx     = Test-Path -LiteralPath (Join-Path $Game 'BepInEx\core\BepInEx.Unity.IL2CPP.dll')
        BepInExVersion = Get-DllVersion (Join-Path $Game 'BepInEx\core\BepInEx.Core.dll')
        OwnsBepInEx    = [bool]($record -and $record.owns_bepinex)
    }
}

function Assert-GameClosed([string]$Game) {
    if (Test-GameRunning $Game) { throw 'Close Clone Hero first.' }
}

function Install-Mod([string]$Game) {
    Assert-GameClosed $Game
    $state = Get-ModState $Game
    $owns = $state.OwnsBepInEx

    if ($state.HasBepInEx -and -not $owns -and $state.BepInExVersion -ne $BepInExVersion) {
        throw "This Clone Hero already has a different BepInEx ($($state.BepInExVersion)) from another mod. " +
              "The mod needs BepInEx $BepInExVersion; this setup won't replace someone else's BepInEx."
    }

    if (-not $state.HasBepInEx) {
        $temp = Join-Path ([IO.Path]::GetTempPath()) ("CloneHeroAP_" + [guid]::NewGuid().ToString('N'))
        try {
            [IO.Compression.ZipFile]::ExtractToDirectory((Get-Bundled 'BepInEx-*.zip'), $temp)
            foreach ($item in Get-ChildItem -LiteralPath $temp -Force) {
                if ($item.Name -eq 'changelog.txt') { continue }  # BepInEx's, not needed in the game folder
                Copy-Item -LiteralPath $item.FullName -Destination $Game -Recurse -Force
            }
        } finally {
            Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
        }
        $owns = $true

        # No BepInEx console window next to the game. BepInEx adds the other settings itself on first start.
        $cfg = Join-Path $Game 'BepInEx\config\BepInEx.cfg'
        if (-not (Test-Path -LiteralPath $cfg)) {
            New-Item -ItemType Directory -Force -Path (Split-Path $cfg) | Out-Null
            Set-Content -LiteralPath $cfg -Encoding UTF8 -Value "[Logging.Console]`r`n`r`nEnabled = false`r`n"
        }
    }

    if (-not (Test-Path -LiteralPath (Join-Path $Game 'winhttp.dll')) -and (Test-Path -LiteralPath (Join-Path $Game 'winhttp.dll.disabled'))) {
        Rename-Item -LiteralPath (Join-Path $Game 'winhttp.dll.disabled') -NewName 'winhttp.dll'
    }

    $dll = Get-ModDll $Game
    New-Item -ItemType Directory -Force -Path (Split-Path $dll) | Out-Null
    Copy-Item -LiteralPath (Get-Bundled "$ModName.dll") -Destination $dll -Force

    $record = [ordered]@{
        mod_version  = Get-DllVersion $dll
        bepinex      = $BepInExVersion
        owns_bepinex = $owns
        installed    = (Get-Date).ToString('s')
    }
    $record | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Game $RecordName) -Encoding UTF8

    if (-not $state.HasBepInEx) {
        return 'Installed. The first start of Clone Hero takes a minute or two (and needs internet) while BepInEx sets itself up.'
    }
    return 'Installed.'
}

function Get-OtherPlugins([string]$Game) {
    $plugins = Join-Path $Game 'BepInEx\plugins'
    return @(Get-ChildItem -LiteralPath $plugins -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne $ModName } | ForEach-Object Name)
}

function Uninstall-Mod([string]$Game, [bool]$RemoveBepInEx = $true) {
    Assert-GameClosed $Game
    $state = Get-ModState $Game

    Remove-Item -LiteralPath (Join-Path $Game "BepInEx\plugins\$ModName") -Recurse -Force -ErrorAction SilentlyContinue

    $message = 'Removed the mod.'
    if ($state.OwnsBepInEx -and $RemoveBepInEx) {
        foreach ($name in $BepInExItems) {
            $path = Join-Path $Game $name
            if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
        }
        $message = 'Removed the mod and BepInEx. Clone Hero is back to normal.'
    } elseif ($state.OwnsBepInEx) {
        # Keep remembering that this setup installed BepInEx, so a later full uninstall still removes it
        $record = [ordered]@{ mod_version = $null; bepinex = $BepInExVersion; owns_bepinex = $true; installed = (Get-Date).ToString('s') }
        $record | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Game $RecordName) -Encoding UTF8
        return 'Removed the mod. BepInEx stays, for your other mods.'
    }

    Remove-Item -LiteralPath (Join-Path $Game $RecordName) -Force -ErrorAction SilentlyContinue
    return $message
}

function Set-ModOn([string]$Game, [bool]$On) {
    Assert-GameClosed $Game
    $loader = Join-Path $Game 'winhttp.dll'
    $off = "$loader.disabled"

    if ($On -and (Test-Path -LiteralPath $off) -and -not (Test-Path -LiteralPath $loader)) {
        Rename-Item -LiteralPath $off -NewName 'winhttp.dll'
    } elseif (-not $On -and (Test-Path -LiteralPath $loader)) {
        Remove-Item -LiteralPath $off -Force -ErrorAction SilentlyContinue
        Rename-Item -LiteralPath $loader -NewName 'winhttp.dll.disabled'
    }

    if ($On) { return 'Mods are on.' }
    return 'Mods are off: Clone Hero starts without BepInEx (and any BepInEx mod).'
}

if ($env:CH_SETUP_NO_UI) { return }  # tests load the functions above without the window

# ---------------------------------------------------------------- window

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()

# Hide the console window this runs in: only the setup window should show (errors still show in message boxes).
Add-Type -Namespace CloneHeroAP -Name Win -MemberDefinition @'
[DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
'@
[void][CloneHeroAP.Win]::ShowWindow([CloneHeroAP.Win]::GetConsoleWindow(), 0)
trap {
    [void][Windows.Forms.MessageBox]::Show("Something went wrong: $($_.Exception.Message)", 'Clone Hero Archipelago Setup', 'OK', 'Error')
    exit 0
}

$form = New-Object Windows.Forms.Form
$form.Text = 'Clone Hero Archipelago Setup'
$form.ClientSize = New-Object Drawing.Size(640, 470)
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.StartPosition = 'CenterScreen'
$form.Font = New-Object Drawing.Font('Segoe UI', 9.5)

function New-Group([string]$Text, [int]$Top, [int]$Height) {
    $g = New-Object Windows.Forms.GroupBox
    $g.Text = $Text; $g.Left = 12; $g.Top = $Top; $g.Width = 616; $g.Height = $Height
    $form.Controls.Add($g); return $g
}
function New-Label($Parent, [int]$Left, [int]$Top, [int]$Width) {
    $l = New-Object Windows.Forms.Label
    $l.Left = $Left; $l.Top = $Top; $l.Width = $Width; $l.Height = 40
    $Parent.Controls.Add($l); return $l
}
function New-Button($Parent, [string]$Text, [int]$Left, [int]$Top, [int]$Width = 110) {
    $b = New-Object Windows.Forms.Button
    $b.Text = $Text; $b.Left = $Left; $b.Top = $Top; $b.Width = $Width; $b.Height = 30
    $Parent.Controls.Add($b); return $b
}

$apGroup = New-Group 'Archipelago' 10 100
$apLabel = New-Label $apGroup 12 24 360
$apInstall = New-Button $apGroup 'Install apworld' 378 26 120
$apBrowse = New-Button $apGroup 'Browse...' 504 26 100

$gameGroup = New-Group 'Clone Hero' 118 110
$gameList = New-Object Windows.Forms.ComboBox
$gameList.DropDownStyle = 'DropDownList'; $gameList.Left = 12; $gameList.Top = 26; $gameList.Width = 486
$gameGroup.Controls.Add($gameList)
$gameBrowse = New-Button $gameGroup 'Browse...' 504 24 100
$gameLabel = New-Label $gameGroup 12 60 590

$modGroup = New-Group 'Mod (in-game song rescans and notifications)' 236 110
$modLabel = New-Label $modGroup 12 24 590
$modInstall = New-Button $modGroup 'Install' 12 68 130
$modUninstall = New-Button $modGroup 'Uninstall' 148 68 130
$modToggle = New-Button $modGroup 'Turn off' 284 68 130

$log = New-Object Windows.Forms.TextBox
$log.Multiline = $true; $log.ReadOnly = $true; $log.ScrollBars = 'Vertical'
$log.Left = 12; $log.Top = 354; $log.Width = 616; $log.Height = 104
$form.Controls.Add($log)

$script:ApDir = $null
$script:Installs = @()

function Write-Log([string]$Text) { $log.AppendText("$Text`r`n") }

function Get-SelectedGame {
    if ($gameList.SelectedIndex -lt 0 -or $gameList.SelectedIndex -ge $script:Installs.Count) { return $null }
    return $script:Installs[$gameList.SelectedIndex].Path
}

function Update-Archipelago {
    $script:ApDir = Find-Archipelago
    $bundled = Get-ApworldVersion (Get-Bundled 'clone_hero.apworld')

    if (-not $script:ApDir) {
        $apLabel.Text = "Archipelago not found. Install it from archipelago.gg, or use Browse."
        $apInstall.Enabled = $false
        return
    }

    $installed = Get-ApworldVersion (Get-InstalledApworld $script:ApDir)
    $apInstall.Enabled = $true
    if (-not $installed) {
        $apLabel.Text = "Found at $($script:ApDir)`r`napworld not installed (this setup has $bundled)"
        $apInstall.Text = 'Install apworld'
    } elseif ($installed -ne $bundled) {
        $apLabel.Text = "Found at $($script:ApDir)`r`napworld $installed installed, $bundled available"
        $apInstall.Text = 'Update apworld'
    } else {
        $apLabel.Text = "Found at $($script:ApDir)`r`napworld $installed installed (up to date)"
        $apInstall.Text = 'Reinstall'
    }
}

function Update-GameList([string]$Select) {
    $script:Installs = @(Get-CloneHeroInstalls)
    $gameList.Items.Clear()
    foreach ($i in $script:Installs) { [void]$gameList.Items.Add("$($i.Path)   ($($i.Source))") }

    if (-not $Select) { $Select = (Get-SetupState).selected }
    $index = 0
    for ($n = 0; $n -lt $script:Installs.Count; $n++) { if ($script:Installs[$n].Path -eq $Select) { $index = $n } }
    if ($script:Installs.Count) { $gameList.SelectedIndex = $index } else { Update-Game }
}

function Update-Game {
    $game = Get-SelectedGame
    $bundled = Get-DllVersion (Get-Bundled "$ModName.dll")

    if (-not $game) {
        $gameLabel.Text = 'No Clone Hero found. Use Browse to pick Clone Hero.exe.'
        $modLabel.Text = ''
        $modInstall.Enabled = $false; $modUninstall.Enabled = $false; $modToggle.Enabled = $false
        return
    }

    if (-not (Test-ModCapable $game)) {
        $gameLabel.Text = "Clone Hero $(Get-GameVersion $game) - too old for the mod: it needs Clone Hero $MinVersion or newer " +
                          "(update it with the Clone Hero Launcher, then pick it here)"
        $modLabel.Text = ''
        $modInstall.Enabled = $false; $modUninstall.Enabled = $false; $modToggle.Enabled = $false
        return
    }

    $tested = Test-TestedBuild $game
    $gameLabel.Text = "Clone Hero $(Get-GameVersion $game)" + $(if ($tested) { ' - tested with the mod' } else { ' - NOT tested with the mod yet' })

    $s = Get-ModState $game
    $modInstall.Enabled = $true
    $modUninstall.Enabled = $s.Installed
    $modToggle.Enabled = $s.Installed -and ($s.On -or $s.Off)
    $modToggle.Text = $(if ($s.On) { 'Turn off' } else { 'Turn on' })

    if (-not $s.Installed) {
        $modLabel.Text = "Not installed (this setup has $bundled)."
        $modInstall.Text = 'Install'
    } else {
        $modLabel.Text = "Installed: $($s.Version)" + $(if ($s.On) { ', on' } else { ', OFF' }) +
                         $(if ($s.Version -ne $bundled) { ". $bundled available." } else { ' (up to date).' })
        $modInstall.Text = $(if ($s.Version -ne $bundled) { 'Update' } else { 'Reinstall' })
    }

    $state = Get-SetupState
    $state | Add-Member -NotePropertyName selected -NotePropertyValue $game -Force
    Save-SetupState $state
}

function Invoke-Action([string]$What, [scriptblock]$Action) {
    $form.Cursor = 'WaitCursor'
    try { Write-Log "$What`: $(& $Action)" }
    catch { Write-Log "$What failed: $($_.Exception.Message)"; [void][Windows.Forms.MessageBox]::Show($_.Exception.Message, $What, 'OK', 'Warning') }
    finally { $form.Cursor = 'Default'; Update-Archipelago; Update-Game }
}

$apInstall.Add_Click({ Invoke-Action 'apworld' { Install-Apworld $script:ApDir } })

$apBrowse.Add_Click({
    $dialog = New-Object Windows.Forms.OpenFileDialog
    $dialog.Title = 'Find ArchipelagoLauncher.exe'; $dialog.Filter = 'Archipelago Launcher|ArchipelagoLauncher.exe'
    if ($dialog.ShowDialog() -eq 'OK') {
        $state = Get-SetupState
        $state | Add-Member -NotePropertyName ap_dir -NotePropertyValue (Split-Path $dialog.FileName) -Force
        Save-SetupState $state
        Update-Archipelago
    }
})

$gameBrowse.Add_Click({
    $dialog = New-Object Windows.Forms.OpenFileDialog
    $dialog.Title = 'Find Clone Hero.exe'; $dialog.Filter = 'Clone Hero|Clone Hero.exe'
    if ($dialog.ShowDialog() -eq 'OK') {
        $dir = Split-Path $dialog.FileName
        $state = Get-SetupState
        $state | Add-Member -NotePropertyName game_dirs -NotePropertyValue (@(@($state.game_dirs) + $dir | Where-Object { $_ } | Select-Object -Unique)) -Force
        Save-SetupState $state
        Update-GameList $dir
    }
})

$gameList.Add_SelectedIndexChanged({ Update-Game })

$modInstall.Add_Click({
    $game = Get-SelectedGame
    if (-not (Test-ModCapable $game)) {
        [void][Windows.Forms.MessageBox]::Show("This Clone Hero ($(Get-GameVersion $game)) is too old for the mod: it needs " +
            "Clone Hero $MinVersion or newer. Update it with the Clone Hero Launcher, then pick it here.", 'Clone Hero version', 'OK', 'Warning')
        return
    }
    if (-not (Test-TestedBuild $game)) {
        $answer = [Windows.Forms.MessageBox]::Show("This Clone Hero version ($(Get-GameVersion $game)) hasn't been tested with the mod. " +
            "It may not work, but it won't harm the game (Uninstall puts everything back). Install anyway?", 'Clone Hero version', 'YesNo', 'Question')
        if ($answer -ne 'Yes') { return }
    }
    Invoke-Action 'Mod' { Install-Mod $game }
})

$modUninstall.Add_Click({
    $game = Get-SelectedGame
    $removeBepInEx = $true
    $others = Get-OtherPlugins $game
    if ((Get-ModState $game).OwnsBepInEx -and $others.Count) {
        $answer = [Windows.Forms.MessageBox]::Show("BepInEx also has other mods: $($others -join ', ').`r`n`r`nRemove BepInEx and those mods too? " +
            "(No keeps BepInEx and your other mods, and removes only the Archipelago mod.)", 'Uninstall', 'YesNoCancel', 'Question')
        if ($answer -eq 'Cancel') { return }
        $removeBepInEx = $answer -eq 'Yes'
    }
    Invoke-Action 'Uninstall' { Uninstall-Mod $game $removeBepInEx }
})

$modToggle.Add_Click({
    $game = Get-SelectedGame
    Invoke-Action 'Mod' { Set-ModOn $game (-not (Get-ModState $game).On) }
})

try {
    Update-Archipelago
    Update-GameList $null
} catch {
    Write-Log "Error: $($_.Exception.Message)"
}

$form.Add_Shown({ $form.Activate() })
[void]$form.ShowDialog()
