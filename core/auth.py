"""Тіркелу, кіру, логин/құпиясөзді e-mail арқылы қалпына келтіру.

Firebase режимі: Firebase Authentication REST API (web API key) қолданылады,
құпиясөзді қалпына келтіру сілтемесін Firebase өзі жібереді.
Жергілікті режим: pbkdf2-хэш, қалпына келтіру коды SMTP арқылы жіберіледі.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

import requests

from .mailer import send_mail, smtp_configured

LOGIN_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,30}$")
EMAIL_RE = re.compile(r"^[^@\s/]+@[^@\s/]+\.[^@\s/]+$")
ROLES = ["Оқушы", "Ата-ана"]
IDT = "https://identitytoolkit.googleapis.com/v1/accounts:"

FIREBASE_ERRORS = {
    "EMAIL_EXISTS": "Бұл e-mail бұрын тіркелген.",
    "EMAIL_NOT_FOUND": "Мұндай e-mail табылмады.",
    "INVALID_PASSWORD": "Құпиясөз қате.",
    "INVALID_LOGIN_CREDENTIALS": "Логин немесе құпиясөз қате.",
    "USER_DISABLED": "Аккаунт бұғатталған.",
    "TOO_MANY_ATTEMPTS_TRY_LATER": "Тым көп әрекет. Кейінірек қайталаңыз.",
    "INVALID_EMAIL": "E-mail дұрыс емес.",
}


class AuthError(Exception):
    pass


@dataclass
class AuthConfig:
    firebase_api_key: Optional[str] = None
    smtp: dict = field(default_factory=dict)
    app_name: str = "Қазақ тілі — Квиз"
    app_url: str = ""

    @property
    def firebase(self) -> bool:
        return bool(self.firebase_api_key)


# ---------------- көмекші ----------------
def _hash_pw(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${h}"


def _check_pw(password: str, stored: str) -> bool:
    try:
        salt, _ = stored.split("$", 1)
    except ValueError:
        return False
    return hmac.compare_digest(_hash_pw(password, salt), stored)


def _fb(cfg: AuthConfig, method: str, payload: dict) -> dict:
    try:
        r = requests.post(f"{IDT}{method}?key={cfg.firebase_api_key}", json=payload, timeout=15)
    except requests.RequestException as e:
        raise AuthError(f"Firebase-ке қосылу мүмкін болмады: {e}") from e
    data = r.json() if r.content else {}
    if r.status_code != 200:
        code = (data.get("error", {}) or {}).get("message", "UNKNOWN")
        key = code.split(" ")[0].split(":")[0]
        if key.startswith("WEAK_PASSWORD"):
            raise AuthError("Құпиясөз тым әлсіз (кемінде 6 таңба).")
        raise AuthError(FIREBASE_ERRORS.get(key, f"Firebase қатесі: {code}"))
    return data


def _email_key(email: str) -> str:
    return email.strip().lower()


def public_user(u: dict) -> dict:
    return {k: u.get(k) for k in ("uid", "login", "email", "full_name", "role")}


# ---------------- тіркелу ----------------
def _admin_create_user(cfg: AuthConfig, email: str, password: str, name: str) -> str:
    """Firebase Admin SDK арқылы тіркеу: REST signUp-тың «бір IP-ден сағатына 100 тіркелу»
    шектеуі жоқ (барлық қатысушылар бір сервер арқылы тіркеледі)."""
    try:
        from firebase_admin import auth as fa
    except ImportError:
        data = _fb(cfg, "signUp", {"email": email, "password": password, "returnSecureToken": True})
        return data["localId"]
    try:
        return fa.create_user(email=email, password=password, display_name=name[:100]).uid
    except fa.EmailAlreadyExistsError as e:
        raise AuthError("Бұл e-mail бұрын тіркелген.") from e
    except ValueError as e:
        raise AuthError("E-mail немесе құпиясөз дұрыс емес (құпиясөз кемінде 6 таңба).") from e
    except Exception as e:  # noqa: BLE001
        raise AuthError(f"Тіркеу мүмкін болмады: {e}") from e



def register(db, cfg: AuthConfig, login: str, email: str, full_name: str, role: str,
             password: str, password2: str) -> dict:
    login = login.strip()
    email = email.strip()
    full_name = " ".join(full_name.split())
    if len(full_name) < 3:
        raise AuthError("Толық аты-жөніңізді (ФИО) енгізіңіз.")
    if not LOGIN_RE.match(login):
        raise AuthError("Логин: 3–30 таңба, тек латын әріптері, цифрлар және _ . -")
    if not EMAIL_RE.match(email):
        raise AuthError("E-mail дұрыс емес.")
    if role not in ROLES:
        raise AuthError("Рөлді таңдаңыз.")
    if len(password) < 6:
        raise AuthError("Құпиясөз кемінде 6 таңба болуы керек.")
    if password != password2:
        raise AuthError("Құпиясөздер сәйкес емес.")

    lkey, ekey = login.lower(), _email_key(email)
    if db.get(f"logins/{lkey}"):
        raise AuthError("Бұл логин бос емес. Басқасын таңдаңыз.")
    if db.get(f"emails/{ekey}"):
        raise AuthError("Бұл e-mail бұрын тіркелген.")

    user = {"login": login, "email": ekey, "full_name": full_name, "role": role,
            "created_at": time.time()}
    if cfg.firebase:
        uid = _admin_create_user(cfg, ekey, password, full_name)
    else:
        uid = uuid.uuid4().hex
        user["password_hash"] = _hash_pw(password)
    user["uid"] = uid

    # логинді атомарлы түрде иелену
    claimed = db.create(f"logins/{lkey}", {"uid": uid, "email": ekey})
    if not claimed:
        raise AuthError("Бұл логин бос емес. Басқасын таңдаңыз.")
    db.set(f"emails/{ekey}", {"uid": uid, "login": login})
    db.set(f"users/{uid}", user)
    return public_user(user)


# ---------------- кіру ----------------
def _resolve(db, identifier: str) -> tuple[Optional[str], Optional[dict]]:
    """логин немесе e-mail -> (uid, user)"""
    ident = identifier.strip()
    ref = db.get(f"emails/{_email_key(ident)}") if "@" in ident else db.get(f"logins/{ident.lower()}")
    if not ref:
        return None, None
    uid = ref["uid"]
    return uid, db.get(f"users/{uid}")


def login(db, cfg: AuthConfig, identifier: str, password: str) -> dict:
    uid, user = _resolve(db, identifier)
    if not user:
        raise AuthError("Логин немесе құпиясөз қате.")
    if cfg.firebase:
        _fb(cfg, "signInWithPassword",
            {"email": user["email"], "password": password, "returnSecureToken": True})
    elif not _check_pw(password, user.get("password_hash", "")):
        raise AuthError("Логин немесе құпиясөз қате.")
    db.set(f"users/{uid}", {"last_login": time.time()}, merge=True)
    return public_user(user)


# ---------------- қалпына келтіру ----------------
def forgot_login(db, cfg: AuthConfig, email: str) -> str:
    ekey = _email_key(email)
    ref = db.get(f"emails/{ekey}")
    if not ref:
        # қауіпсіздік үшін бірдей жауап
        return "Егер бұл e-mail тіркелген болса, логин сол поштаға жіберілді."
    if not smtp_configured(cfg.smtp):
        if cfg.firebase and cfg.app_url:
            # SMTP жоқ: Firebase өзі «сілтеме арқылы кіру» хатын жібереді,
            # сілтемені басқанда қосымша логинді көрсетеді.
            token = secrets.token_urlsafe(16)
            db.set(f"login_recover/{token}", {"email": ekey, "uid": ref["uid"],
                                              "expires": time.time() + 3600})
            sep = "&" if "?" in cfg.app_url else "?"
            _fb(cfg, "sendOobCode", {"requestType": "EMAIL_SIGNIN", "email": ekey,
                                     "continueUrl": f"{cfg.app_url.rstrip('/')}/{sep}lr={token}"})
            return ("Егер бұл e-mail тіркелген болса, поштаға кіру сілтемесі жіберілді. "
                    "Сілтемені басыңыз — сайт логиніңізді көрсетеді.")
        raise AuthError("Пошта жіберу (SMTP) бапталмаған. Әкімшіге хабарласыңыз.")
    body = (f"Сәлеметсіз бе!\n\n{cfg.app_name} жүйесіндегі логиніңіз: {ref['login']}\n\n"
            f"{cfg.app_url}\n\nЕгер сіз сұрамаған болсаңыз, бұл хатты елемеңіз.")
    ok, err = send_mail(cfg.smtp, ekey, f"{cfg.app_name}: логиніңіз", body)
    if not ok:
        raise AuthError(err)
    return "Егер бұл e-mail тіркелген болса, логин сол поштаға жіберілді."


def complete_login_recovery(db, cfg: AuthConfig, token: str, oob_code: str) -> dict:
    """Поштадағы сілтеме басылғанда: Firebase кодын тексеріп, қолданушыны қайтарады."""
    rec = db.get(f"login_recover/{token}")
    if not rec or rec.get("expires", 0) < time.time():
        raise AuthError("Сілтеменің мерзімі өтті. Қайта сұрау жіберіңіз.")
    data = _fb(cfg, "signInWithEmailLink", {"email": rec["email"], "oobCode": oob_code})
    if data.get("localId") and data["localId"] != rec["uid"]:
        raise AuthError("Сілтеме жарамсыз.")
    db.delete(f"login_recover/{token}")
    user = db.get(f"users/{rec['uid']}")
    if not user:
        raise AuthError("Аккаунт табылмады.")
    return public_user(user)


def forgot_password(db, cfg: AuthConfig, identifier: str) -> tuple[str, Optional[str]]:
    """Қайтарады: (хабарлама, dev_code). dev_code тек SMTP жоқ жергілікті режимде."""
    uid, user = _resolve(db, identifier)
    msg = "Егер аккаунт бар болса, қалпына келтіру нұсқаулығы поштаға жіберілді."
    if not user:
        return msg, None
    if cfg.firebase:
        _fb(cfg, "sendOobCode", {"requestType": "PASSWORD_RESET", "email": user["email"]})
        return msg + " Хаттағы сілтеме арқылы жаңа құпиясөз қойыңыз.", None

    code = f"{secrets.randbelow(1_000_000):06d}"
    db.set(f"resets/{uid}", {"code_hash": _hash_pw(code), "expires": time.time() + 900, "tries": 0})
    if smtp_configured(cfg.smtp):
        ok, err = send_mail(cfg.smtp, user["email"], f"{cfg.app_name}: қалпына келтіру коды",
                            f"Құпиясөзді қалпына келтіру коды: {code}\nКод 15 минут жарамды.")
        if not ok:
            raise AuthError(err)
        return msg + " Хаттағы 6 таңбалы кодты енгізіңіз.", None
    return "ДЕМО режим: SMTP бапталмаған, код экранда көрсетілді.", code


def reset_password_with_code(db, identifier: str, code: str, new_password: str) -> None:
    uid, user = _resolve(db, identifier)
    if not user:
        raise AuthError("Код қате немесе мерзімі өтті.")
    if len(new_password) < 6:
        raise AuthError("Құпиясөз кемінде 6 таңба болуы керек.")
    r = db.get(f"resets/{uid}")
    if not r or r["expires"] < time.time() or r.get("tries", 0) >= 5:
        raise AuthError("Код қате немесе мерзімі өтті.")
    if not _check_pw(code.strip(), r["code_hash"]):
        db.set(f"resets/{uid}", {"tries": r.get("tries", 0) + 1}, merge=True)
        raise AuthError("Код қате немесе мерзімі өтті.")
    db.set(f"users/{uid}", {"password_hash": _hash_pw(new_password)}, merge=True)
    db.delete(f"resets/{uid}")


# ---------------- әкімші ----------------
def check_admin(admin_cfg: dict, login_: str, password: str) -> bool:
    if not admin_cfg or not admin_cfg.get("login"):
        return False
    ok_login = hmac.compare_digest(login_.strip(), str(admin_cfg["login"]))
    if admin_cfg.get("password_sha256"):
        ok_pw = hmac.compare_digest(hashlib.sha256(password.encode()).hexdigest(),
                                    str(admin_cfg["password_sha256"]).lower())
    else:
        ok_pw = hmac.compare_digest(password, str(admin_cfg.get("password", "")))
    return ok_login and ok_pw
