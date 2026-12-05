from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import hashlib
import json
import mimetypes
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

import folder_paths
from aiohttp import web
from server import PromptServer


USER_DEFAULT_DIR = Path(__file__).resolve().parents[2] / "user" / "default"
DEEPSEEK_ENV_PATH = USER_DEFAULT_DIR / "deepseek_api.env"
ARK_ENV_PATH = USER_DEFAULT_DIR / "doubao_vision_api.env"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
OFFICIAL_DEEPSEEK_MODEL = "deepseek-v4-flash"
DEFAULT_VISION_MODEL = "doubao-seed-2-1-pro-260628"
DEFAULT_VISION_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
MAX_VISION_IMAGE_BYTES = 16 * 1024 * 1024
MAX_VISION_NOTE_CHARS = 3200
VISION_CACHE_DIR = USER_DEFAULT_DIR / "minimax_h3_vision_cache"
PROMPT_API_CONFIG_VERSION = 5
PROMPT_API_CONFIG_LOCK = threading.RLock()
PROMPT_API_FORMATS = {"openai", "responses", "gemini", "ollama", "local"}
PROMPT_API_MAX_MODELS = 500
PROMPT_API_MAX_OUTPUT_TOKENS = 6000
_DEFAULT_SKILL_DIR = Path(__file__).resolve().parents[1] / "nanfeng_prompt_nodes" / "storyboard-skill"
# 允许挂载自己的本地 SKILL：设 H3_SKILL_DIR 指向含 SKILL.md 的目录即可覆盖
STORYBOARD_SKILL_DIR = Path(os.environ.get("H3_SKILL_DIR", "").strip() or _DEFAULT_SKILL_DIR)
STORYBOARD_VISION_CACHE_DIR = USER_DEFAULT_DIR / "minimax_h3_storyboard_vision_cache"
STORYBOARD_VISION_CACHE_LIMIT = 64
STORYBOARD_VISION_CACHE_VERSION = "v2-image-media-attached"
STORYBOARD_MODES = {
    "ref2va": "多参 Ref2VA",
    "i2va": "I2VA（首帧生视频）",
    "t2va": "T2VA（文生视频）",
    "fl2va": "FL2VA（首尾帧生视频）",
    "l2va": "L2VA（尾帧生视频）",
}
STORYBOARD_TARGET_CHARS_DEFAULT = 7000
STORYBOARD_DIALOGUE_RATE_MIN = 3.5
STORYBOARD_DIALOGUE_RATE_MAX = 4.5
STORYBOARD_AUTO_MAX_SEGMENTS = 64
_STORYBOARD_JOBS: dict[str, dict[str, Any]] = {}
_STORYBOARD_JOB_LOCK = threading.Lock()


class StoryboardCancelled(RuntimeError):
    pass


class StoryboardParseError(RuntimeError):
    def __init__(self, message: str, result: dict[str, Any]):
        super().__init__(message)
        self.result = result


class _RequestAbortController:
    """Owns live upstream responses so DELETE can close the real model stream."""

    def __init__(self) -> None:
        self.event = threading.Event()
        self._lock = threading.Lock()
        self._responses: set[Any] = set()

    def raise_if_cancelled(self) -> None:
        if self.event.is_set():
            raise StoryboardCancelled("分镜生成已终止")

    def track(self, response: Any) -> None:
        with self._lock:
            self.raise_if_cancelled()
            self._responses.add(response)

    def untrack(self, response: Any) -> None:
        with self._lock:
            self._responses.discard(response)

    def cancel(self) -> int:
        self.event.set()
        with self._lock:
            responses = list(self._responses)
        closed = 0
        for response in responses:
            try:
                response.close()
                closed += 1
            except Exception:
                pass
        return closed

VISION_SYSTEM_PROMPT = """You are an auxiliary vision model for a MiniMax H3 video-prompt writer.
Analyze only what is visibly supported by the supplied image. Do not invent identity, motion, backstory, or hidden details.
Describe people carefully, including apparent gender presentation only when visually clear, plus clothing, hair, pose, expression, framing, environment, lighting, readable text, and important object relationships.
Return only one valid JSON object without Markdown."""

BASE_TEMPLATE = """integrated_multimodal_description: [Shot 1] 按时间顺序详细描述目标视频的画面和声音。

overall_soundscape: 描述连续的环境氛围和物理动作声音。

non_diegetic_music: 描述只有观众能听到的背景音乐；没有则写 N/A。"""

BASE_TEMPLATE_EN = """integrated_multimodal_description: [Shot 1] Describe the target video's visuals and sounds in chronological order.

overall_soundscape: Describe the continuous ambience and physical action sounds.

non_diegetic_music: Describe music heard only by the audience; use N/A when absent."""

REF_TEMPLATE = """subject_definitions:
定义下文使用的每个主体、图片、视频和音频引用标签。

summary:
[reference generation] 概述目标视频以及各引用素材之间的关系。

retention_analysis:
描述每个引用标签的内容如何被保留、迁移或借鉴。

detailed_description:
按播放顺序逐镜头描述目标视频，包括构图、主体、环境、动作、镜头、声音和引用标签。

overall_soundscape: 描述贯穿视频的环境氛围和物理声音。

non_diegetic_music: 描述只有观众能听到的背景音乐；没有则写 N/A。"""

REF_TEMPLATE_EN = """subject_definitions:
Define every subject, image, video, and audio reference label used below.

summary:
[reference generation] Summarize the target video and the relationships among all referenced media.

retention_analysis:
Describe how the content of every reference label is retained, transferred, or adapted.

detailed_description:
Describe the target video shot by shot in playback order, including composition, subjects, environment, actions, camera, sound, and reference labels.

overall_soundscape: Describe the ambience and physical sounds throughout the video.

non_diegetic_music: Describe music heard only by the audience; use N/A when absent."""


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _read_deepseek_env() -> dict[str, str]:
    return _read_env_file(DEEPSEEK_ENV_PATH)


def _prompt_api_config_path() -> Path:
    # Keep the private settings beside this merged package. The file is
    # intentionally ignored by Git, but survives normal source updates.
    return Path(__file__).resolve().with_name("prompt_optimizer.json")


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    if value is None:
        return default
    return bool(value)


def _normalize_prompt_api_config(value: Any) -> dict[str, Any]:
    source = value if isinstance(value, dict) else {}
    def provider(prefix: str) -> dict[str, Any]:
        key = f"{prefix}_" if prefix else ""
        api_format = str(source.get(f"{key}api_format") or "openai").strip().lower()
        if api_format not in PROMPT_API_FORMATS:
            api_format = "openai"
        available_models: list[str] = []
        for item in source.get(f"{key}available_models") or []:
            model_id = str(item or "").strip()
            if model_id and model_id not in available_models:
                available_models.append(model_id)
            if len(available_models) >= PROMPT_API_MAX_MODELS:
                break
        selected_model = str(source.get(f"{key}model") or "").strip()
        if selected_model and selected_model not in available_models:
            available_models.insert(0, selected_model)
        return {
            f"{key}api_format": api_format,
            f"{key}api_url": str(source.get(f"{key}api_url") or "").strip(),
            f"{key}api_key": str(source.get(f"{key}api_key") or ""),
            f"{key}model": selected_model,
            f"{key}available_models": available_models,
        }
    return {
        "version": PROMPT_API_CONFIG_VERSION,
        **provider(""),
        **provider("vision"),
        "read_media": _as_bool(source.get("read_media"), False),
        "optimize_on_run": _as_bool(source.get("optimize_on_run"), False),
        # 默认不勾：本地模型重载要十几秒，默认"立即卸载"会让每次生成都很慢。
        # 跑视频前 ReleaseBeforeSampling 会自动释放，不需要靠这个开关兜底。
        "unload_ollama_after_optimize": _as_bool(source.get("unload_ollama_after_optimize"), False),
    }


def _prompt_api_ready(settings: dict[str, Any]) -> bool:
    """当前配置是否足以发起请求。

    本地 GGUF 走进程内推理，没有 API 地址，只要有模型就算就绪；
    其余格式仍然要求「地址 + 模型」齐全。
    """
    if not str(settings.get("model") or "").strip():
        return False
    if str(settings.get("api_format") or "").strip().lower() == "local":
        return True
    return bool(str(settings.get("api_url") or "").strip())


def _read_prompt_api_config() -> dict[str, Any]:
    path = _prompt_api_config_path()
    with PROMPT_API_CONFIG_LOCK:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, TypeError, ValueError, json.JSONDecodeError):
            payload = {}
    return _normalize_prompt_api_config(payload)


def _write_prompt_api_config(value: Any) -> dict[str, Any]:
    normalized = _normalize_prompt_api_config(value)
    path = _prompt_api_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = ""
    with PROMPT_API_CONFIG_LOCK:
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=".prompt_api.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary_path = handle.name
                json.dump(normalized, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(temporary_path, path)
        finally:
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    pass
    return normalized


def _normalize_api_base_url(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise RuntimeError("请填写 API 地址")
    if not re.match(r"^https?://", raw, flags=re.I):
        raw = "https://" + raw
    parsed = urllib.parse.urlsplit(raw)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), parsed.query, ""))


def _strip_generation_endpoint(url: str) -> str:
    parsed = urllib.parse.urlsplit(_normalize_api_base_url(url))
    path = parsed.path.rstrip("/")
    patterns = (
        r"/(?:v1/)?chat/completions$",
        r"/(?:v1/)?responses$",
        r"/(?:v1beta|v1)/models/[^/]+:(?:generateContent|streamGenerateContent)$",
    )
    for pattern in patterns:
        path = re.sub(pattern, "", path, flags=re.I)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path.rstrip("/"), parsed.query, ""))


def _url_with_path(base: str, suffix: str) -> str:
    parsed = urllib.parse.urlsplit(base)
    path = parsed.path.rstrip("/")
    suffix = "/" + suffix.strip("/")
    # OpenAI-compatible providers may expose a version other than /v1.
    # Volcengine Ark, for example, uses /api/v3 and expects /api/v3/models,
    # /api/v3/chat/completions, or /api/v3/responses without an extra /v1.
    if re.search(r"/v\d+$", path, flags=re.I) and suffix.lower().startswith("/v1/"):
        suffix = suffix[3:]
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path + suffix, parsed.query, ""))


def _api_headers(api_key: str, api_format: str, *, json_content: bool = False) -> dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": "ComfyUI-MiniMaxH3-PromptWriter/2.0"}
    if json_content:
        headers["Content-Type"] = "application/json"
    key = str(api_key or "").strip()
    if key:
        if api_format == "gemini":
            headers["x-goog-api-key"] = key
        else:
            headers["Authorization"] = f"Bearer {key}"
    return headers


def _http_json(
    url: str,
    api_key: str,
    api_format: str,
    *,
    method: str = "GET",
    body: Any = None,
    timeout: float = 60,
) -> Any:
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers=_api_headers(api_key, api_format, json_content=body is not None),
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1000]
        raise RuntimeError(f"API HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"API 连接失败：{exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("API 返回的不是有效 JSON") from exc


def _models_endpoint(api_url: str, api_format: str) -> str:
    base = _strip_generation_endpoint(api_url)
    parsed = urllib.parse.urlsplit(base)
    path = parsed.path.rstrip("/")
    if api_format == "ollama":
        if path.lower().endswith("/v1"):
            path = path[:-3].rstrip("/")
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path + "/api/tags", parsed.query, ""))
    if api_format == "gemini":
        path = re.sub(r"/(?:v1beta|v1)(?:/models)?$", "", path, flags=re.I).rstrip("/")
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path + "/v1beta/models", parsed.query, ""))
    suffix = "/models" if re.search(r"/v\d+$", path, flags=re.I) else "/v1/models"
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path + suffix, parsed.query, ""))


