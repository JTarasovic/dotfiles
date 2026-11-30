# One-time Windows user environment setup (run by pwsh; see [interpreters.ps1]).
# Idempotent: editing this file makes chezmoi run it again.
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

# mise shims on the User PATH, so GUI apps, git hooks and a `chezmoi apply` run
# outside a mise-activated shell still find mise tools (templates gate on
# lookPath "starship"/"delta"/...). The registry value is read raw and written
# back as REG_EXPAND_SZ so %VAR% entries survive; Environment.SetEnvironmentVariable
# would expand them and store REG_SZ.
$shims = Join-Path $env:LOCALAPPDATA 'mise\shims'
$envKey = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
$path = @($envKey.GetValue('Path', '', 'DoNotExpandEnvironmentNames') -split ';' | Where-Object { $_ })
if ($path -notcontains $shims) {
    $envKey.SetValue('Path', (($path + $shims) -join ';'), 'ExpandString')
    # Tell Explorer the environment changed so new terminals see it without a re-login.
    Add-Type -Namespace Win32 -Name Native -MemberDefinition '[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);'
    $r = [UIntPtr]::Zero
    [Win32.Native]::SendMessageTimeout([IntPtr]0xffff, 0x1A, [UIntPtr]::Zero, 'Environment', 2, 5000, [ref]$r) | Out-Null
    Write-Host "windows-env: appended $shims to User PATH"
}
$envKey.Close()
