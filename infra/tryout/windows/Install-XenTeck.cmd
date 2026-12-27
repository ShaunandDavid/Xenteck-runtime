@echo off
title Install XenTeck
rem Double-click this file on a Windows 10 or 11 computer to put the XenTeck tryout version on it, or to
rem update one this file installed. What it does is written out below, in PowerShell (docs/TRYOUT.md).
set "XENTECK_FILE=%~f0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$t = [IO.File]::ReadAllText($env:XENTECK_FILE); & ([ScriptBlock]::Create($t.Substring($t.LastIndexOf('#### from here'))))"
set "XENTECK_CODE=%ERRORLEVEL%"
if not defined XENTECK_AUTO pause
exit /b %XENTECK_CODE%

#### from here on it is PowerShell (Windows' own 5.1)
# It asks for nothing but Windows' own permission, once, when the computer has no Linux side (WSL) yet.
# Everything of XenTeck's goes into a Linux of its own named XenTeck; a Linux that is already here is not
# touched. No key is asked for, read or carried: that is the window's APIs screen, afterwards.
#   XENTECK_REF   another branch or commit to install (the tests use it)
#   XENTECK_AUTO  no question at the end and no restart (the tests use it)
#   XENTECK_RESTART  act as if Windows wants its restart after the Linux side went on (the tests use it)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$env:WSL_UTF8 = '1'
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }

$Name = 'XenTeck'
$Repo = 'https://github.com/ShaunandDavid/Xenteck-runtime.git'
$Ref = if ($env:XENTECK_REF) { $env:XENTECK_REF } else { 'claude/runtime-build' }
$Mine = Join-Path $env:LOCALAPPDATA 'XenTeck'
$Wsl = Join-Path $env:SystemRoot 'System32\wsl.exe'
$Again = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce'
$Started = Get-Date

function Say($text) { Write-Host $text }
function Step($number, $text) { Write-Host ''; Write-Host "[$number of 6] $text" -ForegroundColor Cyan }
function Stop-Here($text) { Write-Host ''; Write-Host $text -ForegroundColor Yellow; Write-Host ''; exit 1 }

# Run one script in XenTeck's Linux. It goes over as plain letters, so no quote or line end is changed on the way.
function Linux($user, $script) {
    $body = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($script -replace "`r", '')))
    $line = 'f=$(mktemp) && echo ' + $body + ' | base64 -d > $f && bash $f < /dev/null; code=$?; rm -f $f; exit $code'
    & $Wsl -d $Name -u $user --cd / -e bash -c $line | Out-Host
    return $LASTEXITCODE
}

# What Windows' Linux side answers to a question, as lines; none when it is not there or does not know the question.
function Ask-Wsl {
    if (-not (Test-Path $Wsl)) { return @() }
    $before = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $said = @(& $Wsl $args 2>$null) } catch { $said = @() } finally { $ErrorActionPreference = $before }
    if ($LASTEXITCODE -ne 0) { return @() }
    return @($said | ForEach-Object { ($_ -replace "`0", '').Trim() })
}

function Wsl-Version {
    if (((Ask-Wsl --version) -join ' ') -match '\d+\.\d+\.\d+') { return [version]$Matches[0] }
    return $null
}

function Installed { return (Ask-Wsl -l -q) -contains $Name }

function Listening($port) { return [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) }

# Windows' own permission box, for these commands only.
function As-Administrator($commands) {
    $code = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($commands))
    try {
        $done = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -WindowStyle Minimized -ArgumentList "-NoProfile -ExecutionPolicy Bypass -EncodedCommand $code"
    } catch { Stop-Here 'Windows asked for permission and did not get it, so nothing was changed. Run this again and press Yes.' }
    return $done.ExitCode
}

Say ''
Say 'XenTeck for this computer'
Say 'The first time takes about 10 to 30 minutes, most of it downloading; an update takes a few. This window says when it is done.'

Step 1 'Looking at this computer'
if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -and $env:PROCESSOR_ARCHITEW6432 -ne 'AMD64') {
    Stop-Here 'This computer has an ARM processor. XenTeck needs an Intel or AMD one.' }
