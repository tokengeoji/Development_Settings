[CmdletBinding()]
param(
    [switch] $DryRun, [switch] $Ram75, [ValidateRange(0,1024)][int] $Cpu = 0,
    [ValidateSet('Keep','Mirrored','NAT')][string] $Network = 'Keep',
    [switch] $Usb, [switch] $SkipDesktop, [switch] $RestoreConfig
)
$ErrorActionPreference = 'Stop'
$distro = 'Ubuntu-22.04'
function Set-DevWslConfig([string] $Text, [hashtable] $Values) {
    $lines = [Collections.Generic.List[string]]::new()
    $lines.AddRange([string[]]($Text -split '\r?\n'))
    $start = -1
    $end = $lines.Count
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match '^\s*\[wsl2\]\s*$') {
            if ($start -ge 0) { throw 'Duplicate wsl2 section' }
            $start = $i
        } elseif ($start -ge 0 -and $lines[$i] -match '^\s*\[' -and $end -eq $lines.Count) {
            $end = $i
        }
    }
    if ($start -lt 0) {
        $start = $lines.Count
        $lines.Add('[wsl2]')
        $end = $lines.Count
    }
    foreach ($key in ($Values.Keys | Sort-Object)) {
        $found = $false
        for ($i = $start + 1; $i -lt $end; $i++) {
            if ($lines[$i] -match "^\s*$key\s*=") {
                if ($found) { throw 'Duplicate WSL option' }
                $lines[$i] = "$key=$($Values[$key])"
                $found = $true
            }
        }
        if (!$found) { $lines.Insert($end, "$key=$($Values[$key])"); $end++ }
    }
    return ($lines -join "`r`n")
}
if ($DryRun) {
    Write-Output 'Plan: verify WSL2 and Ubuntu-22.04, optionally back up and edit WSL config, install Orca Desktop and Linux tools.'
    return
}
$config = Join-Path $HOME '.wslconfig'
if ($RestoreConfig) {
    Copy-Item -LiteralPath "$config.devctl.bak" -Destination $config -Force
    return
}
if (!(Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    winget install --exact --id Microsoft.WSL
    if ($LASTEXITCODE) { throw 'Check WSL installation and Windows optional features' }
    Write-Output 'Restart if requested, then rerun to install Ubuntu-22.04.'
    return
}
$installed = (wsl.exe --list --quiet 2>$null | Out-String).Replace("`0",'')
if ($installed -notmatch '(?m)^\s*Ubuntu-22\.04\s*$') {
    wsl.exe --install --distribution $distro
    if ($LASTEXITCODE -and $LASTEXITCODE -ne 3010) { throw 'WSL install failed. Check elevation and virtualization.' }
    Write-Output 'Finish Ubuntu account creation and restart Windows if prompted. Run this script again.'
    return
}
$details = (wsl.exe --list --verbose | Out-String).Replace("`0",'')
if ($details -notmatch '(?m)Ubuntu-22\.04\s+.+\s+2\s*$') {
    wsl.exe --set-version $distro 2
    if ($LASTEXITCODE) { throw 'WSL2 conversion failed' }
}
$options = @{}
if ($Ram75) {
    $bytes = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
    $options.memory = "$([Math]::Floor(0.75 * $bytes / 1MB))MB"
}
if ($Cpu) { $options.processors = $Cpu }
if ($Network -ne 'Keep') {
    $build = [int](Get-CimInstance Win32_OperatingSystem).BuildNumber
    $options.networkingMode = if ($Network -eq 'Mirrored' -and $build -ge 22621) { 'mirrored' } else { 'nat' }
}
if ($options.Count) {
    $old = if (Test-Path $config) { [IO.File]::ReadAllText($config) } else { '' }
    $new = Set-DevWslConfig $old $options
    if ($new -cne $old) {
        if (Test-Path $config) { Copy-Item $config "$config.devctl.bak" -Force }
        [IO.File]::WriteAllText("$config.devctl.tmp", $new, [Text.UTF8Encoding]::new($false))
        Move-Item "$config.devctl.tmp" $config -Force
        Write-Output 'Save work in every distro first. Run wsl --shutdown manually to apply settings.'
    }
}
if ($Usb -and !(Get-Command usbipd.exe -ErrorAction SilentlyContinue)) {
    winget install --exact --id dorssel.usbipd-win
    if ($LASTEXITCODE) { throw 'Check usbipd-win installation' }
}
if (!$SkipDesktop) {
    $release = Invoke-RestMethod 'https://api.github.com/repos/stablyai/orca/releases/latest'
    $name = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'orca-windows-setup-arm64.exe' } else { 'orca-windows-setup.exe' }
    $asset = $release.assets | Where-Object name -eq $name
    $installedOrca = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -like 'Orca*' -and $_.DisplayVersion -eq $release.tag_name.TrimStart('v') }
    if (!$installedOrca) {
        $file = Join-Path $env:TEMP "$([guid]::NewGuid()).exe"
        try {
            Invoke-WebRequest $asset.browser_download_url -OutFile $file -UseBasicParsing
            if ("sha256:$((Get-FileHash $file -Algorithm SHA256).Hash)" -ne $asset.digest) { throw 'Invalid installer digest' }
            if ((Start-Process $file -PassThru -Wait).ExitCode) { throw 'Orca setup failed' }
        } finally { Remove-Item $file -ErrorAction SilentlyContinue }
    }
}
$folder = (wsl.exe -d $distro -- wslpath -a "$PSScriptRoot").Trim()
if ($LASTEXITCODE -or !$folder) { throw 'Check WSL file mounting' }
wsl.exe -d $distro -- bash "$folder/install.sh"
if ($LASTEXITCODE) { throw 'Linux setup failed. Resolve the prerequisite and rerun.' }
Write-Output 'Open Orca Desktop, select the Ubuntu-22.04 WSL Host, approve pairing, and open the Linux workspace.'
