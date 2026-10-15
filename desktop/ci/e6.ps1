# E6 on windows-latest (docs/desktop/PHASE-6-SPEC.md): silent NSIS install of
# v0.1.0, load and notify self-tests, a tampered-signature update that must be
# rejected, then the signed update to v0.1.1. desktop.yml builds the installers
# into $Work/v010 and $Work/feed first. Logs go to $Work/logs; the key never does.
param([Parameter(Mandatory)][string]$Work)
$ErrorActionPreference = "Stop"
$logs = Join-Path $Work "logs"
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$log = Join-Path $logs "e6.log"
$script:failures = @()

function Note([string]$text) {
  $line = "$(Get-Date -Format o) $text"
  Write-Host $line
  Add-Content -Path $log -Value $line
}

function Check([bool]$ok, [string]$what) {
  if ($ok) { Note "PASS $what" } else { Note "FAIL $what"; $script:failures += $what }
}

# Run the installed app in one self-test mode; returns the exit code. The
# app is a GUI-subsystem binary, so its results come from FA_DESKTOP_SELFTEST_LOG.
function SelfTest([string]$name, [string]$mode, [string]$exe, [int]$timeout = 120) {
  $env:FA_DESKTOP_SELFTEST = $mode
  $env:FA_DESKTOP_SELFTEST_LOG = Join-Path $logs "selftest-$name.log"
  $process = Start-Process -FilePath $exe -PassThru
  $null = $process.Handle  # keep the handle so ExitCode survives the exit
  if (-not $process.WaitForExit($timeout * 1000)) {
    Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
    Note "TIMEOUT $name after ${timeout}s"
    return 124
  }
  $code = $process.ExitCode
  Note "EXIT $name ($mode) $code"
  Get-Content $env:FA_DESKTOP_SELFTEST_LOG -ErrorAction SilentlyContinue | ForEach-Object { Note "  | $_" }
  return $code
}

function Said([string]$name, [string]$text) {
  return [bool](Select-String -Path (Join-Path $logs "selftest-$name.log") -SimpleMatch $text -Quiet -ErrorAction SilentlyContinue)
}

function WaitForUrl([string]$url) {
  for ($i = 0; $i -lt 60; $i++) {
    try { Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2 | Out-Null; return $true } catch { Start-Sleep -Milliseconds 500 }
  }
  return $false
}

function WriteFeed([string]$signatureFile, [string]$setupName) {
  $feed = [ordered]@{
    version = "0.1.1"; notes = "E6 test feed"; pub_date = "2026-10-15T12:00:00Z"
    platforms = @{ "windows-x86_64" = @{
      signature = (Get-Content -Raw $signatureFile).Trim()
      url = "http://127.0.0.1:8599/" + [uri]::EscapeDataString($setupName)
    } }
  }
  $feed | ConvertTo-Json -Depth 5 | Set-Content -Path (Join-Path $Work "feed/latest.json") -Encoding utf8
}

# 1. Silent install of v0.1.0 (current-user NSIS, no elevation).
$setup010 = Get-ChildItem (Join-Path $Work "v010") -Filter "*-setup.exe" | Select-Object -First 1
$installer = Start-Process -FilePath $setup010.FullName -ArgumentList "/S" -Wait -PassThru
Check ($installer.ExitCode -eq 0) "silent install of $($setup010.Name) exits 0 (got $($installer.ExitCode))"
$exe = Join-Path $env:LOCALAPPDATA "Filings Analyst\filings-analyst-desktop.exe"
if (-not (Test-Path $exe)) {
  $found = Get-ChildItem $env:LOCALAPPDATA -Recurse -Filter "filings-analyst-desktop.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($found) { $exe = $found.FullName }
}
Check (Test-Path $exe) "installed executable present at $exe"
if (-not (Test-Path $exe)) { exit 1 }
Note "installed file version: $((Get-Item $exe).VersionInfo.ProductVersion)"

