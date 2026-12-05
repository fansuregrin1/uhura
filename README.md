# uhura

视频字幕生成工具：**语音识别 → 机器翻译 → 双语字幕**。

## 功能

- 从视频音轨自动生成带精确时间戳的字幕
- 支持多语言翻译，输出双语对照字幕
- 支持 SRT / ASS 两种格式，ASS 可自定义样式
- 各环节可插拔，支持不同的 ASR、翻译后端
- 支持断点续跑与人工修正

> **名称来源**
>
> Uhura 取自《星际迷航：原初系列》中的通讯官乌乎拉（Nyota Uhura），
> 她在舰桥负责监听和翻译来自各方的通讯信号。
> 本项目做的也是类似的工作：接收语音，转换为可读的文字。

## 流水线

```
视频 (.mkv)
   │
   ├─[1] ASR 转写 ─────→ .asr.json                 (ASR 模型原始输出)
   │                     .transcript.en.srt       (源语言字幕)
   │
   ├─[2] LLM 翻译 ─────→ .bilingual.en-zh.srt     (双语)
   │
   └─[3] 样式渲染 ─────→ .bilingual.en-zh.ass     (带样式)
```

产物命名规则：`<视频名>.<内容类型>[.<语言对>].<格式>`

三个环节通过配置文件或命令行选择后端，互不耦合。

## Web UI

命令行之外还提供浏览器界面，适合不熟悉终端的用户。

```bash
# 安装 Web 依赖
uv sync --extra web

# 启动（默认 http://127.0.0.1:20230）
uv run uhura-web

# 局域网访问
uv run uhura-web --host 0.0.0.0 --port 20230

# 换端口
uv run uhura-web --port 8080
```

界面包含：

- **目录浏览器** — 点选视频目录，无需手输路径
- **任务队列** — 提交后台任务，实时查看每集进度
- **实时字幕** — ASR 转写过程中逐句显示识别结果
- **字幕回放** — 处理完成后点任一集可回看完整识别文本
- **取消任务** — 当前集跑完后停止后续处理
- **任务历史** — 任务、单集进度与字幕存入 SQLite
  （`.uhura-web.db`），重启服务后仍可查看和回放

服务默认只监听 `127.0.0.1`，仅本机可访问。输出目录留空时使用
项目根目录下的 `out/`。

技术实现：FastAPI + SSE（Server-Sent Events）推送事件。

| 接口 | 说明 |
|---|---|
| `GET /api/jobs` | 任务列表 |
| `POST /api/jobs` | 提交任务 |
| `POST /api/jobs/{id}/cancel` | 取消任务 |
| `GET /api/stream` | SSE 事件流 |
| `GET /api/jobs/{id}/episodes/{ep}/segments` | 回放某集字幕 |
| `GET /api/browse?path=` | 浏览目录 |
| `GET/PUT /api/config` | 读写配置 |

## 快速开始

```bash
# 转写整季
uv run uhura transcribe "/path/to/Star.Trek.TOS.S01" --out out

# 单集
uv run uhura transcribe video.mkv

# 换术语表
uv run uhura transcribe video.mkv --glossary tos

# 只出 SRT，不生成 ASS
uv run uhura transcribe video.mkv --no-ass
```

子命令必须显式写：`uhura transcribe <target>` 或 `uhura jobs`，
不带子命令会打印用法提示。

## 任务记录

每次运行都会记为一个「任务」，存入 `.uhura.db`（SQLite），
CLI 与 Web UI 共用同一份记录：

```bash
# 查看历史任务
uv run uhura jobs

# 查看某个任务的每集状态与所用选项
uv run uhura jobs show <id>

# 回放某集已保存的字幕
uv run uhura jobs segments <id> <episode>

# 本次不记录
uv run uhura transcribe video.mkv --no-record
```

CLI 跑完的任务可以直接在 Web UI 里看到进度并回放字幕；
反过来在 Web 里提交的任务也能用 `uhura jobs` 查询。

## 人工修正 ASR 错误

ASR 偶尔会漏标点或识别错专名（如把 `Green! Find her.` 识别成 `Green finder.`）。
用补丁文件修正，**不需要重新转写**：

```bash
# 1. 扫描可疑片段（极短时长多词、疑似乱码）
uv run python -m uhura.suspect out/xxx.transcript.en.srt

# 2. 加修正
uv run python -c "
from pathlib import Path
from uhura import fixes
fixes.add(Path('out/xxx'), 298, 'Green finder.', 'Green! Find her.')
"

# 3. 重跑（自动应用补丁，只重做翻译）
uv run uhura transcribe video.mkv --out out
```

