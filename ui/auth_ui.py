"""Кіру / тіркелу / қалпына келтіру / әкімші кіруі."""
from __future__ import annotations

import streamlit as st

from core import auth
from ui import common as C


def render():
    cfg = C.get_cfg()
    db = C.get_db()
    acfg = cfg["auth"]
    st.markdown(f"<div class='kq-title'>🇰🇿 {cfg['app_name']}</div>", unsafe_allow_html=True)
    st.markdown("<div class='kq-sub'>Қазақ тілінен онлайн тестілеу · 4 кезең · әр кезеңде 7 сұрақ</div>",
                unsafe_allow_html=True)
    if cfg["demo"]:
        st.error(f"⚠️ Firebase қосылмаған: {cfg['demo_reason']}  \n"
                 "Қазір деректер уақытша файлда сақталады және сайт қайта іске қосылғанда өшеді.")

    t_login, t_reg, t_rec, t_admin = st.tabs(["🔑 Кіру", "📝 Тіркелу", "🔁 Қалпына келтіру", "🛡 Әкімші"])

    with t_login:
        with st.form("login_form"):
            ident = st.text_input("Логин немесе e-mail")
            pw = st.text_input("Құпиясөз", type="password")
            ok = st.form_submit_button("Кіру", type="primary", use_container_width=True)
        if ok:
            try:
                st.session_state.user = auth.login(db, acfg, ident, pw)
                st.session_state.is_admin = False
                st.rerun()
            except auth.AuthError as e:
                st.error(str(e))

    with t_reg:
        with st.form("reg_form"):
            full_name = st.text_input("Толық аты-жөні (ФИО)*", placeholder="Мысалы: Серікбаев Әли Нұрланұлы")
            role = st.radio("Рөлі*", auth.ROLES, horizontal=True)
            c1, c2 = st.columns(2)
            login_ = c1.text_input("Логин*", help="Латын әріптері, цифрлар, _ . - (3–30 таңба)")
            email = c2.text_input("E-mail*", help="Логин мен құпиясөзді қалпына келтіру үшін")
            c3, c4 = st.columns(2)
            pw1 = c3.text_input("Құпиясөз*", type="password")
            pw2 = c4.text_input("Құпиясөзді қайталаңыз*", type="password")
            ok = st.form_submit_button("Тіркелу", type="primary", use_container_width=True)
        if ok:
            try:
                st.session_state.user = auth.register(db, acfg, login_, email, full_name, role, pw1, pw2)
                st.session_state.is_admin = False
                st.success("Тіркелу сәтті өтті!")
                st.rerun()
            except auth.AuthError as e:
                st.error(str(e))

    with t_rec:
        st.markdown("##### 👤 Логинді ұмыттым")
        with st.form("forgot_login"):
            em = st.text_input("Тіркелген e-mail")
            if st.form_submit_button("Логинді поштаға жіберу", use_container_width=True):
                try:
                    st.success(auth.forgot_login(db, acfg, em))
                except auth.AuthError as e:
                    st.error(str(e))
        st.divider()
        st.markdown("##### 🔒 Құпиясөзді ұмыттым")
        with st.form("forgot_pw"):
            ident = st.text_input("Логин немесе e-mail", key="fp_ident")
            if st.form_submit_button("Қалпына келтіру хатын жіберу", use_container_width=True):
                try:
                    msg, dev_code = auth.forgot_password(db, acfg, ident)
                    st.success(msg)
                    if dev_code:
                        st.info(f"Демо код: **{dev_code}**")
                    st.session_state.reset_ident = ident
                except auth.AuthError as e:
                    st.error(str(e))
        if not acfg.firebase:
            with st.form("reset_code"):
                st.caption("Поштаға келген 6 таңбалы кодты енгізіңіз")
                ident = st.text_input("Логин немесе e-mail", value=st.session_state.get("reset_ident", ""))
                code = st.text_input("Код")
                npw = st.text_input("Жаңа құпиясөз", type="password")
                if st.form_submit_button("Құпиясөзді өзгерту", use_container_width=True):
                    try:
                        auth.reset_password_with_code(db, ident, code, npw)
                        st.success("Құпиясөз өзгертілді. Енді кіре аласыз.")
                    except auth.AuthError as e:
                        st.error(str(e))

    with t_admin:
        with st.form("admin_form"):
            al = st.text_input("Әкімші логині")
            ap = st.text_input("Әкімші құпиясөзі", type="password")
            ok = st.form_submit_button("Әкімші ретінде кіру", type="primary", use_container_width=True)
        if ok:
            if auth.check_admin(cfg["admin"], al, ap):
                st.session_state.is_admin = True
                st.session_state.user = None
                st.rerun()
            elif not cfg["admin"].get("login"):
                st.error("Әкімші логині secrets ішінде көрсетілмеген ([admin] бөлімі).")
            else:
                st.error("Логин немесе құпиясөз қате.")

    # Титул бет: форма астында «Заставка» суреті
    st.markdown("<div style='height:.8rem'></div>", unsafe_allow_html=True)
    C.show_asset("zastavka.jpg")
