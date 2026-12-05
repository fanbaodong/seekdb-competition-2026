$ErrorActionPreference = 'Stop'
$taskRoot = 'C:\Users\Lenovo\Desktop\数据库大赛'
$taskEvidence = Join-Path $taskRoot 'tmp\final-performance\ap-reordered102-20261205-host'
New-Item -ItemType Directory -Path $taskEvidence -ErrorAction Stop | Out-Null
$taskUtf8 = New-Object System.Text.UTF8Encoding($false)
function Save-TaskJson($Name, $Value) {
    [System.IO.File]::WriteAllText((Join-Path $taskEvidence $Name), ($Value | ConvertTo-Json -Depth 12) + "`n", $taskUtf8)
}
function Invoke-TaskPower([string[]] $PowerArgs) {
    $taskText = (& powercfg @PowerArgs 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) { throw "powercfg failed ($LASTEXITCODE): $taskText" }
    return $taskText
}
$taskOriginalText = Invoke-TaskPower -PowerArgs @('/getactivescheme')
$taskOriginal = [regex]::Match($taskOriginalText, '[0-9a-fA-F-]{36}').Value
if (-not $taskOriginal) { throw 'Cannot identify the active power scheme.' }
$taskTemporary = [guid]::NewGuid().ToString()
$taskCreated = $false
$taskChild = $null
$taskState = [ordered]@{ started_at = [DateTimeOffset]::UtcNow.ToString('o'); original_scheme = $taskOriginal; temporary_scheme = $taskTemporary; restored = $false; hardware_frequency_lock_verified = $false; frequency_control = 'Requested processor min/max 100 percent on both hybrid core classes and disabled boost on AC; hardware/thermal clock stability is not guaranteed.' }
Save-TaskJson 'power-state.json' $taskState
try {
    [System.IO.File]::WriteAllText((Join-Path $taskEvidence 'original-processor-policy.txt'), (Invoke-TaskPower -PowerArgs @('/qh',$taskOriginal,'SUB_PROCESSOR')), $taskUtf8)
    Invoke-TaskPower -PowerArgs @('/duplicatescheme',$taskOriginal,$taskTemporary) | Out-Null
    $taskCreated = $true
    Invoke-TaskPower -PowerArgs @('/changename',$taskTemporary,'Seekdb temporary local A-B') | Out-Null
    foreach ($taskSetting in @('893dee8e-2bef-41e0-89c6-b55d0929964c','893dee8e-2bef-41e0-89c6-b55d0929964d','bc5038f7-23e0-4960-96da-33abaf5935ec','bc5038f7-23e0-4960-96da-33abaf5935ed')) {
        Invoke-TaskPower -PowerArgs @('/setacvalueindex',$taskTemporary,'SUB_PROCESSOR',$taskSetting,'100') | Out-Null
    }
    Invoke-TaskPower -PowerArgs @('/setacvalueindex',$taskTemporary,'SUB_PROCESSOR','be337238-0d82-4146-a960-4f3749d470c7','0') | Out-Null
    Invoke-TaskPower -PowerArgs @('/setactive',$taskTemporary) | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $taskEvidence 'test-processor-policy.txt'), (Invoke-TaskPower -PowerArgs @('/qh',$taskTemporary,'SUB_PROCESSOR')), $taskUtf8)
    $taskState['policy_applied'] = $true
    Save-TaskJson 'power-state.json' $taskState
    $taskArguments = @('-d','Ubuntu','--','/usr/bin/env','PYTHONPATH=/home/fbd2451702/seekdb-final-results/runtime-pymysql102','/home/fbd2451702/seekdb-final-perf/.venv/bin/python','-u','/mnt/c/Users/Lenovo/Desktop/数据库大赛/MiniVectorDB/final/tests/performance/reordered_kernel_ab.py','--repo','/home/fbd2451702/seekdb-final-perf','--results','/home/fbd2451702/seekdb-final-results','--output','/home/fbd2451702/seekdb-final-results/ap-reordered102-20261205')
    $taskChild = Start-Process -FilePath wsl.exe -ArgumentList $taskArguments -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $taskEvidence 'ab-stdout.log') -RedirectStandardError (Join-Path $taskEvidence 'ab-stderr.log')
    $taskState['wsl_launcher_pid'] = $taskChild.Id
    Save-TaskJson 'power-state.json' $taskState
    Write-Output 'Temporary power policy applied; running A B B A A B.'
    while (-not $taskChild.HasExited) {
        $taskSample = [ordered]@{ at = [DateTimeOffset]::UtcNow.ToString('o') }
        try {
            $taskSample['processors'] = @(Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -OperationTimeoutSec 5 | Select-Object Name,ProcessorFrequency,PercentProcessorPerformance,PercentProcessorTime)
            $taskSample['battery'] = @(Get-CimInstance Win32_Battery -OperationTimeoutSec 5 | Select-Object BatteryStatus,EstimatedChargeRemaining)
            $taskSample['active_scheme'] = [regex]::Match((Invoke-TaskPower -PowerArgs @('/getactivescheme')), '[0-9a-fA-F-]{36}').Value
        } catch { $taskSample['sample_error'] = $_.Exception.Message }
        [System.IO.File]::AppendAllText((Join-Path $taskEvidence 'frequency.jsonl'), ($taskSample | ConvertTo-Json -Depth 8 -Compress) + "`n", $taskUtf8)
        $taskChild.WaitForExit(10000) | Out-Null
        $taskChild.Refresh()
    }
    $taskChild.WaitForExit()
    $taskState['launcher_exit_code'] = $taskChild.ExitCode
    if ($taskChild.ExitCode -ne 0) { throw "A/B runner failed with exit $($taskChild.ExitCode); inspect retained logs." }
} catch {
    $taskState['failure'] = $_.Exception.Message
    throw
} finally {
    if ($taskChild -and -not $taskChild.HasExited) {
        Write-Output 'Waiting for the owned benchmark runner to exit before restoring power policy.'
        $taskChild.WaitForExit()
    }
    Invoke-TaskPower -PowerArgs @('/setactive',$taskOriginal) | Out-Null
    $taskRestored = [regex]::Match((Invoke-TaskPower -PowerArgs @('/getactivescheme')), '[0-9a-fA-F-]{36}').Value
    $taskState['restored'] = ($taskRestored -eq $taskOriginal)
    if ($taskCreated -and $taskState['restored']) { Invoke-TaskPower -PowerArgs @('/delete',$taskTemporary) | Out-Null }
    $taskState['finished_at'] = [DateTimeOffset]::UtcNow.ToString('o')
    Save-TaskJson 'power-state.json' $taskState
    Write-Output "Original power scheme restored: $($taskState['restored'])"
}
