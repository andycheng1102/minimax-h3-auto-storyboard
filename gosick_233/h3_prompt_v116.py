"""Isolated v1.16 prompt generation using MiniMax's official H3 guides."""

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
from .h3_continuation_v116 import MAX_ALIGNED_SECONDS
from .h3_history_v116 import GenerationHistoryStore, install_completion_hook
from .h3_archive_v116 import archive_sizes, delete_archives, replay_graph, replay_merged_graphs


GUIDE_DIR = Path(__file__).resolve().parent / "prompt_guides" / "v116_official"
STYLE_DIR = Path(__file__).resolve().parent / "prompt_guides" / "v116_styles"
VISION_CACHE_DIR = shared.USER_DEFAULT_DIR / "minimax_h3_v116_vision_cache"
JOBS: dict[str, dict[str, Any]] = {}
JOB_LOCK = threading.Lock()
HISTORY = GenerationHistoryStore(shared.USER_DEFAULT_DIR / "minimax_h3_v114_generation_history.sqlite3")
HISTORY.merge_standalone_history(shared.USER_DEFAULT_DIR / "minimax_h3_v116_generation_history.sqlite3")
FIELDS = {
    "ref2va": ("subject_definitions", "summary", "retention_analysis", "detailed_description", "overall_soundscape", "non_diegetic_music"),
    "base": ("integrated_multimodal_description", "overall_soundscape", "non_diegetic_music"),
}


def _style_catalogs() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    directors = json.loads((STYLE_DIR / "director-styles.json").read_text(encoding="utf-8"))
    visuals = json.loads((STYLE_DIR / "visual-styles.json").read_text(encoding="utf-8"))
    if not isinstance(directors, list) or len(directors) != 54 or not isinstance(visuals, dict) or len(visuals) != 30:
        raise RuntimeError("v1.16 风格清单不完整")
    if "none" not in visuals:
        raise RuntimeError("画面风格缺少无风格选项")
    return directors, visuals


_LONG_TAKE_HINTS = ("长镜头", "不剪辑", "一镜到底", "连续跟拍", "生活流", "纪实跟拍")
_HANDHELD_HINTS = ("手持", "晃动", "呼吸", "随拍")
_CUT_HINTS = ("快切", "跳切", "硬切", "分切", "多机位", "交叉剪辑")


def _payload_language(payload: dict[str, Any]) -> str:
    return "en" if str(payload.get("output_language", "zh")).lower() == "en" else "zh"


