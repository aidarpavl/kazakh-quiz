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


def make_firestore(service_account: dict) -> FirestoreDB:
    import firebase_admin
    from firebase_admin import credentials, firestore

    if not firebase_admin._apps:
        cred = credentials.Certificate(dict(service_account))
        firebase_admin.initialize_app(cred)
    return FirestoreDB(firestore.client())
