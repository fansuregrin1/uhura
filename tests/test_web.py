#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Web API 测试（不启动真实服务器）。

Web 是可选依赖（uhura[web]），未安装时整个模块跳过。
"""
from pathlib import Path

import pytest

# 必须先于 uhura.web.app 导入：后者依赖 FastAPI
pytest.importorskip("fastapi")
TestClient = pytest.importorskip("fastapi.testclient").TestClient

from uhura.web.app import create_app  # noqa: E402
from uhura.web.jobs import (  # noqa: E402
    EpisodeState,
    Job,
    JobManager,
    JobStatus,
)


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
            id="123456789012345678",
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
        loaded = m2.get("123456789012345678")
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
        loaded = m2.get("123456789012345678")
        assert loaded.status == JobStatus.FAILED
        assert loaded.error
        assert loaded.episodes["E01"].status == JobStatus.FAILED

    def _job_with_eps(self, m, names):
        job = self._make_job()
        job.id = "111111111111111111"
        job.episodes = {
            n: EpisodeState(name=n, status=JobStatus.RUNNING)
            for n in names
        }
        m._jobs[job.id] = job
        m._save_job(job)
        return job

    def test_segments_roundtrip(self, tmp_path):
        p = tmp_path / "web.db"
        m1 = JobManager(db_path=p)
        self._job_with_eps(m1, ["E01"])
        m1._save_segments("111111111111111111", "E01", [
            {"start": 1.0, "end": 2.0, "text": "hello"},
            {"start": 3.0, "end": 4.0, "text": "world"},
        ])
        # 同一个时间点重复写入应覆盖而非报错
        m1._save_segments("111111111111111111", "E01", [
            {"start": 3.0, "end": 4.5, "text": "world!"},
        ])

        m2 = JobManager(db_path=p)
        segs = m2.segments("111111111111111111", "E01")
        assert [s["text"] for s in segs] == ["hello", "world!"]
        assert segs[1]["end"] == 4.5
        assert m2.segments("111111111111111111", "OTHER") == []

    def test_segments_isolated_per_episode(self, tmp_path):
        m = JobManager(db_path=tmp_path / "web.db")
        self._job_with_eps(m, ["E01", "E02"])
        m._save_segments("111111111111111111", "E01", [
            {"start": 5.0, "end": 6.0, "text": "a"},
        ])
        m._save_segments("111111111111111111", "E02", [
            {"start": 5.0, "end": 6.0, "text": "b"},
        ])
        assert m.segments("111111111111111111", "E01")[0]["text"] == "a"
        assert m.segments("111111111111111111", "E02")[0]["text"] == "b"

    def test_segments_reference_episode_id(self, tmp_path):
        """segments 只存 episode_id，不重复存长视频名。"""
        import sqlite3

        p = tmp_path / "web.db"
        m = JobManager(db_path=p)
        self._job_with_eps(m, ["A.Very.Long.Video.Name.S01E01"])
        m._save_segments("111111111111111111", "A.Very.Long.Video.Name.S01E01", [
            {"start": 1.0, "end": 2.0, "text": "x"},
        ])
        db = sqlite3.connect(str(p))
        cols = [r[1] for r in db.execute("PRAGMA table_info(segments)")]
        row = db.execute(
            "SELECT episode_id, typeof(episode_id) AS t FROM segments"
        ).fetchone()
        ep = db.execute(
            "SELECT episode_id FROM episodes"
        ).fetchone()
        db.close()
        # 只存业务 key，不重复存长视频名
        assert "episode" not in cols and "job_id" not in cols
        assert row[0] == ep[0]
        # 库内为 64 位整数（SQLite INTEGER），API 层再转字符串
        assert row[1] == "integer"
        assert isinstance(row[0], int) and 2**53 < row[0] < 2**63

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


class TestOptionsAPI:
    """下拉候选项接口。"""

    def test_lists_backends(self, client):
        res = client.get("/api/options")
        assert res.status_code == 200
        data = res.json()
        assert "mlx_whisper" in data["asr_backends"]
        assert "deepseek" in data["translator_backends"]
        assert "deepseek-chat" in data["translator_models"]
        assert "en" in data["languages"]

    def test_has_defaults(self, client):
        data = client.get("/api/options").json()
        d = data["defaults"]
        for key in (
            "asr_backend", "asr_model", "language",
            "translator_backend", "translator_model", "target",
            "glossary", "batch_size", "render_srt", "render_ass",
            "force",
        ):
            assert key in d
        assert d["force"] is False


class TestJobOptions:
    """任务级选项。"""

    def _submit(self, client, tmp_path, options=None):
        f = tmp_path / "a.mkv"
        f.write_text("")
        res = client.post("/api/jobs", json={
            "directory": str(f),
            "options": options or {},
        })
        assert res.status_code == 200
        return res.json()

    def test_options_stored_on_job(self, client, tmp_path):
        job = self._submit(client, tmp_path, {
            "language": "ja",
            "target": "zh-Hant",
            "force": True,
        })
        assert job["options"]["language"] == "ja"
        assert job["options"]["target"] == "zh-Hant"
        assert job["options"]["force"] is True

    def test_options_defaults(self, client, tmp_path):
        job = self._submit(client, tmp_path)
        opts = job["options"]
        assert opts["language"] == ""
        assert opts["render_srt"] is True
        assert opts["render_ass"] is True
        assert opts["force"] is False

    def test_options_survive_reload(self, client, tmp_path, monkeypatch):
        import uhura.web.app as web_app

        db = tmp_path / "reload.db"
        monkeypatch.setattr(web_app, "JOB_DB_PATH", db)
        app1 = web_app.create_app()
        c1 = TestClient(app1)
        f = tmp_path / "b.mkv"
        f.write_text("")
        res = c1.post("/api/jobs", json={
            "directory": str(f),
            "options": {"asr_model": "custom-model"},
        })
        job_id = res.json()["id"]

        app2 = web_app.create_app()
        c2 = TestClient(app2)
        data = c2.get(f"/api/jobs/{job_id}").json()
        assert data["options"]["asr_model"] == "custom-model"


class TestBuildConfig:
    """选项叠加到配置。"""

    def test_empty_keeps_config(self, tmp_path, monkeypatch):
        from uhura.core.task import build_config

        cfg = build_config({})
        assert cfg.asr.language          # 保持配置文件的值

    def test_overrides(self):
        from uhura.core.task import build_config

        cfg = build_config({
            "asr_backend": "mlx_whisper",
            "asr_model": "m1",
            "language": "ja",
            "translator_model": "deepseek-reasoner",
            "target": "zh-Hant",
            "glossary": "tos",
            "batch_size": 7,
            "render_srt": False,
            "render_ass": False,
        })
        assert cfg.asr.model == "m1"
        assert cfg.asr.language == "ja"
        assert cfg.translator.model == "deepseek-reasoner"
        assert cfg.translator.target == "zh-Hant"
        assert cfg.translator.glossary == "tos"
        assert cfg.translator.batch_size == 7
        assert cfg.renderer.srt is False
        assert cfg.renderer.ass is False

    def test_blank_string_ignored(self):
        from uhura.core.task import build_config

        base = build_config({})
        cfg = build_config({"language": "  ", "asr_model": ""})
        assert cfg.asr.language == base.asr.language
        assert cfg.asr.model == base.asr.model


class TestSchemaGuard:
    """旧版本表结构应明确报错，而不是静默出错。"""

    def test_old_jobs_schema_rejected(self, tmp_path):
        import sqlite3

        import pytest

        p = tmp_path / "old.db"
        db = sqlite3.connect(str(p))
        db.execute("""
            CREATE TABLE jobs (
                id TEXT PRIMARY KEY, directory TEXT NOT NULL,
                out_dir TEXT NOT NULL, status TEXT NOT NULL,
                created_at REAL NOT NULL,
                cancelled INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT ''
            )
        """)
        db.commit()
        db.close()

        with pytest.raises(RuntimeError, match="删除"):
            JobManager(db_path=p)


class TestCrossProcessSync:
    """其他进程（如 CLI）写入的进度，Web 读取时应能看到。"""

    def test_external_job_visible(self, client, tmp_path, monkeypatch):
        from uhura.core.task import (
            EpisodeState, Job, JobStatus, job_dict,
        )
        from uhura.core.store import JobStore
        import uhura.web.app as web_app

        store = JobStore(web_app.JOB_DB_PATH)
        job = Job(
            id="123456789012345678",
            directory=tmp_path,
            out_dir=tmp_path / "out",
            videos=[],
            status=JobStatus.RUNNING,
            episodes={"E01": EpisodeState(
                name="E01", status=JobStatus.RUNNING,
                stage="asr", percent=42,
            )},
        )
        # 模拟 CLI：直接写库，不经过 Web 的 manager
        store.save_job(job_dict(job))
        store.save_segments(job.id, "E01", [
            {"start": 1.0, "end": 2.0, "text": "hello"},
        ])

        res = client.get("/api/jobs")
        assert res.status_code == 200
        jobs = res.json()
        assert len(jobs) == 1
        assert jobs[0]["id"] == job.id
        assert jobs[0]["status"] == "running"
        assert jobs[0]["episodes"][0]["percent"] == 42
        assert jobs[0]["episodes"][0]["segments"] == 1

    def test_external_progress_updates(self, client, tmp_path):
        from uhura.core.task import (
            EpisodeState, Job, JobStatus, job_dict,
        )
        from uhura.core.store import JobStore
        import uhura.web.app as web_app

        store = JobStore(web_app.JOB_DB_PATH)
        job = Job(
            id="123456789012345679",
            directory=tmp_path,
            out_dir=tmp_path / "out",
            videos=[],
            status=JobStatus.RUNNING,
            episodes={"E01": EpisodeState(name="E01")},
        )
        store.save_job(job_dict(job))

        first = client.get(f"/api/jobs/{job.id}").json()
        assert first["episodes"][0]["percent"] == 0

        # 外部进程推进进度
        job.episodes["E01"].status = JobStatus.DONE
        job.episodes["E01"].percent = 100
        store.save_job(job_dict(job))

        second = client.get(f"/api/jobs/{job.id}").json()
        assert second["episodes"][0]["percent"] == 100
        assert second["episodes"][0]["status"] == "done"


class TestEpisodeKeyStable:
    """重新提交同一任务时，单集 key 应保持不变，字幕不丢。"""

    def test_resubmit_keeps_episode_id(self, tmp_path):
        from uhura.core.task import (
            EpisodeState, Job, JobStatus, job_dict,
        )
        from uhura.core.store import JobStore

        store = JobStore(tmp_path / "t.db")
        job = Job(
            id="555000111222333444",
            directory=tmp_path,
            out_dir=tmp_path / "o",
            videos=[],
            status=JobStatus.RUNNING,
            episodes={"E01": EpisodeState(name="E01")},
        )
        store.save_job(job_dict(job))
        store.save_segments(job.id, "E01", [
            {"start": 1.0, "end": 2.0, "text": "x"},
        ])
        first = store.snapshot_jobs()[0]["episodes"][0]["id"]

        # 同名集、新建 EpisodeState（key 不同）
        again = Job(
            id=job.id,
            directory=tmp_path,
            out_dir=tmp_path / "o",
            videos=[],
            status=JobStatus.DONE,
            episodes={"E01": EpisodeState(
                name="E01", status=JobStatus.DONE, percent=100,
            )},
        )
        store.save_job(job_dict(again))

        ep = store.snapshot_jobs()[0]["episodes"][0]
        assert ep["id"] == first          # key 不变
        assert ep["percent"] == 100
        assert store.load_segments(job.id, "E01")[0]["text"] == "x"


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
