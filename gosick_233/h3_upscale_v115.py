"""v1.15-only latent resize; learned weights are never retained after a call."""
import gc
import math
from pathlib import Path

import torch
import torch.nn.functional as F
from comfy_api.latest import io

from .py import minimax_h3_latent_upscaler_3d as shared


NO_MODEL = '无模型（三线性插值）'
NODE_ID = 'gosick_233_MinimaxH3LatentUpscaler3DV115'


def target_size(shape, mode, align):
    """Keep the established pixel alignment and VAE-grid rounding."""
    h, w = shape[-2:]
    grid = shared.VAE_DOWNSAMPLE
    selected = mode['mode']
    if selected == shared.UpscaleMode.SCALE_BY:
        scale = float(mode['scale'])
        width, height = w * grid * scale, h * grid * scale
    elif selected == shared.UpscaleMode.TARGET_DIMENSIONS:
        width, height = float(mode['width']), float(mode['height'])
        scale = (width / (w * grid) + height / (h * grid)) / 2
    elif selected == shared.UpscaleMode.MEGAPIXELS:
        height = math.sqrt(float(mode['megapixels']) * 1024 * 1024 / (w / h))
        width = height * w / h
        scale = (width / (w * grid) + height / (h * grid)) / 2
    else:
        raise ValueError(f'Unsupported upscale mode: {selected}')
    alignment = max(1, int(align))
    w_out = max(1, round(round(width / alignment) * alignment / grid))
    h_out = max(1, round(round(height / alignment) * alignment / grid))
    if scale < 1 and (w_out < w or h_out < h):
        raise ValueError('This node supports upscaling only (effective scale >= 1).')
    return h_out, w_out, scale


def load_uncached_model(name, device, precision):
    """Use the existing architecture/weights without its v1.12 MODEL_CACHE."""
    path = Path(shared.get_models_dir()) / name
    if not path.is_file():
        raise FileNotFoundError(f'Model file not found: {path}')
    raw = shared._load_raw_sd(str(path))
    weights = shared._extract_upscaler_sd(raw)
    cfg = shared._detect_arch(weights)
    model = shared.LatentResizer3D(**cfg)
    model.load_state_dict(weights, strict=True)
    del weights, raw
    dtype = {'fp32': torch.float32, 'fp16': torch.float16, 'bf16': torch.bfloat16}[precision]
    return model.to(device=device, dtype=dtype).eval().requires_grad_(False)


class MinimaxH3LatentUpscaler3DV115(shared.MinimaxH3LatentUpscaler3D):
    @classmethod
    def define_schema(cls):
        schema = super().define_schema()
        schema.node_id = NODE_ID
        schema.display_name = 'gosick_233 · MiniMax H3 潜空间放大 v1.15'
        choices = shared.scan_models()
        schema.inputs[1] = io.Combo.Input(
            'model_name', options=[NO_MODEL, *choices],
            default=choices[0] if choices and not choices[0].startswith('(') else NO_MODEL,
            tooltip='无模型：直接三线性插值，保持帧数。选择模型：使用学习式放大，完成后释放模型内存和显存。',
        )
        return schema

    @classmethod
    def execute(cls, latent, model_name, mode, align, enable_chunking, device, precision,
                temporal_chunk_frames='24'):
        src = latent['samples']
        if not isinstance(src, torch.Tensor) or src.dim() not in (4, 5):
            raise ValueError('Input must be a 4D image latent or 5D video latent.')
        h, w, scale = target_size(src.shape, mode, align)
        if (h, w) == tuple(src.shape[-2:]):
            return io.NodeOutput(latent)
        dev = shared._resolve_device(device)
        dtype = {'fp32': torch.float32, 'fp16': torch.float16, 'bf16': torch.bfloat16}[precision]
        model = None
        try:
            with torch.inference_mode():
                video = src.unsqueeze(2) if src.dim() == 4 else src
                b, c, frames = video.shape[:3]
                if model_name == NO_MODEL:
                    # T is unchanged, so temporal slices are exactly equivalent to
                    # full-volume trilinear interpolation, without seams/overlaps.
                    chunk = int(temporal_chunk_frames) if enable_chunking else frames
                    if chunk <= 0:
                        raise ValueError('temporal_chunk_frames must be positive')
                    out = torch.empty((b, c, frames, h, w), dtype=src.dtype, device='cpu')
                    for start in range(0, frames, chunk):
                        end = min(frames, start + chunk)
                        part = video[:, :, start:end].to(device=dev, dtype=dtype)
                        resized = F.interpolate(part, size=(end - start, h, w),
                                                mode='trilinear', align_corners=False)
                        out[:, :, start:end].copy_(resized.to(device='cpu', dtype=src.dtype))
                        del part, resized
                    print(f'[H3 v1.15 upscale] trilinear, no model: T={frames}, {src.shape[-1]}x{src.shape[-2]} -> {w}x{h}')
                else:
                    if model_name.startswith('('):
                        raise ValueError('Place weights in latent_upscale_models or select 无模型（三线性插值）.')
                    model = load_uncached_model(model_name, dev, precision)
                    mean, std = shared._make_norm_tensors(dev, dtype)
                    samples = video.to(device=dev, dtype=dtype)
                    normalized = (samples - mean) / std
                    result = model(normalized, scale=scale, target_size=(frames, h, w),
                                   enable_chunking=enable_chunking,
                                   temporal_chunk_frames=int(temporal_chunk_frames))
                    out = (result * std + mean).to(device='cpu', dtype=src.dtype)
                    del normalized, samples, result, mean, std
                if src.dim() == 4:
                    out = out.squeeze(2)
                result_latent = dict(latent)
                result_latent['samples'] = out
                mask = latent.get('noise_mask')
                if isinstance(mask, torch.Tensor) and mask.dim() in (4, 5) and tuple(mask.shape[-2:]) != (h, w):
                    mask_size = (*mask.shape[2:-2], h, w)
                    result_latent['noise_mask'] = F.interpolate(mask.float(), size=mask_size, mode='nearest').to(mask.dtype)
                return io.NodeOutput(result_latent)
        finally:
            # Delete the weights, rather than merely moving them to CPU. The
            # shared upscaler cache belongs to older versions and is untouched.
            had_model = model is not None
            del model
            gc.collect()
            if dev.type == 'cuda':
                torch.cuda.empty_cache()
            if had_model:
                print('[H3 v1.15 upscale] learned model released from RAM/VRAM (no persistent cache)')


NODE_CLASS_MAPPINGS = {NODE_ID: MinimaxH3LatentUpscaler3DV115}
NODE_DISPLAY_NAME_MAPPINGS = {NODE_ID: 'gosick_233 · MiniMax H3 潜空间放大 v1.15'}
