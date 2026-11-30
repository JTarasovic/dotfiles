# One-time Windows user environment setup. Runs under Windows PowerShell or pwsh.
#
# XDG_CONFIG_HOME=~/.config makes nvim, gh and other XDG-aware tools read the
# same ~/.config layout chezmoi manages on Linux (otherwise nvim reads
# %LOCALAPPDATA%\nvim and gh reads %APPDATA%\GitHub CLI).
$ErrorActionPreference = 'Stop'

$xdg = Join-Path $HOME '.config'

# gh moves to $XDG_CONFIG_HOME/gh. hosts.yml (logged-in host/user; the token is
# in Credential Manager) isn't managed by chezmoi, so carry it over or gh
# reports "not logged in". config.yml is managed and gets written by apply.
$oldGh = Join-Path $env:APPDATA 'GitHub CLI\hosts.yml'
$newGh = Join-Path $xdg 'gh\hosts.yml'
if ((Test-Path -LiteralPath $oldGh) -and -not (Test-Path -LiteralPath $newGh)) {
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $newGh) | Out-Null
    Copy-Item -LiteralPath $oldGh -Destination $newGh
    Write-Host "windows-env: copied gh hosts.yml to $newGh"
}

if ([Environment]::GetEnvironmentVariable('XDG_CONFIG_HOME', 'User') -ne $xdg) {
    [Environment]::SetEnvironmentVariable('XDG_CONFIG_HOME', $xdg, 'User')
    Write-Host "windows-env: set User XDG_CONFIG_HOME=$xdg (open a new terminal to pick it up)"
}
$env:XDG_CONFIG_HOME = $xdg
