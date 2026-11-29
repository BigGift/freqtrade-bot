from pandas import DataFrame
import talib.abstract as ta
from technical.qtpylib import crossed_above, crossed_below
from freqtrade.strategy import IStrategy, IntParameter, DecimalParameter


class GoldStrategy(IStrategy):
    """
    黄金永续（PAXG/USDT:USDT）3 分钟「区间 + 趋势 + 成交量」双向策略。

    对应你的 4 条交易规则：

    1. 3 分钟 K 线，持仓约半小时
       -> timeframe = "3m"，minimal_roi 用时间分层表达「拿 30 分钟走人」的预期。

    2. 区间交易：曲线平稳（ADX 低）时顺势下单（做多或做空）
       -> 做多 = 区间 + 方向向上（ema_fast > ema_slow）+ 价格在快线上方 + 放量确认；
          做空 = 区间 + 方向向下（ema_fast < ema_slow）+ 价格在快线下方 + 放量确认。

    3. 成交量持续放大就跟随趋势，直到出现「天量」获利了结
       -> 只有 volume_ratio 超过 spike_vol_ratio（天量）才触发止盈离场（多空通用）。

    4. 顺势下单后趋势反转，在止损点结算
       -> 多头死叉（ema_fast 下穿 ema_slow）/ 空头金叉（上穿）触发离场；stoploss 兜底。

    额外规则：
    - 可做空：can_short = True，需配合合约配置（config-gold.json 中 trading_mode=futures）。
    - 不做周末：周六/周日（UTC）不开仓；周五 23:00（UTC）起强制平仓，避开周末高资金费。
    - 入场门槛已调高（volume_ratio >= 2.5 且价格站在趋势一侧），减少手续费损耗。

    所有阈值都是可调参数，可用 hyperopt 搜索（--spaces buy sell）。
    """

    INTERFACE_VERSION = 3

    # 合约模式：允许做空
    can_short = True

    # --- 区间判断：ADX 低于该值视为「曲线平稳 / 区间震荡」---
    adx_max = IntParameter(15, 35, default=22, space="buy")
    adx_period = IntParameter(10, 20, default=14, space="buy")
    # --- 趋势方向与反转：快/慢 EMA（顺势、反转都靠它）---
    ema_fast = IntParameter(5, 15, default=9, space="buy")
    ema_slow = IntParameter(20, 60, default=30, space="buy")
    # --- 成交量均线周期（volume_ratio 的分母）---
    vol_ma_period = IntParameter(10, 30, default=20, space="buy")
    # --- 入场放量门槛：成交量 >= 均量的 N 倍才顺势下单（已调高，减少手续费损耗）---
    entry_vol_ratio = DecimalParameter(1.5, 3.0, default=2.5, decimals=1, space="buy")

    # --- 离场：出现「天量」（成交量 >= 均量的 N 倍）获利了结 ---
    spike_vol_ratio = DecimalParameter(2.0, 5.0, default=3.0, decimals=1, space="sell")

    # 黄金波动小：时间分层止盈 + 1% 兜底止损（多空通用）
    minimal_roi = {
        "0": 0.008,    # 0.8%（黄金日内很少碰到，防极端行情）
        "30": 0.003,   # 30 分钟后 0.3% 就落袋（对应「持仓约半小时」）
        "60": 0.0015,  # 60 分钟后 0.15% 就落袋
    }
    stoploss = -0.01
    timeframe = "3m"

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 趋势强度：ADX 低 = 区间震荡（曲线平稳）
        dataframe["adx"] = ta.ADX(dataframe, timeperiod=self.adx_period.value)
        # 趋势方向：快/慢 EMA
        dataframe["ema_fast"] = ta.EMA(dataframe["close"], timeperiod=self.ema_fast.value)
        dataframe["ema_slow"] = ta.EMA(dataframe["close"], timeperiod=self.ema_slow.value)
        # 相对成交量：当前量 / 均量
        # 注意：ta.SMA 传入 DataFrame 时默认算 close，必须显式传 volume 列
        dataframe["volume_ma"] = ta.SMA(dataframe["volume"], timeperiod=self.vol_ma_period.value)
        dataframe["volume_ratio"] = dataframe["volume"] / dataframe["volume_ma"]

        # 周末过滤（币安资金费率按 UTC 结算）：
        # - 周六(5)/周日(6) 不开仓
        # - 周五 23:00（UTC）起强制平仓，避开周末高资金费
        dataframe["is_weekend"] = dataframe["date"].dt.day_of_week >= 5
        dataframe["friday_close"] = (dataframe["date"].dt.day_of_week == 4) & (
            dataframe["date"].dt.hour >= 23
        )
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        no_trade = dataframe["is_weekend"] | dataframe["friday_close"]  # 周末/周五尾盘不开新仓
        in_range = dataframe["adx"] < self.adx_max.value                 # 曲线平稳（区间）
        volume_up = dataframe["volume_ratio"] >= self.entry_vol_ratio.value  # 放量确认
        uptrend = dataframe["ema_fast"] > dataframe["ema_slow"]
        downtrend = dataframe["ema_fast"] < dataframe["ema_slow"]
        price_above = dataframe["close"] > dataframe["ema_fast"]  # 价格站在趋势一侧（做多）
        price_below = dataframe["close"] < dataframe["ema_fast"]  # 价格站在趋势一侧（做空）

        dataframe.loc[~no_trade & in_range & uptrend & price_above & volume_up, "enter_long"] = 1
        dataframe.loc[~no_trade & in_range & downtrend & price_below & volume_up, "enter_short"] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 规则 3：出现天量 -> 获利了结（多空通用）
        volume_spike = dataframe["volume_ratio"] >= self.spike_vol_ratio.value
        # 规则 4：趋势反转 -> 止损离场
        long_reversed = crossed_below(dataframe["ema_fast"], dataframe["ema_slow"])
        short_reversed = crossed_above(dataframe["ema_fast"], dataframe["ema_slow"])
        # 周五 23:00（UTC）强制平仓，避开周末高资金费
        weekend_close = dataframe["friday_close"]

        dataframe.loc[volume_spike | long_reversed | weekend_close, "exit_long"] = 1
        dataframe.loc[volume_spike | short_reversed | weekend_close, "exit_short"] = 1
        return dataframe
