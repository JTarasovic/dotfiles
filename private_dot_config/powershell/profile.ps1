# Managed by chezmoi: ~/.config/powershell/profile.ps1
# Loaded by a one-line shim at $PROFILE.CurrentUserAllHosts (written by
# .chezmoiscripts/windows/run_onchange_after_20-pwsh-profile-shim.ps1), so it
# works wherever Documents lives (e.g. OneDrive-redirected).
# Machine-specific lines go in profile.local.ps1 next to this file.

# ── PATH ─────────────────────────────────────────────────────────────────────
# .local\bin and Git\cmd are usually in the User PATH already; Git\bin (bash,
# sh) is not. Only append what's missing.
foreach ($dir in @(
        (Join-Path $HOME '.local\bin'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Git\bin'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Git\cmd'))) {
    if ((Test-Path -LiteralPath $dir) -and
        ($env:PATH -split ';' -notcontains $dir)) {
        $env:PATH += ";$dir"
    }
}

$env:DOTNET_NOLOGO = "1"
$env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"

# Other hosts (e.g. VS Code's extension host) may not load PSReadLine.
if (Get-Module PSReadLine) {
    Set-PSReadLineOption -EditMode vi
    Set-PSReadLineOption -ViModeIndicator Cursor
}

# ── init-shim cache ──────────────────────────────────────────────────────────
# Returns a path; the caller MUST dot-source it at profile scope. Dot-sourcing
# inside this function would scope the prompt function, `mise` wrapper, and
# command-not-found hooks to the function and lose them on return.
function Get-CachedInit {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string] $Name,
        [Parameter(Mandatory)][AllowEmptyString()][string] $ExePath,
        [Parameter(Mandatory)][scriptblock] $Generate
    )

    $dir   = Join-Path $env:LOCALAPPDATA 'pwsh-init'
    $cache = Join-Path $dir "$Name.ps1"
    $keyed = "$cache.key"
    New-Item -ItemType Directory -Force -Path $dir | Out-Null

    # mise-managed tools embed the version in the install path, so path+mtime
    # catches an upgrade without asking the tool its version (another launch).
    # The generator's own text is in the key too: editing how the init is
    # produced must invalidate the cache, which the exe alone would not do.
    $exe = Get-Item -LiteralPath $ExePath -ErrorAction SilentlyContinue
    $gen = [Convert]::ToHexString(
        [Security.Cryptography.SHA256]::HashData(
            [Text.Encoding]::UTF8.GetBytes($Generate.ToString()))).Substring(0, 16)
    $key = if ($exe) { '{0}|{1}|{2}' -f $exe.FullName, $exe.LastWriteTimeUtc.Ticks, $gen } else { '' }

    # Length guard: a truncated cache with a valid key would otherwise read as a
    # hit and silently drop the integration entirely.
    if ($key -and (Test-Path -LiteralPath $cache) -and (Test-Path -LiteralPath $keyed) -and
        (Get-Item -LiteralPath $cache).Length -gt 0 -and
        (Get-Content -LiteralPath $keyed -Raw).Trim() -eq $key) {
        return $cache
    }

    $text = try { & $Generate 2>$null | Out-String } catch { '' }

    if ([string]::IsNullOrWhiteSpace($text)) {
        Write-Warning "Get-CachedInit: '$Name' produced no init output."
        # A stale cache still works; only fall back to a no-op stub if none exists.
        if (-not (Test-Path -LiteralPath $cache)) {
            Set-Content -LiteralPath $cache -Value '' -Encoding utf8NoBOM
        }
        # Key left absent so the next shell retries instead of caching the failure.
        Remove-Item -LiteralPath $keyed -ErrorAction SilentlyContinue
        return $cache
    }

    Set-Content -LiteralPath $cache -Value $text -Encoding utf8NoBOM
    Set-Content -LiteralPath $keyed -Value $key  -Encoding utf8NoBOM
    return $cache
}

# ── deferred startup work ────────────────────────────────────────────────────
# OnIdle first fires once the prompt is live; -MaxTriggerCount 1 makes the
# subscription one-shot and self-unregistering (it otherwise refires forever).
# Non-interactive shells never go idle, so deferred work runs inline there --
# nothing queued here may be something a later profile line depends on.
$script:IsInteractiveShell = -not (
    [Environment]::GetCommandLineArgs() |
        Where-Object { $_ -match '^-(c|Command|f|File|e|ec|EncodedCommand)$' }
)
function Register-DeferredInit {
    param(
        [Parameter(Mandatory)][string] $Name,
        [Parameter(Mandatory)][scriptblock] $Work
    )
    if ($script:IsInteractiveShell) {
        Register-EngineEvent -SourceIdentifier PowerShell.OnIdle -MaxTriggerCount 1 -Action $Work | Out-Null
    } else {
        & $Work
    }
}

# mise must activate first: wt, starship, and gh are all mise-managed and only
# land on PATH afterwards. Prefer the standalone install in ~/.local/bin.
$miseExe = Join-Path $HOME '.local\bin\mise.exe'
if (-not (Test-Path -LiteralPath $miseExe)) {
    $miseExe = (Get-Command mise -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1).Source
}
if ($miseExe) {
    . (Get-CachedInit -Name mise -ExePath $miseExe -Generate { & $miseExe activate pwsh })
}

