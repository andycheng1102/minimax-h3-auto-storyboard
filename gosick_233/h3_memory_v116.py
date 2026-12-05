"""Release completed first-pass weights, including cached CPU references.

The executor bridge is active only for graphs containing these v1.16 nodes.
Cache entries retain non-model outputs until the prompt ends; invalidated
entries are then evicted so a later segment cannot reuse a cleared model slot.
No ComfyUI core file or existing-version node is modified.
"""
import contextvars
import functools
import gc
import inspect
import logging
import weakref
from dataclasses import dataclass, field

import execution
import nodes
import comfy.model_management as mm
from comfy.model_patcher import ModelPatcher


RELEASE_FIRST = 'gosick_233_ReleaseFirstPassV116'
RELEASE_SECOND = 'gosick_233_ReleaseBeforeSamplingV116'
SECOND_LOADER = 'gosick_233_SecondModelLoaderV116'
_active = contextvars.ContextVar('h3_v116_memory_execution', default=None)


@dataclass
class RunState:
    executor: object
    prompt: dict
    execution_list: object = None
    invalidated: dict = field(default_factory=dict)


def _caches(cache):
    yield cache
    for child in getattr(cache, 'subcaches', {}).values():
        yield from _caches(child)


def _entry_locations(state):
    for root in state.executor.caches.all:
        for cache in _caches(root):
            for key, entry in list(getattr(cache, 'cache', {}).items()):
                yield cache, key, entry


def _evict(cache, key):
    getattr(cache, 'cache', {}).pop(key, None)
    for name in ('used_generation', 'timestamps', 'children'):
        getattr(cache, name, {}).pop(key, None)


def _target_patcher(value, base_id):
    return isinstance(value, ModelPatcher) and id(value.model) == base_id


def _contains_model(value, base_id):
    if _target_patcher(value, base_id):
        return True
    if _target_patcher(getattr(value, 'model_patcher', None), base_id):
        return True
    if isinstance(value, dict):
        return any(_contains_model(v, base_id) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_model(v, base_id) for v in value)
    return False


def _strip_model(value, base_id):
    if not _contains_model(value, base_id):
        return value
    if _target_patcher(value, base_id) or _target_patcher(getattr(value, 'model_patcher', None), base_id):
        return None
    if isinstance(value, list):
        return [_strip_model(v, base_id) for v in value]
    if isinstance(value, tuple):
        return tuple(_strip_model(v, base_id) for v in value)
    if isinstance(value, dict):
        return {k: _strip_model(v, base_id) for k, v in value.items()}
    return value


