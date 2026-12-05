"""h3_local_llm.py — gosick_233 的进程内 GGUF 推理后端

挂载策略移植自 ComfyUI-Banzhang/banzhang_translator（班长那套），要点：
  1. 进程内 llama_cpp.Llama，不走 HTTP、不占端口、无需另起服务
  2. 两档构造：FlashAttention + q8_0 量化 KV 优先，失败自动回退 f16 KV
  3. 单模型缓存：换模型 / 换上下文 / 换 GPU 层数都会淘汰旧 key
  4. 用完真卸载：close() + 断引用 + gc.collect() + cuda.empty_cache()
  5. mmproj 自动配对，视觉塔显式 use_gpu=True

对外只暴露三个函数：
  list_local_models()  -> 可选的模型 id 列表（相对路径）
  generate_chat(...)   -> 文本 / 多模态生成，返回纯文本
  describe_status()    -> 运行时就绪情况，供报错时提示

环境变量（都可选）：
  H3_LOCAL_GGUF_DIRS   额外的 GGUF 搜索目录，多个用 ; 分隔
  H3_LOCAL_CTX         默认上下文长度，默认 32768
  H3_LOCAL_GPU_LAYERS  默认 GPU 层数，默认 -1（全部上卡）
  H3_LOCAL_KEEP_LOADED 设 1 则生成后不卸载（显存换速度，默认 0）
"""

from __future__ import annotations

import gc
import os
import re
import sys
import threading
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 目录与模型发现
# ---------------------------------------------------------------------------

_GGUF_SUFFIX = ".gguf"
_MODEL_CACHE: dict[str, Any] = {}
_CACHE_LOCK = threading.RLock()
_GEN_LOCK = threading.RLock()  # llama.cpp 上下文不可并发调用
_IDLE_TIMER: threading.Timer | None = None
_IDLE_LOCK = threading.Lock()
_DLL_READY = False


def _prepare_dll_path() -> None:
    """Windows 下补齐 llama_cpp 的 CUDA 依赖搜索路径。

    llama_cpp 的 ggml-cuda.dll 依赖两个不在它自己 lib 目录里的 DLL：
      · cublas64_13.dll     —— torch 自带（site-packages/torch/lib）
      · nvcudart_hybrid64.dll —— 显卡驱动自带（DriverStore/FileRepository/nv_dispi*）
    缺任何一个都会报 "Could not find module ggml.dll (or one of its dependencies)"，
    而报错信息完全看不出真凶。这里只加搜索路径，不动任何文件。
    """
    global _DLL_READY
    if _DLL_READY or os.name != "nt":
        _DLL_READY = True
        return
    candidates: list[Path] = []
    try:
        import torch  # noqa: F401

        candidates.append(Path(torch.__file__).resolve().parent / "lib")
    except Exception:
        pass
    candidates.append(Path(sys.prefix) / "Lib" / "site-packages" / "torch" / "lib")
    try:
        for root in Path(r"C:\Windows\System32\DriverStore\FileRepository").glob("nv_dispi*"):
            if (root / "nvcudart_hybrid64.dll").is_file():
                candidates.append(root)
    except OSError:
        pass
    for path in candidates:
        try:
            if path.is_dir():
                os.add_dll_directory(str(path))
        except (OSError, AttributeError):
            pass
    _DLL_READY = True


def _comfy_models_dir() -> Path:
    """定位 ComfyUI 的 models 目录；拿不到 folder_paths 时按相对位置兜底。"""
    try:
        import folder_paths  # type: ignore

        base = getattr(folder_paths, "models_dir", None)
        if base:
            return Path(base)
    except Exception:
        pass
    # h3_local_llm.py -> gosick_233 -> custom_nodes -> ComfyUI
    return Path(__file__).resolve().parents[2] / "models"


def _gguf_roots() -> list[Path]:
    """按优先级返回 GGUF 搜索目录。"""
    roots: list[Path] = []
    models_dir = _comfy_models_dir()
    roots.extend([models_dir / "llm" / "GGUF", models_dir / "llm"])
    try:
        import folder_paths  # type: ignore

        for extra in folder_paths.get_folder_paths("llm") or []:
            roots.append(Path(extra))
    except Exception:
        pass
    for raw in os.environ.get("H3_LOCAL_GGUF_DIRS", "").split(";"):
        if raw.strip():
            roots.append(Path(raw.strip()))
    # 去重且只保留真实存在的目录
    seen: set[str] = set()
    result: list[Path] = []
    for root in roots:
        key = str(root).lower()
        if key in seen or not root.is_dir():
            continue
        seen.add(key)
        result.append(root)
    return result


