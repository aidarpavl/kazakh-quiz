"""Әкімші панелі: сұрақтар, ойынды басқару, нәтижелер, қатысушылар."""
from __future__ import annotations

import io
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from core import game
from core import questions as Q
from ui import common as C

TZ = timezone(timedelta(hours=5))


def _dt(ts) -> str:
    return datetime.fromtimestamp(ts, TZ).strftime("%d.%m.%Y %H:%M") if ts else ""


# ================= СҰРАҚТАР =================
def _editor(stage: int, q: dict | None, prefix: str):
    db = C.get_db()
    k = lambda n: f"{prefix}_{n}"  # noqa: E731
    text = st.text_area("Сұрақ мәтіні*", value=(q or {}).get("text", ""), key=k("text"), height=90)
    opts = list((q or {}).get("options", [])) + [""] * 4
    c = st.columns(2)
    vals = [c[i % 2].text_input(f"{Q.LETTERS[i]} нұсқасы" + ("*" if i < 2 else ""), value=opts[i], key=k(f"o{i}"))
            for i in range(4)]
    correct = st.radio("Дұрыс жауап*", Q.LETTERS, index=int((q or {}).get("correct", 0)),
                       horizontal=True, key=k("corr"))
    c1, c2, c3 = st.columns(3)
    t = c1.number_input("⏱ Уақыт (сек)", 5, 300, int((q or {}).get("time_sec", Q.DEFAULT_TIME)), step=5,
                        key=k("time"))
    p = c2.number_input("⭐ Балл", 1, 100, int((q or {}).get("points", Q.DEFAULT_POINTS)), key=k("pts"))
    default_order = (q or {}).get("order") or len(Q.stage_questions(db, stage)) + 1
    order = c3.number_input("Реті", 1, Q.MAX_PER_STAGE, min(int(default_order), Q.MAX_PER_STAGE), key=k("ord"))
    has_img = st.checkbox("📷 Сурет (керек болмаса — белгіні алып тастаңыз)",
                          value=bool((q or {}).get("has_image", True)), key=k("hasimg"))
    upload = None
    if has_img:
        if q and q.get("has_image") and q.get("img_ver"):
            im = C.image_cached(q["id"], int(q["img_ver"]))
            if im:
                st.image(im[0], width=220, caption="Қазіргі сурет")
        upload = st.file_uploader("🖼 Сурет жүктеу", type=["png", "jpg", "jpeg", "webp", "gif"], key=k("img"))
    has_ans_img = st.checkbox("✅📷 Дұрыс жауаппен бірге сурет көрсету (уақыт біткенде шығады)",
                              value=bool((q or {}).get("has_answer_image", False)), key=k("hasans"))
    ans_upload = None
    if has_ans_img:
        if q and q.get("has_answer_image") and q.get("ans_img_ver"):
            im = C.image_cached(q["id"], int(q["ans_img_ver"]), True)
            if im:
                st.image(im[0], width=220, caption="Дұрыс жауап суреті")
        ans_upload = st.file_uploader("🖼 Дұрыс жауап суретін жүктеу", type=["png", "jpg", "jpeg", "webp", "gif"],
                                      key=k("ansimg"))
    if st.button("💾 Сақтау", type="primary", key=k("save"), use_container_width=True):
        letters_filled = [v.strip() for v in vals]
        idx = Q.LETTERS.index(correct)
        if idx < len(letters_filled) and not letters_filled[idx]:
            st.error("Дұрыс жауап ретінде бос нұсқа таңдалған.")
            return
        data = {"stage": stage, "order": int(order), "text": text.strip(), "options": vals,
                "correct": idx, "time_sec": int(t), "points": int(p), "has_image": has_img,
                "has_answer_image": has_ans_img}
        try:
            Q.save_question(db, data, qid=q["id"] if q else None,
                            image_bytes=upload.getvalue() if upload else None,
                            answer_image_bytes=ans_upload.getvalue() if ans_upload else None)
            if has_img and not upload and not (q and q.get("img_ver")):
                st.session_state.flash = "Сақталды. Сурет жүктелмегендіктен, сұрақ суретсіз сақталды."
            else:
                st.session_state.flash = "✅ Сақталды"
            if not q:
                st.session_state[f"nonce_{stage}"] = st.session_state.get(f"nonce_{stage}", 0) + 1
            C.clear_question_caches()
            st.rerun()
        except ValueError as e:
            st.error(str(e))


