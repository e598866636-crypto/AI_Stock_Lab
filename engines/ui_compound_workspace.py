"""engines/ui_compound_workspace.py — 長期複利研究（實驗）工作區渲染
（v2.9.79 app.py 拆分第十步）。

自 app.py 抽離，行為不變：實驗警示 + research.bagger_lab_ui 的
render_bagger_lab。st 與相依物件由呼叫端注入（deps dict），避免頂層
import 新名稱在 Streamlit Cloud 熱重載舊模組時 ImportError。
"""

LOGIC_VERSION = 94


def render_compound_workspace(st, *, deps) -> None:
    render_bagger_lab = deps["render_bagger_lab"]
    st.warning("🧪 實驗功能：長期複利研究為研究框架，情境與分數未經樣本外驗證，不構成選股訊號或報酬承諾；請以已核對財報與明確假設判讀。")
    render_bagger_lab(st)
