$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$stem = 'WordCounter-1.6.0-rc7-Windows-x64-Google'
$zip = Join-Path $root "release-candidate/$stem.zip"
$out = Join-Path $root "release-candidate/$stem-Unpack.exe"
if (Test-Path -LiteralPath $out) {throw 'Choose a fresh release directory.'}
$csc = Join-Path $env:SystemRoot 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
& $csc /nologo /optimize+ /target:winexe /platform:x64 /codepage:65001 /reference:System.IO.Compression.dll /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/win32icon:$root\assets\signal-icon.ico" "/resource:$zip,portable.zip" "/out:$out" "$root\work\Payload.cs" "$PSScriptRoot\Unpack.cs"
if ($LASTEXITCODE) {throw 'GUI compilation failed'}
Get-FileHash -LiteralPath $zip,$out | Format-List
