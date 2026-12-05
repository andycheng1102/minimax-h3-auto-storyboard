"""Isolated v1.16 integration of Herrgotts native Masked AV v1.4.

The vendored stitcher accepts an optional output frame count for this version.
Each run has a unique disk chain. No process-global previous-clip state is used.
"""
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

import torch
import folder_paths
import node_helpers
from comfy_api.latest import InputImpl, io
from comfy.nested_tensor import NestedTensor
from comfy_extras.nodes_minimax_h3 import _resize
from .nodes import (
    MAX_SECONDS, MiniMaxH3EasyV110, MiniMaxH3Context, MiniMaxH3EasySecondPassConditioning,
    MiniMaxH3ConditionalSaveVideo,
    _MiniMaxH3KeyframeSource, _v110_asset_path,
)
from .h3_archive_v116 import ArchiveFirstV116, EASY_NODE, SAVE_NODE, read_archive
from . import h3_mv_v116 as mv
from .vendor_h3_infinite_v14 import nodes as suite
from .vendor_h3_infinite_v14.latent_math import align_frame_count, masked_av_context_slice, snap_masked_av_context_length
from .vendor_h3_infinite_v14.release_utils import masked_av_duration_plan


RECOVERY_ROUTE = '/minimax_h3/v116/recovery/{chain_id}/{clip_index}'
EXACT_MERGE_DURATION = 'Exact Merged Duration'


def require_masked_av_support():
    """Keep upstream checks; additionally recognize a verified forwarding wrapper.

    No core monkey-patch or missing-feature shim is installed. The fallback
    checks the wrapped native code and probes that the live wrapper forwards
    the exact denoise_mask object to the native mask extractor.
    """
    status = suite._native_masked_av_capability_status()
    if status.get('available'):
        return
    missing = {k for k, v in status.items() if not v and k != 'available'}
    if missing == {'payload_extraction'}:
        import inspect
        import comfy.model_base as mb
        fn = mb.MiniMaxH3.extra_conds
        seen = set()
        while callable(fn) and id(fn) not in seen:
            seen.add(id(fn))
            names = suite._function_code_names(fn)
            if {'denoise_mask', '_denoise_mask_conds'} <= names:
                marker = object()
                class Probe(mb.MiniMaxH3):
                    def __init__(self): pass
                    def concat_cond(self, **kw): return None
                    def encode_adm(self, **kw): return None
                    def audio_scale(self): return 1.0
                    def _denoise_mask_conds(self, mask, shapes):
                        return {'v116_mask_probe': mask}
                if Probe().extra_conds(denoise_mask=marker).get('v116_mask_probe') is marker:
                    print('[H3 v1.16] Verified live wrapper forwards native AV denoise masks')
                    return
                break
            if not (getattr(fn, '_h3_avbank_merge', False) or getattr(fn, '_h3_motion_context_payload_patch', False)):
                break
            fn = getattr(fn, '__wrapped__', None) or inspect.getclosurevars(fn).nonlocals.get('_orig')
    suite._require_masked_av_support()


def settings(raw):
    c = json.loads(raw or '{}')
    if not isinstance(c, dict):
        raise ValueError('续写配置必须是对象')
    if c.get('history_source') and not c.get('enabled'):
        return {'enabled': False, 'history_source': c['history_source']}
    recovery_enabled = bool(c.get('recovery_enabled'))
    if not c.get('enabled') and not recovery_enabled and not c.get('archive_id'):
        return {'enabled': False}
    if not re.fullmatch(r'[A-Za-z0-9_-]{8,96}', str(c.get('chain_id', ''))):
        raise ValueError('请通过生成按钮启动新的续写批次')
    c['index'], c['total'] = int(c.get('index', 1)), int(c.get('total', 1))
    if not 1 <= c['index'] <= c['total'] <= 128:
        raise ValueError('续写片段编号无效')
    c['context_frames'] = int(c.get('context_frames', 39))
    if c['context_frames'] not in (1, 39, 90, 141, 192):
        raise ValueError('上下文帧数必须为 1 / 39 / 90 / 141 / 192')
    for key, default, low, high in [('video_crossfade_frames', 4, 0, 16), ('audio_crossfade_ms', 15, 0, 100), ('audio_feather_ticks', 0, 0, 65)]:
        c[key] = max(low, min(high, int(c.get(key, default))))
    c.setdefault('duration_mode', 'Net New Content')
    c.setdefault('audio_tail_carryover', 'Full Previous Tail')
    c['reference_audio_enabled'] = bool(c.get('reference_audio_enabled', True))
    c.setdefault('handover_preset', 'Balanced')
    c['merge_first_enabled'] = bool(c.get('merge_first_enabled', True))
    c['merge_second_enabled'] = bool(c.get('merge_second_enabled', True))
    c['include_uploaded_source'] = bool(c.get('include_uploaded_source', False))
    if c['handover_preset'] not in ('Balanced', 'Motion Safe'):
        raise ValueError('交接检测模式无效')
    if c['duration_mode'] not in ('Net New Content', 'Total Generation', EXACT_MERGE_DURATION):
        raise ValueError('续写时长模式无效')
    if c.get('enabled') and c['duration_mode'] == EXACT_MERGE_DURATION:
        target = c.get('merge_target_frames')
        if type(target) is not int or target < 1:
            raise ValueError('精确合并时长需要有效的目标帧数')
    if c['audio_tail_carryover'] not in ('Full Previous Tail', 'Match Video Handover'):
        raise ValueError('音频衔接模式无效')
    return c


def prefix(c, branch):
    return f"h3_v116_chains/{c['chain_id']}/{branch}/clip"


def recovery_prefix(c):
    return f"h3_v116_chains/{c['chain_id']}/recovery/first_pass"


def recovery_checkpoint_path(c):
    return Path(folder_paths.get_output_directory()) / f"{recovery_prefix(c)}_{c['index']:05d}.safetensors"


def load_recovery_checkpoint(c):
    path = recovery_checkpoint_path(c)
    if not path.is_file():
        raise ValueError(f'找不到当前片段的一采恢复检查点，不能只继续二采：{path}')
    latent, _, _, _ = suite.H3ContinuousLoadLatent().load(str(path))
    return latent, path


def uploaded_record_path(c):
    return Path(folder_paths.get_output_directory()) / f"h3_v116_chains/{c['chain_id']}/uploaded_source.json"


_cleanup_scheduled = set()
_cleanup_lock = threading.Lock()


