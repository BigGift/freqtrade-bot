from pandas import DataFrame
import talib.abstract as ta
from technical.qtpylib import crossed_above, crossed_below
from freqtrade.strategy import IStrategy


class SimpleStrategy(IStrategy):
    """
    最简单的双均线策略（金叉买入 / 死叉卖出），用于学习 freqtrade 的基本结构。

    学习时可以复制这个文件，改类名和均线周期，再跑回测对比。
    """

    INTERFACE_VERSION = 3

    # 盈亏管理：分批止盈
    minimal_roi = {
        "60": 0.01,   # 持仓 60 分钟后，盈利 1% 就卖
        "30": 0.02,   # 持仓 30 分钟后，盈利 2% 就卖
        "0": 0.04     # 刚买入后，盈利 4% 才卖
    }

    # 固定止损：亏损 10% 强制离场
    stoploss = -0.10

    # 使用 5 分钟 K 线
    timeframe = "5m"

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 计算两条简单移动平均线
        dataframe["sma10"] = ta.SMA(dataframe, timeperiod=10)
        dataframe["sma30"] = ta.SMA(dataframe, timeperiod=30)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 金叉：短期均线上穿长期均线 -> 买入
        dataframe.loc[
            (crossed_above(dataframe["sma10"], dataframe["sma30"])),
            "enter_long",
        ] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 死叉：短期均线下穿长期均线 -> 卖出
        dataframe.loc[
            (crossed_below(dataframe["sma10"], dataframe["sma30"])),
            "exit_long",
        ] = 1
        return dataframe
