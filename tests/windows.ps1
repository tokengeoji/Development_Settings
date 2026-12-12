$ErrorActionPreference = 'Stop'
foreach ($file in @('install.ps1', 'devctl.ps1')) {
    $tokens = $null
    $issues = $null
    $null = [Management.Automation.Language.Parser]::ParseFile((Join-Path (Get-Location) $file), [ref]$tokens, [ref]$issues)
    if ($issues.Count) { throw 'PowerShell syntax failure' }
}
. ./install.ps1 -DryRun
$sample = "[wsl2]`nmemory=4GB`n# keep`n[experimental]`noption=true"
$values = @{ memory = '8GB'; processors = 4; networkingMode = 'nat' }
$once = Set-DevWslConfig $sample $values
$twice = Set-DevWslConfig $once $values
if ($once -cne $twice -or !$once.Contains('# keep') -or !$once.Contains('memory=8GB') -or
    !$once.Contains('option=true') -or $once.IndexOf('processors=4') -gt $once.IndexOf('[experimental]')) {
    throw 'WSL config preservation failure'
}
Write-Output 'PowerShell checks passed'
