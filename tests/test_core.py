"""Ядро логикасының тесттері: python -m pytest tests/  (немесе python tests/test_core.py)"""
import io
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import auth, game, questions as Q  # noqa: E402
from core.db import LocalDB  # noqa: E402


def make_db():
    d = tempfile.mkdtemp()
    return LocalDB(os.path.join(d, "db.json"))


def seed(db, per_stage=2):
    for s in range(1, 5):
        for i in range(per_stage):
            Q.save_question(db, {"stage": s, "order": i + 1, "text": f"S{s}Q{i}",
                                 "options": ["a", "b", "c", "d"], "correct": 1,
                                 "time_sec": 10, "points": 5, "has_image": False})


def test_auth_flow():
    db, cfg = make_db(), auth.AuthConfig()
    u = auth.register(db, cfg, "asel_01", "Asel@Mail.kz", "Әсел  Нұрланқызы", "Оқушы", "secret1", "secret1")
    assert u["email"] == "asel@mail.kz"
    for bad in [("asel_01", "x@y.kz"), ("other", "asel@mail.kz")]:
        try:
            auth.register(db, cfg, bad[0], bad[1], "Басқа Адам", "Ата-ана", "secret1", "secret1")
            raise AssertionError("duplicate allowed")
        except auth.AuthError:
            pass
    assert auth.login(db, cfg, "ASEL_01", "secret1")["uid"] == u["uid"]
    assert auth.login(db, cfg, "asel@mail.kz", "secret1")["uid"] == u["uid"]
    try:
        auth.login(db, cfg, "asel_01", "wrong")
        raise AssertionError
    except auth.AuthError:
        pass
    msg, code = auth.forgot_password(db, cfg, "asel_01")
    assert code and len(code) == 6
    auth.reset_password_with_code(db, "asel_01", code, "newpass")
    assert auth.login(db, cfg, "asel_01", "newpass")
    assert auth.check_admin({"login": "admin", "password": "p"}, "admin", "p")
    assert not auth.check_admin({"login": "admin", "password": "p"}, "admin", "x")


def test_questions_limits_and_excel():
    db = make_db()
    for i in range(7):
        Q.save_question(db, {"stage": 1, "order": i, "text": f"q{i}", "options": ["x", "y"],
                             "correct": 0, "time_sec": 10, "points": 1, "has_image": True})
    assert all(not q["has_image"] for q in Q.stage_questions(db, 1))  # сурет жүктелмеген
    try:
        Q.save_question(db, {"stage": 1, "order": 8, "text": "q8", "options": ["x", "y"],
                             "correct": 0, "time_sec": 10, "points": 1})
        raise AssertionError("limit")
    except ValueError:
        pass
    items, errs = Q.parse_excel(io.BytesIO(Q.template_bytes()), stage=2)
    assert len(items) == 3 and not errs, errs
    assert items[0]["correct"] == 0 and items[1]["correct"] == 2 and items[2]["points"] == 15
    assert Q.import_questions(db, 2, items, replace=False) == 3
    assert Q.import_questions(db, 2, items, replace=True) == 3
    assert len(Q.stage_questions(db, 2)) == 3


def test_image():
    from PIL import Image
    db = make_db()
    buf = io.BytesIO()
    Image.new("RGB", (3000, 2000), (200, 30, 30)).save(buf, "PNG")
    qid = Q.save_question(db, {"stage": 3, "order": 1, "text": "img", "options": ["a", "b"], "correct": 1,
                               "time_sec": 10, "points": 2, "has_image": True}, image_bytes=buf.getvalue())
    raw, mime = Q.get_image(db, qid)
    assert Image.open(io.BytesIO(raw)).size[0] == 1024
    q = Q.stage_questions(db, 3)[0]
    Q.save_question(db, dict(q, has_answer_image=True), qid=qid, answer_image_bytes=buf.getvalue())
    assert Q.get_image(db, qid, answer=True)
    q = Q.stage_questions(db, 3)[0]
    assert q["has_answer_image"] and q["ans_img_ver"] and q["img_ver"]
    gid = game.open_lobby(db, Q.all_questions(db))
    assert game.get_state(db)["qmeta"][qid]["reveal"] == game.ANSWER_IMG_REVEAL_SEC
    q = Q.stage_questions(db, 3)[0]
    Q.save_question(db, dict(q, has_image=False), qid=qid)
    assert Q.get_image(db, qid) is None