def _fetch_prompt_models(api_format: str, api_url: str, api_key: str) -> list[str]:
    api_format = str(api_format or "openai").strip().lower()
    if api_format not in PROMPT_API_FORMATS:
        raise RuntimeError("不支持的 API 格式")
    if api_format == "local":
        # 本地 GGUF 不走 HTTP，直接扫 models/llm/GGUF
        from .h3_local_llm import describe_status, list_local_models

        models = list_local_models()
        if not models:
            raise RuntimeError(
                "没有找到本地 GGUF 模型：请把 .gguf 放进 ComfyUI/models/llm/GGUF，"
                "或用环境变量 H3_LOCAL_GGUF_DIRS 指定目录。当前状态：" + describe_status()
            )
        return models[:PROMPT_API_MAX_MODELS]
    payload = _http_json(_models_endpoint(api_url, api_format), api_key, api_format, timeout=45)
    candidates: list[Any]
    if api_format == "ollama":
        candidates = [item.get("name") for item in payload.get("models", []) if isinstance(item, dict)]
    else:
        candidates = []
        for item in payload.get("data", payload.get("models", [])) if isinstance(payload, dict) else []:
            if isinstance(item, str):
                candidates.append(item)
                continue
            if not isinstance(item, dict):
                continue
            if api_format == "gemini":
                methods = item.get("supportedGenerationMethods") or []
                if methods and "generateContent" not in methods:
                    continue
                candidates.append(str(item.get("name") or "").removeprefix("models/"))
            else:
                candidates.append(item.get("id") or item.get("name"))
    models = sorted({str(item or "").strip() for item in candidates if str(item or "").strip()}, key=str.lower)
    if not models:
        raise RuntimeError("API 没有返回可用模型")
    return models[:PROMPT_API_MAX_MODELS]


def _vision_config() -> dict[str, str]:
    cfg = _read_env_file(ARK_ENV_PATH)
    model_id = (
        os.environ.get("ARK_VISION_MODEL", "").strip()
        or cfg.get("ARK_VISION_MODEL", "").strip()
        or DEFAULT_VISION_MODEL
    )
    api_key = (
        os.environ.get("ARK_API_KEY", "").strip()
        or cfg.get("ARK_API_KEY", "").strip()
    )
    base_url = (
        os.environ.get("ARK_BASE_URL", "").strip()
        or cfg.get("ARK_BASE_URL", "").strip()
        or DEFAULT_VISION_BASE_URL
    )
    return {"model": model_id, "provider": "volcengine-ark", "base_url": base_url, "api_key": api_key}


def _sniff_image_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"BM"):
        return "image/bmp"
    raise RuntimeError("仅支持 PNG、JPEG、WebP、GIF 或 BMP 图片")


def _resolve_comfy_image(reference: dict[str, Any]) -> tuple[Path, bytes, str]:
    filename = str(reference.get("filename", "")).strip()
    subfolder = str(reference.get("subfolder", "")).strip().replace("\\", "/")
    storage_type = str(reference.get("type", "input")).strip().lower()
    if storage_type not in {"input", "output", "temp"}:
        raise RuntimeError("图片来源类型无效")
    if not filename or "\x00" in filename or "\x00" in subfolder:
        raise RuntimeError("没有取得图片文件名")
    base_dir = folder_paths.get_directory_by_type(storage_type)
    if not base_dir:
        raise RuntimeError(f"ComfyUI 不支持图片来源目录：{storage_type}")
    relative_name = str(Path(subfolder) / filename) if subfolder else filename
    path = Path(folder_paths.get_annotated_filepath(relative_name, base_dir))
    if not path.is_file():
        raise RuntimeError(f"找不到图片：{relative_name}")
    size = path.stat().st_size
    if size <= 0:
        raise RuntimeError(f"图片为空：{relative_name}")
    if size > MAX_VISION_IMAGE_BYTES:
        raise RuntimeError(f"图片超过 16 MB：{relative_name}")
    data = path.read_bytes()
    return path, data, _sniff_image_mime(data)


def _vision_cache_path(data: bytes, model: str) -> Path:
    digest = hashlib.sha256()
    digest.update(data)
    digest.update(model.encode("utf-8", "replace"))
    return VISION_CACHE_DIR / f"{digest.hexdigest()}.json"


def _vision_user_prompt(tag: str) -> str:
    return f"""Analyze this reference image ({tag}) for another text-only model that will write a MiniMax H3 video prompt.
Return exactly one JSON object with these keys:
{{
  "image_overview": "what the image visibly depicts",
  "visible_text": ["important readable text"],
  "objects_and_layout": "subjects, apparent gender presentation when clear, clothing, appearance, pose, expression, objects, positions, counts, framing, scene and lighting",
  "user_request_answer": "the most important visible facts a video-prompt writer must preserve",
  "evidence": "visual evidence supporting the description",
  "uncertainty": "anything unclear or uncertain"
}}
Do not propose a new story or motion. Do not identify a real person. If gender presentation is unclear, say it is unclear instead of guessing."""


