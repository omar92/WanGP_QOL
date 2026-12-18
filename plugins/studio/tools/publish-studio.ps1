# Publish WanGP Studio: sync plugins\studio (dev) -> plugins\WanGP-Studio (public repo clone), commit, push.
# Usage:
#   .\publish-studio.ps1            # dry run: show what would change, change nothing
#   .\publish-studio.ps1 -Publish   # sync, commit "Studio v<version>", push to github.com/omar92/WanGP-Studio
param([switch]$Publish)

$ErrorActionPreference = 'Stop'
$app  = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$dev  = Join-Path $app 'plugins\studio'
$pub  = Join-Path $app 'plugins\WanGP-Studio'

if (-not (Test-Path (Join-Path $pub '.git'))) { throw "Public clone not found at $pub (install Studio from GitHub URL once, or clone omar92/WanGP-Studio there)." }

if ($Publish) {
    Push-Location $pub
    try {
        $branch = (git rev-parse --abbrev-ref HEAD).Trim()
        if ($branch -ne 'main') { throw "Public repo at $pub is on '$branch', expected 'main'." }
        $dirty = git status --porcelain
        if ($dirty) { throw "Public repo at $pub has uncommitted local changes; clean it before publishing." }
    } finally { Pop-Location }
}

$version = (Get-Content (Join-Path $dev 'plugin_info.json') -Raw | ConvertFrom-Json).version
Write-Host "Studio dev version: $version"
Write-Host "Dev:    $dev"
Write-Host "Public: $pub"

# Files that live only in the public repo / dev tree and must not be synced over.
# README.md, plugin_info.json, screenshot.png and LICENSE.txt DO sync (dev tree is source of truth).
$excludeFiles = @('REVIEW-*.md', 'AGENTS.md', '.gitignore')
$excludeDirs  = @('__pycache__', 'tools', '.git', '.lipread')

$robocopyArgs = @($dev, $pub, '/MIR', '/XD') + $excludeDirs + @('/XF') + $excludeFiles + @('/NJH', '/NJS', '/NP', '/IS', '/IT', '/NS', '/NC')
if (-not $Publish) { $robocopyArgs += '/L' }  # list only

& robocopy @robocopyArgs | Where-Object { $_ -match '\S' } | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ge 8) { throw "robocopy failed with exit code $LASTEXITCODE" }

Push-Location $pub
try {
    Write-Host "`n--- public repo status ---"
    git status --porcelain=v1 -b
    if (-not $Publish) {
        Write-Host "`nDry run only. Re-run with -Publish to sync, commit and push."
        return
    }
    # Dev tree identifies as "Studio Dev" (/studio-dev) so it can run beside the
    # installed public Studio; rewrite identity back for the public repo.
    foreach ($f in @('plugin.py', 'plugin_info.json')) {
        $path = Join-Path $pub $f
        $text = (Get-Content $path -Raw -Encoding utf8) -replace 'Studio Dev', 'Studio' -replace 'StudioDev', 'Studio' -replace '/studio-dev', '/studio'
        [System.IO.File]::WriteAllText($path, $text, [System.Text.UTF8Encoding]::new($false))
    }
    git add -A
    $staged = git diff --cached --name-only
    if (-not $staged) { Write-Host "Nothing to publish; public repo already matches dev."; return }
    git commit -m "Studio v$version"
    if ($LASTEXITCODE -ne 0) { throw "git commit failed" }
    $env:GIT_SSH_COMMAND = 'ssh -o BatchMode=yes -o ConnectTimeout=20'
    git push git@github.com:omar92/WanGP-Studio.git main
    if ($LASTEXITCODE -ne 0) { throw "git push failed" }
    git fetch git@github.com:omar92/WanGP-Studio.git main:refs/remotes/origin/main 2>$null
    Write-Host "`nPublished Studio v$version to https://github.com/omar92/WanGP-Studio"
    git log -1 --oneline
} finally { Pop-Location }
