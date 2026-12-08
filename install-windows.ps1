<#
One-step install of the media server on Windows 11 (the Razer).

How to run it: right-click this file -> "Run with PowerShell". (Or, in
PowerShell: powershell -ExecutionPolicy Bypass -File .\install-windows.ps1)
It asks Windows for administrator rights, then:

  1. Checks the NVIDIA graphics card and driver (the Windows driver is what
     the containers use).
  2. Installs WSL 2 with Ubuntu (Microsoft's built-in Linux), if missing.
     The first time, Windows needs a restart: run this file again after it.
  3. Installs Docker Desktop (if missing) and starts it.
  4. Optionally installs Tailscale, for watching away from home.
  5. Lets phones and TVs at home reach the server (Windows Firewall rule for
     ports 3000 and 8000 on private networks) and keeps the Razer awake while
     plugged in (you're asked first).
  6. Inside Ubuntu: installs Git and the GitHub app, signs you in to GitHub
     (the code is private), downloads or updates the code in
     ~/clean-homemedia, and runs install.sh, which writes the settings,
     starts everything and prints the address and the setup code.

Safe to run again: it skips what's already done. Running it again later is
also how you update the server.
#>
param(
    # The WSL Linux to use. Ubuntu is the default; any WSL distribution works.
    [string]$Distro = "Ubuntu",
    # Your videos folder, e.g. D:\Media. Without it, a folder picker opens.
    [string]$Media = "",
    [switch]$Tailscale,
    [switch]$NoTailscale,
    # Don't ask questions; take the defaults.
    [switch]$Yes
)

# "Continue", not "Stop": Windows PowerShell 5.1 turns any message a program
# prints on its error output into a fatal error under "Stop". Every step
# checks its own result instead.
$ErrorActionPreference = "Continue"
$env:WSL_UTF8 = "1"   # so "wsl --list" output can be read as text
$Repo = "ulisesanon/clean-homemedia"

function Say($text) { Write-Host ""; Write-Host "==> $text" -ForegroundColor Cyan }
function Info($text) { Write-Host "    $text" }
function Warn($text) { Write-Host "    ! $text" -ForegroundColor Yellow }
function Stop-Install($text) {
    Write-Host ""
    Write-Host "Stopped: $text" -ForegroundColor Red
    if (-not $Yes) { Read-Host "Press Enter to close" | Out-Null }
    exit 1
}
function Ask-YesNo($question, $default) {
    if ($Yes) { return $default }
    $hint = if ($default) { "Y/n" } else { "y/N" }
    $answer = Read-Host "    $question ($hint)"
    if ([string]::IsNullOrWhiteSpace($answer)) { return $default }
    return $answer -match '^[Yy]'
}
function Has-Command($name) { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }

# ---------------------------------------------------- administrator rights ---
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    $argsList = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Distro", $Distro)
    if ($Media) { $argsList += @("-Media", "`"$Media`"") }
    if ($Tailscale) { $argsList += "-Tailscale" }
    if ($NoTailscale) { $argsList += "-NoTailscale" }
    if ($Yes) { $argsList += "-Yes" }
    Start-Process powershell -Verb RunAs -ArgumentList $argsList
    exit 0
}

Say "Media server installer for Windows"

# --------------------------------------------------------- 1. NVIDIA card ---
Say "1. Graphics card"
$nvidia = Get-CimInstance Win32_VideoController | Where-Object { $_.Name -match "NVIDIA" } | Select-Object -First 1
if ($nvidia) {
    Info "Found: $($nvidia.Name) (driver $($nvidia.DriverVersion))"
    Info "Containers use this Windows driver. Keep it updated with the NVIDIA app."
} else {
    Info "No NVIDIA card found: video conversion will use the processor."
}

# ---------------------------------------------------------------- 2. WSL ---
Say "2. WSL (Linux inside Windows)"
& wsl.exe --status *> $null
if ($LASTEXITCODE -ne 0) {
    Info "Installing WSL 2..."
    & wsl.exe --install --no-distribution
    if ($LASTEXITCODE -ne 0) { Stop-Install "couldn't install WSL 2 (see the message above). Check the internet connection and that virtualization is turned on in the BIOS, then run this file again." }
    Say "Restart needed"
    Info "Windows needs a restart to finish installing WSL. Restart, then run this file again."
    if (-not $Yes) { Read-Host "Press Enter to close" | Out-Null }
    exit 0
}
& wsl.exe --update *> $null
$distros = (& wsl.exe --list --quiet) -replace "`0", "" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
if ($distros -notcontains $Distro) {
    Info "Installing $Distro. When it asks, choose a user name and password for Linux"
    Info "(they're only for Linux; you'll need the password for 'sudo')."
    Info "When you then see a Linux prompt (ending in `$), type exit and press Enter."
    & wsl.exe --install -d $Distro
    if ($LASTEXITCODE -ne 0) { Stop-Install "couldn't install $Distro. Restart Windows and run this file again." }
    $distros = (& wsl.exe --list --quiet) -replace "`0", "" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
    if ($distros -notcontains $Distro) { Stop-Install "$Distro isn't ready yet. Open it once from the Start menu to finish its setup, then run this file again." }
}
Info "$Distro is installed."

# ------------------------------------------------------ 3. Docker Desktop ---
Say "3. Docker Desktop"
$dockerExe = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
if (-not (Test-Path $dockerExe)) {
    if (-not (Has-Command winget)) { Stop-Install "winget is missing. Install 'App Installer' from the Microsoft Store, then run this file again." }
    Info "Installing Docker Desktop (a few minutes)..."
    & winget install -e --id Docker.DockerDesktop --accept-source-agreements --accept-package-agreements
    if (-not (Test-Path $dockerExe)) { Stop-Install "Docker Desktop didn't install. Install it from docker.com, then run this file again." }
    Warn "If Docker Desktop asks you to sign out or restart, do that, then run this file again."
}
if (-not (Get-Process "Docker Desktop" -ErrorAction SilentlyContinue)) {
    Info "Starting Docker Desktop (accept its terms if it asks)..."
    Start-Process $dockerExe
}

# Docker Desktop shares Docker with the default WSL Linux by itself; for any
# other one the person ticks it in Docker Desktop's settings (we wait for it).
$dockerReady = $false
for ($i = 0; $i -lt 60; $i++) {
    & wsl.exe -d $Distro -- docker info *> $null
    if ($LASTEXITCODE -eq 0) { $dockerReady = $true; break }
    if ($i -eq 6) {
        Warn "Waiting for Docker in $Distro. In Docker Desktop, open Settings -> Resources ->"
        Warn "WSL integration, turn on '$Distro', and click 'Apply & restart'."
    }
    Start-Sleep -Seconds 5
}
if (-not $dockerReady) { Stop-Install "Docker isn't reachable from $Distro (see the step above), then run this file again." }
Info "Docker Desktop is running and reachable from $Distro."

# ---------------------------------------------------------- 4. Tailscale ---
Say "4. Remote access (Tailscale)"
$tailscaleExe = Join-Path $env:ProgramFiles "Tailscale\tailscale.exe"
$wantTailscale = $false
if ($Tailscale) { $wantTailscale = $true }
elseif (-not $NoTailscale) {
    $wantTailscale = Ask-YesNo "Set up Tailscale so you can watch away from home (free; needs a Tailscale account)?" (Test-Path $tailscaleExe)
}
if ($wantTailscale -and -not (Test-Path $tailscaleExe)) {
    Info "Installing Tailscale..."
    & winget install -e --id Tailscale.Tailscale --accept-source-agreements --accept-package-agreements
    if (-not (Test-Path $tailscaleExe)) { Warn "Tailscale didn't install; skipping it."; $wantTailscale = $false }
}
if ($wantTailscale) {
    Info "Make sure MagicDNS and 'Enable HTTPS' are on at https://login.tailscale.com/admin/dns"
}

# ------------------------------------------------ 5. Firewall and sleep ---
Say "5. Home network and power"
$openLan = Ask-YesNo "Let phones, tablets and TVs at home open it (home Wi-Fi, plain http)?" $true
if ($openLan) {
    $ruleName = "Media server (ports 3000 and 8000)"
    if (-not (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue)) {
        try {
            New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Protocol TCP `
                -LocalPort 3000, 8000 -Profile Private -Action Allow -ErrorAction Stop | Out-Null
            Info "Allowed ports 3000 and 8000 on private (home) networks in Windows Firewall."
        } catch {
            # Stop-Install keeps the window open, so the reason can be read.
            Stop-Install "couldn't add the Windows Firewall rule: $($_.Exception.Message)"
        }
    }
    $netProfile = Get-NetConnectionProfile | Where-Object { $_.IPv4Connectivity -eq "Internet" } | Select-Object -First 1
    if ($netProfile -and $netProfile.NetworkCategory -ne "Private") {
        Warn "Your network '$($netProfile.Name)' is set to Public, so other devices can't connect."
        Warn "Settings -> Network & internet -> your Wi-Fi/Ethernet -> Network profile type: Private."
    }
}
else {
    # Declined this time: take away the rule an earlier run added.
    Get-NetFirewallRule -DisplayName "Media server (ports 3000 and 8000)" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
}
if (Ask-YesNo "Keep the Razer awake while it's plugged in (needed for a server)?" $true) {
    & powercfg /change standby-timeout-ac 0
    & powercfg /change hibernate-timeout-ac 0
    Info "The Razer won't sleep while plugged in."
}

# ----------------------------------------------------- media folder ---
if (-not $Media) {
    if ($Yes) { Stop-Install "give your videos folder with -Media D:\Media" }
    Info "Choose the folder with your videos in the window that opens."
    Add-Type -AssemblyName System.Windows.Forms
    $picker = New-Object System.Windows.Forms.FolderBrowserDialog
    $picker.Description = "Choose the folder with your videos"
    if ($picker.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { $Media = $picker.SelectedPath }
}

# ------------------------------------------- 6. Code and install.sh in WSL ---
Say "6. Getting the code and starting the server (inside $Distro)"
$flags = @("--yes")
if ($Media) { $flags += "--media '" + ($Media -replace "'", "'\''") + "'" }
if ($openLan) { $flags += "--lan" } else { $flags += "--no-lan" }
if ($wantTailscale) { $flags += "--tailscale" } else { $flags += "--no-tailscale" }
$flagText = $flags -join " "

# Runs as your normal Linux user. "sudo" asks for the Linux password you chose.
$script = @"
set -e
if ! command -v git >/dev/null || ! command -v gh >/dev/null; then
    echo '    Installing Git and the GitHub app (asks for your Linux password)...'
    if command -v apt-get >/dev/null; then sudo apt-get update -qq && sudo apt-get install -y -qq git gh curl
    elif command -v dnf >/dev/null; then sudo dnf install -y -q git gh curl
    else echo 'Install git and gh yourself, then run this again.'; exit 1; fi
fi
if ! gh auth status >/dev/null 2>&1; then
    echo '    Sign in to GitHub (the code is private). Choose GitHub.com, HTTPS, and "Login with a web browser".'
    gh auth login --hostname github.com --git-protocol https --web
    gh auth setup-git
fi
cd ~
if [ -d clean-homemedia/.git ]; then
    echo '    Updating the code...'
    git -C clean-homemedia pull --ff-only
else
    gh repo clone $Repo clean-homemedia
fi
cd clean-homemedia
./install.sh $flagText
"@ -replace "`r", ""

# Handed over as a file: passing a long script with quotes on the command line
# gets mangled by Windows PowerShell 5.1.
$tmpScript = Join-Path $env:TEMP "mediaserver-install.sh"
[IO.File]::WriteAllText($tmpScript, $script, (New-Object Text.UTF8Encoding $false))
$wslScript = (& wsl.exe -d $Distro -- wslpath -a $tmpScript.Replace("\", "/")) -replace "`r", ""
& wsl.exe -d $Distro -- bash -l $wslScript.Trim()
$result = $LASTEXITCODE
Remove-Item $tmpScript -ErrorAction SilentlyContinue
if ($result -ne 0) { Stop-Install "the Linux part stopped (see the message above). Fix it and run this file again." }

Info ""
Info "Docker Desktop must be running for the server to work. In Docker Desktop:"
Info "Settings -> General -> 'Start Docker Desktop when you sign in to your computer'."
if (-not $Yes) { Read-Host "Press Enter to close" | Out-Null }
