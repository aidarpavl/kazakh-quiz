"""Сұрақтар: CRUD, суреттер, Excel импорт/шаблон."""
from __future__ import annotations

import base64
import io
import time
import uuid
from typing import Optional

STAGES = 4
MAX_PER_STAGE = 7
LETTERS = ["A", "B", "C", "D"]
DEFAULT_TIME = 30
DEFAULT_POINTS = 10


# ---------------- кезеңдер ----------------
def stage_titles(db) -> dict[int, str]:
    d = db.get("settings/stages") or {}
    return {i: d.get(str(i)) or f"{i}-кезең" for i in range(1, STAGES + 1)}


def set_stage_title(db, stage: int, title: str) -> None:
    db.set("settings/stages", {str(stage): title.strip() or f"{stage}-кезең"}, merge=True)


# ---------------- CRUD ----------------
def all_questions(db) -> list[dict]:
    qs = []
    for qid, d in db.list("questions"):
        d["id"] = qid
        qs.append(d)
    qs.sort(key=lambda q: (q.get("stage", 0), q.get("order", 0), q.get("created_at", 0)))
    return qs


def stage_questions(db, stage: int) -> list[dict]:
    return [q for q in all_questions(db) if q.get("stage") == stage]


def validate(q: dict) -> list[str]:
    err = []
    if not str(q.get("text", "")).strip():
        err.append("Сұрақ мәтіні бос.")
    opts = [str(o).strip() for o in q.get("options", [])]
    filled = [o for o in opts if o]
    if len(filled) < 2:
        err.append("Кемінде 2 жауап нұсқасы керек.")
    if opts and any(not o for o in opts[: len(filled)]):
        err.append("Нұсқалар қатарынан толтырылуы керек (A, B, ...).")
    c = q.get("correct")
    if not isinstance(c, int) or c < 0 or c >= len(filled):
        err.append("Дұрыс жауап толтырылған нұсқалардың бірі болуы керек.")
    t = q.get("time_sec")
    if not isinstance(t, int) or not 5 <= t <= 300:
        err.append("Уақыт 5–300 секунд аралығында болуы керек.")
    p = q.get("points")
    if not isinstance(p, int) or not 1 <= p <= 100:
        err.append("Балл 1–100 аралығында болуы керек.")
    return err


def save_question(db, data: dict, qid: Optional[str] = None,
                  image_bytes: Optional[bytes] = None,
                  answer_image_bytes: Optional[bytes] = None) -> str:
    """data: stage, order, text, options, correct, time_sec, points, has_image, has_answer_image.
    Сұрақ суреті: question_images/{qid}; дұрыс жауап суреті: question_images/{qid}__ans."""
    q = dict(data)
    q["options"] = [str(o).strip() for o in q["options"] if str(o).strip()]
    errs = validate(q)
    if errs:
        raise ValueError(" ".join(errs))
    new = qid is None
    qid = qid or uuid.uuid4().hex[:12]
    old = None if new else (db.get(f"questions/{qid}") or {})
    if new:
        if len(stage_questions(db, q["stage"])) >= MAX_PER_STAGE:
            raise ValueError(f"Бір кезеңде ең көбі {MAX_PER_STAGE} сұрақ.")
        q["created_at"] = time.time()
    else:
        q["created_at"] = old.get("created_at", time.time())
    q["updated_at"] = time.time()

    _apply_image(db, q, old, f"question_images/{qid}", "has_image", "img_ver", image_bytes)
    _apply_image(db, q, old, f"question_images/{qid}__ans", "has_answer_image", "ans_img_ver",
                 answer_image_bytes)
    q.pop("id", None)
    db.set(f"questions/{qid}", q)
    return qid


def _apply_image(db, q: dict, old: Optional[dict], path: str, flag: str, ver: str,
                 raw: Optional[bytes]) -> None:
    if not q.get(flag):
        q[flag] = False
        db.delete(path)
        q[ver] = 0
    elif raw:
        b64, mime = process_image(raw)
        db.set(path, {"b64": b64, "mime": mime})
        q[ver] = int(time.time())
    else:
        q[ver] = (old or {}).get(ver, 0)
        if not q[ver]:
            q[flag] = False  # сурет жүктелмеген


def delete_question(db, qid: str) -> None:
    db.delete(f"questions/{qid}")
    db.delete(f"question_images/{qid}")
    db.delete(f"question_images/{qid}__ans")


def get_image(db, qid: str, answer: bool = False) -> Optional[tuple[bytes, str]]:
    d = db.get(f"question_images/{qid}" + ("__ans" if answer else ""))
    if not d:
        return None
    return base64.b64decode(d["b64"]), d.get("mime", "image/jpeg")


def process_image(raw: bytes, max_side: int = 1024, max_bytes: int = 700_000) -> tuple[str, str]:
    """Суретті кішірейтіп base64 қайтарады (Firestore құжаты < 1 МБ)."""
    from PIL import Image, ImageOps

    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img)
    img.thumbnail((max_side, max_side))
    has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
    out = io.BytesIO()
    if has_alpha:
        img.convert("RGBA").save(out, "PNG", optimize=True)
        mime = "image/png"
    if not has_alpha or out.tell() > max_bytes:
        img = img.convert("RGB")
        q = 85
        while True:
            out = io.BytesIO()
            img.save(out, "JPEG", quality=q, optimize=True)
            if out.tell() <= max_bytes or q <= 40:
                break
            q -= 10
        mime = "image/jpeg"
    return base64.b64encode(out.getvalue()).decode(), mime


# ---------------- Excel ----------------
HEADERS = ["Сұрақ", "A", "B", "C", "D", "Дұрыс жауап", "Уақыт (сек)", "Балл"]
_LOOKALIKE = {"а": "a", "в": "b", "с": "c", "д": "d"}


