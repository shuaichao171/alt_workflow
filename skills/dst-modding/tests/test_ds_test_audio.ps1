param([Parameter(Mandatory)][string]$WorkDir)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\scripts\ds_test_audio.ps1')
New-Item -ItemType Directory -Path $WorkDir -Force | Out-Null
$game = Join-Path $WorkDir 'game\dontstarve_steam.exe'
$started = [datetime]::UtcNow
$script:processes = @(
    [pscustomobject]@{ProcessId=1;Executable=$game;StartedUtc=$started.AddHours(-1).ToString('o')},
    [pscustomobject]@{ProcessId=2;Executable=$game;StartedUtc=$started.AddSeconds(1).ToString('o')},
    [pscustomobject]@{ProcessId=3;Executable=(Join-Path $WorkDir 'other\dontstarve_steam.exe');StartedUtc=$started.AddSeconds(1).ToString('o')},
    [pscustomobject]@{ProcessId=4;Executable=(Join-Path $WorkDir 'game\dontstarve_steam_x64.exe');StartedUtc=$started.AddSeconds(1).ToString('o')},
    [pscustomobject]@{ProcessId=6;Executable=$game;StartedUtc=$started.AddSeconds(30).ToString('o')}
)
function New-Session($instance, $process, $muted, $volume = .37) {
    [pscustomobject]@{EndpointId='device-1';InstanceId=$instance;ProcessId=$process;Muted=$muted;Volume=$volume;State=1}
}
$script:sessions = @((New-Session old 1 $false),(New-Session current 2 $false),
    (New-Session already-muted 2 $true),(New-Session other-copy 3 $false),(New-Session together 4 $false),
    (New-Session later-user-game 6 $false))
$script:writes = @()
$script:requireRestorationGate = $false
$script:statePath = Join-Path $WorkDir ('audio-' + [guid]::NewGuid().ToString('N') + '.json')
function Get-DsTestAudioProcesses { $script:processes }
function Get-DsTestAudioSessions { $script:sessions }
function Set-DsTestAudioSessionMute {
    param($Session, [bool]$Muted)
    $onDisk = Get-Content -LiteralPath $script:statePath -Raw | ConvertFrom-Json
    if (-not @($onDisk.Entries | Where-Object {$_.InstanceId -eq $Session.InstanceId})) {
        throw 'Recovery state was not persisted before the audio write.'
    }
    if ($script:requireRestorationGate -and -not $onDisk.RestorationStarted) {
        throw 'Restoration state must be persisted before audio writes, including retries.'
    }
    $script:writes += $Session.InstanceId
    $Session.Muted = $Muted
    return $true
}
$script:assertions = 0
function Assert($condition, $message) {
    $script:assertions++
    if (-not $condition) { throw $message }
}
$state = New-DsTestAudioState -GameExecutable $game -StartedAfterUtc $started -StatePath $script:statePath
Assert ($script:writes.Count -eq 0) 'Loading/creating state must not mute anything.'
$result = Update-DsTestAudioMute $state
Assert ($result.OwnedProcesses -eq 0 -and $script:writes.Count -eq 0) 'Path and time alone never grant ownership.'
Register-DsTestAudioProcess -State $state -ProcessId 2 -StartedUtc $started.AddSeconds(1)
$rejected = $false
try { Register-DsTestAudioProcess -State $state -ProcessId 3 -StartedUtc $started.AddSeconds(1) } catch { $rejected=$true }
Assert $rejected 'Registration must reject a different executable path.'
$rejected = $false
try { Register-DsTestAudioProcess -State $state -ProcessId 2 -StartedUtc $started.AddSeconds(2) } catch { $rejected=$true }
Assert $rejected 'Registration must reject a different creation time.'
$result = Update-DsTestAudioMute $state
Assert ($result.OwnedProcesses -eq 1 -and $result.ConfirmedMuted -eq 2) 'Only the owned single-player process is selected.'
Assert (-not $script:sessions[0].Muted) 'A pre-existing user game must not be muted.'
Assert (-not $script:sessions[3].Muted) 'Another install with the same executable name must not be muted.'
Assert (-not $script:sessions[4].Muted) 'Together must not be muted.'
Assert (-not $script:sessions[5].Muted) 'A later user process at the same path must not be muted.'
Assert ($script:writes.Count -eq 1) 'Already-muted audio needs no redundant write.'
Update-DsTestAudioMute $state | Out-Null
Assert ($state.Entries[0].OriginalMuted -eq $false) 'Repeated polling must retain the original unmuted state.'
$state = Read-DsTestAudioState $script:statePath
$result = Restore-DsTestAudioMute $state
Assert ($result.Complete) 'All reachable sessions should restore.'
Assert (-not $script:sessions[1].Muted) 'Originally unmuted audio must be unmuted again.'
Assert ($script:sessions[2].Muted) 'Originally muted audio must remain muted.'
Assert ($script:sessions[1].Volume -eq .37) 'Mute/restore must not change volume.'
$writeCount = $script:writes.Count
Restore-DsTestAudioMute $state | Out-Null
Assert ($script:writes.Count -eq $writeCount) 'Restoration must be idempotent.'
$rejected = $false
try { New-DsTestAudioState -GameExecutable $game -StartedAfterUtc $started -StatePath $script:statePath | Out-Null } catch {$rejected=$true}
Assert $rejected 'An existing recovery file must not be overwritten.'
$rejected = $false
try { New-DsTestAudioState -GameExecutable (Join-Path $WorkDir 'dontstarve_steam_x64.exe') -StartedAfterUtc $started -StatePath ($script:statePath+'.bad') | Out-Null } catch {$rejected=$true}
Assert $rejected 'The workflow must reject Together executable paths.'

