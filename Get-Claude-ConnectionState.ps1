param([switch]$StopCli)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$tracked = @{}
$resolved = Get-Command -Name claude.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source
$cliPaths = @((Join-Path $env:USERPROFILE '.local\bin\claude.exe'), $resolved) | Where-Object { $_ }
$previousClear = 0
function Get-View {
    $all = @(Get-CimInstance Win32_Process)
    $roots = @($all | Where-Object {
        ($_.Name -ieq 'claude.exe' -and ($_.ExecutablePath -in $cliPaths -or -not $_.ExecutablePath)) -or (
            $_.Name -ieq 'node.exe' -and $_.CommandLine -match '(?i)(?:[\\/]@anthropic-ai[\\/]claude-code(?:[\\/]|$)|[\\/]claude-code[\\/]cli\.js(?:["\s]|$))'
        )
    })
    $members = @{}
    foreach ($p in $all) {
        if ($tracked.ContainsKey($p.ProcessId) -and $tracked[$p.ProcessId] -eq $p.CreationDate) {
            $members[$p.ProcessId] = $p
        }
    }
    foreach ($p in $roots) { $members[$p.ProcessId] = $p }
    do {
        $count = $members.Count
        foreach ($p in $all) {
            if (-not $members.ContainsKey($p.ProcessId) -and $members.ContainsKey($p.ParentProcessId) -and $p.CreationDate -ge $members[$p.ParentProcessId].CreationDate) {
                $members[$p.ProcessId] = $p
            }
        }
    } while ($members.Count -ne $count)
    foreach ($p in $members.Values) { $tracked[$p.ProcessId] = $p.CreationDate }
    return @{Members=$members; Roots=$roots}
}
function Get-OpenTcpCount {
    # TimeWait is normal after a socket closes and is not a live session.
    $connections = @(Get-NetTCPConnection -ErrorAction Stop)
    return @($connections | Where-Object {
        $tracked.ContainsKey([uint32]$_.OwningProcess) -and
        $_.State -in 'Established','SynSent','SynReceived','CloseWait','FinWait1','FinWait2','Closing','LastAck'
    }).Count
}
function Stop-View($snapshot) {
    # Stop the roots first, then their already identified children. Check the
    # creation time before stopping anything so a reused PID is not targeted.
    $rootIds = @($snapshot.Roots | ForEach-Object { $_.ProcessId })
    $ordered = @($snapshot.Roots) + @($snapshot.Members.Values | Where-Object { $_.ProcessId -notin $rootIds })
    foreach ($p in $ordered) {
        $id = $p.ProcessId
        $current = Get-CimInstance Win32_Process -Filter "ProcessId=$id"
        if ($current -and $current.CreationDate -eq $p.CreationDate) {
            try { Stop-Process -Id $id -ErrorAction Stop } catch { }
        }
    }
}
$initial = Get-View
if ($StopCli) { Stop-View $initial }
$deadline = [DateTime]::UtcNow.AddSeconds(9)
do {
    $view = Get-View
    $tcp = Get-OpenTcpCount
    if ($view.Members.Count -eq 0 -and $tcp -eq 0) { $previousClear++ } else { $previousClear = 0 }
    if (-not $StopCli -or $previousClear -ge 2) { break }
    if ($view.Members.Count -gt 0) { Stop-View $view }
    Start-Sleep -Milliseconds 550
} while ([DateTime]::UtcNow -lt $deadline)
[pscustomobject]@{
    clear=($view.Members.Count -eq 0 -and $tcp -eq 0 -and (-not $StopCli -or $previousClear -ge 2));
    initial=$initial.Members.Count; processes=$view.Members.Count; tcp=$tcp
} | ConvertTo-Json -Compress
