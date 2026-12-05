"""Isolated v1.15 prompt generation using MiniMax's official H3 guides."""

import asyncio
import hashlib
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any

from aiohttp import web
from server import PromptServer

from . import prompt_writer as shared
from .h3_history_v115 import GenerationHistoryStore, install_completion_hook
from .h3_archive_v115 import archive_sizes, delete_archives, replay_graph


GUIDE_DIR = Path(__file__).resolve().parent / "prompt_guides" / "v115_official"
STYLE_DIR = Path(__file__).resolve().parent / "prompt_guides" / "v115_styles"
VISION_CACHE_DIR = shared.USER_DEFAULT_DIR / "minimax_h3_v115_vision_cache"
JOBS: dict[str, dict[str, Any]] = {}
JOB_LOCK = threading.Lock()
HISTORY = GenerationHistoryStore(shared.USER_DEFAULT_DIR / "minimax_h3_v114_generation_history.sqlite3")
FIELDS = {
    "ref2va": ("subject_definitions", "summary", "retention_analysis", "detailed_description", "overall_soundscape", "non_diegetic_music"),
    "base": ("integrated_multimodal_description", "overall_soundscape", "non_diegetic_music"),
}


def _style_catalogs() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    directors = json.loads((STYLE_DIR / "director-styles.json").read_text(encoding="utf-8"))
    visuals = json.loads((STYLE_DIR / "visual-styles.json").read_text(encoding="utf-8"))
    if not isinstance(directors, list) or len(directors) != 54 or not isinstance(visuals, dict) or len(visuals) != 30:
        raise RuntimeError("v1.15 风格清单不完整")
    if "none" not in visuals:
        raise RuntimeError("画面风格缺少无风格选项")
    return directors, visuals


def _style_guidance(payload: dict[str, Any]) -> str:
    director_id = str(payload.get("director_style_id") or "none")
    visual_id = str(payload.get("visual_style_id") or "none")
    if director_id == visual_id == "none":
        return ""
    directors, visuals = _style_catalogs()
    director_map = {row["id"]: row for row in directors}
    if director_id != "none" and director_id not in director_map:
        raise ValueError("导演风格选项无效")
    if visual_id not in visuals:
        raise ValueError("画面风格选项无效")
    blocks = []
    if director_id != "none":
        row = director_map[director_id]
        techniques = ", ".join(str(item) for item in row.get("techniques", [])[:4] if item)
        blocks.append("Director craft reference (storytelling, framing, camera, editing, light):\n" + "\n".join(
            line for line in (str(row.get("style", "")).strip(), techniques, str(row.get("lighting", "")).strip()) if line
        ))
    if visual_id != "none":
        row = visuals[visual_id]
        fields = ("description", "characterStyle", "sceneStyle", "lighting", "colorPalette", "cameraStyle", "renderQuality", "videoSuffix")
        blocks.append("Visual craft reference (appearance and rendering):\n" + "\n".join(
            str(row.get(field, "")).strip() for field in fields if row.get(field)
        ))
    return (
        "\n\nOptional style guidance. Apply only traits compatible with the user's story, assets, and stated instructions. "
        "The director reference controls shot choices; the visual reference controls the image look. "
        "Do not write director names, film titles, style IDs, or these reference headings in the final H3 prompt.\n"
        + "\n\n".join(blocks)
    )


def _official_guide(mode: str) -> str:
    name = "ref-en.txt" if mode == "ref2va" else "base-en.txt"
    # Only the two official reference guides contain model-facing instructions.
    return (GUIDE_DIR / name).read_text(encoding="utf-8")


def _analyze_images(settings: dict[str, Any], references: list[dict[str, Any]], abort: shared._RequestAbortController) -> str:
    """Analyze image slots with v1.15 wording and a separate cache."""
    if not references:
        return ""
    vision_settings = shared._storyboard_vision_settings(settings)
    notes = []
    for index, reference in enumerate(references, 1):
        abort.raise_if_cancelled()
        _path, data, _mime = shared._resolve_comfy_image(reference)
        digest = hashlib.sha256(data + str(vision_settings.get("api_url", "")).encode() + str(vision_settings.get("model", "")).encode()).hexdigest()
        cache_path = VISION_CACHE_DIR / f"{digest}.json"
        try:
            note = str(json.loads(cache_path.read_text(encoding="utf-8")).get("text", "")).strip()
        except (OSError, ValueError, TypeError, AttributeError):
            note = ""
        if not note:
            note = shared._clean_storyboard_vision_result(shared._request_prompt_api(
                vision_settings,
                "You analyze an image for a MiniMax H3 prompt. Report only visible, supported facts. Do not invent identity, motion, backstory, or unseen details. Return plain text without Markdown.",
                f"Analyze only <Picture {index}>. Describe visible people, clothing, pose, framing, environment, lighting, readable text, and important object relationships. Do not refer to other images.",
                [{**reference, "tag": f"<Picture {index}>"}], temperature=0.0,
                max_output_tokens=1600, abort_controller=abort,
            ))
            if not note:
                raise RuntimeError(f"<Picture {index}> 的识图模型返回了空内容")
            VISION_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps({"text": note}, ensure_ascii=False), encoding="utf-8")
        notes.append(f"<Picture {index}>: {note}")
    return "\n\n".join(notes)