def chain_cache_path(chain_id, output_directory=None):
    """Return a validated v1.16 chain directory below the ComfyUI output root."""
    if not re.fullmatch(r'[A-Za-z0-9_-]{8,96}', str(chain_id or '')):
        raise ValueError('续写批次编号无效，拒绝清理缓存')
    output_root = Path(output_directory or folder_paths.get_output_directory()).resolve()
    chains_root = (output_root / 'h3_v116_chains').resolve()
    target = (chains_root / chain_id).resolve()
    if target.parent != chains_root:
        raise ValueError('续写缓存路径越界，拒绝清理')
    return target


def clear_chain_cache(chain_id, output_directory=None):
    """Delete only one completed v1.16 batch; rendered MP4 files are untouched."""
    target = chain_cache_path(chain_id, output_directory)
    if target.exists():
        shutil.rmtree(target)
        print(f'[H3 v1.16] 已自动清理续写缓存: {target}')
        return True
    return False


def schedule_chain_cleanup(chain_id):
    """Wait until the current prompt has left the queue, then remove its cache."""
    chain_id = str(chain_id)
    chain_cache_path(chain_id)  # Validate before starting a background worker.
    with _cleanup_lock:
        if chain_id in _cleanup_scheduled:
            return
        _cleanup_scheduled.add(chain_id)

    def worker():
        try:
            from server import PromptServer
            while PromptServer.instance.prompt_queue.get_tasks_remaining() > 0:
                time.sleep(0.5)
            clear_chain_cache(chain_id)
        except Exception as error:
            print(f'[H3 v1.16] 自动清理续写缓存失败 ({chain_id}): {error}')
        finally:
            with _cleanup_lock:
                _cleanup_scheduled.discard(chain_id)

    threading.Thread(target=worker, name=f'h3-v116-clean-{chain_id[:8]}', daemon=True).start()


def record_uploaded_source(asset, c):
    if c.get('include_uploaded_source') and c['index'] != 1:
        raise ValueError('“合并时包含上传源视频”只支持把上传视频放在续写批次的最前面')
    path = uploaded_record_path(c)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'asset': asset}, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, path)


def prepend_uploaded_source(generated_path, c):
    """Transcode the complete uploaded source before the de-duplicated chain."""
    if not c.get('include_uploaded_source'):
        return generated_path, ''
    record_path = uploaded_record_path(c)
    if not record_path.is_file():
        return generated_path, ''
    record = json.loads(record_path.read_text(encoding='utf-8'))
    _, source_path = _v110_asset_path(record['asset'])
    import av
    with av.open(generated_path) as container:
        video_stream = container.streams.video[0]
        audio_stream = container.streams.audio[0]
        width, height = int(video_stream.width), int(video_stream.height)
        fps = int(round(float(video_stream.average_rate or 24)))
        sample_rate = int(audio_stream.codec_context.sample_rate or 44100)
        layout = audio_stream.layout.name if audio_stream.layout else 'stereo'
    with av.open(source_path) as container:
        source_has_audio = bool(container.streams.audio)
        source_duration = float(container.duration or 0) / av.time_base
        if source_duration <= 0:
            stream = container.streams.video[0]
            source_duration = float(stream.duration * stream.time_base) if stream.duration else 0
    if source_duration <= 0:
        raise ValueError('无法读取上传源视频的完整时长，不能并入合并输出')
    try:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        ffmpeg = 'ffmpeg'
    generated_path = str(generated_path)
    temporary = str(Path(generated_path).with_suffix('.including-source.tmp.mp4'))
    video_filter = (
        f'[0:v:0]fps={fps},scale={width}:{height}:force_original_aspect_ratio=increase,'
        f'crop={width}:{height},setsar=1,setpts=PTS-STARTPTS[v0];'
        f'[1:v:0]fps={fps},scale={width}:{height}:force_original_aspect_ratio=increase,'
        f'crop={width}:{height},setsar=1,setpts=PTS-STARTPTS[v1];'
        '[v0][v1]concat=n=2:v=1:a=0[v]'
    )
    audio_format = f'aresample={sample_rate},aformat=sample_fmts=fltp:sample_rates={sample_rate}:channel_layouts={layout}'
    if source_has_audio:
        audio_filter = (
            f'[0:a:0]{audio_format},apad,atrim=duration={source_duration:.6f},asetpts=PTS-STARTPTS[a0];'
            f'[1:a:0]{audio_format},asetpts=PTS-STARTPTS[a1];[a0][a1]concat=n=2:v=0:a=1[a]'
        )
    else:
        audio_filter = (
            f'anullsrc=r={sample_rate}:cl={layout},atrim=duration={source_duration:.6f},asetpts=PTS-STARTPTS[a0];'
            f'[1:a:0]{audio_format},asetpts=PTS-STARTPTS[a1];[a0][a1]concat=n=2:v=0:a=1[a]'
        )
    command = [
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(source_path), '-i', generated_path,
        '-filter_complex', video_filter + ';' + audio_filter, '-map', '[v]', '-map', '[a]',
        '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-movflags', '+faststart', '-metadata', 'h3_v116_uploaded_source=included', temporary,
    ]
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    result = subprocess.run(command, capture_output=True, text=True, creationflags=flags)
    if result.returncode:
        Path(temporary).unlink(missing_ok=True)
        raise RuntimeError('上传源视频合并失败：' + (result.stderr.strip()[-1200:] or f'ffmpeg exit {result.returncode}'))
    os.replace(temporary, generated_path)
    return generated_path, f'；已在开头加入完整上传源视频（{source_duration:.3f} 秒）'


def previous(c, branch):
    p = Path(folder_paths.get_output_directory()) / f"{prefix(c, branch)}_{c['index'] - 1:05d}.safetensors"
    if not p.is_file():
        raise ValueError(f'上一片段尚未完成，不能续写：{p}')
    latent, _, _, handover = suite.H3ContinuousLoadLatent().load(str(p))
    return latent, handover


def exact_continuation_length(c):
    """Budget the next sample against the same head and tail cuts used by stitching."""
    kept_frames = 0
    safe_source_frames = 0
    for index in range(1, c['index']):
        path = suite._saved_chain_file(prefix(c, 'first'), index)
        metadata, handover = suite._read_safetensors_metadata(path)
        frame_count = int(metadata['frame_count'])
        tail = suite._saved_tail_trim(frame_count, handover, is_final=False)
        safe_source_frames = frame_count - tail
        kept_frames += safe_source_frames - int(metadata['head_context_frames'])

    head = c['context_frames']
    if head > 1 and c['index'] > 1 and not c.get('source_video'):
        head = snap_masked_av_context_length(head, safe_source_frames, int(MAX_SECONDS * 24))
        c['context_frames'] = head
    total = align_frame_count(head + max(1, c['merge_target_frames'] - kept_frames))
    max_frames = int(MAX_SECONDS * 24) if head > 1 else align_frame_count(int(MAX_SECONDS * 24))
    if total > max_frames:
        raise ValueError('精确合并需要的采样时长超过上限，请缩短该片段或减少续写上下文')
    return total


