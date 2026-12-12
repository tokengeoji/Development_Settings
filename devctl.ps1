param([Parameter(ValueFromRemainingArguments=$true)][string[]] $Arguments)
$ErrorActionPreference = 'Stop'
if ($Arguments[0] -eq 'usb') {
    if ($Arguments[1] -eq 'list') { usbipd.exe list; exit $LASTEXITCODE }
    $bus = $Arguments[2]
    if ($bus -notmatch '^\d+-\d+(\.\d+)*$') { throw 'Provide a bus ID from usb list' }
    switch ($Arguments[1]) {
        'bind' { usbipd.exe bind --busid $bus }
        'attach' { usbipd.exe attach --wsl --busid $bus }
        'reconnect' { usbipd.exe attach --wsl --busid $bus --auto-attach }
        'detach' { usbipd.exe detach --busid $bus }
        default { throw 'Use usb list, bind, attach, reconnect or detach' }
    }
} else {
    wsl.exe -d Ubuntu-22.04 -- bash -c 'export PATH="$HOME/.local/share/devctl/bin:$HOME/.local/bin:$PATH"; exec devctl "$@"' devctl @Arguments
}
exit $LASTEXITCODE
