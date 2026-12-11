"""Ортақ: DB/конфиг, кэш, CSS, таймер, рейтинг, бүйір панелі, подиум, график."""
from __future__ import annotations

import html
import time

import altair as alt
import pandas as pd
import streamlit as st

from core import game
from core import questions as Q
from core.auth import AuthConfig
from core.db import LocalDB, make_firestore

LETTERS = Q.LETTERS
ASSETS = __import__("pathlib").Path(__file__).resolve().parent.parent / "assets"


def show_asset(name: str, width: int | None = None):
    """assets/ ішіндегі суретті көрсету (файл болмаса — үнсіз өткізеді)."""
    p = ASSETS / name
    if p.exists():
        if width:
            c1, c2, c3 = st.columns([1, 4, 1])
            c2.image(str(p), use_container_width=True)
        else:
            st.image(str(p), use_container_width=True)
OPT_COLORS = ["#e21b3c", "#1368ce", "#d89e00", "#26890c"]  # Quizizz/Kahoot түстері
OPT_ICONS = ["▲", "◆", "●", "■"]


# ---------------- секреттер / DB ----------------
def _secrets() -> dict:
    try:
        return {k: st.secrets[k] for k in st.secrets}
    except Exception:  # secrets.toml жоқ
        return {}


def _service_account(fb) -> tuple[dict | None, str]:
    """(service_account | None, себебі). Кілт: [firebase.service_account] кестесі
    НЕМЕСЕ service_account_json = '''{...}''' (JSON файлдың толық мазмұны)."""
    if not fb:
        return None, "Secrets ішінде [firebase] бөлімі жоқ."
    if fb.get("service_account"):
        return dict(fb["service_account"]), ""
    raw = fb.get("service_account_json")
    if raw is None:
        return None, ("Secrets ішінде service_account_json жоқ — Firebase кілті (JSON файл) қосылмаған. "
                      "[firebase] бөліміне service_account_json = '''...JSON...''' жолын қосыңыз.")
    raw = str(raw).strip()
    if not raw.startswith("{"):
        return None, "service_account_json ішіне JSON кілт файлының мазмұны қойылмаған (бос немесе заглушка)."
    import json
    try:
        sa = json.loads(raw, strict=False)
    except ValueError as e:
        return None, f"service_account_json — JSON қате ({e}). Файлды толық (Ctrl+A) көшіріп қойыңыз."
    if sa.get("type") != "service_account" or "private_key" not in sa:
        return None, "service_account_json — бұл Firebase service account кілті емес."
    return sa, ""


@st.cache_resource(show_spinner=False)
def _init_db_for(sig: str):
    sa, reason = _service_account(_secrets().get("firebase"))
    if sa:
        return make_firestore(sa), ""
    return LocalDB("data/local_db.json"), reason


def _init_db():
    """Secrets өзгерсе (мысалы, кілт кейін қосылса) — қайта қосылады, Reboot қажет емес."""
    import hashlib
    import json
    fb = _secrets().get("firebase") or {}
    sig = hashlib.sha256(json.dumps({k: str(v) for k, v in dict(fb).items()}, sort_keys=True)
                         .encode()).hexdigest()
    return _init_db_for(sig)


def get_db():
    return _init_db()[0]


def _app_url(app: dict) -> str:
    """Сайттың нақты мекенжайы (браузер сұрауынан), болмаса secrets-тегі app.url."""
    try:
        host = st.context.headers.get("host") or ""
        if host and not host.startswith(("localhost", "127.0.0.1")):
            return f"https://{host}"
    except Exception:
        pass
    return app.get("url", "")


