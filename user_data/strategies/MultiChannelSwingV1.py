from datetime import datetime, timedelta, timezone

import numpy as np
from pandas import DataFrame
import talib.abstract as ta

from freqtrade.strategy import IStrategy, informative, stoploss_from_absolute


class MultiChannelSwingV1(IStrategy):
    """
    多品种波段通道策略 V1（1 分钟版）。

    品种池：XRP / DOGE / BNB / SOL / ASTER（永续），大方向以 BTC/USDT 1h 为基准。

    逻辑（对应你的规则）：
    1. BTC 1h 只挡明显逆势单（宽松过滤）。
    2. 1m 图上识别波段通道：上行震荡 / 下行震荡 / 平行震荡。
    3. 1m 图执行：
       - 上行通道：区间低点做多，高点结算；
       - 下行通道：区间高点做空，低点结算；
       - 平行通道：低点做多、高点做空，来回刷。
    4. 波段盈亏比 >= 3 才入场；入场即挂止损。

    通道定义（1m）：
    - channel_high/low = 最近 30 根 1m 的最高/最低；
    - 斜率 = 收盘线性回归斜率（归一化）；
    - 上行：斜率 > +阈值；下行：斜率 < -阈值；平行：|斜率| <= 平坦阈值；
    - 有效通道：宽度 >= 1.5 ATR。
    """

    INTERFACE_VERSION = 3
    can_short = True
    use_custom_stoploss = True
    timeframe = "1m"

    # 硬性兜底
    stoploss = -0.05
    minimal_roi = {"0": 0.10}   # 宽 ROI，实际离场由 custom_exit 驱动

    # ===== 通道参数（1m）=====
    channel_len = 30
    min_width_atr = 1.5          # 通道宽度至少 N 倍 1m ATR
    slope_up_thr = 0.03          # 上行通道斜率阈值（归一化）
    slope_flat_thr = 0.015       # 平行通道斜率阈值
    near_buffer_atr = 0.2        # 距通道边沿 N 倍 1m ATR 内算「到达低点/高点」

    # ===== 入场/止损 =====
    stop_atr = 0.6               # 止损距离：N 倍 1m ATR（原始方案）
    rr_min = 3.0                 # 最低盈亏比 3

    # ===== BTC 1h 基准 =====
    btc_ema_fast = 20
    btc_ema_slow = 50

    def leverage(
        self,
        pair: str,
        current_time: datetime,
        current_rate: float,
        proposed_leverage: float,
        max_leverage: float,
        entry_tag: str | None,
        side: str,
        **kwargs,
    ) -> float:
        return 1.0

    # ---------------------------------------------------------------- 指标（1m 主周期）
    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["atr"] = ta.ATR(dataframe, timeperiod=14)

        # 通道识别（1m）
        dataframe["channel_high"] = dataframe["high"].rolling(self.channel_len).max()
        dataframe["channel_low"] = dataframe["low"].rolling(self.channel_len).min()
        dataframe["channel_mid"] = (dataframe["channel_high"] + dataframe["channel_low"]) / 2

        # 斜率（收盘线性回归斜率，归一化到 ATR）
        lin_slope = ta.LINEARREG_SLOPE(dataframe, timeperiod=self.channel_len)
        dataframe["slope_norm"] = lin_slope / dataframe["atr"]

        width = dataframe["channel_high"] - dataframe["channel_low"]
        valid = width > self.min_width_atr * dataframe["atr"]
        up = valid & (dataframe["slope_norm"] > self.slope_up_thr)
        down = valid & (dataframe["slope_norm"] < -self.slope_up_thr)
        flat = valid & (dataframe["slope_norm"].abs() <= self.slope_flat_thr)
        # 0=无通道 1=上行 2=下行 3=平行
        dataframe["channel_type"] = np.select([up, down, flat], [1, 2, 3], default=0)
        return dataframe

    @informative("1h", asset="BTC/USDT:USDT")
    def populate_indicators_btc_1h(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["ema20"] = ta.EMA(dataframe, timeperiod=self.btc_ema_fast)
        dataframe["ema50"] = ta.EMA(dataframe, timeperiod=self.btc_ema_slow)
        dataframe["atr"] = ta.ATR(dataframe, timeperiod=14)
        dataframe["slope"] = (
            dataframe["ema20"] - dataframe["ema20"].shift(5)
        ) / dataframe["atr"]
        return dataframe

    # ---------------------------------------------------------------- 入场
    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["enter_long"] = 0
        dataframe["enter_short"] = 0
        dataframe["enter_tag"] = ""

        atr = dataframe["atr"]              # 1m ATR
        ctype = dataframe["channel_type"]
        chan_high = dataframe["channel_high"]
        chan_low = dataframe["channel_low"]

        up = ctype == 1
        down = ctype == 2
        flat = ctype == 3

        near_low = dataframe["close"] <= chan_low + self.near_buffer_atr * atr
        near_high = chan_high - dataframe["close"] <= self.near_buffer_atr * atr
        # 反转确认：低点收阳才做多、高点收阴才做空（避免在创新低/新高时接刀）
        bull = dataframe["close"] > dataframe["open"]
        bear = dataframe["close"] < dataframe["open"]

        stop_dist = self.stop_atr * atr
        rr_long_ok = (chan_high - dataframe["close"]) >= self.rr_min * stop_dist
        rr_short_ok = (dataframe["close"] - chan_low) >= self.rr_min * stop_dist

        # BTC 1h 宽松过滤：只挡明显逆势单
        btc_bull = (
            (dataframe["btc_usdt_ema20_1h"] > dataframe["btc_usdt_ema50_1h"])
            & (dataframe["btc_usdt_slope_1h"] > 0)
        )
        btc_bear = (
            (dataframe["btc_usdt_ema20_1h"] < dataframe["btc_usdt_ema50_1h"])
            & (dataframe["btc_usdt_slope_1h"] < 0)
        )

        # 上行通道：低点做多
        cond = up & near_low & bull & rr_long_ok & ~btc_bear
        dataframe.loc[cond, "enter_long"] = 1
        dataframe.loc[cond, "enter_tag"] = "up_long"

        # 下行通道：高点做空
        cond = down & near_high & bear & rr_short_ok & ~btc_bull
        cond &= dataframe["enter_long"] == 0
        dataframe.loc[cond, "enter_short"] = 1
        dataframe.loc[cond, "enter_tag"] = "down_short"

        # 平行通道：低点做多 / 高点做空
        cond = flat & near_low & bull & rr_long_ok & ~btc_bear
        cond &= dataframe["enter_long"] == 0
        dataframe.loc[cond, "enter_long"] = 1
        dataframe.loc[cond, "enter_tag"] = "flat_long"

        cond = flat & near_high & bear & rr_short_ok & ~btc_bull
        cond &= (dataframe["enter_long"] == 0)
        dataframe.loc[cond, "enter_short"] = 1
        dataframe.loc[cond, "enter_tag"] = "flat_short"
        return dataframe

    # ---------------------------------------------------------------- 离场
    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 离场由 custom_exit（通道对边止盈）和 custom_stoploss（ATR 止损）驱动
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe

    def _last(self, pair: str, col: str):
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if dataframe.empty or col not in dataframe.columns:
            return None
        return dataframe.iloc[-1].get(col)

    def custom_exit(
        self,
        pair: str,
        trade,
        current_time: datetime,
        current_rate: float,
        current_profit: float,
        **kwargs,
    ) -> str | None:
        # 目标：通道对边（高点/低点结算）
        chan_high = self._last(pair, "channel_high")
        chan_low = self._last(pair, "channel_low")
        if trade.is_short:
            if chan_low is not None and current_rate <= chan_low:
                return "tp"
        else:
            if chan_high is not None and current_rate >= chan_high:
                return "tp"
        return None

    def custom_stoploss(
        self,
        pair: str,
        trade,
        current_time: datetime,
        current_rate: float,
        current_profit: float,
        after_fill: bool,
        **kwargs,
    ) -> float:
        # 固定 ATR 止损（相对开仓价），入场即挂
        atr = self._last(pair, "atr")
        if atr is None or atr <= 0 or current_rate <= 0:
            return self.stoploss
        atr_ratio = atr / current_rate
        if trade.is_short:
            stop_rate = trade.open_rate * (1 + self.stop_atr * atr_ratio)
        else:
            stop_rate = trade.open_rate * (1 - self.stop_atr * atr_ratio)
        return stoploss_from_absolute(
            stop_rate, current_rate, is_short=trade.is_short, leverage=trade.leverage
        )