$script:statePath = Join-Path $WorkDir ('restart-' + [guid]::NewGuid().ToString('N') + '.json')
$script:sessions = @((New-Session first 2 $false))
$state = New-DsTestAudioState -GameExecutable $game -StartedAfterUtc $started -StatePath $script:statePath
Register-DsTestAudioProcess -State $state -ProcessId 2 -StartedUtc $started.AddSeconds(1)
Update-DsTestAudioMute $state | Out-Null
$script:processes = @([pscustomobject]@{ProcessId=5;Executable=$game;StartedUtc=$started.AddSeconds(2).ToString('o')})
$script:sessions = @((New-Session replacement 5 $true))
Update-DsTestAudioMute $state | Out-Null
Assert ($state.Entries.Count -eq 1) 'A successor is not owned until the controller explicitly registers it.'
Register-DsTestAudioProcess -State $state -ProcessId 5 -StartedUtc $started.AddSeconds(2) `
    -ReplacesProcessId 2 -ReplacesStartedUtc $started.AddSeconds(1)
Update-DsTestAudioMute $state | Out-Null
Assert ($state.Entries[1].OriginalMuted -eq $false) 'A replacement PID must not treat inherited test mute as the user baseline.'
$result = Restore-DsTestAudioMute $state
Assert (-not $script:sessions[0].Muted) 'The replacement process must restore to the pre-test mute state.'
Assert (-not $result.Complete -and $result.Pending -eq 1) 'A vanished session must remain a reported recovery item.'
Assert (Test-Path -LiteralPath $script:statePath) 'Incomplete restoration must retain recovery data.'
$rejected = $false
try { Update-DsTestAudioMute $state | Out-Null } catch { $rejected = $true }
Assert ($rejected -and -not $script:sessions[0].Muted) 'A partially restored run must never mute an already-restored session again.'
$script:sessions += (New-Session first 2 $true)
$result = Restore-DsTestAudioMute $state
Assert (-not $result.Complete) 'A matching session alone cannot prove that its original process still exists.'
$script:processes += [pscustomobject]@{ProcessId=2;Executable=$game;StartedUtc=$started.AddSeconds(1).ToString('o')}
$result = Restore-DsTestAudioMute $state
Assert ($result.Complete) 'Recovery can be retried when a missing session becomes reachable.'

$script:statePath = Join-Path $WorkDir ('save-failure-' + [guid]::NewGuid().ToString('N') + '.json')
$state = New-DsTestAudioState -GameExecutable $game -StartedAfterUtc $started -StatePath $script:statePath
Register-DsTestAudioProcess -State $state -ProcessId 5 -StartedUtc $started.AddSeconds(2)
$state.StatePath = Join-Path $WorkDir ('missing-' + [guid]::NewGuid().ToString('N') + '\audio.json')
$script:sessions = @((New-Session unsaved 5 $false))
$writeCount = $script:writes.Count
$rejected = $false
$ErrorActionPreference = 'Continue'
try { Update-DsTestAudioMute $state | Out-Null } catch { $rejected = $true }
finally { $ErrorActionPreference = 'Stop' }
Assert $rejected 'State-file failure must terminate even when the caller allows non-terminating errors.'
Assert ($script:writes.Count -eq $writeCount -and -not $script:sessions[0].Muted) 'Never mute before recovery data is safely saved.'

# Reusing both the PID and the audio InstanceId must not authorize the new process.
$script:statePath = Join-Path $WorkDir ('reuse-' + [guid]::NewGuid().ToString('N') + '.json')
$script:processes = @([pscustomobject]@{ProcessId=20;Executable=$game;StartedUtc=$started.AddSeconds(3).ToString('o')})
$script:sessions = @((New-Session reused-instance 20 $false))
$state = New-DsTestAudioState -GameExecutable $game -StartedAfterUtc $started -StatePath $script:statePath
Register-DsTestAudioProcess -State $state -ProcessId 20 -StartedUtc $started.AddSeconds(3)
Update-DsTestAudioMute $state | Out-Null
$script:processes[0].StartedUtc = $started.AddSeconds(40).ToString('o')
$writeCount = $script:writes.Count
$script:sessions[0].Muted = $false
$result = Update-DsTestAudioMute $state
Assert ($result.OwnedProcesses -eq 0 -and $script:writes.Count -eq $writeCount) 'PID reuse must not mute a new process even with the same session InstanceId.'
$script:sessions[0].Muted = $true
$result = Restore-DsTestAudioMute $state
Assert (-not $result.Complete -and $result.Pending -eq 1 -and $script:writes.Count -eq $writeCount) 'PID reuse must not restore a new process even with the same session InstanceId.'
Assert $script:sessions[0].Muted 'The later process must retain its own mute setting.'

# Legacy records may only restore their exact saved identities, never discover new owners.
$state.Version = 1
$state.PSObject.Properties.Remove('RegisteredProcesses')
$state.PSObject.Properties.Remove('RestorationStarted')
$state | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $script:statePath -Encoding UTF8
Set-StrictMode -Version Latest
try {
    $legacy = Read-DsTestAudioState $script:statePath
    $rejected = $false
    try { Update-DsTestAudioMute $legacy | Out-Null } catch { $rejected=$true }
    Assert $rejected 'Legacy time-window states cannot authorize fresh muting.'
    $script:processes[0].StartedUtc = $started.AddSeconds(3).ToString('o')
    $result = Restore-DsTestAudioMute $legacy
    Assert ($result.Complete -and -not $script:sessions[0].Muted) 'Legacy recovery without new fields must work under a strict host.'
} finally { Set-StrictMode -Off }

# Two independently launched owned instances do not share their original mute state.
$script:statePath = Join-Path $WorkDir ('parallel-' + [guid]::NewGuid().ToString('N') + '.json')
$script:processes = @(
    [pscustomobject]@{ProcessId=30;Executable=$game;StartedUtc=$started.AddSeconds(4).ToString('o')},
    [pscustomobject]@{ProcessId=31;Executable=$game;StartedUtc=$started.AddSeconds(5).ToString('o')})
$script:sessions = @((New-Session parallel-a 30 $false),(New-Session parallel-b 31 $true))
$state = New-DsTestAudioState -GameExecutable $game -StartedAfterUtc $started -StatePath $script:statePath
Register-DsTestAudioProcess -State $state -ProcessId 30 -StartedUtc $started.AddSeconds(4)
Register-DsTestAudioProcess -State $state -ProcessId 31 -StartedUtc $started.AddSeconds(5)
$rejected = $false
try {
    Register-DsTestAudioProcess -State $state -ProcessId 31 -StartedUtc $started.AddSeconds(5) `
        -ReplacesProcessId 30 -ReplacesStartedUtc $started.AddSeconds(4)
} catch { $rejected = $true }
Assert $rejected 'A later call must not silently change an already-registered process baseline ancestry.'
Update-DsTestAudioMute $state | Out-Null
Assert (-not $state.Entries[0].OriginalMuted -and $state.Entries[1].OriginalMuted) 'Parallel owned processes must retain separate original mute states.'
$state = Read-DsTestAudioState $script:statePath
$result = Restore-DsTestAudioMute $state
Assert ($result.Complete -and -not $script:sessions[0].Muted -and $script:sessions[1].Muted) 'Reloaded recovery must preserve both parallel baselines.'

