"""uhura —— 视频字幕生成工具。

将视频的语音转录为源语言字幕，翻译成目标语言，并输出可用的字幕文件。

处理流程：
    1. 语音识别（ASR）：视频音轨 → 带时间戳的源语言字幕
    2. 翻译：源语言字幕 → 双语字幕
    3. 渲染：输出 SRT / ASS 格式

各环节通过可插拔后端实现，具体实现在配置文件中指定。

主要模块：
    uhura.cli              命令行入口（transcribe / jobs）
    uhura.core             与界面无关的公共层
    uhura.asr              语音识别后端
    uhura.translator       翻译后端
    uhura.renderer         字幕渲染
    uhura.config           配置加载
    uhura.web              Web UI（可选依赖）
"""
__version__ = "0.1.0"


def main() -> None:
    """包级入口，等价于 `uhura` 命令。"""
    from uhura.cli import main as cli_main

    cli_main()