# mise's github backend authenticates from env only; gh keeps its token in the
# Windows keyring, so hosts.yml has none for mise to find. The keyring hit costs
# ~84ms and nothing in this profile reads the token, so pay for it at the prompt.
# $env: is process-wide, so setting it from the event action reaches this shell.
Register-DeferredInit -Name gh-token -Work {
    if (Get-Command gh -ErrorAction SilentlyContinue) {
        $ghToken = gh auth token 2>$null
        if ($ghToken) { $env:MISE_GITHUB_TOKEN = $ghToken }
    }
}

# wt's init defines the `wt` wrapper (it reads a temp file wt.exe writes, so a
# `wt switch` can change THIS shell's directory) and registers tab completion.
# ~126ms, ~123 of it a second wt spawn purely to emit the completion script.
# Nothing needs either before the prompt.
#
# The promotion loop is load-bearing: an event action runs in a child scope, so
# a function the init defines dies with the action. The completer registers
# session-wide regardless, so without this you would get working Tab completion
# and a `wt` that silently stopped changing directory.
Register-DeferredInit -Name wt-init -Work {
    $wtExe = (Get-Command wt -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1).Source
    if (-not $wtExe) { return }
    $before = @(Get-ChildItem function: | ForEach-Object Name)
    . (Get-CachedInit -Name wt -ExePath $wtExe -Generate { & $wtExe config shell init powershell })
    Get-ChildItem function: | Where-Object { $_.Name -notin $before } | ForEach-Object {
        Set-Item -Path "function:global:$($_.Name)" -Value $_.ScriptBlock
    }
}

if ($env:NO_STARSHIP -ne "1") {
    $starshipExe = (Get-Command starship -ErrorAction SilentlyContinue).Source
    # `starship init powershell` only prints a bootstrap that re-runs starship
    # with --print-full-init; ask for the full init directly to save a launch.
    if ($starshipExe) {
        . (Get-CachedInit -Name starship -ExePath $starshipExe -Generate {
            & $starshipExe init powershell --print-full-init
        })
    }
}

# ── Navigation ──────────────────────────────────────────────────────────────
Remove-Item Alias:cd -Force -ErrorAction SilentlyContinue
function cd {
    if ($args.Count -eq 0) { Push-Location $HOME }
    else                   { Push-Location @args }
}
function .. { Push-Location .. }
function ... { Push-Location ../.. }
function .... { Push-Location ../../.. }
Set-Alias c Clear-Host

# ── Git ──────────────────────────────────────────────────────────────────────
function gs   { git status @args }
function gr   { git reset --hard '@' }
function push { git push @args }

# ── bat ──────────────────────────────────────────────────────────────────────
if (Get-Command bat -ErrorAction SilentlyContinue) {
    Remove-Item Alias:cat -ErrorAction SilentlyContinue
    Set-Alias cat bat
}

# ── chezmoi ──────────────────────────────────────────────────────────────────
if (Get-Command chezmoi -ErrorAction SilentlyContinue) {
    # `chezmoi cd` runs $SHELL in a subshell; with $SHELL unset on Windows that is
    # cmd.exe, which loads no profile (no starship, no `wt` wrapper to switch
    # worktrees). Change this shell's directory instead. The exe is resolved per
    # call so a mise upgrade doesn't leave a stale path behind.
    function chezmoi {
        $exe = (Get-Command chezmoi -CommandType Application | Select-Object -First 1).Source
        if ($args.Count -ge 1 -and $args[0] -eq 'cd') {
            $target = & $exe source-path @($args | Select-Object -Skip 1)
            if (-not $target) { return }
            if (Test-Path -LiteralPath $target -PathType Leaf) { $target = Split-Path -Parent $target }
            Push-Location -LiteralPath $target
        } else {
            & $exe @args
        }
    }
    function cm   { chezmoi @args }
    function cme  { chezmoi edit @args }
    function cma  { chezmoi apply @args }
    function cmdf { chezmoi diff @args }   # 'cmd' is taken by cmd.exe
    function cmu  { chezmoi update @args }
    function cmg  { chezmoi git -- @args }
    function cmsp { chezmoi source-path @args }
}

# ── neovim ────────────────────────────────────────────────────────────────────
if (Get-Command nvim -ErrorAction SilentlyContinue) {
    $env:EDITOR = 'nvim'
    function vimdiff { nvim -d @args }
}

# ── Claude Code ──────────────────────────────────────────────────────────────
# cc [words...] → `claude -n <date>-<slug>`; no words → `<date>-<HHmm>`.
function cc {
    [CmdletBinding()]
    param([Parameter(ValueFromRemainingArguments = $true)] [string[]] $Words)

    $date = Get-Date -Format 'yyyy-MM-dd'
    if (-not $Words -or $Words.Count -eq 0) {
        & claude -n "$date-$(Get-Date -Format 'HHmm')"
        return
    }
    $slug = (($Words -join ' ').ToLowerInvariant() -replace '[^a-z0-9]+', '-').Trim('-')
    & claude -n "$date-$slug"
}

# ── WinGet command-not-found (installed by PowerToys) ────────────────────────
if (Get-Module -ListAvailable -Name Microsoft.WinGet.CommandNotFound) {
    Import-Module -Name Microsoft.WinGet.CommandNotFound
}

# ── machine-local overrides ──────────────────────────────────────────────────
$localProfile = Join-Path $PSScriptRoot 'profile.local.ps1'
if (Test-Path -LiteralPath $localProfile) { . $localProfile }
