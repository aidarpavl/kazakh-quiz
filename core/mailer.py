"""SMTP арқылы хат жіберу (логинді қалпына келтіру үшін)."""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage


def smtp_configured(cfg: dict | None) -> bool:
    return bool(cfg and cfg.get("host") and cfg.get("user") and cfg.get("password"))


def send_mail(cfg: dict, to: str, subject: str, body: str) -> tuple[bool, str]:
    if not smtp_configured(cfg):
        return False, "SMTP бапталмаған"
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.get("sender") or cfg["user"]
    msg["To"] = to
    msg.set_content(body)
    port = int(cfg.get("port", 465))
    try:
        if port == 465:
            with smtplib.SMTP_SSL(cfg["host"], port, context=ssl.create_default_context(), timeout=20) as s:
                s.login(cfg["user"], cfg["password"])
                s.send_message(msg)
        else:
            with smtplib.SMTP(cfg["host"], port, timeout=20) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(cfg["user"], cfg["password"])
                s.send_message(msg)
        return True, "ok"
    except Exception as e:  # noqa: BLE001
        return False, f"Хат жіберілмеді: {e}"
