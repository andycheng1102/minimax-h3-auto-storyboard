"""Manual context noising for MiniMax H3 Motion Context.

Two nodes, one for each way H3 Motion Context can be handed a context clip:

* ``MiniMaxH3ContextTaperNoise``       IMAGE  -> IMAGE   (context_frames path)
* ``MiniMaxH3ContextLatentTaperNoise`` LATENT -> LATENT  (context_latent path)

Both apply the same tapered injection: a flat ``alpha`` across the carried
window, ramping down to ``alpha_end`` over the last few positions so the state
nearest the seam is the least corrupted one.

Why noise the context at all: a clean context injection tends to make H3 copy
the previous clip's exact texture and colour, which shows up as chroma residue
right after the trim boundary. Corrupting the carried frames leaves the motion
readable while forcing the model to re-synthesise appearance from the identity
references. The taper exists because a constant 0.45 leaves residue at the
join, while a uniformly low 0.20 loses the sharpness benefit.

This is an empirical recipe, not a description of H3 internals.
"""

from __future__ import annotations

import logging

import torch

try:  # normal case: loaded by ComfyUI as a package under custom_nodes
    from .taper import (
        LATENT_SAFE_RUNS,
        POC_BLOCK,
        VIDEO_RUN_GRID,
        alpha_for,
        format_schedule,
        nearest_index_map,
        new_rng,
        palette_grid,
        resolve_grid,
        steps_for_frames,
        validate,
    )
except ImportError:  # running the tests with this directory on sys.path
    from taper import (
        LATENT_SAFE_RUNS,
        POC_BLOCK,
        VIDEO_RUN_GRID,
        alpha_for,
        format_schedule,
        nearest_index_map,
        new_rng,
        palette_grid,
        resolve_grid,
        steps_for_frames,
        validate,
    )

_LOG = logging.getLogger("h3_context_noise")

_MAX_SEED = 0xFFFFFFFFFFFFFFFF


# --------------------------------------------------------------------------
# shared helpers
# --------------------------------------------------------------------------


def _streams(latent):
    """Unpack an H3 AV latent into ``(parts, container)``.

    Three shapes reach here in practice:

    * ``NestedTensor`` -- straight off the sampler or a stock H3 graph.
    * ``list`` / ``tuple`` -- what H3 Motion Context Load Latent returns.
    * a plain ``torch.Tensor`` -- an ordinary single-stream latent, which is
      not an H3 AV pair. Rejected loudly, because ``unbind`` on it would
      silently split the batch axis and pass shape checks.
    """
    if not isinstance(latent, dict) or "samples" not in latent:
        raise ValueError(
            "h3_context_noise: expected a LATENT dict with a 'samples' key")
    samples = latent["samples"]

    if isinstance(samples, torch.Tensor):
        raise ValueError(
            "h3_context_noise: got a plain single-stream latent, not a MiniMax "
            "H3 nested video/audio pair. Wire the H3 Motion Context Load "
            "Latent output (or an H3 sampler output) into context_latent.")

    if isinstance(samples, (list, tuple)):
        return list(samples), list
    if hasattr(samples, "unbind"):
        return list(samples.unbind()), type(samples)

    raise ValueError(
        "h3_context_noise: unsupported 'samples' payload %r" % type(samples))


def _repack(latent, parts, container):
    """Rebuild a LATENT dict, keeping the container type it arrived in."""
    out = dict(latent)
    if container is list:
        out["samples"] = list(parts)
    else:
        try:
            out["samples"] = container(parts)
        except Exception:  # pragma: no cover - defensive
            out["samples"] = list(parts)
    return out


def _block_noise(pattern, grid_w, grid_h, yi, xi, rng, gen):
    """One frame of blocky noise as a float32 CPU tensor ``[H, W, 3]`` in 0..1."""
    if pattern == "poc_chroma_blocks":
        rows = palette_grid(rng, grid_w, grid_h)
        small = torch.tensor(rows, dtype=torch.float32).div_(255.0)
    elif pattern == "gaussian_rgb":
        small = torch.randn((grid_h, grid_w, 3), generator=gen,
                            dtype=torch.float32)
        small = small.mul_(0.25).add_(0.5).clamp_(0.0, 1.0)
    elif pattern == "uniform_rgb":
        small = torch.rand((grid_h, grid_w, 3), generator=gen,
                           dtype=torch.float32)
    else:
        raise ValueError("h3_context_noise: unknown pattern %r" % (pattern,))
    # nearest-neighbour upscale by gather, so no interpolation softens the
    # block edges the recipe depends on
    return small.index_select(0, yi).index_select(1, xi)