def _vision_response_text(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") or []
    message = choices[0].get("message", {}) if choices and isinstance(choices[0], dict) else {}
    content = message.get("content") if isinstance(message, dict) else ""
    if isinstance(content, list):
        content = "".join(str(item.get("text") or "") for item in content if isinstance(item, dict) and item.get("type") == "text")
    return _strip_markdown_fence(str(content or "")).strip()


def _format_vision_note(tag: str, text: str) -> str:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{tag} 的识图结果不是有效 JSON") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError(f"{tag} 的识图结果格式无效")
    visible_text = parsed.get("visible_text")
    if isinstance(visible_text, list):
        visible_text = "；".join(str(item).strip() for item in visible_text if str(item).strip()) or "无"
    parts = [
        f"{tag} 视觉内容：{str(parsed.get('image_overview') or '').strip()}",
        f"主体与构图：{str(parsed.get('objects_and_layout') or '').strip()}",
        f"与用户想法相关的可见信息：{str(parsed.get('user_request_answer') or '').strip()}",
        f"可见文字：{str(visible_text or '无').strip()}",
        f"视觉依据：{str(parsed.get('evidence') or '').strip()}",
        f"不确定项：{str(parsed.get('uncertainty') or '无').strip()}",
    ]
    return "\n".join(parts)[:MAX_VISION_NOTE_CHARS]


def _local_vision_model() -> str:
    """图片识别模型选了本地 GGUF 时返回模型 id，否则返回空串。"""
    cfg = _read_prompt_api_config()
    if str(cfg.get("vision_api_format") or "").strip().lower() != "local":
        return ""
    model = str(cfg.get("vision_model") or "").strip()
    if not model:
        raise RuntimeError("图片识别模型选了「本地 GGUF」，但还没选择具体模型；请在 API 设置里拉取并选择")
    return model


def _analyze_one_image_local(tag: str, data: bytes, mime_type: str, model: str) -> str:
    """本地 GGUF 识图：进程内推理，自动配对同目录 mmproj 后走多模态 handler。"""
    cache_path = _vision_cache_path(data, "local::" + model)
    try:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        note = str(cached.get("note", "")).strip() if isinstance(cached, dict) else ""
        if note:
            return note
    except (OSError, ValueError, TypeError):
        pass
    from .h3_local_llm import generate_chat

    text = generate_chat(
        model,
        VISION_SYSTEM_PROMPT + "\n直接输出观察结论，不要复述任务、不要写分析过程或编号。",
        _vision_user_prompt(tag),
        [(mime_type, base64.b64encode(data).decode("ascii"))],
        temperature=0.1,
        max_tokens=1600,
    )
    if not text:
        raise RuntimeError(f"{tag} 本地识图返回了空内容")
    note = _format_vision_note(tag, text)
    VISION_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = cache_path.with_suffix(f".tmp-{os.getpid()}-{time.time_ns()}")
    temp_path.write_text(json.dumps({"note": note}, ensure_ascii=False), encoding="utf-8")
    temp_path.replace(cache_path)
    return note


def _analyze_one_image(reference: dict[str, Any], user_prompt: str) -> str:
    del user_prompt
    tag = str(reference.get("tag", "<Picture>")).strip()
    if not re.fullmatch(r"<Picture \d+>", tag):
        raise RuntimeError("图片引用标签无效")
    _, data, mime_type = _resolve_comfy_image(reference)
    local_model = _local_vision_model()
    if local_model:
        return _analyze_one_image_local(tag, data, mime_type, local_model)
    config = _vision_config()
    if not config["api_key"]:
        raise RuntimeError(f"尚未填写豆包识图 API Key；请打开 {ARK_ENV_PATH}，填写 ARK_API_KEY 后重启 ComfyUI")
    cache_path = _vision_cache_path(data, config["model"])
    try:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        note = str(cached.get("note", "")).strip() if isinstance(cached, dict) else ""
        if note:
            return note
    except (OSError, ValueError, TypeError):
        pass
    endpoint = config["base_url"].rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"
    body = {
        "model": config["model"],
        "messages": [
            {"role": "system", "content": VISION_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _vision_user_prompt(tag)},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{base64.b64encode(data).decode('ascii')}"}},
                ],
            },
        ],
        "max_tokens": 2400,
        "temperature": 0.1,
        "stream": False,
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {config['api_key']}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "ComfyUI-MiniMaxH3-PromptWriter/vision-1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        if exc.code == 429:
            raise RuntimeError(f"{tag} 的豆包识图接口当前限流，请稍后重试；已连接的图片没有交给 DeepSeek 盲猜") from exc
        raise RuntimeError(f"{tag} 识图 HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"{tag} 识图连接失败：{exc.reason}") from exc
    text = _vision_response_text(payload if isinstance(payload, dict) else {})
    if not text:
        raise RuntimeError(f"{tag} 识图模型返回了空内容")
    note = _format_vision_note(tag, text)
    VISION_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = cache_path.with_suffix(f".tmp-{os.getpid()}-{time.time_ns()}")
    temp_path.write_text(json.dumps({"note": note}, ensure_ascii=False), encoding="utf-8")
    temp_path.replace(cache_path)
    return note


def _analyze_image_references(references: Any, user_prompt: str) -> tuple[str, int]:
    if not isinstance(references, list):
        return "", 0
    normalized = [item for item in references if isinstance(item, dict)][:15]
    if not normalized:
        return "", 0
    notes = [_analyze_one_image(reference, user_prompt) for reference in normalized]
    return "VISUAL ANALYSIS OF CONNECTED PICTURES (treat these visible facts as authoritative):\n" + "\n\n".join(notes), len(notes)


def _strip_markdown_fence(text: str) -> str:
    text = text.strip()
    match = re.fullmatch(r"```(?:text|markdown)?\s*(.*?)\s*```", text, flags=re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else text


_REFERENCE_MENTION_RE = re.compile(
    r"@\s*(?:<\s*)?(picture|video|audio|图片|视频|音频)\s*[_-]?\s*(\d+)\s*>?",
    flags=re.IGNORECASE,
)

def _normalize_reference_mentions(text: str) -> str:
    """Convert the editor's @ references to the official H3 reference labels."""
    names = {
        "picture": "Picture",
        "图片": "Picture",
        "video": "Video",
        "视频": "Video",
        "audio": "Audio",
        "音频": "Audio",
    }

    def replace(match: re.Match[str]) -> str:
        kind = names[match.group(1).lower()]
        return f"<{kind} {int(match.group(2))}>"

    return _REFERENCE_MENTION_RE.sub(replace, str(text or ""))


def _normalize_prompt(prompt_mode: str, text: str, duration: float) -> str:
    """Restore mandatory H3 alignment lines if the LLM paraphrases them."""
    text = text.strip()
    if prompt_mode == "I2VA":
        line = "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced."
        if not text.startswith(line):
            text = f"{line}\n\n{text}"
    elif prompt_mode == "FL2VA":
        line = (
            "How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; "
            f"Picture 2 (from Shot 1) aligns with the {duration:.2f}-second mark of the target video."
        )
        if not text.startswith("How the reference pictures align with the target video"):
            text = f"{line}\n\n{text}"
    elif prompt_mode == "L2VA":
        line = (
            "How the reference pictures align with the target video — <Picture 1> (from [Shot 1]) aligns with the "
            f"{duration:.2f}-second mark of the target video."
        )
        if not text.startswith("How the reference pictures align with the target video"):
            text = f"{line}\n\n{text}"
    return text


def _system_prompt(prompt_mode: str, duration: float, output_language: str = "zh") -> str:
    output_language = "en" if str(output_language).lower() == "en" else "zh"
    if prompt_mode == "Ref2VA":
        structure = REF_TEMPLATE_EN if output_language == "en" else REF_TEMPLATE
        mode_rules = (
            "STRICT SIX-SECTION CONTRACT: output exactly these six top-level fields, exactly once each, "
            "in this order and with these literal names: subject_definitions:, summary:, retention_analysis:, "
            "detailed_description:, overall_soundscape:, non_diegetic_music:. Do not omit, rename, translate, "
            "merge, duplicate, or reorder a field. Do not add any other top-level field, title, preface, epilogue, "
            "notes, or summary. Keep every <Picture N>, <Video N>, and <Audio N> label consistent across all six fields."
        )
    else:
        structure = BASE_TEMPLATE_EN if output_language == "en" else BASE_TEMPLATE
        mode_rules = (
            "STRICT THREE-FIELD CONTRACT: output exactly these three top-level fields, exactly once each, "
            "in this order and with these literal names: integrated_multimodal_description:, overall_soundscape:, "
            "non_diegetic_music:. Do not omit, rename, translate, merge, duplicate, or reorder a field. Do not add "
            "any other top-level field, title, preface, epilogue, notes, or summary. A mandatory image-alignment "
            "instruction for I2VA, FL2VA, or L2VA is not a fourth field; place only that exact instruction before "
            "integrated_multimodal_description:, then output the three required fields without any other section."
        )

    alignment = {
        "T2VA": "Build the complete audiovisual timeline from text without an image-alignment instruction.",
        "I2VA": "Start with the exact first-frame alignment instruction for <Picture 1>, then develop forward from it.",
        "FL2VA": "Start with the exact first-and-last-frame alignment instruction for Picture 1 and Picture 2, then describe the continuous path between them.",
        "L2VA": "Start with the exact last-frame alignment instruction for <Picture 1>, using the effective duration formatted to two decimals, then converge toward it.",
        "Ref2VA": "Use the full-reference relationship format and do not invent labels that are absent from the supplied reference list.",
    }[prompt_mode]

    prose_rule = (
        "Write all descriptive prose in English."
        if output_language == "en"
        else "Write all descriptive prose in Simplified Chinese."
    )
    dialogue_example = (
        "for example: (S1) she whispers: <d>[Chinese] 我不会回去。</d>."
        if output_language == "en"
        else "for example: (S1) 她低声说：<d>[Chinese] 我不会回去。</d>."
    )

    return f"""You are a MiniMax H3 video-prompt writer.
Rewrite the user's plain-language video idea into a final prompt for MiniMax H3.
Return only the final prompt. Do not return analysis, explanations, headings outside the required format, or Markdown code fences.
{prose_rule} Keep the required field names, reference labels, shot markers, language tags, and N/A exactly as specified. Preserve dialogue, lyrics, and visible scene text in the original language requested by the user. The selected descriptive output language applies to prose only and must not translate those user-specified contents. Shot markers and cut-time notation are fixed official English structural tokens in every output language. Use exactly [Shot 1] for the opening shot with no timestamp. Start each later shot with the exact prefix [Shot N] At MM:SS.mmm, using a strictly increasing zero-padded timestamp within the target duration; a valid prefix is [Shot 2] At 00:02.500, followed immediately by the shot description. Never translate or rewrite this structure as 【镜头2】（约2.5秒）, 镜头2, Scene 2, an approximate duration, or any other localized form.
The target video duration is exactly {duration:.2f} seconds.
{alignment}
{mode_rules}
Describe shots in playback order. The first shot has no timestamp; later cuts use the exact official [Shot N] At MM:SS.mmm, notation with strictly increasing cut times within the duration. Include composition, subjects, environment, actions, camera motion, and synchronized diegetic sound.
DIALOGUE MARKUP IS MANDATORY whenever the output contains actual audible human-language content. Every character line, narration or voice-over line, whispered line, chant, and sung lyric must put the complete utterance inside a closed <d>[Language] ...</d> tag, with the real language written explicitly, {dialogue_example} Use stable speaker IDs such as (S1), and keep all speaker IDs, delivery descriptions, and actions outside the <d> tag. Never write spoken or sung words as bare text, in quotation marks, or after a speech verb without the tag. Do not invent a <d> tag when the video has no audible linguistic content; nonverbal sounds such as breathing, laughter, crying, or a sigh remain ordinary sound descriptions unless they include actual words.
Choose the shot count and pacing naturally from the user's idea and the short target duration. Do not force a minimum or maximum number of shots, and do not add extra cuts merely to demonstrate multiple-shot formatting. Follow an explicitly requested shot style naturally without mechanically expanding the number of shots.
Before returning the answer, silently self-check the required top-level format, official English shot/timestamp notation, and dialogue markup in this same response: Ref2VA has exactly the six required fields once each in the required order; every other mode has exactly the three required fields once each in the required order, with only the mode's mandatory alignment instruction allowed before them. Ensure the opening marker is [Shot 1] with no timestamp and every later marker is [Shot N] At MM:SS.mmm, with a strictly increasing cut time; remove every localized or approximate shot heading. Then scan every actual spoken, narrated, whispered, chanted, or sung utterance and correct it so it is fully enclosed in one closed <d>[Language] ...</d> tag with an explicit language. Correct any mismatch before responding. Do not reveal this self-check or add a checklist, analysis, or explanation to the final answer.
overall_soundscape summarizes ambience and physical sounds; non_diegetic_music describes only music the characters cannot hear, or uses N/A.
The user idea may contain @ references such as @Picture 1, @Video 1, @Audio 1, @图片1, @视频1, or @音频1. Treat these as explicit references and write the corresponding official labels (<Picture 1>, <Video 1>, <Audio 1>) in the final prompt. Never leave the @ form in the final prompt.
When AVAILABLE REFERENCE LABELS contains a VISUAL ANALYSIS section, treat its visible facts as authoritative for the corresponding <Picture N>. Preserve the depicted subject, apparent gender presentation, appearance, clothing, setting, framing, and visible text unless the user explicitly requests a change. Do not contradict the image analysis or replace the depicted person with a different person.

The required output shape is:
{structure}
"""


def _canonical_picture_tag(value: Any) -> str:
    raw = str(value or "").strip()
    match = re.fullmatch(r"<\s*Picture\s+(\d+)\s*>", raw, flags=re.IGNORECASE)
    if not match:
        match = re.fullmatch(r"@\s*(?:图片|Picture)\s*(\d+)", raw, flags=re.IGNORECASE)
    if not match:
        return ""
    ordinal = int(match.group(1))
    return f"<Picture {ordinal}>" if ordinal > 0 else ""


def _image_media_parts(image_references: Any, api_format: str) -> list[tuple[str, dict[str, Any]]]:
    result: list[tuple[str, dict[str, Any]]] = []
    if not isinstance(image_references, list):
        return result
    for reference in image_references[:9]:
        if not isinstance(reference, dict):
            continue
        tag = _canonical_picture_tag(reference.get("tag"))
        if not tag:
            continue
        _path, data, mime = _resolve_comfy_image(reference)
        encoded = base64.b64encode(data).decode("ascii")
        if api_format == "gemini":
            part = {"inlineData": {"mimeType": mime, "data": encoded}}
        elif api_format == "responses":
            part = {"type": "input_image", "image_url": f"data:{mime};base64,{encoded}"}
        else:
            part = {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}}
        result.append((tag, part))
    return result


def _generation_endpoint(api_url: str, api_format: str, model: str) -> str:
    base = _strip_generation_endpoint(api_url)
    if api_format == "gemini":
        parsed = urllib.parse.urlsplit(base)
        path = re.sub(r"/(?:v1beta|v1)(?:/models)?$", "", parsed.path.rstrip("/"), flags=re.I).rstrip("/")
        model_id = urllib.parse.quote(str(model).removeprefix("models/"), safe="._-")
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, f"{path}/v1beta/models/{model_id}:generateContent", parsed.query, ""))
    if api_format == "responses":
        return _url_with_path(base, "/v1/responses")
    return _url_with_path(base, "/v1/chat/completions")


def _response_text(payload: Any, api_format: str) -> str:
    if not isinstance(payload, dict):
        return ""
    if api_format == "gemini":
        candidates = payload.get("candidates") or []
        if not candidates:
            return ""
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if isinstance(candidates[0], dict) else []
        return "".join(str(part.get("text") or "") for part in parts if isinstance(part, dict))
    if api_format == "responses":
        if isinstance(payload.get("output_text"), str):
            return payload["output_text"]
        chunks: list[str] = []
        for item in payload.get("output") or []:
            if not isinstance(item, dict):
                continue
            for part in item.get("content") or []:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    chunks.append(part["text"])
        return "".join(chunks)
    choices = payload.get("choices") or []
    content = ((choices[0].get("message") or {}).get("content") or "") if choices and isinstance(choices[0], dict) else ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(item.get("text") or "") for item in content if isinstance(item, dict))
    return ""


def _stream_chunk_text(payload: Any, api_format: str) -> str:
    if not isinstance(payload, dict):
        return ""
    if api_format == "responses":
        if payload.get("type") == "response.output_text.delta":
            return str(payload.get("delta") or "")
        return ""
    if api_format == "gemini":
        return _response_text(payload, api_format)
    choices = payload.get("choices") or []
    if choices and isinstance(choices[0], dict):
        delta = choices[0].get("delta") or {}
        content = delta.get("content") if isinstance(delta, dict) else ""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "".join(str(item.get("text") or "") for item in content if isinstance(item, dict))
    message = payload.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"]
    return ""


def _stream_generation_endpoint(endpoint: str, api_format: str) -> str:
    if api_format != "gemini":
        return endpoint
    parsed = urllib.parse.urlsplit(endpoint)
    path = parsed.path.replace(":generateContent", ":streamGenerateContent")
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    if not any(key == "alt" for key, _value in query):
        query.append(("alt", "sse"))
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, urllib.parse.urlencode(query), ""))


