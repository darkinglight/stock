import re
import time
from typing import Optional

from services.config_service import ConfigService
from services.http_client import get_text

SINA_FX_URL = "https://hq.sinajs.cn/list="
SINA_FX_REFERER = "https://finance.sina.com.cn/"
FX_RATE_CONFIG_KEY = "hk_cny_hkd_rate"
FX_CACHE_SECONDS = 3600

_cached_rate: Optional[float] = None
_cached_at: float = 0.0


def _parse_sina_rate(symbol: str, text: str) -> Optional[float]:
    match = re.search(rf'var hq_str_{re.escape(symbol)}="([^"]*)"', text)
    if not match:
        return None
    fields = match.group(1).split(",")
    for value in fields[1:]:
        try:
            rate = float(value)
        except (TypeError, ValueError):
            continue
        if rate > 0:
            return rate
    return None


def _fetch_sina_rates(symbols: list) -> dict:
    text = get_text(
        SINA_FX_URL + ",".join(symbols),
        headers={"Referer": SINA_FX_REFERER},
    )
    rates = {}
    for symbol in symbols:
        rate = _parse_sina_rate(symbol, text)
        if rate is not None:
            rates[symbol] = rate
    return rates


def _fetch_live_cny_hkd_rate() -> Optional[float]:
    rates = _fetch_sina_rates(["fx_scnyhkd", "fx_susdhkd", "fx_susdcny"])
    direct = rates.get("fx_scnyhkd")
    if direct:
        return direct
    usdhkd = rates.get("fx_susdhkd")
    usdcny = rates.get("fx_susdcny")
    if usdhkd and usdcny:
        return usdhkd / usdcny
    return None


def get_cny_hkd_rate(force_refresh: bool = False) -> float:
    global _cached_rate, _cached_at

    now = time.time()
    if not force_refresh and _cached_rate and (now - _cached_at) < FX_CACHE_SECONDS:
        return _cached_rate

    rate = None
    try:
        rate = _fetch_live_cny_hkd_rate()
    except Exception as e:
        print(f"获取人民币兑港元汇率失败: {e}")

    config_service = ConfigService()
    if rate:
        _cached_rate = rate
        _cached_at = now
        config_service.set_config(FX_RATE_CONFIG_KEY, str(rate))
        return rate

    saved = config_service.get_config(FX_RATE_CONFIG_KEY)
    if saved:
        try:
            rate = float(saved)
        except (TypeError, ValueError):
            rate = None
    if rate and rate > 0:
        _cached_rate = rate
        _cached_at = now
        print(f"使用缓存汇率 1 CNY = {rate} HKD")
        return rate

    print("无法获取人民币兑港元汇率，暂按 1:1 处理")
    return 1.0
