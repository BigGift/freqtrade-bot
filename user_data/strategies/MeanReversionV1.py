from freqtrade.strategy import (
    IStrategy,
    IntParameter,
    DecimalParameter,
    CategoricalParameter,
    informative,
)
from freqtrade.optimize.space import Categorical
from pandas import DataFrame
import talib.abstract as ta


class MeanReversionV1(IStrategy):
    """
    均值回归 / 统计套利（对称：超跌做多 + 超涨做空）

    逻辑：
    - 大周期（4h）EMA200 定方向：
        * 价格在 EMA200 上方且 EMA200 向上 -> 只做多（超跌反弹）
        * 价格在 EMA200 下方且 EMA200 向下 -> 只做空（超涨回落）
    - 小周期（15m）：
        * 做多：价格跌破布林下轨 且 RSI < 超卖阈值
        * 做空：价格突破布林上轨 且 RSI > 超买阈值
    - 出场：回到目标带（中轨或对侧轨道），或盈利达到目标（2% ~ 6%，默认 3.1%）
    - 止损：-1.25%（盈亏比约 2.5:1）
    """

    INTERFACE_VERSION = 3
    can_short = True

    timeframe = "15m"

    stoploss = -0.0125
    minimal_roi = {}

    # 入场阈值（默认值 = 双窗口稳健性网格搜索，最差半段收益最大化）
    buy_bb_period = IntParameter(10, 40, default=32, space="buy")
    buy_bb_std = DecimalParameter(1.5, 3.0, default=2.0, decimals=1, space="buy")
    buy_rsi_period = IntParameter(7, 21, default=8, space="buy")
    buy_rsi_oversold = DecimalParameter(15, 35, default=19, decimals=0, space="buy")
    buy_rsi_overbought = DecimalParameter(65, 85, default=69, decimals=0, space="buy")

    # 出场：止盈目标 / 回归目标带
    sell_bb_period = IntParameter(10, 40, default=25, space="sell")
    sell_bb_std = DecimalParameter(1.5, 3.0, default=1.8, decimals=1, space="sell")
    sell_target_profit = DecimalParameter(0.02, 0.06, default=0.031, decimals=3, space="sell")
    sell_exit_target = CategoricalParameter(
        ["middle", "opposite"], default="middle", space="sell"
    )

    class HyperOpt:
        @staticmethod
        def stoploss_space():
            return [
                Categorical(
                    [-0.01, -0.0125, -0.015, -0.0175, -0.02, -0.025, -0.03],
                    name="stoploss",
                ),
            ]

    def informative_pairs(self):
        return [(pair, "4h") for pair in self.dp.current_whitelist()]

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 主周期 15m
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=self.buy_rsi_period.value)
        bbp = self.buy_bb_period.value
        bbs = self.buy_bb_std.value
        bb = ta.BBANDS(dataframe, timeperiod=bbp, nbdevup=bbs, nbdevdn=bbs)
        dataframe["bb_lower"] = bb["lowerband"]
        dataframe["bb_upper"] = bb["upperband"]
        return dataframe

    @informative("4h")
    def populate_indicators_4h(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["ema200"] = ta.EMA(dataframe, timeperiod=200)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 大环境：4h EMA200 方向
        ema = dataframe["ema200_4h"]
        price = dataframe["close_4h"]
        env_up = (price > ema) & (ema > ema.shift(3))
        env_down = (price < ema) & (ema < ema.shift(3))

        # 15m 超跌 / 超涨
        oversold = (
            (dataframe["close"] < dataframe["bb_lower"])
            & (dataframe["rsi"] < self.buy_rsi_oversold.value)
        )
        overbought = (
            (dataframe["close"] > dataframe["bb_upper"])
            & (dataframe["rsi"] > self.buy_rsi_overbought.value)
        )

        dataframe.loc[:, "enter_long"] = env_up & oversold
        dataframe.loc[:, "enter_short"] = env_down & overbought
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 出场统一走 custom_exit
        dataframe.loc[:, "exit_long"] = 0
        dataframe.loc[:, "exit_short"] = 0
        return dataframe

    def custom_exit(
        self,
        pair: str,
        trade,
        current_time,
        current_rate: float,
        current_profit: float,
        **kwargs,
    ):
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if dataframe is None or dataframe.empty:
            return None

        last_candle = dataframe.iloc[-1].squeeze()

        # 止盈：盈利达到目标（1.5% ~ 3%）
        if current_profit >= self.sell_target_profit.value:
            return "take_profit"

        # 回到目标带（中轨 / 对侧轨道）：均值回归完成，平仓
        bb_period = self.sell_bb_period.value
        bb_std = self.sell_bb_std.value
        bb = ta.BBANDS(dataframe, timeperiod=bb_period, nbdevup=bb_std, nbdevdn=bb_std)
        target = self.sell_exit_target.value

        if trade.is_short:
            level = (
                bb["lowerband"].iloc[-1]
                if target == "opposite"
                else bb["middleband"].iloc[-1]
            )
            if last_candle["close"] <= level:
                return f"revert_to_{target}"
        else:
            level = (
                bb["upperband"].iloc[-1]
                if target == "opposite"
                else bb["middleband"].iloc[-1]
            )
            if last_candle["close"] >= level:
                return f"revert_to_{target}"

        return None
