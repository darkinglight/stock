from dataclasses import dataclass
from typing import Optional

@dataclass
class Financial:
    """单季度财务数据模型"""
    code: str  # 股票代码
    report_period: str  # 报告期，格式：YYYY-MM-DD
    roe: Optional[float] = None  # 净资产收益率
    quarterly_roe: Optional[float] = None  # 单季净资产收益率
    net_asset_per_share: Optional[float] = None  # 每股净资产
    basic_eps: Optional[float] = None  # 每股收益
    quarterly_eps: Optional[float] = None  # 季度每股收益
    operating_cash_flow_per_share: Optional[float] = None  # 每股经营现金流
    assets_debt_ratio: Optional[float] = None  # 资产负债率
    interest_debt_ratio: Optional[float] = None  # 有息负债率（有息负债/总资产，%）
