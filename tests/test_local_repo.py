"""本地 JSON 儲存測試。"""
from nextick.storage.local_repo import LocalRepo


class TestLocalRepo:
    def test_latest_roundtrip(self, tmp_path):
        repo = LocalRepo(tmp_path / "data")
        assert repo.get_latest() is None
        repo.save_latest({"date": "20261215", "quotes": {"2330": {"price": 1}}})
        assert repo.get_latest()["date"] == "20261215"

    def test_runs_append_and_order(self, tmp_path):
        repo = LocalRepo(tmp_path / "data")
        for i in range(3):
            repo.save_run({"run_id": f"r{i}", "started_at": f"t{i}"})
        runs = repo.list_runs(2)
        assert [r["run_id"] for r in runs] == ["r2", "r1"]  # 新到舊

    def test_securities_merge(self, tmp_path):
        repo = LocalRepo(tmp_path / "data")
        repo.save_securities({"2330": {"market": "tse", "name": "台積電"}})
        repo.save_securities({"3081": {"market": "otc", "name": "聯亞"}})
        sec = repo.load_securities()
        assert set(sec) == {"2330", "3081"}

    def test_snapshot_file_layout(self, tmp_path):
        repo = LocalRepo(tmp_path / "data")
        repo.save_snapshot("20261215", "1030", {"slot": "1030"})
        assert (tmp_path / "data" / "snapshots" / "20261215" / "1030.json").exists()

    def test_snapshot_and_latest_together(self, tmp_path):
        repo = LocalRepo(tmp_path / "data")
        repo.save_snapshot_and_latest("20261215", "1030", {"slot": "1030"})
        assert (tmp_path / "data" / "snapshots" / "20261215" / "1030.json").exists()
        assert repo.get_latest()["slot"] == "1030"

    def test_themes_written_once(self, tmp_path, watchlist):
        repo = LocalRepo(tmp_path / "data")
        repo.save_themes_if_absent(watchlist)
        repo.save_themes_if_absent({"themes": [{"id": "x", "codes": []}]})  # 不覆蓋
        assert len(repo._read("themes.json", [])) == len(watchlist["themes"])