def _format_contract(mode: str, count: int, duration: float, language: str) -> str:
    fields = FIELDS["ref2va" if mode == "ref2va" else "base"]
    prose = "Simplified Chinese" if language == "zh" else "English"
    return f"""Runtime requirements for this ComfyUI workflow:
- Produce exactly {count} independent, copy-ready segments, each describing exactly {duration:.2f} seconds. Start each with a single line `段N` (N starts at 1); separate segments with a line containing only `---`. Do not add a global preface, notes, Markdown fences, or extra headings. If the answer is long, compress each segment evenly; never omit a segment.
- For each segment, use exactly these official top-level field names in this order: {', '.join(fields)}. Each field name ends with a colon. For I2VA, FL2VA, and L2VA, place the official alignment sentence before the fields as prescribed by the guide. T2VA has no alignment sentence.
- Write descriptive prose inside those fields in {prose}. This language choice overrides the official guide's English-only prose instruction when Chinese is selected. Keep official field names, order, alignment syntax, `[Shot N]`, `At MM:SS.mmm`, `<Subject N>`, `<Picture N>`, `<Video N>`, `<Audio N>`, `(S1)`, `<d>[Language] ...</d>`, and `N/A` in English and unchanged. Preserve dialogue, lyrics, and visible text in the language requested by the user.
- Opening shot is `[Shot 1]` without a timestamp. Later shots use `[Shot N] At MM:SS.mmm,` with increasing times inside the clip. Put every audible spoken or sung utterance inside a closed `<d>[Language] ...</d>` tag with a stable speaker ID.
- Each segment must stand alone. Preserve identity, appearance, clothing, setting, reference roles, and continuity from prior segments when requested. Do not invent reference slots, image contents, or audio/video facts. Numbered image slots keep their supplied meanings.
- Follow the user's requested shot pacing. Keep soundscape for ambience and physical sounds, and non_diegetic_music for audience-only score or N/A.
"""


def _validate_segments(raw: str, count: int, mode: str) -> dict[str, Any]:
    parsed = shared._storyboard_parse(raw, count)
    if parsed["global"]:
        raise shared.StoryboardParseError("模型添加了未请求的全局提示词；原始结果已保留", {**parsed, "partial": True})
    fields = FIELDS["ref2va" if mode == "ref2va" else "base"]
    cleaned = []
    for index, segment in enumerate(parsed["segments"], 1):
        body = re.sub(rf"^\s*段{index}\s*", "", segment, count=1).strip()
        headings = re.findall(r"(?m)^([a-z][a-z_]*):", body)
        if headings != list(fields):
            raise shared.StoryboardParseError(
                f"段{index}的官方字段不完整或顺序不对；原始结果已保留",
                {**parsed, "partial": True},
            )
        if not re.search(r"\[Shot 1\]", body):
            raise shared.StoryboardParseError(
                f"段{index}缺少官方 [Shot 1] 标记；原始结果已保留",
                {**parsed, "partial": True},
            )
        cleaned.append(body)
    return {"global": "", "segments": cleaned, "raw": raw}


