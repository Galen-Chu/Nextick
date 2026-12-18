"""FirestoreRepo 離線測試（stub db，不連 Firestore、不需 emulator）：
釘住寫入路徑、expireAt 注入（O4）與 snapshot＋latest 同 batch（O8）。"""
import datetime as dt

import pytest

pytest.importorskip("google.cloud.firestore")  # 套件未安裝的環境跳過

from nextick.storage.firestore_repo import FirestoreRepo, expire_at


class StubNode:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def collection(self, name):
        return StubNode(self.db, f"{self.path}/{name}")

    def document(self, doc_id):
        return StubNode(self.db, f"{self.path}/{doc_id}")

    def set(self, doc):
        self.db.writes.append((self.path, doc))


class StubBatch:
    def __init__(self, db):
        self.db = db
        self.sets = []
        self.committed = False

    def set(self, ref, doc):
        self.sets.append((ref.path, doc))

    def commit(self):
        self.committed = True


class StubDb:
    def __init__(self):
        self.writes = []
        self.batches = []

    def collection(self, name):
        return StubNode(self, name)

    def batch(self):
        b = StubBatch(self)
        self.batches.append(b)
        return b


@pytest.fixture()
def repo(monkeypatch):
    from google.cloud import firestore
    db = StubDb()
    monkeypatch.setattr(firestore, "Client", lambda project=None: db)
    return FirestoreRepo(project="test"), db


class TestExpireAt:
    def test_one_year_later_utc(self):
        assert expire_at("20261218") == dt.datetime(2027, 12, 18, tzinfo=dt.timezone.utc)

    def test_leap_year(self):
        assert expire_at("20240229") == dt.datetime(2025, 2, 28, tzinfo=dt.timezone.utc)


class TestWrites:
    def test_save_snapshot_injects_expire_at(self, repo):
        repo, db = repo
        repo.save_snapshot("20261218", "0900", {"date": "20261218"})
        (path, doc), = db.writes
        assert path == "snapshots/20261218/slots/0900"
        assert doc["expireAt"] == expire_at("20261218")
        assert doc["date"] == "20261218"  # 原欄位保留

    def test_snapshot_and_latest_single_batch(self, repo):
        repo, db = repo
        repo.save_snapshot_and_latest("20261218", "0900", {"date": "20261218"})
        batch, = db.batches
        assert batch.committed
        paths = [p for p, _ in batch.sets]
        assert paths == ["snapshots/20261218/slots/0900", "latest/current"]
        snap_doc = batch.sets[0][1]
        latest_doc = batch.sets[1][1]
        assert snap_doc["expireAt"] == expire_at("20261218")
        assert "expireAt" not in latest_doc  # latest 不過期（永遠指向最新）

    def test_indicators_and_predictions_paths(self, repo):
        repo, db = repo
        repo.save_indicators("20261218", {"date": "20261218"})
        repo.save_predictions("20261218", {"model": "baseline_v1"})
        assert [p for p, _ in db.writes] == ["indicators/20261218", "predictions/20261218"]