# --------------------------------------------------------------------------
# pixel path: context_frames
# --------------------------------------------------------------------------


class MiniMaxH3ContextTaperNoise:
    """Tapered blocky-chroma injection into the tail of a context clip."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE", {
                    "tooltip": "The previous clip's decoded frames, exactly "
                               "what you would otherwise wire straight into "
                               "H3 Motion Context's context_frames."}),
                "tail_frames": ("INT", {
                    "default": 22, "min": 1, "max": 4096,
                    "tooltip": "How many frames at the END of this clip get "
                               "injected. Motion Context pins the LAST "
                               "context_length frames, so keep this >= "
                               "context_length or some pinned frames stay "
                               "clean. Frames before the window pass through "
                               "untouched."}),
                "alpha": ("FLOAT", {
                    "default": 0.45, "min": 0.0, "max": 1.0, "step": 0.01,
                    "round": 0.001,
                    "tooltip": "Flat injection strength across the window. "
                               "0.45 is the validated value. Lower keeps more "
                               "of the previous clip's appearance; higher "
                               "pushes the model harder onto the identity "
                               "references."}),
                "alpha_end": ("FLOAT", {
                    "default": 0.10, "min": 0.0, "max": 1.0, "step": 0.01,
                    "round": 0.001,
                    "tooltip": "Strength at the very last frame, the one "
                               "touching the seam. Must not exceed alpha."}),
                "ramp_frames": ("INT", {
                    "default": 3, "min": 1, "max": 4096,
                    "tooltip": "How many frames at the end taper from alpha "
                               "down to alpha_end. 3 is the validated value: "
                               "0.333 / 0.217 / 0.100."}),
                "seed": ("INT", {
                    "default": 0, "min": 0, "max": _MAX_SEED,
                    "control_after_generate": True,
                    "tooltip": "Noise pattern seed. One stream feeds every "
                               "injected frame, so the whole sequence is "
                               "reproducible from this alone."}),
            },
            "optional": {
                "pattern": (["poc_chroma_blocks", "gaussian_rgb",
                             "uniform_rgb"], {
                    "default": "poc_chroma_blocks",
                    "tooltip": "poc_chroma_blocks is the validated 6-colour "
                               "chroma palette. The other two are for "
                               "experiments and are not validated."}),
                "grid_mode": (["poc_36x64", "block_size"], {
                    "default": "poc_36x64",
                    "tooltip": "poc_36x64 reproduces the reference script "
                               "bit-for-bit, but only equals 16x16 pixel "
                               "blocks at 576x1024. block_size holds the "
                               "block scale constant at any resolution."}),
                "block_size": ("INT", {
                    "default": POC_BLOCK, "min": 1, "max": 256,
                    "tooltip": "Pixel block size when grid_mode is "
                               "block_size."}),
            },
        }

    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("images", "alpha_schedule")
    FUNCTION = "inject"
    CATEGORY = "conditioning/minimax"
    DESCRIPTION = (
        "Inject tapered blocky chroma noise into the tail of a context clip "
        "before it reaches H3 Motion Context's context_frames. In-graph "
        "equivalent of inject_tail_taper.py, minus the mp4 round trip. The "
        "result is disposable: never feed it back in as the next link's "
        "context.")

    def inject(self, images, tail_frames, alpha, alpha_end, ramp_frames, seed,
               pattern="poc_chroma_blocks", grid_mode="poc_36x64",
               block_size=POC_BLOCK):
        if not isinstance(images, torch.Tensor) or images.ndim != 4:
            raise ValueError(
                "h3_context_noise: expected an IMAGE batch [B,H,W,C], got %r"
                % (tuple(getattr(images, "shape", ())),))

        available = int(images.shape[0])
        channels = int(images.shape[3])
        if channels < 3:
            raise ValueError(
                "h3_context_noise: expected at least 3 channels, got %d"
                % channels)

        n = min(int(tail_frames), available)
        if n < 1:
            raise ValueError("h3_context_noise: no frames to inject")
        if n < int(tail_frames):
            _LOG.warning(
                "h3_context_noise: only %d frames available, injecting %d",
                available, n)

        ramp = min(int(ramp_frames), n)
        validate(n, float(alpha), float(alpha_end), ramp)

        if n not in VIDEO_RUN_GRID:
            _LOG.info(
                "h3_context_noise: tail_frames=%d is not a Motion Context "
                "window (%s). Harmless as long as it is >= context_length.",
                n, ", ".join(str(v) for v in LATENT_SAFE_RUNS))

        height, width = int(images.shape[1]), int(images.shape[2])
        grid_w, grid_h = resolve_grid(width, height, grid_mode, block_size)

        rng = new_rng(seed)
        gen = torch.Generator(device="cpu").manual_seed(int(seed) & _MAX_SEED)
        yi = torch.tensor(nearest_index_map(height, grid_h), dtype=torch.long)
        xi = torch.tensor(nearest_index_map(width, grid_w), dtype=torch.long)

        out = images.clone()
        start = available - n
        alphas = []
        for position in range(n):
            amount = alpha_for(position, n, float(alpha), float(alpha_end),
                               ramp)
            alphas.append(amount)
            index = start + position
            noise = _block_noise(pattern, grid_w, grid_h, yi, xi, rng, gen)
            noise = noise.to(device=out.device, dtype=out.dtype)
            frame = out[index, :, :, :3]
            # float lerp rather than PIL's uint8 Image.blend: same maths, one
            # less quantisation step, and ComfyUI hands us floats anyway
            out[index, :, :, :3] = frame * (1.0 - amount) + noise * amount

        blocks_w = width / grid_w
        blocks_h = height / grid_h
        header = (
            "h3 context taper noise (pixels)\n"
            "  frames %d..%d of %d injected, %d clean ahead of them\n"
            "  pattern=%s grid=%dx%d (~%.1fx%.1f px blocks) seed=%d"
            % (start, available - 1, available, start, pattern, grid_w, grid_h,
               blocks_w, blocks_h, int(seed)))
        text = format_schedule(alphas, unit="frame", header=header)
        _LOG.info("h3_context_noise: injected %d/%d frames, alpha %.3f -> "
                  "%.3f over last %d", n, available, float(alpha),
                  float(alpha_end), ramp)
        return (out, text)


# --------------------------------------------------------------------------
# latent path: context_latent
# --------------------------------------------------------------------------


class MiniMaxH3ContextLatentTaperNoise:
    """Tapered gaussian injection into the tail steps of a context AV latent.

    H3 Motion Context prefers ``context_latent`` over ``context_frames`` and
    ignores the frames entirely once a latent is wired, so on a latent-chained
    graph this is the node that actually does anything. It noises exactly the
    latent steps Motion Context is about to pin, and leaves the audio stream
    alone so the join's sound stays continuous.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "context_latent": ("LATENT", {
                    "tooltip": "The previous clip's saved AV latent, straight "
                               "from H3 Motion Context Load Latent."}),
                "tail_frames": ([str(v) for v in LATENT_SAFE_RUNS], {
                    "default": "22",
                    "tooltip": "Pixel frames to inject, converted to latent "
                               "steps. Only these lengths are whole numbers "
                               "of steps: 5/22/39/56 -> 2/7/12/17 steps. Set "
                               "this to the same value as Motion Context's "
                               "context_length."}),
                "alpha": ("FLOAT", {
                    "default": 0.45, "min": 0.0, "max": 1.0, "step": 0.01,
                    "round": 0.001,
                    "tooltip": "Flat injection strength across the pinned "
                               "steps."}),
                "alpha_end": ("FLOAT", {
                    "default": 0.10, "min": 0.0, "max": 1.0, "step": 0.01,
                    "round": 0.001,
                    "tooltip": "Strength at the last latent step, the one "
                               "touching the seam."}),
                "ramp_steps": ("INT", {
                    "default": 2, "min": 1, "max": 64,
                    "tooltip": "Latent steps at the end that taper down to "
                               "alpha_end. Steps are coarse: on a 22-frame "
                               "window one step is 4 pixel frames, so 2 is "
                               "roughly the pixel recipe's 3-frame ramp."}),
                "seed": ("INT", {
                    "default": 0, "min": 0, "max": _MAX_SEED,
                    "control_after_generate": True}),
            },
            "optional": {
                "noise_scale": (["match_latent_std", "unit"], {
                    "default": "match_latent_std",
                    "tooltip": "match_latent_std scales the gaussian to the "
                               "carried window's own standard deviation, so "
                               "alpha means the same thing whatever the "
                               "latent's scale. unit uses raw N(0,1)."}),
            },
        }

    RETURN_TYPES = ("LATENT", "STRING")
    RETURN_NAMES = ("context_latent", "alpha_schedule")
    FUNCTION = "inject"
    CATEGORY = "conditioning/minimax"
    DESCRIPTION = (
        "Inject tapered gaussian noise into the tail latent steps of an H3 AV "
        "context latent, for H3 Motion Context's context_latent input. Audio "
        "passes through untouched. Output is for context_latent only -- do "
        "not wire it into a VAE decode.")

    def inject(self, context_latent, tail_frames, alpha, alpha_end, ramp_steps,
               seed, noise_scale="match_latent_std"):
        frames = int(tail_frames)
        steps = steps_for_frames(frames)
        if steps is None:
            raise ValueError(
                "h3_context_noise: %d frames is not a whole number of latent "
                "steps. Use one of %s." % (frames, ", ".join(
                    str(v) for v in LATENT_SAFE_RUNS)))

        parts, container = _streams(context_latent)
        if len(parts) < 2:
            _LOG.warning(
                "h3_context_noise: context latent has %d stream(s); expected "
                "a video/audio pair. Treating stream 0 as video.", len(parts))

        video = parts[0]
        if not isinstance(video, torch.Tensor):
            raise ValueError(
                "h3_context_noise: video stream is %r, not a tensor"
                % type(video))
        unbatched = video.ndim == 4
        if unbatched:
            video = video.unsqueeze(0)
        if video.ndim != 5:
            raise ValueError(
                "h3_context_noise: expected a video latent [B,C,T,H,W], got %s"
                % (tuple(video.shape),))

        total = int(video.shape[2])
        if steps > total:
            raise ValueError(
                "h3_context_noise: asked for the last %d latent steps but "
                "context_latent only has %d." % (steps, total))
        start = total - steps
        if start % 5 != 0:
            _LOG.warning(
                "h3_context_noise: the %d step tail starts at cycle position "
                "%d, not 0. H3 Motion Context will refuse this window; fix "
                "the clip length or tail_frames rather than ignoring this.",
                steps, start % 5)

        ramp = min(int(ramp_steps), steps)
        validate(steps, float(alpha), float(alpha_end), ramp)

        out = video.clone()
        tail = out[:, :, start:]
        if noise_scale == "match_latent_std":
            scale = float(tail.detach().float().std().item())
            if scale == 0.0 or scale != scale:  # zero or NaN
                _LOG.warning("h3_context_noise: degenerate latent std, "
                             "falling back to unit noise")
                scale = 1.0
        else:
            scale = 1.0

        gen = torch.Generator(device="cpu").manual_seed(int(seed) & _MAX_SEED)
        alphas = []
        for k in range(steps):
            amount = alpha_for(k, steps, float(alpha), float(alpha_end), ramp)
            alphas.append(amount)
            block = out[:, :, start + k]
            noise = torch.randn(tuple(block.shape), generator=gen,
                                dtype=torch.float32)
            noise = noise.mul_(scale).to(device=block.device,
                                         dtype=block.dtype)
            out[:, :, start + k] = block * (1.0 - amount) + noise * amount

        if unbatched:
            out = out[0]
        parts[0] = out
        result = _repack(context_latent, parts, container)

        header = (
            "h3 context taper noise (latent)\n"
            "  steps %d..%d of %d injected (%d pixel frames), audio untouched\n"
            "  noise_scale=%s (sigma=%.4f) seed=%d"
            % (start, total - 1, total, frames, noise_scale, scale, int(seed)))
        text = format_schedule(alphas, unit="step", header=header)
        _LOG.info("h3_context_noise: injected %d latent steps, alpha %.3f -> "
                  "%.3f over last %d", steps, float(alpha), float(alpha_end),
                  ramp)
        return (result, text)


NODE_CLASS_MAPPINGS = {
    "MiniMaxH3ContextTaperNoise": MiniMaxH3ContextTaperNoise,
    "MiniMaxH3ContextLatentTaperNoise": MiniMaxH3ContextLatentTaperNoise,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "MiniMaxH3ContextTaperNoise": "H3 Context Taper Noise (frames)",
    "MiniMaxH3ContextLatentTaperNoise": "H3 Context Taper Noise (latent)",
}