def _norm(s) -> str:
    return str(s if s is not None else "").strip().lower()


def _col_key(h: str) -> Optional[str]:
    h = _norm(h)
    for w in ("нұсқа", "вариант", "option", "жауап нұсқасы"):
        h = h.replace(w, "")
    h = h.strip(" .:)-_")
    h1 = _LOOKALIKE.get(h, h)
    if h1 in ("a", "b", "c", "d"):
        return h1
    if any(w in h for w in ("дұрыс", "правил", "correct", "ответ", "answer", "кілт")):
        return "correct"
    if any(w in h for w in ("сұрақ", "вопрос", "question", "мәтін")):
        return "text"
    if any(w in h for w in ("уақыт", "время", "time", "сек")):
        return "time"
    if any(w in h for w in ("балл", "ұпай", "point", "score")):
        return "points"
    return None


def _parse_correct(val, options: list[str]) -> Optional[int]:
    if val is None:
        return None
    if isinstance(val, (int, float)) and float(val).is_integer():
        i = int(val) - 1
        return i if 0 <= i < len(options) else None
    s = _norm(val)
    if s.isdigit():
        i = int(s) - 1
        return i if 0 <= i < len(options) else None
    s1 = _LOOKALIKE.get(s, s)
    if s1 in ("a", "b", "c", "d"):
        i = "abcd".index(s1)
        return i if i < len(options) else None
    for i, o in enumerate(options):
        if _norm(o) == s:
            return i
    return None


def _to_int(v, default: int) -> int:
    if v is None or str(v).strip() == "":
        return default
    try:
        return int(round(float(str(v).replace(",", "."))))
    except ValueError:
        return -1


def parse_excel(file, stage: int) -> tuple[list[dict], list[str]]:
    """Excel (бірінші парақ) -> (сұрақтар, қателер)."""
    from openpyxl import load_workbook

    wb = load_workbook(file, data_only=True, read_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return [], ["Файл бос."]
    # тақырып жолын іздеу (алғашқы 5 жол)
    hdr_idx, mapping = None, {}
    for i, row in enumerate(rows[:5]):
        m = {}
        for j, h in enumerate(row):
            k = _col_key(h) if h is not None else None
            if k and k not in m:
                m[k] = j
        if "text" in m and "a" in m:
            hdr_idx, mapping = i, m
            break
    if hdr_idx is None:
        return [], ["Тақырып жолы табылмады. Шаблондағы бағандарды қолданыңыз: " + ", ".join(HEADERS)]

    out, errors = [], []
    for rn, row in enumerate(rows[hdr_idx + 1:], start=hdr_idx + 2):
        get = lambda k: row[mapping[k]] if k in mapping and mapping[k] < len(row) else None  # noqa: E731
        text = get("text")
        if text is None or str(text).strip() == "":
            continue
        options = []
        for k in ("a", "b", "c", "d"):
            v = get(k)
            if v is not None and str(v).strip():
                options.append(str(v).strip() if not isinstance(v, float) or not v.is_integer() else str(int(v)))
        q = {
            "stage": stage,
            "text": str(text).strip(),
            "options": options,
            "correct": _parse_correct(get("correct"), options),
            "time_sec": _to_int(get("time"), DEFAULT_TIME),
            "points": _to_int(get("points"), DEFAULT_POINTS),
            "has_image": False,
        }
        errs = validate(q)
        if errs:
            errors.append(f"{rn}-жол: " + " ".join(errs))
        else:
            out.append(q)
    return out, errors


def import_questions(db, stage: int, items: list[dict], replace: bool) -> int:
    existing = stage_questions(db, stage)
    if replace:
        for q in existing:
            delete_question(db, q["id"])
        existing = []
    free = MAX_PER_STAGE - len(existing)
    if len(items) > free:
        raise ValueError(f"Бұл кезеңге тағы {free} сұрақ қана қосуға болады (файлда {len(items)}).")
    start = max([q.get("order", 0) for q in existing], default=0)
    for i, q in enumerate(items, start=1):
        q = dict(q, order=start + i)
        save_question(db, q)
    return len(items)


def template_bytes() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = "Сұрақтар"
    ws.append(HEADERS)
    examples = [
        ["«Кітап» сөзінің көпше түрі қандай?", "кітаптар", "кітаптер", "кітапдар", "кітаптэр", "A", 20, 10],
        ["Қай сөз зат есім?", "жүгіру", "әдемі", "мектеп", "бес", "C", 25, 10],
        ["«Сәлеметсіз бе» — қандай сөйлем?", "Сұраулы", "Лепті", "Хабарлы", "Бұйрықты", "B", 30, 15],
    ]
    for r in examples:
        ws.append(r)
    fill = PatternFill("solid", fgColor="1E88E5")
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    widths = [50, 18, 18, 18, 18, 14, 13, 8]
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(65 + i)].width = w
    ws.freeze_panes = "A2"
    dv = DataValidation(type="list", formula1='"A,B,C,D"', allow_blank=False)
    ws.add_data_validation(dv)
    dv.add("F2:F200")

    info = wb.create_sheet("Нұсқаулық")
    for line in [
        "Әр кезеңге жеке файл жүктеңіз (бір файлда ең көбі 7 сұрақ).",
        "Сұрақ — міндетті. A және B — міндетті, C және D — қалауыңызша.",
        "Дұрыс жауап — A/B/C/D әрпі, 1–4 нөмірі немесе нұсқаның дәл мәтіні.",
        "Уақыт (сек) — 5…300, бос болса 30. Балл — 1…100, бос болса 10.",
        "Суретті жүктегеннен кейін әкімші панелінде әр сұраққа қосуға болады.",
    ]:
        info.append([line])
    info.column_dimensions["A"].width = 90
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
