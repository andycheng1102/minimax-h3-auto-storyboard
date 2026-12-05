from importlib import import_module

from .nodes import MiniMaxH3AutoUnload, MiniMaxH3ConditionalFirstPassSaveVideo, MiniMaxH3ConditionalSaveVideo, MiniMaxH3Easy, MiniMaxH3EasyLoader, MiniMaxH3EasyOutput, MiniMaxH3EasySecondPassConditioning, MiniMaxH3EasyV110, MiniMaxH3SecondPassSwitch
from .prompt_writer import (
    NODE_CLASS_MAPPINGS as PROMPT_WRITER_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS as PROMPT_WRITER_DISPLAY_NAME_MAPPINGS,
)

NODE_CLASS_MAPPINGS = {
    "gosick_233_MiniMaxH3EasyLoader": MiniMaxH3EasyLoader,
    "gosick_233_MiniMaxH3Easy": MiniMaxH3Easy,
    "gosick_233_MiniMaxH3EasyV110": MiniMaxH3EasyV110,
    "gosick_233_MiniMaxH3EasyOutput": MiniMaxH3EasyOutput,
    "gosick_233_MiniMaxH3AutoUnload": MiniMaxH3AutoUnload,
    "gosick_233_MiniMaxH3EasySecondPassConditioning": MiniMaxH3EasySecondPassConditioning,
    "gosick_233_MiniMaxH3SecondPassSwitch": MiniMaxH3SecondPassSwitch,
    "gosick_233_MiniMaxH3ConditionalSaveVideo": MiniMaxH3ConditionalSaveVideo,
    "gosick_233_MiniMaxH3ConditionalFirstPassSaveVideo": MiniMaxH3ConditionalFirstPassSaveVideo,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "gosick_233_MiniMaxH3EasyLoader": "gosick_233 · MiniMax H3 Easy Loader",
    "gosick_233_MiniMaxH3Easy": "gosick_233 · MiniMax H3 Easy",
    "gosick_233_MiniMaxH3EasyV110": "gosick_233 · MiniMax H3 Easy v1.10",
    "gosick_233_MiniMaxH3EasyOutput": "gosick_233 · MiniMax H3 Easy Output",
    "gosick_233_MiniMaxH3AutoUnload": "gosick_233 · MiniMax H3 Auto Unload",
    "gosick_233_MiniMaxH3EasySecondPassConditioning": "gosick_233 · MiniMax H3 Easy Second Pass Conditioning",
    "gosick_233_MiniMaxH3SecondPassSwitch": "gosick_233 · 二采开关（关闭时跳过二采）",
    "gosick_233_MiniMaxH3ConditionalSaveVideo": "gosick_233 · 二采条件保存",
    "gosick_233_MiniMaxH3ConditionalFirstPassSaveVideo": "gosick_233 · 一采条件保存",
}

_prompt_overlap = set(NODE_CLASS_MAPPINGS).intersection(PROMPT_WRITER_CLASS_MAPPINGS)
if _prompt_overlap:
    raise RuntimeError(f"gosick_233 duplicate prompt-writer registration: {sorted(_prompt_overlap)}")
NODE_CLASS_MAPPINGS.update(PROMPT_WRITER_CLASS_MAPPINGS)
NODE_DISPLAY_NAME_MAPPINGS.update(PROMPT_WRITER_DISPLAY_NAME_MAPPINGS)

for _module_name in (
    "minimax_i2v_tail",
    "h3_prompt_relay",
    "H3DistanceAttentionPatcher",
    "h3_dynamic_cfg_scheduler",
    "h3_sigma_refiner",
    "h3_tiled_sampler",
    "minimax_h3_latent_upscaler_3d",
):
    _module = import_module(f".py.{_module_name}", __name__)
    _overlap = set(NODE_CLASS_MAPPINGS).intersection(_module.NODE_CLASS_MAPPINGS)
    if _overlap:
        raise RuntimeError(f"gosick_233 duplicate node registration: {sorted(_overlap)}")
    NODE_CLASS_MAPPINGS.update(_module.NODE_CLASS_MAPPINGS)
    NODE_DISPLAY_NAME_MAPPINGS.update(_module.NODE_DISPLAY_NAME_MAPPINGS)

del _module_name, _module, _overlap, _prompt_overlap
del PROMPT_WRITER_CLASS_MAPPINGS, PROMPT_WRITER_DISPLAY_NAME_MAPPINGS

WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]

# Isolated v1.11 nodes; existing v1.10 implementations remain untouched.
from .h3_continuation_v111 import NODE_CLASS_MAPPINGS as _v111, NODE_DISPLAY_NAME_MAPPINGS as _v111_names
NODE_CLASS_MAPPINGS.update(_v111)
NODE_DISPLAY_NAME_MAPPINGS.update(_v111_names)

# Isolated v1.12 nodes; v1.11 remains registered from its own module above.
from .h3_continuation_v112 import NODE_CLASS_MAPPINGS as _v112, NODE_DISPLAY_NAME_MAPPINGS as _v112_names
NODE_CLASS_MAPPINGS.update(_v112)
NODE_DISPLAY_NAME_MAPPINGS.update(_v112_names)

# v1.13 keeps its nodes, prompt jobs, and recovery cache separate from v1.12.
from .h3_continuation_v113 import NODE_CLASS_MAPPINGS as _v113, NODE_DISPLAY_NAME_MAPPINGS as _v113_names
from . import h3_prompt_v113 as _v113_prompt_routes
NODE_CLASS_MAPPINGS.update(_v113)
NODE_DISPLAY_NAME_MAPPINGS.update(_v113_names)