def anchor_path(c, branch, index=None):
    index = c['index'] - 1 if index is None else int(index)
    return Path(folder_paths.get_output_directory()) / f"{prefix(c, branch)}_{index:05d}.anchor.png"


def mv_tail_path(c, branch, index=None):
    return anchor_path(c, branch, index).with_suffix('.mv.safetensors')


def load_anchor(c, branch):
    from PIL import Image
    import numpy as np
    path = anchor_path(c, branch)
    if not path.is_file():
        raise ValueError(f'上一片段缺少{branch}交接锚帧，不能继续单帧／二采锚定：{path}')
    with Image.open(path) as image:
        array = np.asarray(image.convert('RGB')).copy()
    return torch.from_numpy(array).float().unsqueeze(0) / 255.0


def save_anchor(images, handover, c, branch):
    from PIL import Image
    import numpy as np
    if not isinstance(images, torch.Tensor) or images.ndim != 4 or not images.shape[0]:
        raise ValueError(f'{branch}视频无法保存交接锚帧')
    frame = max(0, min(images.shape[0] - 1, int(handover['handover_end_frame'])))
    array = (images[frame].detach().float().clamp(0, 1).mul(255).round().byte().cpu().numpy())
    path = anchor_path(c, branch, c['index'])
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp.png')
    Image.fromarray(np.asarray(array), 'RGB').save(temporary)
    os.replace(temporary, path)
    return path


def exact_final_handover(handover, frame_count, policy='single_frame_exact_final'):
    """Force a literal final-frame boundary when the visible source keeps its full tail."""
    frame_count = int(frame_count)
    if frame_count < 1:
        raise ValueError('单帧续写无法从空视频取得最后一帧')
    result = dict(handover or {})
    final = frame_count - 1
    result.update({
        'available': True,
        'frame_count': frame_count,
        'handover_end_frame': final,
        'ideal_handover_end_frame': final,
        'phase_aligned_handover_end_frame': final,
        'phase_aware_handover_end_frame': final,
        'legacy_handover_end_frame': final,
        'landing_tail_frames': 0,
        'ignored_tail_frames': 0,
        'phase_aware_landing_tail_frames': 0,
        'legacy_landing_tail_frames': 0,
        'masked_av_source_policy': policy,
        'freeze_detected': False,
        'no_lock_fallback_applied': False,
    })
    return result


@dataclass(frozen=True)
class ContinuationContext(MiniMaxH3Context):
    continuation: dict = None
    head_frames: int = 0
    second_anchor_image: object = None
    second_anchor_index: int = -1
    history_manifest: str = "[]"
    history_seconds: float = 0
    mv_reference_audio: object = None
    mv_visible_frames: int = 0
    mv_second_tail: object = None


def mask_target(target, source, handover, c):
    require_masked_av_support()
    video, _ = suite._streams_from_latent(source)
    tv, ta = suite._streams_from_latent(target)
    sl = masked_av_context_slice(video.shape[2], c['context_frames'], suite.pixel_frames(tv.shape[2]), ideal_last_frame=int(handover['handover_end_frame']))
    if sl['source_end_frame'] - 1 != int(handover['handover_end_frame']):
        raise ValueError('上下文与上一片段 AV 交接边界不一致')
    if c.get('reference_audio_enabled', True):
        result = suite._masked_av_latent(target, source, sl, audio_tail_mode=c['audio_tail_carryover'], audio_feather_ticks=c['audio_feather_ticks'])[0]
    else:
        # Preserve only the video head; all audio remains free to generate.
        out_video = tv.clone()
        steps = sl['context_steps']
        out_video[:, :, :steps] = video[:1, :, sl['start_t']:sl['end_t']].to(out_video)
        video_mask = torch.ones((1, 1, *tv.shape[2:]), device=tv.device, dtype=torch.float32)
        video_mask[:, :, :steps] = 0
        audio_mask = torch.ones((1, 1, *ta.shape[2:]), device=ta.device, dtype=torch.float32)
        result = dict(target)
        result['samples'] = NestedTensor([out_video, ta.clone()])
        result['noise_mask'] = NestedTensor([video_mask, audio_mask])
    print(f"[H3 v1.16] Native Masked AV: chain={c['chain_id']} clip={c['index']} source={sl['source_start_frame']}..{sl['source_end_frame']-1} head={sl['actual_context_frames']}")
    return result, int(sl['actual_context_frames'])


def _decode_uploaded_anchor(path, timestamp):
    import av
    import numpy as np
    with av.open(path) as container:
        stream = container.streams.video[0]
        seek_time = max(0.0, float(timestamp) - 0.75)
        container.seek(int(seek_time / float(stream.time_base)), stream=stream, backward=True)
        best, best_delta = None, float('inf')
        for frame in container.decode(stream):
            time = float(frame.time or 0)
            delta = abs(time - timestamp)
            if delta < best_delta:
                best, best_delta = frame.to_image().convert('RGB'), delta
            if time > timestamp and delta > best_delta:
                break
    if best is None:
        raise ValueError('无法从上传视频读取交接锚帧')
    return torch.from_numpy(np.asarray(best).copy()).float().unsqueeze(0) / 255.0


