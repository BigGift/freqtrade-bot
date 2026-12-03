# freqtrade-bot

一个基于 [freqtrade](https://www.freqtrade.io/) 的**最小可运行**自动化交易学习项目。

目标：用最少的步骤，让你跑通「下载数据 → 回测策略 → 模拟盘（dry-run）」的完整流程，并且能自己动手写策略。

- 交易品种：币安现货 `BTC/USDT`
- 时间周期：5 分钟 K 线（5m）
- 当前为**学习/模拟**用途，不接真钱

---

## 目录结构

```
freqtrade-bot/
├── config.json                      # BTC 配置（主配置）
├── config-gold.json                 # 黄金配置（PAXG/USDT）
├── config-multi.json                # 多币对永续配置（XRP/DOGE/BNB/SOL/ASTER，1m，maker 手续费）
├── config-meanrev.json              # 均值回归策略配置（同 5 币对，15m，maker 手续费）
├── README.md                        # 本文件
├── run-backtest.ps1                 # 一键回测 + 自动生成图表（见下文）
├── requirements.txt                 # 依赖清单
├── user_data/
│   ├── strategies/
│   │   ├── SimpleStrategy.py        # 示例策略：双均线金叉/死叉
│   │   ├── SmaOptimizedStrategy.py  # BTC 参数化策略：可用 hyperopt 自动调参
│   │   ├── GoldStrategy.py          # 黄金（PAXG/USDT:USDT 永续）3m 区间+趋势+成交量双向策略（1h 高周期过滤 + 事件日历避险）
│   │   ├── GoldBTCStrategyV1.py     # 黄金多模块策略（1m，10x 杠杆，模块开关，已废弃）
│   │   ├── MultiChannelSwingV1.py   # 多币对通道波段策略（1m 判通道 + 1m 下单，未通过样本外验证）
│   │   ├── MeanReversionV1.py       # 均值回归策略（15m 布林带+RSI，4h EMA200 定方向，已通过样本外验证）★
│   │   └── SmaOptimizedStrategy.json # hyperopt 找到的最优参数（回测自动加载）
│   ├── data/
│   │   └── binance/                 # 下载的历史 K 线数据（回测用）
│   ├── backtest_results/            # 回测报告输出（zip + meta.json）
│   ├── hyperopt_results/            # hyperopt 自动调参结果
│   └── plot/                        # 生成的 HTML 图表（利润曲线、K 线买卖点）
└── .venv/                           # Python 虚拟环境（已装好 freqtrade）
```

---

## 环境说明

本项目**不使用 Docker**，直接用 Python 虚拟环境安装：

| 组件 | 版本 |
|---|---|
| Python | 3.12.10 |
| freqtrade | 2026.10 |
| TA-Lib | 0.8.3.post1 |
| ccxt | 4.5.94 |
| hyperopt 依赖 | optuna 5.1.0 / scikit-learn 1.9.1 |
| 绘图依赖 | plotly 7.2.0 |

所有依赖已安装到 `.venv`，无需重新安装。以后若重装，命令为：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install "freqtrade[hyperopt,plot]"   # 一次装齐：回测 + 调参 + 绘图
```

---

## 快速开始

所有命令都要在**项目根目录**（`D:\VsWorkSpace\freqtrade-bot`）下执行：

```powershell
cd D:\VsWorkSpace\freqtrade-bot
```

### 第 1 步：下载历史数据

```powershell
# 方式 A：按天数（例如最近 365 天）
.\.venv\Scripts\freqtrade.exe download-data --config config.json --timeframe 5m --days 365

# 方式 B：按日期区间
.\.venv\Scripts\freqtrade.exe download-data --config config.json --timeframe 5m --timerange 20251101-
```

- `--timeframe 5m`：下载 5 分钟 K 线
- `--days 365`：最近 365 天；`--timerange 20251101-`：从指定日期到今天
- **第一次下载前先加 `--prepend`**：如果本地已有较新的数据、想往前补更早的历史，必须加 `--prepend`，否则只会下载"现在往前"这一段
- 数据会存到 `user_data\data\binance\`

**下载黄金数据**（PAXG/USDT:USDT 永续合约，锚定黄金的代币，1 PAXG ≈ 1 盎司黄金）：

```powershell
.\.venv\Scripts\freqtrade.exe download-data --config config-gold.json --timeframe 3m --days 365
```

> 黄金策略用 **3 分钟** K 线（区间交易，持仓约半小时），所以下载时 `--timeframe` 要写 `3m`。按需用 `--days` 控制数据量（例如 `--days 30`）。

> 黄金配置 `config-gold.json` 是**合约模式**（`trading_mode=futures`、`margin_mode=isolated`），交易对为 `PAXG/USDT:USDT`（可做多也可做空）。`download-data` 会自动同时下载：3m K 线 + 1h 标记价（mark）+ 资金费率（funding rate）三类数据，回测才会计算资金费用。此外策略用到 1h 高周期过滤，需另下 1h K 线（`--timeframe 1h`）。

> 币安现货上没有 `GOLD/USDT`，黄金代币叫 **PAXG**（PAX Gold）和 **XAUT**（Tether Gold）。本项目黄金用 PAXG/USDT（流动性更好）。

### 第 2 步：回测

```powershell
.\.venv\Scripts\freqtrade.exe backtesting --config config.json --strategy SimpleStrategy
```

回测结束后会打印完整的绩效表（交易次数、胜率、最大回撤等），并把报告保存到 `user_data\backtest_results\`。

### 第 3 步：模拟盘（dry-run）

```powershell
.\.venv\Scripts\freqtrade.exe trade --config config.json --dry-run --strategy SimpleStrategy
```

- `--dry-run`：用**真实行情、模拟成交**，不花一分钱，也不发真实订单
- 看到 `state='RUNNING'` 和 `Bot heartbeat` 就说明在跑了
- 按 `Ctrl + C` 停止

### 监控面板（FreqUI Web 面板）

机器人内置一个 Web 仪表盘（FreqUI），浏览器打开就能看余额、持仓、成交记录和 K 线买卖点，不依赖 Telegram、也不需要连外网。面板**跑在机器人进程里**，停机器人面板就停。

**配置**（黄金配置 `config-gold.json` 里已配好）：

```json
"api_server": {
  "enabled": true,
  "listen_ip_address": "127.0.0.1",
  "listen_port": 8080,
  "username": "freqtrade",
  "password": "freqtrade",
  "jwt_secret_key": "随机长字符串"
}
```

**三步使用**：

```powershell
# 1. 首次安装 UI 文件（一次性；若下载失败，先挂代理再执行）
.\.venv\Scripts\freqtrade.exe install-ui

# 2. 正常启动机器人
.\.venv\Scripts\freqtrade.exe trade --config config-gold.json --strategy GoldStrategy

# 3. 浏览器打开
# http://127.0.0.1:8080
```

登录用 `username` / `password`（默认 `freqtrade` / `freqtrade`，**记得改成自己的**）。

面板里能看到：
- 账户余额、当前持仓、未平仓订单
- 逐笔成交记录、盈亏曲线、每日收益
- 每个交易对的 K 线图 + 买入/卖出点标注

**如何停止**：
- 关闭浏览器标签页只是关掉界面，**机器人后台进程还在运行**，必须单独停止。
- 推荐：回到启动机器人的那个终端窗口，按 `Ctrl + C`。
- 终端窗口已经关了的话，在 PowerShell 执行：

```powershell
Get-Process -Name freqtrade | Stop-Process -Force
```

或者打开任务管理器，找到 `freqtrade` 进程点「结束任务」。

**FreqUI 是看什么用的？**
- `freqtrade trade` + FreqUI = 实时监控（模拟盘/实盘的余额、持仓、成交、实时 K 线），**不是用来看回测的**。
- 想看回测，两种方式：
  1. 命令行出图（最快，见下一节「如何查看回测结果」）：`plot-profit` 画利润曲线、`plot-dataframe` 画 K 线买卖点；
  2. 在 UI 里交互式跑回测：改用 `freqtrade webserver --config config-gold.json` 启动（此时**机器人不交易**），面板里会多出 Backtest 页签，可选时间范围/策略、跑回测、看结果和图表。

**安全提示**：
- `listen_ip_address` 默认 `127.0.0.1`，只有本机能访问；要让手机/别的电脑访问再改成 `0.0.0.0`，并且务必改强密码和 `jwt_secret_key`。
- 首次安装 UI 时如果下载慢或失败（访问 GitHub 受阻），先在 PowerShell 里挂代理再执行：

```powershell
$env:HTTPS_PROXY="http://127.0.0.1:21081"; $env:HTTP_PROXY="http://127.0.0.1:21081"
.\.venv\Scripts\freqtrade.exe install-ui
```

---

## 如何查看回测结果（不用每次重跑）

回测结果**已经保存在磁盘上**（`user_data\backtest_results\`），不需要每次重新跑 `backtesting`。有四种查看方式：

### 1. 表格：随时重看（终端）

```powershell
.\.venv\Scripts\freqtrade.exe backtesting-show --config config.json
```

直接读出**最近一次**保存的回测绩效表，速度快、不重新计算。

想看某一次特定的结果，用 `--backtest-filename` 指定：

```powershell
.\.venv\Scripts\freqtrade.exe backtesting-show --config config.json --backtest-filename backtest-result-2026-11-24_16-08-15.zip
```

### 2. 利润曲线图（HTML，可在 VSCode / 浏览器看）

```powershell
.\.venv\Scripts\freqtrade.exe plot-profit --config config.json
```

生成 `user_data\plot\freqtrade-profit-plot.html`，双击用浏览器打开即可看到账户资金随时间变化的曲线。

### 3. K 线图 + 买卖点标注（HTML，最直观）

```powershell
.\.venv\Scripts\freqtrade.exe plot-dataframe --config config.json --strategy SmaOptimizedStrategy --pairs BTC/USDT --timerange 20261101-20261120
```

生成 `user_data\plot\freqtrade-plot-BTC_USDT-5m.html`，在 K 线上标出每个**买入点 / 卖出点**（盈利离场绿色、亏损离场红色），适合对照理解策略到底在什么价位买卖。

### 4. 逐笔交易交互分析（终端）

```powershell
.\.venv\Scripts\freqtrade.exe backtesting-analysis --config config.json
```

进入交互式界面，可筛选/查看每一笔交易的进出场原因。

> **为什么在 VSCode 里双击那些文件"打不开"？**
> 回测结果目录里存的是三种文件：`meta.json`（只有一行元数据，不是结果）、`.zip`（压缩包，真结果在包里）、`.feather`（二进制数据）。直接双击自然打不开。
> 正确做法是用上面的命令，或把生成的 HTML 图在浏览器里打开。

> **首次使用绘图命令前**，需要装绘图依赖（本项目已装好）：
> `pip install "freqtrade[plot]"`

### 5. 一键脚本：回测后自动出图（推荐）

手动跑「回测 + 绘图」太繁琐，项目里提供了 [run-backtest.ps1](run-backtest.ps1)，一条命令自动完成**回测 → 生成利润曲线 → （可选）生成 K线图**，并且每个图表文件名都带**策略名 + 时间戳**，不会互相覆盖，方便对比不同参数/不同策略的结果。

```powershell
# BTC：最简用法，回测 + 利润曲线图
.\run-backtest.ps1 -Strategy SmaOptimizedStrategy

# 黄金：用黄金配置 + 黄金策略，并额外生成 K线图
.\run-backtest.ps1 -Config config-gold.json -Strategy GoldStrategy -Candles 20261101-20261115

# 生成后自动用浏览器打开
.\run-backtest.ps1 -Strategy SmaOptimizedStrategy -Open
```

| 参数 | 含义 | 默认值 |
|---|---|---|
| `-Strategy` | 策略名 | `SmaOptimizedStrategy` |
| `-Config` | 配置文件（黄金用 `config-gold.json`） | `config.json` |
| `-Timerange` | 回测时间范围（如 `20260801-`） | 空 = 全部数据 |
| `-Candles` | K线图时间范围（如 `20261101-20261120`） | 空 = 不生成 K线图 |
| `-Pairs` | K线图交易对（留空则自动读配置白名单） | 自动读取 |
| `-Open` | 生成后自动打开图表 | 关 |

生成的图表存在 `user_data\plot\`，命名规则：
- 利润曲线：`profit-{策略}-{时间戳}.html`
- K 线图：`candles-{策略}-{时间戳}.html`

> 若遇到「禁止运行脚本」的报错，用 `powershell -ExecutionPolicy Bypass -File .\run-backtest.ps1 -Strategy SmaOptimizedStrategy` 绕过执行策略。

---

## 策略是怎么写的（学习重点）

打开 `user_data\strategies\SimpleStrategy.py`，一个 freqtrade 策略就是一个 Python 类，核心只有 **3 个方法**：

```python
class SimpleStrategy(IStrategy):
    INTERFACE_VERSION = 3

    # 止盈：分批
    minimal_roi = {"60": 0.01, "30": 0.02, "0": 0.04}
    # 止损：亏损 10% 离场
    stoploss = -0.10
    # 用 5 分钟 K 线
    timeframe = "5m"

    def populate_indicators(self, dataframe, metadata):
        # 1. 计算指标（这里算 SMA10 和 SMA30）
        dataframe["sma10"] = ta.SMA(dataframe, timeperiod=10)
        dataframe["sma30"] = ta.SMA(dataframe, timeperiod=30)
        return dataframe

    def populate_entry_trend(self, dataframe, metadata):
        # 2. 买入信号：金叉（短均线上穿长均线）
        dataframe.loc[
            crossed_above(dataframe["sma10"], dataframe["sma30"]),
            "enter_long",
        ] = 1
        return dataframe

    def populate_exit_trend(self, dataframe, metadata):
        # 3. 卖出信号：死叉（短均线下穿长均线）
        dataframe.loc[
            crossed_below(dataframe["sma10"], dataframe["sma30"]),
            "exit_long",
        ] = 1
        return dataframe
```

**自己写策略的步骤：**

1. 复制 `SimpleStrategy.py`，改个文件名和类名（例如 `MyStrategy.py` / `class MyStrategy`）
2. 改 `populate_indicators`：换指标（比如用 EMA、RSI、MACD）
3. 改 `populate_entry_trend` / `populate_exit_trend`：换成你自己的买卖条件
4. 用 `--strategy MyStrategy` 跑回测对比

常用指标都在 `talib.abstract` 里（`ta.SMA`、`ta.EMA`、`ta.RSI`、`ta.MACD`…），交叉判断用 `crossed_above` / `crossed_below`。

---

## 自动调参（hyperopt）

光靠手改参数效率太低，freqtrade 提供 `hyperopt` 自动搜索最优参数。项目里已经准备好了一个参数化策略 `SmaOptimizedStrategy.py`。

它的关键点：均线周期不再是写死的数字，而是 `IntParameter`（参数空间）：

```python
class SmaOptimizedStrategy(IStrategy):
    # 让 hyperopt 在 5~30 之间搜短均线、30~100 之间搜长均线
    sma_short = IntParameter(5, 30, default=10, space="buy")
    sma_long = IntParameter(30, 100, default=50, space="buy")
```

**完整闭环（调参 → 回测）：**

```powershell
# 1. 自动调参：搜索最优均线组合（这里只演示 30 轮、用最近 3 个月数据）
.\.venv\Scripts\freqtrade.exe hyperopt --config config.json --strategy SmaOptimizedStrategy --spaces buy --hyperopt-loss SharpeHyperOptLoss --epochs 30 --timerange 20260801-

# 2. 调参结果会自动保存到 user_data\strategies\SmaOptimizedStrategy.json

# 3. 直接回测：freqtrade 会自动加载上面的参数文件，用最优参数跑
.\.venv\Scripts\freqtrade.exe backtesting --config config.json --strategy SmaOptimizedStrategy --timerange 20260801-
```

**命令参数说明：**

| 参数 | 含义 |
|---|---|
| `--spaces buy` | 优化"买入"空间的参数 |
| `--epochs 30` | 搜索轮数（越大越充分，也越慢） |
| `--hyperopt-loss SharpeHyperOptLoss` | 优化目标（夏普比率） |
| `--timerange 20260801-` | 用哪段数据来调参 |

> **重要提醒（避免入坑）**：hyperopt 只是"在历史数据里找表现最好的参数"，本质是**曲线拟合**。上面这个双均线策略调出来的最优参数（`sma_short=26, sma_long=98`）在 3 个月里依然是 **-35%** 亏损——说明策略本身不赚钱，调参只是把"最不差"的组合挑出来。真正有效的做法是：调参只看**样本内**，再用**样本外**的一段数据回测验证，两者都稳定才算数。

---

## 均值回归策略（MeanReversionV1）★ 推荐

对称的统计套利：大周期定方向，小周期抄底/摸顶做均值回归。

**逻辑**
- 大周期 `4h` EMA200 定方向：
  - 价格在 EMA200 上方且 EMA200 向上 → 只做多
  - 价格在 EMA200 下方且 EMA200 向下 → 只做空
- 小周期 `15m`：
  - 做多：价格跌破布林下轨 且 RSI < 超卖阈值
  - 做空：价格突破布林上轨 且 RSI > 超买阈值
- 出场：回到目标带（中轨 / 对侧轨道），或盈利达到目标（默认 +3.1%）
- 止损：-1.25%
- 盈亏比：3.1% / 1.25% ≈ **2.5 : 1**

**验证结果（180 天，2026-06-05 ~ 2026-12-02，5 币对，maker 手续费）**

| 测试 | 交易数 | 胜率 | 收益 | Sharpe | 最大回撤 |
|---|---|---|---|---|---|
| 全样本（默认参数） | 210 | 67.6% | +7.88% | 3.46 | 1.47% |
| 前 90 天 | 81 | 72.8% | +3.31% | — | 0.52% |
| 后 90 天 | 103 | 68.0% | +4.88% | — | 0.98% |
| 干净 walk-forward 样本外 | 154 | 64.9% | +3.86% | 3.13 | 2.17% |

- 同期 5 币对整体跌幅约 -15.8%，策略全程大幅跑赢市场。
- 前半段、后半段收益接近（+3.31% / +4.88%），且回撤都低于 1%，说明不是拟合某一段行情。
- 诚实预期：样本外每季度约 **+2.5% ~ +4%**（旧版为 +1.14%，本次调整提升约 2~3 倍）。

**参数是怎么定的（重要）**

用「双窗口稳健性网格搜索」：把 180 天分成前/后两个 90 天，对每个参数组合分别回测，按 **两个半段中较差的那个收益** 排序取最优（maximin）。这样选出来的参数不会在某一段暴利、另一段崩掉。

对比过的候选（同 180 天）：

| 参数组 | 前 90 天 | 后 90 天 | 评价 |
|---|---|---|---|
| 中轨出场 + 2.0 布林 + 1.25% 止损（**采用**） | +3.31% | +4.88% | 稳定，回撤最低 |
| 中轨出场 + 1.5 布林 + 1.75% 止损 | +3.71% | +3.86% | 稳定，但单笔期望相同、频次更高 |
| 对侧轨道 + 1.5 布林 + 1.25% 止损 | +3.31% | +7.74% | 后半段暴利，但回撤 3.53%（Calmar 仅 35） |
| 对侧轨道 + 1.0% 止损 + 宽松 RSI | +2.39% | +13.79% | 极度不稳定，弃用 |

关键结论：**中轨 vs 对侧轨道的单笔期望完全相同（都是约 0.0376%/笔）**，差别只在交易频次；而「对侧轨道」的利润高度依赖后半段这段下跌行情，不适合当默认值。

**运行**

```powershell
# 回测（15m 数据 + 4h 数据已下载）
.\.venv\Scripts\freqtrade.exe backtesting --config config-meanrev.json --strategy MeanReversionV1 --timerange 20260605-20261202 --timeframe 15m

# 调参（必须加 --analyze-per-epoch，否则布林/RSI 指标参数不会真正参与优化）
# 必须加 --min-trades，否则 Sharpe 会选中只有 2 笔交易的退化参数
.\.venv\Scripts\freqtrade.exe hyperopt --config config-meanrev.json --strategy MeanReversionV1 --timerange 20260605-20261202 --timeframe 15m --epochs 150 --spaces buy sell stoploss --hyperopt-loss SharpeHyperOptLoss --analyze-per-epoch --min-trades 80
```

> 两个坑：
> 1. `--analyze-per-epoch` 默认是 **关闭** 的，不开的话指标参数（布林周期/标准差、RSI 周期）不会真正参与优化，超参结果与回测对不上。
> 2. `--min-trades` 默认 1，Sharpe 会偏爱只有 2~3 笔交易的参数组，必须显式抬高。
> 3. `--spaces stoploss` 的止损范围定义在策略内部的嵌套 `HyperOpt` 类（`stoploss_space`），写在策略顶层的方法在这个版本不会被识别。

## 配置说明

主配置在 `config.json`，常用项：

| 配置项 | 含义 | 当前值 |
|---|---|---|
| `dry_run` | 是否模拟盘 | `true` |
| `dry_run_wallet` | 模拟盘初始资金（USDT） | `1000` |
| `stake_currency` | 计价货币 | `USDT` |
| `stake_amount` | 每笔投入（`unlimited` = 全仓） | `unlimited` |
| `max_open_trades` | 最大同时持仓数 | `1` |
| `timeframe` | K 线周期 | `5m` |
| `exchange.pair_whitelist` | 交易对白名单 | `["BTC/USDT"]` |

**想加别的品种**：改 `pair_whitelist`，例如 `["BTC/USDT", "ETH/USDT"]`。

---

## 网络与合规（重要，请先读）

你的网络环境是**中国大陆**，直连币安 `api.binance.com` 会被墙。本项目分别处理现货与合约：

**1. 现货（`config.json`，BTC/USDT）**
- 行情走币安官方数据镜像 `data-api.binance.vision`（国内可访问，但较慢）
- 只加载现货市场（`fetchMarkets.types: ["spot"]`），绕开被墙的现货接口

**2. 黄金合约（`config-gold.json`，PAXG/USDT:USDT 永续）**
- 合约行情接口 `fapi.binance.com` 没有官方数据镜像，必须走本地代理（Clash / V2Ray）
- `config-gold.json` 已配好本地代理（端口 21081）：

```json
"ccxt_config": {
  "httpsProxy": "http://127.0.0.1:21081"
}
```

> 注意用 `httpsProxy`（不是 `proxies`）：freqtrade 走 ccxt 的**异步**客户端，只认 `httpProxy` / `httpsProxy` 这种单键写法，且一次只能配一个。币安接口全是 HTTPS，所以只配 `httpsProxy`。端口 `21081` 换成你代理软件的实际端口（常见 7890 / 10809 / 10808）。

**这套方案能覆盖：下载数据、回测、模拟盘（dry-run）。**

但它**不能**覆盖：测试网下单、实盘下单——现货实盘必须能访问 `api.binance.com`，合约实盘必须能访问 `fapi.binance.com`。

**合规提醒**：币安已于 2021 年退出中国大陆市场，大陆用户使用存在政策风险，且出入金（法币兑换）困难。本项目仅用于学习，投入的资金必须是亏得起的钱。

---

## 学习路线建议

1. **跑通**：执行上面的「快速开始」三步，确认能下载、回测、跑模拟盘
2. **改参数**：复制策略，改均线周期（如 SMA 20/60），回测对比，理解参数影响
3. **自动调参**：用 `SmaOptimizedStrategy` + `hyperopt`，体会「调参 → 回测」闭环
4. **拉长数据**：下载 1 年数据（`--days 365 --prepend`），观察策略在不同行情下的表现
5. **加品种**：在 `pair_whitelist` 加 `ETH/USDT`，体会多品种
6. **接测试网**：配好代理后接币安测试网，验证真实下单链路
7. **小资金实盘**：最后才考虑真钱，仓位从极小开始

> BTC 现货的阶段 1–4 不需要代理；黄金合约（`config-gold.json`）需要本地代理才能下载数据、回测和跑模拟盘。

---

## 常见问题（FAQ）

**Q：报 `No strategy set`？**
A：`trade` / `backtesting` 命令要加 `--strategy SimpleStrategy`。

**Q：报 `RequestTimeout` / 下载很慢？**
A：数据镜像在国内访问较慢，是正常的。多等一会，或重试一次。

**Q：提示找不到 `freqtrade` 命令？**
A：不要直接用 `freqtrade`，要用完整路径 `.\.venv\Scripts\freqtrade.exe`。

**Q：报 `No module named 'filelock'`？**
A：hyperopt 依赖没装。执行 `.\.venv\Scripts\python.exe -m pip install "freqtrade[hyperopt]"`。

**Q：下载数据时提示 `earlier than local data start date ... Use --prepend`？**
A：本地已有较新数据，要往前补历史就加 `--prepend`，要全部重下就加 `--erase`。

**Q：想清空回测结果 / 重新下载数据？**
A：删掉 `user_data\backtest_results\` 和 `user_data\data\binance\` 下的文件即可。

**Q：`--timerange` 的日期格式？**
A：`YYYYMMDD`，例如 `20260101-20260201`（闭区间），或 `20260101-`（到今天）。
