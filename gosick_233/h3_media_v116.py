"""CPU-only, non-destructive image/video editing for v1.16 input assets."""
import asyncio
import json
import logging
import math
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import av
import folder_paths
from aiohttp import web
from PIL import Image, ImageOps
from server import PromptServer

from .nodes import _v110_asset_path

EDIT_LOCK = asyncio.Semaphore(1)


def source_asset(asset):
    if not isinstance(asset, dict):
        raise ValueError('素材信息无效')
    return {'filename': str(asset.get('filename') or ''),
            'subfolder': str(asset.get('subfolder') or ''), 'storage_type': 'input'}


def media_info(asset, media_type):
    _, path = _v110_asset_path(source_asset(asset))
    if media_type == 'image':
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image)
            return {'width': image.width, 'height': image.height}
    if media_type != 'video':
        raise ValueError('仅支持图片和视频编辑')
    with av.open(path) as container:
        if not container.streams.video:
            raise ValueError('素材没有视频轨')
        stream = container.streams.video[0]
        duration = (float(stream.duration * stream.time_base) if stream.duration is not None
                    else float(container.duration or 0) / av.time_base)
        fps = float(stream.average_rate or stream.guessed_rate or 24)
        width, height = stream.width, stream.height
        # Display dimensions match FFmpeg's default auto-rotation.
        frame = next(container.decode(stream), None)
        if frame is None:
            raise ValueError('视频没有可读取帧')
        rotation = int(round(frame.rotation or 0)) % 360
        if rotation in (90, 270):
            width, height = height, width
        if duration <= 0 or not math.isfinite(duration):
            raise ValueError('无法获取视频时长')
        return {'width': width, 'height': height, 'duration': duration,
                'fps': fps, 'frames': stream.frames or None,
                'has_audio': bool(container.streams.audio)}


def finite_number(value, label):
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{label}必须是数字') from exc
    if not math.isfinite(number):
        raise ValueError(f'{label}必须是有限数字')
    return number