def uploaded_source(asset, context, target, c):
    _, path = _v110_asset_path(asset)
    record_uploaded_source(asset, c)
    # Decode only a bounded tail, resampled at 24 fps. Keep source timestamps
    # when selecting the corresponding audio instead of using its beginning.
    import av
    import numpy as np
    from collections import deque
    from PIL import ImageOps
    tv, ta = suite._streams_from_latent(target)
    target_size = (tv.shape[-1] * 16, tv.shape[-2] * 16)
    with av.open(path) as container:
        stream = container.streams.video[0]
        duration = float(stream.duration * stream.time_base) if stream.duration else float(container.duration or 0) / av.time_base
        start = max(0, duration - (c['context_frames'] / 24 + 3))
        if start:
            container.seek(int(start / float(stream.time_base)), stream=stream, backward=True)
        capacity = c['context_frames'] + 96
        frames, times = deque(maxlen=capacity), deque(maxlen=capacity)
        next_time = start
        for f in container.decode(stream):
            t = float(f.time or 0)
            if t + 1e-7 >= next_time:
                # Bound memory even for uploaded 4K/high-FPS/long videos.
                frames.append(np.asarray(ImageOps.fit(f.to_image(), target_size)))
                times.append(t)
                next_time += max(1, int((t - next_time) * 24) + 1) / 24
    if len(frames) < 2:
        raise ValueError('上传视频太短，无法提取续写上下文')
    count = 5 + 17 * int(((times[-1] - times[0]) * 24 - 5) // 17)
    if count < 56:
        raise ValueError('上传视频至少需要约 2.5 秒有效画面')
    frames, times = list(frames), list(times)
    indices = np.searchsorted(times, times[-1] - (count - 1 - np.arange(count)) / 24).clip(0, len(frames)-1)
    selected_times = [times[i] for i in indices]
    images = torch.from_numpy(np.stack([frames[i] for i in indices])).float() / 255
    images = suite._resize(images, tv.shape[-1] * 16, tv.shape[-2] * 16, 'center')
    handover = suite.H3ContinuousAnalyzeHandoverV14().analyze(images, preset=c['handover_preset'])[0]
    if c['context_frames'] == 1:
        # Do not apply the v1.4 safety detector to single-frame continuation.
        # The user-visible source ends on its literal last decoded frame, so the
        # first generated frame must be anchored to that exact same frame.
        handover = exact_final_handover(handover, images.shape[0])
        anchor = _decode_uploaded_anchor(path, duration)
        print('[H3 v1.16] SINGLE-FRAME uploaded source uses literal final frame')
        return None, handover, anchor
    if c.get('include_uploaded_source'):
        # The complete uploaded video remains visible in the final output. If
        # the v1.4 safety detector ends 17+ frames early, those visible tail
        # frames would be replayed after the join (video and audio). End the
        # protected AV context at the literal source tail instead.
        handover = exact_final_handover(handover, images.shape[0], 'uploaded_full_source_exact_final')
        anchor = _decode_uploaded_anchor(path, duration)
        print('[H3 v1.16] MULTI-FRAME uploaded source included in output: AV context ends at literal final frame')
    else:
        anchor = _decode_uploaded_anchor(path, selected_times[int(handover['handover_end_frame'])])
    video = context.video_vae.encode(images)
    audio_start = times[-1] - (count - 1) / 24
    with av.open(path) as container:
        has_audio = bool(container.streams.audio)
    if has_audio and c.get('reference_audio_enabled', True):
        from comfy_extras.nodes_minimax_h3 import _encode_ref_audio
        from .nodes import _v110_load_audio
        source_audio = _v110_load_audio(path)
        rate = source_audio['sample_rate']
        wave = source_audio['waveform'][..., max(0, round(audio_start * rate)):round((audio_start + count / 24) * rate)]
        audio, _ = _encode_ref_audio(context.audio_vae, {'waveform': wave, 'sample_rate': rate})
    else:
        audio = torch.zeros((1, 32, 2, round(count / 24 * 40)), dtype=ta.dtype)
    latent = {'samples': NestedTensor([video, audio])}
    return latent, handover, anchor


def first_pass_source(source, handover, context, target, c):
    """Re-encode the previous final video's safe tail at first-pass resolution.

    Decode the actual high-resolution latent before resizing; do not interpolate
    latent channels as though they were pixels. Audio keeps its original latent.
    Only the selected video window is re-encoded, at the same temporal indices.
    """
    sv, sa = suite._streams_from_latent(source)
    tv, _ = suite._streams_from_latent(target)
    if sv.shape[-2:] == tv.shape[-2:]:
        return source
    sl = masked_av_context_slice(sv.shape[2], c['context_frames'], suite.pixel_frames(tv.shape[2]), ideal_last_frame=handover['handover_end_frame'])
    images = context.video_vae.decode(sv)
    if images.ndim == 5:
        images = images.reshape(-1, *images.shape[-3:])
    window = images[sl['source_start_frame']:sl['source_end_frame']]
    resized = suite._resize(window, tv.shape[-1] * 16, tv.shape[-2] * 16, 'center')
    del images, window
    encoded = context.video_vae.encode(resized)
    if encoded.shape[2] != sl['context_steps']:
        raise ValueError('二采结尾重编码后的上下文时间长度不一致')
    proxy = torch.zeros((sv.shape[0], sv.shape[1], sv.shape[2], tv.shape[-2], tv.shape[-1]), dtype=encoded.dtype, device=encoded.device)
    proxy[:, :, sl['start_t']:sl['end_t']] = encoded
    print(f"[H3 v1.16] FIRST-PASS continuation from previous FIRST-PASS video: {sv.shape[-1]*16}x{sv.shape[-2]*16} -> {tv.shape[-1]*16}x{tv.shape[-2]*16}; safe frames {sl['source_start_frame']}..{sl['source_end_frame']-1}")
    return {'samples': NestedTensor([proxy, sa])}


def add_first_anchor(context, target, anchor):
    tv, _ = suite._streams_from_latent(target)
    resized = suite._resize(anchor, tv.shape[-1] * 16, tv.shape[-2] * 16, 'center')
    latent = context.video_vae.encode(resized)
    keyframe = {'resolved_frame_index': 0, 'latent': latent}
    conditioning = node_helpers.conditioning_set_values(context.conditioning, {
        'minimax_keyframes': [keyframe],
        'minimax_frame_count': suite.pixel_frames(tv.shape[2]),
    })
    sources = tuple(context.keyframe_sources) + (_MiniMaxH3KeyframeSource(0, anchor),)
    print('[H3 v1.16] SINGLE-FRAME first-pass anchor from previous FIRST-PASS frame -> current frame 0')
    return replace(context, conditioning=conditioning, keyframe_sources=sources, head_frames=1)


# The final legal frame count can extend the 30-second request by less than 17 frames.
MAX_ALIGNED_SECONDS = MAX_SECONDS + 17


class MiniMaxH3EasyV116(MiniMaxH3EasyV110):
    @classmethod
    def INPUT_TYPES(cls):
        schema = super().INPUT_TYPES()
        seconds_type, seconds_options = schema['required']['seconds']
        schema['required']['seconds'] = (seconds_type, {
            **seconds_options, 'min': 0.0, 'max': MAX_ALIGNED_SECONDS, 'step': 0.001,
        })
        schema['required']['continuation_config'] = ('STRING', {'default': '{}', 'multiline': True})
        schema['required']['second_pass_enabled'] = ('BOOLEAN', {'default': True})
        return schema

    @staticmethod
    def _duration_frame_count(seconds, fps):
        fps = float(fps)
        requested = math.ceil(min(float(seconds), MAX_SECONDS) * fps - 1e-7)
        return align_frame_count(requested)

    @classmethod
    def generate(cls, continuation_config='{}', second_pass_enabled=False, **kwargs):
        c = settings(continuation_config)
        c['second_pass'] = bool(second_pass_enabled)
        if c.get('history_source'):
            folder, saved = read_archive(c['history_source'])
            from safetensors import safe_open
            # Rebuild conditions with the sampled length, including archives made by v1.15 rounding.
            with safe_open(folder / 'first_00001.safetensors', framework='pt') as latent:
                frame_count = suite.pixel_frames(latent.get_slice('video').get_shape()[2])
            kwargs.update(media_manifest=saved['manifest'], seconds=frame_count / float(kwargs['fps']))
            mv_visible = saved.get('mv_visible_frames', 0)
            mv_tail = None
            anchor_path = folder / 'anchor.png'
            anchor = None
            if anchor_path.is_file():
                from .nodes import _v110_load_image
                relative = anchor_path.relative_to(Path(folder_paths.get_input_directory()).resolve())
                anchor = _v110_load_image(relative.as_posix())[:1]
            if c.get('enabled'):
                if c['index'] > 1:
                    if mv_visible:
                        mv_tail = mv.load_tail(mv_tail_path(c, 'second'))
                    else:
                        anchor = load_anchor(c, 'second')
                elif c.get('source_video') and not mv_visible:
                    record_uploaded_source(c['source_video'], c)
            if mv_visible and saved['head_frames'] and mv_tail is None:
                mv_tail = mv.load_tail(folder / mv.TAIL_FILE)
            kwargs['media_manifest'], reference, guide = mv.archive_reference(folder, saved)
            if reference is None:
                model, base, length = super().generate(**kwargs)
            else:
                model, base, length = mv.generate_conditioning(cls, kwargs, reference)
            context = ContinuationContext(**base.__dict__, continuation=c,
                                          head_frames=saved['head_frames'],
                                          second_anchor_image=anchor,
                                          second_anchor_index=saved['anchor_index'],
                                          mv_visible_frames=mv_visible, mv_second_tail=mv_tail)
            if guide is not None:
                context = replace(context, conditioning=mv.guide_conditioning(context, guide))
                model = mv.preserve_guide_audio(model, context.conditioning)
            return model, context, length
        from .h3_media_v116 import materialize_manifest
        manifest = materialize_manifest(kwargs.get('media_manifest', '[]'))
        kwargs['media_manifest'], mv_source = mv.resolve_reference(manifest)
        if mv_source is not None:
            return cls.generate_mv(kwargs, c, mv_source)
        continuing = c.get('enabled') and (c['index'] > 1 or c.get('source_video'))
        if c.get('enabled'):
            if kwargs['mode'] not in ('t2va', 'ref2va'):
                raise ValueError('续写仅支持文生视频和多参考模式')
            if float(kwargs['fps']) != 24:
                raise ValueError('原生 AV 续写需要 24 FPS')
            if c['context_frames'] != 1:
                require_masked_av_support()
        if continuing and c['duration_mode'] == EXACT_MERGE_DURATION:
            kwargs['seconds'] = exact_continuation_length(c) / 24
        elif continuing and c['context_frames'] != 1:
            requested_frames = cls._duration_frame_count(kwargs['seconds'], kwargs['fps'])
            plan = masked_av_duration_plan(requested_frames / 24, c['context_frames'], c['duration_mode'])
            if plan['total_seconds'] > 30:
                raise ValueError('含续写上下文的总采样时长超过 30 秒，请降低片段时长')
            kwargs['seconds'] = plan['total_frame_count'] / 24
        model, base, length = super().generate(**kwargs)
        context = ContinuationContext(**base.__dict__, continuation=c,
                                      history_manifest=kwargs['media_manifest'], history_seconds=kwargs['seconds'])
        if continuing:
            source_anchor = None
            if c.get('source_video'):
                src, handover, source_anchor = uploaded_source(c['source_video'], context, base.latent, c)
            else:
                if c['context_frames'] == 1:
                    source_anchor = load_anchor(c, 'first')
                    src = handover = None
                else:
                    src, handover = previous(c, 'first')
                    src = first_pass_source(src, handover, context, base.latent, c)
            if c['context_frames'] == 1:
                context = add_first_anchor(context, base.latent, source_anchor)
            else:
                latent, head = mask_target(base.latent, src, handover, c)
                context = replace(context, latent=latent, head_frames=head)
            if second_pass_enabled:
                second_anchor = source_anchor if c.get('source_video') else load_anchor(c, 'second')
                context = replace(context, second_anchor_image=second_anchor, second_anchor_index=context.head_frames - 1)
            elif c.get('archive_id'):
                anchor = source_anchor
                if anchor is None and not c.get('source_video'):
                    anchor = load_anchor(c, 'first')
                context = replace(context, second_anchor_image=anchor, second_anchor_index=context.head_frames - 1)
        return model, context, length

    @classmethod
    def generate_mv(cls, kwargs, c, mv_source):
        if kwargs['mode'] != 'ref2va' or float(kwargs['fps']) != mv.FPS:
            raise ValueError('MV 生成需要使用 24 FPS 的参考生视频模式（Ref2VA）。')
        source, start, end = mv_source
        continuing = c.get('enabled') and (c['index'] > 1 or c.get('source_video'))
        head = mv.OVERLAP if continuing else 0
        visible = end - start
        if visible + head > align_frame_count(MAX_SECONDS * mv.FPS):
            raise ValueError('MV 片段与续接帧的总长度超过可采样范围，请缩短片段。')
        frames = align_frame_count(visible + head)
        music = mv.sample_audio(source, start, head, frames)
        kwargs['seconds'] = (visible + head) / mv.FPS
        model, base, length = mv.generate_conditioning(cls, kwargs, music)
        c.update(duration_mode='Net New Content', video_crossfade_frames=0, audio_crossfade_ms=0,
                 include_uploaded_source=False)
        context = ContinuationContext(**base.__dict__, continuation=c, head_frames=head,
                                      history_manifest=kwargs['media_manifest'], history_seconds=kwargs['seconds'],
                                      mv_reference_audio=music if c.get('archive_id') else None,
                                      mv_visible_frames=visible)
        context = replace(context, conditioning=mv.guide_conditioning(context, music))
        if continuing:
            uploaded = c.get('source_video')
            first_tail = mv.uploaded_tail(uploaded) if uploaded else mv.load_tail(mv_tail_path(c, 'first'))
            second_tail = first_tail
            if c['second_pass'] and not uploaded:
                second_tail = mv.load_tail(mv_tail_path(c, 'second'))
            context = replace(context, conditioning=mv.visual_conditioning(context, first_tail),
                              mv_second_tail=second_tail)
        return mv.preserve_guide_audio(model, context.conditioning), context, length


class PrepareSecondV116:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'h3_context': ('MINIMAX_H3_CONTEXT',)},
                'optional': {'latent': ('LATENT', {'lazy': True})}}
    RETURN_TYPES = ('LATENT',)
    FUNCTION = 'prepare'
    CATEGORY = 'gosick_233/MiniMax H3 v1.16'

    @staticmethod
    def check_lazy_status(h3_context, latent=None):
        c = h3_context.continuation
        if c.get('resume_second') or c.get('history_source'):
            return []
        return ['latent'] if latent is None else []

    def prepare(self, h3_context, latent=None):
        # The second pass only refines THIS clip's first-pass output. It must
        # never load a previous clip or retain the first pass's inpaint mask.
        c = h3_context.continuation
        if c.get('history_source'):
            folder, _ = read_archive(c['history_source'])
            latent, _, _, _ = suite.H3ContinuousLoadLatent().load(str(folder / 'first_00001.safetensors'))
        elif c.get('resume_second'):
            latent, path = load_recovery_checkpoint(c)
            print(f"[H3 v1.16] 从一采检查点继续二采: {path}")
        else:
            if latent is None:
                raise ValueError('首次二采缺少本段一采 latent')
            if c.get('recovery_enabled'):
                path, _ = suite.H3ContinuousSaveLatent().save(
                    latent,
                    recovery_prefix(c),
                    c['index'],
                    None,
                    int(getattr(h3_context, 'head_frames', 0)),
                )
                print(f"[H3 v1.16] 已保存可恢复的一采检查点: {path}")
        result = dict(latent)
        result.pop('noise_mask', None)
        result.pop('v111_head_frames', None)
        result.pop('v116_head_frames', None)
        return (result,)