def get_cfg() -> dict:
    s = _secrets()
    fb = s.get("firebase") or {}
    app = s.get("app") or {}
    _, reason = _init_db()
    has_sa = not reason
    if not s:
        reason = "Secrets мүлде толтырылмаған."
    return {
        "auth": AuthConfig(
            firebase_api_key=fb.get("web_api_key") if has_sa else None,
            smtp=dict(s.get("smtp") or {}),
            app_name=app.get("name", "Қазақ тілі — Квиз"),
            app_url=_app_url(app),
        ),
        "admin": dict(s.get("admin") or {}),
        "reveal_sec": int(app.get("reveal_seconds", game.REVEAL_SEC)),
        "demo": not has_sa,
        "demo_reason": reason,
        "app_name": app.get("name", "Қазақ тілі — Квиз"),
    }


# ---------------- кэш (барлық сессияларға ортақ → Firestore оқуын үнемдейді) ----------------
@st.cache_data(ttl=1, show_spinner=False)
def state_cached():
    return game.get_state(get_db())


@st.cache_data(ttl=2, show_spinner=False)
def answers_cached(gid: str, qid: str):
    return game.answers_for(get_db(), gid, qid)


@st.cache_data(ttl=600, show_spinner=False)
def board_snapshot(gid: str, idx: int, bucket: str):
    """Рейтинг суреті: әр сұрақтың басында және дұрыс жауап көрсетілгенде жаңарады."""
    return game.leaderboard(get_db(), gid)


@st.cache_data(ttl=3, show_spinner=False)
def board_live(gid: str):
    return game.leaderboard(get_db(), gid)


@st.cache_data(ttl=30, show_spinner=False)
def questions_cached():
    return Q.all_questions(get_db())


@st.cache_data(ttl=30, show_spinner=False)
def stage_titles_cached():
    return Q.stage_titles(get_db())


@st.cache_resource(ttl=3600, show_spinner=False, max_entries=200)
def image_cached(qid: str, ver: int, answer: bool = False):
    return Q.get_image(get_db(), qid, answer)


def question_by_id(qid: str) -> dict:
    for q in questions_cached():
        if q["id"] == qid:
            return q
    q = get_db().get(f"questions/{qid}") or {}
    q["id"] = qid
    return q


def clear_game_caches():
    state_cached.clear()
    answers_cached.clear()
    board_live.clear()


def clear_question_caches():
    questions_cached.clear()
    stage_titles_cached.clear()
    image_cached.clear()