# v1.13 resize/memory nodes have separate IDs; shared v1.12 nodes stay intact.
from .h3_upscale_v113 import NODE_CLASS_MAPPINGS as _v113_upscale, NODE_DISPLAY_NAME_MAPPINGS as _v113_upscale_names
from .h3_memory_v113 import NODE_CLASS_MAPPINGS as _v113_memory, NODE_DISPLAY_NAME_MAPPINGS as _v113_memory_names
NODE_CLASS_MAPPINGS.update(_v113_upscale)
NODE_DISPLAY_NAME_MAPPINGS.update(_v113_upscale_names)
NODE_CLASS_MAPPINGS.update(_v113_memory)
NODE_DISPLAY_NAME_MAPPINGS.update(_v113_memory_names)

# The native v1.13 motion switches belong to this plugin's node registry.
from .h3_motion_switch_v113 import NODE_CLASS_MAPPINGS as _v113_motion, NODE_DISPLAY_NAME_MAPPINGS as _v113_motion_names
NODE_CLASS_MAPPINGS.update(_v113_motion)
NODE_DISPLAY_NAME_MAPPINGS.update(_v113_motion_names)

# v1.14 owns its nodes, UI, prompt jobs, history, recovery and media edits.
from .h3_continuation_v114 import NODE_CLASS_MAPPINGS as _v114, NODE_DISPLAY_NAME_MAPPINGS as _v114_names
from .h3_upscale_v114 import NODE_CLASS_MAPPINGS as _v114_upscale, NODE_DISPLAY_NAME_MAPPINGS as _v114_upscale_names
from .h3_memory_v114 import NODE_CLASS_MAPPINGS as _v114_memory, NODE_DISPLAY_NAME_MAPPINGS as _v114_memory_names
from .h3_motion_switch_v114 import NODE_CLASS_MAPPINGS as _v114_motion, NODE_DISPLAY_NAME_MAPPINGS as _v114_motion_names
from . import h3_prompt_v114 as _v114_prompt_routes
from . import h3_media_v114 as _v114_media_routes
for _classes, _names in [(_v114, _v114_names), (_v114_upscale, _v114_upscale_names),
                         (_v114_memory, _v114_memory_names), (_v114_motion, _v114_motion_names)]:
    if set(_classes).intersection(NODE_CLASS_MAPPINGS):
        raise RuntimeError('Duplicate v1.14 node registration')
    NODE_CLASS_MAPPINGS.update(_classes)
    NODE_DISPLAY_NAME_MAPPINGS.update(_names)
del _classes, _names

# v1.15 owns its nodes, UI, prompt jobs, history, recovery and media edits.
from .h3_continuation_v115 import NODE_CLASS_MAPPINGS as _v115, NODE_DISPLAY_NAME_MAPPINGS as _v115_names
from .h3_upscale_v115 import NODE_CLASS_MAPPINGS as _v115_upscale, NODE_DISPLAY_NAME_MAPPINGS as _v115_upscale_names
from .h3_memory_v115 import NODE_CLASS_MAPPINGS as _v115_memory, NODE_DISPLAY_NAME_MAPPINGS as _v115_memory_names
from .h3_motion_switch_v115 import NODE_CLASS_MAPPINGS as _v115_motion, NODE_DISPLAY_NAME_MAPPINGS as _v115_motion_names
from . import h3_prompt_v115 as _v115_prompt_routes
from . import h3_media_v115 as _v115_media_routes
for _classes, _names in [(_v115, _v115_names), (_v115_upscale, _v115_upscale_names),
                         (_v115_memory, _v115_memory_names), (_v115_motion, _v115_motion_names)]:
    if set(_classes).intersection(NODE_CLASS_MAPPINGS):
        raise RuntimeError('Duplicate v1.15 node registration')
    NODE_CLASS_MAPPINGS.update(_classes)
    NODE_DISPLAY_NAME_MAPPINGS.update(_names)
del _classes, _names

# v1.16 owns its nodes, UI, prompt jobs, history, recovery and media edits.
from .h3_continuation_v116 import NODE_CLASS_MAPPINGS as _v116, NODE_DISPLAY_NAME_MAPPINGS as _v116_names
from .h3_upscale_v116 import NODE_CLASS_MAPPINGS as _v116_upscale, NODE_DISPLAY_NAME_MAPPINGS as _v116_upscale_names
from .h3_memory_v116 import NODE_CLASS_MAPPINGS as _v116_memory, NODE_DISPLAY_NAME_MAPPINGS as _v116_memory_names
from .h3_motion_switch_v116 import NODE_CLASS_MAPPINGS as _v116_motion, NODE_DISPLAY_NAME_MAPPINGS as _v116_motion_names
from .vendor_h3_context_noise import NODE_CLASS_MAPPINGS as _v116_noise, NODE_DISPLAY_NAME_MAPPINGS as _v116_noise_names
from . import h3_prompt_v116 as _v116_prompt_routes
from . import h3_media_v116 as _v116_media_routes
for _classes, _names in [(_v116, _v116_names), (_v116_upscale, _v116_upscale_names),
                         (_v116_memory, _v116_memory_names), (_v116_motion, _v116_motion_names),
                         (_v116_noise, _v116_noise_names)]:
    if set(_classes).intersection(NODE_CLASS_MAPPINGS):
        raise RuntimeError('Duplicate v1.16 node registration')
    NODE_CLASS_MAPPINGS.update(_classes)
    NODE_DISPLAY_NAME_MAPPINGS.update(_names)
del _classes, _names