class SecondPassConditioningV116(MiniMaxH3EasySecondPassConditioning):
    """Rebuild normal keyframes and add the previous second-pass handover anchor."""
    CATEGORY = 'gosick_233/MiniMax H3 v1.16'

    @classmethod
    def rebuild(cls, h3_context, second_pass_video_latent):
        if getattr(h3_context, 'mv_second_tail', None) is not None:
            width, height, _ = cls._target_dimensions(second_pass_video_latent)
            return (mv.second_visual_conditioning(h3_context, h3_context.mv_second_tail, width, height),)
        anchor = getattr(h3_context, 'second_anchor_image', None)
        index = int(getattr(h3_context, 'second_anchor_index', -1))
        audio_guides = mv.guide_keyframes(h3_context.conditioning)
        if anchor is None and h3_context.keyframe_sources:
            width, height, latent_shape = cls._target_dimensions(second_pass_video_latent)
            first_video, _ = suite._streams_from_latent(h3_context.latent)
            first_h, first_w = first_video.shape[-2:]
            keyframes = []
            for source in h3_context.keyframe_sources:
                frame_index = source.resolved_frame_index
                image = source.image[:1]
                if frame_index != 0:
                    # Match pass one's center crop using its canvas ratio,
                    # including rounding, before resizing to the new canvas.
                    source_h, source_w = image.shape[1:3]
                    source_aspect = source_w / source_h
                    canvas_aspect = first_w / first_h
                    x = y = 0
                    if source_aspect > canvas_aspect:
                        x = round((source_w - source_w * (canvas_aspect / source_aspect)) / 2)
                    elif source_aspect < canvas_aspect:
                        y = round((source_h - source_h * (source_aspect / canvas_aspect)) / 2)
                    image = image[:, y:source_h - y, x:source_w - x]
                # The first-frame anchor uses the entire source in pass one.
                latent = h3_context.video_vae.encode(_resize(image, width, height, 'disabled'))
                if latent.shape[-2:] != latent_shape:
                    raise ValueError('二采关键帧与二采目标分辨率不一致')
                keyframes.append({'resolved_frame_index': frame_index, 'latent': latent})
            return (node_helpers.conditioning_set_values(
                h3_context.conditioning, {'minimax_keyframes': keyframes + audio_guides},
            ),)
        # The second-pass anchor replaces the original visual keyframe. Keep
        # the audio keyframe when it shares the anchor's frame index.
        source = replace(h3_context, keyframe_sources=()) if audio_guides else h3_context
        conditioning = super().rebuild(source, second_pass_video_latent)[0]
        if anchor is None or index < 0:
            return (conditioning,)
        width, height, latent_shape = cls._target_dimensions(second_pass_video_latent)
        resized = suite._resize(anchor, width, height, 'center')
        latent = h3_context.video_vae.encode(resized)
        if latent.shape[-2:] != latent_shape:
            raise ValueError('二采锚帧与二采目标分辨率不一致')
        existing = []
        for item in conditioning:
            if len(item) > 1 and isinstance(item[1], dict):
                existing = list(item[1].get('minimax_keyframes') or [])
                break
        existing = [keyframe for keyframe in existing if int(keyframe.get('resolved_frame_index', -1)) != index
                    or (audio_guides and keyframe.get('audio_latent') is not None)]
        existing.append({'resolved_frame_index': index, 'latent': latent})
        conditioning = node_helpers.conditioning_set_values(conditioning, {'minimax_keyframes': existing})
        print(f"[H3 v1.16] SECOND-PASS anchor from previous SECOND-PASS frame -> current frame {index}")
        return (conditioning,)


