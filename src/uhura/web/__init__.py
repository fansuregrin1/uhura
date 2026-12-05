#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""uhura Web UI。

启动：
    uv sync --extra web
    uv run uhura-web

默认 http://127.0.0.1:20230
"""
from __future__ import annotations

import argparse
import sys


def main() -> None:
    """命令行入口。"""
    ap = argparse.ArgumentParser(
        prog="uhura-web",
        description="uhura Web UI",
    )
    ap.add_argument(
        "--host", default="127.0.0.1",
        help="监听地址（默认 127.0.0.1，局域网访问用 0.0.0.0）",
    )
    ap.add_argument(
        "--port", type=int, default=20230,
        help="监听端口（默认 20230）",
    )
    ap.add_argument(
        "--reload", action="store_true",
        help="开发模式：代码变更自动重载",
    )
    args = ap.parse_args()

    try:
        import uvicorn
    except ImportError:
        print(
            "缺少 Web 依赖。请先安装：\n"
            "  uv sync --extra web",
            file=sys.stderr,
        )
        sys.exit(1)

    from uhura.web.app import create_app

    app = create_app(host=args.host, port=args.port)

    print(f"uhura Web UI: http://{args.host}:{args.port}")
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