def page_questions():
    db = C.get_db()
    st.markdown("<div class='kq-title'>📝 Сұрақтар</div>", unsafe_allow_html=True)
    if msg := st.session_state.pop("flash", None):
        st.toast(msg)
    state = C.state_cached()
    if state and state.get("status") == "running":
        st.warning("Ойын жүріп жатыр. Өзгерістер келесі ойында толық қолданылады.")
    titles = C.stage_titles_cached()
    st.download_button("⬇️ Excel шаблонын жүктеу", Q.template_bytes(), "kazakh_quiz_template.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    tabs = st.tabs([f"{titles[s]} ({len(Q.stage_questions(db, s))}/{Q.MAX_PER_STAGE})"
                    for s in range(1, Q.STAGES + 1)])
    for s, tab in zip(range(1, Q.STAGES + 1), tabs):
        with tab:
            with st.expander("✏️ Кезең атауы"):
                nt = st.text_input("Атауы", value=titles[s], key=f"title_{s}")
                if st.button("Сақтау", key=f"title_save_{s}"):
                    Q.set_stage_title(db, s, nt)
                    C.clear_question_caches()
                    st.rerun()
            qs = Q.stage_questions(db, s)
            for n, q in enumerate(qs, start=1):
                head = (f"{n}. {q['text'][:70]}  ·  ⏱{q['time_sec']}с  ·  ⭐{q['points']}"
                        + ("  ·  📷" if q.get("has_image") else "")
                        + ("  ·  ✅📷" if q.get("has_answer_image") else ""))
                with st.expander(head):
                    _editor(s, q, f"e_{q['id']}")
                    if st.button("🗑 Өшіру", key=f"del_{q['id']}"):
                        Q.delete_question(db, q["id"])
                        C.clear_question_caches()
                        st.rerun()
            if len(qs) < Q.MAX_PER_STAGE:
                with st.expander("➕ Жаңа сұрақ қосу (қолмен)", expanded=not qs):
                    _editor(s, None, f"new_{s}_{st.session_state.get(f'nonce_{s}', 0)}")
            else:
                st.info(f"Бұл кезеңде {Q.MAX_PER_STAGE} сұрақ толық.")

            with st.expander("📥 Excel файлынан жүктеу (осы кезеңге)"):
                up = st.file_uploader("Excel (.xlsx)", type=["xlsx"], key=f"xl_{s}")
                mode = st.radio("Режим", ["Қосу", "Ауыстыру (бұрынғы сұрақтарды өшіреді)"],
                                key=f"xlm_{s}", horizontal=True)
                if up:
                    items, errs = Q.parse_excel(io.BytesIO(up.getvalue()), s)
                    for e in errs:
                        st.error(e)
                    if items:
                        st.dataframe(pd.DataFrame([{
                            "Сұрақ": i["text"], **{Q.LETTERS[j]: o for j, o in enumerate(i["options"])},
                            "Дұрыс": Q.LETTERS[i["correct"]], "Уақыт": i["time_sec"], "Балл": i["points"]}
                            for i in items]), use_container_width=True, hide_index=True)
                        if st.button(f"✅ {len(items)} сұрақты импорттау", key=f"xlgo_{s}", type="primary"):
                            try:
                                n = Q.import_questions(db, s, items, replace=mode.startswith("Ауыстыру"))
                                st.session_state.flash = f"{n} сұрақ импортталды"
                                C.clear_question_caches()
                                st.rerun()
                            except ValueError as e:
                                st.error(str(e))


# ================= ОЙЫНДЫ БАСҚАРУ =================
def control_buttons(qs: list | None, prefix: str, compact: bool = False):
    """Басқару батырмалары. Фрагмент: кезең біткенде «Кезеңді бастау» батырмасы өзі шығады."""

    @st.fragment(run_every=2)
    def _buttons():
        db = C.get_db()
        state = game.get_state(db)
        status = (state or {}).get("status")
        c1, c2, c3, c4 = st.columns(4)
        if status in (None, "finished") and not compact:
            title = st.text_input("Ойын атауы", value=f"Қазақ тілі — {datetime.now(TZ):%d.%m.%Y}",
                                  key=f"{prefix}_title")
            if c1.button("🚪 Жаңа ойын (лобби) ашу", type="primary", use_container_width=True,
                         disabled=not qs, key=f"{prefix}_open"):
                game.open_lobby(db, qs, title)
                C.clear_game_caches()
                st.rerun()
        if status in ("lobby", "stage_break"):
            titles = C.stage_titles_cached()
            i = state["idx"] if status == "stage_break" else 0
            nxt_stage = state["qmeta"][state["sequence"][i]]["stage"]
            if c1.button(f"▶️ {titles[nxt_stage]} — кезеңді бастау", type="primary",
                         use_container_width=True, key=f"{prefix}_start"):
                game.start_stage(db)
                C.clear_game_caches()
                st.rerun()
        if status == "running":
            if c2.button("⏭ Келесі сұрақ", use_container_width=True, key=f"{prefix}_next"):
                game.advance(db, force=True)
                C.clear_game_caches()
                st.rerun()
        if status in ("running", "lobby", "stage_break") and not compact:
            if c3.button("🏁 Аяқтау", use_container_width=True, key=f"{prefix}_fin"):
                game.finish_now(db)
                C.clear_game_caches()
                st.rerun()
        if status and not compact:
            if c4.button("🧹 Экранды тазалау", use_container_width=True, key=f"{prefix}_clr",
                         help="Ағымдағы ойынды экраннан алып тастайды (нәтижелер сақталады)"):
                if status in ("running", "stage_break"):
                    game.finish_now(db)
                game.clear_current(db)
                C.clear_game_caches()
                st.rerun()

    _buttons()


