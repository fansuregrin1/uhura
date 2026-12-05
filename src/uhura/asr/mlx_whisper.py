#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mlx-whisper 后端。

Apple Silicon 上通过 MLX 框架跑 Whisper，GPU 加速。
"""
from __future__ import annotations

from pathlib import Path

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
        """
        self.model = model
        self.word_timestamps = word_timestamps
        self.hallucination_threshold = hallucination_threshold
        self.post = post
        self.verbose = verbose
        self.initial_prompt = initial_prompt

    def transcribe(self, video: Path, language: str = "en") -> Transcript:
        """转写视频音轨。"""
        import mlx_whisper

        video = Path(video)
        print(f"转写: {video.name}", flush=True)

        result = mlx_whisper.transcribe(
            str(video),
            path_or_hf_repo=self.model,
            language=language,
            verbose=False,
            word_timestamps=self.word_timestamps,
            condition_on_previous_text=False,
            hallucination_silence_threshold=self.hallucination_threshold,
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