class ConditionalSecondPassSaveV116(MiniMaxH3ConditionalSaveVideo):
    @classmethod
    def define_schema(cls):
        schema = super().define_schema()
        schema.node_id = 'gosick_233_ConditionalSecondPassSaveV116'
        schema.display_name = 'gosick_233 · 二采条件保存 v1.16'
        schema.inputs.append(io.Boolean.Input('second_pass_enabled', default=True))
        schema.hidden.append(io.Hidden.unique_id)
        return schema

    @classmethod
    def execute(cls, video, second_pass_enabled, 开启保存二采, filename_prefix, format, codec):
        save = bool(second_pass_enabled and 开启保存二采)
        if save:
            from .h3_history_v116 import _depends_on

            graph = cls.hidden.prompt or {}
            saver_id = str(cls.hidden.unique_id)
            if any(node.get('class_type') == EASY_NODE
                   and str(node.get('inputs', {}).get('mode', '')).strip().lower().startswith(('i2va', 'fl2va'))
                   and _depends_on(graph, saver_id, str(node_id))
                   for node_id, node in graph.items()):
                parts = video.get_components()
                if len(parts.images) > 2:
                    audio = parts.audio
                    if audio is not None:
                        offset = round(2 * audio['sample_rate'] / parts.frame_rate)
                        audio = {**audio, 'waveform': audio['waveform'][..., offset:]}
                    parts = replace(parts, images=parts.images[2:], audio=audio,
                                    alpha=parts.alpha[2:] if parts.alpha is not None else None)
                    video = InputImpl.VideoFromComponents(
                        parts, bit_depth=video.get_bit_depth(), color_space=video.get_color_space(),
                        chroma_subsampling=video.get_chroma_subsampling(),
                    )
        return super().execute(video, save, filename_prefix, format, codec)