def _release_cached_references(state, bundle):
    model = getattr(bundle, '_model', None)
    if not isinstance(model, ModelPatcher):
        return None, 0
    base_id = id(model.model)
    model_ref = weakref.ref(model.model)
    locations = list(_entry_locations(state))
    execution_list = state.execution_list
    if execution_list is None:
        raise RuntimeError('v1.16 memory bridge is unavailable; first-pass weights were not cleared.')

    # Check live consumers by output socket. The context output of the Easy
    # node is still needed for conditioning/decoding, and remains untouched.
    model_slots = {}
    output_cache = state.executor.caches.outputs
    for node_id in output_cache.all_node_ids():
        entry = output_cache.get_local(node_id)
        if entry is not None and hasattr(entry, 'outputs'):
            slots = {i for i, value in enumerate(entry.outputs) if _contains_model(value, base_id)}
            if slots:
                model_slots[node_id] = slots
    for node_id in execution_list.pendingNodes:
        inputs = execution_list.dynprompt.get_node(node_id).get('inputs', {})
        for value in inputs.values():
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                if value[1] in model_slots.get(value[0], set()):
                    raise RuntimeError(f'Cannot release first-pass weights: unfinished node {node_id} still needs them.')

    # Drop managed GPU allocations and dynamic host pins before removing all
    # owning references. LoRA clones share the same underlying model object.
    mm.unload_all_models()
    reset = getattr(mm, 'reset_cast_buffers', None)
    if callable(reset):
        reset()
    tracker = getattr(state.executor, 'prompt_model_tracker', None)
    for key, patcher in list(getattr(tracker, 'models', {}).items()):
        if _target_patcher(patcher, base_id):
            patcher.set_in_use_by_current_prompt(False)
            tracker.models.pop(key)
    # The bundle remains valid, with its CLIP/VAEs and filenames intact. Its
    # existing lazy model_for() will reload the diffusion model next segment.
    with bundle._lock:
        bundle._model = None
        bundle._model_kind = ''
        bundle._model_name = ''

    changed_entries = 0
    seen = set()
    entries = [entry for _, _, entry in locations if hasattr(entry, 'outputs')]
    for cache in execution_list.execution_cache.values():
        entries.extend(entry for entry in cache.values() if hasattr(entry, 'outputs'))
    for entry in entries:
        if id(entry) in seen:
            continue
        seen.add(id(entry))
        if _contains_model(entry.outputs, base_id):
            entry.outputs[:] = _strip_model(entry.outputs, base_id)
            changed_entries += 1
            for cache, key, cached in locations:
                if cached is entry:
                    state.invalidated[(id(cache), key)] = (cache, key, entry)
        # Cached bundle instances may also be shared by earlier workflow
        # signatures. Clear only their diffusion model, never their VAEs.
        for values in entry.outputs:
            for value in values if isinstance(values, (tuple, list)) else (values,):
                if _target_patcher(getattr(value, '_model', None), base_id):
                    with value._lock:
                        value._model = None
                        value._model_kind = ''
                        value._model_name = ''

    # Node instances such as LoraLoader retain their own loaded LoRA tensors.
    # Remove objects belonging to completed first-pass model/guider outputs.
    for node_id in model_slots:
        objects = state.executor.caches.objects
        cache = objects._get_cache_for(node_id) if hasattr(objects, '_get_cache_for') else objects
        if cache is not None and hasattr(cache, 'cache_key_set'):
            _evict(cache, cache.cache_key_set.get_data_key(node_id))
    del model, entries, locations
    return model_ref, changed_entries


def _collect():
    gc.collect()
    mm.cleanup_models()
    mm.cleanup_models_gc()
    mm.soft_empty_cache(force=True)


def _memory_snapshot():
    import psutil
    device = mm.get_torch_device()
    return {'ram_mb': round(psutil.Process().memory_info().rss / 1024**2, 1),
            'free_vram_mb': round(mm.get_free_memory(device) / 1024**2, 1) if device.type != 'cpu' else None}


def release_first_pass(bundle):
    state = _active.get()
    if state is None:
        raise RuntimeError('Use the v1.16 release node in an executing v1.16 workflow.')
    before = _memory_snapshot()
    ref, count = _release_cached_references(state, bundle)
    _collect()
    after = _memory_snapshot()
    alive = ref is not None and ref() is not None
    if alive:
        logging.warning('[H3 v1.16 memory] first-pass weights still have an external reference')
    print(f'[H3 v1.16 memory] first-pass cache entries cleared={count}; weights_alive={alive}; CLIP/VAEs/latents retained')
    print(f'[H3 v1.16 memory] process RAM MB {before["ram_mb"]} -> {after["ram_mb"]}; free VRAM MB {before["free_vram_mb"]} -> {after["free_vram_mb"]}')
    return {'cleared_entries': count, 'weights_alive': alive, 'before': before, 'after': after}


