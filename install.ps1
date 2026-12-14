#Requires -Version 5.1
# agent-spec Windows installer — global skills
param(
  [string]$Register = "",
  [switch]$RegisterHere,
  [switch]$SkillsOnly,
  [switch]$WithInternal
)

$ErrorActionPreference = "Stop"
$RepoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SkillsSrc = Join-Path $RepoDir "skills"
$CursorSkills = Join-Path $env:USERPROFILE ".cursor\skills"
if ($env:WIN_CURSOR_HOME) {
  $CursorSkills = Join-Path $env:WIN_CURSOR_HOME ".cursor\skills"
}

Write-Host "Installing Cursor skills → $CursorSkills"
New-Item -ItemType Directory -Force -Path $CursorSkills | Out-Null
$InternalExclude = @("agent-spec-wf-example")
Get-ChildItem -Directory $SkillsSrc | ForEach-Object {
  $dest = Join-Path $CursorSkills $_.Name
  if (($InternalExclude -contains $_.Name) -and -not $WithInternal) {
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    return
  }
  if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
  Copy-Item -Recurse $_.FullName $dest
  Write-Host "Synced $($_.Name)"
}
$InternalMarker = Join-Path $CursorSkills ".agent-spec-internal"
if ($WithInternal) {
  Set-Content -Path $InternalMarker -Value ""
} elseif (Test-Path $InternalMarker) {
  Remove-Item -Force $InternalMarker
}
Set-Content -Path (Join-Path $CursorSkills ".agent-spec-root") -Value $RepoDir
Write-Host "Wrote .agent-spec-root"

# Windows paths must be translated for the bash that will run install.sh:
#   Git Bash  -> C:/Users/me/app          (forward slashes are enough)
#   WSL bash  -> /mnt/c/Users/me/app      (System32\bash.exe; use wslpath)
function ConvertTo-BashPath([string]$WinPath, $BashCmd) {
  $full = (Resolve-Path $WinPath).Path
  if ($BashCmd.Source -like "*\System32\*") {
    $converted = & wsl wslpath -a ($full -replace '\\', '/')
    if ($LASTEXITCODE -eq 0 -and $converted) { return $converted.Trim() }
  }
  return ($full -replace '\\', '/')
}

$bash = Get-Command bash -ErrorAction SilentlyContinue
if ($bash) {
  $installer = "$(ConvertTo-BashPath $RepoDir $bash)/install.sh"
  $extra = @()
  if ($WithInternal) { $extra += "--with-internal" }
  if ($RegisterHere) {
    # Registers the git root of the current directory, else the directory itself.
    & bash $installer --register-here @extra
  } elseif ($Register) {
    & bash $installer --register (ConvertTo-BashPath $Register $bash) @extra
  } elseif (-not $SkillsOnly) {
    # Match Unix bare ./install.sh (skills already synced; refresh harness via full script)
    & bash $installer @extra
  }
} elseif ($Register) {
  Write-Host "WARN: bash not found. Skills installed; run ./install.sh --register from Git Bash/WSL for project harness."
}

Write-Host "Done. Skills are in $CursorSkills"
Write-Host "Restart Cursor or start a new chat."
Write-Host "Verify: ./check-install.sh  (or .\check-install.ps1)"
Write-Host "If PowerShell blocked scripts: Set-ExecutionPolicy -Scope Process Bypass"