if ([Environment]::OSVersion.Version.Build -lt 19041) { Stop-Here 'This Windows is too old. XenTeck needs Windows 11, or Windows 10 with its updates.' }
$computer = Get-CimInstance Win32_ComputerSystem
$memory = [math]::Round($computer.TotalPhysicalMemory / 1GB, 1)
$drive = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$((Split-Path $env:LOCALAPPDATA -Qualifier))'"
$room = [math]::Round($drive.FreeSpace / 1GB)
Say "Memory: $memory GB. Free on $($drive.DeviceID) $room GB."
if ($memory -lt 7) { Stop-Here "XenTeck needs 8 GB of memory. This computer has $memory." }
$have = (Wsl-Version) -and (Installed)
if (-not $have -and $room -lt 15) { Stop-Here "XenTeck needs 15 GB free on $($drive.DeviceID) and there are $room. Free some up, then run this again." }
if (-not $computer.HypervisorPresent -and -not (@(Get-CimInstance Win32_Processor).VirtualizationFirmwareEnabled -contains $true)) {
    Stop-Here "Virtualization is switched off in this computer's start-up settings (BIOS). Switch it on there (it is called Virtualization, VT-x, AMD-V or SVM), then run this again." }
if ($have -and (Listening 8765)) { Stop-Here 'XenTeck is open. Close its black window first, then run this again to update it.' }
if (-not $have -and ((Listening 8765) -or (Listening 8888) -or (Listening 3128))) {
    Stop-Here 'Something on this computer already uses the doors XenTeck needs (8765, 8888 or 3128). If XenTeck was put here another way, use that one.' }

Step 2 "Windows' Linux side"
New-Item -ItemType Directory -Force $Mine | Out-Null
$kept = Join-Path $Mine 'Install-XenTeck.cmd'
if ($env:XENTECK_FILE -ne $kept) { Copy-Item -Force $env:XENTECK_FILE $kept }
$version = Wsl-Version
if (-not $version -or $version -lt [version]'2.4.4') {
    Say 'Windows will ask for permission once. Press Yes.'
    $code = As-Administrator @'
$wsl = "$env:SystemRoot\System32\wsl.exe"
$env:WSL_UTF8 = '1'
if (Test-Path $wsl) { & $wsl --install --no-distribution }
foreach ($part in 'VirtualMachinePlatform', 'Microsoft-Windows-Subsystem-Linux') {
    dism.exe /online /enable-feature /featurename:$part /all /norestart /quiet
}
& $wsl --update --web-download
exit 0
'@
    $waiting = Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending'
    if ($env:XENTECK_RESTART) { $waiting = $true }
    $version = Wsl-Version
    if ($waiting -or -not $version) {
        New-Item -Path $Again -Force -ErrorAction SilentlyContinue | Out-Null
        Set-ItemProperty -Path $Again -Name 'XenTeck' -Value "cmd.exe /c `"`"$kept`"`""
        Say ''
        Say 'Windows has to restart once to finish this part. After you sign in again, this goes on by itself.'
        if ($env:XENTECK_AUTO) { exit 3010 }
        Read-Host 'Save your work, then press Enter to restart now (or close this window and restart when you like)' | Out-Null
        Restart-Computer -Force
        exit 3010
    }
    if ($version -lt [version]'2.4.4') { Stop-Here "Windows' Linux side is version $version and could not be updated. Run Windows Update, then run this again." }
}
Say "Ready (WSL $version)."