# A failed first restore save leaves the in-memory flag ahead of disk; retry must save again.
$script:statePath = Join-Path $WorkDir ('restore-save-' + [guid]::NewGuid().ToString('N') + '.json')
$script:sessions = @((New-Session restore-save-retry 31 $false))
$state = New-DsTestAudioState -GameExecutable $game -StartedAfterUtc $started -StatePath $script:statePath
Register-DsTestAudioProcess -State $state -ProcessId 31 -StartedUtc $started.AddSeconds(5)
Update-DsTestAudioMute $state | Out-Null
$savedPath = $state.StatePath
$state.StatePath = Join-Path $WorkDir ('missing-' + [guid]::NewGuid().ToString('N') + '\audio.json')
$writeCount = $script:writes.Count
$rejected = $false
try { Restore-DsTestAudioMute $state | Out-Null } catch { $rejected = $true }
finally { $state.StatePath = $savedPath }
Assert ($rejected -and $script:writes.Count -eq $writeCount -and $script:sessions[0].Muted) 'A failed restoration-state save must not write audio.'
$onDisk = Get-Content -LiteralPath $script:statePath -Raw | ConvertFrom-Json
Assert ($state.RestorationStarted -and -not $onDisk.RestorationStarted) 'The retry regression must reach divergent memory and disk flags.'
$script:requireRestorationGate = $true
$result = Restore-DsTestAudioMute $state
Assert ($result.Complete -and -not $script:sessions[0].Muted) 'The same-object retry must persist the restoration gate before restoring audio.'
Write-Output "PASS $script:assertions audio workflow assertions"