def install_executor_bridge():
    """Keep access to this prompt's caches without frame/GC-object discovery."""
    original = getattr(execution.PromptExecutor, 'execute_async', None)
    if not callable(original) or 'execution_list' not in inspect.signature(execution.execute).parameters:
        logging.warning('[H3 v1.16 memory] unsupported executor API; existing-version nodes remain available')
        return
    if getattr(original, '_h3_v116_memory_bridge', False):
        return

    @functools.wraps(original)
    async def execute_async(self, prompt, *args, **kwargs):
        if not any(node.get('class_type') == RELEASE_FIRST for node in prompt.values()):
            return await original(self, prompt, *args, **kwargs)
        state = RunState(self, prompt)
        token = _active.set(state)
        try:
            return await original(self, prompt, *args, **kwargs)
        finally:
            # This runs on success, interruption and failure. A future prompt
            # must recompute any entry with a cleared MODEL/GUIDER output.
            for cache, key, entry in state.invalidated.values():
                if getattr(cache, 'cache', {}).get(key) is entry:
                    _evict(cache, key)
            state.invalidated.clear()
            state.execution_list = None
            _active.reset(token)

    execute_async._h3_v116_memory_bridge = True
    execution.PromptExecutor.execute_async = execute_async
    original_node_execute = execution.execute
    signature = inspect.signature(original_node_execute)

    @functools.wraps(original_node_execute)
    async def node_execute(*args, **kwargs):
        state = _active.get()
        if state is not None:
            bound = signature.bind(*args, **kwargs)
            state.execution_list = bound.arguments['execution_list']
        return await original_node_execute(*args, **kwargs)

    execution.execute = node_execute


class ReleaseFirstPassV116:
    CATEGORY = 'gosick_233/MiniMax H3 v1.16'
    RETURN_TYPES = ('LATENT', 'STRING')
    RETURN_NAMES = ('latent', 'first_pass_finished')
    FUNCTION = 'release'

    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'latent': ('LATENT',), 'h3_bundle': ('MINIMAX_H3_BUNDLE',)}}

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float('nan')

    def release(self, latent, h3_bundle):
        release_first_pass(h3_bundle)
        return latent, 'first-pass-released'


class SecondModelLoaderV116(nodes.UNETLoader):
    CATEGORY = 'gosick_233/MiniMax H3 v1.16'

    @classmethod
    def INPUT_TYPES(cls):
        inputs = super().INPUT_TYPES()
        inputs['required']['first_pass_finished'] = ('STRING', {'forceInput': True})
        return inputs

    def load_unet(self, unet_name, weight_dtype, first_pass_finished):
        if first_pass_finished != 'first-pass-released':
            raise ValueError('Connect the v1.16 first-pass memory release node before loading the second model.')
        return super().load_unet(unet_name, weight_dtype)


class ReleaseBeforeSamplingV116:
    CATEGORY = 'gosick_233/MiniMax H3 v1.16'
    RETURN_TYPES = ('MODEL', 'CONDITIONING', 'LATENT')
    FUNCTION = 'release'

    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'model': ('MODEL',), 'conditioning': ('CONDITIONING',), 'latent': ('LATENT',)}}

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float('nan')

    def release(self, model, conditioning, latent):
        from .h3_mv_v116 import preserve_guide_audio
        model = preserve_guide_audio(model, conditioning)
        # 采样前先把进程内的本地 GGUF 卸掉，否则 9B 模型会和视频生成抢显存
        try:
            from .h3_local_llm import release_all as _release_local_llm
            _release_local_llm()
        except Exception:
            pass
        mm.unload_all_models()
        reset = getattr(mm, 'reset_cast_buffers', None)
        if callable(reset):
            reset()
        _collect()
        print('[H3 v1.16 memory] second-pass VRAM cleanup complete; second model/conditioning/latent retained')
        return model, conditioning, latent


NODE_CLASS_MAPPINGS = {RELEASE_FIRST: ReleaseFirstPassV116, SECOND_LOADER: SecondModelLoaderV116,
                       RELEASE_SECOND: ReleaseBeforeSamplingV116}
NODE_DISPLAY_NAME_MAPPINGS = {RELEASE_FIRST: '一采模型内存/显存释放 v1.16',
                             SECOND_LOADER: '二采模型加载（释放一采后）v1.16',
                             RELEASE_SECOND: '二采前显存清理 v1.16'}

install_executor_bridge()
