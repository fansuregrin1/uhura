#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DeepSeek 后端。

deepssek 走标准 OpenAI 兼容接口。
"""
import json
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "https://api.deepseek.com"

# 所有影视翻译的通用要求（与具体作品无关）
BASE_SYSTEM_PROMPT = """你是专业的影视字幕翻译。

翻译要求：
1. 只输出译文，不要解释、不要加引号、不要加序号
2. 保持原文的语气和风格，符合中文影视字幕的表达习惯
3. 每行原文对应一行译文，不要合并或拆分
4. 【重要】专有名词处理：
   - 人名、地名、船名必须音译成中文，绝不能译成普通名词。
     例如 Crater 是姓氏，应译「克雷特」，绝不能译成「弹坑」「陨石坑」；
     Baker 作为人名应译「贝克」，不是「面包师」。
   - 若原文是单独出现的名字（如 "Crater!"），同样译成人名。
   - 缩写/称呼（Mr. / Mrs. / Dr. / Professor）译成「先生 / 夫人 / 医生 / 教授」
5. 不要添加原文里没有的内容
6. 同一专有名词在全片中必须用同一个译名"""


class DeepSeekBackend:
    """DeepSeek Chat API 后端。"""

    name = "deepseek"

    def __init__(
        self,
        model: str = "deepseek-chat",
        api_key: str = "",
        base_url: str = DEFAULT_BASE_URL,
        system_prompt: str = "",
        temperature: float = 0.3,
        max_tokens: int = 4000,
        retries: int = 3,
    ):
        self.model = model
        self.api_key = api_key or load_api_key()
        self.base_url = base_url.rstrip("/")
        self.system_prompt = system_prompt or BASE_SYSTEM_PROMPT
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.retries = retries

    def translate(self, texts: list[str], context: str = "") -> list[str]:
        """批量翻译。context 作为额外的系统提示（术语表）。"""
        if not texts:
            return []

        numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(texts))
        user_msg = (
            "翻译下面这些字幕行。输入是编号列表，"
            "输出必须也是同样编号的列表，每条一行，编号与原文严格对应：\n\n"
            + numbered
        )

        system = "\n\n".join(filter(None, [self.system_prompt, context]))

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_msg},
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }

        return self._request(payload, len(texts))

    def _request(self, payload: dict, expect: int) -> list[str]:
        import time

        last_err = ""
        for attempt in range(self.retries):
            try:
                req = urllib.request.Request(
                    f"{self.base_url}/chat/completions",
                    data=json.dumps(payload).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {self.api_key}",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=120) as resp:
                    data = json.loads(resp.read().decode())
                content = data["choices"][0]["message"]["content"].strip()
                parsed = parse_numbered(content, expect)
                if parsed:
                    return parsed
                last_err = "输出解析失败"
            except Exception as e:  # noqa: BLE001
                last_err = str(e)
            # 指数退避：2s → 4s → 8s，上限 10s
            time.sleep(min(2 ** (attempt + 1), 10))

        raise RuntimeError(f"DeepSeek 调用失败: {last_err}")


def parse_numbered(content: str, expected: int) -> list[str] | None:
    """解析 '1. xxx' 格式的输出。"""
    import re

    got: dict[int, str] = {}
    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(\d+)[.、)]\s*(.+)$", line)
        if m:
            idx = int(m.group(1)) - 1
            if 0 <= idx < expected:
                got[idx] = m.group(2).strip()

    if len(got) != expected:
        return None
    out = [got.get(i, "") for i in range(expected)]
    return None if any(not t for t in out) else out


def load_api_key() -> str:
    """从环境变量或 ~/.env 读取 DeepSeek key。"""
    import os

    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    env_path = Path.home() / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if line.strip().startswith("DEEPSEEK_API_KEY"):
                _, _, val = line.partition("=")
                val = val.strip().strip('"').strip("'")
                if val:
                    return val
    raise SystemExit("未找到 DEEPSEEK_API_KEY（环境变量或 ~/.env）")