class SaveChainV116:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'h3_context': ('MINIMAX_H3_CONTEXT',), 'branch': (['first', 'second'],), 'save_first': ('BOOLEAN', {'default': True}), 'filename_prefix': ('STRING', {'default': 'H3_v116_merged'}), 'latent': ('LATENT', {'lazy': True}), 'video': ('VIDEO', {'lazy': True})}, 'optional': {'handover_video': ('VIDEO', {'lazy': True})}, 'hidden': {'prompt': 'PROMPT', 'extra_pnginfo': 'EXTRA_PNGINFO'}}
    RETURN_TYPES = ('STRING',)
    FUNCTION = 'save'
    OUTPUT_NODE = True
    CATEGORY = 'gosick_233/MiniMax H3 v1.16'

    @staticmethod
    def active(ctx, branch, save_first):
        c = ctx.continuation
        if branch == 'first' and c.get('resume_second'):
            return False
        # First-pass state is always needed by the next clip, even when no
        # first-pass MP4 is requested. Caching and merging are separate.
        return c.get('enabled') and (branch == 'first' or (branch == 'second' and c['second_pass']))

    def check_lazy_status(self, h3_context, branch, save_first, latent=None, video=None, handover_video=None, **kw):
        if not self.active(h3_context, branch, save_first):
            return []
        missing = [name for name, value in [('latent', latent), ('video', video)] if value is None]
        c = h3_context.continuation
        if (branch == 'second' and handover_video is None and not getattr(h3_context, 'mv_visible_frames', 0)
                and not (c.get('resume_second') or c.get('history_source'))):
            missing.append('handover_video')
        return missing

    def save(self, h3_context, branch, save_first, filename_prefix, latent=None, video=None, handover_video=None, prompt=None, extra_pnginfo=None):
        if not self.active(h3_context, branch, save_first):
            return ('',)
        c = h3_context.continuation
        mv_visible = getattr(h3_context, 'mv_visible_frames', 0)
        if mv_visible:
            anchor_images = video.get_components().images
            end = h3_context.head_frames + mv_visible
            if end > len(anchor_images):
                raise ValueError('MV 采样帧数不足，无法按剧本裁剪。')
            handover = exact_final_handover(None, end)
            handover.update(frame_count=len(anchor_images), landing_tail_frames=len(anchor_images) - end,
                            mv_exact_tail=True)
        elif c.get('history_source'):
            handover = c['history_handover']
            anchor_images = video.get_components().images
        elif branch == 'second':
            if c.get('resume_second'):
                first_latent, checkpoint = load_recovery_checkpoint(c)
                first_video, _ = suite._streams_from_latent(first_latent)
                images = h3_context.video_vae.decode(first_video)
                if images.ndim == 5:
                    images = images.reshape(-1, images.shape[-3], images.shape[-2], images.shape[-1])
                if images.ndim != 4:
                    raise ValueError(f'一采恢复检查点解码形状无效：{tuple(images.shape)}')
                print(f"[H3 v1.16] 二采合并使用一采恢复检查点: {checkpoint}")
            else:
                if handover_video is None:
                    raise ValueError('二采合并需要本段一采视频来匹配续写交接边界')
                images = handover_video.get_components().images
            anchor_images = video.get_components().images
        else:
            images = video.get_components().images
            anchor_images = images
        if not (mv_visible or c.get('history_source')):
            handover = suite.H3ContinuousAnalyzeHandoverV14().analyze(images, preset=c['handover_preset'])[0]
            if c['context_frames'] == 1:
                handover = exact_final_handover(handover, images.shape[0])
        if branch == 'second' and c.get('resume_second'):
            first_path = Path(folder_paths.get_output_directory()) / f"{prefix(c, 'first')}_{c['index']:05d}.safetensors"
            first_anchor = (mv_tail_path(c, 'first', c['index']) if mv_visible
                            else anchor_path(c, 'first', c['index']))
            if not first_path.is_file() or not first_anchor.is_file():
                first_latent, _ = load_recovery_checkpoint(c)
                if mv_visible:
                    first_video, _ = suite._streams_from_latent(first_latent)
                    images = h3_context.video_vae.decode(first_video)
                    if images.ndim == 5:
                        images = images.reshape(-1, *images.shape[-3:])
                    mv.save_tail(first_anchor, images[end - mv.OVERLAP:end])
                else:
                    save_anchor(images, handover, c, 'first')
                restored, _ = suite.H3ContinuousSaveLatent().save(
                    first_latent,
                    prefix(c, 'first'),
                    c['index'],
                    handover,
                    int(getattr(h3_context, 'head_frames', 0)),
                )
                print(f"[H3 v1.16] 已补全批量续写所需的一采状态: {restored}")
        if mv_visible:
            mv.save_tail(mv_tail_path(c, branch, c['index']), anchor_images[end - mv.OVERLAP:end])
        else:
            save_anchor(anchor_images, handover, c, branch)
        head = h3_context.head_frames
        path, _ = suite.H3ContinuousSaveLatent().save(latent, prefix(c, branch), c['index'], handover, head)
        Path(path + '.json').write_text(json.dumps({'settings': c, 'prompt': prompt, 'workflow': (extra_pnginfo or {}).get('workflow')}, ensure_ascii=False, indent=2), encoding='utf-8')
        merge_enabled = c['merge_first_enabled'] if branch == 'first' else c['merge_second_enabled']
        if not merge_enabled:
            final_cleanup = c['index'] == c['total'] and (branch == 'second' or not c['second_pass'])
            if final_cleanup:
                schedule_chain_cleanup(c['chain_id'])
            message = '批次完成后将自动清理续写缓存' if final_cleanup else '续写缓存与锚帧已保留'
            return {'ui': {'text': [f"片段 {c['index']}/{c['total']} {branch}：{message}；合并保存已关闭"]}, 'result': (path,)}
        if c['index'] != c['total']:
            return {'ui': {'text': [f"片段 {c['index']}/{c['total']} 已保存续写状态"]}, 'result': (path,)}
        stitch_prefix, first, last = prefix(c, branch), 1, c['total']
        first_path = Path(folder_paths.get_output_directory()) / f'{stitch_prefix}_00001.safetensors'
        meta, _ = suite._read_safetensors_metadata(str(first_path))
        if int(meta.get('head_context_frames', 0)) > 0:
            # Upstream treats global clip #1 as a fresh start, ignoring its
            # saved head length. Uploaded-video chains start with a protected
            # prefix, so expose them as the selected subchain #2..N+1. Hard
            # links preserve every original latent without copying its data.
            stitch_prefix += '_uploaded'
            for i in range(1, c['total'] + 1):
                source_path = Path(folder_paths.get_output_directory()) / f'{prefix(c, branch)}_{i:05d}.safetensors'
                link = Path(folder_paths.get_output_directory()) / f'{stitch_prefix}_{i+1:05d}.safetensors'
                if not link.exists():
                    os.link(source_path, link)
                elif not os.path.samefile(source_path, link):
                    raise ValueError('续写合并的临时索引与源文件不一致，请开始新批次')
            first, last = 2, c['total'] + 1
        target_frames = c.get('merge_target_frames') if c['duration_mode'] == EXACT_MERGE_DURATION else None
        path, info = suite.H3ContinuousStitchSavedChainV14().stitch(
            h3_context.video_vae, h3_context.audio_vae, latent_prefix=stitch_prefix,
            first_clip=first, last_clip=last, filename_prefix=filename_prefix,
            video_crossfade_frames=c['video_crossfade_frames'],
            audio_crossfade_ms=c['audio_crossfade_ms'], max_safe_tail_bridge_frames=0,
            target_frames=target_frames,
        )
        path, source_info = prepend_uploaded_source(path, c)
        info += source_info
        relative = Path(path).relative_to(folder_paths.get_output_directory())
        record = {'filename': relative.name, 'subfolder': str(relative.parent).replace('\\', '/'), 'type': 'output'}
        # The rendered MP4 is the deliverable. The adjacent JSON duplicated
        # transient workflow data and accumulated indefinitely, so v1.16 no
        # longer creates it.
        segments = []
        for index in range(1, c['total'] + 1):
            clip = Path(folder_paths.get_output_directory()) / f"{prefix(c, branch)}_{index:05d}.safetensors"
            saved = json.loads(Path(str(clip) + '.json').read_text(encoding='utf-8'))
            settings = saved['settings']
            _, boundary = suite._read_safetensors_metadata(clip)
            segments.append({'archive_id': settings.get('history_source') or settings.get('archive_id'),
                             'handover': boundary})
            if index == 1:
                source_video = settings.get('source_video')
        merge_history = {'segments': segments, 'settings': {
            key: c[key] for key in ('context_frames', 'handover_preset', 'duration_mode', 'video_crossfade_frames',
                                   'audio_crossfade_ms', 'include_uploaded_source', 'merge_target_frames') if key in c
        }, 'source_video': source_video, 'seconds': float(InputImpl.VideoFromFile(str(path)).get_duration())}
        if c['index'] == c['total'] and (branch == 'second' or not c['second_pass']):
            schedule_chain_cleanup(c['chain_id'])
        return {'ui': {'images': [record], 'animated': [True], 'text': [info], 'merge_history': [merge_history]},
                'result': (path,)}


