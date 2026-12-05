"""Persistent first-pass checkpoints used by the v1.15 history panel."""
import copy
import json
import re
import shutil
import tempfile
import uuid
from pathlib import Path

import folder_paths
from PIL import Image

from .nodes import _v110_asset_path
from .vendor_h3_infinite_v14 import nodes as suite

SAVE_NODE = "gosick_233_ArchiveFirstV115"
EASY_NODE = "gosick_233_MiniMaxH3EasyV115"
SECOND_SAVE = "gosick_233_ConditionalSecondPassSaveV115"
PREPARE_NODE = "gosick_233_PrepareSecondV115"


def root():
    return Path(folder_paths.get_input_directory()).resolve() / "minimax_h3_v115" / "history_latents"


def archive_path(archive_id):
    if not isinstance(archive_id, str) or not re.fullmatch(r"[0-9a-f]{32}", archive_id):
        raise ValueError("一采缓存编号无效")
    folder = root() / archive_id
    if folder.resolve() != folder:
        raise ValueError("一采缓存路径无效")
    return folder


def read_archive(archive_id):
    folder = archive_path(archive_id)
    if not (folder / "first_00001.safetensors").is_file():
        raise FileNotFoundError("一采 Latent 已清理或不存在")
    return folder, json.loads((folder / "replay.json").read_text(encoding="utf-8"))


def archive_sizes():
    directory = root()
    if not directory.is_dir():
        return {}
    return {
        folder.name: latent.stat().st_size
        for folder in directory.iterdir()
        if re.fullmatch(r"[0-9a-f]{32}", folder.name)
        and not folder.is_symlink()
        and (latent := folder / "first_00001.safetensors").is_file()
    }


def delete_archives(ids):
    folders = [archive_path(archive_id) for archive_id in dict.fromkeys(ids)]
    deleted = 0
    for folder in folders:
        if folder.is_dir():
            shutil.rmtree(folder)
            deleted += 1
    return deleted


def replay_graph(archive_id, current_graph, easy_id):
    _, saved = read_archive(archive_id)
    graph = copy.deepcopy(current_graph)
    easy_node = graph[easy_id]
    if easy_node["class_type"] != EASY_NODE:
        raise ValueError("当前工作流缺少 v1.15 主节点")
    easy = easy_node["inputs"]
    bundle_link = easy["h3_bundle"]
    saved_easy = saved["graph"][saved["easy_id"]]["inputs"]
    saved_bundle = saved["graph"][str(saved_easy["h3_bundle"][0])]
    graph[str(bundle_link[0])] = copy.deepcopy(saved_bundle)
    easy.update(saved_easy, h3_bundle=bundle_link, media_manifest=saved["manifest"], second_pass_enabled=True)
    config = {"history_source": archive_id, "run_id": uuid.uuid4().hex}
    outputs = []
    for node_id, node in graph.items():
        inputs = node["inputs"]
        if node["class_type"] == PREPARE_NODE:
            inputs.pop("latent", None)
        if node["class_type"] == SECOND_SAVE:
            switch = graph.get(str(inputs["video"][0]), {})
            if switch.get("class_type") == "gosick_233_MiniMaxH3SecondPassSwitch":
                inputs["video"] = switch["inputs"]["二采视频"]
            inputs.update(second_pass_enabled=True, 开启保存二采=True,
                          filename_prefix="video/H3_v115_再次二采")
            outputs.append(node_id)
    if len(outputs) != 1:
        raise ValueError("当前工作流需要一个独立二采保存节点")

    # Retain only the dependencies of the second-pass video saver.
    keep, pending = set(), outputs[:]
    while pending:
        node_id = pending.pop()
        if node_id in keep:
            continue
        keep.add(node_id)
        pending.extend(str(value[0]) for value in graph[node_id]["inputs"].values()
                       if isinstance(value, list) and len(value) == 2 and str(value[0]) in graph)
    graph = {key: node for key, node in graph.items() if key in keep}
    schedulers = [node["inputs"] for node in graph.values() if node["class_type"] == "BasicScheduler"]
    loaders = [node["inputs"] for node in graph.values() if node["class_type"] == "gosick_233_SecondModelLoaderV115"]
    if len(schedulers) != 1 or len(loaders) != 1:
        raise ValueError("当前工作流缺少二采调度器或独立二采模型")
    scheduler, loader = schedulers[0], loaders[0]
    steps = scheduler["steps"]
    if isinstance(steps, list):
        steps = graph[str(steps[0])]["inputs"]["value"]
    denoise = scheduler["denoise"]
    if isinstance(denoise, list):
        denoise = graph[str(denoise[0])]["inputs"]["value"]
    config["replay_settings"] = {"steps": steps, "denoise": denoise, "model": loader["unet_name"]}
    if config["replay_settings"]["denoise"] and (
        config["replay_settings"]["steps"] / config["replay_settings"]["denoise"] > 10000
    ):
        raise ValueError("当前步数和降噪组合会产生过长的采样调度，请提高降噪或减少步数")
    easy["continuation_config"] = json.dumps(config)
    return graph


class ArchiveFirstV115:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"latent": ("LATENT",), "h3_context": ("MINIMAX_H3_CONTEXT",),
                             "archive_id": ("STRING",)},
                "hidden": {"prompt": "PROMPT", "unique_id": "UNIQUE_ID"}}

    CATEGORY = "gosick_233/MiniMax H3 v1.15"
    RETURN_TYPES = ()
    OUTPUT_NODE = True
    FUNCTION = "save"

    def save(self, latent, h3_context, archive_id, prompt, unique_id):
        target = archive_path(archive_id)
        if (target / "replay.json").is_file():
            return {"ui": {"text": ["一采 Latent 已保留"]}}
        easy_id = str(prompt[unique_id]["inputs"]["h3_context"][0])
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as staging:
            folder = Path(staging) / "archive"
            folder.mkdir()
            manifest = []
            for index, asset in enumerate(json.loads(h3_context.history_manifest)):
                _, source = _v110_asset_path(asset)
                relative = Path(str(index)) / Path(source).name
                destination = folder / relative
                destination.parent.mkdir()
                shutil.copy2(source, destination)
                manifest.append({"filename": relative.name, "media_type": asset["media_type"],
                                 "subfolder": (target / relative.parent).relative_to(
                                     Path(folder_paths.get_input_directory()).resolve()).as_posix()})
            video, audio = suite._streams_from_latent(latent)
            from safetensors.torch import save_file
            save_file({"video": video.detach().cpu().contiguous(),
                       "audio": audio.detach().cpu().contiguous()}, folder / "first_00001.safetensors")
            anchor = h3_context.second_anchor_image
            if anchor is not None:
                pixels = (anchor[0, ..., :3].detach().cpu().clamp(0, 1) * 255).round().byte().numpy()
                Image.fromarray(pixels).save(folder / "anchor.png")
            metadata = {"graph": prompt, "easy_id": easy_id,
                        "manifest": json.dumps(manifest, ensure_ascii=False),
                        "seconds": h3_context.history_seconds, "head_frames": h3_context.head_frames,
                        "anchor_index": h3_context.second_anchor_index}
            (folder / "replay.json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
            folder.rename(target)
        return {"ui": {"text": ["一采 Latent 已保留"]}}
