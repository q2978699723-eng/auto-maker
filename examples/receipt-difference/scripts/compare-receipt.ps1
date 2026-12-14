#requires -Version 7.0
[CmdletBinding()]
param([AllowEmptyString()][string]$Row = '')
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
function Stop-Receipt([string]$Message, [int]$Code) {
    [Console]::Error.WriteLine($Message)
    exit $Code
}
if (!$PSBoundParameters.ContainsKey('Row') -and [Console]::IsInputRedirected) {
    $Row = [Console]::In.ReadToEnd().TrimEnd([char[]]"`r`n")
}
if ([string]::IsNullOrWhiteSpace($Row)) { Stop-Receipt '请提供品名、应收数和实收数。' 2 }
if ($Row -match '[\r\n]') { Stop-Receipt '请一次只提供一行。' 3 }
if ($Row.Contains("`t")) { $fields = $Row.Split([char]9) }
else { $fields = $Row.Trim() -split '\s+' }
if ($fields.Length -gt 3) { Stop-Receipt '请按品名、应收数、实收数提供三列。品名有空格时请用制表符分列。' 3 }
$labels = @('品名','应收数','实收数')
$missing = @()
for ($i = 0; $i -lt 3; $i++) {
    if ($i -ge $fields.Length -or [string]::IsNullOrWhiteSpace($fields[$i])) { $missing += $labels[$i]; continue }
    $fields[$i] = $fields[$i].Trim()
    if ($i -eq 0) { continue }
    if ($fields[$i] -match '^-') { Stop-Receipt "$($labels[$i])不接受负数，请核对原始单据。" 3 }
    if ($fields[$i] -cnotmatch '^[0-9]+(?:\.[0-9]+)?$') { Stop-Receipt "$($labels[$i])须为非负整数或小数，请核对原始单据。" 3 }
}
if ($missing.Count) { Stop-Receipt "请补充$($missing -join '、')。" 2 }
$expected = $fields[1].Split('.')
$actual = $fields[2].Split('.')
$f1 = if ($expected.Length -eq 2) { $expected[1] } else { '' }
$f2 = if ($actual.Length -eq 2) { $actual[1] } else { '' }
$scale = [Math]::Max($f1.Length,$f2.Length)
$culture = [Globalization.CultureInfo]::InvariantCulture
$left = [bigint]::Parse($expected[0]+$f1.PadRight($scale,'0'),$culture)
$right = [bigint]::Parse($actual[0]+$f2.PadRight($scale,'0'),$culture)
$delta = [bigint]::Subtract($right,$left)
$digits = [bigint]::Abs($delta).ToString($culture).PadLeft(($scale+1),'0')
if ($scale -gt 0) { $digits = $digits.Insert(($digits.Length-$scale),'.').TrimEnd('0').TrimEnd('.') }
$result = switch ($delta.Sign) {
   -1 { "少收 $digits" }
    0 { '收货一致，差额 0' }
    1 { "多收 $digits" }
}
[Console]::WriteLine("$($fields[0])｜应收 $($fields[1])｜实收 $($fields[2])｜$result")
exit 0
