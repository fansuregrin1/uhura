#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Web API 测试（不启动真实服务器）。"""
from pathlib import Path

import pytest

from uhura.web.app import create_app
from uhura.web.jobs import EpisodeState, Job, JobManager, JobStatus

TestClient = pytest.importorskip("fastapi.testclient").TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    """测试客户端（任务历史写到临时目录）。"""
    import uhura.web.app as web_app

    monkeypatch.setattr(
        web_app, "JOB_DB_PATH", tmp_path / "web.db"
    )
    app = create_app()
    return TestClient(app)


class TestIndex:
    """首页。"""

    def test_returns_html(self, client):
        res = client.get("/")
        assert res.status_code == 200
        assert "uhura" in res.text

    def test_static_css(self, client):
        res = client.get("/static/style.css")
        assert res.status_code == 200

    def test_static_js(self, client):
        res = client.get("/static/app.js")
        assert res.status_code == 200


class TestJobs:
    """任务 API。"""

    def test_empty_list(self, client):
        res = client.get("/api/jobs")
        assert res.status_code == 200
        assert res.json() == []

    def test_submit_missing_dir(self, client):
        res = client.post("/api/jobs", json={
            "directory": "/nonexistent/path",
            "out_dir": "out",
        })
        assert res.status_code == 400

    def test_submit_single_file(self, client, tmp_path):
        """单个视频文件可直接提交，只处理这一个。"""
        f = tmp_path / "a.mkv"
        f.write_text("")
        (tmp_path / "b.mkv").write_text("")
        res = client.post("/api/jobs", json={
            "directory": str(f),
            "out_dir": "out",
        })
        assert res.status_code == 200
        data = res.json()
        assert data["total"] == 1
        assert data["episodes"][0]["name"] == "a"
        assert data["directory"] == str(tmp_path.resolve())

    def test_submit_non_video_file(self, client, tmp_path):
        f = tmp_path / "notes.txt"
        f.write_text("")
        res = client.post("/api/jobs", json={
            "directory": str(f),
            "out_dir": "out",
        })
        assert res.status_code == 400

    def test_submit_selected_files(self, client, tmp_path):
        """目录 + files 时只处理选中的文件。"""
        a = tmp_path / "a.mkv"
        b = tmp_path / "b.mkv"
        c = tmp_path / "c.mkv"
        for f in (a, b, c):
            f.write_text("")
        res = client.post("/api/jobs", json={
            "directory": str(tmp_path),
            "out_dir": "out",
            "files": [str(a), str(c)],
        })
        assert res.status_code == 200
        names = [e["name"] for e in res.json()["episodes"]]
        assert names == ["a", "c"]

    def test_submit_file_outside_dir(self, client, tmp_path):
        inside = tmp_path / "inside"
        inside.mkdir()
        (inside / "a.mkv").write_text("")
        outside = tmp_path / "other"
        outside.mkdir()
        f = outside / "x.mkv"
        f.write_text("")
        res = client.post("/api/jobs", json={
            "directory": str(inside),
            "out_dir": "out",
            "files": [str(f)],
        })
        assert res.status_code == 400

    def test_submit_missing_selected_file(self, client, tmp_path):
        (tmp_path / "a.mkv").write_text("")
        res = client.post("/api/jobs", json={
            "directory": str(tmp_path),
            "out_dir": "out",
            "files": [str(tmp_path / "nope.mkv")],
        })
        assert res.status_code == 400

    def test_submit_file_with_files_conflict(self, client, tmp_path):
        f = tmp_path / "a.mkv"
        f.write_text("")
        res = client.post("/api/jobs", json={
            "directory": str(f),
            "out_dir": "out",
            "files": [str(f)],
        })
        assert res.status_code == 400

    def test_submit_empty_dir(self, client, tmp_path):
        res = client.post("/api/jobs", json={
            "directory": str(tmp_path),
            "out_dir": "out",
        })
        assert res.status_code == 400

    def test_get_unknown_job(self, client):
        res = client.get("/api/jobs/nonexistent")
        assert res.status_code == 404

    def test_cancel_unknown(self, client):
        res = client.post("/api/jobs/nonexistent/cancel")
        assert res.status_code == 409