def _is_projector(name: str) -> bool:
    """mmproj 是视觉投影器，不是可独立对话的模型，列表里要排除。"""
    return "mmproj" in name.lower()


def list_local_models() -> list[str]:
    """扫描本地 GGUF，返回相对路径 id（如 Qwen3.5-9B/Qwen3.5-9B-Q8_0.gguf）。"""
    models: list[str] = []
    seen: set[str] = set()
    seen_paths: set[str] = set()
    for root in _gguf_roots():
        try:
            files = sorted(root.rglob("*" + _GGUF_SUFFIX))
        except OSError:
            continue
        for path in files:
            if not path.is_file() or _is_projector(path.name):
                continue
            # models/llm 和 models/llm/GGUF 会覆盖到同一个文件，按绝对路径去重，
            # 先扫到的（更具体的根）优先，避免下拉里出现两条一样的模型。
            resolved = str(path.resolve()).lower()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            try:
                model_id = path.relative_to(root).as_posix()
            except ValueError:
                model_id = path.name
            if model_id.lower() in seen:
                continue
            seen.add(model_id.lower())
            models.append(model_id)
    return models


def resolve_model(model_id: str) -> tuple[Path, Path | None]:
    """把模型 id 解析成 (权重路径, mmproj 路径或 None)。"""
    raw = str(model_id or "").strip()
    if not raw:
        raise RuntimeError("尚未选择本地 GGUF 模型")
    candidate = Path(raw)
    if candidate.is_file():
        model_path = candidate
    else:
        model_path = None
        for root in _gguf_roots():
            probe = (root / raw).resolve()
            try:
                probe.relative_to(root.resolve())
            except ValueError:
                continue
            if probe.is_file():
                model_path = probe
                break
        if model_path is None:
            raise RuntimeError(
                f"找不到本地模型 {raw}；请把 .gguf 放进 models/llm/GGUF，"
                f"或设置环境变量 H3_LOCAL_GGUF_DIRS 指向存放目录"
            )
    return model_path, _find_mmproj(model_path)


def _find_mmproj(model_path: Path) -> Path | None:
    """同目录优先，其次父目录，找 mmproj*.gguf 作为视觉投影器。"""
    for folder in (model_path.parent, model_path.parent.parent):
        try:
            hits = [p for p in folder.glob("*" + _GGUF_SUFFIX) if _is_projector(p.name)]
        except OSError:
            continue
        if hits:
            return sorted(hits)[0]
    return None


# ---------------------------------------------------------------------------
# 加载与卸载
# ---------------------------------------------------------------------------


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except (TypeError, ValueError):
        return default


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw not in {"0", "false", "no", "off"}


def _build_chat_handler(mmproj: Path | None):
    """构造视觉 chat handler；没有 mmproj 就返回 None（纯文本模型）。

    两个关键参数（实测 0.3.31 都支持）：
      · enable_thinking=False —— Qwen3.5 默认开思考，会把"用户要求我…"这类
        复述混进正文，提示词节点只要成品，必须关掉。
      · image_min_tokens=1024 —— llama.cpp 加载时提示 Qwen-VL 至少要 1024 个
        图像 token 才能正确做 grounding，低于这个数识图容易漏细节。
    """
    if mmproj is None:
        return None
    try:
        from llama_cpp import llama_chat_format
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(f"llama-cpp-python 导入失败：{exc}") from exc

    want_think = _env_flag("H3_LOCAL_THINKING", False)
    vision_kwargs = {"image_min_tokens": 1024, "image_max_tokens": 4096}

    # 优先用与模型同族的专用 handler：它们对各自的图像 token 布局更准确。
    # 实测 0.3.31 已带 Qwen35ChatHandler / MTMDChatHandler，不需要 0.3.36+。
    for name in ("Qwen35ChatHandler", "Qwen3VLChatHandler", "Qwen25VLChatHandler"):
        cls = getattr(llama_chat_format, name, None)
        if cls is None:
            continue
        base = {"clip_model_path": str(mmproj), "verbose": False}
        if name == "Qwen35ChatHandler":
            base["enable_thinking"] = want_think
            base["add_vision_id"] = True
        elif name == "Qwen3VLChatHandler":
            base["force_reasoning"] = want_think
            base["add_vision_id"] = True
        for extra in ({"use_gpu": True}, {}, vision_kwargs, {}):
            try:
                return cls(**base, **extra)
            except TypeError:
                continue
        try:
            return cls(**base)
        except TypeError:
            continue
    mtmd = getattr(llama_chat_format, "MTMDChatHandler", None)
    if mtmd is not None:
        try:
            return mtmd(clip_model_path=str(mmproj), verbose=False, use_gpu=True, **vision_kwargs)
        except TypeError:
            return mtmd(clip_model_path=str(mmproj), verbose=False)
    raise RuntimeError("当前 llama-cpp-python 不支持多模态 GGUF，识图请改用云端模型。")


