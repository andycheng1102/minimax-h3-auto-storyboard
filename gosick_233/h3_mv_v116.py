"""Use each MV soundtrack slice as a Ref2VA reference and a timeline guide."""

import json
import os
import re
from dataclasses import replace

import node_helpers
import torch
from comfy_api.latest import InputImpl
from comfy.patcher_extension import WrappersMP
from comfy_extras.nodes_audio import TrimAudioDuration
from comfy_extras.nodes_minimax_h3 import MiniMaxH3AddGuide, _resize
from safetensors import safe_open
from safetensors.torch import load_file, save_file

from .vendor_h3_context_noise.nodes import MiniMaxH3ContextTaperNoise
from .vendor_h3_infinite_v14.seamless_stitch import fit_audio_length, frame_trimmed_audio
from .nodes import (
    MiniMaxH3Easy, _MediaInput, _v110_asset_path, _v110_load_audio,
    _v110_manifest_items, _v110_resolve_at_references,
)

FPS = 24
OVERLAP = 5
TAIL_FILE = "mv_visual_tail.safetensors"
REFERENCE_FILE = "mv_reference.safetensors"
MUSIC_ALIAS = re.compile(r"@音乐(?!\d)")
GUIDE_FLAG = "h3_v116_mv_audio_guide"


def audio_range(audio, start, end, origin=0, *, pad=False):
    rate = audio["sample_rate"]
    offset = round(origin * rate / FPS)
    first = round(start * rate / FPS) - offset
    stop = round(end * rate / FPS) - offset
    samples = audio["waveform"]
    if not pad and (first < 0 or first >= samples.shape[-1] or stop > samples.shape[-1] + rate / FPS):
        raise ValueError(f"原曲无法提供 {start / FPS:.3f}–{end / FPS:.3f} 秒的参考音频")
    waveform = samples[..., max(0, first):max(0, stop)]
    left = min(stop - first, max(0, -first))
    right = stop - first - left - waveform.shape[-1]
    return {**audio, "waveform": torch.nn.functional.pad(waveform, (left, right))}


def resolve_reference(manifest):
    assets = json.loads(manifest or "[]")
    for index, asset in enumerate(assets):
        if "mv_range" not in asset:
            continue
        span = asset["mv_range"]
        if asset.get("media_type") != "audio" or not isinstance(span, dict):
            raise ValueError("MV 参考音频区间无效")
        start, end = span.get("start"), span.get("end")
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= start + 736:
            raise ValueError("MV 参考音频区间无效")
        _, path = _v110_asset_path(assets.pop(index))
        source = _v110_load_audio(path)
        audio_range(source, start, end)
        return json.dumps(assets, ensure_ascii=False), (source, start, end)
    return manifest, None


def sample_audio(source, start, head, frames):
    return TrimAudioDuration.execute(source, start_index=max(0, start - head) / FPS,
                                     duration=frames / FPS)[0]


def tapered_tail(images):
    return MiniMaxH3ContextTaperNoise().inject(
        images, OVERLAP, 0.55, 0, 2, 0, "poc_chroma_blocks", "poc_36x64", 16,
    )[0]


def visual_conditioning(context, images):
    return MiniMaxH3AddGuide.execute(context.conditioning, context.latent, frame_idx=0,
                                    vae=context.video_vae, image=tapered_tail(images))[0]


def second_visual_conditioning(context, images, width, height):
    guide = {"resolved_frame_index": 0,
             "latent": context.video_vae.encode(_resize(tapered_tail(images), width, height, "center"))}
    return node_helpers.conditioning_set_values(
        context.conditioning, {"minimax_keyframes": guide_keyframes(context.conditioning) + [guide]},
    )


def save_tail(path, images):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    save_file({"images": images.detach().cpu().contiguous()}, temporary)
    os.replace(temporary, path)


def load_tail(path):
    if not path.is_file():
        raise ValueError(f"找不到上一段 MV 的画面引导帧：{path}")
    return load_file(path)["images"]


def uploaded_tail(asset):
    _, path = _v110_asset_path(asset)
    images = InputImpl.VideoFromFile(path, start_time=-OVERLAP / FPS).get_components().images
    if not len(images):
        raise ValueError("上传的续写源没有可用画面。")
    indexes = torch.linspace(max(0, len(images) - OVERLAP), len(images) - 1, OVERLAP).round().long()
    return images[indexes]