def _generate(payload: dict[str, Any], abort: shared._RequestAbortController) -> dict[str, Any]:
    abort.raise_if_cancelled()
    settings = shared._read_prompt_api_config()
    if not shared._prompt_api_ready(settings):
        raise RuntimeError("请先设置提示词模型（选择本地 GGUF 模型，或填写 API 地址与模型）")
    idea = str(payload.get("idea", "")).strip()
    if not idea:
        raise ValueError("请输入视频想法")
    count = int(payload.get("segment_count", 1))
    duration = float(payload.get("duration_seconds", 5))
    mode = str(payload.get("mode", "ref2va")).lower()
    if not 1 <= count <= 128 or not 1 <= duration <= 30 or mode not in shared.STORYBOARD_MODES:
        raise ValueError("片段数量、时长或提示词模式无效")
    language = "en" if str(payload.get("output_language", "zh")).lower() == "en" else "zh"
    reasoning = payload.get("enable_reasoning", False)
    effort = payload.get("reasoning_effort")
    budget = payload.get("max_output_tokens", min(24000, 4200 + 1800 * count))
    if not isinstance(reasoning, bool) or effort not in (None, "low", "high", "max"):
        raise ValueError("思考模式参数无效")
    if not isinstance(budget, int) or isinstance(budget, bool) or not 1000 <= budget <= 64000:
        raise ValueError("输出 token 上限必须为1000到64000的整数")
    references = [x for x in (payload.get("image_references") or []) if isinstance(x, dict)][:9]
    shared._storyboard_validate_images(mode, references)
    analysis = _analyze_images(settings, references, abort)
    abort.raise_if_cancelled()
    manifest = "\n".join(
        f"<Picture {i}>: {Path(shared._resolve_comfy_image(ref)[0]).name}"
        for i, ref in enumerate(references, 1)
    ) or "None"
    system = (
        "You write final prompts for MiniMax H3. Follow the official guide below, then the workflow requirements. "
        "Return only the requested segments.\n\n"
        + _official_guide(mode) + "\n\n" + _format_contract(mode, count, duration, language)
    )
    user = (
        f"Mode: {shared.STORYBOARD_MODES[mode]}\n"
        f"Video idea:\n{shared._normalize_reference_mentions(idea)}\n\n"
        f"Available image slots:\n{manifest}\n\n"
        f"Other reference labels:\n{str(payload.get('reference_context', '')).strip() or 'None'}\n\n"
        f"Image observations (visible evidence only):\n{analysis or 'None'}\n\n"
        "Do not ask questions. Preserve the user's dialogue meaning, speaker, and order. "
        "Use only supplied references. Output exactly the requested segment count."
    ) + _style_guidance(payload)
    raw = shared._request_prompt_api(
        settings, system, user, [], temperature=0.7, max_output_tokens=budget,
        enable_reasoning=reasoning, reasoning_effort=effort, abort_controller=abort,
    )
    result = _validate_segments(raw, count, mode)
    result.update(model=settings["model"], vision_count=len(references))
    return result


def _run_job(job_id: str, payload: dict[str, Any]) -> None:
    with JOB_LOCK:
        job = JOBS[job_id]
        abort = job["_abort_controller"]
        job.update(status="running", stage="读取官方指南并生成提示词")
    try:
        result = _generate(payload, abort)
        with JOB_LOCK:
            job.update(status="cancelled" if abort.event.is_set() else "completed", stage="完成", result=result)
    except shared.StoryboardCancelled:
        with JOB_LOCK:
            job.update(status="cancelled", stage="已终止")
    except shared.StoryboardParseError as exc:
        with JOB_LOCK:
            job.update(status="failed", stage="格式需要检查，未自动重新请求", error=str(exc), result=exc.result)
    except Exception as exc:
        with JOB_LOCK:
            job.update(status="cancelled" if abort.event.is_set() else "failed", stage="已终止" if abort.event.is_set() else "生成失败", error="" if abort.event.is_set() else str(exc))


@PromptServer.instance.routes.get("/minimax_h3/v115/history")
async def get_history(request: web.Request) -> web.Response:
    try:
        limit = int(request.query.get("limit", "50"))
        before = int(request.query["before"]) if "before" in request.query else None
        favorites = request.query.get("favorites", "0")
        if favorites not in {"0", "1"}:
            raise ValueError("历史筛选参数无效")
        data = await asyncio.to_thread(HISTORY.list_entries, limit, before, request.query.get("q", ""),
                                       favorites == "1", request.query.get("entry_id", ""),
                                       request.query.get("latent_originals") == "1",
                                       request.query.get("original_archive_id", ""))
        return web.json_response({"ok": True, **data})
    except ValueError:
        return web.json_response({"ok": False, "error": "历史分页参数无效"}, status=400)
    except Exception as exc:
        return web.json_response({"ok": False, "error": f"无法读取生成历史：{exc}"}, status=500)


