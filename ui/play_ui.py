"""Ойын экраны: қатысушы (телефон) және үлкен экран (проектор)."""
from __future__ import annotations

import html
import time

import streamlit as st
import streamlit.components.v1 as components

from core import game
from ui import common as C


def _header(ph: dict, titles: dict):
    meta = ph["meta"]
    st.markdown(
        f"<span class='kq-chip'>{html.escape(titles[meta['stage']])}</span>"
        f"<span class='kq-chip' style='background:#6d28d9'>{ph['idx'] + 1} / {ph['total']}</span>"
        f"<span class='kq-chip' style='background:#26890c'>{meta['points']} балл</span>",
        unsafe_allow_html=True)


def _lock_buttons_js(remaining: float):
    """Уақыт біткен сәтте жауап батырмаларын браузерде бірден бұғаттау
    (сервер жаңартуы 1 с кешігуі мүмкін; кеш жауапты сервер бәрібір қабылдамайды)."""
    ms = max(0, int(remaining * 1000))
    components.html(
        "<script>(function(){try{const d=window.parent.document;"
        "const lock=()=>d.querySelectorAll('[class*=\"st-key-ans_\"] button').forEach(b=>{"
        "b.disabled=true;b.style.opacity='.35';b.style.pointerEvents='none';});"
        f"setTimeout(lock,{ms});}}catch(e){{}}}})();</script>",
        height=0)


def _correct_banner(q: dict, ph: dict):
    """Уақыт біткенде: үлкен «Дұрыс жауап» + (болса) дұрыс жауап суреті."""
    c = ph["meta"]["correct"]
    opts = q.get("options", [])
    txt = f"{C.LETTERS[c]}) {opts[c]}" if c < len(opts) else C.LETTERS[c]
    banner = (f"<div class='kq-correct'>✅ Дұрыс жауап:<br><b>{html.escape(txt)}</b></div>")
    ans_img = None
    if q.get("has_answer_image"):
        ans_img = C.image_cached(q["id"], int(q.get("ans_img_ver", 0)), True)
    if ans_img:
        left, right = st.columns([2, 3], gap="medium")
        left.markdown(banner, unsafe_allow_html=True)
        right.image(ans_img[0], use_container_width=True, caption="Дұрыс жауап")
    else:
        st.markdown(banner, unsafe_allow_html=True)


def _question_body(q: dict, ph: dict, mode: str, user: dict | None, state: dict):
    """Сұрақ мәтіні + сурет оң жақта + жауап нұсқалары."""
    img = C.image_cached(q["id"], int(q.get("img_ver", 0))) if q.get("has_image") else None
    qhtml = f"<div class='kq-q'>{html.escape(q.get('text', ''))}</div>"
    if img:
        left, right = st.columns([3, 2], gap="medium")
        left.markdown(qhtml, unsafe_allow_html=True)
        right.image(img[0], use_container_width=True)
    else:
        st.markdown(qhtml, unsafe_allow_html=True)
    reveal = ph["phase"] in ("reveal", "advance")
    correct = ph["meta"]["correct"]
    opts = q.get("options", [])
    qid = q["id"]
    if reveal:
        _correct_banner(q, ph)

    key = (state["gid"], qid)
    my = st.session_state.setdefault("my_answers", {}).get(key)
    cols = st.columns(2)
    if mode == "player":
        active = not reveal and my is None and ph["phase"] == "question" and ph.get("remaining", 0) > 0
        for i, o in enumerate(opts):
            chosen = my is not None and my.get("choice") == i
            if active:
                k, icon = f"ans_{i}_{qid}", C.OPT_ICONS[i]
            elif reveal:
                k = f"ansok_{i}_{qid}" if i == correct else f"ansno_{i}_{qid}"
                icon = "✅" if i == correct else "🔒"
            else:
                k, icon = (f"ansmy_{i}_{qid}", "👉") if chosen else (f"ansno_{i}_{qid}", "🔒")
            label = f"{icon}  {C.LETTERS[i]}) {o}" + ("  ← сіз" if chosen and reveal else "")
            with cols[i % 2]:
                clicked = st.button(label, key=k, use_container_width=True, disabled=not active)
            if active and clicked:
                res = game.submit_answer(C.get_db(), state, user, qid, i)
                res["choice"] = i
                st.session_state["my_answers"][key] = res
                C.answers_cached.clear()
                st.rerun(scope="fragment")
        if active:
            _lock_buttons_js(ph["remaining"])
        if my is not None:
            if not my.get("ok"):
                st.warning(my.get("msg"))
            elif reveal:
                (st.success if my["correct"] else st.error)(
                    f"{my['msg']}  ·  +{my['points'] + my['bonus']} балл")
            else:
                st.info("✅ Жауабыңыз қабылданды! Нәтижені күтіңіз…")
        elif reveal:
            st.warning("⌛ Уақыт бітті — жауап батырмалары бұғатталды.")
    else:
        for i, o in enumerate(opts):
            dim = reveal and i != correct
            mark = " ✅" if reveal and i == correct else ""
            with cols[i % 2]:
                st.markdown(
                    f"<div class='kq-opt{' dim' if dim else ''}' style='background:{C.OPT_COLORS[i]}'>"
                    f"{C.OPT_ICONS[i]} {C.LETTERS[i]}) {html.escape(o)}{mark}</div>",
                    unsafe_allow_html=True)