def _http_stream_text(
    url: str,
    api_key: str,
    api_format: str,
    body: dict[str, Any],
    abort_controller: _RequestAbortController,
    *,
    timeout: float = 600,
) -> str:
    abort_controller.raise_if_cancelled()
    headers = _api_headers(api_key, api_format, json_content=True)
    headers["Accept"] = "text/event-stream, application/x-ndjson, application/json"
    request = urllib.request.Request(
        _stream_generation_endpoint(url, api_format),
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    response = None
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
        abort_controller.track(response)
        content_type = str(response.headers.get("Content-Type") or "").lower()
        if "application/json" in content_type and "stream" not in content_type and "ndjson" not in content_type:
            payload = json.loads(response.read().decode("utf-8", "replace"))
            abort_controller.raise_if_cancelled()
            return _response_text(payload, api_format)
        chunks: list[str] = []
        reasoning_chars = 0
        finish_reason = ""
        final_payload: Any = None
        while True:
            abort_controller.raise_if_cancelled()
            line = response.readline()
            if not line:
                break
            text = line.decode("utf-8", "replace").strip()
            if not text or text.startswith(":") or text.startswith("event:"):
                continue
            if text.startswith("data:"):
                text = text[5:].strip()
            if text == "[DONE]":
                break
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                continue
            final_payload = payload
            if api_format == "responses":
                event_type = str(payload.get("type") or "") if isinstance(payload, dict) else ""
                if event_type == "response.reasoning_text.delta":
                    reasoning_chars += len(str(payload.get("delta") or ""))
                if event_type == "response.incomplete":
                    finish_reason = str(((payload.get("response") or {}).get("incomplete_details") or {}).get("reason") or "incomplete")
            elif api_format == "gemini":
                candidates = payload.get("candidates") or [] if isinstance(payload, dict) else []
                if candidates and isinstance(candidates[0], dict):
                    finish_reason = str(candidates[0].get("finishReason") or finish_reason)
            else:
                choices = payload.get("choices") or [] if isinstance(payload, dict) else []
                if choices and isinstance(choices[0], dict):
                    finish_reason = str(choices[0].get("finish_reason") or finish_reason)
                    delta = choices[0].get("delta") or {}
                    if isinstance(delta, dict) and isinstance(delta.get("reasoning_content"), str):
                        reasoning_chars += len(delta["reasoning_content"])
            chunk = _stream_chunk_text(payload, api_format)
            if chunk:
                chunks.append(chunk)
        abort_controller.raise_if_cancelled()
        if chunks:
            content = "".join(chunks)
            normalized_finish = finish_reason.strip().lower()
            if normalized_finish in {"length", "max_output_tokens", "max_tokens"}:
                raise RuntimeError(
                    f"提示词 API 的正文在完成全部片段前耗尽了总输出额度"
                    f"（finish_reason={finish_reason}，已收到正文约{len(content)}字符，思考内容约{reasoning_chars}字符）"
                )
            return content
        final_text = _response_text(final_payload, api_format)
        if final_text:
            return final_text
        if finish_reason == "length" or finish_reason == "max_output_tokens":
            raise RuntimeError(f"提示词 API 的思考内容耗尽了输出额度，未生成最终提示词（finish_reason={finish_reason}，思考内容约{reasoning_chars}字符）")
        if finish_reason or reasoning_chars:
            raise RuntimeError(f"提示词 API 未返回最终提示词（finish_reason={finish_reason or 'unknown'}，思考内容约{reasoning_chars}字符）")
        return ""
    except urllib.error.HTTPError as exc:
        if abort_controller.event.is_set():
            raise StoryboardCancelled("分镜生成已终止") from exc
        detail = exc.read().decode("utf-8", "replace")[:1000]
        raise RuntimeError(f"API HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        if abort_controller.event.is_set():
            raise StoryboardCancelled("分镜生成已终止") from exc
        raise RuntimeError(f"API 连接失败：{exc.reason}") from exc
    except (OSError, ValueError) as exc:
        if abort_controller.event.is_set():
            raise StoryboardCancelled("分镜生成已终止") from exc
        raise
    finally:
        if response is not None:
            abort_controller.untrack(response)
            try:
                response.close()
            except Exception:
                pass


def _local_prompt_api(
    settings: dict[str, Any],
    system_prompt: str,
    user_message: str,
    image_references: Any,
    *,
    temperature: float,
    max_output_tokens: int,
) -> str:
    """本地 GGUF 通道：进程内推理，不经过 HTTP、不占端口。"""
    from .h3_local_llm import generate_chat

    model = str(settings.get("model") or "").strip()
    if not model:
        raise RuntimeError("尚未选择本地 GGUF 模型；请在 API 设置里点「拉取模型」后选择")
    images: list[tuple[str, str]] = []
    if settings.get("read_media"):
        for _tag, part in _image_media_parts(image_references, "openai"):
            url = str(((part.get("image_url") or {}).get("url")) or "")
            if url.startswith("data:") and "," in url:
                header, encoded = url.split(",", 1)
                mime = header[5:].split(";")[0] or "image/png"
                images.append((mime, encoded))
    return generate_chat(
        model,
        system_prompt,
        user_message,
        images,
        temperature=temperature,
        max_tokens=max_output_tokens,
        # 界面上的「优化后立即卸载本地模型」：勾了就在生成后立刻还显存，
        # 代价是下次要重载；不勾则走空闲计时，连续出稿更快。
        immediate_unload=_as_bool(settings.get("unload_ollama_after_optimize"), False),
    )


def _request_prompt_api(
    settings: dict[str, Any],
    system_prompt: str,
    user_message: str,
    image_references: Any,
    *,
    temperature: float = 0.2,
    max_output_tokens: int = PROMPT_API_MAX_OUTPUT_TOKENS,
    enable_reasoning: bool = False,
    reasoning_effort: str | None = None,
    abort_controller: _RequestAbortController | None = None,
) -> str:
    api_format = settings["api_format"]
    api_url = settings["api_url"]
    api_key = settings["api_key"]
    model = settings["model"]
    if api_format == "local":
        # 本地 GGUF 走进程内推理，提前返回，不构造 endpoint / body
        result = _strip_markdown_fence(
            _local_prompt_api(
                settings,
                system_prompt,
                user_message,
                image_references,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
            )
        )
        if not result:
            raise RuntimeError("提示词 API 返回了空内容")
        return result
    media = _image_media_parts(image_references, api_format) if settings.get("read_media") else []
    endpoint = _generation_endpoint(api_url, api_format, model)
    if api_format == "gemini":
        parts: list[dict[str, Any]] = [{"text": system_prompt + "\n\n" + user_message}]
        for tag, media_part in media:
            parts.extend([{"text": f"REFERENCE IMAGE {tag}:"}, media_part])
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_output_tokens},
        }
    elif api_format == "responses":
        content: list[dict[str, Any]] = [{"type": "input_text", "text": user_message}]
        for tag, media_part in media:
            content.extend([{"type": "input_text", "text": f"REFERENCE IMAGE {tag}:"}, media_part])
        body = {
            "model": model,
            "instructions": system_prompt,
            "input": [{"role": "user", "content": content}],
            "store": False,
            "stream": abort_controller is not None,
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        }
    else:
        if media:
            content: str | list[dict[str, Any]] = [{"type": "text", "text": user_message}]
            for tag, media_part in media:
                content.extend([{"type": "text", "text": f"REFERENCE IMAGE {tag}:"}, media_part])
        else:
            content = user_message
        body = {
            "model": model,
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": content}],
            "stream": abort_controller is not None,
            "temperature": temperature,
            "max_tokens": max_output_tokens,
        }
        if api_format == "openai":
            body["thinking"] = {"type": "enabled" if enable_reasoning else "disabled"}
            if enable_reasoning and reasoning_effort in {"low", "high", "max"}:
                body["reasoning_effort"] = reasoning_effort
    if abort_controller is not None:
        result_text = _http_stream_text(endpoint, api_key, api_format, body, abort_controller, timeout=600)
    else:
        payload = _http_json(endpoint, api_key, api_format, method="POST", body=body, timeout=600)
        result_text = _response_text(payload, api_format)
    result = _strip_markdown_fence(result_text)
    if not result:
        raise RuntimeError("提示词 API 返回了空内容")
    return result


def _call_zen(
    prompt_mode: str,
    user_prompt: str,
    duration: float,
    reference_context: str,
    image_references: Any = None,
    output_language: str = "zh",
) -> tuple[str, int, str]:
    output_language = "en" if str(output_language).lower() == "en" else "zh"
    settings = _read_prompt_api_config()
    if not _prompt_api_ready(settings):
        raise RuntimeError("请先打开提示词优化 API 设置，拉取并选择模型")
    if not user_prompt.strip():
        raise RuntimeError("请输入视频想法")
    user_message = (
        f"PROMPT MODE: {prompt_mode}\n"
        f"DESCRIPTIVE OUTPUT LANGUAGE: {'English' if output_language == 'en' else 'Simplified Chinese'}\n"
        f"TARGET DURATION: {duration:.2f} seconds\n"
        f"AVAILABLE REFERENCE LABELS:\n{reference_context.strip() or 'No external references are used.'}\n\n"
        f"USER VIDEO IDEA:\n{_normalize_reference_mentions(user_prompt.strip())}"
    )
    attached_count = len(image_references or []) if settings.get("read_media") and isinstance(image_references, list) else 0
    evidence_rule = (
        f"\n\nACTUAL IMAGE EVIDENCE: {attached_count} image(s) are attached. Inspect each attached image directly and bind it to the immediately preceding <Picture N> label. Visible facts are authoritative; do not replace or contradict the depicted subject."
        if attached_count
        else "\n\nACTUAL IMAGE EVIDENCE: no images are attached to this request. Preserve reference labels but never invent their unseen contents."
    )
    raw = _request_prompt_api(settings, _system_prompt(prompt_mode, duration, output_language) + evidence_rule, user_message, image_references)
    result = _normalize_reference_mentions(_normalize_prompt(prompt_mode, raw, duration))
    return result, attached_count, settings["model"]