# ---------------- CSS ----------------
def inject_css():
    btn_css = "\n".join(
        f"""[class*="st-key-ans_{i}_"] button, [class*="st-key-ansok_{i}_"] button,
        [class*="st-key-ansno_{i}_"] button, [class*="st-key-ansmy_{i}_"] button {{
        background:{c}!important;color:#fff!important;border:0!important;
        min-height:72px;font-size:1.15rem!important;font-weight:700;border-radius:14px!important;
        box-shadow:0 4px 0 rgba(0,0,0,.25);}}"""
        for i, c in enumerate(OPT_COLORS)) + """
    [class*="st-key-ans"] button p {font-size:1.15rem!important;color:#fff!important;}
    [class*="st-key-ans_"] button:hover {filter:brightness(1.08);}
    [class*="st-key-ansno_"] button {opacity:.3!important;cursor:not-allowed!important;}
    [class*="st-key-ansmy_"] button {opacity:1!important;outline:4px solid #111!important;cursor:not-allowed!important;}
    [class*="st-key-ansok_"] button {opacity:1!important;outline:5px solid #16a34a!important;
      transform:scale(1.02);cursor:not-allowed!important;}
    """
    st.markdown(f"""
<style>
.block-container {{padding-top:4.2rem!important; max-width:1400px;}}
.kq-title {{word-break:break-word;overflow-wrap:anywhere;}}
.stTabs [data-baseweb="tab-list"] {{flex-wrap:wrap;row-gap:.2rem;}}
.kq-title {{font-size:clamp(1.4rem,3.5vw,2.2rem);font-weight:800;margin:0 0 .3rem 0;}}
.kq-sub {{color:#6b7280;margin-bottom:.6rem;}}
.kq-timer {{font-size:clamp(3.5rem,14vw,8rem);font-weight:900;line-height:1;text-align:center;
  font-variant-numeric:tabular-nums;padding:.3rem 0;border-radius:18px;
  background:linear-gradient(135deg,#eef6ff,#f6f1ff);}}
.kq-timer.warn {{color:#e21b3c;background:#fff0f0;animation:kqpulse 1s infinite;}}
@keyframes kqpulse {{50% {{transform:scale(1.03);}}}}
.kq-bar {{height:12px;border-radius:8px;background:#e5e7eb;overflow:hidden;margin:.4rem 0 1rem;}}
.kq-bar > div {{height:100%;background:linear-gradient(90deg,#26890c,#d89e00,#e21b3c);}}
.kq-q {{font-size:clamp(1.25rem,3.2vw,2rem);font-weight:700;background:#fff;border-radius:16px;
  padding:1rem 1.2rem;box-shadow:0 2px 12px rgba(0,0,0,.08);margin-bottom:1rem;color:#111;}}
.kq-chip {{display:inline-block;padding:.2rem .7rem;border-radius:999px;background:#1368ce;color:#fff;
  font-weight:700;font-size:.9rem;margin-right:.4rem;}}
.kq-opt {{border-radius:14px;color:#fff;padding:.9rem 1rem;font-size:clamp(1rem,2.4vw,1.5rem);
  font-weight:700;margin-bottom:.6rem;}}
.kq-opt.dim {{opacity:.35;}}
.kq-lb {{width:100%;border-collapse:collapse;font-size:.95rem;}}
.kq-lb td {{padding:.3rem .4rem;border-bottom:1px solid #eee;}}
.kq-lb tr.me td {{background:#e8f5e9;font-weight:700;}}
.kq-lb td.r {{width:2.2rem;text-align:center;font-weight:800;}}
.kq-lb td.s {{text-align:right;font-weight:800;color:#1368ce;}}
.kq-box {{background:#fff;border-radius:16px;padding:.8rem;box-shadow:0 2px 12px rgba(0,0,0,.08);}}
.kq-box h4 {{margin:.1rem 0 .5rem 0;}}
.kq-ans {{display:flex;flex-wrap:wrap;gap:.35rem;}}
.kq-ans span {{background:#f1f5f9;border-radius:999px;padding:.2rem .65rem;font-size:.9rem;}}
.kq-ans span.ok {{background:#dcfce7;}} .kq-ans span.bad {{background:#fee2e2;}}
.kq-side-q {{border-radius:8px;padding:.3rem .5rem;margin:.18rem 0;color:#fff;font-size:.86rem;}}
.kq-side-q.done {{background:#e53935;}} .kq-side-q.pending {{background:#1e88e5;}}
.kq-side-q.current {{background:#43a047;font-weight:800;box-shadow:0 0 0 3px #a5d6a7;}}
.kq-podium {{display:flex;justify-content:center;align-items:flex-end;gap:.6rem;margin:1rem 0;}}
.kq-podium .p {{flex:1;max-width:220px;text-align:center;}}
.kq-podium .blk {{border-radius:12px 12px 0 0;color:#fff;font-weight:900;font-size:2rem;
  display:flex;align-items:flex-start;justify-content:center;padding-top:.4rem;}}
.kq-podium .name {{font-weight:700;margin:.3rem 0;word-break:break-word;}}
.kq-correct {{background:#16a34a;color:#fff;border-radius:16px;padding:1rem 1.2rem;
  font-size:clamp(1.3rem,3.6vw,2.4rem);line-height:1.25;margin-bottom:1rem;
  box-shadow:0 4px 18px rgba(22,163,74,.35);}}
.kq-big {{font-size:clamp(2rem,8vw,4.5rem);font-weight:900;text-align:center;}}
{btn_css}
@media (max-width: 768px) {{
  .block-container {{padding:4.5rem .7rem 3rem .7rem!important;}}
  .kq-title {{font-size:1.35rem;line-height:1.3;}}
  .kq-sub {{font-size:.9rem;}}
  .kq-chip {{font-size:.8rem;margin-bottom:.3rem;}}
  .stTabs [data-baseweb="tab"] {{padding:.3rem .5rem;font-size:.9rem;}}
  .kq-timer {{font-size:clamp(3rem,22vw,5rem);}}
  .kq-q {{padding:.7rem .8rem;}}
  .kq-podium .blk {{font-size:1.4rem;}}
  .kq-podium .name {{font-size:.85rem;}}
  [class*="st-key-ans"] button {{min-height:60px;}}
}}
</style>""", unsafe_allow_html=True)