Step 3 'A Linux of its own for XenTeck'
if (Installed) { Say 'It is here already.' }
else {
    & $Wsl --install Ubuntu-24.04 --name $Name --no-launch
    if ($LASTEXITCODE -ne 0 -or -not (Installed)) { Stop-Here "Windows could not add it (see the lines above). Restart the computer and run this again; what is done stays done." }
}
$code = Linux 'root' @'
set -euo pipefail
id xenteck >/dev/null 2>&1 || useradd --create-home --shell /bin/bash --uid 1000 xenteck
new="$(printf '[boot]\nsystemd=true\n\n[user]\ndefault=xenteck\n')"
[ "$(cat /etc/wsl.conf 2>/dev/null)" = "$new" ] || { printf '%s\n' "$new" > /etc/wsl.conf; touch /run/xenteck-restart; }
'@
if ($code -ne 0) { Stop-Here 'Setting up its Linux failed (see the lines above).' }
$code = Linux 'root' '[ ! -e /run/xenteck-restart ]'
if ($code -ne 0) { & $Wsl --terminate $Name | Out-Null }
$code = Linux 'root' @'
for _ in $(seq 90); do systemctl show-environment >/dev/null 2>&1 && [ -d /run/systemd/system ] && exit 0; sleep 1; done
echo "its services did not start"; exit 1
'@
if ($code -ne 0) { Stop-Here 'Its Linux did not start properly. Restart the computer and run this again.' }
Say 'Ready.'

Step 4 "XenTeck's parts: the program, the terminal's sandbox, Chrome, the search service (the long one)"
$code = Linux 'root' @'
set -euo pipefail
command -v git >/dev/null && command -v curl >/dev/null || { export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq --no-install-recommends git curl ca-certificates >/dev/null; }
'@
if ($code -eq 0) {
    $code = Linux 'xenteck' (@'
set -euo pipefail
mkdir -p "$HOME/xenteck-runtime"; cd "$HOME/xenteck-runtime"
[ -d .git ] || git init -q
git fetch -q --depth 1 '@REPO@' '@REF@'
git reset -q --hard FETCH_HEAD
echo "The program: $(git log -1 --format='%h, %cd' --date=short)"
'@ -replace '@REPO@', $Repo -replace '@REF@', $Ref) }
if ($code -eq 0) { $code = Linux 'root' 'XENTECK_USER=xenteck /home/xenteck/xenteck-runtime/infra/tryout/setup.sh 2>&1 | tee /var/log/xenteck-setup.log | grep -E "^[0-9]/[0-9] |rror|ailed|denied" ; exit ${PIPESTATUS[0]}' }
if ($code -eq 0) { $code = Linux 'xenteck' 'set -euo pipefail; ~/xenteck-runtime/infra/tryout/app.sh' }
if ($code -ne 0) { Stop-Here 'This part did not finish (see the lines above). Often it is the internet dropping out: run this again and it goes on from here.' }

Step 5 'Trying everything once with a pretend model (no key, no cost), and trying to break out'
$code = Linux 'xenteck' 'cd ~/xenteck-runtime && .venv/bin/python -u scripts/tryout_rehearsal.py 2>&1 | tee ~/rehearsal.log; exit ${PIPESTATUS[0]}'
$passed = $code -eq 0

Step 6 'The icon'
$icon = Join-Path $Mine 'xenteck.ico'
$letters = (& $Wsl -d $Name -u xenteck --cd / -e base64 -w0 /home/xenteck/xenteck-runtime/infra/tryout/windows/xenteck.ico) -join ''
[IO.File]::WriteAllBytes($icon, [Convert]::FromBase64String($letters))
$shell = New-Object -ComObject WScript.Shell
foreach ($place in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) {
    $link = $shell.CreateShortcut((Join-Path $place 'XenTeck.lnk'))
    $link.TargetPath = $Wsl
    $link.Arguments = "-d $Name -u xenteck --cd ~ -- bash -lc `"~/xenteck-runtime/infra/tryout/start.sh`""
    $link.WorkingDirectory = $env:USERPROFILE
    $link.IconLocation = "$icon,0"
    $link.Description = 'Open the XenTeck window'
    $link.Save()
}
Say 'XenTeck is on the desktop.'

Say ''
$minutes = [math]::Ceiling(((Get-Date) - $Started).TotalMinutes)
if (-not $passed) { Stop-Here "It is installed, but the try-out above did not pass, so do not trust it yet. The lines marked WRONG say what. (It took $minutes minutes.)" }
Write-Host "Done, and everything passed. It took $minutes minutes." -ForegroundColor Green
Say 'Double-click XenTeck on the desktop. The first time, it asks for your API key: paste it there and press Test and save.'
Say 'Nothing from another computer comes along: chats, preferences, skills and connected apps start empty here.'
Say 'To update it later, close its window and run this file again.'
exit 0