def edit_media(payload):
    if not isinstance(payload, dict):
        raise ValueError('请求格式无效')
    original = source_asset(payload.get('source'))
    _, path = _v110_asset_path(original)
    media_type = payload.get('media_type')
    info = media_info(original, media_type)
    options = payload.get('edit')
    if not isinstance(options, dict):
        raise ValueError('编辑参数无效')
    folder = Path(folder_paths.get_input_directory()).resolve() / 'minimax_h3_v116' / 'edited'
    if not folder.resolve().is_relative_to(Path(folder_paths.get_input_directory()).resolve()):
        raise ValueError('编辑输出必须位于 input 目录')
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / (uuid.uuid4().hex + ('.png' if media_type == 'image' else '.mp4'))
    try:
        if media_type == 'image':
            values = [finite_number(options.get(k), k) for k in ['x', 'y', 'width', 'height']]
            x, y, width, height = [round(v) for v in values]
            if x < 0 or y < 0 or width < 1 or height < 1 or x + width > info['width'] or y + height > info['height']:
                raise ValueError('裁剪区域必须在原图范围内，宽高至少 1 像素')
            scale = finite_number(options.get('scale', 1), '缩小倍率')
            if not 0 < scale <= 1:
                raise ValueError('缩小倍率必须大于 0 且不超过 1')
            with Image.open(path) as image:
                image = ImageOps.exif_transpose(image)
                image = image.crop((x, y, x + width, y + height))
                if scale != 1:
                    size = (max(1, math.floor(width * scale)), max(1, math.floor(height * scale)))
                    image = image.resize(size, Image.Resampling.LANCZOS)
                image.save(output, format='PNG')
            edit = dict(zip(['x', 'y', 'width', 'height'], [x, y, width, height]))
            edit['scale'] = scale
        else:
            start = finite_number(options.get('start', 0), '起点')
            end = finite_number(options.get('end', info['duration']), '终点')
            scale = finite_number(options.get('scale', 1), '缩小倍率')
            keep_audio = options.get('keep_audio', True)
            force_24_fps = options.get('force_24_fps', False)
            if not isinstance(keep_audio, bool):
                raise ValueError('音频开关必须是布尔值')
            if not isinstance(force_24_fps, bool):
                raise ValueError('24 FPS 开关必须是布尔值')
            if not 0 <= start < end <= info['duration'] + 1e-6:
                raise ValueError('请设置有效的起止时间，终点不能超过原视频时长')
            if not 0 < scale <= 1:
                raise ValueError('缩小倍率必须大于 0 且不超过 1')
            end = min(end, info['duration'])
            width = max(2, math.floor(info['width'] * scale / 2) * 2)
            height = max(2, math.floor(info['height'] * scale / 2) * 2)
            ffmpeg = shutil.which('ffmpeg')
            if not ffmpeg:
                raise RuntimeError('找不到 FFmpeg，请将 FFmpeg 加入 PATH 后重启 ComfyUI')
            video_filter = f'scale={width}:{height}:flags=lanczos,setsar=1'
            if force_24_fps:
                video_filter += ',fps=24:start_time=0:eof_action=pass'
            command = [ffmpeg, '-hide_banner', '-loglevel', 'error',
                       '-nostdin', '-n', '-threads', '2', '-ss', f'{start:.9f}', '-i', path,
                       '-t', f'{end-start:.9f}', '-map', '0:v:0',
                       '-vf', video_filter,
                       '-c:v', 'libx264', '-preset', 'fast', '-crf', '18', '-threads', '2',
                       '-pix_fmt', 'yuv420p', '-fps_mode', 'passthrough']
            command += (['-map', '0:a:0?', '-c:a', 'aac', '-b:a', '192k'] if keep_audio else ['-an'])
            command += ['-map_metadata', '-1',
                       '-movflags', '+faststart', str(output)]
            result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                    timeout=600, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if result.returncode:
                logging.error('H3 v1.16 media FFmpeg: %s', result.stderr.decode('utf-8', errors='replace')[-2000:])
                raise RuntimeError('视频处理失败，请检查素材编码或后台日志')
            edit = {'start': start, 'end': end, 'scale': scale, 'keep_audio': keep_audio}
            if force_24_fps:
                edit['force_24_fps'] = True
        asset = {'filename': output.name, 'subfolder': 'minimax_h3_v116/edited',
                 'storage_type': 'input', 'media_type': media_type, 'original': original, 'edit': edit}
        result_info = media_info(asset, media_type)
        return {'ok': True, 'asset': asset, 'info': result_info}
    except BaseException:
        output.unlink(missing_ok=True)
        raise


@PromptServer.instance.routes.post('/minimax_h3/v116/media/info')
async def info_route(request):
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError('请求格式无效')
        async with EDIT_LOCK:
            info = await asyncio.to_thread(media_info, payload.get('source'), payload.get('media_type'))
        return web.json_response({'ok': True, 'info': info})
    except (ValueError, OSError, av.error.FFmpegError) as exc:
        return web.json_response({'ok': False, 'error': str(exc)}, status=400)


@PromptServer.instance.routes.post('/minimax_h3/v116/media/edit')
async def edit_route(request):
    try:
        payload = await request.json()
        async with EDIT_LOCK:
            result = await asyncio.to_thread(edit_media, payload)
        return web.json_response(result)
    except (ValueError, OSError, av.error.FFmpegError) as exc:
        return web.json_response({'ok': False, 'error': str(exc)}, status=400)
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        return web.json_response({'ok': False, 'error': str(exc)}, status=500)


def materialize_manifest(raw_manifest):
    """Resolve only the submitted segment before the model's reference loader."""
    assets = json.loads(raw_manifest or '[]')
    if not isinstance(assets, list) or len(assets) > 15:
        raise ValueError('素材清单须为最多 15 项的数组')
    resolved = []
    for asset in assets:
        if not isinstance(asset, dict):
            raise ValueError('素材清单项目无效')
        if asset.get('edit_pending') is True:
            if asset.get('media_type') != 'video' or not isinstance(asset.get('edit'), dict):
                raise ValueError('待处理的参考视频选区无效')
            output = edit_media({'source': asset.get('original') or asset, 'media_type': 'video',
                                 'edit': asset['edit']})
            asset = {**output['asset'], 'id': asset.get('id')}
        resolved.append(asset)
    return json.dumps(resolved, ensure_ascii=False)



