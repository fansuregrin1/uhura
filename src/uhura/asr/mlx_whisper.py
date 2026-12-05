#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mlx-whisper 后端。

Apple Silicon 上通过 MLX 框架跑 Whisper，GPU 加速。
"""
from __future__ import annotations

import contextlib
import re
import sys
from pathlib import Path
from typing import Callable

from uhura.core.registry import ASR_REGISTRY, register
from uhura.core.types import Segment, Transcript, Word
from uhura.postprocess import postprocess

DEFAULT_MODEL = "models/whisper-large-v3-turbo"


@register(ASR_REGISTRY, "mlx_whisper")
class MlxWhisperBackend:
    """mlx_whisper 实现的 ASR 后端。"""

    name = "mlx_whisper"

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        word_timestamps: bool = True,
        hallucination_threshold: float = 2.0,
        post: bool = True,
        verbose: bool = True,
        initial_prompt: str = "",
        on_segment: Callable[[dict], None] | None = None,
    ):
        """
        Args:
            model: 本地模型目录或 HF repo id。
            word_timestamps: 是否请求词级时间戳。
            hallucination_threshold: 静音多久视为无对白（秒）。
            post: 是否跑内置后处理。
            verbose: 是否打印段数统计。
            initial_prompt: 上下文提示，帮助识别专名和标点；
                空串表示不提供提示。
            on_segment: 实时段落回调。非 None 时启用 verbose 输出并
                解析每段，回调 {"start", "end", "text"}。
        """
        self.model = model
        self.word_timestamps = word_timestamps
        self.hallucination_threshold = hallucination_threshold
        self.post = post
        self.verbose = verbose
        self.initial_prompt = initial_prompt
        self.on_segment = on_segment

    def transcribe(self, video: Path, language: str = "en") -> Transcript:
        """转写视频音轨。"""
        import mlx_whisper

        video = Path(video)
        print(f"转写: {video.name}", flush=True)

        # 启用实时输出时用 verbose=True，并拦截 stdout 解析段落
        stream = _SegmentStream(self.on_segment) \
            if self.on_segment is not None else None

        with contextlib.redirect_stdout(stream) if stream else \
                contextlib.nullcontext():
            result = mlx_whisper.transcribe(
                str(video),
                path_or_hf_repo=self.model,
                language=language,
                verbose=stream is not None,
                word_timestamps=self.word_timestamps,
                condition_on_previous_text=False,
                hallucination_silence_threshold=(
                    self.hallucination_threshold
                ),
                initial_prompt=self.initial_prompt or None,
            )

        segs = _to_segments(result.get("segments", []))
        segment_count = len(segs)

        if self.post:
            segs = postprocess(segs)
            if self.verbose:
                print(
                    f"ASR 段数: {segment_count} → 后处理段数: {len(segs)}",
                    flush=True,
                )

        return Transcript(
            segments=segs,
            language=result.get("language", language),
            asr_output=result,
            source=video,
            backend=self.name,
            asr_segment_count=segment_count,
        )


class _SegmentStream:
    """拦截 mlx_whisper 的 verbose 输出，解析成结构化段落。

    输出格式：
        [00:05.240 --> 00:08.600]  Captain's log, stardate 1513.1.

    不匹配的行转回原 stdout，避免丢失其他输出。
    """

    PATTERN = re.compile(
        r"\[(\d+):(\d+)\.(\d+) --> (\d+):(\d+)\.(\d+)\]\s*(.+)"
    )

    def __init__(self, on_segment: Callable[[dict], None]):
        self.on_segment = on_segment
        self._buf = ""
        self._orig = sys.stdout

    def write(self, text: str) -> int:
        self._buf += text
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            m = self.PATTERN.match(line.strip())
            if m:
                g = m.groups()
                # 格式是 [mm:ss.mmm]，第三组是毫秒
                start = int(g[0]) * 60 + int(g[1]) + int(g[2]) / 1000
                end = int(g[3]) * 60 + int(g[4]) + int(g[5]) / 1000
                self.on_segment({
                    "start": start,
                    "end": end,
                    "text": g[6].strip(),
                })
            elif line.strip():
                # 非段落行透传（如 tqdm 的进度）
                self._orig.write(line + "\n")
                self._orig.flush()
        return len(text)

    def flush(self) -> None:
        self._orig.flush()


def _to_segments(raw_segments: list[dict]) -> list[Segment]:
    """把 mlx_whisper 的原始段转成统一的 Segment。"""
    out: list[Segment] = []
    for r in raw_segments:
        words = [
            Word(
                word=w.get("word", ""),
                start=float(w.get("start", 0.0)),
                end=float(w.get("end", 0.0)),
            )
            for w in (r.get("words") or [])
        ]
        out.append(Segment(
            start=float(r.get("start", 0.0)),
            end=float(r.get("end", 0.0)),
            text=r.get("text", ""),
            words=words,
        ))
    return out
