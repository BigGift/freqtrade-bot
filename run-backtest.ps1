<#
.SYNOPSIS
    一键回测 + 自动生成可视化图表（利润曲线 / K线买卖点）。
    图表文件带时间戳，每次运行都会留下独立文件，方便对比。

.EXAMPLE
    # BTC：只回测 + 利润曲线图
    .\run-backtest.ps1 -Strategy SmaOptimizedStrategy

    # 黄金：用黄金配置 + 黄金策略，并额外生成 K线图
    .\run-backtest.ps1 -Config config-gold.json -Strategy GoldStrategy -Candles 20261101-20261120

    # 均值回归策略（5 币对，15m）：注意要用 -Timerange 控制回测区间
    .\run-backtest.ps1 -Config config-meanrev.json -Strategy MeanReversionV1 -Timerange 20260605-20261202

    # 生成后自动用浏览器打开图表
    .\run-backtest.ps1 -Strategy SmaOptimizedStrategy -Open
#>
param(
    [string]$Strategy = "SmaOptimizedStrategy",   # 策略名
    [string]$Config = "config.json",              # 配置文件（黄金用 config-gold.json）
    [string]$Timerange = "",                       # 回测时间范围，如 "20260801-"；留空 = 全部数据
    [string]$Candles = "",                         # K线图时间范围，如 "20261101-20261120"；留空 = 不生成 K线图
    [string]$Pairs = "",                           # K线图交易对，留空 = 自动读取配置文件白名单第一个
    [switch]$Open                                  # 生成后自动用默认浏览器打开
)

$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

$ft       = Join-Path $PSScriptRoot ".venv\Scripts\freqtrade.exe"
$plotDir  = Join-Path $PSScriptRoot "user_data\plot"
$stamp    = Get-Date -Format "yyyyMMdd-HHmmss"
$cfg      = Get-Content $Config -Raw | ConvertFrom-Json

# 未指定交易对时，自动从配置文件白名单取第一个
if (-not $Pairs) {
    $Pairs = $cfg.exchange.pair_whitelist[0]
}

Write-Host "`n===== [1/3] 回测: $Strategy ($Config) =====" -ForegroundColor Cyan
if (-not $Timerange -and $Candles) {
    Write-Host "[提示] 未指定 -Timerange，回测将使用全部历史数据；-Candles 只影响第 3 步 K 线图的范围。" -ForegroundColor Yellow
}
if ($Timerange) {
    & $ft backtesting --config $Config --strategy $Strategy --timerange $Timerange 2>&1 | Out-Host
} else {
    & $ft backtesting --config $Config --strategy $Strategy 2>&1 | Out-Host
}
if ($LASTEXITCODE -ne 0) {
    Write-Host "`n[失败] 回测退出码 $LASTEXITCODE，未生成图表。" -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host "`n===== [2/3] 生成利润曲线图 =====" -ForegroundColor Cyan
& $ft plot-profit --config $Config --trade-source file 2>&1 | Out-Host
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
    Write-Host "`n===== [3/3] 生成 K线图 ($Pairs / $Candles) =====" -ForegroundColor Cyan
    & $ft plot-dataframe --config $Config --strategy $Strategy --pairs $Pairs --timerange $Candles 2>&1 | Out-Host
    $pairTag = $Pairs -replace '[/ .@$+:]', '_'
    $tf = $cfg.timeframe
    $candleSrc = Join-Path $plotDir "freqtrade-plot-${pairTag}-${tf}.html"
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
