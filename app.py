"""Қазақ тілі — Квиз (Quizizz үлгісінде). Іске қосу: streamlit run app.py"""
import streamlit as st

st.set_page_config(page_title="Қазақ тілі — Квиз", page_icon="🇰🇿", layout="wide",
                   initial_sidebar_state="auto")

from ui import admin_ui, auth_ui, play_ui, results_ui  # noqa: E402
from ui import common as C  # noqa: E402

C.inject_css()
st.session_state.setdefault("user", None)
st.session_state.setdefault("is_admin", False)

user = st.session_state.user
is_admin = st.session_state.is_admin

if not user and not is_admin:
    with st.sidebar:
        C.sidebar_progress(show_text=False)
    auth_ui.render()
    st.stop()

PLAYER_PAGES = {"🎮 Ойын": "play", "📊 Менің нәтижелерім": "mine"}
ADMIN_PAGES = {"🖥 Үлкен экран": "screen", "🎛 Ойынды басқару": "control", "📝 Сұрақтар": "questions",
               "🏆 Нәтижелер": "results", "👥 Қатысушылар": "users"}

with st.sidebar:
    if is_admin:
        st.markdown("**🛡 Әкімші**")
        pages = ADMIN_PAGES
    else:
        st.markdown(f"**👤 {user['full_name']}**  \n<small>{user['role']} · {user['login']}</small>",
                    unsafe_allow_html=True)
        pages = PLAYER_PAGES
    choice = st.radio("Мәзір", list(pages), label_visibility="collapsed")
    if st.button("🚪 Шығу", use_container_width=True):
        st.session_state.user = None
        st.session_state.is_admin = False
        st.rerun()
    st.divider()
    C.sidebar_progress(show_text=is_admin)

page = pages[choice]
if page == "play":
    play_ui.render("player", user)
elif page == "mine":
    results_ui.page_my_results(user)
elif page == "screen":
    play_ui.render("screen")
elif page == "control":
    admin_ui.page_control()
elif page == "questions":
    admin_ui.page_questions()
elif page == "results":
    admin_ui.page_results()
elif page == "users":
    admin_ui.page_users()