@PromptServer.instance.routes.post("/minimax_h3/v115/history/latent/{archive_id}/replay")
async def prepare_history_replay(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        graph, easy_id = payload["graph"], payload["easy_id"]
        if not isinstance(graph, dict) or not isinstance(easy_id, str):
            raise ValueError("当前工作流数据无效")
        prompt = await asyncio.to_thread(replay_graph, request.match_info["archive_id"], graph, easy_id)
        return web.json_response({"ok": True, "prompt": prompt})
    except (ValueError, FileNotFoundError, KeyError, TypeError, IndexError) as error:
        return web.json_response({"ok": False, "error": str(error)}, status=400)


@PromptServer.instance.routes.delete("/minimax_h3/v115/history/latent/{archive_id}")
async def remove_history_latent(request: web.Request) -> web.Response:
    running, pending = PromptServer.instance.prompt_queue.get_current_queue_volatile()
    if running or pending:
        return web.json_response({"ok": False, "error": "请等生成队列空闲后再清理 Latent"}, status=409)
    try:
        archive_id = request.match_info["archive_id"]
        ids = archive_sizes() if archive_id == "all" else [archive_id]
        deleted = delete_archives(ids)
        return web.json_response({"ok": True, "deleted": deleted})
    except (ValueError, OSError) as error:
        return web.json_response({"ok": False, "error": str(error)}, status=400)


_THUMBNAIL_LIMIT = asyncio.Semaphore(2)


@PromptServer.instance.routes.get("/minimax_h3/v115/history/{entry_id}/thumbnail/{branch}")
async def history_thumbnail(request: web.Request) -> web.Response:
    import folder_paths

    try:
        async with _THUMBNAIL_LIMIT:
            image = await asyncio.to_thread(HISTORY.thumbnail, request.match_info["entry_id"],
                                            request.match_info["branch"], Path(folder_paths.get_output_directory()))
        return web.Response(body=image, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
    except FileNotFoundError:
        raise web.HTTPNotFound(text="视频文件已移动、删除，或没有独立保存")
    except Exception:
        raise web.HTTPUnprocessableEntity(text="无法读取视频缩略图")


@PromptServer.instance.routes.post("/minimax_h3/v115/history/favorite")
async def favorite_history(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("收藏参数无效")
        result = await asyncio.to_thread(HISTORY.set_favorite, payload.get("id"), payload.get("favorite"))
        return web.json_response({"ok": True, **result})
    except FileNotFoundError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=404)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)
    except Exception as exc:
        return web.json_response({"ok": False, "error": f"无法保存收藏：{exc}"}, status=500)


@PromptServer.instance.routes.post("/minimax_h3/v115/history/delete")
async def delete_history(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("请选择有效历史记录")
        deleted = await asyncio.to_thread(HISTORY.delete_entries, payload.get("ids"))
        return web.json_response({"ok": True, "deleted": deleted})
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)
    except Exception as exc:
        return web.json_response({"ok": False, "error": f"无法删除生成历史：{exc}"}, status=500)


@PromptServer.instance.routes.post("/minimax_h3/v115/history/clear")
async def clear_history(request: web.Request) -> web.Response:
    try:
        deleted = await asyncio.to_thread(HISTORY.clear)
        return web.json_response({"ok": True, "deleted": deleted})
    except Exception as exc:
        return web.json_response({"ok": False, "error": f"无法清空生成历史：{exc}"}, status=500)


@PromptServer.instance.routes.get("/minimax_h3/v115/prompt/styles")
async def get_styles(request: web.Request) -> web.Response:
    del request
    try:
        directors, visuals = _style_catalogs()
        return web.json_response({
            "ok": True,
            "directors": [{"id": "none", "label": "无", "style": "人为输入提示词要求或由模型自由发挥", "nameEn": ""}, *directors],
            "visuals": list(visuals.values()),
        })
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=500)


@PromptServer.instance.routes.post("/minimax_h3/v115/prompt/jobs")
async def create_job(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        job_id = uuid.uuid4().hex
        with JOB_LOCK:
            JOBS[job_id] = dict(job_id=job_id, status="queued", stage="准备任务", result=None, error="", _abort_controller=shared._RequestAbortController())
        threading.Thread(target=_run_job, args=(job_id, payload), daemon=True, name=f"h3-v115-prompt-{job_id[:8]}").start()
        return web.json_response({"ok": True, "job_id": job_id})
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)


@PromptServer.instance.routes.get("/minimax_h3/v115/prompt/jobs/{job_id}")
async def get_job(request: web.Request) -> web.Response:
    with JOB_LOCK:
        job = {k: v for k, v in JOBS.get(request.match_info["job_id"], {}).items() if not k.startswith("_")}
    return web.json_response({"ok": True, **job} if job else {"ok": False, "error": "任务不存在"}, status=200 if job else 404)


@PromptServer.instance.routes.delete("/minimax_h3/v115/prompt/jobs/{job_id}")
async def cancel_job(request: web.Request) -> web.Response:
    with JOB_LOCK:
        job = JOBS.get(request.match_info["job_id"])
        if not job:
            return web.json_response({"ok": False, "error": "任务不存在"}, status=404)
        if job["status"] in {"completed", "failed", "cancelled"}:
            return web.json_response({"ok": True, "status": job["status"], "transport_aborted": 0})
        job.update(status="cancelling", stage="正在终止模型输出")
        abort = job["_abort_controller"]
    return web.json_response({"ok": True, "status": "cancelling", "transport_aborted": abort.cancel()})


if getattr(PromptServer.instance, "prompt_queue", None) is not None:
    install_completion_hook(PromptServer.instance.prompt_queue, HISTORY)