def _llama_version() -> str:
    try:
        from importlib.metadata import version

        return version("llama-cpp-python")
    except Exception:
        return "unknown"


def _release(key: str) -> None:
    """真卸载：GGUF 的权重和 KV 在 C 层，只从字典 pop 拿不回显存。"""
    llama = _MODEL_CACHE.pop(key, None)
    if llama is None:
        return
    try:
        llama.close()
    except Exception:
        pass
    del llama
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def release_all() -> None:
    """释放全部已加载模型（视频采样前、或空闲超时时调用）。"""
    _cancel_idle_timer()
    with _CACHE_LOCK:
        for key in list(_MODEL_CACHE):
            _release(key)


def _idle_seconds() -> float:
    """空闲多久后自动卸载。默认 10 分钟；设 0 表示用完立即卸载。"""
    try:
        minutes = float(os.environ.get("H3_LOCAL_IDLE_MINUTES", "10").strip() or 10)
    except (TypeError, ValueError):
        minutes = 10.0
    return max(0.0, minutes * 60.0)


def _cancel_idle_timer() -> None:
    global _IDLE_TIMER
    with _IDLE_LOCK:
        if _IDLE_TIMER is not None:
            _IDLE_TIMER.cancel()
            _IDLE_TIMER = None


def _schedule_unload() -> None:
    """生成结束后延迟卸载。

    模型加载 9.5GB 要十几秒，而生成只要一两秒——每次用完就卸载会让
    用户感觉"慢得离谱"。所以改成：先留着，空闲超时再放。
    视频采样前由 ReleaseBeforeSampling 节点主动调 release_all()，
    不会和视频生成抢显存。
    """
    global _IDLE_TIMER
    if _env_flag("H3_LOCAL_KEEP_LOADED", False):
        return  # 常驻，永不自动卸载
    seconds = _idle_seconds()
    with _IDLE_LOCK:
        if _IDLE_TIMER is not None:
            _IDLE_TIMER.cancel()
            _IDLE_TIMER = None
        if seconds <= 0:
            release_all()
            return
        timer = threading.Timer(seconds, release_all)
        timer.daemon = True
        timer.start()
        _IDLE_TIMER = timer


def _load(model_id: str, n_ctx: int, n_gpu_layers: int):
    """按需加载并缓存；换参数会淘汰旧 key，保证只驻留一个模型。"""
    model_path, mmproj = resolve_model(model_id)
    key = f"{model_path}|{n_ctx}|{n_gpu_layers}|{mmproj or '-'}"

    with _CACHE_LOCK:
        for old in [k for k in _MODEL_CACHE if k != key]:
            _release(old)
        cached = _MODEL_CACHE.get(key)
        if cached is not None:
            return cached

        try:
            _prepare_dll_path()
            import llama_cpp
            from llama_cpp import Llama
        except Exception as exc:
            raise RuntimeError(
                f"未安装 llama-cpp-python 或导入失败：{exc}。"
                "请在 ComfyUI 的 python 环境执行 pip install llama-cpp-python"
            ) from exc

        chat_handler = _build_chat_handler(mmproj)
        base_kwargs: dict[str, Any] = dict(
            model_path=str(model_path),
            n_ctx=int(n_ctx),
            n_gpu_layers=int(n_gpu_layers),
            n_batch=2048,
            chat_handler=chat_handler,
            verbose=False,
        )

        # 增强档：FA + q8_0 量化 KV。KV 显存约 f16 一半，能开近 2 倍上下文，
        # 对提示词质量几乎无影响。CPU 版 / 旧版没有 FA 实现，构造会直接失败，
        # 所以必须留普通档兜底。
        q8 = getattr(llama_cpp, "GGML_TYPE_Q8_0", 8)
        try:
            llama = Llama(flash_attn=True, type_k=int(q8), type_v=int(q8), **base_kwargs)
        except Exception as adv_err:
            try:
                llama = Llama(**base_kwargs)
            except Exception as basic_err:
                detail = str(basic_err)
                low = detail.lower()
                if "out of memory" in low or "cudamalloc" in low or "unable to allocate" in low:
                    hint = (
                        "显存不够：调低上下文长度（H3_LOCAL_CTX），"
                        "或把 GPU 层数改小（H3_LOCAL_GPU_LAYERS=24/12），"
                        "也可以换更小的量化档。"
                    )
                elif "unknown model architecture" in low or "unsupported model" in low:
                    hint = "当前 llama-cpp-python 不认识这个模型结构，需要升级依赖后重启 ComfyUI。"
                else:
                    hint = f"增强档失败原因：{adv_err}"
                raise RuntimeError(f"本地模型加载失败：{detail}\n💡 {hint}") from basic_err

        _MODEL_CACHE[key] = llama
        return llama