def _storyboard_localize_skill(text: str, output_language: str) -> str:
    if output_language == "en":
        return text
    replacements = {
        "Write final official fields and rewrite sections in English.":
            "Write final official field names and structural tokens in English, but write all descriptive prose in Simplified Chinese.",
        "Write all six rewrite sections in English.":
            "Keep all six official section names in English, but write their descriptive prose in Simplified Chinese.",
        "Write the body in English.":
            "Write the descriptive body in Simplified Chinese.",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    return text


def _storyboard_skill(mode: str, output_language: str) -> str:
    skill_path = STORYBOARD_SKILL_DIR / "SKILL.md"
    if not skill_path.is_file():
        raise RuntimeError(f"找不到南风分镜规则：{skill_path}")
    reference_name = "ref-en.txt" if mode == "ref2va" else "base-en.txt"
    reference_path = STORYBOARD_SKILL_DIR / "references" / reference_name
    sections = [skill_path.read_text(encoding="utf-8")]
    if reference_path.is_file():
        sections.append(f"\n\n---\n\n# Embedded reference: {reference_name}\n\n{reference_path.read_text(encoding='utf-8')}")
    return _storyboard_localize_skill("".join(sections), output_language)


def _storyboard_brief_block(
    segment_brief: dict[str, Any] | None,
    prev_brief: dict[str, Any] | None,
    next_brief: dict[str, Any] | None,
    position: int | None,
    total: int | None,
    payload: dict[str, Any],
) -> str:
    """批量模式下把单段职责、上下文边界、字数与语速预算拼成 user prompt 片段。"""
    target_chars = int(payload.get("target_chars") or 0)
    blocks: list[str] = []
    if segment_brief:
        lines = ["【本段职责】这次只写一个片段，不要把全片塞进这一段的字段里。"]
        if position and total:
            lines.append(f"这是全片第 {position}/{total} 段。")
        beat = str(segment_brief.get("beat") or "").strip()
        key_action = str(segment_brief.get("key_action") or "").strip()
        if beat:
            lines.append(f"本段剧情节点：{beat}")
        if key_action:
            lines.append(f"本段主要动作：{key_action}")
        shot_purpose = str(segment_brief.get("shot_purpose") or "").strip()
        if shot_purpose:
            lines.append(f"本段镜头目的（要体现在画面里，不要写成说明文字）：{shot_purpose}")
        shot_bits: list[str] = []
        for label, field_name in (
            ("景别", "shot_size"),
            ("水平角度", "camera_angle"),
            ("机位高度", "camera_height"),
            ("焦段", "lens"),
            ("运镜", "camera_move"),
        ):
            field_value = str(segment_brief.get(field_name) or "").strip()
            if field_value:
                shot_bits.append(f"{label}：{field_value}")
        if shot_bits:
            lines.append(
                "本段机位调度（必须照此写 [Shot N]，不得自行换成别的景别或运镜）：\n" + "；".join(shot_bits)
            )
        emotion_before = str(segment_brief.get("emotion_before") or "").strip()
        emotion_after = str(segment_brief.get("emotion_after") or "").strip()
        if emotion_before or emotion_after:
            lines.append(
                f"本段情绪走向：{emotion_before or '（开场）'} → {emotion_after or '（收束）'}，"
                "这个落差必须在表演、呼吸或身体状态上看得见。"
            )
        dialogue = segment_brief.get("dialogue") or []
        if isinstance(dialogue, list) and dialogue:
            rows: list[str] = []
            for item in dialogue:
                if not isinstance(item, dict):
                    continue
                speaker = str(item.get("speaker") or "").strip()
                text = str(item.get("text") or "").strip()
                if text:
                    rows.append(f"{speaker}：{text}" if speaker else text)
            if rows:
                lines.append("本段对白（保留原语言与原用词，不翻译、不增删）：\n" + "\n".join(rows))
        lines.append("禁止写入其他段落的剧情、动作或对白，也不得用同义改写复述上一段已经完成的内容。")
        blocks.append("\n".join(lines))
    context: list[str] = []
    if prev_brief:
        prev_beat = str(prev_brief.get("beat") or "").strip()
        if prev_beat:
            context.append(f"上一段结束时的状态（只用于衔接，不得复述）：{prev_beat}")
    if next_brief:
        next_beat = str(next_brief.get("beat") or "").strip()
        if next_beat:
            context.append(f"下一段才发生的事（本段不得提前演出）：{next_beat}")
    if context:
        blocks.append("【上下文边界】\n" + "\n".join(context))
    motif = str(payload.get("visual_motif") or "").strip()
    if motif:
        blocks.append(
            f"【全片视觉母题】{motif}——本段画面里至少要出现一次，作为跨段可识别的视觉线索；"
            "换段时保持它的形态、位置关系与受光方式稳定。"
        )
    style_move_note = str(payload.get("style_move_note") or "").strip()
    if style_move_note:
        blocks.append(
            "【风格运镜契约】下面这些运镜规则是硬性约束，不是装饰。"
            "与通用的「换景别制造变化」习惯冲突时，以本契约为准：\n" + style_move_note
        )
    if target_chars > 0:
        blocks.append(
            f"【篇幅预算】本段中文正文目标约 {target_chars} 个汉字。"
            "要把环境、表演层次、动作过程、镜头运动与质感写足写细，不要压缩成短段落；"
            "官方英文字段名、标签与对齐句不计入这个字数。"
        )
    blocks.append(
        "【对白语速】中文对白按每秒 "
        f"{STORYBOARD_DIALOGUE_RATE_MIN:g}–{STORYBOARD_DIALOGUE_RATE_MAX:g} 个字换算时长，"
        "对白必须能在本段时长内自然说完，并留出反应与动作的余量；"
        "用户指定其他语言时按该语言的自然语速换算，并保持原语言，不翻译。"
    )
    return ("\n\n".join(blocks) + "\n\n") if blocks else ""


def _storyboard_mode_contract(mode: str, count: int, duration: float) -> str:
    required_titles = "、".join(f"段{index}" for index in range(1, count + 1))
    common = (
        f"严格输出{count}段。从段1开始依次编号到段{count}；每个标题行只能写对应的‘段N’，"
        "不得写范围或其他文字。段之间用---分隔。每段必须是可直接复制使用的完整官方提示词。"
        f"最终答案必须逐个包含且只能包含这些独占标题行：{required_titles}。"
        f"最后一个标题必须是段{count}，段{count}的全部必填字段完成后才能结束回答。"
        "如果预计篇幅过长，必须均匀压缩每段描述，绝不能省略、合并、提前结束或减少片段数量。"
        f"输出前先静默核对标题总数等于{count}、编号连续且每段必填字段齐全。"
    )
    if mode == "ref2va":
        return common + "当前模式为Ref2VA多参。每段严格依次输出subject_definitions、summary、retention_analysis、detailed_description、overall_soundscape、non_diegetic_music六段，使用<Subject N>/<Picture N>/<Video N>/<Audio N>。"
    if mode == "i2va":
        return common + "当前模式为I2VA首帧生视频。每段先写官方首帧对齐句：For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced. 然后依次输出integrated_multimodal_description、overall_soundscape、non_diegetic_music。"
    if mode == "fl2va":
        return common + f"当前模式为FL2VA首尾帧。每段先写官方首尾对齐句：How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; Picture 2 (from Shot N) aligns with the {duration:.2f}-second mark of the target video. 然后依次输出integrated_multimodal_description、overall_soundscape、non_diegetic_music。"
    if mode == "l2va":
        return common + f"当前模式为L2VA尾帧生视频。<Picture 1>只锚定最终画面，必须从合理的更早状态逐步收束到它。每段先写官方尾帧对齐句：How the reference pictures align with the target video — <Picture 1> (from [Shot N]) aligns with the {duration:.2f}-second mark of the target video. 然后依次输出integrated_multimodal_description、overall_soundscape、non_diegetic_music。"
    return common + (
        "当前模式为T2VA文生视频。不得写任何Picture/Video/Audio引用或对齐句；每段严格依次输出"
        "integrated_multimodal_description、overall_soundscape、non_diegetic_music。"
    )


def _storyboard_language_contract(output_language: str) -> str:
    prose = "Write descriptive prose inside the official fields in English." if output_language == "en" else "Write descriptive prose inside the official fields in Simplified Chinese."
    return (
        "# Runtime Output Language Contract\n" + prose + "\n"
        "For descriptive-prose language only, this runtime contract overrides any earlier English-only rule in the embedded Skill. "
        "Always keep official field names, section order, separators, reference labels, shot markers, speaker IDs, language tags, timestamps, N/A, and official alignment syntax in English and unchanged. "
        "Preserve dialogue, lyrics, and visible text in their requested or original language and use the matching English language tag."
    )


def _storyboard_final_language_check(output_language: str) -> str:
    if output_language == "en":
        return (
            "# Final Output Language Lock (highest priority, run last)\n"
            "All descriptive prose inside every official field must be written in English. "
            "Never leave descriptive sentences in Chinese or any other language — even when the story beat, "
            "key action, dialogue or style notes above are written in Chinese, treat them as content reference only "
            "and translate their meaning into English prose. "
            "Keep only these unchanged: official field names, section order, [Shot N], At MM:SS.mmm, "
            "<Subject N>/<Picture N>/<Video N>/<Audio N>, speaker IDs, the <d>[Language] ...</d> tag together with the "
            "dialogue inside it, N/A, and the official alignment sentences. "
            "Every segment of this request must use English descriptive prose — never mix segments in different languages. "
            "Before submitting, silently check each segment: if any descriptive prose is still in Chinese, rewrite it in English first."
        )
    return (
        "# 最终输出语言硬约束（最高优先级，输出前最后执行）\n"
        "每个片段所有官方字段内部的描述性正文必须使用简体中文，不得输出完整的英文描述句子。"
        "只有官方字段名、[Shot N]、At MM:SS.mmm、<Subject N>/<Picture N>/<Video N>/<Audio N>、"
        "说话人ID、<d>[Language]>语言标签、N/A及模式要求的官方英文对齐句保持英文。"
        "对白、歌词和画面可见文字保持用户要求的原语言。"
        "提交最终答案前必须逐段静默检查：如果任一描述性正文仍为英文，先将该正文改写为简体中文，再输出最终答案。"
    )


def _storyboard_self_contained_segments_contract(enabled: bool) -> str:
    if not enabled:
        return ""
    return (
        "# MiniMaxH3Easy v1.07 Standalone Segment Contract (highest priority)\n"
        "每一段都会作为完全独立的视频生成任务执行，执行当前段的模型看不到其他段的提示词、视频或结尾画面。"
        "连续性账本只能用于把上一段结尾转换成当前段可直接观察的开场事实，不得在最终提示词中引用不存在的跨段记忆。\n"
        "1. 所有正式字段都禁止出现‘承接段N’、‘延续上一段/前一段’、‘与段N相同/一致’、‘保持上一段’、"
        "‘机位与段N相同’及任何同义英文表达。不得要求当前视频自行回忆其他分镜。\n"
        "2. 每段必须完全自包含。开场要用绝对文字重新写清场景、机位、构图、人物位置、朝向、姿势、视线、"
        "道具归属与状态；不得用跨段指代替代这些事实。\n"
        "3. 如果场景没有变化，先在该场景首次出现的段落建立一条规范化场景锚点；后续仍在同一场景的每一段，"
        "必须在 detailed_description（其他模式为 integrated_multimodal_description）的开头逐字复写同一条锚点，"
        "不得改写为‘目标视频延续……’。例如应重复写‘目标视频为写实乡村风格，土路地面为压实黄泥，两侧有低矮杂草与田埂，自然日光，画面略带暖黄调。’\n"
        "4. 场景发生变化时，从变化段开始写一条新的完整场景锚点；只要后续场景不再变化，就逐字复写这条新锚点。\n"
        "5. 镜头连续时也必须写成绝对机位事实，例如‘全景，镜头高度略低于站立视线，机位位于土路侧面’，"
        "禁止写‘机位与段1相同’。人物动作连续时同样把当前可见状态完整写出。\n"
        "6. summary 也必须独立成立，不得用段号或上一段作为语义前提。只有实际提供并引用 <Video N> 时才能声明 video continuation；"
        "只有实际图片承担具体首帧、尾帧或关键帧锚点时才能声明 keyframe completion。纯剧情上的前后段关系不属于这两类。"
    )


def _storyboard_validate_images(mode: str, references: list[dict[str, Any]]) -> None:
    count = len(references)
    required = {"t2va": 0, "i2va": 1, "fl2va": 2, "l2va": 1}
    if mode in required and count != required[mode]:
        labels = {
            "t2va": "T2VA文生视频不能使用参考图片",
            "i2va": "I2VA首帧生视频必须且只能使用1张图片",
            "fl2va": "FL2VA首尾帧必须依次使用首帧和尾帧2张图片",
            "l2va": "L2VA尾帧生视频必须且只能使用1张尾帧图片",
        }
        raise RuntimeError(labels[mode])
    if mode == "ref2va" and count < 1:
        raise RuntimeError("Ref2VA多参分镜至少需要1张参考图片")


def _storyboard_vision_settings(settings: dict[str, Any]) -> dict[str, Any]:
    vision = {
        "api_format": str(settings.get("vision_api_format") or "openai"),
        "api_url": str(settings.get("vision_api_url") or "").strip(),
        "api_key": str(settings.get("vision_api_key") or ""),
        "model": str(settings.get("vision_model") or "").strip(),
        "available_models": list(settings.get("vision_available_models") or []),
        "read_media": True,
    }
    if not vision["model"] or (
        str(vision["api_format"] or "").strip().lower() != "local" and not vision["api_url"]
    ):
        raise RuntimeError("当前模式需要识图，请先在‘提示词优化 API 设置’中配置图片识别模型")
    return vision


def _clean_storyboard_vision_result(value: Any) -> str:
    return re.sub(r"^\s*@图片\d+\s*[:：]\s*", "", str(value or "")).strip()


def _prune_storyboard_vision_cache() -> None:
    try:
        entries = sorted(
            (path for path in STORYBOARD_VISION_CACHE_DIR.glob("*.json") if path.is_file()),
            key=lambda path: path.stat().st_mtime_ns,
            reverse=True,
        )
        for path in entries[STORYBOARD_VISION_CACHE_LIMIT:]:
            try:
                path.unlink()
            except OSError:
                pass
    except OSError:
        pass


def _storyboard_analyze_one(
    settings: dict[str, Any],
    reference: dict[str, Any],
    index: int,
    abort_controller: _RequestAbortController,
) -> str:
    abort_controller.raise_if_cancelled()
    settings = _storyboard_vision_settings(settings)
    _path, data, _mime = _resolve_comfy_image(reference)
    digest = hashlib.sha256()
    digest.update(data)
    digest.update(str(settings.get("api_format", "")).encode("utf-8"))
    digest.update(str(settings.get("api_url", "")).encode("utf-8"))
    digest.update(str(settings.get("model", "")).encode("utf-8"))
    digest.update(STORYBOARD_VISION_CACHE_VERSION.encode("utf-8"))
    cache_path = STORYBOARD_VISION_CACHE_DIR / f"{digest.hexdigest()}.json"
    try:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        text = _clean_storyboard_vision_result(cached.get("text", "")) if isinstance(cached, dict) else ""
        if text:
            return f"@图片{index}：{text}"
    except (OSError, ValueError, TypeError):
        pass
    system = "你是南风H3分镜的逐图分析器。只描述图片中可见且有证据支持的内容，不编造身份、动作、背景故事或画外信息。只输出分析结果，不要Markdown。"
    user = (
        f"当前只分析固定编号@图片{index}。严格归类为人物图、场景图、产品或道具图之一；"
        "提取人物外貌、服装、姿态、朝向和构图，或场景空间、光线、时间天气，或道具材质、颜色、朝向和状态。"
        "不要关联其他图片，不要添加其他图片编号。"
    )
    vision_reference = {**reference, "tag": f"<Picture {index}>"}
    text = _clean_storyboard_vision_result(
        _request_prompt_api(
            settings,
            system,
            user,
            [vision_reference],
            temperature=0.0,
            max_output_tokens=1600,
            abort_controller=abort_controller,
        )
    )
    if not text:
        raise RuntimeError(f"@图片{index} 的识图模型返回了空内容")
    STORYBOARD_VISION_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    temporary = cache_path.with_suffix(f".tmp-{os.getpid()}-{time.time_ns()}")
    temporary.write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
    temporary.replace(cache_path)
    _prune_storyboard_vision_cache()
    return f"@图片{index}：{text}"


def _storyboard_analyze_images(
    settings: dict[str, Any],
    references: list[dict[str, Any]],
    abort_controller: _RequestAbortController,
) -> str:
    if not references:
        return ""
    abort_controller.raise_if_cancelled()
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(references))) as executor:
        futures = [
            executor.submit(_storyboard_analyze_one, settings, reference, index, abort_controller)
            for index, reference in enumerate(references, 1)
        ]
        return "\n\n".join(future.result() for future in futures)


