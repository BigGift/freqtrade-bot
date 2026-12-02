from datetime import datetime, timedelta, timezone

from pandas import DataFrame
import talib.abstract as ta
from freqtrade.strategy import IStrategy, IntParameter, DecimalParameter, informative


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
       -> 参考高周期上一高/低点：做多跌破 5m 前低止损、做空突破 5m 前高止损；stoploss 兜底。

    额外规则：
    - 可做空：can_short = True，需配合合约配置（config-gold.json 中 trading_mode=futures）。
    - 不做周末：周六/周日（UTC）不开仓；周五 23:00（UTC）起强制平仓，避开周末高资金费。
    - 入场门槛已调高（volume_ratio >= 2.5 且价格站在趋势一侧），减少手续费损耗。
    - 高周期过滤：只在 1h EMA 上方做多、下方做空（不逆大周期趋势）。
    - 事件日历避险：宏观事件（NFP/CPI/FOMC）发布前后 30 分钟内不开新仓。

    所有阈值都是可调参数，可用 hyperopt 搜索（--spaces buy sell）。
    """

    INTERFACE_VERSION = 3

    # 合约模式：允许做空
    can_short = True

    # --- 宏观事件日历（全部 UTC）。事件前后 event_pause_minutes 分钟内暂停开新仓，避开消息市插针/假突破。---
    # 维护方法：按官方日历更新，格式 (datetime(年, 月, 日, 时, 分), "标签")。
    # 注意美东时间转 UTC：冬令时 +5 小时、夏令时 +4 小时（8:30 ET 冬=13:30 UTC，14:00 ET 冬=19:00 UTC）。
    MACRO_EVENTS: list[tuple[datetime, str]] = [
        (datetime(2026, 11, 6, 13, 30, tzinfo=timezone.utc), "NFP 非农"),       # 11 月非农（8:30 ET 冬令时）
        (datetime(2026, 12, 9, 19, 0, tzinfo=timezone.utc), "FOMC 利率决议"),   # 12 月议息（14:00 ET 冬令时）
        # (datetime(2026, 11, 12, 13, 30, tzinfo=timezone.utc), "CPI"),  # TODO: 按 BLS 官方日历核实日期后取消注释
    ]
    event_pause_minutes = 30  # 事件前后各暂停多少分钟（不开新仓）

    # --- 区间判断：ADX 低于该值视为「曲线平稳 / 区间震荡」---
    adx_max = IntParameter(15, 35, default=22, space="buy")
    adx_period = IntParameter(10, 20, default=14, space="buy")
    # --- 趋势方向与反转：快/慢 EMA（顺势、反转都靠它）---
    ema_fast = IntParameter(5, 15, default=9, space="buy")
    ema_slow = IntParameter(20, 60, default=30, space="buy")
    # --- 高周期趋势过滤：1h EMA（只顺大周期趋势做单）---
    ema_1h_period = IntParameter(30, 100, default=50, space="buy")
    # --- 成交量均线周期（volume_ratio 的分母）---
    vol_ma_period = IntParameter(10, 30, default=20, space="buy")
    # --- 入场放量门槛：成交量 >= 均量的 N 倍才顺势下单（已调高，减少手续费损耗）---
    entry_vol_ratio = DecimalParameter(1.5, 3.0, default=2.5, decimals=1, space="buy")

    # --- 离场：出现「天量」（成交量 >= 均量的 N 倍）获利了结 ---
    spike_vol_ratio = DecimalParameter(2.0, 5.0, default=3.0, decimals=1, space="sell")
    # --- 止损：参考 5m 高周期的上一高/低点，反向突破即止损 ---
    stop_lookback = IntParameter(1, 5, default=2, space="sell")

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

        # 事件日历避险：事件前后 event_pause_minutes 分钟内暂停开新仓
        dataframe["in_event_window"] = False
        for ts, _label in self.MACRO_EVENTS:
            start = ts - timedelta(minutes=self.event_pause_minutes)
            end = ts + timedelta(minutes=self.event_pause_minutes)
            dataframe.loc[(dataframe["date"] >= start) & (dataframe["date"] <= end), "in_event_window"] = True
        return dataframe

    @informative("1h")
    def populate_indicators_1h(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 高周期趋势：1h EMA。列名合并后自动变为 ema_1h。
        # 价格在其上方 = 多头环境，下方 = 空头环境。
        dataframe["ema"] = ta.EMA(dataframe["close"], timeperiod=self.ema_1h_period.value)
        return dataframe

    @informative("5m")
    def populate_indicators_5m(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 止损参考：5m 上一高/低点（前 stop_lookback 根 5m K 线的最高/最低，不含当前根）。
        # 合并后列名自动变为 prev_high_5m / prev_low_5m。
        dataframe["prev_high"] = (
            dataframe["high"].rolling(self.stop_lookback.value).max().shift(1)
        )
        dataframe["prev_low"] = (
            dataframe["low"].rolling(self.stop_lookback.value).min().shift(1)
        )
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        no_trade = (
            dataframe["is_weekend"]
            | dataframe["friday_close"]
            | dataframe["in_event_window"]  # 周末/周五尾盘/宏观事件窗口不开新仓
        )
        in_range = dataframe["adx"] < self.adx_max.value                 # 曲线平稳（区间）
        volume_up = dataframe["volume_ratio"] >= self.entry_vol_ratio.value  # 放量确认
        uptrend = dataframe["ema_fast"] > dataframe["ema_slow"]
        downtrend = dataframe["ema_fast"] < dataframe["ema_slow"]
        price_above = dataframe["close"] > dataframe["ema_fast"]  # 价格站在趋势一侧（做多）
        price_below = dataframe["close"] < dataframe["ema_fast"]  # 价格站在趋势一侧（做空）
        trend_1h_up = dataframe["close"] > dataframe["ema_1h"]    # 1h 多头环境才做多
        trend_1h_down = dataframe["close"] < dataframe["ema_1h"]  # 1h 空头环境才做空

        dataframe.loc[
            ~no_trade & in_range & uptrend & price_above & volume_up & trend_1h_up, "enter_long"
        ] = 1
        dataframe.loc[
            ~no_trade & in_range & downtrend & price_below & volume_up & trend_1h_down, "enter_short"
        ] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 规则 3：出现天量 -> 获利了结（多空通用）
        volume_spike = dataframe["volume_ratio"] >= self.spike_vol_ratio.value
        # 规则 4：反向突破上一高/低点 -> 止损
        long_stop = dataframe["close"] < dataframe["prev_low_5m"]   # 做多跌破 5m 前低
        short_stop = dataframe["close"] > dataframe["prev_high_5m"]  # 做空突破 5m 前高
        # 周五 23:00（UTC）强制平仓，避开周末高资金费
        weekend_close = dataframe["friday_close"]

        dataframe.loc[volume_spike | long_stop | weekend_close, "exit_long"] = 1
        dataframe.loc[volume_spike | short_stop | weekend_close, "exit_short"] = 1
        return dataframe
