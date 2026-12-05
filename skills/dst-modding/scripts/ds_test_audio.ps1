# Dot-source once from a Windows single-player test driver. No audio changes on load.
function Initialize-DsTestAudioNative {
    if ('DsTestAudio.CoreAudio' -as [type]) { return }
    Add-Type -Path (Join-Path $PSScriptRoot 'ds_test_audio.cs')
}

function Get-DsTestAudioSessions {
    Initialize-DsTestAudioNative
    [DsTestAudio.CoreAudio]::Snapshot()
}

function Set-DsTestAudioSessionMute {
    param($Session, [bool]$Muted)
    Initialize-DsTestAudioNative
    [DsTestAudio.CoreAudio]::SetMute($Session.EndpointId, $Session.InstanceId, [uint32]$Session.ProcessId, $Muted)
}

function Get-DsTestAudioProcesses {
    foreach ($process in @(Get-Process -Name dontstarve_steam -ErrorAction SilentlyContinue)) {
        try {
            [pscustomobject]@{
                ProcessId = $process.Id
                Executable = $process.Path
                StartedUtc = $process.StartTime.ToUniversalTime().ToString('o')
            }
        } catch {
            # The short-lived Steam launcher can exit between enumeration and inspection.
            Write-Verbose "Could not inspect process $($process.Id): $_"
        }
    }
}

function Save-DsTestAudioState {
    param([Parameter(Mandatory)]$State, [switch]$CreateNew)
    $bytes = [Text.Encoding]::UTF8.GetBytes(($State | ConvertTo-Json -Depth 8))
    $destination = $State.StatePath
    if (-not $CreateNew) { $destination += '.' + [guid]::NewGuid().ToString('N') + '.tmp' }
    try {
        $stream = [IO.File]::Open($destination, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try { $stream.Write($bytes, 0, $bytes.Length); $stream.Flush($true) }
        finally { $stream.Dispose() }
        if (-not $CreateNew) {
            Move-Item -LiteralPath $destination -Destination $State.StatePath -Force -ErrorAction Stop
        }
    } finally {
        if (-not $CreateNew -and (Test-Path -LiteralPath $destination)) {
            Remove-Item -LiteralPath $destination -ErrorAction Stop
        }
    }
}

function New-DsTestAudioState {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$GameExecutable,
        [Parameter(Mandatory)][datetime]$StartedAfterUtc,
        [Parameter(Mandatory)][string]$StatePath
    )
    $executable = [IO.Path]::GetFullPath($GameExecutable)
    if ([IO.Path]::GetFileName($executable) -ine 'dontstarve_steam.exe') {
        throw 'Audio control is restricted to the single-player dontstarve_steam.exe.'
    }
    $path = [IO.Path]::GetFullPath($StatePath)
    if (Test-Path -LiteralPath $path) { throw 'Audio state already exists; restore it or choose a fresh run path.' }
    if (-not (Test-Path -LiteralPath ([IO.Path]::GetDirectoryName($path)) -PathType Container)) {
        throw 'Create the test work directory before creating audio state.'
    }
    $state = [pscustomobject]@{
        Version = 2
        GameExecutable = $executable
        # Audit context only; this timestamp never grants process ownership.
        StartedAfterUtc = $StartedAfterUtc.ToUniversalTime().ToString('o')
        StatePath = $path
        RegisteredProcesses = @()
        Entries = @()
        RestorationStarted = $false
        Complete = $false
    }
    Save-DsTestAudioState $state -CreateNew
    return $state
}

function Read-DsTestAudioState {
    [CmdletBinding()]
    param([Parameter(Mandatory)][string]$StatePath)
    $path = [IO.Path]::GetFullPath($StatePath)
    $state = Get-Content -LiteralPath $path -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
    if ($state.Version -notin @(1, 2) -or [IO.Path]::GetFileName($state.GameExecutable) -ine 'dontstarve_steam.exe') {
        throw 'Unsupported audio state.'
    }
    if ($null -eq $state.PSObject.Properties['RestorationStarted']) {
        $state | Add-Member -NotePropertyName RestorationStarted -NotePropertyValue $false
    }
    # PowerShell 7 may deserialize ISO JSON timestamps as DateTime; preserve all ticks.
    if ($state.Version -eq 2) {
        foreach ($record in @($state.RegisteredProcesses)) {
            $record.StartedUtc = ([datetime]$record.StartedUtc).ToUniversalTime().ToString('o')
            if ($record.ReplacesStartedUtc) {
                $record.ReplacesStartedUtc = ([datetime]$record.ReplacesStartedUtc).ToUniversalTime().ToString('o')
            }
        }
    }
    foreach ($entry in @($state.Entries)) {
        $entry.ProcessStartedUtc = ([datetime]$entry.ProcessStartedUtc).ToUniversalTime().ToString('o')
    }
    $state.StatePath = $path
    return $state
}

