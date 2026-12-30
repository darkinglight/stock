from typing import List, Optional, Callable, Dict
import datetime
import time
import pandas as pd
from models.hk_financial import HkFinancial
from models.stock import Stock
from database.connection import DatabaseConnectionManager
from services.hk_stock_service import HkStockService
from services.fx_service import get_cny_hkd_rate
from services.http_client import get_json
import akshare as ak

EASTMONEY_F10_URL = "https://datacenter.eastmoney.com/securities/api/data/v1/get"


class HkFinancialService:
    """港股财务数据服务"""

    SQL_CREATE_HK_FINANCIAL_TABLE = '''
    CREATE TABLE IF NOT EXISTS hk_financial (
        SECUCODE TEXT,
        SECURITY_CODE TEXT,
        SECURITY_NAME_ABBR TEXT,
        ORG_CODE TEXT,
        REPORT_DATE TEXT,
        DATE_TYPE_CODE TEXT,
        PER_NETCASH_OPERATE REAL,
        PER_OI REAL,
        BPS REAL,
        BASIC_EPS REAL,
        DILUTED_EPS REAL,
        OPERATE_INCOME REAL,
        OPERATE_INCOME_YOY REAL,
        GROSS_PROFIT REAL,
        GROSS_PROFIT_YOY REAL,
        HOLDER_PROFIT REAL,
        HOLDER_PROFIT_YOY REAL,
        GROSS_PROFIT_RATIO REAL,
        EPS_TTM REAL,
        OPERATE_INCOME_QOQ REAL,
        NET_PROFIT_RATIO REAL,
        ROE_AVG REAL,
        GROSS_PROFIT_QOQ REAL,
        ROA REAL,
        HOLDER_PROFIT_QOQ REAL,
        ROE_YEARLY REAL,
        ROIC_YEARLY REAL,
        TAX_EBT REAL,
        OCF_SALES REAL,
        DEBT_ASSET_RATIO REAL,
        CURRENT_RATIO REAL,
        CURRENTDEBT_DEBT REAL,
        START_DATE TEXT,
        FISCAL_YEAR TEXT,
        CURRENCY TEXT,
        IS_CNY_CODE INTEGER,
        UPDATED_AT TEXT,
        REPORT_CURRENCY TEXT,
        PRIMARY KEY (SECURITY_CODE, REPORT_DATE, DATE_TYPE_CODE)
    )
    '''

    SQL_CREATE_HK_METRIC_TABLE = '''
    CREATE TABLE IF NOT EXISTS hk_metric (
        SECURITY_CODE TEXT PRIMARY KEY,
        DIVIDEND_TTM REAL,
        DIVI_RATIO REAL,
        DIVIDEND_RATE REAL,
        OFFICIAL_PE_TTM REAL,
        OFFICIAL_PB_TTM REAL,
        OFFICIAL_EPS_HKD REAL,
        OFFICIAL_BPS_HKD REAL,
        UPDATED_AT TEXT
    )
    '''

    SQL_SAVE_METRIC = '''
    INSERT INTO hk_metric (
        SECURITY_CODE, DIVIDEND_TTM, DIVI_RATIO, DIVIDEND_RATE,
        OFFICIAL_PE_TTM, OFFICIAL_PB_TTM, OFFICIAL_EPS_HKD, OFFICIAL_BPS_HKD, UPDATED_AT
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(SECURITY_CODE) DO UPDATE SET
        DIVIDEND_TTM=excluded.DIVIDEND_TTM,
        DIVI_RATIO=excluded.DIVI_RATIO,
        DIVIDEND_RATE=excluded.DIVIDEND_RATE,
        OFFICIAL_PE_TTM=excluded.OFFICIAL_PE_TTM,
        OFFICIAL_PB_TTM=excluded.OFFICIAL_PB_TTM,
        OFFICIAL_EPS_HKD=excluded.OFFICIAL_EPS_HKD,
        OFFICIAL_BPS_HKD=excluded.OFFICIAL_BPS_HKD,
        UPDATED_AT=excluded.UPDATED_AT
    '''

    SQL_DELETE_BY_CODE = 'DELETE FROM hk_financial WHERE SECURITY_CODE = ?'

    SQL_INSERT_FINANCIAL = '''
    INSERT INTO hk_financial (
        SECUCODE, SECURITY_CODE, SECURITY_NAME_ABBR, ORG_CODE, REPORT_DATE, DATE_TYPE_CODE,
        PER_NETCASH_OPERATE, PER_OI, BPS, BASIC_EPS, DILUTED_EPS, OPERATE_INCOME, OPERATE_INCOME_YOY,
        GROSS_PROFIT, GROSS_PROFIT_YOY, HOLDER_PROFIT, HOLDER_PROFIT_YOY, GROSS_PROFIT_RATIO,
        EPS_TTM, OPERATE_INCOME_QOQ, NET_PROFIT_RATIO, ROE_AVG, GROSS_PROFIT_QOQ, ROA,
        HOLDER_PROFIT_QOQ, ROE_YEARLY, ROIC_YEARLY, TAX_EBT, OCF_SALES, DEBT_ASSET_RATIO,
        CURRENT_RATIO, CURRENTDEBT_DEBT, START_DATE, FISCAL_YEAR, CURRENCY, IS_CNY_CODE, UPDATED_AT, REPORT_CURRENCY
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    '''

    SQL_GET_BY_CODE_AND_DATE = 'SELECT * FROM hk_financial WHERE SECURITY_CODE = ? AND REPORT_DATE = ?'

    SQL_GET_LAST_3YEAR_REPORTS = '''
    SELECT * FROM hk_financial 
    WHERE SECURITY_CODE = ? AND DATE_TYPE_CODE = '001' 
    ORDER BY REPORT_DATE DESC 
    LIMIT 3
    '''

    SQL_GET_LAST_YEAR_REPORT = '''
    SELECT * FROM hk_financial 
    WHERE SECURITY_CODE = ? AND DATE_TYPE_CODE = '001' 
    ORDER BY REPORT_DATE DESC 
    LIMIT 1
    '''

    SQL_GET_ALL_LAST_YEAR_REPORTS = '''
    SELECT * FROM (
        SELECT * FROM hk_financial WHERE DATE_TYPE_CODE = '001' ORDER BY REPORT_DATE DESC
    ) GROUP BY SECURITY_CODE
    '''

    SQL_GET_CODE_TIME_MAP = 'SELECT SECURITY_CODE, UPDATED_AT FROM hk_financial'

    SQL_DROP_HK_FINANCIAL_TABLE = 'DROP TABLE IF EXISTS hk_financial'

    def __init__(self):
        self.db_manager = DatabaseConnectionManager()
        self.stock_service = HkStockService()
        self._init_tables()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        pass

    def _init_tables(self):
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        cursor.execute(self.SQL_CREATE_HK_FINANCIAL_TABLE)
        cursor.execute(self.SQL_CREATE_HK_METRIC_TABLE)
        columns = [row[1] for row in cursor.execute("PRAGMA table_info(hk_financial)").fetchall()]
        if 'REPORT_CURRENCY' not in columns:
            cursor.execute("ALTER TABLE hk_financial ADD COLUMN REPORT_CURRENCY TEXT")
        try:
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_hk_financial_code ON hk_financial (SECURITY_CODE)")
        except Exception as e:
            print(f"创建索引失败: {e}")
        conn.commit()

    def _create_financial_from_row(self, row) -> HkFinancial:
        return HkFinancial(
            secucode=row[0],
            security_code=row[1],
            security_name_abbr=row[2],
            org_code=row[3],
            report_date=row[4],
            date_type_code=row[5],
            per_netcash_operate=row[6],
            per_oi=row[7],
            bps=row[8],
            basic_eps=row[9],
            diluted_eps=row[10],
            operate_income=row[11],
            operate_income_yoy=row[12],
            gross_profit=row[13],
            gross_profit_yoy=row[14],
            holder_profit=row[15],
            holder_profit_yoy=row[16],
            gross_profit_ratio=row[17],
            eps_ttm=row[18],
            operate_income_qoq=row[19],
            net_profit_ratio=row[20],
            roe_avg=row[21],
            gross_profit_qoq=row[22],
            roa=row[23],
            holder_profit_qoq=row[24],
            roe_yearly=row[25],
            roic_yearly=row[26],
            tax_ebt=row[27],
            ocf_sales=row[28],
            debt_asset_ratio=row[29],
            current_ratio=row[30],
            currentdebt_debt=row[31],
            start_date=row[32],
            fiscal_year=row[33],
            currency=row[34],
            is_cny_code=row[35],
            updated_at=row[36]
        )

    def fetch_from_api(self, code: str, indicator: str = "报告期") -> pd.DataFrame:
        try:
            df = ak.stock_financial_hk_analysis_indicator_em(symbol=code, indicator=indicator)
            return df
        except Exception as e:
            print(f"获取港股 {code} 财务数据失败: {e}")
            return pd.DataFrame()

    def _fetch_report_currencies(self, code: str) -> Dict[str, str]:
        try:
            data = get_json(
                EASTMONEY_F10_URL,
                params={
                    "reportName": "RPT_CUSTOM_HKSK_APPFN_CASHFLOW_SUMMARY",
                    "columns": "SECUCODE,REPORT_DATE,CURRENCY,REPORT_TYPE",
                    "filter": f'(SECUCODE="{code}.HK")',
                    "source": "F10",
                    "client": "PC",
                },
            )
            result = (data or {}).get("result") or {}
            data_list = result.get("data") or []
            report_list = data_list[0].get("REPORT_LIST") or [] if data_list else []
            mapping = {}
            for item in report_list:
                report_date = item.get("REPORT_DATE")
                currency = item.get("CURRENCY")
                if report_date and currency:
                    mapping[str(report_date)[:10]] = currency
            return mapping
        except Exception as e:
            print(f"获取港股 {code} 报表币种失败: {e}")
            return {}

    @staticmethod
    def _metric_from_row(row) -> Optional[dict]:
        if not row:
            return None
        return {
            'SECURITY_CODE': row[0],
            'DIVIDEND_TTM': row[1],
            'DIVI_RATIO': row[2],
            'DIVIDEND_RATE': row[3],
            'OFFICIAL_PE_TTM': row[4],
            'OFFICIAL_PB_TTM': row[5],
            'OFFICIAL_EPS_HKD': row[6],
            'OFFICIAL_BPS_HKD': row[7],
            'UPDATED_AT': row[8],
        }

    def _get_metric(self, code: str) -> Optional[dict]:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(
                "SELECT SECURITY_CODE, DIVIDEND_TTM, DIVI_RATIO, DIVIDEND_RATE, "
                "OFFICIAL_PE_TTM, OFFICIAL_PB_TTM, OFFICIAL_EPS_HKD, OFFICIAL_BPS_HKD, UPDATED_AT "
                "FROM hk_metric WHERE SECURITY_CODE = ?",
                (code,),
            )
            return self._metric_from_row(cursor.fetchone())
        except Exception as e:
            print(f"获取港股 {code} 指标失败: {e}")
            return None

    def _get_all_metrics(self) -> Dict[str, dict]:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(
                "SELECT SECURITY_CODE, DIVIDEND_TTM, DIVI_RATIO, DIVIDEND_RATE, "
                "OFFICIAL_PE_TTM, OFFICIAL_PB_TTM, OFFICIAL_EPS_HKD, OFFICIAL_BPS_HKD, UPDATED_AT "
                "FROM hk_metric"
            )
            metrics = {}
            for row in cursor.fetchall():
                metric = self._metric_from_row(row)
                if metric and metric.get('SECURITY_CODE'):
                    metrics[metric['SECURITY_CODE']] = metric
            return metrics
        except Exception as e:
            print(f"获取港股指标映射失败: {e}")
            return {}

    def _save_metric(self, code: str, metric: dict):
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(self.SQL_SAVE_METRIC, (
                code,
                metric.get('DIVIDEND_TTM'),
                metric.get('DIVI_RATIO'),
                metric.get('DIVIDEND_RATE'),
                metric.get('OFFICIAL_PE_TTM'),
                metric.get('OFFICIAL_PB_TTM'),
                metric.get('OFFICIAL_EPS_HKD'),
                metric.get('OFFICIAL_BPS_HKD'),
                datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            ))
            conn.commit()
        except Exception as e:
            print(f"保存港股 {code} 指标失败: {e}")

    def _fetch_metric(self, code: str) -> Optional[dict]:
        try:
            data = get_json(
                EASTMONEY_F10_URL,
                params={
                    "reportName": "RPT_CUSTOM_HKF10_FN_MAININDICATORMAX",
                    "columns": (
                        "ORG_CODE,SECUCODE,SECURITY_CODE,SECURITY_NAME_ABBR,SECURITY_INNER_CODE,"
                        "REPORT_DATE,BASIC_EPS,PER_NETCASH_OPERATE,BPS,BPS_NEDILUTED,COMMON_ACS,"
                        "PER_SHARES,ISSUED_COMMON_SHARES,HK_COMMON_SHARES,TOTAL_MARKET_CAP,"
                        "HKSK_MARKET_CAP,OPERATE_INCOME,HOLDER_PROFIT,PE_TTM,PB_TTM,"
                        "NET_PROFIT_RATIO,ROE_AVG,ROA,DIVIDEND_TTM,DIVIDEND_LFY,DIVI_RATIO,"
                        "DIVIDEND_RATE,IS_CNY_CODE"
                    ),
                    "quoteColumns": "",
                    "filter": f'(SECUCODE="{code}.HK")',
                    "pageNumber": "1",
                    "pageSize": "3",
                    "sortTypes": "-1",
                    "sortColumns": "REPORT_DATE",
                    "source": "F10",
                    "client": "PC",
                },
            )
            result = (data or {}).get("result") or {}
            rows = result.get("data") or []
            if not rows:
                return None
            row = rows[0]
            total_market_cap = self._to_float(row.get('TOTAL_MARKET_CAP'))
            issued_shares = self._to_float(row.get('ISSUED_COMMON_SHARES'))
            price_ref = None
            if total_market_cap and issued_shares and issued_shares > 0:
                price_ref = total_market_cap / issued_shares
            pe_ttm = self._to_float(row.get('PE_TTM'))
            pb_ttm = self._to_float(row.get('PB_TTM'))
            official_eps = None
            official_bps = None
            if price_ref and pe_ttm:
                official_eps = price_ref / pe_ttm
            if price_ref and pb_ttm and pb_ttm > 0:
                official_bps = price_ref / pb_ttm
            return {
                'DIVIDEND_TTM': self._to_float(row.get('DIVIDEND_TTM')),
                'DIVI_RATIO': self._to_float(row.get('DIVI_RATIO')),
                'DIVIDEND_RATE': self._to_float(row.get('DIVIDEND_RATE')),
                'OFFICIAL_PE_TTM': pe_ttm,
                'OFFICIAL_PB_TTM': pb_ttm,
                'OFFICIAL_EPS_HKD': official_eps,
                'OFFICIAL_BPS_HKD': official_bps,
            }
        except Exception as e:
            print(f"获取港股 {code} 分红/估值指标失败: {e}")
            return None

    @staticmethod
    def _currency_for_row(row: dict, currency_map: Optional[Dict[str, str]]) -> Optional[str]:
        currency = row.get('REPORT_CURRENCY')
        if currency and str(currency).strip():
            return str(currency).strip()
        if not currency_map:
            return None
        date_key = str(row.get('REPORT_DATE') or '')[:10]
        currency = currency_map.get(date_key)
        if currency:
            return currency
        return next(iter(currency_map.values()), None)

    @staticmethod
    def _is_cny_currency(currency: Optional[str]) -> bool:
        if not currency:
            return False
        normalized = str(currency).strip().upper()
        return normalized in ('人民币', 'CNY', 'RMB')

    def get_by_code_and_date(self, security_code: str, report_date: str) -> Optional[HkFinancial]:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(self.SQL_GET_BY_CODE_AND_DATE, (security_code, report_date))
            row = cursor.fetchone()
            if row:
                return self._create_financial_from_row(row)
            return None
        except Exception as e:
            print(f"获取财务数据失败: {e}")
            return None

    def get_last_3year_reports(self, security_code: str) -> List[HkFinancial]:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(self.SQL_GET_LAST_3YEAR_REPORTS, (security_code,))
            rows = cursor.fetchall()
            return [self._create_financial_from_row(row) for row in rows]
        except Exception as e:
            print(f"获取近3年财报数据失败: {e}")
            return []

    def get_last_year_report(self, security_code: str) -> Optional[HkFinancial]:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(self.SQL_GET_LAST_YEAR_REPORT, (security_code,))
            row = cursor.fetchone()
            if row:
                return self._create_financial_from_row(row)
            return None
        except Exception as e:
            print(f"获取最近年报数据失败: {e}")
            return None

    def get_all_last_year_reports(self) -> List[HkFinancial]:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(self.SQL_GET_ALL_LAST_YEAR_REPORTS)
            rows = cursor.fetchall()
            result = []
            for row in rows:
                if row:
                    try:
                        result.append(self._create_financial_from_row(row))
                    except Exception as e:
                        print(f"创建 HkFinancial 对象失败: {e}")
                        continue
            return result
        except Exception as e:
            print(f"获取所有最近年报数据失败: {e}")
            return []

    def delete_by_code(self, security_code: str) -> bool:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(self.SQL_DELETE_BY_CODE, (security_code,))
            conn.commit()
            return True
        except Exception as e:
            print(f"删除财务数据失败: {e}")
            return False

    def refresh(self, security_code: str) -> bool:
        try:
            df_report = self.fetch_from_api(security_code, "报告期")
            df_year = self.fetch_from_api(security_code, "年度")
            df = pd.concat([df_report, df_year])
            df.drop_duplicates(inplace=True)

            if df.empty:
                print(f"股票 {security_code} 无财务数据")
                return False

            df['UPDATE_AT'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            currency_map = self._fetch_report_currencies(security_code)

            self.delete_by_code(security_code)

            conn = self.db_manager.get_connection()
            cursor = conn.cursor()

            for _, row in df.iterrows():
                report_currency = None
                if currency_map:
                    report_date = str(row.get('REPORT_DATE') or '')[:10]
                    report_currency = currency_map.get(report_date)
                    if report_currency is None:
                        report_currency = next(iter(currency_map.values()), None)
                cursor.execute(self.SQL_INSERT_FINANCIAL, (
                    row.get('SECUCODE'),
                    row.get('SECURITY_CODE'),
                    row.get('SECURITY_NAME_ABBR'),
                    row.get('ORG_CODE'),
                    row.get('REPORT_DATE'),
                    row.get('DATE_TYPE_CODE'),
                    row.get('PER_NETCASH_OPERATE'),
                    row.get('PER_OI'),
                    row.get('BPS'),
                    row.get('BASIC_EPS'),
                    row.get('DILUTED_EPS'),
                    row.get('OPERATE_INCOME'),
                    row.get('OPERATE_INCOME_YOY'),
                    row.get('GROSS_PROFIT'),
                    row.get('GROSS_PROFIT_YOY'),
                    row.get('HOLDER_PROFIT'),
                    row.get('HOLDER_PROFIT_YOY'),
                    row.get('GROSS_PROFIT_RATIO'),
                    row.get('EPS_TTM'),
                    row.get('OPERATE_INCOME_QOQ'),
                    row.get('NET_PROFIT_RATIO'),
                    row.get('ROE_AVG'),
                    row.get('GROSS_PROFIT_QOQ'),
                    row.get('ROA'),
                    row.get('HOLDER_PROFIT_QOQ'),
                    row.get('ROE_YEARLY'),
                    row.get('ROIC_YEARLY'),
                    row.get('TAX_EBT'),
                    row.get('OCF_SALES'),
                    row.get('DEBT_ASSET_RATIO'),
                    row.get('CURRENT_RATIO'),
                    row.get('CURRENTDEBT_DEBT'),
                    row.get('START_DATE'),
                    row.get('FISCAL_YEAR'),
                    row.get('CURRENCY'),
                    row.get('IS_CNY_CODE'),
                    row.get('UPDATE_AT'),
                    report_currency
                ))

            conn.commit()

            metric = self._fetch_metric(security_code)
            if metric:
                self._save_metric(security_code, metric)
            else:
                metric = self._get_metric(security_code)

            records = df.to_dict('records')
            stock = self._build_summary_stock(
                security_code,
                records,
                currency_map=currency_map,
                cny_hkd_rate=get_cny_hkd_rate(),
                metric=metric,
            )
            if stock:
                self.stock_service._save_stock(stock)

            return True
        except Exception as e:
            print(f"刷新财务数据失败: {e}")
            return False

    @staticmethod
    def _is_valid_number(value) -> bool:
        if value is None or isinstance(value, bool):
            return False
        try:
            if pd.isna(value):
                return False
        except (TypeError, ValueError):
            pass
        try:
            float(value)
            return True
        except (TypeError, ValueError):
            return False

    def _first_number(self, rows: List[dict], key: str) -> Optional[float]:
        for row in rows:
            value = row.get(key)
            if self._is_valid_number(value):
                return float(value)
        return None

    @staticmethod
    def _to_float(value) -> Optional[float]:
        if not HkFinancialService._is_valid_number(value):
            return None
        return float(value)

    @staticmethod
    def _parse_report_date(value) -> Optional[datetime.date]:
        if not value:
            return None
        try:
            return datetime.date.fromisoformat(str(value)[:10])
        except (TypeError, ValueError):
            return None

    def _build_summary_stock(
        self,
        code: str,
        rows: List[dict],
        currency_map: Optional[Dict[str, str]] = None,
        cny_hkd_rate: Optional[float] = None,
        metric: Optional[dict] = None,
    ) -> Optional[Stock]:
        valid_rows = [row for row in rows if row.get('REPORT_DATE')]
        if not valid_rows:
            return None

        ordered = sorted(
            valid_rows,
            key=lambda row: (
                str(row.get('REPORT_DATE') or ''),
                1 if row.get('DATE_TYPE_CODE') == '001' else 0,
            ),
            reverse=True,
        )

        latest = ordered[0]
        latest_eps = self._to_float(latest.get('BASIC_EPS'))
        latest_bps = self._to_float(latest.get('BPS'))
        latest_date = self._parse_report_date(latest.get('REPORT_DATE'))
        latest_start = self._parse_report_date(latest.get('START_DATE'))
        is_annual = (
            str(latest.get('DATE_TYPE_CODE') or '') == '001'
            or (
                latest_date is not None
                and latest_start is not None
                and (latest_date - latest_start).days >= 300
            )
        )

        prev_annual = None
        same_period = None
        if latest_start is not None:
            earlier = []
            for row in ordered:
                report_date = self._parse_report_date(row.get('REPORT_DATE'))
                if report_date is not None and report_date < latest_start:
                    earlier.append((report_date, row))
            if earlier:
                prev_annual = max(earlier, key=lambda item: item[0])[1]

        if not is_annual and latest_start is not None and latest_date is not None:
            try:
                prior_start = latest_start.replace(year=latest_start.year - 1)
            except ValueError:
                prior_start = latest_start.replace(year=latest_start.year - 1, day=28)
            for row in ordered:
                row_start = self._parse_report_date(row.get('START_DATE'))
                row_report = self._parse_report_date(row.get('REPORT_DATE'))
                if (
                    row_start == prior_start
                    and row_report is not None
                    and row_report.month == latest_date.month
                    and row_report.day == latest_date.day
                ):
                    same_period = row
                    break

        eps_ttm = None
        avg_bps = latest_bps
        computed = False

        if is_annual:
            if latest_eps is not None:
                eps_ttm = latest_eps
                computed = True
            if latest_bps is not None and prev_annual is not None:
                prior_bps = self._to_float(prev_annual.get('BPS'))
                if prior_bps is not None:
                    avg_bps = (latest_bps + prior_bps) / 2
        elif latest_eps is not None and prev_annual is not None and same_period is not None:
            prev_eps = self._to_float(prev_annual.get('BASIC_EPS'))
            same_eps = self._to_float(same_period.get('BASIC_EPS'))
            if prev_eps is not None and same_eps is not None:
                eps_ttm = latest_eps + prev_eps - same_eps
                computed = True
                same_bps = self._to_float(same_period.get('BPS'))
                if latest_bps is not None and same_bps is not None:
                    avg_bps = (latest_bps + same_bps) / 2

        if not computed:
            eps_ttm = self._first_number(ordered, 'EPS_TTM')
            if eps_ttm is None:
                eps_ttm = latest_eps

        if avg_bps is None:
            avg_bps = self._first_number(ordered, 'BPS')

        roe = None
        if eps_ttm is not None and avg_bps is not None and avg_bps > 0:
            roe = eps_ttm / avg_bps * 100
        if roe is None:
            roe = self._first_number(ordered, 'ROE_AVG')

        currency = self._currency_for_row(latest, currency_map)
        if cny_hkd_rate is None:
            cny_hkd_rate = get_cny_hkd_rate()
        fx_to_hkd = cny_hkd_rate if self._is_cny_currency(currency) and cny_hkd_rate else 1.0

        net_asset_per_share = latest_bps * fx_to_hkd if latest_bps is not None else None
        basic_eps = eps_ttm * fx_to_hkd if eps_ttm is not None else None
        bonus_rate = None
        dividend_rate = None
        if metric:
            official_eps = self._to_float(metric.get('OFFICIAL_EPS_HKD'))
            official_bps = self._to_float(metric.get('OFFICIAL_BPS_HKD'))
            if official_eps is not None:
                basic_eps = official_eps
            if official_bps is not None:
                net_asset_per_share = official_bps
            bonus_rate = self._to_float(metric.get('DIVI_RATIO'))
            dividend_rate = self._to_float(metric.get('DIVIDEND_RATE'))

        assets_debt_ratio = self._to_float(latest.get('DEBT_ASSET_RATIO'))
        if assets_debt_ratio is None:
            assets_debt_ratio = self._first_number(ordered, 'DEBT_ASSET_RATIO')

        return Stock(
            code=code,
            market='h',
            net_asset_per_share=net_asset_per_share,
            basic_eps=basic_eps,
            assets_debt_ratio=assets_debt_ratio,
            roe=roe,
            bonus_rate=bonus_rate,
            dividend_rate=dividend_rate,
        )

    def _update_report_currencies(self, code: str, currency_map: Dict[str, str]):
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        updates = [(currency, code, date) for date, currency in currency_map.items()]
        cursor.executemany(
            "UPDATE hk_financial SET REPORT_CURRENCY = ? "
            "WHERE SECURITY_CODE = ? AND substr(REPORT_DATE, 1, 10) = ?",
            updates,
        )
        default_currency = next(iter(currency_map.values()), None)
        if default_currency:
            cursor.execute(
                "UPDATE hk_financial SET REPORT_CURRENCY = ? "
                "WHERE SECURITY_CODE = ? AND (REPORT_CURRENCY IS NULL OR REPORT_CURRENCY = '')",
                (default_currency, code),
            )
        conn.commit()

    def recompute_stock_summaries(self) -> int:
        sql = '''
        SELECT SECURITY_CODE, REPORT_DATE, DATE_TYPE_CODE, BPS, BASIC_EPS,
               EPS_TTM, DEBT_ASSET_RATIO, ROE_AVG, ROE_YEARLY, START_DATE, REPORT_CURRENCY
        FROM hk_financial
        ORDER BY SECURITY_CODE, REPORT_DATE DESC
        '''
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(sql)
            rows_by_code: Dict[str, List[dict]] = {}
            for row in cursor.fetchall():
                code = row[0]
                if not code:
                    continue
                rows_by_code.setdefault(code, []).append({
                    'REPORT_DATE': row[1],
                    'DATE_TYPE_CODE': row[2],
                    'BPS': row[3],
                    'BASIC_EPS': row[4],
                    'EPS_TTM': row[5],
                    'DEBT_ASSET_RATIO': row[6],
                    'ROE_AVG': row[7],
                    'ROE_YEARLY': row[8],
                    'START_DATE': row[9],
                    'REPORT_CURRENCY': row[10],
                })

            cny_hkd_rate = get_cny_hkd_rate()
            metrics = self._get_all_metrics()
            updated_count = 0
            currency_fetched = 0
            metric_fetched = 0
            for code, rows in rows_by_code.items():
                missing_currency = any(not row.get('REPORT_CURRENCY') for row in rows)
                if missing_currency:
                    currency_map = self._fetch_report_currencies(code)
                    currency_fetched += 1
                    if currency_map:
                        self._update_report_currencies(code, currency_map)
                        default_currency = next(iter(currency_map.values()), None)
                        for row in rows:
                            if not row.get('REPORT_CURRENCY'):
                                date_key = str(row.get('REPORT_DATE') or '')[:10]
                                row['REPORT_CURRENCY'] = currency_map.get(date_key, default_currency)
                    if currency_fetched % 50 == 0:
                        print(f"已补充 {currency_fetched} 只股票报表币种")
                    time.sleep(0.05)

                metric = metrics.get(code)
                if not metric:
                    metric = self._fetch_metric(code)
                    metric_fetched += 1
                    if metric:
                        self._save_metric(code, metric)
                        metrics[code] = metric
                    if metric_fetched % 50 == 0:
                        print(f"已补充 {metric_fetched} 只股票分红/估值指标")
                    time.sleep(0.05)

                stock = self._build_summary_stock(code, rows, cny_hkd_rate=cny_hkd_rate, metric=metric)
                if stock and self.stock_service._save_stock(stock):
                    updated_count += 1

            print(
                f"港股汇总指标重算完成，共更新 {updated_count} 只股票，"
                f"补充币种 {currency_fetched} 只，补充指标 {metric_fetched} 只"
            )
            return updated_count
        except Exception as e:
            print(f"重算港股汇总指标失败: {e}")
            return 0

    def _get_code_time_map(self) -> Dict[str, str]:
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(self.SQL_GET_CODE_TIME_MAP)
            rows = cursor.fetchall()
            return {row[0]: row[1] for row in rows if row[0] and row[1]}
        except Exception as e:
            print(f"获取更新时间映射失败: {e}")
            return {}

    def refresh_all(self, progress_callback: Optional[Callable[[int, int, str], None]] = None) -> int:
        time_map = self._get_code_time_map()
        today = datetime.datetime.now().strftime('%Y-%m-%d')
        stocks = self.stock_service.get_all_stocks()

        updated_count = 0
        total = len(stocks)

        for i, stock in enumerate(stocks):
            update_at = time_map.get(stock.code)
            if update_at and update_at.startswith(today):
                continue

            if self.refresh(stock.code):
                updated_count += 1

            if progress_callback:
                progress_callback(i + 1, total, "刷新财务数据")

        print(f"港股财务数据刷新完成，共更新 {updated_count} 只股票")
        return updated_count

    def drop_tables(self):
        try:
            conn = self.db_manager.get_connection()
            cursor = conn.cursor()
            cursor.execute(self.SQL_DROP_HK_FINANCIAL_TABLE)
            conn.commit()
            print("hk_financial 表已删除")
        except Exception as e:
            print(f"删除 hk_financial 表失败: {e}")


if __name__ == "__main__":
    service = HkFinancialService()
    service.refresh("00700")
    reports = service.get_last_3year_reports("00700")
    print(f"获取了 {len(reports)} 条财报数据")
    if reports:
        print(f"最近报告期: {reports[0].report_date}, ROE: {reports[0].roe_avg}")
