from typing import List, Optional, Callable
import time
from models.stock import Stock
from database.connection import DatabaseConnectionManager
from services.config_service import ConfigService
from services.http_client import get_json

SINA_HK_CONNECT_URL = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHKStockData"
SINA_HK_CONNECT_NODE = "hgt_hk"
SINA_HK_CONNECT_PAGE_SIZE = 60
SINA_HK_CONNECT_MAX_PAGES = 100
SINA_HK_CONNECT_REFERER = "https://vip.stock.finance.sina.com.cn/mkt/#hgt_hk"


class HkStockService:
    """港股服务 - 处理港股数据，共用stock表，通过market='h'区分"""

    SQL_SAVE_STOCK = '''
    INSERT INTO stock (code, name, market, price, pe, pb, bonus_rate, net_asset_per_share, basic_eps, assets_debt_ratio, roe, dividend_rate, growth)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(code) DO UPDATE SET
        name=excluded.name,
        price=excluded.price,
        pe=excluded.pe,
        pb=excluded.pb,
        bonus_rate=excluded.bonus_rate,
        net_asset_per_share=excluded.net_asset_per_share,
        basic_eps=excluded.basic_eps,
        assets_debt_ratio=excluded.assets_debt_ratio,
        roe=excluded.roe,
        dividend_rate=excluded.dividend_rate,
        growth=excluded.growth,
        updated_at=CURRENT_TIMESTAMP
    '''

    SQL_GET_ALL_HK_STOCKS = 'SELECT code, name, market, price, pe, pb, bonus_rate, net_asset_per_share, basic_eps, assets_debt_ratio, roe, roe_stability, roe_trend, growth, created_at, updated_at, dividend_rate FROM stock WHERE market = ?'

    SQL_GET_HK_STOCK_BY_CODE = 'SELECT code, name, market, price, pe, pb, bonus_rate, net_asset_per_share, basic_eps, assets_debt_ratio, roe, roe_stability, roe_trend, growth, created_at, updated_at, dividend_rate FROM stock WHERE code = ? AND market = ?'

    def __init__(self):
        self.db_manager = DatabaseConnectionManager()
        self.config_service = ConfigService()
        self.refresh_config_key = "hk_stock_last_refresh"
        self._ensure_columns()

    def _ensure_columns(self):
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock (
            code TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            market TEXT NOT NULL,
            price REAL,
            pe REAL,
            pb REAL,
            bonus_rate REAL,
            net_asset_per_share REAL,
            basic_eps REAL,
            assets_debt_ratio REAL,
            roe REAL,
            roe_stability REAL,
            roe_trend REAL,
            growth REAL,
            dividend_rate REAL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        ''')
        columns = [row[1] for row in cursor.execute("PRAGMA table_info(stock)").fetchall()]
        if 'dividend_rate' not in columns:
            cursor.execute("ALTER TABLE stock ADD COLUMN dividend_rate REAL")
        conn.commit()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        pass

    def _create_stock_from_row(self, row):
        return Stock(
            code=row[0],
            name=row[1],
            market=row[2],
            price=row[3],
            pe=row[4],
            pb=row[5],
            bonus_rate=row[6],
            net_asset_per_share=row[7],
            basic_eps=row[8],
            assets_debt_ratio=row[9],
            roe=row[10],
            roe_stability=row[11],
            roe_trend=row[12],
            growth=row[13],
            created_at=row[14],
            updated_at=row[15],
            dividend_rate=row[16]
        )

    def _should_refresh(self, key: str, interval: int) -> bool:
        last_refresh_time = self.config_service.get_last_refresh_time(key)
        current_time = time.time()

        if not last_refresh_time or (current_time - last_refresh_time) >= interval:
            return True
        return False

    def _save_stock(self, stock: Stock) -> bool:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()

            existing_stock = self.get_stock_by_code(stock.code)

            if existing_stock:
                name = stock.name if stock.name is not None else existing_stock.name
                price = stock.price if stock.price is not None else existing_stock.price
                bonus_rate = stock.bonus_rate if stock.bonus_rate is not None else existing_stock.bonus_rate
                dividend_rate = stock.dividend_rate if stock.dividend_rate is not None else existing_stock.dividend_rate
                net_asset_per_share = stock.net_asset_per_share if stock.net_asset_per_share is not None else existing_stock.net_asset_per_share
                basic_eps = stock.basic_eps if stock.basic_eps is not None else existing_stock.basic_eps
                assets_debt_ratio = stock.assets_debt_ratio if stock.assets_debt_ratio is not None else existing_stock.assets_debt_ratio
                roe = stock.roe if stock.roe is not None else existing_stock.roe
                growth = stock.growth if stock.growth is not None else existing_stock.growth
            else:
                name = stock.name
                price = stock.price
                bonus_rate = stock.bonus_rate
                dividend_rate = stock.dividend_rate
                net_asset_per_share = stock.net_asset_per_share
                basic_eps = stock.basic_eps
                assets_debt_ratio = stock.assets_debt_ratio
                roe = stock.roe
                growth = stock.growth

            pb = None
            if price is not None and net_asset_per_share is not None and net_asset_per_share != 0:
                pb = price / net_asset_per_share

            pe = None
            if price is not None and basic_eps is not None and basic_eps != 0:
                pe = price / basic_eps

            if (roe is not None and roe > 0 and
                bonus_rate is not None and
                pb is not None and pb > 0 and
                assets_debt_ratio is not None):
                retention_growth = roe * (1 - bonus_rate / 100)
                dividend_growth = roe * (bonus_rate / 100) / pb
                debt_factor = 1 / (1 + assets_debt_ratio / 100)
                growth = (retention_growth + dividend_growth) * debt_factor

            cursor.execute(self.SQL_SAVE_STOCK, (
                stock.code, name, stock.market, price, pe, pb, bonus_rate, net_asset_per_share, basic_eps,
                assets_debt_ratio, roe, dividend_rate, growth
            ))

            conn.commit()
            return True
        except Exception as e:
            print(f"Failed to save hk stock: {e}")
            return False



    def get_stock_by_code(self, code: str) -> Optional[Stock]:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()

            cursor.execute(self.SQL_GET_HK_STOCK_BY_CODE, (code, 'h'))
            row = cursor.fetchone()

            if row:
                stock = self._create_stock_from_row(row)
                return stock
            return None
        except Exception as e:
            print(f"Failed to get hk stock by code: {e}")
            return None

    def get_all_stocks(self) -> List[Stock]:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()

            cursor.execute(self.SQL_GET_ALL_HK_STOCKS, ('h',))
            rows = cursor.fetchall()

            stocks = []
            for row in rows:
                stock = self._create_stock_from_row(row)
                stocks.append(stock)

            return stocks
        except Exception as e:
            print(f"Failed to get all hk stocks: {e}")
            return []

    def get_stocks_paginated(self, page: int = 1, page_size: int = 10, sort_by: str = 'roe / pb', sort_order: str = 'desc', min_pe: Optional[float] = None, max_pe: Optional[float] = None, min_pb: Optional[float] = None, max_pb: Optional[float] = None, min_roe: Optional[float] = None, max_roe: Optional[float] = None, max_assets_debt_ratio: Optional[float] = None, min_dividend_rate: Optional[float] = None, max_dividend_rate: Optional[float] = None) -> List[Stock]:
        try:
            if not isinstance(page, int) or page < 1:
                page = 1
            if not isinstance(page_size, int) or page_size < 1 or page_size > 100:
                page_size = 10

            offset = (page - 1) * page_size

            where_conditions = ["market = ?"]
            params = ['h']

            if min_pe is not None:
                where_conditions.append("pe >= ?")
                params.append(min_pe)
            if max_pe is not None:
                where_conditions.append("pe <= ?")
                params.append(max_pe)
            if min_pb is not None:
                where_conditions.append("pb >= ?")
                params.append(min_pb)
            if max_pb is not None:
                where_conditions.append("pb <= ?")
                params.append(max_pb)
            if min_roe is not None:
                where_conditions.append("roe >= ?")
                params.append(min_roe)
            if max_roe is not None:
                where_conditions.append("roe <= ?")
                params.append(max_roe)
            if max_assets_debt_ratio is not None:
                where_conditions.append("assets_debt_ratio <= ?")
                params.append(max_assets_debt_ratio)
            if min_dividend_rate is not None:
                where_conditions.append("dividend_rate >= ?")
                params.append(min_dividend_rate)
            if max_dividend_rate is not None:
                where_conditions.append("dividend_rate <= ?")
                params.append(max_dividend_rate)

            where_clause = " WHERE " + " AND ".join(where_conditions)
            sql = f"SELECT code, name, market, price, pe, pb, bonus_rate, net_asset_per_share, basic_eps, assets_debt_ratio, roe, roe_stability, roe_trend, growth, created_at, updated_at, dividend_rate FROM stock{where_clause} ORDER BY {sort_by} {sort_order} LIMIT ? OFFSET ?"

            params.extend([page_size, offset])

            conn = self.db_manager.get_connection()
            cursor = conn.cursor()

            cursor.execute(sql, params)
            rows = cursor.fetchall()

            stocks = []
            for row in rows:
                stock = self._create_stock_from_row(row)
                stocks.append(stock)

            return stocks
        except Exception as e:
            print(f"Failed to get hk stocks paginated: {e}")
            return []

    def refresh_stocks(self, progress_callback: Optional[Callable[[int, int, str], None]] = None) -> int:
        one_day_in_seconds = 24 * 60 * 60
        if not self._should_refresh(self.refresh_config_key, one_day_in_seconds):
            print("港股数据在1天内已更新，跳过刷新")
            return 0

        if progress_callback:
            progress_callback(0, 1, "获取数据")

        stocks = self.get_data_from_api()
        if not stocks:
            raise RuntimeError("港股通接口未返回任何数据")

        if progress_callback:
            progress_callback(1, 1, "获取数据")

        updated_count = 0
        total = len(stocks)
        for i, stock in enumerate(stocks, 1):
            if self._save_stock(stock):
                updated_count += 1

            if progress_callback:
                progress_callback(i, total, "保存数据")

        self.config_service.set_config(self.refresh_config_key, str(int(time.time())))
        print(f"港股数据刷新完成，共更新 {updated_count} 只股票")
        return updated_count

    def _fetch_hk_connect_page(self, page: int):
        return get_json(
            SINA_HK_CONNECT_URL,
            params={
                "page": str(page),
                "num": str(SINA_HK_CONNECT_PAGE_SIZE),
                "sort": "symbol",
                "asc": "1",
                "node": SINA_HK_CONNECT_NODE,
                "_s_r_a": "init",
            },
            headers={"Referer": SINA_HK_CONNECT_REFERER},
        )

    def get_data_from_api(self) -> List[Stock]:
        stocks_by_code = {}

        for page in range(1, SINA_HK_CONNECT_MAX_PAGES + 1):
            rows = self._fetch_hk_connect_page(page)
            if rows is None:
                break
            if not isinstance(rows, list):
                raise ValueError(f"港股通接口返回格式异常: {type(rows).__name__}")
            if not rows:
                break

            for row in rows:
                code = str(row.get("symbol") or "").strip()
                name = row.get("name")
                if not code:
                    continue

                try:
                    price = float(row.get("lasttrade"))
                except (TypeError, ValueError):
                    continue
                if price <= 0:
                    continue

                stocks_by_code[code] = Stock(
                    code=code,
                    name=name,
                    market="h",
                    price=price,
                )

            if len(rows) < SINA_HK_CONNECT_PAGE_SIZE:
                break

        stocks = list(stocks_by_code.values())
        print(f"从新浪港股通接口获取了 {len(stocks)} 只港股数据")
        return stocks


if __name__ == "__main__":
    service = HkStockService()
    data = service.refresh_stocks()
    print(f"更新了 {data} 只港股")
    stocks = service.get_all_stocks()
    print(f"共有 {len(stocks)} 只港股")
    if stocks:
        print(f"第一只港股: {stocks[0].code} - {stocks[0].name}")