def test_game_flow():
    db = make_db()
    cfg = auth.AuthConfig()
    seed(db)
    users = [auth.register(db, cfg, f"user{i}", f"u{i}@m.kz", f"Қатысушы Нөмір{i}", "Оқушы", "123456", "123456")
             for i in range(3)]
    gid = game.open_lobby(db, Q.all_questions(db))
    for u in users:
        game.join(db, gid, u)
    game.begin(db)
    st = game.get_state(db)
    t0 = st["q_started_at"]
    assert game.compute_phase(st, t0 - 1)["phase"] == "get_ready"
    qid = st["sequence"][0]
    # get_ready кезінде жауап қабылданбайды
    assert not game.submit_answer(db, st, users[0], qid, 1, now=t0 - 1)["ok"]
    r_wrong = game.submit_answer(db, st, users[0], qid, 0, now=t0 + 1)
    r_first = game.submit_answer(db, st, users[1], qid, 1, now=t0 + 2)
    r_second = game.submit_answer(db, st, users[2], qid, 1, now=t0 + 3)
    assert r_wrong["ok"] and not r_wrong["correct"]
    assert r_first["bonus"] == 1 and r_second["bonus"] == 0
    assert not game.submit_answer(db, st, users[1], qid, 1, now=t0 + 4)["ok"]  # қайталап жауап
    assert not game.submit_answer(db, st, users[0], qid, 1, now=t0 + 12)["ok"]  # уақыт бітті
    names = [a["full_name"] for a in game.answers_for(db, gid, qid)]
    assert names == [u["full_name"] for u in users]
    assert game.question_status(st, qid, t0 + 5) == "current"
    assert game.question_status(st, qid, t0 + 11) == "done"
    assert game.question_status(st, st["sequence"][1], t0 + 5) == "pending"
    # reveal кезінде ауыспайды, кейін ауысады (reveal=5)
    assert not game.tick(db, st, now=t0 + 12)
    assert game.tick(db, st, now=t0 + 15.5)
    assert game.get_state(db)["idx"] == 1
    # қос tick — бір ғана ауысу
    game.tick(db, st, now=t0 + 15.5)
    assert game.get_state(db)["idx"] == 1
    board = game.leaderboard(db, gid)
    assert board[0]["uid"] == users[1]["uid"] and board[0]["score"] == 6
    # қалған сұрақтарды өткізу
    breaks = 0
    for _ in range(30):
        st = game.get_state(db)
        if st["status"] == "finished":
            break
        if st["status"] == "stage_break":
            breaks += 1
            ph = game.compute_phase(st, time.time())
            assert ph["phase"] == "stage_break" and ph["next_stage"] == ph["done_stage"] + 1
            assert not game.submit_answer(db, st, users[0], st["sequence"][st["idx"]], 1)["ok"]
            assert game.question_status(st, st["sequence"][st["idx"]], time.time()) == "pending"
            game.advance(db, force=True)  # үзілісте ауыспайды
            assert game.get_state(db)["status"] == "stage_break"
            assert game.start_stage(db)
            continue
        game.advance(db, force=True)
    assert breaks == 3
    st = game.get_state(db)
    assert st["status"] == "finished"
    res = db.get(f"users/{users[1]['uid']}/results/{gid}")
    assert res["rank"] == 1 and res["finished"] and res["score"] == 6 and qid in res["details"]
    g = db.get(f"games/{gid}")
    assert g["top10"][0]["uid"] == users[1]["uid"] and g["players"] == 3
    xlsx = game.export_excel(db, gid, {q["id"]: q for q in Q.all_questions(db)})
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(xlsx))
    assert wb["Рейтинг"].max_row == 4 and wb["Жауаптар"].max_row == 4




def test_login_recovery_via_firebase_link():
    db = make_db()
    calls = []

    def fake_fb(cfg, method, payload):
        calls.append((method, payload))
        if method == "signUp":
            return {"localId": "UID1"}
        if method == "signInWithEmailLink":
            return {"localId": "UID1"}
        return {}

    orig = auth._fb
    auth._fb = fake_fb
    try:
        cfg = auth.AuthConfig(firebase_api_key="k", app_url="https://kazakh-tili-quiz.streamlit.app")
        auth.register(db, cfg, "bota", "b@m.kz", "Бота Ерланқызы", "Оқушы", "123456", "123456")
        auth.forgot_login(db, cfg, "B@m.kz")
        m, p = calls[-1]
        assert m == "sendOobCode" and p["requestType"] == "EMAIL_SIGNIN"
        assert p["continueUrl"].startswith("https://kazakh-tili-quiz.streamlit.app/?lr=")
        token = p["continueUrl"].split("lr=")[1]
        u = auth.complete_login_recovery(db, cfg, token, "OOB")
        assert u["login"] == "bota"
        try:
            auth.complete_login_recovery(db, cfg, token, "OOB")
            raise AssertionError("token reused")
        except auth.AuthError:
            pass
    finally:
        auth._fb = orig


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK", name)
