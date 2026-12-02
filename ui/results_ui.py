"""Қатысушының жеке нәтижелері (Firebase: users/{uid}/results)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from ui import common as C

TZ = timezone(timedelta(hours=5))


def page_my_results(user: dict):
    db = C.get_db()
    st.markdown("<div class='kq-title'>📊 Менің нәтижелерім</div>", unsafe_allow_html=True)
    res = [d for _, d in db.list(f"users/{user['uid']}/results")]
    if not res:
        st.info("Сіз әлі ойынға қатыспадыңыз.")
        return
    res.sort(key=lambda r: r.get("created_at") or 0, reverse=True)
    best = max(r.get("score", 0) for r in res)
    c1, c2, c3 = st.columns(3)
    c1.metric("Ойындар", len(res))
    c2.metric("Ең жоғары балл", best)
    c3.metric("Үздік орын", min((r["rank"] for r in res if r.get("rank")), default="—"))
    df = pd.DataFrame([{
        "Күні": datetime.fromtimestamp(r["created_at"], TZ).strftime("%d.%m.%Y %H:%M") if r.get("created_at") else "",
        "Ойын": r.get("title"), "Балл": r.get("score", 0),
        "Дұрыс": f"{r.get('correct', 0)}/{r.get('questions', '')}", "Бонус": r.get("bonus", 0),
        "Орын": f"{r['rank']} / {r.get('players_total', '')}" if r.get("rank") else "жүріп жатыр"}
        for r in res])
    st.dataframe(df, use_container_width=True, hide_index=True)
    if len(res) > 1:
        chart = pd.DataFrame({"Ойын": [r.get("title") or "" for r in res][::-1],
                              "Балл": [r.get("score", 0) for r in res][::-1]})
        st.bar_chart(chart, x="Ойын", y="Балл")
