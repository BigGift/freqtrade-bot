from datetime import datetime, timedelta, timezone

import numpy as np
from pandas import DataFrame
import talib.abstract as ta

from freqtrade.strategy import IStrategy, informative, stoploss_from_absolute


class GoldBTCStrategyV1(IStrategy):
    """
    黄金永续（PAXG/USDT:USDT）+ BTC 过滤 多模块短线系统 V1（1 分钟版，10 倍杠杆）。

    周期分工：
    - 黄金 1m：执行（RVOL、入场、出场）
    - 黄金 3m：结构（行情分类、关键高低点、止损）
    - BTC 1m / 3m：方向过滤

    行情分类（3m）：趋势 > 震荡 > 不确定（模块 C 已关闭）。

    三个交易模块：
    - A 震荡反转：区间边沿 + 反向 K 线 + 放量（已简化，2B 精确形态留 V2）
    - B 趋势跟随：回调 + N 型近似入场，反向 2B 出场 + 结构移动止损
    - C 波动突破：已关闭（黄金 3m 假突破过多，单模块验证为负期望）

    风险：单笔风险 0.25%（custom_stake_amount，已计入杠杆）、趋势模块移动止损、
    周线过滤 + 宏观事件窗口避险。

    注意：本策略默认 10 倍杠杆，亏损与手续费随杠杆同比放大。
    """

    INTERFACE_VERSION = 3
    can_short = True
    use_custom_stoploss = True
    timeframe = "1m"

    # ===== 风险 =====
    risk_per_trade = 0.0025          # 单笔风险 0.25%
    stoploss = -0.05                 # 硬性兜底止损（-5%）
    minimal_roi = {"0": 0.04}        # 宽 ROI，实际离场主要由 custom_exit 驱动

    # ===== 行情分类（3m）=====
    ema_fast_p = 20
    ema_slow_p = 50
    adx_p = 14
    atr_p = 14
    adx_trend_min = 22.0
    adx_range_max = 22.0             # 震荡 = ADX 低于趋势阈值
    slope_trend_min = 0.05
    bb_p = 20
    vol_lookback = 240
    atr_pct_max = 0.25
    bb_pct_max = 0.20

    # ===== BTC 过滤 =====
    btc_adx_min = 20.0

    # ===== 模块开关 =====
    enable_range = True
    enable_trend = True
    enable_breakout = False

    # ===== 模块 A 震荡反转 =====
    range_near_atr = 0.3             # 距区间边沿 0.3 ATR 内
    rvol_median_lookback = 30
    rvol_min = 1.5
    range_min_width_atr = 2.5        # 区间宽度至少 N 倍 ATR
    range_tp_rr = 1.5                # 止盈盈亏比
    pierce_buffer_atr = 0.03         # （V2 精确 2B 用）

    # ===== 模块 C 波动突破（已关闭，参数保留）=====
    breakout_lookback = 10
    breakout_rvol_min = 1.5
    breakout_magnitude_atr = 0.05
    breakout_hold_bars = 2
    breakout_range_mult = 1.2
    breakout_tp_rr = 1.8

    # ===== 止损缓冲 =====
    sl_atr_buffer = 0.15

    # ===== 宏观事件日历（UTC）=====
    MACRO_EVENTS: list[tuple[datetime, str]] = [
        (datetime(2026, 12, 9, 19, 0, tzinfo=timezone.utc), "FOMC 利率决议"),
    ]
    event_pause_minutes = 30

    # ---------------------------------------------------------------- 杠杆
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
        return 10.0

    # ---------------------------------------------------------------- 指标（1m 主周期）
    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["atr"] = ta.ATR(dataframe, timeperiod=self.atr_p)

        quote_vol = dataframe["volume"] * dataframe["close"]
        median_vol = quote_vol.rolling(self.rvol_median_lookback).median().shift(1)
        dataframe["rvol"] = quote_vol / median_vol

        dataframe["is_weekend"] = dataframe["date"].dt.day_of_week >= 5
        dataframe["friday_close"] = (dataframe["date"].dt.day_of_week == 4) & (
            dataframe["date"].dt.hour >= 23
        )

        dataframe["in_event_window"] = False
        for ts, _label in self.MACRO_EVENTS:
            start = ts - timedelta(minutes=self.event_pause_minutes)
            end = ts + timedelta(minutes=self.event_pause_minutes)
            dataframe.loc[
                (dataframe["date"] >= start) & (dataframe["date"] <= end), "in_event_window"
            ] = True
        return dataframe

    @informative("3m")
    def populate_indicators_3m(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """黄金 3m：行情分类 + 关键结构。列名自动加 _3m 后缀。"""
        dataframe["ema20"] = ta.EMA(dataframe, timeperiod=self.ema_fast_p)
        dataframe["ema50"] = ta.EMA(dataframe, timeperiod=self.ema_slow_p)
        dataframe["adx"] = ta.ADX(dataframe, timeperiod=self.adx_p)
        dataframe["atr"] = ta.ATR(dataframe, timeperiod=self.atr_p)
        dataframe["slope"] = (
            dataframe["ema20"] - dataframe["ema20"].shift(5)
        ) / dataframe["atr"]

        bb = ta.BBANDS(dataframe, timeperiod=self.bb_p, nbdevup=2, nbdevdn=2, matype=0)
        dataframe["bb_width"] = (bb["upperband"] - bb["lowerband"]) / bb["middleband"]
        dataframe["atr_pct"] = dataframe["atr"].rolling(self.vol_lookback).rank(pct=True)
        dataframe["bb_pct"] = dataframe["bb_width"].rolling(self.vol_lookback).rank(pct=True)

        ph = (
            (dataframe["high"] > dataframe["high"].shift(1))
            & (dataframe["high"] > dataframe["high"].shift(2))
            & (dataframe["high"] > dataframe["high"].shift(-1))
            & (dataframe["high"] > dataframe["high"].shift(-2))
        )
        pl = (
            (dataframe["low"] < dataframe["low"].shift(1))
            & (dataframe["low"] < dataframe["low"].shift(2))
            & (dataframe["low"] < dataframe["low"].shift(-1))
            & (dataframe["low"] < dataframe["low"].shift(-2))
        )
        dataframe["swing_high"] = dataframe["high"].where(ph).shift(2).ffill()
        dataframe["swing_low"] = dataframe["low"].where(pl).shift(2).ffill()

        dataframe["range_high"] = dataframe["high"].rolling(20).max()
        dataframe["range_low"] = dataframe["low"].rolling(20).min()
        dataframe["range_mid"] = (dataframe["range_high"] + dataframe["range_low"]) / 2

        dataframe["brk_high"] = dataframe["high"].rolling(self.breakout_lookback).max().shift(1)
        dataframe["brk_low"] = dataframe["low"].rolling(self.breakout_lookback).min().shift(1)

        trend_up = (
            (dataframe["ema20"] > dataframe["ema50"])
            & (dataframe["slope"] > self.slope_trend_min)
            & (dataframe["adx"] >= self.adx_trend_min)
        )
        trend_up = trend_up & trend_up.shift(1)
        trend_down = (
            (dataframe["ema20"] < dataframe["ema50"])
            & (dataframe["slope"] < -self.slope_trend_min)
            & (dataframe["adx"] >= self.adx_trend_min)
        )
        trend_down = trend_down & trend_down.shift(1)
        is_range = dataframe["adx"] < self.adx_range_max
        dataframe["regime"] = np.select(
            [trend_up, trend_down, is_range], [1, 2, 3], default=0
        )
        return dataframe

    @informative("1m", asset="BTC/USDT:USDT")
    def populate_indicators_btc_1m(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["ema9"] = ta.EMA(dataframe, timeperiod=9)
        dataframe["ema21"] = ta.EMA(dataframe, timeperiod=21)
        return dataframe

    @informative("3m", asset="BTC/USDT:USDT")
    def populate_indicators_btc_3m(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["ema20"] = ta.EMA(dataframe, timeperiod=20)
        dataframe["ema50"] = ta.EMA(dataframe, timeperiod=50)
        dataframe["adx"] = ta.ADX(dataframe, timeperiod=14)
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

        no_trade = (
            dataframe["is_weekend"] | dataframe["friday_close"] | dataframe["in_event_window"]
        )
        atr = dataframe["atr"]            # 1m ATR
        atr3 = dataframe["atr_3m"]        # 3m ATR
        regime = dataframe["regime_3m"]

        btc_bull = (
            (dataframe["btc_usdt_ema20_3m"] > dataframe["btc_usdt_ema50_3m"])
            & (dataframe["btc_usdt_slope_3m"] > 0)
            & (dataframe["btc_usdt_adx_3m"] > self.btc_adx_min)
            & (dataframe["btc_usdt_ema9_1m"] > dataframe["btc_usdt_ema21_1m"])
        )
        btc_bear = (
            (dataframe["btc_usdt_ema20_3m"] < dataframe["btc_usdt_ema50_3m"])
            & (dataframe["btc_usdt_slope_3m"] < 0)
            & (dataframe["btc_usdt_adx_3m"] > self.btc_adx_min)
            & (dataframe["btc_usdt_ema9_1m"] < dataframe["btc_usdt_ema21_1m"])
        )

        # ---------- 模块 A：震荡反转（区间边沿 + 反向 K 线 + 放量）----------
        in_range = regime == 3
        near_low = dataframe["close"] <= dataframe["range_low_3m"] + self.range_near_atr * atr3
        near_high = dataframe["range_high_3m"] - dataframe["close"] <= self.range_near_atr * atr3
        wide = (dataframe["range_high_3m"] - dataframe["range_low_3m"]) > self.range_min_width_atr * atr3
        rvol_ok = dataframe["rvol"] >= self.rvol_min
        bull = dataframe["close"] > dataframe["open"]
        bear = dataframe["close"] < dataframe["open"]
        break_up = dataframe["close"] > dataframe["high"].shift(1)
        break_down = dataframe["close"] < dataframe["low"].shift(1)

        cond = in_range & near_low & wide & bull & rvol_ok & ~btc_bear & ~no_trade & self.enable_range
        dataframe.loc[cond, "enter_long"] = 1
        dataframe.loc[cond, "enter_tag"] = "range_long"

        cond = in_range & near_high & wide & bear & rvol_ok & ~btc_bull & ~no_trade & self.enable_range
        cond &= dataframe["enter_long"] == 0
        dataframe.loc[cond, "enter_short"] = 1
        dataframe.loc[cond, "enter_tag"] = "range_short"

        # ---------- 模块 B：趋势跟随 ----------
        in_trend_up = regime == 1
        in_trend_down = regime == 2
        pullback_long = (dataframe["close"] <= dataframe["ema20_3m"] + 0.3 * atr3) & (
            dataframe["close"] >= dataframe["ema20_3m"] - 1.5 * atr3
        )
        pullback_short = (dataframe["close"] >= dataframe["ema20_3m"] - 0.3 * atr3) & (
            dataframe["close"] <= dataframe["ema20_3m"] + 1.5 * atr3
        )
        structure_ok_long = dataframe["low"].rolling(3).min() > dataframe["swing_low_3m"]
        structure_ok_short = dataframe["high"].rolling(3).max() < dataframe["swing_high_3m"]
        n_long = break_up & (dataframe["low"] > dataframe["low"].shift(1))
        n_short = break_down & (dataframe["high"] < dataframe["high"].shift(1))

        cond = in_trend_up & btc_bull & pullback_long & structure_ok_long & n_long & ~no_trade & self.enable_trend
        dataframe.loc[cond, "enter_long"] = 1
        dataframe.loc[cond, "enter_tag"] = "trend_long"

        cond = in_trend_down & btc_bear & pullback_short & structure_ok_short & n_short & ~no_trade & self.enable_trend
        cond &= dataframe["enter_long"] == 0
        dataframe.loc[cond, "enter_short"] = 1
        dataframe.loc[cond, "enter_tag"] = "trend_short"
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        weekend_close = dataframe["friday_close"]
        dataframe.loc[weekend_close, "exit_long"] = 1
        dataframe.loc[weekend_close, "exit_short"] = 1
        return dataframe

    # ---------------------------------------------------------------- 离场（按模块）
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
        tag = trade.enter_tag or ""
        atr1 = self._last(pair, "atr") or 0.0

        if tag.startswith("range"):
            tp_dist = self.range_tp_rr * 1.0 * atr1
            if trade.is_short:
                if current_rate <= trade.open_rate - tp_dist:
                    return "range_tp"
                if current_rate > trade.open_rate + 1.0 * atr1:
                    return "range_sl"
            else:
                if current_rate >= trade.open_rate + tp_dist:
                    return "range_tp"
                if current_rate < trade.open_rate - 1.0 * atr1:
                    return "range_sl"

        elif tag.startswith("trend"):
            dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            if not dataframe.empty:
                if trade.is_short:
                    swing_low = self._last(pair, "swing_low_3m")
                    recent_low = dataframe["low"].iloc[-3:].min()
                    if swing_low is not None and recent_low < swing_low and current_rate > swing_low:
                        return "trend_2b"
                else:
                    swing_high = self._last(pair, "swing_high_3m")
                    recent_high = dataframe["high"].iloc[-3:].max()
                    if swing_high is not None and recent_high > swing_high and current_rate < swing_high:
                        return "trend_2b"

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
        tag = trade.enter_tag or ""
        if not tag.startswith("trend"):
            return self.stoploss

        atr3 = self._last(pair, "atr_3m")
        if atr3 is None or atr3 <= 0:
            return self.stoploss

        if trade.is_short:
            swing_high = self._last(pair, "swing_high_3m")
            if swing_high is None:
                return self.stoploss
            stop_rate = swing_high + self.sl_atr_buffer * atr3
        else:
            swing_low = self._last(pair, "swing_low_3m")
            if swing_low is None:
                return self.stoploss
            stop_rate = swing_low - self.sl_atr_buffer * atr3

        return stoploss_from_absolute(
            stop_rate, current_rate, is_short=trade.is_short, leverage=trade.leverage
        )

    def custom_stake_amount(
        self,
        pair: str,
        current_time: datetime,
        current_rate: float,
        proposed_stake: float,
        min_stake: float | None,
        max_stake: float,
        leverage: float,
        entry_tag: str | None,
        side: str,
        **kwargs,
    ) -> float:
        # 风险仓位（计入杠杆）：margin = (权益 * 单笔风险) / (杠杆 * 止损距离)
        atr1 = self._last(pair, "atr") or 0.0
        atr3 = self._last(pair, "atr_3m") or atr1
        if current_rate <= 0 or leverage <= 0:
            return proposed_stake

        tag = entry_tag or ""
        if tag.startswith("range"):
            stop_ratio = 1.0 * atr1 / current_rate
        else:
            stop_ratio = 1.5 * atr3 / current_rate

        if stop_ratio <= 0:
            return proposed_stake

        risk_amount = max_stake * self.risk_per_trade
        stake = risk_amount / (leverage * stop_ratio)
        stake = max(stake, min_stake or 0.0)
        stake = min(stake, max_stake)
        return stake