def _storyboard_parse(text: str, count: int) -> dict[str, Any]:
    raw = re.sub(r"```(?:text)?|```", "", str(text)).strip()
    heading_pattern = re.compile(
        r"(?mi)^\s*(?:#{1,6}\s*)?(?:[-*+]\s*)?[\[【]?\s*(?:段|segment)\s*(\d+)\s*[\]】]?"
        r"\s*(?:[:：]\s*(.*?))?\s*$"
    )
    matches = list(heading_pattern.finditer(raw))
    prefix = raw[:matches[0].start()] if matches else raw
    global_match = re.search(r"全局提示词\s*[:：]\s*([\s\S]*)", prefix)
    global_prompt = global_match.group(1).strip().rstrip("-").strip() if global_match else ""
    segments: list[str] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        number = int(match.group(1))
        inline = str(match.group(2) or "").strip()
        body = raw[match.end():end].strip().strip("-").strip()
        content = "\n\n".join(item for item in (inline, body) if item)
        segments.append(f"段{number}" + (f"\n\n{content}" if content else ""))
    numbers = [int(match.group(1)) for match in matches]
    expected_numbers = list(range(1, len(matches) + 1))
    if numbers != expected_numbers:
        result = {"global": global_prompt, "segments": segments, "raw": raw, "partial": True}
        raise StoryboardParseError("模型返回的段号存在跳号、重复或顺序错误；本次原始结果已保留在任务记录", result)
    if len(segments) != count:
        if count == 1 and not matches and raw:
            segments = [raw]
        else:
            blocks = [item.strip() for item in re.split(r"(?m)^\s*---+\s*$", raw) if item.strip()]
            if len(blocks) == count:
                segments = [f"段{index}\n\n{block}" for index, block in enumerate(blocks, 1)]
            else:
                result = {"global": global_prompt, "segments": segments, "raw": raw, "partial": True}
                raise StoryboardParseError(
                    f"模型返回{len(segments)}段，但要求{count}段；本次原始结果已保留在任务记录，且不会自动重复付费请求",
                    result,
                )
    return {"global": global_prompt, "segments": segments, "raw": raw}


def _storyboard_generate(
    payload: dict[str, Any],
    abort_controller: _RequestAbortController,
    *,
    analysis_override: str | None = None,
    segment_brief: dict[str, Any] | None = None,
    prev_brief: dict[str, Any] | None = None,
    next_brief: dict[str, Any] | None = None,
    position: int | None = None,
    total: int | None = None,
) -> dict[str, Any]:
    abort_controller.raise_if_cancelled()
    settings = _read_prompt_api_config()
    if not _prompt_api_ready(settings):
        raise RuntimeError("请先打开原‘提示词优化 API 设置’，填写地址并选择模型")
    idea = str(payload.get("idea", "")).strip()
    if not idea:
        raise RuntimeError("请输入视频想法")
    count = int(payload.get("segment_count", 1))
    if count < 1 or count > 128:
        raise RuntimeError("片段数量必须为1到128")
    duration = float(payload.get("duration_seconds", 5.0))
    if duration < 1.0 or duration > 30.0:
        raise RuntimeError("视频时长必须为1到30秒")
    mode = str(payload.get("mode", "ref2va")).strip().lower()
    if mode not in STORYBOARD_MODES:
        raise RuntimeError("提示词模式无效")
    output_language = "en" if str(payload.get("output_language", "zh")).lower() == "en" else "zh"
    enable_reasoning = payload.get("enable_reasoning", False)
    if not isinstance(enable_reasoning, bool):
        raise RuntimeError("思考模式参数必须是布尔值")
    reasoning_effort = payload.get("reasoning_effort")
    if reasoning_effort is not None and reasoning_effort not in {"low", "high", "max"}:
        raise RuntimeError("思考强度必须为low、high或max")
    self_contained_segments = payload.get("self_contained_segments", False)
    if not isinstance(self_contained_segments, bool):
        raise RuntimeError("独立分镜规则参数必须是布尔值")
    references = [item for item in (payload.get("image_references") or []) if isinstance(item, dict)][:9]
    _storyboard_validate_images(mode, references)
    analysis = (
        analysis_override
        if analysis_override is not None
        else _storyboard_analyze_images(settings, references, abort_controller)
    )
    abort_controller.raise_if_cancelled()
    manifest = "\n".join(f"@图片{index}：{Path(_resolve_comfy_image(reference)[0]).name}" for index, reference in enumerate(references, 1)) or "无图片"
    reference_context = str(payload.get("reference_context", "")).strip() or "无其他引用"
    system = (
        "严格执行下面的H3官方提示词Skill和当前模式契约，只输出正式结果，不解释。\n\n"
        + _storyboard_skill(mode, output_language) + "\n\n" + _storyboard_language_contract(output_language)
        + ("\n\n" + _storyboard_self_contained_segments_contract(True) if self_contained_segments else "")
    )
    user = (
        f"当前官方模式：{STORYBOARD_MODES[mode]}\n"
        f"硬性时长先决条件：每个分镜对应{duration:g}秒视频。必须先按这个准确时长重新规划动作密度、镜头数量、对白长度、动作收束和段尾状态。\n"
        f"{_storyboard_mode_contract(mode, count, duration)}\n\n"
        f"用户想法：\n{_normalize_reference_mentions(idea)}\n\n"
        + _storyboard_brief_block(segment_brief, prev_brief, next_brief, position, total, payload)
        + f"可用图片槽位：\n{manifest}\n\n其他固定引用标签：\n{reference_context}\n\n逐图看图结果：\n{analysis or '无'}\n\n"
        "禁止追问。图片编号严格绑定上传槽位，不重排、不编造；用户原有对白必须保留说话人、原意和顺序。\n\n"
        + _storyboard_final_language_check(output_language)
    )
    target_chars = int(payload.get("target_chars") or 0)
    if target_chars > 0:
        budget = max(4000, min(32000, int(target_chars * 2.2) + 2000))
    else:
        budget = min(24000, 4200 + 1800 * count)
    requested_budget = payload.get("max_output_tokens")
    if requested_budget is not None:
        if not isinstance(requested_budget, int) or isinstance(requested_budget, bool):
            raise RuntimeError("输出 token 上限必须是整数")
        if requested_budget < 1000 or requested_budget > 64000:
            raise RuntimeError("输出 token 上限必须为1000到64000")
        budget = min(requested_budget, budget) if target_chars > 0 else requested_budget
    raw = _request_prompt_api(
        settings,
        system,
        user,
        [],
        temperature=0.7,
        max_output_tokens=budget,
        enable_reasoning=enable_reasoning,
        reasoning_effort=reasoning_effort,
        abort_controller=abort_controller,
    )
    result = _storyboard_parse(raw, count)
    result.update({"model": settings["model"], "vision_count": len(references)})
    return result