def _style_camera_contract(payload: dict[str, Any], language: str = "zh") -> tuple[str, bool]:
    """把导演风格技法转成运镜约束，返回 (契约文本, 是否允许相邻段沿用同机位)。"""
    director_id = str(payload.get("director_style_id") or "none")
    visual_id = str(payload.get("visual_style_id") or "none")
    if director_id == "none" and visual_id == "none":
        return "", False
    directors, visuals = _style_catalogs()
    note: list[str] = []
    allow_same_setup = False
    is_english = language == "en"

    def pick(zh_text: str, en_text: str) -> str:
        return en_text if is_english else zh_text

    if director_id != "none":
        row = next((item for item in directors if item.get("id") == director_id), None)
        if row is None:
            raise ValueError("导演风格选项无效")
        label = str(row.get("label") or director_id)
        techniques = [str(item) for item in (row.get("techniques") or []) if item]
        style_text = str(row.get("style") or "").strip()
        lighting = str(row.get("lighting") or "").strip()
        joined = style_text + " " + " ".join(techniques)
        long_take = any(hint in joined for hint in _LONG_TAKE_HINTS)
        handheld = any(hint in joined for hint in _HANDHELD_HINTS)
        cutty = any(hint in joined for hint in _CUT_HINTS)
        allow_same_setup = long_take

        block = [pick(
            f"【导演风格运镜契约】本片导演风格为「{label}」，运镜与机位必须服从它，不能只当装饰参考。",
            f'[Director camera contract] This film follows "{label}". Camera and framing must obey it; it is not decorative.',
        )]
        if techniques:
            block.append(pick("核心技法：" + "、".join(techniques[:5]), "Core techniques: " + "; ".join(techniques[:5])))
        if style_text:
            block.append(pick("风格质感：" + style_text, "Look: " + style_text))
        if lighting:
            block.append(pick("光线处理：" + lighting, "Lighting: " + lighting))
        if long_take:
            block.append(pick(
                "本风格以长镜头与生活流为主：优先固定机位或缓速跟拍，不要使用轨道横移、环绕、升格这类高调度运动；"
                "允许相邻段落沿用同一机位与景别，靠人物距离、焦点、主体比例与呼吸变化推进，但不得原样复述上一段的动作。",
                "Long-take style: prefer locked-off or slow follow shots. Avoid dolly moves, orbiting, crane shots or "
                "speed-ramp showmanship. Adjacent segments may keep the same setup and shot size; advance through subject "
                "distance, focus or subject scale in frame, but never restate the previous segment's action.",
            ))
        elif cutty:
            block.append(pick(
                "本风格依赖剪辑节奏：相邻段落必须更换景别或水平角度，可用急推、跳切与短切，但每个切点要有信息理由。",
                "Cut-driven style: adjacent segments must change shot size or horizontal angle. Fast push-ins, jump cuts "
                "and short cuts are allowed, but every cut needs an informational reason.",
            ))
        else:
            block.append(pick(
                "本风格允许常规运动镜头：运镜写清动法与起止落点，相邻段落至少更换景别或角度中的一个维度。",
                "Standard coverage allowed: describe each camera move with its motion and landing point, and change at "
                "least one of shot size or angle between adjacent segments.",
            ))
        if handheld:
            block.append(pick(
                "允许手持呼吸感：固定镜头可写成「固定（手持轻微呼吸）」，跟拍时保留轻微晃动，不要写成机械稳定器运镜。",
                'Handheld breathing is welcome: a static shot may read "locked off with slight handheld breathing", and '
                "follow shots keep a gentle sway. Never describe it as gimbal-smooth.",
            ))
        note.append("\n".join(block))
    if visual_id != "none":
        row = visuals.get(visual_id)
        if row is None:
            raise ValueError("画面风格选项无效")
        v_label = str(row.get("label") or row.get("name") or visual_id)
        camera_style = str(row.get("cameraStyle") or "").strip()
        line = pick(
            f"【画面风格边界】「{v_label}」只负责材质、光比与色彩，不改变上面的运镜决策。",
            f'[Visual style boundary] "{v_label}" only controls material, contrast and colour; it never overrides the camera decisions above.',
        )
        if camera_style:
            line += pick(
                f"其自带的镜头质感为「{camera_style}」，与运镜契约冲突时以运镜契约为准。",
                f' Its own camera texture reads "{camera_style}"; when it conflicts with the camera contract, the contract wins.',
            )
        note.append(line)
    return "\n\n".join(note), allow_same_setup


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
    """Analyze image slots with v1.16 wording and a separate cache."""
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
- Output language (highest priority): all descriptive prose inside every field must be written in {prose}. Official field names, section order, alignment syntax, `[Shot N]`, timestamps, `<Subject N>`/`<Picture N>`/`<Video N>`/`<Audio N>`, `(S1)` and N/A stay in English. Every segment of this request must use the SAME descriptive language — never write one segment in one language and another segment in another language.
"""


def _brief_block(
    segment_brief: dict[str, Any] | None,
    prev_brief: dict[str, Any] | None,
    next_brief: dict[str, Any] | None,
    position: int | None,
    total: int | None,
    payload: dict[str, Any],
) -> str:
    """批量模式下发给模型的单段职责、上下文边界、篇幅与语速预算。

    中文输出时直接复用 shared 的中文版，避免整段英文指令把模型带跑成英文稿。
    """
    if str(payload.get("output_language", "zh")).lower() != "en":
        return shared._storyboard_brief_block(
            segment_brief, prev_brief, next_brief, position, total, payload
        )
    target_chars = int(payload.get("target_chars") or 0)
    blocks: list[str] = []
    if segment_brief:
        lines = ["SEGMENT SCOPE — this request covers exactly ONE segment."]
        lines.append(
            "Language rule for this block: the story beat, action and dialogue below may be written in Chinese as content "
            "reference only. Every descriptive sentence you produce must be in English; dialogue stays verbatim in its "
            "original language and must not be translated."
        )
        if position and total:
            lines.append(f"This is segment {position} of {total}.")
        beat = str(segment_brief.get("beat") or "").strip()
        key_action = str(segment_brief.get("key_action") or "").strip()
        if beat:
            lines.append(f"Story beat: {beat}")
        if key_action:
            lines.append(f"Key visible action: {key_action}")
        shot_purpose = str(segment_brief.get("shot_purpose") or "").strip()
        if shot_purpose:
            lines.append(f"Shot purpose (must be visible in the frame, never written as a note): {shot_purpose}")
        shot_bits: list[str] = []
        for label, field_name in (
            ("Shot size", "shot_size"),
            ("Horizontal angle", "camera_angle"),
            ("Camera height", "camera_height"),
            ("Lens", "lens"),
            ("Camera move", "camera_move"),
        ):
            field_value = str(segment_brief.get(field_name) or "").strip()
            if field_value:
                shot_bits.append(f"{label}: {field_value}")
        if shot_bits:
            lines.append(
                "Planned camera setup for this segment (write [Shot N] accordingly, do not substitute a different shot size or camera move):\n"
                + "; ".join(shot_bits)
            )
        emotion_before = str(segment_brief.get("emotion_before") or "").strip()
        emotion_after = str(segment_brief.get("emotion_after") or "").strip()
        if emotion_before or emotion_after:
            lines.append(
                f"Emotional arc: {emotion_before or '(opening)'} -> {emotion_after or '(closing)'}. "
                "This shift must be visible in performance, breathing or body state."
            )
        dialogue = segment_brief.get("dialogue") or []
        if isinstance(dialogue, list) and dialogue:
            rows: list[str] = []
            for item in dialogue:
                if not isinstance(item, dict):
                    continue
                speaker = str(item.get("speaker") or "").strip()
                text_value = str(item.get("text") or "").strip()
                if text_value:
                    rows.append(f"{speaker}: {text_value}" if speaker else text_value)
            if rows:
                lines.append(
                    "Dialogue for this segment (keep the original language and wording, never translate):\n"
                    + "\n".join(rows)
                )
        lines.append(
            "Write only this segment. Do not narrate other segments, and do not restate what the previous segment already completed."
        )
        blocks.append("\n".join(lines))
    context: list[str] = []
    if prev_brief:
        prev_beat = str(prev_brief.get("beat") or "").strip()
        if prev_beat:
            context.append(f"Previous segment ended with (continuity reference only, never restate): {prev_beat}")
    if next_brief:
        next_beat = str(next_brief.get("beat") or "").strip()
        if next_beat:
            context.append(f"Next segment will show (do not show it here): {next_beat}")
    if context:
        blocks.append("CONTEXT BOUNDARY\n" + "\n".join(context))
    motif = str(payload.get("visual_motif") or "").strip()
    if motif:
        blocks.append(
            f"VISUAL MOTIF — the whole film shares one recurring visual anchor: {motif}. "
            "It must appear at least once in this segment as a cross-segment cue; keep its shape, "
            "spatial relation and lighting behaviour stable between segments."
        )
    style_note_block = str(payload.get("style_move_note") or "").strip()
    if style_note_block:
        blocks.append(
            "STYLE CAMERA CONTRACT — the following camera rules are binding, not decorative. "
            "They outrank generic shot-variety habits; when they conflict with the planned camera move, follow the style:\n"
            + style_note_block
        )
    if target_chars > 0:
        blocks.append(
            f"LENGTH BUDGET — aim for about {target_chars} Chinese characters of descriptive prose. "
            "Expand environment, performance beats, action progression, camera movement and texture rather than "
            "compressing into short paragraphs. Official English field names, labels and alignment sentences do not "
            "count toward this budget."
        )
    blocks.append(
        "DIALOGUE PACING — time Chinese dialogue at "
        f"{shared.STORYBOARD_DIALOGUE_RATE_MIN:g}-{shared.STORYBOARD_DIALOGUE_RATE_MAX:g} characters per second. "
        "It must fit naturally inside this segment's duration with room left for reaction and action. "
        "Keep any user-specified language as given, never translate it."
    )
    return ("\n\n".join(blocks) + "\n\n") if blocks else ""


def _strip_fence(text: str) -> str:
    text = str(text or "").strip()
    match = re.fullmatch(r"```(?:text|markdown)?\s*(.*?)\s*```", text, flags=re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else text


def _split_segments(raw: str, count: int, allow_duplicate_fill: bool = False) -> list[str]:
    """宽松切段：先按 --- 切，再按 段N 切，都不行就整篇当一段。

    注意：默认不再用最后一段复制补齐段数。以前模型只给 1 段时会被复制成 N 段一模一样，
    用户看到的就是"三段提示词全相同"。现在宁可返回真实段数，让前端明确报错。
    """
    text = _strip_fence(raw)
    parts = [p.strip() for p in re.split(r"(?m)^\s*-{3,}\s*$", text) if p.strip()]
    if len(parts) < count:
        alt = [p.strip() for p in re.split(r"(?m)^\s*段\s*\d+\s*$", text) if p.strip()]
        if len(alt) >= count or len(alt) > len(parts):
            parts = alt
    if not parts:
        parts = [text.strip()]
    if allow_duplicate_fill and len(parts) < count:
        parts = parts + [parts[-1]] * (count - len(parts))
    return parts[:count]


def _lenient_segments(raw: str, count: int, reason: str) -> dict[str, Any]:
    """严格校验没过时的兜底。

    本地小模型经常漏一个字段、字段顺序换一下，或者把 [Shot 1] 写成 [镜头1]。
    按原逻辑这种稿子会被整份丢弃，前端只能拿到一句"格式不对"，输入框永远是空的。
    这里改成保留原文、只给警告 —— 用户自己看一眼就能改，比拿不到稿子强。
    """
    cleaned = []
    for index, segment in enumerate(_split_segments(raw, count), 1):
        body = re.sub(rf"^\s*段{index}\s*", "", segment, count=1).strip()
        cleaned.append(body or segment)
    return {
        "global": "",
        "segments": cleaned,
        "raw": raw,
        "warnings": [f"模型输出未完全符合官方格式（{reason}），已按原文保留，请核对字段"],
    }


def _validate_segments(raw: str, count: int, mode: str) -> dict[str, Any]:
    fields = FIELDS["ref2va" if mode == "ref2va" else "base"]
    try:
        parsed = shared._storyboard_parse(raw, count)
    except shared.StoryboardParseError:
        return _lenient_segments(raw, count, "分段标记无法解析")
    except Exception:
        return _lenient_segments(raw, count, "分段标记无法解析")
    if parsed["global"]:
        return _lenient_segments(raw, count, "模型添加了未请求的全局提示词")
    cleaned = []
    for index, segment in enumerate(parsed["segments"], 1):
        body = re.sub(rf"^\s*段{index}\s*", "", segment, count=1).strip()
        headings = re.findall(r"(?m)^([a-z][a-z_]*):", body)
        if headings != list(fields):
            return _lenient_segments(raw, count, f"段{index}官方字段不完整或顺序不对")
        if not re.search(r"\[Shot 1\]", body):
            return _lenient_segments(raw, count, f"段{index}缺少 [Shot 1] 标记")
        cleaned.append(body)
    return {"global": "", "segments": cleaned, "raw": raw, "warnings": []}


def _generate(
    payload: dict[str, Any],
    abort: shared._RequestAbortController,
    *,
    analysis_override: str | None = None,
    segment_brief: dict[str, Any] | None = None,
    prev_brief: dict[str, Any] | None = None,
    next_brief: dict[str, Any] | None = None,
    position: int | None = None,
    total: int | None = None,
) -> dict[str, Any]:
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
    if not 1 <= count <= 128 or not 0 < duration <= MAX_ALIGNED_SECONDS or mode not in shared.STORYBOARD_MODES:
        raise ValueError("片段数量、时长或提示词模式无效")
    language = "en" if str(payload.get("output_language", "zh")).lower() == "en" else "zh"
    reasoning = payload.get("enable_reasoning", False)
    effort = payload.get("reasoning_effort")
    budget = payload.get("max_output_tokens", min(24000, 4200 + 1800 * count))
    if not isinstance(reasoning, bool) or effort not in (None, "low", "high", "max"):
        raise ValueError("思考模式参数无效")
    if not isinstance(budget, int) or isinstance(budget, bool) or not 1000 <= budget <= 64000:
        raise ValueError("输出 token 上限必须为1000到64000的整数")
    target_chars = int(payload.get("target_chars") or 0)
    if target_chars > 0:
        budget = min(budget, max(4000, min(32000, int(target_chars * 2.2) + 2000)))
    references = [x for x in (payload.get("image_references") or []) if isinstance(x, dict)][:9]
    shared._storyboard_validate_images(mode, references)
    analysis = (
        analysis_override
        if analysis_override is not None
        else _analyze_images(settings, references, abort)
    )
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
    extra_style = ""
    if not str(payload.get("style_move_note") or "").strip():
        camera_note, _allow_same = _style_camera_contract(payload, _payload_language(payload))
        extra_style = camera_note
    user = (
        f"Mode: {shared.STORYBOARD_MODES[mode]}\n"
        f"Video idea:\n{shared._normalize_reference_mentions(idea)}\n\n"
        + _brief_block(segment_brief, prev_brief, next_brief, position, total, payload)
        + f"Available image slots:\n{manifest}\n\n"
        f"Other reference labels:\n{str(payload.get('reference_context', '')).strip() or 'None'}\n\n"
        f"Image observations (visible evidence only):\n{analysis or 'None'}\n\n"
        "Do not ask questions. Preserve the user's dialogue meaning, speaker, and order. "
        "Use only supplied references. Output exactly the requested segment count."
    ) + _style_guidance(payload) + (("\n\n" + extra_style) if extra_style else "")
    final_language_lock = shared._storyboard_final_language_check(language)
    if final_language_lock:
        user = user + "\n\n" + final_language_lock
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


def _plan(payload: dict[str, Any], abort: shared._RequestAbortController) -> dict[str, Any]:
    style_note, allow_same = _style_camera_contract(payload, _payload_language(payload))
    return shared._storyboard_plan(
        payload,
        abort,
        extra_guidance=style_note,
        allow_same_setup=allow_same,
    )


def _run_batch_job(job_id: str, payload: dict[str, Any]) -> None:
    """两阶段：先规划段数与每段职责，再逐段独立生成，避免一次输出多段时内容重复。"""
    with JOB_LOCK:
        job = JOBS[job_id]
        abort = job["_abort_controller"]
        job.update(status="running", stage="准备批量任务", progress=0.0)
    try:
        settings = shared._read_prompt_api_config()
        if not shared._prompt_api_ready(settings):
            raise RuntimeError("请先设置提示词模型（选择本地 GGUF 模型，或填写 API 地址与模型）")
        idea = str(payload.get("idea", "")).strip()
        if not idea:
            raise ValueError("请输入视频想法")
        mode = str(payload.get("mode", "ref2va")).lower()
        if mode not in shared.STORYBOARD_MODES:
            raise ValueError("提示词模式无效")
        duration = float(payload.get("duration_seconds", 5))
        if not 0 < duration <= MAX_ALIGNED_SECONDS:
            raise ValueError("片段时长无效")
        references = [x for x in (payload.get("image_references") or []) if isinstance(x, dict)][:9]
        shared._storyboard_validate_images(mode, references)

        with JOB_LOCK:
            job.update(stage="逐图分析中")
        analysis = _analyze_images(settings, references, abort)
        abort.raise_if_cancelled()

        with JOB_LOCK:
            job.update(stage="规划分镜中")
        style_note, allow_same_setup = _style_camera_contract(payload, _payload_language(payload))
        plan = shared._storyboard_plan(
            payload,
            abort,
            settings=settings,
            analysis=analysis,
            references=references,
            extra_guidance=style_note,
            allow_same_setup=allow_same_setup,
        )
        briefs = plan["segments"]
        total = len(briefs)
        with JOB_LOCK:
            job.update(plan=plan, total=total, current=0, stage=f"分镜规划完成，共 {total} 段，开始逐段生成")

        segments: list[str] = []
        for index, brief in enumerate(briefs):
            abort.raise_if_cancelled()
            with JOB_LOCK:
                job.update(
                    stage=f"生成第 {index + 1}/{total} 段：{brief.get('beat', '')}",
                    current=index + 1,
                    progress=round(index / total, 3),
                )
            one = _generate(
                {
                    **payload,
                    "segment_count": 1,
                    "visual_motif": plan.get("visual_motif", ""),
                    "style_move_note": style_note,
                },
                abort,
                analysis_override=analysis,
                segment_brief=brief,
                prev_brief=briefs[index - 1] if index > 0 else None,
                next_brief=briefs[index + 1] if index + 1 < total else None,
                position=index + 1,
                total=total,
            )
            produced = one.get("segments") or []
            text_value = str(produced[0]).strip() if produced else ""
            if not text_value:
                raise RuntimeError(f"第 {index + 1} 段返回了空内容，已停止，不继续消耗额度")
            segments.append(text_value)

        with JOB_LOCK:
            if abort.event.is_set():
                job.update(status="cancelled", stage="已终止")
            else:
                job.update(
                    status="completed",
                    stage=f"完成，共 {total} 段",
                    progress=1.0,
                    result={"global": "", "segments": segments, "plan": plan, "warnings": []},
                )
    except shared.StoryboardCancelled:
        with JOB_LOCK:
            job.update(status="cancelled", stage="已终止")
    except Exception as exc:
        with JOB_LOCK:
            job.update(
                status="cancelled" if abort.event.is_set() else "failed",
                stage="已终止" if abort.event.is_set() else "批量生成中断，已完成的部分不写入主界面",
                error="" if abort.event.is_set() else str(exc),
            )


@PromptServer.instance.routes.post("/minimax_h3/v116/prompt/plan")
async def v116_plan_only(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        abort = shared._RequestAbortController()
        loop = asyncio.get_running_loop()
        plan = await loop.run_in_executor(None, lambda: _plan(payload, abort))
        return web.json_response({"ok": True, "plan": plan})
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)


@PromptServer.instance.routes.post("/minimax_h3/v116/prompt/batch")
async def v116_batch(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        job_id = uuid.uuid4().hex
        with JOB_LOCK:
            JOBS[job_id] = dict(
                job_id=job_id,
                status="queued",
                stage="准备批量任务",
                progress=0.0,
                total=0,
                current=0,
                plan=None,
                result=None,
                error="",
                _abort_controller=shared._RequestAbortController(),
            )
        threading.Thread(
            target=_run_batch_job,
            args=(job_id, payload),
            daemon=True,
            name=f"minimax-h3-v116-batch-{job_id[:8]}",
        ).start()
        return web.json_response({"ok": True, "job_id": job_id})
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)


@PromptServer.instance.routes.get("/minimax_h3/v116/history")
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


@PromptServer.instance.routes.post("/minimax_h3/v116/history/latent/{archive_id}/replay")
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


@PromptServer.instance.routes.post("/minimax_h3/v116/history/merged/{entry_id}/replay")
async def prepare_merged_replay(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        graph, easy_id = payload["graph"], payload["easy_id"]
        if not isinstance(graph, dict) or not isinstance(easy_id, str):
            raise ValueError("当前工作流数据无效")
        merge = await asyncio.to_thread(HISTORY.get_merge, request.match_info["entry_id"])
        chain_id, prompts = await asyncio.to_thread(replay_merged_graphs, merge, graph, easy_id)
        return web.json_response({"ok": True, "chain_id": chain_id, "prompts": prompts})
    except (ValueError, FileNotFoundError, KeyError, TypeError, IndexError) as error:
        return web.json_response({"ok": False, "error": str(error)}, status=400)


@PromptServer.instance.routes.delete("/minimax_h3/v116/history/latent/{archive_id}")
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


@PromptServer.instance.routes.get("/minimax_h3/v116/history/{entry_id}/thumbnail/{branch}")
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


@PromptServer.instance.routes.post("/minimax_h3/v116/history/favorite")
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


@PromptServer.instance.routes.post("/minimax_h3/v116/history/delete")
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


@PromptServer.instance.routes.post("/minimax_h3/v116/history/clear")
async def clear_history(request: web.Request) -> web.Response:
    try:
        deleted = await asyncio.to_thread(HISTORY.clear)
        return web.json_response({"ok": True, "deleted": deleted})
    except Exception as exc:
        return web.json_response({"ok": False, "error": f"无法清空生成历史：{exc}"}, status=500)


@PromptServer.instance.routes.get("/minimax_h3/v116/prompt/styles")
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


@PromptServer.instance.routes.post("/minimax_h3/v116/prompt/jobs")
async def create_job(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        job_id = uuid.uuid4().hex
        with JOB_LOCK:
            JOBS[job_id] = dict(job_id=job_id, status="queued", stage="准备任务", result=None, error="", _abort_controller=shared._RequestAbortController())
        threading.Thread(target=_run_job, args=(job_id, payload), daemon=True, name=f"h3-v116-prompt-{job_id[:8]}").start()
        return web.json_response({"ok": True, "job_id": job_id})
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)


@PromptServer.instance.routes.get("/minimax_h3/v116/prompt/jobs/{job_id}")
async def get_job(request: web.Request) -> web.Response:
    with JOB_LOCK:
        job = {k: v for k, v in JOBS.get(request.match_info["job_id"], {}).items() if not k.startswith("_")}
    return web.json_response({"ok": True, **job} if job else {"ok": False, "error": "任务不存在"}, status=200 if job else 404)


@PromptServer.instance.routes.delete("/minimax_h3/v116/prompt/jobs/{job_id}")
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