# ---------------- элементтер ----------------
def timer_html(remaining: float, total: float, label: str = "") -> str:
    sec = max(0, int(remaining + 0.999))
    pct = 0 if total <= 0 else max(0.0, min(100.0, remaining / total * 100))
    warn = " warn" if sec <= 5 else ""
    lab = f"<div style='text-align:center;color:#6b7280'>{html.escape(label)}</div>" if label else ""
    return (f"{lab}<div class='kq-timer{warn}'>⏱ {sec}</div>"
            f"<div class='kq-bar'><div style='width:{pct:.1f}%'></div></div>")


def leaderboard_html(board: list[dict], me: str | None = None, title: str = "🏆 Топ-10 рейтинг") -> str:
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    rows = "".join(
        f"<tr class='{'me' if p.get('uid') == me else ''}'><td class='r'>{medals.get(p['rank'], p['rank'])}</td>"
        f"<td>{html.escape(p.get('full_name', ''))}</td><td class='s'>{p.get('score', 0)}</td></tr>"
        for p in board[:10])
    if not rows:
        rows = "<tr><td>Әзірге ұпай жоқ</td></tr>"
    extra = ""
    if me:
        mine = next((p for p in board if p.get("uid") == me), None)
        if mine and mine["rank"] > 10:
            extra = (f"<div style='margin-top:.4rem;font-weight:700'>Сіз: {mine['rank']}-орын · "
                     f"{mine.get('score', 0)} балл</div>")
    return f"<div class='kq-box'><h4>{title}</h4><table class='kq-lb'>{rows}</table>{extra}</div>"


def answerers_html(answers: list[dict], reveal: bool) -> str:
    if not answers:
        return "<div class='kq-box'><h4>✍️ Жауап бергендер</h4><i>Әзірге ешкім жауап бермеді</i></div>"
    items = []
    for i, a in enumerate(answers, start=1):
        cls, mark = "", ""
        if reveal:
            cls = "ok" if a.get("correct") else "bad"
            mark = (" ✅" if a.get("correct") else " ❌") + (" ⚡+1" if a.get("bonus") else "")
        items.append(f"<span class='{cls}'>{i}. {html.escape(a.get('full_name', ''))}{mark}</span>")
    return (f"<div class='kq-box'><h4>✍️ Жауап бергендер ({len(answers)})</h4>"
            f"<div class='kq-ans'>{''.join(items)}</div></div>")


def podium_html(board: list[dict]) -> str:
    spots = {1: ("🥇", "#f5b301", 170), 2: ("🥈", "#9aa5b1", 125), 3: ("🥉", "#cd7f32", 95)}
    cells = []
    for rank in (2, 1, 3):
        p = next((x for x in board if x["rank"] == rank), None)
        medal, color, h = spots[rank]
        name = html.escape(p["full_name"]) if p else "—"
        score = f"{p.get('score', 0)} балл" if p else ""
        cells.append(f"<div class='p'><div style='font-size:2.2rem'>{medal}</div>"
                     f"<div class='name'>{name}</div><div>{score}</div>"
                     f"<div class='blk' style='height:{h}px;background:{color}'>{rank}</div></div>")
    return f"<div class='kq-podium'>{''.join(cells)}</div>"