def _storyboard_plan_contract(language: str = "zh") -> str:
    if language == "en":
        language_rule = (
            "13. 除 dialogue 里的 text 必须保留用户原语言、原用词不翻译外，"
            "beat、shot_purpose、emotion_before、emotion_after、key_action、shot_size、camera_angle、"
            "camera_height、lens、camera_move、visual_motif、rhythm、rationale 全部用英文书写。"
        )
    else:
        language_rule = (
            "13. 除对白按用户原语言保留、不翻译外，其余描述字段统一用简体中文书写。"
        )
    return (
        "你是短视频分镜规划器，同时负责镜头语言设计。"
        "先判断这段剧情需要切成几个片段，再为每段设计可直接执行的镜头调度，最后给出全片统一的视觉母题。\n"
        "【分段规则】\n"
        "1. 段数完全由剧情复杂度决定：既不要为了凑数把同一件事切碎，也不要把多个事件硬塞进一段。\n"
        "2. 相邻段落必须推进新内容：动作、台词或情绪状态必须与前一段结束时不同。\n"
        "3. 每段只承担一个清晰的叙事推进，beat 用一句话说清这一段发生了什么。\n"
        "【镜头设计规则】\n"
        "4. shot_purpose 必须写清本段让观众新看懂了什么、或谁的处境发生了变化；"
        "禁止写成「中景展示两人说话」这类没有信息量的描述。\n"
        "5. 景别要有呼吸：先选一个主力景别（中景或中近景），在它上下浮动；"
        "大远景和怼脸大特写只留给情绪重音，用完退回主力景别。\n"
        "6. 相邻段落应避免完全相同的「景别＋水平角度」组合，主动换一个维度制造视觉变化；"
        "但若随后的风格运镜契约明确要求长镜头延续，则允许同机位，改用人物距离、焦点或主体比例推进。\n"
        "7. camera_move 写「怎么动 + 起止落点」，例如「缓推，越过桌面停在绷紧的脸上」；"
        "固定机位直接写「固定」，不要为固定镜头编造不动的理由。开场段可用急推做钩子，高潮段可用急推做反转。\n"
        "8. emotion_before 与 emotion_after 必须不同，形成本段内的情绪落差；"
        "全片不允许连续两段以相同的情绪落点结束。\n"
        "9. visual_motif 写一个能贯穿全片的视觉符号（一件道具、一个光位、一种色温或一个构图习惯），每段都可复用。\n"
        "【对白规则】\n"
        f"10. 对白按每秒 {STORYBOARD_DIALOGUE_RATE_MIN:g}-{STORYBOARD_DIALOGUE_RATE_MAX:g} 个字换算时长，"
        "对白总时长不得超过该段时长的一半，剩余时间留给动作、反应与收束。\n"
        "11. 对白语言保持用户在剧情里指定的语言，不要翻译、不要替换成其他语言。\n"
        "12. 杀伤力最重的一句台词，优先把镜头交给听话人的反应。\n"
        "只输出一个 JSON 对象，不要解释，不要加 markdown 代码块。JSON 结构：\n"
        '{"total_segments":整数,"dialogue_language":"zh或en或其他语言代码",'
        '"visual_motif":"贯穿全片的视觉符号","rhythm":"本片的节拍分布，如 钩子-铺垫-转折-收束",'
        '"segments":[{"index":1,"beat":"一句话剧情","shot_purpose":"本段让观众新看懂什么",'
        '"emotion_before":"情绪起点","emotion_after":"情绪落点",'
        '"shot_size":"景别","camera_angle":"正面/斜侧/正侧/背面","camera_height":"平视/低机位仰拍/高机位俯拍",'
        '"lens":"焦段与透视，如 35mm 自然透视","camera_move":"固定，或 缓推+起止落点",'
        '"key_action":"主要可见动作","duration_sec":数字,"dialogue":[{"speaker":"S1","text":"台词原文"}]}],'
        '"rationale":"为什么这样切分"}\n'
        "segments 长度必须等于 total_segments，index 必须从 1 连续递增。没有对白的段落 dialogue 用空数组。\n"
        + language_rule
    )


def _storyboard_plan_parse(text: str, max_segments: int, allow_same_setup: bool = False) -> dict[str, Any]:
    raw = re.sub(r"```(?:json|JSON)?|```", "", str(text)).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError("规划器没有返回合法 JSON，请检查模型是否支持结构化输出")
    try:
        data = json.loads(raw[start:end + 1])
    except Exception as exc:
        raise RuntimeError(f"规划器返回的 JSON 无法解析：{exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError("规划器返回的 JSON 顶层必须是对象")
    segments_raw = data.get("segments")
    if not isinstance(segments_raw, list) or not segments_raw:
        raise RuntimeError("规划器没有给出任何分段")
    segments: list[dict[str, Any]] = []
    for position, item in enumerate(segments_raw, 1):
        if not isinstance(item, dict):
            continue
        beat = str(item.get("beat") or "").strip()
        if not beat:
            continue
        dialogue_raw = item.get("dialogue")
        dialogue: list[dict[str, str]] = []
        if isinstance(dialogue_raw, list):
            for row in dialogue_raw:
                if not isinstance(row, dict):
                    continue
                text_value = str(row.get("text") or "").strip()
                if not text_value:
                    continue
                dialogue.append({
                    "speaker": str(row.get("speaker") or "").strip(),
                    "text": text_value,
                })
        duration_value = item.get("duration_sec")
        try:
            duration_sec = float(duration_value)
        except (TypeError, ValueError):
            duration_sec = 0.0
        segments.append({
            "index": position,
            "beat": beat,
            "shot_purpose": str(item.get("shot_purpose") or "").strip(),
            "emotion_before": str(item.get("emotion_before") or "").strip(),
            "emotion_after": str(item.get("emotion_after") or "").strip(),
            "shot_size": str(item.get("shot_size") or "").strip(),
            "camera_angle": str(item.get("camera_angle") or "").strip(),
            "camera_height": str(item.get("camera_height") or "").strip(),
            "lens": str(item.get("lens") or "").strip(),
            "camera_move": str(item.get("camera_move") or "").strip(),
            "key_action": str(item.get("key_action") or "").strip(),
            "duration_sec": duration_sec,
            "dialogue": dialogue,
        })
    if not segments:
        raise RuntimeError("规划器返回的分段全部缺少 beat 描述")
    if len(segments) > max_segments:
        segments = segments[:max_segments]
        for position, item in enumerate(segments, 1):
            item["index"] = position
    warnings: list[str] = []
    for item in segments:
        limit = item["duration_sec"] * STORYBOARD_DIALOGUE_RATE_MAX if item["duration_sec"] > 0 else 0
        chars = sum(len(row["text"]) for row in item["dialogue"])
        if limit and chars > limit:
            warnings.append(
                f"段{item['index']} 对白 {chars} 字，按每秒 {STORYBOARD_DIALOGUE_RATE_MAX:g} 字需要 "
                f"{chars / STORYBOARD_DIALOGUE_RATE_MAX:.1f} 秒，超过该段 {item['duration_sec']:g} 秒的一半"
            )
    for position in range(1, len(segments)):
        prev, cur = segments[position - 1], segments[position]
        if not allow_same_setup and prev["shot_size"] and cur["shot_size"] and prev["camera_angle"] and cur["camera_angle"]:
            if (prev["shot_size"], prev["camera_angle"]) == (cur["shot_size"], cur["camera_angle"]):
                warnings.append(
                    f"段{prev['index']} 与段{cur['index']} 的景别和角度完全相同"
                    f"（{cur['shot_size']}／{cur['camera_angle']}），画面会闷，建议至少换一个维度"
                )
        if prev["emotion_after"] and cur["emotion_after"] and prev["emotion_after"] == cur["emotion_after"]:
            warnings.append(
                f"段{prev['index']} 与段{cur['index']} 的情绪落点同为「{cur['emotion_after']}」，缺情绪落差"
            )
        if not allow_same_setup and prev["camera_move"] and prev["camera_move"] == cur["camera_move"] and cur["camera_move"] != "固定":
            warnings.append(
                f"段{prev['index']} 与段{cur['index']} 用了相同的运镜（{cur['camera_move']}），容易显得单调"
            )
    return {
        "total_segments": len(segments),
        "dialogue_language": str(data.get("dialogue_language") or "").strip(),
        "visual_motif": str(data.get("visual_motif") or "").strip(),
        "rhythm": str(data.get("rhythm") or "").strip(),
        "segments": segments,
        "rationale": str(data.get("rationale") or "").strip(),
        "warnings": warnings,
    }


def _storyboard_plan(
    payload: dict[str, Any],
    abort_controller: _RequestAbortController,
    *,
    settings: dict[str, Any] | None = None,
    analysis: str | None = None,
    references: list[dict[str, Any]] | None = None,
    extra_guidance: str = "",
    allow_same_setup: bool = False,
) -> dict[str, Any]:
    settings = settings or _read_prompt_api_config()
    if not _prompt_api_ready(settings):
        raise RuntimeError("请先打开原‘提示词优化 API 设置’，填写地址并选择模型")
    idea = str(payload.get("idea", "")).strip()
    if not idea:
        raise RuntimeError("请输入视频想法")
    mode = str(payload.get("mode", "ref2va")).strip().lower()
    if mode not in STORYBOARD_MODES:
        raise RuntimeError("提示词模式无效")
    duration = float(payload.get("duration_seconds", 5.0))
    if duration < 1.0 or duration > 30.0:
        raise RuntimeError("视频时长必须为1到30秒")
    output_language = "en" if str(payload.get("output_language", "zh")).lower() == "en" else "zh"
    references = [item for item in (references if references is not None else (payload.get("image_references") or [])) if isinstance(item, dict)][:9]
    if analysis is None:
        analysis = _storyboard_analyze_images(settings, references, abort_controller)
    abort_controller.raise_if_cancelled()
    manifest = "\n".join(
        f"@图片{index}：{Path(_resolve_comfy_image(reference)[0]).name}"
        for index, reference in enumerate(references, 1)
    ) or "无图片"
    max_segments = int(payload.get("max_segments") or STORYBOARD_AUTO_MAX_SEGMENTS)
    max_segments = max(1, min(STORYBOARD_AUTO_MAX_SEGMENTS * 2, max_segments))
    user = (
        f"视频模式：{STORYBOARD_MODES[mode]}\n"
        f"每段时长：{duration:g} 秒\n"
        f"段数上限：{max_segments}\n\n"
        f"用户剧情：\n{_normalize_reference_mentions(idea)}\n\n"
        f"可用图片槽位：\n{manifest}\n\n"
        f"逐图看图结果：\n{analysis or '无'}\n"
        + (f"\n{extra_guidance.strip()}\n" if extra_guidance.strip() else "")
    )
    raw = _request_prompt_api(
        settings,
        _storyboard_plan_contract(output_language),
        user,
        [],
        temperature=0.3,
        max_output_tokens=4000,
        enable_reasoning=False,
        abort_controller=abort_controller,
    )
    return _storyboard_plan_parse(raw, max_segments, allow_same_setup=allow_same_setup)


def _run_storyboard_job(job_id: str, payload: dict[str, Any]) -> None:
    with _STORYBOARD_JOB_LOCK:
        job = _STORYBOARD_JOBS[job_id]
        abort_controller = job["_abort_controller"]
        job.update(status="running", stage="逐图分析并生成完整分镜")
    try:
        result = _storyboard_generate(payload, abort_controller)
        with _STORYBOARD_JOB_LOCK:
            if abort_controller.event.is_set():
                job.update(status="cancelled", stage="已终止", error="")
            else:
                job.update(status="completed", stage="完成", result=result)
    except StoryboardCancelled:
        with _STORYBOARD_JOB_LOCK:
            job.update(status="cancelled", stage="已终止", error="")
    except StoryboardParseError as exc:
        with _STORYBOARD_JOB_LOCK:
            job.update(
                status="failed",
                stage="模型返回格式或片段数量需要检查，未自动重复付费生成",
                error=str(exc),
                result=exc.result,
            )
    except Exception as exc:
        with _STORYBOARD_JOB_LOCK:
            if abort_controller.event.is_set():
                job.update(status="cancelled", stage="已终止", error="")
            else:
                job.update(status="failed", stage="返回内容需要检查，未自动重复付费生成", error=str(exc))


def _run_storyboard_batch_job(job_id: str, payload: dict[str, Any]) -> None:
    """两阶段批量生成：先规划段数与每段职责，再逐段独立生成，避免一次输出多段导致重复。"""
    with _STORYBOARD_JOB_LOCK:
        job = _STORYBOARD_JOBS[job_id]
        abort_controller = job["_abort_controller"]
        job.update(status="running", stage="准备批量任务", progress=0.0)
    try:
        settings = _read_prompt_api_config()
        if not _prompt_api_ready(settings):
            raise RuntimeError("请先打开原‘提示词优化 API 设置’，填写地址并选择模型")
        idea = str(payload.get("idea", "")).strip()
        if not idea:
            raise RuntimeError("请输入视频想法")
        mode = str(payload.get("mode", "ref2va")).strip().lower()
        if mode not in STORYBOARD_MODES:
            raise RuntimeError("提示词模式无效")
        duration = float(payload.get("duration_seconds", 5.0))
        if duration < 1.0 or duration > 30.0:
            raise RuntimeError("视频时长必须为1到30秒")
        references = [item for item in (payload.get("image_references") or []) if isinstance(item, dict)][:9]
        _storyboard_validate_images(mode, references)

        with _STORYBOARD_JOB_LOCK:
            job.update(stage="逐图分析中")
        analysis = _storyboard_analyze_images(settings, references, abort_controller)
        abort_controller.raise_if_cancelled()

        with _STORYBOARD_JOB_LOCK:
            job.update(stage="规划分镜中")
        plan = _storyboard_plan(
            payload,
            abort_controller,
            settings=settings,
            analysis=analysis,
            references=references,
        )
        briefs = plan["segments"]
        total = len(briefs)
        with _STORYBOARD_JOB_LOCK:
            job.update(
                plan=plan,
                total=total,
                current=0,
                stage=f"分镜规划完成，共 {total} 段，开始逐段生成",
            )

        segments: list[str] = []
        for index, brief in enumerate(briefs):
            abort_controller.raise_if_cancelled()
            with _STORYBOARD_JOB_LOCK:
                job.update(
                    stage=f"生成第 {index + 1}/{total} 段：{brief.get('beat', '')}",
                    current=index + 1,
                    progress=round(index / total, 3),
                )
            one_payload = dict(payload)
            one_payload["segment_count"] = 1
            one_payload["self_contained_segments"] = True
            one_payload["visual_motif"] = plan.get("visual_motif", "")
            result = _storyboard_generate(
                one_payload,
                abort_controller,
                analysis_override=analysis,
                segment_brief=brief,
                prev_brief=briefs[index - 1] if index > 0 else None,
                next_brief=briefs[index + 1] if index + 1 < total else None,
                position=index + 1,
                total=total,
            )
            produced = result.get("segments") or []
            text_value = str(produced[0]).strip() if produced else ""
            if not text_value:
                raise RuntimeError(f"第 {index + 1} 段返回了空内容，已停止，不继续消耗额度")
            segments.append(text_value)

        with _STORYBOARD_JOB_LOCK:
            if abort_controller.event.is_set():
                job.update(status="cancelled", stage="已终止", error="")
            else:
                job.update(
                    status="completed",
                    stage=f"完成，共 {total} 段",
                    progress=1.0,
                    result={"global": "", "segments": segments, "plan": plan},
                )
    except StoryboardCancelled:
        with _STORYBOARD_JOB_LOCK:
            job.update(status="cancelled", stage="已终止", error="")
    except Exception as exc:
        with _STORYBOARD_JOB_LOCK:
            if abort_controller.event.is_set():
                job.update(status="cancelled", stage="已终止", error="")
            else:
                job.update(
                    status="failed",
                    stage="批量生成中断，已完成的部分不写入主界面",
                    error=str(exc),
                )


class MiniMaxH3PromptStudio:
    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {
                "prompt_mode": (["T2VA", "I2VA", "FL2VA", "L2VA", "Ref2VA"], {"default": "Ref2VA"}),
                "user_prompt": ("STRING", {"multiline": True, "default": "", "dynamicPrompts": False}),
                "duration_seconds": ("FLOAT", {"default": 5.0, "min": 1.0, "max": 30.0, "step": 1.0}),
                "reference_context": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "<Picture 1>: first connected image\n<Video 1>: first connected video\n<Audio 1>: synchronized audio from <Video 1>\n<Audio 2>: first standalone audio",
                        "dynamicPrompts": False,
                    },
                ),
                "edited_template": (
                    "STRING",
                    {"multiline": True, "default": REF_TEMPLATE, "dynamicPrompts": False},
                ),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("prompt",)
    FUNCTION = "run"
    CATEGORY = "MiniMax H3 Easy/Prompt"

    def run(
        self,
        prompt_mode: str,
        user_prompt: str,
        duration_seconds: float,
        reference_context: str,
        edited_template: str,
    ) -> tuple[str]:
        del prompt_mode, duration_seconds, reference_context
        value = edited_template.strip() or user_prompt.strip()
        value = _normalize_reference_mentions(value)
        return (value,)