$code = SelfTest "version0" "version" $exe
Check ($code -eq 0 -and (Said "version0" "SELFTEST version 0.1.0")) "v0.1.0 reports 0.1.0"

# 2. Load and notify self-tests against the stdlib mock upstream.
$mock = Start-Process -FilePath python -ArgumentList @("desktop/ci/mock_upstream.py", "8571", (Join-Path $logs "mock-requests.jsonl")) -PassThru -NoNewWindow
Check (WaitForUrl "http://127.0.0.1:8571/api/health/live") "mock upstream answers"
$env:FA_DESKTOP_UPSTREAM = "http://127.0.0.1:8571"
$env:FA_DESKTOP_DATA_DIR = Join-Path $Work "data"
$code = SelfTest "load" "load" $exe
Check ($code -eq 0 -and (Said "load" "SELFTEST load ok")) "load self-test: page and an API call through the proxy"
$env:FA_DESKTOP_SELFTEST_COOKIE = "fa_session=ci-session; fa_owner=ci-owner"
$code = SelfTest "notify" "notify" $exe
Check (($code -eq 0 -or $code -eq 4) -and (Said "notify" "notification plugin show")) "notify self-test reaches the notification plugin (exit $code)"
Remove-Item Env:FA_DESKTOP_SELFTEST_COOKIE

# 3. Update feed on loopback.
$feedServer = Start-Process -FilePath python -ArgumentList @("-m", "http.server", "8599", "--bind", "127.0.0.1", "--directory", (Join-Path $Work "feed")) -PassThru -NoNewWindow
$setup011 = Get-ChildItem (Join-Path $Work "feed") -Filter "*-setup.exe" | Select-Object -First 1
Check (WaitForUrl "http://127.0.0.1:8599/") "update feed answers"

# 3a. Tampered signature: v0.1.0's signature presented for the v0.1.1 installer.
WriteFeed (Join-Path $Work "v010/$($setup010.Name).sig") $setup011.Name
$before = (Get-FileHash $exe).Hash
$code = SelfTest "update-tampered" "update" $exe
Check ($code -eq 1 -and (Said "update-tampered" "signature")) "a tampered signature is rejected (exit $code)"
Check ((Get-FileHash $exe).Hash -eq $before) "the installed executable is unchanged after the rejected update"
$code = SelfTest "version-after-tampered" "version" $exe
Check ($code -eq 0 -and (Said "version-after-tampered" "SELFTEST version 0.1.0")) "the app still reports 0.1.0"

# 3b. The signed update. On Windows the plugin starts the installer and exits.
WriteFeed (Join-Path $Work "feed/$($setup011.Name).sig") $setup011.Name
$code = SelfTest "update-valid" "update" $exe 300
Note "update self-test exit $code (the updater exits the app to run the installer)"
$updated = $false
for ($i = 0; $i -lt 36; $i++) {
  Start-Sleep -Seconds 5
  if ((Get-Item $exe -ErrorAction SilentlyContinue).VersionInfo.ProductVersion -like "0.1.1*") { $updated = $true; break }
}
Note "file version after the update: $((Get-Item $exe).VersionInfo.ProductVersion)"
Check $updated "the installed executable becomes 0.1.1"
Start-Sleep -Seconds 5
$code = SelfTest "version-relaunch" "version" $exe
Check ($code -eq 0 -and (Said "version-relaunch" "SELFTEST version 0.1.1")) "relaunch reports 0.1.1"
$code = SelfTest "load-after-update" "load" $exe
Check ($code -eq 0 -and (Said "load-after-update" "SELFTEST load ok")) "load self-test after the update"

Stop-Process -Id $feedServer.Id -Force -ErrorAction SilentlyContinue
Stop-Process -Id $mock.Id -Force -ErrorAction SilentlyContinue

if ($script:failures.Count -gt 0) {
  Note "E6 FAILED: $($script:failures.Count) check(s): $($script:failures -join '; ')"
  exit 1
}
Note "E6 passed"
