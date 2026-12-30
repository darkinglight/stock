from typing import List, Optional, Callable
import time
from models.stock import Stock
from database.connection import DatabaseConnectionManager
from services.config_service import ConfigService
import akshare as ak


class AStockService:
    """A股服务 - 处理A股数据"""
    
    # SQL语句常量
    SQL_CREATE_STOCK_TABLE = '''
    CREATE TABLE IF NOT EXISTS stock (
        code TEXT PRIMARY KEY,           -- 股票代码
        name TEXT NOT NULL,              -- 股票名称
        market TEXT NOT NULL,            -- 市场类型 ('sh' for 沪市, 'sz' for 深市, 'bj' for 京市, 'h' for H股)
        price REAL,                      -- 当前价格
        pe REAL,                         -- 市盈率
        pb REAL,                         -- 市净率
        bonus_rate REAL,                 -- 分红率
        net_asset_per_share REAL,        -- 每股净资产
        basic_eps REAL,                  -- 每股收益
        assets_debt_ratio REAL,          -- 资产负债率
        roe REAL,                        -- 净资产收益率
        roe_stability REAL,              -- ROE稳定性得分
        roe_trend REAL,                  -- ROE趋势得分
        roe_yoy REAL,                    -- 单季度ROE同比变化（百分点）
        interest_debt_ratio REAL,        -- 有息负债率（有息负债/总资产，%）
        growth REAL,                     -- 内在增长率
        dividend_rate REAL,              -- 股息率
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    '''
    
    SQL_SAVE_STOCK = '''
    INSERT INTO stock (code, name, market, price, pe, pb, bonus_rate, net_asset_per_share, basic_eps, assets_debt_ratio, roe, roe_stability, roe_trend, roe_yoy, interest_debt_ratio, growth)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(code) DO UPDATE SET
        name=excluded.name,
        market=excluded.market,
        price=excluded.price,
        pe=excluded.pe,
        pb=excluded.pb,
        bonus_rate=excluded.bonus_rate,
        net_asset_per_share=excluded.net_asset_per_share,
        basic_eps=excluded.basic_eps,
        assets_debt_ratio=excluded.assets_debt_ratio,
        roe=excluded.roe,
        roe_stability=excluded.roe_stability,
        roe_trend=excluded.roe_trend,
        roe_yoy=excluded.roe_yoy,
        interest_debt_ratio=excluded.interest_debt_ratio,
        growth=excluded.growth,
        updated_at=CURRENT_TIMESTAMP
    '''
    
    SQL_GET_ALL_STOCKS = 'SELECT code, name, market, price, pe, pb, bonus_rate, net_asset_per_share, basic_eps, assets_debt_ratio, roe, roe_stability, roe_trend, roe_yoy, interest_debt_ratio, growth, created_at, updated_at FROM stock WHERE market IN (?, ?, ?)'
    
    SQL_GET_STOCK_BY_CODE = 'SELECT code, name, market, price, pe, pb, bonus_rate, net_asset_per_share, basic_eps, assets_debt_ratio, roe, roe_stability, roe_trend, roe_yoy, interest_debt_ratio, growth, created_at, updated_at FROM stock WHERE code = ? AND market IN (?, ?, ?)'
    
    SQL_GET_STOCKS_PAGINATED = 'SELECT code, name, market, price, pe, pb, bonus_rate, net_asset_per_share, basic_eps, assets_debt_ratio, roe, roe_stability, roe_trend, roe_yoy, interest_debt_ratio, growth, created_at, updated_at FROM stock WHERE market IN (?, ?, ?) AND assets_debt_ratio <= ? ORDER BY {order_by} {order_dir} LIMIT ? OFFSET ?'
    
    SQL_DROP_STOCK_TABLE = 'DROP TABLE IF EXISTS stock'
    

    
    def __init__(self):
        """
        初始化A股服务
        """
        self.db_manager = DatabaseConnectionManager()
        self.config_service = ConfigService()
        # 初始化表结构
        self._init_tables()
        self.refresh_config_key = "a_stock_last_refresh"
    
    def __enter__(self):
        """
        上下文管理器入口
        :return: 当前实例
        """
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """
        上下文管理器出口
        :param exc_type: 异常类型
        :param exc_val: 异常值
        :param exc_tb: 异常追踪
        """
        pass
    


    def _create_stock_from_row(self, row):
        """
        从数据库行创建Stock对象
        :param row: 数据库查询结果行
        :return: Stock对象
        """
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
            roe_yoy=row[13],
            interest_debt_ratio=row[14],
            growth=row[15],
            created_at=row[16],
            updated_at=row[17]
        )

    def _init_tables(self):
        """
        初始化数据库表
        """
        # 获取线程本地连接和游标
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        # 创建股票表
        cursor.execute(self.SQL_CREATE_STOCK_TABLE)
        columns = [row[1] for row in cursor.execute("PRAGMA table_info(stock)").fetchall()]
        if 'dividend_rate' not in columns:
            cursor.execute("ALTER TABLE stock ADD COLUMN dividend_rate REAL")
        
        # 兼容旧库：缺少列时自动补充
        cursor.execute("PRAGMA table_info(stock)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        if 'roe_yoy' not in existing_columns:
            cursor.execute("ALTER TABLE stock ADD COLUMN roe_yoy REAL")
        if 'interest_debt_ratio' not in existing_columns:
            cursor.execute("ALTER TABLE stock ADD COLUMN interest_debt_ratio REAL")
        
        conn.commit()
    
    def _should_refresh(self, key: str, interval: int) -> bool:
        """
        检查是否需要刷新
        :param key: 配置键
        :param interval: 刷新间隔（秒）
        :return: 是否需要刷新
        """
        last_refresh_time = self.config_service.get_last_refresh_time(key)
        current_time = time.time()
        
        # 如果没有刷新过或间隔超过指定时间，则需要刷新
        if not last_refresh_time or (current_time - last_refresh_time) >= interval:
            return True
        return False
    
    def _save_stock(self, stock: Stock) -> bool:
        """
        保存股票数据
        :param stock: 股票对象
        :return: 是否成功
        """
        try:
            # 查询数据库中已有的记录
            existing_stock = self.get_stock_by_code(stock.code)
            
            if existing_stock:
                # 仅更新非空字段
                for attr in ['name', 'market', 'price', 'net_asset_per_share', 
                            'basic_eps', 'bonus_rate', 'assets_debt_ratio', 'roe', 'roe_stability', 'roe_trend', 'roe_yoy', 'interest_debt_ratio']:
                    value = getattr(stock, attr)
                    if value is not None:
                        setattr(existing_stock, attr, value)
            else:
                # 如果不存在该 stock 记录，直接使用新 stock
                existing_stock = stock
            
            # 再更新需要计算的字段
            if existing_stock.net_asset_per_share and existing_stock.net_asset_per_share > 0:
                existing_stock.pb = existing_stock.price / existing_stock.net_asset_per_share
            if existing_stock.basic_eps and existing_stock.basic_eps > 0:
                existing_stock.pe = existing_stock.price / existing_stock.basic_eps
            # 计算内在增长率 = [ROE * (1 - 分红率) + ROE * 分红率 / PB] * (1 / (1 + 负债率))
            if (existing_stock.roe and existing_stock.roe > 0 and
                existing_stock.bonus_rate is not None and
                existing_stock.pb and existing_stock.pb > 0 and
                existing_stock.assets_debt_ratio is not None):
                retention_growth = existing_stock.roe * (1 - existing_stock.bonus_rate / 100)
                dividend_growth = (existing_stock.roe * existing_stock.bonus_rate / 100
                                   / existing_stock.pb)
                debt_factor = 1 / (1 + existing_stock.assets_debt_ratio / 100)
                existing_stock.growth = (retention_growth + dividend_growth) * debt_factor
            
            # 获取线程本地连接和游标
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            
            # 使用 UPSERT 语法
            cursor.execute(self.SQL_SAVE_STOCK, (
                existing_stock.code, existing_stock.name, existing_stock.market, existing_stock.price,
                existing_stock.pe, existing_stock.pb, existing_stock.bonus_rate, existing_stock.net_asset_per_share,
                existing_stock.basic_eps, existing_stock.assets_debt_ratio, existing_stock.roe, existing_stock.roe_stability, existing_stock.roe_trend, existing_stock.roe_yoy, existing_stock.interest_debt_ratio, existing_stock.growth
            ))
            
            conn.commit()
            return True
        except Exception as e:
            print(f"Failed to save stock: {e}")
            return False

    def _get_all_stocks(self) -> List[Stock]:
        """
        获取所有A股
        :return: 股票列表
        """
        try:
            # 获取线程本地连接和游标
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            
            cursor.execute(self.SQL_GET_ALL_STOCKS, ('sh', 'sz', 'bj'))
            rows = cursor.fetchall()
            
            stocks = []
            for row in rows:
                stock = self._create_stock_from_row(row)
                stocks.append(stock)
            
            return stocks
        except Exception as e:
            print(f"Failed to get all stocks: {e}")
            return []
    
    def get_stock_by_code(self, code: str) -> Optional[Stock]:
        """
        根据代码获取A股
        :param code: 股票代码
        :return: 股票对象或 None
        """
        try:
            # 获取线程本地连接和游标
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            
            cursor.execute(self.SQL_GET_STOCK_BY_CODE, (code, 'sh', 'sz', 'bj'))
            row = cursor.fetchone()
            
            if row:
                stock = self._create_stock_from_row(row)
                return stock
            return None
        except Exception as e:
            print(f"Failed to get stock by code: {e}")
            return None
    
    def get_stocks_paginated(self, page: int = 1, page_size: int = 10, sort_by: str = 'growth', sort_order: str = 'desc', max_debt_ratio: Optional[float] = None, min_pe: Optional[float] = None, max_pe: Optional[float] = None, min_pb: Optional[float] = None, max_pb: Optional[float] = None, min_roe: Optional[float] = None, max_roe: Optional[float] = None, min_bonus_rate: Optional[float] = None, max_bonus_rate: Optional[float] = None, min_roe_stability: Optional[float] = None, max_roe_stability: Optional[float] = None, min_roe_trend: Optional[float] = None, max_roe_trend: Optional[float] = None, min_roe_yoy: Optional[float] = None, max_roe_yoy: Optional[float] = None, min_interest_debt_ratio: Optional[float] = None, max_interest_debt_ratio: Optional[float] = None) -> List[Stock]:
        """
        分页查询A股股票列表，支持按单个字段或两个字段计算结果排序
        :param page: 页码，默认1
        :param page_size: 每页数量，默认10
        :param sort_by: 排序字段，支持单个字段（如 'growth', 'pe'）或计算表达式（如 '(growth + roe)'），默认 'growth'
        :param sort_order: 排序顺序，支持 'asc' 或 'desc'，默认 'desc'
        :param max_debt_ratio: 最大负债率，默认None
        :param min_pe: 最小市盈率，默认None
        :param max_pe: 最大市盈率，默认None
        :param min_pb: 最小市净率，默认None
        :param max_pb: 最大市净率，默认None
        :param min_roe: 最小净资产收益率，默认None
        :param max_roe: 最大净资产收益率，默认None
        :param min_bonus_rate: 最小分红率，默认None
        :param max_bonus_rate: 最大分红率，默认None
        :param min_roe_stability: 最小ROE稳定性，默认None
        :param max_roe_stability: 最大ROE稳定性，默认None
        :param min_roe_trend: 最小ROE趋势，默认None
        :param max_roe_trend: 最大ROE趋势，默认None
        :param min_roe_yoy: 最小单季度ROE同比变化（百分点），默认None
        :param max_roe_yoy: 最大单季度ROE同比变化（百分点），默认None
        :param min_interest_debt_ratio: 最小有息负债率(%)，默认None
        :param max_interest_debt_ratio: 最大有息负债率(%)，默认None
        :return: 股票列表
        """
        try:
            # 验证页码和每页数量
            if not isinstance(page, int) or page < 1:
                page = 1
            if not isinstance(page_size, int) or page_size < 1 or page_size > 100:
                page_size = 10

            # 计算偏移量
            offset = (page - 1) * page_size

            # 构建WHERE子句和参数
            where_conditions = ["market IN (?, ?, ?)"]
            params = ['sh', 'sz', 'bj']

            # 添加负债率过滤
            if max_debt_ratio is not None:
                where_conditions.append("assets_debt_ratio <= ?")
                params.append(max_debt_ratio)

            # 添加PE过滤
            if min_pe is not None:
                where_conditions.append("pe >= ?")
                params.append(min_pe)
            if max_pe is not None:
                where_conditions.append("pe <= ?")
                params.append(max_pe)

            # 添加PB过滤
            if min_pb is not None:
                where_conditions.append("pb >= ?")
                params.append(min_pb)
            if max_pb is not None:
                where_conditions.append("pb <= ?")
                params.append(max_pb)

            # 添加ROE过滤
            if min_roe is not None:
                where_conditions.append("roe >= ?")
                params.append(min_roe)
            if max_roe is not None:
                where_conditions.append("roe <= ?")
                params.append(max_roe)

            # 添加分红率过滤
            if min_bonus_rate is not None:
                where_conditions.append("bonus_rate >= ?")
                params.append(min_bonus_rate)
            if max_bonus_rate is not None:
                where_conditions.append("bonus_rate <= ?")
                params.append(max_bonus_rate)

            # 添加ROE稳定性过滤
            if min_roe_stability is not None:
                where_conditions.append("roe_stability >= ?")
                params.append(min_roe_stability)
            if max_roe_stability is not None:
                where_conditions.append("roe_stability <= ?")
                params.append(max_roe_stability)

            # 添加ROE趋势过滤
            if min_roe_trend is not None:
                where_conditions.append("roe_trend >= ?")
                params.append(min_roe_trend)
            if max_roe_trend is not None:
                where_conditions.append("roe_trend <= ?")
                params.append(max_roe_trend)

            # 添加ROE同比过滤
            if min_roe_yoy is not None:
                where_conditions.append("roe_yoy >= ?")
                params.append(min_roe_yoy)
            if max_roe_yoy is not None:
                where_conditions.append("roe_yoy <= ?")
                params.append(max_roe_yoy)

            # 添加有息负债率过滤
            if min_interest_debt_ratio is not None:
                where_conditions.append("interest_debt_ratio >= ?")
                params.append(min_interest_debt_ratio)
            if max_interest_debt_ratio is not None:
                where_conditions.append("interest_debt_ratio <= ?")
                params.append(max_interest_debt_ratio)

            # 构建SQL语句
            where_clause = " WHERE " + " AND ".join(where_conditions)
            sql = f"SELECT code, name, market, price, pe, pb, bonus_rate, net_asset_per_share, basic_eps, assets_debt_ratio, roe, roe_stability, roe_trend, roe_yoy, interest_debt_ratio, growth, created_at, updated_at FROM stock{where_clause} ORDER BY {sort_by} {sort_order} LIMIT ? OFFSET ?"

            # 添加分页参数
            params.extend([page_size, offset])

            # 获取线程本地连接和游标
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            
            # 执行查询
            cursor.execute(sql, params)
            rows = cursor.fetchall()

            # 构建股票列表
            stocks = []
            for row in rows:
                stock = self._create_stock_from_row(row)
                stocks.append(stock)

            return stocks
        except Exception as e:
            print(f"Failed to get stocks paginated: {e}")
            return []
    
    def refresh_stocks(self, progress_callback: Optional[Callable[[int, int, str], None]] = None) -> int:
        """
        刷新A股股票数据（代码、名称、最新价）
        1天内不重复更新
        :param progress_callback: 进度回调函数，参数为(当前进度, 总数, 阶段名称)
        :return: 更新的股票数量
        """
        one_day_in_seconds = 24 * 60 * 60
        if not self._should_refresh(self.refresh_config_key, one_day_in_seconds):
            print("A股数据在1天内已更新，跳过刷新")
            return 0
        
        try:
            if progress_callback:
                progress_callback(0, 1, "获取数据")
            
            stocks = self.get_data_from_api()
            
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
            print(f"A股数据刷新完成，共更新 {updated_count} 只股票")
            return updated_count
            
        except Exception as e:
            print(f"刷新A股数据失败: {e}")
            return 0
    
    def get_data_from_api(self) -> List[Stock]:
        """
        先从sina接口获取获取实时A股数据，如果异常则从东财接口获取
        :return: 股票列表
        """
        stocks = self.get_data_from_sina_api()
        if stocks:
            return stocks
        stocks = self.get_data_from_em_api()
        return stocks

    def get_data_from_sina_api(self) -> List[Stock]:
        """
        从外部 API 获取全量A股数据（股票代码、名称、最新价）
        使用 akshare 的 stock_zh_a_spot 功能
        :return: 股票列表
        """
        stocks = []
        
        try:
            # 从 akshare 获取全量A股数据
            stock_zh_a_spot_df = ak.stock_zh_a_spot()
            
            # 处理查询结果
            for index, row in stock_zh_a_spot_df.iterrows():
                code = row['代码']  # 股票代码，格式如 sh600000
                name = row['名称']  # 股票名称
                price = row['最新价']  # 最新价
                
                # 提取市场代码
                if code.startswith('sh'):
                    market = 'sh'
                    stock_code = code[2:]  # 去掉 sh 前缀
                elif code.startswith('sz'):
                    market = 'sz'
                    stock_code = code[2:]  # 去掉 sz 前缀
                elif code.startswith('bj'):
                    market = 'bj'
                    stock_code = code[2:]  # 去掉 bj 前缀
                else:
                    continue  # 跳过非A股
                
                if price is not None and not isinstance(price, float):
                    try:
                        price = float(price)
                    except:
                        continue
                
                if price is not None:
                    # 创建股票对象
                    stock = Stock(
                        code=stock_code,
                        name=name,
                        market=market,
                        price=price
                    )
                    stocks.append(stock)
            
            print(f"从 sina API 获取了 {len(stocks)} 只A股数据")
            return stocks
            
        except Exception as e:
            print(f"sina接口获取A股数据失败: {e}")
            return []
    
    def get_data_from_em_api(self) -> List[Stock]:
        """
        使用东财接口获取实时A股数据
        :return: 股票列表
        """
        stocks = []
        
        try:
            # 从 akshare 东财接口获取全量A股实时数据
            stock_zh_a_spot_em_df = ak.stock_zh_a_spot_em()
            
            # 处理查询结果 todo 好像获取不到最新价
            for index, row in stock_zh_a_spot_em_df.iterrows():
                stock_code = row['代码']  # 股票代码，格式如 sh600000
                name = row['名称']  # 股票名称
                price = row['最新价']  # 最新价
                
                if price is not None and not isinstance(price, float):
                    try:
                        price = float(price)
                    except:
                        continue
                
                if price is not None:
                    # 创建股票对象
                    stock = Stock(
                        code=stock_code,
                        name=name,
                        price=price
                    )
                    stocks.append(stock)
            
            print(f"从东财接口获取了 {len(stocks)} 只A股实时数据")
            return stocks
            
        except Exception as e:
            print(f"获取实时数据失败: {e}")
            return []
    
    def drop_tables(self):
        """
        删除stock表
        """
        try:
            # 获取线程本地连接和游标
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            
            cursor.execute(self.SQL_DROP_STOCK_TABLE)
            conn.commit()
            print("股票表已删除")
        except Exception as e:
            print(f"删除股票表失败: {e}")

if __name__ == "__main__":
    service = AStockService()
    # 刷新股票数据
    data = service.refresh_stocks()
    # service.drop_tables()