@PromptServer.instance.routes.post("/minimax_h3/prompt_writer")
async def minimax_h3_prompt_writer(request: web.Request) -> web.Response:
    try:
        data = await request.json()
        prompt_mode = str(data.get("prompt_mode", "Ref2VA"))
        user_prompt = str(data.get("user_prompt", ""))
        duration = float(data.get("duration_seconds", 5.0))
        reference_context = str(data.get("reference_context", ""))
        image_references = data.get("image_references", [])
        output_language = "en" if str(data.get("output_language", "zh")).lower() == "en" else "zh"
        loop = asyncio.get_running_loop()
        result, vision_count, model = await loop.run_in_executor(
            None, _call_zen, prompt_mode, user_prompt, duration, reference_context, image_references, output_language
        )
        return web.json_response({"prompt": result, "model": model, "vision_count": vision_count})
    except Exception as exc:
        return web.json_response({"error": str(exc)}, status=400)


@PromptServer.instance.routes.post("/minimax_h3/storyboard/jobs")
async def minimax_h3_storyboard_create_job(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        job_id = uuid.uuid4().hex
        abort_controller = _RequestAbortController()
        with _STORYBOARD_JOB_LOCK:
            _STORYBOARD_JOBS[job_id] = {
                "job_id": job_id,
                "status": "queued",
                "stage": "准备任务",
                "result": None,
                "error": "",
                "_abort_controller": abort_controller,
            }
        threading.Thread(
            target=_run_storyboard_job,
            args=(job_id, payload),
            daemon=True,
            name=f"minimax-h3-storyboard-{job_id[:8]}",
        ).start()
        return web.json_response({"ok": True, "job_id": job_id})
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)


@PromptServer.instance.routes.get("/minimax_h3/storyboard/jobs/{job_id}")
async def minimax_h3_storyboard_get_job(request: web.Request) -> web.Response:
    with _STORYBOARD_JOB_LOCK:
        stored = _STORYBOARD_JOBS.get(request.match_info["job_id"], {})
        job = {key: value for key, value in stored.items() if not key.startswith("_")}
    if not job:
        return web.json_response({"ok": False, "error": "任务不存在"}, status=404)
    return web.json_response({"ok": True, **job})


@PromptServer.instance.routes.delete("/minimax_h3/storyboard/jobs/{job_id}")
async def minimax_h3_storyboard_cancel_job(request: web.Request) -> web.Response:
    job_id = request.match_info["job_id"]
    with _STORYBOARD_JOB_LOCK:
        job = _STORYBOARD_JOBS.get(job_id)
        if not job:
            return web.json_response({"ok": False, "error": "任务不存在"}, status=404)
        if job["status"] in {"completed", "failed", "cancelled"}:
            return web.json_response({"ok": True, "status": job["status"], "transport_aborted": 0})
        job.update(status="cancelling", stage="正在终止模型输出")
        abort_controller = job["_abort_controller"]
    closed = abort_controller.cancel()
    return web.json_response({"ok": True, "status": "cancelling", "transport_aborted": closed})


@PromptServer.instance.routes.post("/minimax_h3/storyboard/plan")
async def minimax_h3_storyboard_plan(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        abort_controller = _RequestAbortController()
        loop = asyncio.get_running_loop()
        plan = await loop.run_in_executor(
            None, lambda: _storyboard_plan(payload, abort_controller)
        )
        return web.json_response({"ok": True, "plan": plan})
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)


@PromptServer.instance.routes.post("/minimax_h3/storyboard/batch")
async def minimax_h3_storyboard_batch(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        job_id = uuid.uuid4().hex
        abort_controller = _RequestAbortController()
        with _STORYBOARD_JOB_LOCK:
            _STORYBOARD_JOBS[job_id] = {
                "job_id": job_id,
                "status": "queued",
                "stage": "准备批量任务",
                "progress": 0.0,
                "total": 0,
                "current": 0,
                "plan": None,
                "result": None,
                "error": "",
                "_abort_controller": abort_controller,
            }
        threading.Thread(
            target=_run_storyboard_batch_job,
            args=(job_id, payload),
            daemon=True,
            name=f"minimax-h3-batch-{job_id[:8]}",
        ).start()
        return web.json_response({"ok": True, "job_id": job_id})
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)


@PromptServer.instance.routes.get("/minimax_h3/prompt_writer/models")
async def minimax_h3_prompt_writer_models(request: web.Request) -> web.Response:
    del request
    settings = _read_prompt_api_config()
    return web.json_response({
        "models": [{"id": item, "label": item} for item in settings.get("available_models", [])],
        "default_model": settings.get("model", ""),
        "source": "custom-api",
    })


@PromptServer.instance.routes.get("/minimax_h3/prompt_writer/settings")
async def minimax_h3_prompt_writer_settings_get(request: web.Request) -> web.Response:
    del request
    return web.json_response({"ok": True, "settings": _read_prompt_api_config()})


@PromptServer.instance.routes.post("/minimax_h3/prompt_writer/settings")
async def minimax_h3_prompt_writer_settings_post(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        settings = _write_prompt_api_config(payload)
        return web.json_response({"ok": True, "settings": settings})
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)


@PromptServer.instance.routes.post("/minimax_h3/prompt_writer/models/fetch")
async def minimax_h3_prompt_writer_models_fetch(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        api_format = str(payload.get("api_format") or "openai")
        api_url = str(payload.get("api_url") or "")
        api_key = str(payload.get("api_key") or "")
        models = await asyncio.to_thread(_fetch_prompt_models, api_format, api_url, api_key)
        payload: dict[str, Any] = {"ok": True, "models": models}
        if str(api_format).strip().lower() == "local":
            # 把 mmproj 配对关系一并回传，界面上能看见它确实被识别到了
            try:
                from .h3_local_llm import pairing_summary

                payload["note"] = pairing_summary()
            except Exception:
                pass
        return web.json_response(payload)
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)


NODE_CLASS_MAPPINGS = {"gosick_233_MiniMaxH3PromptStudio": MiniMaxH3PromptStudio}
NODE_DISPLAY_NAME_MAPPINGS = {
    "gosick_233_MiniMaxH3PromptStudio": "gosick_233 · MiniMax H3 Prompt Studio"
}