function Test-DsTestAudioProcessIdentity {
    param([Parameter(Mandatory)]$State, [Parameter(Mandatory)][uint32]$ProcessId,
          [Parameter(Mandatory)]$StartedUtc)
    try { $expected = ([datetime]$StartedUtc).ToUniversalTime() }
    catch { return $false }
    foreach ($process in @(Get-DsTestAudioProcesses)) {
        try {
            if ([uint32]$process.ProcessId -eq $ProcessId -and
                [IO.Path]::GetFullPath($process.Executable) -ieq $State.GameExecutable -and
                ([datetime]$process.StartedUtc).ToUniversalTime() -eq $expected) { return $true }
        } catch { continue }
    }
    return $false
}

function Register-DsTestAudioProcess {
    [CmdletBinding()]
    param([Parameter(Mandatory)]$State,
          [Parameter(Mandatory)][ValidateRange(1, 2147483647)][int]$ProcessId,
          [Parameter(Mandatory)][datetime]$StartedUtc,
          [ValidateRange(1, 2147483647)][int]$ReplacesProcessId,
          [datetime]$ReplacesStartedUtc)
    if ($State.Version -ne 2 -or $State.Complete -or $State.RestorationStarted) { throw 'Only an active version 2 audio run can register a process.' }
    $started = $StartedUtc.ToUniversalTime().ToString('o')
    if (-not (Test-DsTestAudioProcessIdentity $State $ProcessId $started)) {
        throw 'The controller-supplied PID, start time and executable do not match a live process.'
    }
    $hasPredecessor = $PSBoundParameters.ContainsKey('ReplacesProcessId')
    if ($hasPredecessor -ne $PSBoundParameters.ContainsKey('ReplacesStartedUtc')) {
        throw 'Successor registration requires both predecessor PID and start time.'
    }
    $predecessorTime = $null
    if ($hasPredecessor) {
        $predecessorTime = $ReplacesStartedUtc.ToUniversalTime().ToString('o')
        if (($ProcessId -eq $ReplacesProcessId -and $started -eq $predecessorTime) -or
            -not @($State.RegisteredProcesses | Where-Object {
                $_.ProcessId -eq $ReplacesProcessId -and $_.StartedUtc -eq $predecessorTime
            })) { throw 'The predecessor must be a different, explicitly registered process identity.' }
    }
    $existing = @($State.RegisteredProcesses | Where-Object {
        $_.ProcessId -eq $ProcessId -and $_.StartedUtc -eq $started
    })
    if ($existing.Count -gt 0) {
        if ($existing[0].ReplacesProcessId -ne $(if ($hasPredecessor) { $ReplacesProcessId } else { $null }) -or
            $existing[0].ReplacesStartedUtc -ne $predecessorTime) {
            throw 'An existing process registration cannot change its recovery predecessor.'
        }
    } else {
        $State.RegisteredProcesses = @($State.RegisteredProcesses) + @([pscustomobject]@{
            ProcessId = $ProcessId; StartedUtc = $started
            ReplacesProcessId = $(if ($hasPredecessor) { $ReplacesProcessId } else { $null })
            ReplacesStartedUtc = $predecessorTime
        })
        Save-DsTestAudioState $State
    }
}

