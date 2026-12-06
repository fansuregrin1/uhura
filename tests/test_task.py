#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务模型与 CLI 记录相关测试。"""
import time
from pathlib import Path

import pytest


class TestBuildConfig:
    """任务选项叠加到配置。"""

    def test_empty_options(self):
        from uhura.core.task import build_config

        base = build_config({})
        assert base.asr.language
        assert base.renderer.srt is True

    def test_overrides(self):
        from uhura.core.task import build_config

        cfg = build_config({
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

    def test_blank_string_keeps_config(self):
        from uhura.core.task import build_config

        base = build_config({})
        cfg = build_config({"language": "  ", "asr_model": ""})
        assert cfg.asr.language == base.asr.language
        assert cfg.asr.model == base.asr.model


class TestMakeJob:
    """任务创建。"""

    def test_from_directory(self, tmp_path):
        from uhura.core.task import make_job

        for n in ("b.mkv", "a.mkv"):
            (tmp_path / n).write_text("")
        (tmp_path / "readme.txt").write_text("")
        job = make_job(tmp_path, tmp_path / "out")
        assert [Path(v).name for v in job.videos] == ["a.mkv", "b.mkv"]
        assert set(job.episodes) == {"a", "b"}
        assert job.status.value == "pending"

    def test_single_file(self, tmp_path):
        from uhura.core.task import make_job

        f = tmp_path / "x.mp4"
        f.write_text("")
        job = make_job(f, tmp_path / "out")
        assert len(job.videos) == 1
        assert list(job.episodes) == ["x"]

    def test_empty_directory(self, tmp_path):
        from uhura.core.task import make_job

        with pytest.raises(ValueError):
            make_job(tmp_path, tmp_path / "out")

    def test_options_recorded(self, tmp_path):
        from uhura.core.task import make_job

        (tmp_path / "a.mkv").write_text("")
        job = make_job(tmp_path, tmp_path / "out", options={"language": "ja"})
        assert job.options == {"language": "ja"}


class TestJobInit:
    """Job 初始化不应覆盖已有单集状态。"""

    def test_keeps_existing_episodes(self, tmp_path):
        from uhura.core.task import EpisodeState, Job, JobStatus

        video = tmp_path / "E01.mkv"
        job = Job(
            id="123",
            directory=tmp_path,
            out_dir=tmp_path / "o",
            videos=[video],
            episodes={"E01": EpisodeState(
                name="E01", status=JobStatus.DONE, percent=100,
            )},
        )
        assert job.episodes["E01"].status == JobStatus.DONE
        assert job.episodes["E01"].percent == 100

    def test_fills_missing_episodes(self, tmp_path):
        from uhura.core.task import Job, JobStatus

        video = tmp_path / "E02.mkv"
        job = Job(
            id="123",
            directory=tmp_path,
            out_dir=tmp_path / "o",
            videos=[video],
        )
        assert job.episodes["E02"].status == JobStatus.PENDING


class TestStorePid:
    """进程存活判断，避免误标其他进程的任务。"""

    def _store(self, tmp_path):
        from uhura.core.store import JobStore

        return JobStore(tmp_path / "t.db")

    def _add_job(self, store, job_id, pid):
        from uhura.core.task import EpisodeState, Job, JobStatus

        job = Job(
            id=job_id,
            directory=Path("/v"),
            out_dir=Path("/o"),
            videos=[],
            status=JobStatus.RUNNING,
            episodes={"E1": EpisodeState(
                name="E1", status=JobStatus.RUNNING
            )},
        )
        from uhura.core.task import job_dict

        store.save_job(job_dict(job))
        store.set_pid(job_id, pid)

    def test_alive_pid_not_marked(self, tmp_path):
        import os

        store = self._store(tmp_path)
        self._add_job(store, "100000000000000001", os.getpid())
        assert store.mark_interrupted() == 0
        assert store.snapshot_jobs()[0]["status"] == "running"

    def test_dead_pid_marked(self, tmp_path):
        store = self._store(tmp_path)
        self._add_job(store, "100000000000000002", 999999999)
        assert store.mark_interrupted() == 1
        d = store.snapshot_jobs()[0]
        assert d["status"] == "failed"
        assert d["episodes"][0]["status"] == "failed"

    def test_episode_segments_counted(self, tmp_path):
        store = self._store(tmp_path)
        self._add_job(store, "100000000000000003", 999999999)
        store.save_segments("100000000000000003", "E1", [
            {"start": 1.0, "end": 2.0, "text": "a"},
            {"start": 3.0, "end": 4.0, "text": "b"},
        ])
        d = store.snapshot_jobs()[0]
        assert d["episodes"][0]["segments"] == 2


class TestCLIParser:
    """命令行子命令解析。"""

    def test_jobs_subcommand(self, monkeypatch):
        import sys

        import uhura.cli as cli

        captured = {}

        def fake_cmd(args):
            captured["action"] = args.action
            captured["job_id"] = args.job_id

        monkeypatch.setattr(cli, "_cmd_jobs", fake_cmd)
        monkeypatch.setattr(
            sys, "argv", ["uhura", "jobs", "show", "abc"]
        )
        cli.main()
        assert captured == {"action": "show", "job_id": "abc"}

    def test_transcribe_is_a_subcommand(self, monkeypatch):
        """强制使用子命令：不带子命令时打印帮助并退出。"""
        import sys

        import pytest

        import uhura.cli as cli

        # argparse 对未知子命令会以 SystemExit(2) 退出
        monkeypatch.setattr(sys, "argv", ["uhura", "/tmp/x"])
        with pytest.raises(SystemExit) as ei:
            cli.main()
        assert ei.value.code == 2

    def test_no_args_shows_help(self, monkeypatch):
        import sys

        import pytest

        import uhura.cli as cli

        monkeypatch.setattr(sys, "argv", ["uhura"])
        with pytest.raises(SystemExit) as ei:
            cli.main()
        assert ei.value.code == 1

    def test_list_default(self, monkeypatch):
        import sys

        import uhura.cli as cli

        captured = {}

        def fake_cmd(args):
            captured["action"] = args.action

        monkeypatch.setattr(cli, "_cmd_jobs", fake_cmd)
        monkeypatch.setattr(sys, "argv", ["uhura", "jobs"])
        cli.main()
        assert captured["action"] == "list"


class TestFmtTime:
    """时间格式化。"""

    def test_format(self):
        from uhura.cli import fmt_time

        assert fmt_time(65.5) == "01:05.500"
        assert fmt_time(0) == "00:00.000"
        assert time.strftime("%H")  # 环境可用


class TestDefaultDbPath:
    """数据库位置。"""

    def test_points_to_db_file(self):
        from uhura.cli import default_db_path

        p = default_db_path()
        assert p.name == ".uhura.db"
        assert p.is_absolute()
