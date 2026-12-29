"""v2.9.79：MOPS 連結閉合、TPEx 重試/缺項原因、複利拆分、同步文件。"""
import re
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "app.py").read_text(encoding="utf-8")
MOPS = "https://mopsov.twse.com.tw/mops/web/index"


def test_version_synced():
    assert 'APP_VERSION = "v2.9.94"' in APP
    assert "v2.9.94" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
    assert (ROOT / "CHANGELOG_v2.9.80.md").exists()
    assert "v2.9.94" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert "v2.9.94" in (ROOT / "替換說明.md").read_text(encoding="utf-8")


def _ui_sources():
    files = [ROOT / "app.py"] + sorted((ROOT / "engines").glob("ui_*.py"))
    return {f.name: f.read_text(encoding="utf-8") for f in files}


def test_markdown_links_closed_and_href_ascii():
    """Markdown 連結 href 不含中文/全形括號且正確閉合。"""
    link_re = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
    found = 0
    for name, src in _ui_sources().items():
        for label, href in link_re.findall(src):
            found += 1
            assert href.isascii(), (name, href)
            assert not re.search(r"[（）。，、；：]", href), (name, href)
        # 未閉合：](http 後同行無 )
        for line in src.splitlines():
            if "](http" in line:
                assert re.search(r"\]\(https?://[^)\s]+\)", line), (name, line)
    assert found >= 2  # 個股基本面 + 事件研究 MOPS 連結
    from engines.ui_overview_workspace import OFFICIAL_BULLETIN_LINKS
    for _label, url in OFFICIAL_BULLETIN_LINKS:  # 公佈欄 f-string 連結
        assert url.isascii() and not re.search(r"[（）。，、；：\s]", url)


def test_no_bare_url_glued_to_fullwidth_text():
    """裸網址不得緊貼全形標點/中文（autolink 會併入 href，如 %EF%BC%88）。"""
    bare_re = re.compile(r"(?<!\()(?<!<)https?://[A-Za-z0-9./_~%?=&#+-]+(?=[（）。，、；：])")
    for name, src in _ui_sources().items():
        hits = bare_re.findall(src)
        assert not hits, (name, hits)
    stock = (ROOT / "engines/ui_stock_workspace.py").read_text(encoding="utf-8")
    event = (ROOT / "engines/ui_event_workspace.py").read_text(encoding="utf-8")
    assert f"[公開資訊觀測站]({MOPS})" in stock
    assert f"[公開資訊觀測站]({MOPS})" in event
    assert f":{MOPS}" not in stock  # 舊壞寫法：裸網址後接全形說明


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def _payload_for(url):
    if "tpex" in url:
        return {"tables": [{"fields": ["證券代號", "證券名稱", "公告日期",
                                        "注意交易資訊", "公布日期",
                                        "處置起訖時間", "處置措施"],
                             "data": []}]}
    return {"stat": "OK", "fields": ["證券代號", "證券名稱", "日期",
                                      "注意交易資訊", "公布日期",
                                      "處置起迄時間", "處置措施"],
            "data": []}


class _FlakySession:
    """TPEx 首次逾時、重試成功；記錄 headers/timeout。"""

    def __init__(self, fail_tpex_times=1):
        self.fail_tpex_times = fail_tpex_times
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, headers, timeout))
        if "tpex" in url and self.fail_tpex_times > 0:
            self.fail_tpex_times -= 1
            raise requests.exceptions.ReadTimeout("slow")
        return _Resp(_payload_for(url))


def test_tpex_timeout_then_retry_success(tmp_path):
    from engines.notice_disposal import (REQUEST_TIMEOUT, TPEX_HEADERS,
                                         fetch_notice_disposal)
    sess = _FlakySession(fail_tpex_times=1)
    sleeps = []
    out = fetch_notice_disposal(date(2026, 12, 28), session=sess,
                                sleep=sleeps.append, cache_path=str(tmp_path / "c.json"))
    assert out["missing"] == []
    assert sleeps == [1.0]  # 固定間隔重試一次
    tpex_calls = [c for c in sess.calls if "tpex" in c[0]]
    assert len(tpex_calls) == 3  # 注意失敗+重試、處置一次
    for _url, headers, timeout in tpex_calls:
        assert headers["Referer"] == TPEX_HEADERS["Referer"]
        assert timeout == REQUEST_TIMEOUT == (5, 20)


def test_tpex_twice_failure_marks_missing_with_endpoint_and_error(tmp_path):
    from engines.notice_disposal import (TPEX_ATTENTION_URL,
                                         fetch_notice_disposal,
                                         notice_disposal_caption)
    sess = _FlakySession(fail_tpex_times=99)
    out = fetch_notice_disposal(date(2026, 12, 28), session=sess,
                                sleep=lambda s: None, cache_path=str(tmp_path / "c.json"))
    assert len(out["missing"]) == 2  # TPEx注意 + TPEx處置，TWSE 照常
    joined = "、".join(out["missing"])
    assert "TPEx注意" in joined and "TPEx處置" in joined
    assert TPEX_ATTENTION_URL in joined and "ReadTimeout" in joined
    assert "已重試 1 次" in joined
    assert out["source_counts"]["TPEx注意"] is None  # 缺項不以 0 冒充
    assert out["source_counts"]["TWSE注意"] == 0
    assert "ReadTimeout" in notice_disposal_caption(out)


def test_compound_workspace_extracted():
    mod = (ROOT / "engines/ui_compound_workspace.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 94" in mod
    assert "def render_compound_workspace" in mod
    assert 'deps["render_bagger_lab"]' in mod
    assert "實驗功能：長期複利研究" in mod
    assert "ui_compound_workspace" in APP and "min_logic_version=94" in APP
    assert "render_bagger_lab(st)" not in APP  # 渲染已抽離，app 只注入


def test_dashboard_sync_doc_current():
    doc = (ROOT / "docs/DASHBOARD_PROGRAM_SYNC_v2.9.76.md").read_text(encoding="utf-8")
    for kw in ("v2.9.79", "11 個", "籌碼中心", "三頁籤", "公佈欄",
               "MOPS", "MoneyDJ", "EPS (近四季, TTM)", "EPS (累計, YTD",
               "連買連賣", "趨勢強度指數"):
        assert kw in doc, kw
