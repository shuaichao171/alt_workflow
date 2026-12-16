#Requires -Version 7.0
<#
.SYNOPSIS
在新的输出目录运行正方形板静力算例。-Refine 增加 40 × 40 网格。
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$OutputDir,
    [string]$Abaqus = $env:ABAQUS_CMD,
    [switch]$Refine,
    [switch]$SkipPlot
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if (-not $Abaqus) {
    $paths = Join-Path $PSScriptRoot '../../../private/paths.md'
    if (Test-Path -LiteralPath $paths -PathType Leaf) {
        $row = Select-String -LiteralPath $paths -Encoding UTF8 -Pattern '^\| `ABAQUS_CMD` \|[^|]*\| `([^`]+)`'
        if ($row) { $Abaqus = $row.Matches[0].Groups[1].Value }
    }
}
if (-not $Abaqus) { $Abaqus = 'abq2020.bat' }
if (Test-Path -LiteralPath $Abaqus -PathType Leaf) {
    $commandPath = (Resolve-Path -LiteralPath $Abaqus).Path
} else {
    $candidates = @(Get-Command -Name $Abaqus -CommandType Application -All -ErrorAction SilentlyContinue)
    if ($candidates.Count -ne 1) { throw 'Abaqus 命令不存在或匹配多个版本。用 -Abaqus 指定版本命令的完整路径。' }
    $commandPath = $candidates[0].Source
}
if (Test-Path -LiteralPath $OutputDir) { throw '输出目录已存在。请为本次运行指定一个新目录。' }
$root = (New-Item -ItemType Directory -Path $OutputDir).FullName

function Invoke-SquareStage {
    param([string]$Log, [string[]]$Options, [string[]]$Products)
    & $commandPath @Options *> $Log
    if ($LASTEXITCODE -ne 0) { throw "Abaqus 退出码 $LASTEXITCODE，见 $PWD/$Log" }
    foreach ($item in $Products) {
        if (-not (Test-Path -LiteralPath $item -PathType Leaf) -or (Get-Item -LiteralPath $item).Length -eq 0) {
            throw "未生成有效的 $item，见 $PWD/$Log"
        }
    }
}

function Invoke-SquareMesh {
    param([int]$Count)
    $folder = New-Item -ItemType Directory -Path (Join-Path $root "mesh$Count")
    Push-Location -LiteralPath $folder.FullName
    try {
        $env:SQUARE_DIVISIONS = "$Count"
        foreach ($name in 'build_square.py','check_square.py','view_square.py') {
            Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $folder.FullName
        }
        Invoke-SquareStage 'build.log' @('cae','noGUI=build_square.py') @('SquarePlate.cae','SquarePlate.inp','model_ready.txt')
        Invoke-SquareStage 'solve.log' @('job=SquarePlate','cpus=1','interactive') @('SquarePlate.sta','SquarePlate.msg','SquarePlate.odb')
        if (-not (Select-String -LiteralPath 'SquarePlate.sta' -SimpleMatch 'THE ANALYSIS HAS COMPLETED SUCCESSFULLY' -Quiet)) {
            throw "未确认 Standard 正常结束，检查 $PWD 中的 sta、msg 和 dat 文件。"
        }
        Invoke-SquareStage 'extract.log' @('python','check_square.py') @('checks.json','midline.csv','nodes.csv')
        $data = Get-Content -LiteralPath 'checks.json' -Raw | ConvertFrom-Json
        if ($data.passed -ne $true -or $data.elements -ne ($Count*$Count)) { throw "数值或网格检查未通过，见 $PWD/checks.json" }
        if (-not $SkipPlot) {
            Invoke-SquareStage 'plot.log' @('cae','noGUI=view_square.py') @('SquarePlate_U3.png')
        }
        Write-Host ("{0} x {0}  U3 = {1:F7} mm  RF3 = {2:F6} N" -f $Count,$data.U3_mid_mm,$data.reaction_N[2])
        return $data
    } finally {
        Pop-Location
    }
}

$previous = $env:SQUARE_DIVISIONS
Push-Location -LiteralPath $root
try {
    Invoke-SquareStage 'release.log' @('information=release') @('release.log')
    $release = Select-String -LiteralPath 'release.log' -Pattern '^\s*Abaqus\s+\d{4}.*$' | Select-Object -First 1
    if (-not $release) { throw "无法确认 Abaqus 版本，见 $root/release.log" }
    Write-Host $release.Line
    $summary = [ordered]@{release=$release.Line.Trim(); mesh20=(Invoke-SquareMesh 20)}
    if ($Refine) {
        $summary.mesh40 = Invoke-SquareMesh 40
        $diff = 100 * [math]::Abs($summary.mesh20.U3_mid_mm / $summary.mesh40.U3_mid_mm - 1)
        $summary.relative_difference_percent = $diff
        Write-Host ("中点 U3 相对差异 {0:F5}%" -f $diff)
    }
    $summary | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath 'summary.json' -Encoding utf8
    Write-Host "结果目录 $root"
} finally {
    $env:SQUARE_DIVISIONS = $previous
    Pop-Location
}
