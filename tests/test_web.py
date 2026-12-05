#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Web API 测试（不启动真实服务器）。"""
import pytest

from uhura.web.app import create_app

TestClient = pytest.importorskip("fastapi.testclient").TestClient


@pytest.fixture
def client(tmp_path):
    """测试客户端。"""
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

    def test_submit_not_a_dir(self, client, tmp_path):
        f = tmp_path / "a.mkv"
        f.write_text("")
        res = client.post("/api/jobs", json={
            "directory": str(f),
            "out_dir": "out",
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