class TestBrowse:
    """目录浏览。"""

    def test_browse_tmp(self, client, tmp_path):
        (tmp_path / "sub").mkdir()
        (tmp_path / "a.mkv").write_text("")
        (tmp_path / "b.txt").write_text("")
        (tmp_path / ".hidden").mkdir()

        res = client.get(f"/api/browse?path={tmp_path}")
        assert res.status_code == 200
        data = res.json()

        assert data["path"] == str(tmp_path.resolve())
        dirs = [d["name"] for d in data["dirs"]]
        assert "sub" in dirs
        assert ".hidden" not in dirs       # 隐藏目录过滤
        videos = [v["name"] for v in data["videos"]]
        assert videos == ["a.mkv"]

    def test_browse_missing(self, client):
        res = client.get("/api/browse?path=/nonexistent")
        assert res.status_code == 404

    def test_browse_file_path(self, client, tmp_path):
        f = tmp_path / "a.mkv"
        f.write_text("")
        res = client.get(f"/api/browse?path={f}")
        assert res.status_code == 400

    def test_parent_link(self, client, tmp_path):
        sub = tmp_path / "a"
        sub.mkdir()
        res = client.get(f"/api/browse?path={sub}")
        data = res.json()
        assert data["parent"] == str(tmp_path.resolve())