def _register_recovery_route():
    from aiohttp import web
    from server import PromptServer

    prompt_server = getattr(PromptServer, 'instance', None)
    if prompt_server is None:
        return

    @prompt_server.routes.get(RECOVERY_ROUTE)
    async def recovery_status(request):
        chain_id = request.match_info.get('chain_id', '')
        clip_index = request.match_info.get('clip_index', '')
        try:
            c = {'chain_id': chain_id, 'index': int(clip_index)}
            chain_cache_path(chain_id)
            if not 1 <= c['index'] <= 128:
                raise ValueError('片段编号超出范围')
            path = recovery_checkpoint_path(c)
            return web.json_response({
                'ok': True,
                'available': path.is_file(),
                'size': path.stat().st_size if path.is_file() else 0,
            })
        except Exception as error:
            return web.json_response({'ok': False, 'available': False, 'error': str(error)}, status=400)

    @prompt_server.routes.delete(RECOVERY_ROUTE)
    async def recovery_clear(request):
        chain_id = request.match_info.get('chain_id', '')
        clip_index = request.match_info.get('clip_index', '')
        try:
            if not 1 <= int(clip_index) <= 128:
                raise ValueError('片段编号超出范围')
            removed = clear_chain_cache(chain_id)
            return web.json_response({'ok': True, 'removed': removed})
        except Exception as error:
            return web.json_response({'ok': False, 'error': str(error)}, status=400)


_register_recovery_route()


NODE_CLASS_MAPPINGS = {'gosick_233_MiniMaxH3EasyV116': MiniMaxH3EasyV116, 'gosick_233_PrepareSecondV116': PrepareSecondV116, 'gosick_233_SecondPassConditioningV116': SecondPassConditioningV116, 'gosick_233_ConditionalSecondPassSaveV116': ConditionalSecondPassSaveV116, 'gosick_233_SaveChainV116': SaveChainV116}
NODE_DISPLAY_NAME_MAPPINGS = {'gosick_233_MiniMaxH3EasyV116': 'MiniMax H3 Easy v1.16', 'gosick_233_PrepareSecondV116': '本段一采送高清化（清除续写遮罩）', 'gosick_233_SecondPassConditioningV116': '二采续写锚帧条件 v1.16', 'gosick_233_ConditionalSecondPassSaveV116': '二采条件保存 v1.16', 'gosick_233_SaveChainV116': '续写视频合并保存 v1.16'}

NODE_CLASS_MAPPINGS['gosick_233_TrimMvV116'] = mv.TrimMvV116
NODE_DISPLAY_NAME_MAPPINGS['gosick_233_TrimMvV116'] = 'MV 裁剪（按剧本）v1.16'
NODE_CLASS_MAPPINGS[SAVE_NODE] = ArchiveFirstV116
NODE_DISPLAY_NAME_MAPPINGS[SAVE_NODE] = '保留一采 Latent v1.16'
