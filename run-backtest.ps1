<#
.SYNOPSIS
    一键回测 + 自动生成可视化图表（利润曲线 / K线买卖点）。
    图表文件带时间戳，每次运行都会留下独立文件，方便对比。

.EXAMPLE
    # 只回测 + 利润曲线图
    .\run-backtest.ps1 -Strategy SmaOptimizedStrategy

    # 指定回测时间范围，并额外生成 K线图
    .\run-backtest.ps1 -Strategy SmaOptimizedStrategy -Timerange 20260801- -Candles 20261101-20261120

    # 生成后自动用浏览器打开图表
    .\run-backtest.ps1 -Strategy SmaOptimizedStrategy -Open
#>
param(
    [string]$Strategy = "SmaOptimizedStrategy",   # 策略名
    [string]$Timerange = "",                       # 回测时间范围，如 "20260801-"；留空 = 全部数据
    [string]$Candles = "",                         # K线图时间范围，如 "20261101-20261120"；留空 = 不生成 K线图
    [switch]$Open                                  # 生成后自动用默认浏览器打开
)

$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

$ft       = Join-Path $PSScriptRoot ".venv\Scripts\freqtrade.exe"
$plotDir  = Join-Path $PSScriptRoot "user_data\plot"
$stamp    = Get-Date -Format "yyyyMMdd-HHmmss"

Write-Host "`n===== [1/3] 回测: $Strategy =====" -ForegroundColor Cyan
if ($Timerange) {
    & $ft backtesting --config config.json --strategy $Strategy --timerange $Timerange 2>&1 | Out-Host
} else {
    & $ft backtesting --config config.json --strategy $Strategy 2>&1 | Out-Host
}
if ($LASTEXITCODE -ne 0) {
    Write-Host "`n[失败] 回测退出码 $LASTEXITCODE，未生成图表。" -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host "`n===== [2/3] 生成利润曲线图 =====" -ForegroundColor Cyan
& $ft plot-profit --config config.json --trade-source file 2>&1 | Out-Host
$profitSrc = Join-Path $plotDir "freqtrade-profit-plot.html"
if (Test-Path $profitSrc) {
    $profitDst = Join-Path $plotDir "profit-${Strategy}-${stamp}.html"
    Move-Item $profitSrc $profitDst -Force
    Write-Host "[OK] 利润曲线: $profitDst" -ForegroundColor Green
    if ($Open) { Start-Process $profitDst }
} else {
    Write-Host "[警告] 未生成利润曲线图" -ForegroundColor Yellow
}

if ($Candles) {
    Write-Host "`n===== [3/3] 生成 K线图 ($Candles) =====" -ForegroundColor Cyan
    & $ft plot-dataframe --config config.json --strategy $Strategy --pairs BTC/USDT --timerange $Candles 2>&1 | Out-Host
    $candleSrc = Join-Path $plotDir "freqtrade-plot-BTC_USDT-5m.html"
    if (Test-Path $candleSrc) {
        $candleDst = Join-Path $plotDir "candles-${Strategy}-${stamp}.html"
        Move-Item $candleSrc $candleDst -Force
        Write-Host "[OK] K线图: $candleDst" -ForegroundColor Green
        if ($Open) { Start-Process $candleDst }
    } else {
        Write-Host "[警告] 未生成 K线图" -ForegroundColor Yellow
    }
} else {
    Write-Host "`n[跳过] K线图（加 -Candles 参数才生成，例如 -Candles 20261101-20261120）" -ForegroundColor DarkGray
}

Write-Host "`n完成。" -ForegroundColor Cyan