def score_chart(board: list[dict]):
    if not board:
        return None
    df = pd.DataFrame([{"ФИО": p["full_name"], "Балл": p.get("score", 0), "Орын": p["rank"],
                        "Топ": "🥇 1" if p["rank"] == 1 else "🥈 2" if p["rank"] == 2
                        else "🥉 3" if p["rank"] == 3 else "Басқалар"} for p in board])
    color = alt.Color("Топ:N", scale=alt.Scale(domain=["🥇 1", "🥈 2", "🥉 3", "Басқалар"],
                                               range=["#f5b301", "#9aa5b1", "#cd7f32", "#1e88e5"]),
                      legend=None)
    base = alt.Chart(df).encode(
        y=alt.Y("ФИО:N", sort=alt.EncodingSortField("Орын", order="ascending"), title=None,
                axis=alt.Axis(labelLimit=180)),
        x=alt.X("Балл:Q", title="Балл"),
    )
    bars = base.mark_bar(cornerRadiusEnd=6).encode(color=color, tooltip=["Орын", "ФИО", "Балл"])
    text = base.mark_text(align="left", dx=4, fontWeight="bold").encode(text="Балл:Q")
    return (bars + text).properties(height=max(160, 30 * len(df)))


def results_block(board: list[dict], me: str | None = None):
    st.markdown("<div class='kq-big'>🏁 Ойын аяқталды!</div>", unsafe_allow_html=True)
    st.markdown(podium_html(board), unsafe_allow_html=True)
    c1, c2 = st.columns([1, 1.3])
    with c1:
        st.markdown(leaderboard_html(board, me, "🏆 Топ-10"), unsafe_allow_html=True)
    with c2:
        ch = score_chart(board)
        if ch is not None:
            st.markdown("#### 📊 Баллдар графигі")
            st.altair_chart(ch, use_container_width=True)
    if me:
        mine = next((p for p in board if p.get("uid") == me), None)
        if mine:
            st.success(f"Сіздің нәтижеңіз: **{mine['rank']}-орын** · {mine.get('score', 0)} балл · "
                       f"дұрыс жауап: {mine.get('correct', 0)} · бонус: {mine.get('bonus', 0)}")


# ---------------- бүйір панелі: кезеңдер мен сұрақтар ----------------
def sidebar_progress(show_text: bool, every: int = 3):
    @st.fragment(run_every=every)
    def _frag():
        state = state_cached()
        now = time.time()
        titles = stage_titles_cached()
        if state and state.get("status") in ("running", "finished", "lobby"):
            seq = state["sequence"]
            meta = state["qmeta"]
            items = [(qid, meta[qid]["stage"]) for qid in seq]
        else:
            items = [(q["id"], q["stage"]) for q in questions_cached()]
        st.markdown("### 📚 Кезеңдер")
        st.caption("🔴 өтті · 🟢 қазір · 🔵 алда")
        cur_stage = None
        statuses = {}
        for qid, s in items:
            stt = game.question_status(state, qid, now)
            statuses[qid] = stt
            if stt == "current":
                cur_stage = s
        if cur_stage is None and state and state.get("status") == "running":
            cur_stage = state["qmeta"][state["sequence"][state["idx"]]]["stage"]
        for s in range(1, Q.STAGES + 1):
            sq = [qid for qid, st_ in items if st_ == s]
            done = sum(statuses[q] == "done" for q in sq)
            icon = "🟢" if s == cur_stage else ("🔴" if sq and done == len(sq) else "🔵")
            label = f"{icon} {titles[s]} ({done}/{len(sq)})" + (" · қаралуда" if s == cur_stage else "")
            with st.expander(label, expanded=(s == cur_stage)):
                if not sq:
                    st.caption("Сұрақ жоқ")
                for n, qid in enumerate(sq, start=1):
                    stt = statuses[qid]
                    txt = ""
                    if show_text or stt != "pending":
                        t = question_by_id(qid).get("text", "")
                        txt = " — " + html.escape(t[:38] + ("…" if len(t) > 38 else ""))
                    mark = "▶ қаралуда: " if stt == "current" else ""
                    st.markdown(f"<div class='kq-side-q {stt}'>{mark}{n}-сұрақ{txt}</div>",
                                unsafe_allow_html=True)

    _frag()
