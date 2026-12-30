from typing import List, Optional, Callable

import toga
from toga.style import Pack
from toga.style.pack import COLUMN

from models.stock import Stock


class HkStockListView(toga.Box):

    def __init__(self, stocks: Optional[List[Stock]] = None, on_select: Optional[Callable] = None, on_config_change: Optional[Callable] = None):
        self._on_select_handler = on_select
        self._on_config_change_handler = on_config_change
        self._stocks = stocks or []
        
        super().__init__(style=Pack(flex=1, direction=COLUMN))

        self.table = toga.Table(
            headings=["ID", "代码", "名称", "增长率", "价格", "PE(TTM)", "PB(MRQ)", "资产负债率", "ROE", "分红率", "股息率TTM"],
            accessors=["id", "code", "name", "growth", "price", "pe", "pb", "assets_debt_ratio", "roe", "bonus_rate", "dividend_rate"],
            data=self._build_data(self._stocks),
            on_select=self._on_select,
            style=Pack(flex=1),
        )
        self.add(self.table)

    @staticmethod
    def _fmt(val):
        if val is None:
            return ""
        return f"{val:.2f}"

    def _build_data(self, stocks: List[Stock]) -> list:
        rows = []
        for i, s in enumerate(stocks, 1):
            rows.append((
                str(i),
                s.code,
                s.name or "",
                self._fmt(s.growth),
                self._fmt(s.price),
                self._fmt(s.pe),
                self._fmt(s.pb),
                self._fmt(s.assets_debt_ratio),
                self._fmt(s.roe),
                self._fmt(s.bonus_rate),
                self._fmt(s.dividend_rate),
            ))
        return rows

    def _on_select(self, widget, **kwargs):
        row = widget.selection
        if self._on_select_handler and row is not None:
            row_data = (
                getattr(row, 'id', ''),
                getattr(row, 'code', ''),
                getattr(row, 'name', ''),
                getattr(row, 'growth', ''),
                getattr(row, 'price', ''),
                getattr(row, 'pe', ''),
                getattr(row, 'pb', ''),
                getattr(row, 'assets_debt_ratio', ''),
                getattr(row, 'roe', ''),
                getattr(row, 'bonus_rate', ''),
                getattr(row, 'dividend_rate', ''),
            )
            self._on_select_handler(row_data)

    def update_data(self, stocks: List[Stock]):
        self._stocks = stocks
        new_data = self._build_data(stocks)
        self.table.data = new_data