"""Ойын логикасы: лобби, уақыт, автоматты ауысу, жауаптар, бонус, рейтинг, қорытынды.

Firestore құрылымы:
  game/current                         — ағымдағы ойын күйі
  games/{gid}                          — ойын туралы мәлімет (+ top10 қорытынды)
  games/{gid}/players/{uid}            — қатысушының ойындағы ұпайы
  games/{gid}/q/{qid}                  — бірінші дұрыс жауап берген
  games/{gid}/q/{qid}/answers/{uid}    — жауап
  users/{uid}/results/{gid}            — қатысушының жеке нәтижесі
"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

STATE = "game/current"
GET_READY_SEC = 5
REVEAL_SEC = 5
ANSWER_IMG_REVEAL_SEC = 10
FIRST_BONUS = 1
GRACE_SEC = 0.7  # желі кідірісіне шағын қор


# ---------------- күй ----------------
def get_state(db) -> Optional[dict]:
    return db.get(STATE)


def compute_phase(state: Optional[dict], now: float, reveal_sec: int = REVEAL_SEC) -> dict:
    """phase: idle | lobby | stage_break | get_ready | question | reveal | advance | finished"""
    if not state:
        return {"phase": "idle"}
    status = state.get("status")
    if status in ("lobby", "finished"):
        return {"phase": status}
    idx = state["idx"]
    qid = state["sequence"][idx]
    meta = state["qmeta"][qid]
    if status == "stage_break":
        prev = state["qmeta"][state["sequence"][idx - 1]]["stage"] if idx > 0 else None
        return {"phase": "stage_break", "idx": idx, "next_stage": meta["stage"], "done_stage": prev,
                "total": len(state["sequence"])}
    el = now - state["q_started_at"]
    t = meta["time_sec"]
    reveal_sec = meta.get("reveal") or reveal_sec
    base = {"idx": idx, "qid": qid, "meta": meta, "elapsed": el, "total": len(state["sequence"]),
            "reveal_sec": reveal_sec}
    if el < 0:
        return {**base, "phase": "get_ready", "remaining": -el}
    if el < t:
        return {**base, "phase": "question", "remaining": t - el}
    if el < t + reveal_sec:
        return {**base, "phase": "reveal", "remaining": t + reveal_sec - el}
    return {**base, "phase": "advance", "remaining": 0}


def question_status(state: Optional[dict], qid: str, now: float) -> str:
    """done | current | pending — бүйір панелі үшін."""
    if not state or state.get("status") == "lobby" or qid not in state.get("sequence", []):
        return "pending"
    if state.get("status") == "finished":
        return "done"
    i = state["sequence"].index(qid)
    if state.get("status") == "stage_break":
        return "done" if i < state["idx"] else "pending"
    if i < state["idx"]:
        return "done"
    if i == state["idx"]:
        ph = compute_phase(state, now)["phase"]
        return "done" if ph in ("reveal", "advance") else "current"
    return "pending"


# ---------------- басқару (әкімші) ----------------
def open_lobby(db, questions: list[dict], title: str = "") -> str:
    if not questions:
        raise ValueError("Сұрақтар жоқ. Алдымен сұрақ қосыңыз.")
    qs = sorted(questions, key=lambda q: (q["stage"], q.get("order", 0), q.get("created_at", 0)))
    gid = datetime.now(timezone(timedelta(hours=5))).strftime("%Y%m%d-%H%M") + "-" + uuid.uuid4().hex[:4]
    now = time.time()
    state = {
        "gid": gid,
        "title": title or f"Ойын {gid[:13]}",
        "status": "lobby",
        "idx": 0,
        "q_started_at": 0,
        "sequence": [q["id"] for q in qs],
        "qmeta": {
            q["id"]: {"stage": q["stage"], "order": q.get("order", 0), "time_sec": int(q["time_sec"]),
                      "points": int(q["points"]), "correct": int(q["correct"]),
                      # дұрыс жауап суреті болса — көрсету уақыты ұзағырақ
                      "reveal": ANSWER_IMG_REVEAL_SEC if q.get("has_answer_image") else None}
            for q in qs
        },
        "created_at": now,
    }
    _hint(db, docs=[f"games/{gid}/q/{q}" for q in state["sequence"]],
          colls=[f"games/{gid}/players"] + [f"games/{gid}/q/{q}/answers" for q in state["sequence"]])
    db.set(f"games/{gid}", {"gid": gid, "title": state["title"], "created_at": now,
                            "status": "lobby", "questions": len(qs)})
    db.set(STATE, state)
    return gid


def start_stage(db) -> bool:
    """Әкімші «N-кезеңді бастау» батырмасын басқанда: лоббиден немесе кезең үзілісінен."""
    def fn(cur):
        if not cur or cur.get("status") not in ("lobby", "stage_break"):
            return None, None
        first = cur["status"] == "lobby"
        if first:
            cur["idx"] = 0
        cur.update(status="running", q_started_at=time.time() + GET_READY_SEC)
        return cur, first

    res = db.transact(STATE, fn)
    if res is True:
        st = get_state(db)
        db.set(f"games/{st['gid']}", {"status": "running", "started_at": time.time()}, merge=True)
    return res is not None


begin = start_stage  # ескі атау


def advance(db, expected_idx: Optional[int] = None, now: Optional[float] = None,
            force: bool = False, reveal_sec: int = REVEAL_SEC) -> bool:
    """Келесі сұраққа өту (compare-and-set). True — ойын осы шақыру арқылы аяқталды."""
    now = now or time.time()

    def fn(cur):
        if not cur or cur.get("status") != "running":
            return None, None
        if expected_idx is not None and cur["idx"] != expected_idx:
            return None, None
        if not force and compute_phase(cur, now, reveal_sec)["phase"] != "advance":
            return None, None
        nxt = cur["idx"] + 1
        if nxt >= len(cur["sequence"]):
            cur.update(status="finished", finished_at=now)
            return cur, "finished"
        seq, meta = cur["sequence"], cur["qmeta"]
        if meta[seq[nxt]]["stage"] != meta[seq[cur["idx"]]]["stage"]:
            # кезең аяқталды — әкімші келесі кезеңді батырмамен бастайды
            cur.update(idx=nxt, status="stage_break", break_at=now)
            return cur, "stage_break"
        cur.update(idx=nxt, q_started_at=now)
        return cur, "next"

    res = db.transact(STATE, fn)
    if res == "finished":
        finalize(db, get_state(db)["gid"])
        return True
    return False


def tick(db, state: Optional[dict], now: Optional[float] = None, reveal_sec: int = REVEAL_SEC) -> bool:
    """Кез келген клиент шақырады. Уақыт өтсе — келесі сұраққа ауысады. True — күй өзгерді."""
    now = now or time.time()
    if state and state.get("status") == "running":
        if compute_phase(state, now, reveal_sec)["phase"] == "advance":
            before = state["idx"]
            advance(db, expected_idx=before, now=now, reveal_sec=reveal_sec)
            return True
    return False


def finish_now(db) -> None:
    def fn(cur):
        if not cur or cur.get("status") not in ("running", "lobby", "stage_break"):
            return None, False
        cur.update(status="finished", finished_at=time.time())
        return cur, True

    if db.transact(STATE, fn):
        finalize(db, get_state(db)["gid"])


def clear_current(db) -> None:
    db.delete(STATE)


# ---------------- қатысушы ----------------
def _hint(db, docs=(), colls=()) -> None:
    """Кэштелген DB-ға «бұлар әлі жоқ» деп айту (Firestore оқуын үнемдеу)."""
    h = getattr(db, "hint_new", None)
    if h:
        h(docs=list(docs), colls=list(colls))


def join(db, gid: str, user: dict) -> None:
    path = f"games/{gid}/players/{user['uid']}"
    created = db.create(path, {"uid": user["uid"], "full_name": user["full_name"], "login": user.get("login"),
                               "role": user.get("role"), "score": 0, "correct": 0, "answered": 0, "bonus": 0,
                               "total_time": 0.0, "joined_at": time.time()})
    if created:  # жаңа қатысушы — бұл ойында нәтижесі әлі жоқ
        _hint(db, docs=[f"users/{user['uid']}/results/{gid}"])


def submit_answer(db, state: dict, user: dict, qid: str, choice: int,
                  now: Optional[float] = None) -> dict:
    """Қайтарады: {ok, msg, correct, points, bonus}."""
    now = now or time.time()
    ph = compute_phase(state, now)
    if state.get("status") != "running" or ph.get("qid") != qid:
        return {"ok": False, "msg": "Бұл сұрақ жабылды."}
    meta = state["qmeta"][qid]
    elapsed = now - state["q_started_at"]
    if elapsed < 0 or elapsed > meta["time_sec"] + GRACE_SEC:
        return {"ok": False, "msg": "Уақыт бітті."}

    gid, uid = state["gid"], user["uid"]
    join(db, gid, user)
    correct = int(choice) == int(meta["correct"])
    points = int(meta["points"]) if correct else 0
    ans = {"uid": uid, "full_name": user["full_name"], "choice": int(choice), "correct": correct,
           "points": points, "bonus": 0, "elapsed": round(elapsed, 2), "answered_at": now}
    apath = f"games/{gid}/q/{qid}/answers/{uid}"
    if not db.create(apath, ans):
        return {"ok": False, "msg": "Сіз бұл сұраққа жауап бердіңіз."}

    bonus = 0
    if correct:
        def first(cur):
            cur = cur or {}
            if cur.get("first_correct_uid"):
                return None, False
            cur.update(first_correct_uid=uid, first_correct_name=user["full_name"], at=now)
            return cur, True

        if db.transact(f"games/{gid}/q/{qid}", first):
            bonus = FIRST_BONUS
            db.set(apath, {"bonus": bonus}, merge=True)

    total = points + bonus

    def upd_player(cur):
        cur = cur or {"uid": uid, "full_name": user["full_name"], "score": 0, "correct": 0,
                      "answered": 0, "bonus": 0, "total_time": 0.0}
        cur["score"] = cur.get("score", 0) + total
        cur["correct"] = cur.get("correct", 0) + int(correct)
        cur["answered"] = cur.get("answered", 0) + 1
        cur["bonus"] = cur.get("bonus", 0) + bonus
        cur["total_time"] = round(cur.get("total_time", 0.0) + elapsed, 2)
        return cur, None

    db.transact(f"games/{gid}/players/{uid}", upd_player)

    def upd_result(cur):
        cur = cur or {"gid": gid, "title": state.get("title"), "created_at": state.get("created_at"),
                      "full_name": user["full_name"], "score": 0, "correct": 0, "answered": 0,
                      "bonus": 0, "details": {}, "finished": False,
                      "questions": len(state["sequence"])}
        cur["score"] += total
        cur["correct"] += int(correct)
        cur["answered"] += 1
        cur["bonus"] += bonus
        cur.setdefault("details", {})[qid] = {
            "stage": meta["stage"], "n": state["sequence"].index(qid) + 1, "choice": int(choice),
            "correct": correct, "points": points, "bonus": bonus, "elapsed": round(elapsed, 2)}
        return cur, None

    db.transact(f"users/{uid}/results/{gid}", upd_result)
    msg = "Дұрыс! ✅" if correct else "Қате ❌"
    if bonus:
        msg += f"  ⚡ Бірінші дұрыс жауап: +{bonus} бонус"
    return {"ok": True, "msg": msg, "correct": correct, "points": points, "bonus": bonus}


def answers_for(db, gid: str, qid: str) -> list[dict]:
    rows = [d for _, d in db.list(f"games/{gid}/q/{qid}/answers")]
    rows.sort(key=lambda a: a.get("answered_at", 0))
    return rows


# ---------------- рейтинг ----------------
def leaderboard(db, gid: str) -> list[dict]:
    players = [d for _, d in db.list(f"games/{gid}/players")]
    players.sort(key=lambda p: (-p.get("score", 0), p.get("total_time", 0.0), p.get("joined_at", 0)))
    for i, p in enumerate(players, start=1):
        p["rank"] = i
    return players


def finalize(db, gid: str) -> list[dict]:
    board = leaderboard(db, gid)
    n = len(board)
    now = time.time()
    for p in board:
        db.set(f"users/{p['uid']}/results/{gid}",
               {"rank": p["rank"], "players_total": n, "finished": True, "finished_at": now,
                "score": p.get("score", 0)}, merge=True)
    top10 = [{k: p.get(k) for k in ("rank", "uid", "full_name", "role", "score", "correct", "bonus",
                                     "total_time")} for p in board[:10]]
    db.set(f"games/{gid}", {"status": "finished", "finished_at": now, "players": n, "top10": top10},
           merge=True)
    return board


def list_games(db) -> list[dict]:
    games = [d for _, d in db.list("games")]
    games.sort(key=lambda g: g.get("created_at", 0), reverse=True)
    return games


def export_excel(db, gid: str, questions_by_id: dict) -> bytes:
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    board = leaderboard(db, gid)
    game = db.get(f"games/{gid}") or {}
    state = get_state(db)
    seq = (state or {}).get("sequence") if state and state.get("gid") == gid else None
    wb = Workbook()
    ws = wb.active
    ws.title = "Рейтинг"
    ws.append(["Орын", "Аты-жөні (ФИО)", "Рөлі", "Логин", "Балл", "Дұрыс", "Жауап берді", "Бонус",
               "Жалпы уақыт (сек)"])
    for p in board:
        ws.append([p["rank"], p.get("full_name"), p.get("role"), p.get("login"), p.get("score", 0),
                   p.get("correct", 0), p.get("answered", 0), p.get("bonus", 0), p.get("total_time", 0)])

    ws2 = wb.create_sheet("Жауаптар")
    ws2.append(["Аты-жөні (ФИО)", "Кезең", "№", "Сұрақ", "Таңдаған жауап", "Дұрыс жауап", "Нәтиже",
                "Балл", "Бонус", "Уақыт (сек)"])
    letters = "ABCD"
    for p in board:
        res = db.get(f"users/{p['uid']}/results/{gid}") or {}
        det = res.get("details", {})
        for qid, d in sorted(det.items(), key=lambda kv: kv[1].get("n", 0)):
            q = questions_by_id.get(qid, {})
            opts = q.get("options", [])
            ch = d.get("choice", -1)
            corr = q.get("correct")
            ws2.append([
                p.get("full_name"), d.get("stage"), d.get("n"), q.get("text", qid),
                f"{letters[ch]}) {opts[ch]}" if 0 <= ch < len(opts) else ch,
                f"{letters[corr]}) {opts[corr]}" if isinstance(corr, int) and corr < len(opts) else "",
                "Дұрыс" if d.get("correct") else "Қате", d.get("points", 0), d.get("bonus", 0),
                d.get("elapsed"),
            ])
    for sh in (ws, ws2):
        for c in sh[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1E88E5")
        for col in sh.columns:
            w = max(len(str(c.value or "")) for c in col)
            sh.column_dimensions[col[0].column_letter].width = min(max(10, w + 2), 60)
        sh.freeze_panes = "A2"
    ws3 = wb.create_sheet("Ойын")
    for k, v in [("Ойын", game.get("title", gid)), ("ID", gid), ("Қатысушылар", len(board)),
                 ("Сұрақтар", game.get("questions", len(seq or [])))]:
        ws3.append([k, v])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