# ---------------------------------------------------------------------------
# 推理
# ---------------------------------------------------------------------------

_THINK_BLOCK = re.compile(r"<think\b[^>]*>.*?</think>", flags=re.DOTALL | re.IGNORECASE)


def _strip_reasoning(text: str) -> str:
    """去掉内联思考块，提示词节点只接受最终成品。"""
    cleaned = _THINK_BLOCK.sub("", text or "").strip()
    if "</think>" in cleaned:  # 模板截断时兜底
        cleaned = cleaned.split("</think>", 1)[1].strip()
    return cleaned


def _as_data_url(mime: str, b64: str) -> dict[str, Any]:
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


def generate_chat(
    model_id: str,
    system_prompt: str,
    user_message: str,
    images: list[tuple[str, str]] | None = None,
    *,
    temperature: float = 0.2,
    max_tokens: int = 4096,
    immediate_unload: bool = False,
) -> str:
    """进程内生成。images 为 [(mime, base64), ...]，需要模型自带 mmproj。

    immediate_unload=True 时生成完立刻释放显存（对应界面上的"优化后立即卸载"），
    否则走空闲计时，避免每次重载 9.5GB。
    """
    n_ctx = _env_int("H3_LOCAL_CTX", 32768)
    n_gpu_layers = _env_int("H3_LOCAL_GPU_LAYERS", -1)

    _cancel_idle_timer()
    llama = _load(model_id, n_ctx, n_gpu_layers)

    content: Any = user_message
    if images:
        content = [{"type": "text", "text": user_message}]
        for mime, b64 in images:
            content.append(_as_data_url(mime, b64))

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": content},
    ]

    with _GEN_LOCK:
        try:
            response = llama.create_chat_completion(
                messages=messages,
                temperature=float(temperature),
                max_tokens=int(max_tokens),
            )
        except Exception as exc:
            raise RuntimeError(f"本地模型推理失败：{exc}") from exc
        finally:
            if immediate_unload:
                release_all()
            else:
                # 不立刻卸载：先留着，空闲超时再放，避免每次重载 9.5GB
                _schedule_unload()

    choices = response.get("choices") or []
    if not choices:
        raise RuntimeError("本地模型没有返回任何内容")
    message = choices[0].get("message") or {}
    text = message.get("content") or ""
    if not text:
        text = message.get("reasoning_content") or ""
    text = _strip_reasoning(text)
    if not text:
        raise RuntimeError("本地模型返回了空内容")
    return text


def pairing_summary() -> str:
    """列出「模型 ← 视觉投影器」的配对关系，供设置页显示。

    用户看不到 mmproj 出现在下拉里会以为没识别到，这里明确列出来。
    """
    lines: list[str] = []
    for model_id in list_local_models():
        try:
            _model, projector = resolve_model(model_id)
        except Exception:
            continue
        name = Path(model_id).name
        lines.append(f"{name} ← {projector.name}" if projector else f"{name}（无 mmproj）")
    return "；".join(lines)


def describe_status() -> str:
    """运行时状态，供设置页 / 报错提示用。"""
    roots = _gguf_roots()
    models = list_local_models()
    parts = [
        f"llama-cpp-python: {_llama_version()}",
        f"GGUF 目录: {', '.join(str(r) for r in roots) or '（未找到）'}",
        f"可用模型: {len(models)} 个",
        f"上下文: {_env_int('H3_LOCAL_CTX', 32768)}",
        f"GPU 层数: {_env_int('H3_LOCAL_GPU_LAYERS', -1)}",
        f"用完保留: {'常驻' if _env_flag('H3_LOCAL_KEEP_LOADED', False) else '空闲 %d 分钟卸载' % int(_idle_seconds() // 60)}",
    ]
    return " | ".join(parts)
