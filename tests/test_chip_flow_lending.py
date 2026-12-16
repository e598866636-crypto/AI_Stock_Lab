import pandas as pd
from engines.chip_flow_engine import ChipFlowEngine


def test_lending_streaks_from_snapshots(monkeypatch):
    frames = {
        "20261214": pd.DataFrame({"證券代號": ["2330"], "證券名稱": ["台積電"],
                                  "本日借券餘額股(4)=(1)+(2)-(3)": ["1,000"]}),
        "20261215": pd.DataFrame({"證券代號": ["2330"], "證券名稱": ["台積電"],
                                  "本日借券餘額股(4)=(1)+(2)-(3)": ["1,500"]}),
        "20261216": pd.DataFrame({"證券代號": ["2330"], "證券名稱": ["台積電"],
                                  "本日借券餘額股(4)=(1)+(2)-(3)": ["2,100"]}),
    }
    monkeypatch.setattr(ChipFlowEngine, "fetch_securities_lending_single_day",
                        staticmethod(lambda d: frames.get(d, pd.DataFrame())))
    result = ChipFlowEngine.compute_lending_streaks(lookback_days=3)
    assert result["status"] == "ok"
    bal = result["streaks"]["2330"]["lending_balance"]
    assert bal["direction"] == "increasing" and bal["days"] == 2 and bal["change"] == 1100