class TrimMvV116:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"video": ("VIDEO",), "h3_context": ("MINIMAX_H3_CONTEXT",)}}

    RETURN_TYPES = ("VIDEO",)
    FUNCTION = "trim"
    CATEGORY = "gosick_233/MiniMax H3 v1.16"

    def trim(self, video, h3_context):
        visible = h3_context.mv_visible_frames
        if not visible:
            return (video,)
        parts = video.get_components()
        head = h3_context.head_frames
        end = head + visible
        if end > len(parts.images):
            raise ValueError("MV 采样帧数不足，无法按剧本裁剪。")
        audio = frame_trimmed_audio(parts.audio, len(parts.images), head, len(parts.images) - end, FPS)
        if audio is not None:
            want = round(visible * audio["sample_rate"] / FPS)
            audio = {**audio, "waveform": fit_audio_length(audio["waveform"], want)}
        trimmed = replace(parts, images=parts.images[head:end], audio=audio,
                          alpha=parts.alpha[head:end] if parts.alpha is not None else None)
        return (InputImpl.VideoFromComponents(trimmed, bit_depth=video.get_bit_depth(),
                                              color_space=video.get_color_space(),
                                              chroma_subsampling=video.get_chroma_subsampling()),)


def generate_conditioning(cls, kwargs, reference):
    """Use the normal Ref2VA encoder with explicit audio 1 ahead of video soundtracks."""
    inputs = dict(kwargs)
    items = _v110_manifest_items(inputs.pop("media_manifest"))
    items.insert(0, _MediaInput(0, "audio", reference))
    inputs["prompt"] = _v110_resolve_at_references(MUSIC_ALIAS.sub("<Audio 1>", inputs["prompt"]), items)
    inputs["_standalone_audio_first"] = True
    for index, item in enumerate(items, start=1):
        inputs[f"media_{index}"] = item.value
        inputs[f"media_type_{index}"] = item.media_type
    return MiniMaxH3Easy.generate.__func__(cls, **inputs)


def guide_conditioning(context, audio):
    conditioning = MiniMaxH3AddGuide.execute(
        context.conditioning, context.latent, frame_idx=0,
        audio_vae=context.audio_vae, audio=audio,
    )[0]
    return node_helpers.conditioning_set_values(conditioning, {GUIDE_FLAG: True})


def guide_keyframes(conditioning):
    for _, meta in conditioning:
        if meta.get(GUIDE_FLAG):
            return [keyframe for keyframe in meta.get("minimax_keyframes", [])
                    if keyframe.get("audio_latent") is not None]
    return []


def _restore_audio_payload(executor, *args, **kwargs):
    # The installed AVBank wrapper can drop guide rows when references are
    # present. The native H3 layout expects guide audio first, then references.
    payload = kwargs.get("minimax_payload")
    if payload and payload.get("keyframes") and payload.get("refs"):
        expected = [item["audio_latent"] for item in (*payload["keyframes"], *payload["refs"])
                    if item.get("audio_latent") is not None]
        actual = payload.get("cond_audio_latents", ())
        if len(expected) != len(actual) or any(a is not b for a, b in zip(expected, actual)):
            kwargs["minimax_payload"] = {**payload, "cond_audio_latents": expected}
    return executor(*args, **kwargs)


def preserve_guide_audio(model, conditioning):
    if not any(meta.get(GUIDE_FLAG) for _, meta in conditioning):
        return model
    patched = model.clone()
    patched.add_wrapper_with_key(WrappersMP.APPLY_MODEL, GUIDE_FLAG, _restore_audio_payload)
    return patched


def archive_reference(folder, saved):
    manifest = saved["manifest"]
    path = folder / REFERENCE_FILE
    plan = None
    if not path.is_file():
        path = folder / "music.safetensors"
        if not path.is_file():
            return manifest, None, None
        inputs = saved["graph"][saved["easy_id"]]["inputs"]
        if inputs["mode"] != "ref2va":
            return manifest, None, None
        plan = json.loads(inputs.get("continuation_config", "{}")).get("mv")
        if plan is None:
            return manifest, None, None
    with safe_open(path, framework="pt") as stored:
        audio = {"waveform": stored.get_tensor("waveform"), "sample_rate": int(stored.metadata()["rate"])}
        guide = ({**audio, "waveform": stored.get_tensor("guide")} if "guide" in stored.keys() else None)
    if saved.get("mv_visible_frames"):
        guide = audio
    if plan is not None:
        guide = audio
        audio = audio_range(audio, plan["start"], plan["end"], plan["start"] - plan["head"])
        if not saved.get("mv_primary_replaced"):
            assets = json.loads(manifest)
            first = next((i for i, asset in enumerate(assets) if asset.get("media_type") == "audio"), None)
            if first is not None:
                del assets[first]
                manifest = json.dumps(assets, ensure_ascii=False)
    return manifest, audio, guide
