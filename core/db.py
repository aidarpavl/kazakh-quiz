"""Деректер қоймасы: Firestore немесе жергілікті JSON (демо режим).

Екі класс та бірдей API ұсынады:
    get(path) -> dict | None
    set(path, data, merge=False)
    create(path, data) -> bool        # құжат бұрыннан болса False
    delete(path)
    list(collection_path) -> list[(doc_id, dict)]
    delete_collection(collection_path)
    transact(path, fn) -> result      # fn(current|None) -> (new|None, result)
"""
from __future__ import annotations

import copy
import json
import os
import threading
from typing import Any, Callable, Optional


class LocalDB:
    """Бір процесс ішіндегі JSON-қойма. Streamlit бір процесте жұмыс істейді,
    сондықтан RLock жеткілікті."""

    def __init__(self, path: str = "data/local_db.json"):
        self.path = path
        self.lock = threading.RLock()
        self.data: dict[str, dict] = {}
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                self.data = json.load(f)

    # --- ішкі ---
    def _save(self) -> None:
        d = os.path.dirname(self.path)
        if d:
            os.makedirs(d, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    # --- API ---
    def get(self, path: str) -> Optional[dict]:
        with self.lock:
            v = self.data.get(path)
            return copy.deepcopy(v) if v is not None else None

    def set(self, path: str, data: dict, merge: bool = False) -> None:
        with self.lock:
            if merge and path in self.data:
                self.data[path].update(copy.deepcopy(data))
            else:
                self.data[path] = copy.deepcopy(data)
            self._save()

    def create(self, path: str, data: dict) -> bool:
        with self.lock:
            if path in self.data:
                return False
            self.data[path] = copy.deepcopy(data)
            self._save()
            return True

    def delete(self, path: str) -> None:
        with self.lock:
            if self.data.pop(path, None) is not None:
                self._save()

    def list(self, coll: str) -> list[tuple[str, dict]]:
        prefix = coll.strip("/") + "/"
        depth = prefix.count("/")
        with self.lock:
            return [
                (k[len(prefix):], copy.deepcopy(v))
                for k, v in self.data.items()
                if k.startswith(prefix) and k.count("/") == depth
            ]

    def delete_collection(self, coll: str) -> None:
        prefix = coll.strip("/") + "/"
        with self.lock:
            for k in [k for k in self.data if k.startswith(prefix)]:
                del self.data[k]
            self._save()

    def transact(self, path: str, fn: Callable[[Optional[dict]], tuple[Any, Any]]):
        with self.lock:
            new, result = fn(self.get(path))
            if new is not None:
                self.data[path] = copy.deepcopy(new)
                self._save()
            return result


class FirestoreDB:
    def __init__(self, client):
        self.c = client

    def _doc(self, path: str):
        return self.c.document(path)

    def get(self, path: str) -> Optional[dict]:
        snap = self._doc(path).get()
        return snap.to_dict() if snap.exists else None

    def set(self, path: str, data: dict, merge: bool = False) -> None:
        self._doc(path).set(data, merge=merge)

    def create(self, path: str, data: dict) -> bool:
        from google.api_core.exceptions import AlreadyExists, Conflict

        try:
            self._doc(path).create(data)
            return True
        except (AlreadyExists, Conflict):
            return False

    def delete(self, path: str) -> None:
        self._doc(path).delete()

    def list(self, coll: str) -> list[tuple[str, dict]]:
        return [(d.id, d.to_dict()) for d in self.c.collection(coll).stream()]

    def delete_collection(self, coll: str) -> None:
        # recursive_delete подколлекцияларды да өшіреді
        self.c.recursive_delete(self.c.collection(coll))

    def transact(self, path: str, fn):
        from google.cloud import firestore

        ref = self._doc(path)
        transaction = self.c.transaction()

        @firestore.transactional
        def run(tr):
            snap = ref.get(transaction=tr)
            cur = snap.to_dict() if snap.exists else None
            new, result = fn(copy.deepcopy(cur))
            if new is not None:
                tr.set(ref, new)
            return result

        return run(transaction)


class CachedDB:
    """Жадтағы кэш + Firestore-ға жазу (write-through).

    Streamlit бір процесте жұмыс істейді және Firestore-ға тек осы сервер жазады,
    сондықтан әр құжатты бір рет оқып, кейін жадтан беруге болады. Бұл Firestore
    оқуларын (тегін тарифте күніне 50 000) жүздеген есе азайтады. Транзакциялар
    құжат деңгейіндегі құлыппен (lock) жергілікті орындалады.
    """

    _MISSING = object()

    def __init__(self, inner):
        self.inner = inner
        self.docs: dict[str, Any] = {}          # path -> dict | None
        self.colls: dict[str, set] = {}         # жүктелген коллекциялар -> doc id-лер
        self._g = threading.RLock()             # кэш сөздіктеріне
        self._locks: dict[str, threading.RLock] = {}

    # --- ішкі ---
    def _lock(self, path: str) -> threading.RLock:
        with self._g:
            lk = self._locks.get(path)
            if lk is None:
                lk = self._locks[path] = threading.RLock()
            return lk

    @staticmethod
    def _split(path: str) -> tuple[str, str]:
        coll, _, doc_id = path.rpartition("/")
        return coll, doc_id

    def _remember(self, path: str, value: Optional[dict]) -> None:
        coll, doc_id = self._split(path)
        with self._g:
            self.docs[path] = copy.deepcopy(value)
            ids = self.colls.get(coll)
            if ids is not None:
                if value is None:
                    ids.discard(doc_id)
                else:
                    ids.add(doc_id)

    def hint_new(self, docs: list[str] = (), colls: list[str] = ()) -> None:
        """Жаңа ойын: бұл құжаттар/коллекциялар әлі жоқ екені белгілі — оқымаймыз."""
        with self._g:
            for p in docs:
                self.docs.setdefault(p, None)
            for c in colls:
                self.colls.setdefault(c.strip("/"), set())

    def clear(self) -> None:
        with self._g:
            self.docs.clear()
            self.colls.clear()

    # --- API ---
    def get(self, path: str) -> Optional[dict]:
        with self._g:
            v = self.docs.get(path, self._MISSING)
            if v is self._MISSING:
                coll, doc_id = self._split(path)
                ids = self.colls.get(coll)
                if ids is not None and doc_id not in ids:
                    v = None  # коллекция толық жүктелген, құжат жоқ
        if v is self._MISSING:
            with self._lock(path):
                with self._g:
                    v = self.docs.get(path, self._MISSING)
                if v is self._MISSING:
                    v = self.inner.get(path)
                    self._remember(path, v)
        return copy.deepcopy(v)

    def set(self, path: str, data: dict, merge: bool = False) -> None:
        with self._lock(path):
            if merge:
                cur = self.get(path) or {}
                cur.update(copy.deepcopy(data))
                new = cur
            else:
                new = copy.deepcopy(data)
            self.inner.set(path, data, merge=merge)
            self._remember(path, new)

    def create(self, path: str, data: dict) -> bool:
        with self._lock(path):
            with self._g:
                cached = self.docs.get(path, self._MISSING)
            if cached is not self._MISSING and cached is not None:
                return False
            # оқымай-ақ жазамыз: құжат бар болса Firestore create() өзі бас тартады
            ok = self.inner.create(path, data)
            self._remember(path, data if ok else self.inner.get(path))
            return ok

    def delete(self, path: str) -> None:
        with self._lock(path):
            self.inner.delete(path)
            self._remember(path, None)

    def list(self, coll: str) -> list[tuple[str, dict]]:
        coll = coll.strip("/")
        with self._g:
            ids = self.colls.get(coll)
            if ids is not None:
                out = []
                for i in list(ids):
                    v = self.docs.get(f"{coll}/{i}")
                    if v is not None:
                        out.append((i, copy.deepcopy(v)))
                return out
        rows = self.inner.list(coll)
        with self._g:
            if coll not in self.colls:
                for i, d in rows:
                    self.docs[f"{coll}/{i}"] = copy.deepcopy(d)
                self.colls[coll] = {i for i, _ in rows}
        return self.list(coll)

    def delete_collection(self, coll: str) -> None:
        self.inner.delete_collection(coll)
        prefix = coll.strip("/") + "/"
        with self._g:
            for k in [k for k in self.docs if k.startswith(prefix)]:
                del self.docs[k]
            for k in [k for k in self.colls if k == coll.strip("/") or k.startswith(prefix)]:
                del self.colls[k]

    def transact(self, path: str, fn):
        with self._lock(path):
            new, result = fn(self.get(path))
            if new is not None:
                self.inner.set(path, new)
                self._remember(path, new)
            return result


def make_firestore(service_account: dict) -> CachedDB:
    import firebase_admin
    from firebase_admin import credentials, firestore

    if not firebase_admin._apps:
        cred = credentials.Certificate(dict(service_account))
        firebase_admin.initialize_app(cred)
    return CachedDB(FirestoreDB(firestore.client()))