补丁文件（`out/xxx.fixes.json`）：

```json
[
  {"index": 298, "original": "Green finder.",
   "corrected": "Green! Find her."},
  {"index": 66, "corrected": ""}
]
```

`corrected` 为空表示**删除该条**（用于清理 Whisper 幻觉）。

## 配置

复制 `uhura.toml.example` 为 `uhura.toml`：

```toml
[asr]
backend = "mlx_whisper"
model = "models/whisper-large-v3-turbo"
language = "en"
word_timestamps = true

[translator]
backend = "deepseek"
model = "deepseek-chat"
target = "zh-Hans"
batch_size = 15
glossary = "star_trek_tos"

[renderer]
srt = true
ass = true
```

配置从当前目录向上查找，也可用 `--config` 指定。

## 术语表

术语表放在**配置文件所在目录**的 `glossaries/` 下，每部剧一个子目录：

```
glossaries/
└── tos/
    ├── tos.toml                      全局术语表
    └── Star.Trek.TOS.S01E01.toml     单集术语表（可选）
```

配置中指定目录名：

```toml
[translator]
glossary = "tos"
```

**留空 `glossary = ""` 则不使用任何术语表。**

### 术语表格式

```toml
name = "星际迷航：原初系列（大陆版）"
target = "zh-Hans"

[persons]
"Captain Kirk" = "柯克舰长"
Spock = "斯波克"

[tech]
warp = "曲速"
phaser = "相位枪"
```

### 单集术语表

按视频名自动匹配，优先级：

1. **完整视频名** — `Star.Trek.TOS.S01E01.The.Man.Trap.toml`
2. **剧名 + 集号** — `Star.Trek.TOS.S01E01.toml`

单集条目的优先级高于全局表（覆盖同名条目）。

配置了 `glossary` 但目录或 `<目录名>.toml` 不存在时会报错。

## 架构

```
src/uhura/
├── core/                   与界面无关的公共层
│   ├── types.py            Segment / Cue / Transcript
│   ├── subtitle.py         SRT 读写
│   ├── registry.py         插件注册表
│   ├── naming.py           产物命名与断点判断（xxx.transcript.en.srt）
│   ├── video.py            视频收集
│   ├── pipeline.py         单集处理（ASR/翻译/渲染）
│   ├── task.py             任务模型与执行（CLI/Web 共用）
│   └── store.py            SQLite 任务库（CLI/Web 共用）
├── asr/                    ASR 后端（可插拔）
├── translator/             翻译后端（可插拔）
├── renderer/               渲染器
├── postprocess.py          转写后处理（幻觉过滤、切句）
├── validate.py             译文校验（术语、漏译）
├── glossary.py             术语表加载
├── config.py               TOML 配置
├── jellyfin.py             Jellyfin 外部字幕命名（视频名.语言.srt）
├── suspect.py              可疑片段检测
├── fixes.py                人工修正补丁
├── web/                    Web UI（可选依赖）
│   ├── __init__.py         uhura-web 入口
│   ├── app.py              FastAPI 路由 + SSE
│   ├── jobs.py             任务管理器（线程/SSE）
│   └── static/             前端（HTML/CSS/JS）
├── cli.py                  命令行（transcribe / jobs）
└── pipeline.py             兼容入口（重新导出 core.*）
```

### 扩展新后端

ASR：

```python
from uhura.core.registry import ASR_REGISTRY, register
from uhura.core.types import Transcript

@register(ASR_REGISTRY, "my_asr")
class MyBackend:
    name = "my_asr"

    def transcribe(self, video, language="en") -> Transcript:
        ...
```

翻译：

```python
from uhura.core.registry import TRANSLATOR_REGISTRY, register

@register(TRANSLATOR_REGISTRY, "my_llm")
class MyTranslator:
    name = "my_llm"

    def translate(self, texts: list[str], context: str = "") -> list[str]:
        ...
```

然后在 `uhura.toml` 里改 `backend` 即可。

## 依赖

- `mlx-whisper` — Apple Silicon GPU 加速的 Whisper
- `ffmpeg` — 音频解码（系统安装）
- DeepSeek API key（`~/.env` 或环境变量 `DEEPSEEK_API_KEY`）

## 开发

```bash
uv run flake8 .
```

## 许可证

[MIT](LICENSE)
