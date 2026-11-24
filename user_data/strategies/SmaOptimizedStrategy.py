from pandas import DataFrame
import talib.abstract as ta
from technical.qtpylib import crossed_above, crossed_below
from freqtrade.strategy import IStrategy, IntParameter


class SmaOptimizedStrategy(IStrategy):
    """
    参数化双均线策略：短/长均线周期不再写死，而是交给 hyperopt 自动搜索最优组合。

    用法：
    1. 用默认参数回测：
       freqtrade backtesting --config config.json --strategy SmaOptimizedStrategy
    2. 自动调参（搜索最优均线周期）：
       freqtrade hyperopt --config config.json --strategy SmaOptimizedStrategy --spaces buy --epochs 100
    """

    INTERFACE_VERSION = 3

    # 参数空间：hyperopt 会在这些范围内搜索
    # IntParameter(最小值, 最大值, default=默认值, space="buy")
    sma_short = IntParameter(5, 30, default=10, space="buy")
    sma_long = IntParameter(30, 100, default=50, space="buy")

    minimal_roi = {"0": 0.10}
    stoploss = -0.10
    timeframe = "5m"

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 把参数范围内所有可能的均线都提前算好
        # hyperopt 每轮只会用到其中两个，提前算全是为了效率
        for period in self.sma_short.range:
            dataframe[f"sma_{period}"] = ta.SMA(dataframe, timeperiod=period)
        for period in self.sma_long.range:
            dataframe[f"sma_{period}"] = ta.SMA(dataframe, timeperiod=period)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 金叉买入：使用当前这轮的参数值 self.sma_short.value / self.sma_long.value
        dataframe.loc[
            crossed_above(
                dataframe[f"sma_{self.sma_short.value}"],
                dataframe[f"sma_{self.sma_long.value}"],
            ),
            "enter_long",
        ] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 死叉卖出：复用同一组参数
        dataframe.loc[
            crossed_below(
                dataframe[f"sma_{self.sma_short.value}"],
                dataframe[f"sma_{self.sma_long.value}"],
            ),
            "exit_long",
        ] = 1
        return dataframe
