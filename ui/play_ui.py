"""Ойын экраны: қатысушы (телефон) және үлкен экран (проектор)."""
from __future__ import annotations

import html
import time

import streamlit as st

from core import game
from ui import common as C


def _header(ph: dict, titles: dict):
    meta = ph["meta"]
    st.markdown(
        f"<span class='kq-chip'>{html.escape(titles[meta['stage']])}</span>"
        f"<span class='kq-chip' style='background:#6d28d9'>{ph['idx'] + 1} / {ph['total']}</span>"
        f"<span class='kq-chip' style='background:#26890c'>{meta['points']} балл</span>",
        unsafe_allow_html=True)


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
    with st.container():
        key = (state["gid"], q["id"])
        my = st.session_state.setdefault("my_answers", {}).get(key)
        if mode == "player" and not reveal and my is None:
            cols = st.columns(2)
            for i, o in enumerate(opts):
                with cols[i % 2]:
                    if st.button(f"{C.OPT_ICONS[i]}  {C.LETTERS[i]}) {o}", key=f"ans_{i}",
                                 use_container_width=True):
                        res = game.submit_answer(C.get_db(), state, user, q["id"], i)
                        res["choice"] = i
                        st.session_state["my_answers"][key] = res
                        C.answers_cached.clear()
                        st.rerun(scope="fragment")
        else:
            cols = st.columns(2)
            for i, o in enumerate(opts):
                dim = reveal and i != correct
                chosen = my is not None and my.get("choice") == i
                mark = " ✅" if reveal and i == correct else ""
                mark += "  ← сіздің жауабыңыз" if chosen else ""
                with cols[i % 2]:
                    st.markdown(
                        f"<div class='kq-opt{' dim' if dim else ''}' style='background:{C.OPT_COLORS[i]}'>"
                        f"{C.OPT_ICONS[i]} {C.LETTERS[i]}) {html.escape(o)}{mark}</div>",
                        unsafe_allow_html=True)
        if mode == "player" and my is not None:
            if not my.get("ok"):
                st.warning(my.get("msg"))
            elif reveal:
                (st.success if my["correct"] else st.error)(
                    f"{my['msg']}  ·  +{my['points'] + my['bonus']} балл")
            else:
                st.info("✅ Жауабыңыз қабылданды! Нәтижені күтіңіз…")
        elif mode == "player" and reveal:
            st.warning("⌛ Уақыт бітті — жауап берілмеді.")


def render(mode: str, user: dict | None = None):
    """mode: 'player' | 'screen'"""
    cfg = C.get_cfg()
    reveal_sec = cfg["reveal_sec"]

    @st.fragment(run_every=1)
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
                st.success("Сіз ойынға қосылдыңыз! Әкімші бастағанша күтіңіз.")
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
                st.markdown(C.timer_html(ph["remaining"], reveal_sec, "Дұрыс жауап · келесі сұраққа дейін"),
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