class TestConfig:
    """配置 API。"""

    def test_get_config(self, client):
        res = client.get("/api/config")
        assert res.status_code == 200
        data = res.json()
        assert "toml" in data

    def test_put_invalid_toml(self, client):
        res = client.put("/api/config", json={
            "toml": "this is [[[not valid",
        })
        assert res.status_code == 400

    def test_put_valid_toml(self, client, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        res = client.put("/api/config", json={
            "toml": '[asr]\nbackend = "mlx_whisper"\n',
        })
        assert res.status_code == 200
        assert (tmp_path / "uhura.toml").exists()


class TestStream:
    """SSE 流。"""

    def test_stream_headers(self, client):
        with client.stream("GET", "/api/stream") as res:
            assert res.status_code == 200
            assert res.headers["content-type"].startswith(
                "text/event-stream"
            )
            assert res.headers.get("cache-control") == "no-cache"


class TestCacheHeaders:
    """静态资源不缓存，改了源码刷新即可生效。"""

    def test_index_no_store(self, client):
        res = client.get("/")
        assert res.headers.get("cache-control") == "no-store"

    def test_static_no_store(self, client):
        res = client.get("/static/app.js")
        assert res.headers.get("cache-control") == "no-store"


class TestSubmitOutDir:
    """输出目录解析。"""

    def test_relative_out_dir_is_absolute(self, client, tmp_path):
        (tmp_path / "a.mkv").write_text("")
        res = client.post("/api/jobs", json={
            "directory": str(tmp_path),
            "out_dir": "my_out",
        })
        assert res.status_code == 200
        assert res.json()["out_dir"].startswith("/")
        assert res.json()["out_dir"].endswith("/my_out")

    def test_empty_out_dir_uses_default(self, client, tmp_path):
        (tmp_path / "a.mkv").write_text("")
        res = client.post("/api/jobs", json={
            "directory": str(tmp_path),
            "out_dir": "",
        })
        assert res.status_code == 200
        assert res.json()["out_dir"].startswith("/")
        assert res.json()["out_dir"].endswith("/out")


class TestJobManagerPersistence:
    """任务历史持久化（SQLite）。"""

    def _make_job(self, **kw) -> Job:
        return Job(
            id="abc123",
            directory=kw.get("directory", Path("/v")),
            out_dir=Path("/out"),
            videos=[],
            status=kw.get("status", JobStatus.DONE),
            episodes={"E01": EpisodeState(
                name="E01",
                status=kw.get("ep_status", JobStatus.DONE),
                stage=kw.get("stage", "done"),
                percent=kw.get("percent", 100),
            )},
            created_at=kw.get("created_at", 1000.0),
        )

    def test_roundtrip(self, tmp_path):
        p = tmp_path / "web.db"
        m1 = JobManager(db_path=p)
        job = self._make_job()
        m1._jobs[job.id] = job
        m1._save_job(job)
        assert p.exists()

        m2 = JobManager(db_path=p)
        loaded = m2.get("abc123")
        assert loaded is not None
        assert loaded.status == JobStatus.DONE
        assert loaded.created_at == 1000.0
        assert loaded.episodes["E01"].percent == 100
        assert Path(loaded.directory) == Path("/v")

    def test_interrupted_job_marked_failed(self, tmp_path):
        p = tmp_path / "web.db"
        m1 = JobManager(db_path=p)
        job = self._make_job(
            status=JobStatus.RUNNING,
            ep_status=JobStatus.RUNNING,
            stage="asr",
            percent=42,
        )
        m1._jobs[job.id] = job
        m1._save_job(job)

        m2 = JobManager(db_path=p)
        loaded = m2.get("abc123")
        assert loaded.status == JobStatus.FAILED
        assert loaded.error
        assert loaded.episodes["E01"].status == JobStatus.FAILED

    def test_segments_roundtrip(self, tmp_path):
        p = tmp_path / "web.db"
        m1 = JobManager(db_path=p)
        m1._save_segments("j1", "E01", [
            {"start": 1.0, "end": 2.0, "text": "hello"},
            {"start": 3.0, "end": 4.0, "text": "world"},
        ])
        # 同一个时间点重复写入应覆盖而非报错
        m1._save_segments("j1", "E01", [
            {"start": 3.0, "end": 4.5, "text": "world!"},
        ])

        m2 = JobManager(db_path=p)
        segs = m2.segments("j1", "E01")
        assert [s["text"] for s in segs] == ["hello", "world!"]
        assert segs[1]["end"] == 4.5
        assert m2.segments("j1", "OTHER") == []

    def test_segments_isolated_per_episode(self, tmp_path):
        m = JobManager(db_path=tmp_path / "web.db")
        m._save_segments("j1", "E01", [
            {"start": 5.0, "end": 6.0, "text": "a"},
        ])
        m._save_segments("j1", "E02", [
            {"start": 5.0, "end": 6.0, "text": "b"},
        ])
        assert m.segments("j1", "E01")[0]["text"] == "a"
        assert m.segments("j1", "E02")[0]["text"] == "b"

    def test_schema_created(self, tmp_path):
        import sqlite3

        p = tmp_path / "web.db"
        JobManager(db_path=p)
        db = sqlite3.connect(str(p))
        names = {
            r[0] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        db.close()
        assert {"jobs", "episodes", "segments"} <= names

    def test_no_db_path(self):
        m = JobManager()
        m._save_segments("j", "e", [{"start": 1, "end": 2, "text": "x"}])
        assert m.segments("j", "e") == []   # 不应报错
        assert m.list_jobs() == []


class TestSegmentAPI:
    """字幕回放接口。"""

    def _submit(self, client, tmp_path):
        f = tmp_path / "E01.mkv"
        f.write_text("")
        res = client.post("/api/jobs", json={"directory": str(f)})
        assert res.status_code == 200
        return res.json()["id"]

    def test_empty_before_processing(self, client, tmp_path):
        job_id = self._submit(client, tmp_path)
        res = client.get(
            f"/api/jobs/{job_id}/episodes/E01/segments"
        )
        assert res.status_code == 200
        assert res.json()["segments"] == []

    def test_unknown_job(self, client):
        res = client.get("/api/jobs/nope/episodes/E01/segments")
        assert res.status_code == 404

    def test_unknown_episode(self, client, tmp_path):
        job_id = self._submit(client, tmp_path)
        res = client.get(
            f"/api/jobs/{job_id}/episodes/NOPE/segments"
        )
        assert res.status_code == 404

    def test_returns_saved_segments(self, client, tmp_path):
        job_id = self._submit(client, tmp_path)
        manager = client.app.state.manager
        manager._save_segments(job_id, "E01", [
            {"start": 2.0, "end": 3.0, "text": "second"},
            {"start": 1.0, "end": 1.5, "text": "first"},
        ])
        res = client.get(
            f"/api/jobs/{job_id}/episodes/E01/segments"
        )
        data = res.json()
        assert [s["text"] for s in data["segments"]] == ["first", "second"]