function Update-DsTestAudioMute {
    [CmdletBinding()]
    param([Parameter(Mandatory)]$State)
    if ($State.Complete) { throw 'This audio run has already been restored.' }
    if ($State.RestorationStarted) { throw 'Audio restoration has started; this run cannot mute sessions again.' }
    if ($State.Version -ne 2) { throw 'Legacy audio state permits identity-checked restoration only; start a new run for muting.' }
    $owned = @{}
    foreach ($process in @($State.RegisteredProcesses)) {
        if (Test-DsTestAudioProcessIdentity $State $process.ProcessId $process.StartedUtc) {
            $owned[[uint32]$process.ProcessId] = $process
        }
    }
    $matched = 0
    $confirmed = 0
    foreach ($session in @(Get-DsTestAudioSessions)) {
        if (-not $owned.ContainsKey([uint32]$session.ProcessId)) { continue }
        $matched++
        $entry = @($State.Entries | Where-Object {
            $_.EndpointId -eq $session.EndpointId -and $_.InstanceId -eq $session.InstanceId -and
            $_.ProcessId -eq $session.ProcessId -and
            $_.ProcessStartedUtc -eq $owned[[uint32]$session.ProcessId].StartedUtc
        }) | Select-Object -First 1
        if ($null -eq $entry) {
            $original = [bool]$session.Muted
            # Inheritance is explicit: parallel owned instances keep their own baseline.
            $registration = $owned[[uint32]$session.ProcessId]
            if ($null -ne $registration.ReplacesProcessId) {
                $prior = @($State.Entries | Where-Object {
                    $_.EndpointId -eq $session.EndpointId -and
                    $_.ProcessId -eq $registration.ReplacesProcessId -and
                    $_.ProcessStartedUtc -eq $registration.ReplacesStartedUtc
                })
                $baselines = @($prior | ForEach-Object { [bool]$_.OriginalMuted } | Select-Object -Unique)
                if ($baselines.Count -gt 1) { continue } # No unique predecessor baseline: do not guess or mute.
                if ($baselines.Count -eq 1) { $original = $baselines[0] }
            }
            $entry = [pscustomobject]@{
                EndpointId = $session.EndpointId
                InstanceId = $session.InstanceId
                ProcessId = $session.ProcessId
                ProcessStartedUtc = $owned[[uint32]$session.ProcessId].StartedUtc
                OriginalMuted = $original
                Restored = $false
                Applied = $false
            }
            $State.Entries = @($State.Entries) + @($entry)
        }
        # Persist even on retries after a failed save, then recheck identity at the write boundary.
        Save-DsTestAudioState $State
        if (-not (Test-DsTestAudioProcessIdentity $State $session.ProcessId $entry.ProcessStartedUtc)) { continue }
        if ($session.Muted -or (Set-DsTestAudioSessionMute -Session $session -Muted $true)) {
            $entry.Applied = $true
            $confirmed++
            Save-DsTestAudioState $State
        }
    }
    [pscustomobject]@{ OwnedProcesses = $owned.Count; MatchedSessions = $matched; ConfirmedMuted = $confirmed }
}

function Restore-DsTestAudioMute {
    [CmdletBinding()]
    param([Parameter(Mandatory)]$State)
    if ($State.Complete) { return [pscustomobject]@{ Complete = $true; Pending = 0 } }
    # A previous save may have failed after setting the in-memory flag. Persist on every retry.
    $State | Add-Member -NotePropertyName RestorationStarted -NotePropertyValue $true -Force
    Save-DsTestAudioState $State
    $sessions = @(Get-DsTestAudioSessions)
    $pending = 0
    foreach ($entry in @($State.Entries)) {
        if ($entry.Restored) { continue }
        if (-not (Test-DsTestAudioProcessIdentity $State $entry.ProcessId $entry.ProcessStartedUtc)) {
            $pending++
            continue
        }
        $session = @($sessions | Where-Object {
            $_.EndpointId -eq $entry.EndpointId -and $_.InstanceId -eq $entry.InstanceId -and
            $_.ProcessId -eq $entry.ProcessId
        }) | Select-Object -First 1
        if ($null -eq $session) {
            # Do not claim restoration when the device/session is no longer reachable.
            $pending++
            continue
        }
        if (-not (Test-DsTestAudioProcessIdentity $State $entry.ProcessId $entry.ProcessStartedUtc)) {
            $pending++
            continue
        }
        if ($session.Muted -eq $entry.OriginalMuted -or
            (Set-DsTestAudioSessionMute -Session $session -Muted ([bool]$entry.OriginalMuted))) {
            $entry.Restored = $true
            Save-DsTestAudioState $State
        } else { $pending++ }
    }
    $State.Complete = $pending -eq 0
    Save-DsTestAudioState $State
    [pscustomobject]@{ Complete = $State.Complete; Pending = $pending }
}
