"""攔截 yfinance 內部「吞掉」的錯誤（v2.9.22）。

yfinance 的 download()/history() 遇到限流、斷線、DNS 失敗時通常不丟例外，只回傳空表，
並把原因寫進名為 'yfinance' 的 logger（1.x 版不再寫入 yfinance.shared._ERRORS）。
若不攔截，上層只看到「空表」，會把網路／限流誤報成「查無股票代碼」。

用法：
    with capture_yf_errors() as cap:
        df = yf.download(...)
    err = hidden_error(cap)   # None 代表沒有真正的錯誤（空表可視為「查無資料」）
"""
import logging
from contextlib import contextmanager
from typing import Optional
from engines.logging_config import get_logger
logger = get_logger(__name__)

# 這些訊息代表「來源明確表示查無此代碼的資料」，不是網路／限流錯誤
_NOT_FOUND_MARKERS = (
    "possibly delisted", "no price data found", "no data found", "symbol may be delisted",
    "no timezone found", "not found", "failed download", "failed downloads",
)
RATE_LIMIT_MARKERS = ("ratelimit", "rate limit", "too many requests", "429")


class _Collector(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.messages = []

    def emit(self, record):
        try:
            self.messages.append(record.getMessage())
        except Exception:
            logger.exception('suppressed exception in %s', __name__)


@contextmanager
def capture_yf_errors():
    logger = logging.getLogger("yfinance")
    handler = _Collector()
    logger.addHandler(handler)
    try:
        yield handler
    finally:
        logger.removeHandler(handler)


def hidden_error(collector: Optional[_Collector]) -> Optional[RuntimeError]:
    """回傳被 yfinance 吞掉的「真正錯誤」；若只有『查無資料』類訊息則回傳 None。"""
    if collector is None:
        return None
    real = []
    for m in collector.messages:
        m = m.strip()
        if m and m not in real and not any(k in m.lower() for k in _NOT_FOUND_MARKERS):
            real.append(m)
    if not real:
        return None
    # cookie/crumb 訊息只是連帶雜訊；有更具體的原因（DNS、限流…）時優先顯示後者
    specific = [m for m in real if "cookie/crumb" not in m.lower()]
    return RuntimeError(" | ".join(specific or real)[:500])


def is_rate_limited(exc) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(k in text for k in RATE_LIMIT_MARKERS)