def page_control():
    db = C.get_db()
    st.markdown("<div class='kq-title'>🎛 Ойынды басқару</div>", unsafe_allow_html=True)
    qs = Q.all_questions(db)
    per = {s: sum(q["stage"] == s for q in qs) for s in range(1, Q.STAGES + 1)}
    st.caption("Сұрақтар: " + " · ".join(f"{s}-кезең: {n}" for s, n in per.items())
               + f" · барлығы {len(qs)}")
    control_buttons(qs, "ctl")

    @st.fragment(run_every=2)
    def _status():
        stt = C.state_cached()
        if game.tick(db, stt, time.time(), C.get_cfg()["reveal_sec"]):
            C.clear_game_caches()
            stt = C.state_cached()
        if not stt:
            st.info("Ағымдағы ойын жоқ. «Жаңа ойын ашу» батырмасын басыңыз, "
                    "сосын «🖥 Үлкен экран» бетін проекторға шығарыңыз.")
            C.show_asset("kezen_1_2.jpg", width=640)
            return
        ph = game.compute_phase(stt, time.time(), C.get_cfg()["reveal_sec"])
        names = {"lobby": "Лобби — қатысушылар қосылып жатыр", "get_ready": "Дайындық",
                 "stage_break": "Кезең аяқталды — келесі кезеңді бастаңыз",
                 "question": "Сұрақ жүріп жатыр", "reveal": "Дұрыс жауап көрсетілуде",
                 "advance": "Келесі сұраққа өтуде", "finished": "Аяқталды"}
        board = C.board_live(stt["gid"])
        m1, m2, m3 = st.columns(3)
        m1.metric("Күйі", names.get(ph["phase"], ph["phase"]))
        m2.metric("Сұрақ", f"{ph.get('idx', -1) + 1} / {len(stt['sequence'])}" if "idx" in ph else "—")
        m3.metric("Қатысушылар", len(board))
        st.markdown(C.leaderboard_html(board), unsafe_allow_html=True)

    _status()


# ================= НӘТИЖЕЛЕР =================
def page_results():
    db = C.get_db()
    st.markdown("<div class='kq-title'>🏆 Нәтижелер</div>", unsafe_allow_html=True)
    games = game.list_games(db)
    if not games:
        st.info("Әзірге ойын болған жоқ.")
        return
    labels = {g["gid"]: f"{g.get('title', g['gid'])} · {_dt(g.get('created_at'))} · {g.get('status', '')}"
              for g in games}
    gid = st.selectbox("Ойынды таңдаңыз", list(labels), format_func=labels.get)
    board = game.leaderboard(db, gid)
    if not board:
        st.info("Бұл ойында қатысушылар жоқ.")
    else:
        C.results_block(board)
        st.markdown("#### Барлық қатысушылар")
        st.dataframe(pd.DataFrame([{
            "Орын": p["rank"], "ФИО": p.get("full_name"), "Рөлі": p.get("role"), "Балл": p.get("score", 0),
            "Дұрыс": p.get("correct", 0), "Бонус": p.get("bonus", 0), "Уақыт (сек)": p.get("total_time", 0)}
            for p in board]), use_container_width=True, hide_index=True)
    qmap = {q["id"]: q for q in Q.all_questions(db)}
    st.download_button("⬇️ Нәтижелерді Excel-ге жүктеу", game.export_excel(db, gid, qmap),
                       f"natizheler_{gid}.xlsx", type="primary",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    with st.expander("⚙️ Қосымша"):
        if st.button("🔄 Орындарды қайта есептеу"):
            game.finalize(db, gid)
            st.success("Қайта есептелді")
        if hasattr(db, "clear") and st.button("♻️ Firebase-тен қайта оқу (кэшті тазалау)",
                                             help="Firebase Console-да деректерді қолмен өзгертсеңіз ғана керек"):
            db.clear()
            C.clear_game_caches()
            C.clear_question_caches()
            st.success("Кэш тазаланды")


# ================= ҚАТЫСУШЫЛАР =================
def page_users():
    db = C.get_db()
    st.markdown("<div class='kq-title'>👥 Тіркелген қатысушылар</div>", unsafe_allow_html=True)
    users = [d for _, d in db.list("users")]
    if not users:
        st.info("Әзірге ешкім тіркелмеген.")
        return
    df = pd.DataFrame([{"ФИО": u.get("full_name"), "Логин": u.get("login"), "E-mail": u.get("email"),
                        "Рөлі": u.get("role"), "Тіркелген": _dt(u.get("created_at")),
                        "Соңғы кіру": _dt(u.get("last_login"))} for u in users]).sort_values("ФИО")
    st.metric("Барлығы", len(df))
    st.dataframe(df, use_container_width=True, hide_index=True)
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    st.download_button("⬇️ Excel", buf.getvalue(), "qatysushylar.xlsx")
