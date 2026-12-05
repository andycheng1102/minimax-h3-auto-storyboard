"""Pure-python taper math for MiniMax H3 context noise injection.

Deliberately torch-free so the schedule can be unit-tested and reasoned about
without a ComfyUI runtime.

Sources this is a port of:

* ``scripts/inject_tail_taper.py`` from MacroSony/minimax-h3-chained-character-swap
  -- the palette, the 36x64 grid, ``alpha_for`` and ``validate`` are carried over
  verbatim so an in-graph run reproduces the validated offline recipe.
* ``nodes.py`` from NikoDemon80/ComfyUI-H3-Motion-Context -- ``FRAME_PER_TOKEN``
  and ``VIDEO_RUN_GRID`` are mirrored so the latent path noises exactly the
  latent steps that H3 Motion Context is going to pin.
"""

from __future__ import annotations

import random

# --------------------------------------------------------------------------
# Validated POC constants, copied from inject_tail_taper.py
# --------------------------------------------------------------------------

# Desaturated purple / green / grey / pink. The point is chroma corruption
# that does not shift average luma much, so the pinned frames stay readable
# as motion while their colour is destroyed.
PALETTE = (
    (185, 115, 215),
    (115, 195, 140),
    (150, 148, 162),
    (205, 150, 192),
    (138, 182, 148),
    (160, 120, 175),
)

# (width, height). At the POC's 576x1024 this is exactly 16x16 pixel blocks.
POC_GRID = (36, 64)

# The reference block size the POC grid works out to. Used by "block_size"
# grid mode so other resolutions keep the same visual block scale.
POC_BLOCK = 16

# --------------------------------------------------------------------------
# H3 video VAE timing, mirrored from ComfyUI-H3-Motion-Context
# --------------------------------------------------------------------------

# Latent step k covers FRAME_PER_TOKEN[k % 5] pixel frames.
FRAME_PER_TOKEN = (1, 4, 4, 4, 4)

# Run lengths the video VAE's downscale formula actually distinguishes.
VIDEO_RUN_GRID = (124, 107, 90, 73, 56, 39, 22, 5, 1)

# Windows that are a whole number of latent steps, i.e. the ones H3 Motion
# Context offers for context_length.
LATENT_SAFE_RUNS = (5, 22, 39, 56)


def alpha_for(position, tail_frames, alpha, alpha_end, ramp_frames):
    """Injection alpha for a zero-based position inside the injected tail.

    ``position`` 0 is the OLDEST injected frame; ``position tail_frames - 1``
    is the frame that touches the seam with the new generation. Everything
    further from the seam than ``ramp_frames`` sits at the flat ``alpha``; the
    final ``ramp_frames`` taper linearly down to ``alpha_end``.

    For 22 / 0.45 / 0.10 / 3 the last three alphas are 0.3333 / 0.2167 / 0.10,
    matching the reference script's docstring.
    """
    if not 0 <= position < tail_frames:
        raise ValueError("position must be inside the injected tail")
    from_end = tail_frames - 1 - position
    if from_end >= ramp_frames:
        return alpha
    return alpha + (alpha_end - alpha) * (ramp_frames - from_end) / ramp_frames


def validate(tail_frames, alpha, alpha_end, ramp_frames):
    """Reject parameter sets the reference script would reject."""
    if tail_frames < 1:
        raise ValueError("tail_frames must be positive")
    if ramp_frames < 1 or ramp_frames > tail_frames:
        raise ValueError("ramp_frames must be between 1 and tail_frames")
    if not 0.0 <= alpha <= 1.0 or not 0.0 <= alpha_end <= 1.0:
        raise ValueError("alpha and alpha_end must be between 0 and 1")
    if alpha_end > alpha:
        raise ValueError("alpha_end must not exceed alpha for a taper")


def schedule(tail_frames, alpha, alpha_end, ramp_frames):
    """The full per-position alpha list, oldest first."""
    validate(tail_frames, alpha, alpha_end, ramp_frames)
    return [
        alpha_for(p, tail_frames, alpha, alpha_end, ramp_frames)
        for p in range(tail_frames)
    ]


def new_rng(seed):
    """The reference script's generator: one stream shared by every frame."""
    return random.Random(int(seed))


def palette_grid(rng, grid_w, grid_h):
    """A grid of palette colours drawn in the reference script's exact order.

    ``inject_tail_taper.py`` fills a PIL image with ``for y: for x:``, so the
    RNG stream has to be consumed row-major to stay bit-identical. It also
    shares one generator across all injected frames, which is why this takes a
    live ``rng`` rather than a seed.

    Returns a nested list shaped ``[grid_h][grid_w][3]`` with 0-255 values.
    """
    return [[rng.choice(PALETTE) for _ in range(grid_w)] for _ in range(grid_h)]


def nearest_index_map(out_size, in_size):
    """Source indices for a nearest-neighbour resize, PIL's convention.

    For the integer scale factors the POC grid produces this is plain block
    replication, identical to ``Image.resize(..., NEAREST)``.
    """
    scale = in_size / out_size
    return [min(in_size - 1, int((i + 0.5) * scale)) for i in range(out_size)]


def resolve_grid(width, height, grid_mode, block_size):
    """Noise grid as ``(grid_w, grid_h)``.

    ``poc_36x64`` reproduces the validated POC exactly, which only equals
    16x16 pixel blocks at 576x1024. ``block_size`` keeps the block scale
    constant at any resolution instead, which is usually what you want when
    the chain is not running at the POC's resolution.
    """
    if grid_mode == "poc_36x64":
        return POC_GRID
    bs = max(1, int(block_size))
    return (max(1, round(width / bs)), max(1, round(height / bs)))


def steps_for_frames(n):
    """Latent steps covering exactly ``n`` pixel frames from cycle position 0.

    Returns ``None`` when no whole number of steps covers ``n``. 5 / 22 / 39 /
    56 frames land on 2 / 7 / 12 / 17 steps.
    """
    k, covered = 0, 0
    while covered < n:
        covered += FRAME_PER_TOKEN[k % 5]
        k += 1
    return k if covered == n else None


def frames_for_steps(steps):
    """Pixel frames covered by ``steps`` latent steps."""
    return sum(FRAME_PER_TOKEN[k % 5] for k in range(steps))


def snap_to_run_grid(n):
    """Largest VAE run length not exceeding ``n``, the way upstream snaps."""
    return next(g for g in VIDEO_RUN_GRID if g <= n)


def format_schedule(values, unit="frame", header=""):
    """Compact, human-readable dump of an alpha schedule.

    Runs of equal alpha collapse into one line so a 22-frame tail reads as
    four lines instead of twenty-two.
    """
    lines = []
    if header:
        lines.append(header)
    total = len(values)
    i = 0
    while i < total:
        j = i
        while j + 1 < total and abs(values[j + 1] - values[i]) < 1e-9:
            j += 1
        span = "%s %d" % (unit, i) if i == j else "%s %d..%d" % (unit, i, j)
        seam = "   <- seam" if j == total - 1 else ""
        lines.append("  %-18s alpha=%.3f%s" % (span, values[i], seam))
        i = j + 1
    return "\n".join(lines)