def render(mode: str, user: dict | None = None):
    """mode: 'player' | 'screen'"""
    cfg = C.get_cfg()
    reveal_sec = cfg["reveal_sec"]

    # Телефондар 2 с сайын, үлкен экран 1 с сайын жаңарады (сервер жүктемесін азайту).
    # Жауап батырмалары браузерде дәл уақытта бұғатталады (_lock_buttons_js).
    @st.fragment(run_every=1 if mode == "screen" else 2)
    def _live():
        db = C.get_db()
        state = C.state_cached()
        now = time.time()
        if game.tick(db, state, now, reveal_sec):
            C.clear_game_caches()
            state = C.state_cached()
            now = time.time()
        ph = game.compute_phase(state, now, reveal_sec)
        titles = C.stage_titles_cached()

        if ph["phase"] == "idle":
            st.markdown("<div class='kq-big'>⏳</div>", unsafe_allow_html=True)
            st.info("Ойын әлі ашылмаған. Әкімші ойынды бастағанда экран өзі жаңарады.")
            if mode == "screen":
                C.show_asset("barlyk_kezender.jpg", width=640)
            return

        gid = state["gid"]
        if mode == "player" and user and ph["phase"] != "finished":
            joined = st.session_state.setdefault("joined", set())
            if gid not in joined:
                game.join(db, gid, user)
                joined.add(gid)

        if ph["phase"] == "lobby":
            st.markdown(f"<div class='kq-title'>🎮 {html.escape(state.get('title', ''))}</div>",
                        unsafe_allow_html=True)
            st.markdown("<div class='kq-big'>Күтеміз…</div>", unsafe_allow_html=True)
            board = C.board_live(gid)
            st.markdown(f"**Қосылғандар: {len(board)}**")
            st.markdown("<div class='kq-ans'>" + "".join(
                f"<span>{html.escape(p['full_name'])}</span>" for p in board) + "</div>",
                unsafe_allow_html=True)
            if mode == "player":
                st.success("Сіз ойынға қосылдыңыз! Әкімші 1-кезеңді бастағанша күтіңіз.")
            return

        if ph["phase"] == "stage_break":
            done, nxt = ph["done_stage"], ph["next_stage"]
            st.markdown(f"<div class='kq-big'>🎉 {html.escape(titles.get(done, ''))} аяқталды!</div>",
                        unsafe_allow_html=True)
            st.info(f"Келесі: **{titles[nxt]}**. Әкімші «▶️ Кезеңді бастау» батырмасын басқанда басталады.")
            board = C.board_live(gid)
            c1, c2 = st.columns([1, 1.3])
            c1.markdown(C.leaderboard_html(board, user["uid"] if user else None), unsafe_allow_html=True)
            ch = C.score_chart(board[:10])
            if ch is not None:
                c2.altair_chart(ch, use_container_width=True)
            return

        if ph["phase"] == "finished":
            C.results_block(C.board_live(gid), user["uid"] if user else None)
            return

        if ph["phase"] == "get_ready":
            st.markdown("<div class='kq-big'>Дайындал! 🚀</div>", unsafe_allow_html=True)
            st.markdown(C.timer_html(ph["remaining"], game.GET_READY_SEC), unsafe_allow_html=True)
            return

        # question / reveal / advance
        q = C.question_by_id(ph["qid"])
        reveal = ph["phase"] in ("reveal", "advance")
        bucket = "r" if reveal else "q"
        main, side = st.columns([3, 1.15], gap="medium")
        with main:
            _header(ph, titles)
            if reveal:
                st.markdown(C.timer_html(ph["remaining"], ph["reveal_sec"], "⏹ Уақыт бітті · келесі сұраққа дейін"),
                            unsafe_allow_html=True)
            else:
                st.markdown(C.timer_html(ph["remaining"], ph["meta"]["time_sec"]), unsafe_allow_html=True)
            _question_body(q, ph, mode, user, state)
            answers = C.answers_cached(gid, ph["qid"])
            st.markdown(C.answerers_html(answers, reveal), unsafe_allow_html=True)
        with side:
            board = C.board_snapshot(gid, ph["idx"], bucket)
            st.markdown(C.leaderboard_html(board, user["uid"] if user else None), unsafe_allow_html=True)
            if mode == "screen":
                n_players = len(C.board_live(gid))
                st.metric("Жауап берді", f"{len(answers)} / {n_players}")

    _live()
