# Point pwsh's CurrentUserAllHosts profile at the chezmoi-managed
# ~/.config/powershell/profile.ps1. Runs under Windows PowerShell or pwsh, so it
# resolves pwsh's profile dir itself instead of trusting $PROFILE (5.1's
# $PROFILE points at WindowsPowerShell\). Documents may be OneDrive-redirected;
# GetFolderPath follows that.
$ErrorActionPreference = 'Stop'

$profileDir = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'PowerShell'
$allHosts   = Join-Path $profileDir 'profile.ps1'
$curHost    = Join-Path $profileDir 'Microsoft.PowerShell_profile.ps1'
$shim       = '. (Join-Path $HOME ''.config\powershell\profile.ps1'')'

New-Item -ItemType Directory -Force -Path $profileDir | Out-Null

foreach ($f in @($allHosts, $curHost)) {
    if (-not (Test-Path -LiteralPath $f)) { continue }
    if ((Get-Content -LiteralPath $f -Raw).Trim() -eq $shim) { continue }
    $bak = "$f.pre-chezmoi.bak"
    if (-not (Test-Path -LiteralPath $bak)) {
        Copy-Item -LiteralPath $f -Destination $bak
        Write-Host "pwsh-profile-shim: backed up $f -> $bak"
    }
}

# The current-host profile would load on top of the shim; its contents now live
# in the managed profile.
if (Test-Path -LiteralPath $curHost) { Remove-Item -LiteralPath $curHost }

[IO.File]::WriteAllText($allHosts, "$shim`n")
Write-Host "pwsh-profile-shim: $allHosts -> ~/.config/powershell/profile.ps1"
