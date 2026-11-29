from pandas import DataFrame
import talib.abstract as ta
from technical.qtpylib import crossed_above, crossed_below
from freqtrade.strategy import IStrategy, IntParameter


class GoldStrategy(IStrategy):
    """
    黄金现货（PAXG/USDT）双均线策略。

    黄金（PAXG）与 BTC 的特性不同：
    - 波动率低：PAXG 日内通常 <1%，所以止盈/止损都设得比 BTC 策略小
    - 趋势更平缓、周期更长：所以均线参数范围拉得更宽
    建议后续把 timeframe 换成 1h，信号会更稳定（黄金 5m 波动很小）。
    """

    INTERFACE_VERSION = 3

    # 黄金趋势较慢：短均线 10~50、长均线 60~200，交给 hyperopt 搜索
    sma_short = IntParameter(10, 50, default=20, space="buy")
    sma_long = IntParameter(60, 200, default=100, space="buy")

    # 黄金波动小：止盈 5%、止损 5%
    minimal_roi = {"0": 0.05}
    stoploss = -0.05
    timeframe = "5m"

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        for period in self.sma_short.range:
            dataframe[f"sma_{period}"] = ta.SMA(dataframe, timeperiod=period)
        for period in self.sma_long.range:
            dataframe[f"sma_{period}"] = ta.SMA(dataframe, timeperiod=period)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            crossed_above(
                dataframe[f"sma_{self.sma_short.value}"],
                dataframe[f"sma_{self.sma_long.value}"],
            ),
            "enter_long",
        ] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            crossed_below(
                dataframe[f"sma_{self.sma_short.value}"],
                dataframe[f"sma_{self.sma_long.value}"],
            ),
            "exit_long",
        ] = 1
        return dataframe
