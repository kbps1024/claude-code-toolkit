[CmdletBinding()]
param([string]$Proxy = $(if ($env:CLAUDE_TOOLKIT_PROXY) { $env:CLAUDE_TOOLKIT_PROXY } else { 'http://127.0.0.1:7897' }), [switch]$NoScore, [switch]$Json, [ValidateSet('all','proxy','system')][string]$Only = 'all')
$ErrorActionPreference = 'Stop'
$parsedProxy = $null
if ($Only -ne 'system' -and (-not [uri]::TryCreate($Proxy, [UriKind]::Absolute, [ref]$parsedProxy) -or
    $parsedProxy.Scheme -notin 'http','https','socks5','socks5h' -or -not $parsedProxy.IsLoopback -or
    $parsedProxy.UserInfo -or $parsedProxy.AbsolutePath -ne '/' -or $parsedProxy.Query -or $parsedProxy.Fragment)) {
    throw 'Use a local Clash proxy URL without credentials, for example http://127.0.0.1:7897.'
}
$curl = (Get-Command curl.exe -CommandType Application | Select-Object -First 1).Source
$trace = 'https://api.anthropic.com/cdn-cgi/trace'
$cache = @{}
function Get-HttpSample([string]$Url, [string[]]$Route) {
    $argsForCurl = @('--disable','--silent','--connect-timeout','4','--max-time','8',
        '--proto','=https','--write-out',"`nTOOLKIT_STATUS=%{http_code},%{time_starttransfer}") + $Route + @($Url)
    $lines = @(& $curl @argsForCurl 2>$null)
    $rc = $LASTEXITCODE
    $body = @(); $code = '000'; $first = $null
    foreach ($line in $lines) {
        if ($line -match '^TOOLKIT_STATUS=(\d{3}),(\d+(?:\.\d+)?)$') {
            $code=$Matches[1]; $first=[math]::Round(1000*[double]::Parse($Matches[2],[Globalization.CultureInfo]::InvariantCulture))
        } else { $body += $line }
    }
    @{Code=$code; First=$first; Exit=$rc; Body=($body -join "`n")}
}
function Get-Sample([string]$Id, [string]$Label, [string[]]$Route) {
    $sample = Get-HttpSample -Url $trace -Route $Route
    $clock = Get-Date -Format 'HH:mm:ss'
    $result = [ordered]@{ id=$Id; label=$Label; time=$clock; http=$sample.Code; ttfb_ms=$null; version=$null; ip=$null; score=$null; risk=$null; error=$null }
    if ($sample.Code -ne '000') { $result.ttfb_ms = $sample.First }
    if ($sample.Code -notmatch '^2\d\d$' -or $sample.Exit -ne 0) {
        $detail = if ($sample.Exit -eq 28) { 'timeout' } elseif ($sample.Code -ne '000') { "HTTP $($sample.Code)" } else { "curl error $($sample.Exit)" }
        $result.error = $detail
        return [pscustomobject]$result
    }
    $detected = $null
    $m = [regex]::Match($sample.Body,'(?m)^ip=([^\s]+)\r?$')
    if (-not $m.Success -or -not [Net.IPAddress]::TryParse($m.Groups[1].Value,[ref]$detected)) {
        $result.error = "HTTP $($sample.Code), no valid egress IP"
        return [pscustomobject]$result
    }
    $version = if ($detected.AddressFamily -eq [Net.Sockets.AddressFamily]::InterNetwork) {'IPv4'} else {'IPv6'}
    $ip = $detected.ToString()
    $score = $null
    $risk = $null
    if (-not $NoScore) {
        if ($cache.ContainsKey($ip)) { $risk = $cache[$ip]; $score = $risk.trust_score } else {
            $rating = Get-HttpSample -Url ('https://ip.net.coffee/api/iprisk/' + $ip) -Route $Route
            if ($rating.Exit -eq 0 -and $rating.Code -eq '200') {
                try {
                    $raw = $rating.Body | ConvertFrom-Json
                    $n = $raw.trust_score
                    if (($n -is [ValueType]) -and ($n -isnot [bool]) -and $n -ge 0 -and $n -le 100) {
                        $score = $n
                        $risk = @{ trust_score=$n; countryCode=$raw.countryCode; is_tor=$raw.is_tor; is_abuser=$raw.is_abuser; is_vpn=$raw.is_vpn; is_proxy=$raw.is_proxy; is_datacenter=$raw.is_datacenter; isResidential=$raw.isResidential; is_crawler=$raw.is_crawler }
                        $cache[$ip] = $risk
                    }
                } catch { }
            }
        }
    }
    $result.version = $version
    $result.ip = $ip
    $result.score = $score
    $result.risk = $risk
    return [pscustomobject]$result
}
if (-not $Json) {
    Write-Host 'PowerShell network comparison: api.anthropic.com (public HTTPS trace only)'
    Write-Host 'No Claude executable, OAuth credentials or model requests are used.'
    Write-Host 'No explicit proxy does not bypass TUN. Repeat with only TUN changed to compare.'
    if (-not $NoScore) { Write-Host 'Egress IPs will be sent to Net.Coffee for scoring.' }
}
$routes = @(
    @{ Id='proxy'; Label="Explicit proxy ($Proxy)"; Route=@('--proxy',$Proxy,'--noproxy','localhost,127.0.0.1,::1') },
    @{ Id='system'; Label='No explicit proxy (system routing / TUN)'; Route=@('--noproxy','*') }
)
$results = @(foreach ($route in $routes) {
    if ($Only -ne 'all' -and $route.Id -ne $Only) { continue }
    $row = Get-Sample @route
    if ($Json) { $row } elseif ($row.error) {
        Write-Host ("[{0}] {1}: {2}; no score" -f $row.time,$row.label,$row.error) -ForegroundColor Yellow
    } else {
        $formattedScore = if ($null -ne $row.score) { "$($row.score)/100" } elseif ($NoScore) { 'skipped' } else { 'unavailable' }
        Write-Host ("[{0}] {1}: HTTP {2} | {3} ms TTFB | {4} {5} | Trust Score {6}" -f $row.time,$row.label,$row.http,$row.ttfb_ms,$row.version,$row.ip,$formattedScore)
    }
})
if ($Json) { ConvertTo-Json -InputObject $results -Compress }
