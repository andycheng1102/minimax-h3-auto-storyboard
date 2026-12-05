"""Persistent first-pass checkpoints used by the v1.16 history panel."""
import copy
import json
import re
import shutil
import tempfile
import uuid
from pathlib import Path

import folder_paths
from PIL import Image

from . import h3_archive_v115
from .h3_mv_v116 import REFERENCE_FILE, TAIL_FILE, save_tail
from .nodes import _v110_asset_path
from .vendor_h3_infinite_v14 import nodes as suite

SAVE_NODE = "gosick_233_ArchiveFirstV116"
EASY_NODE = "gosick_233_MiniMaxH3EasyV116"
SECOND_SAVE = "gosick_233_ConditionalSecondPassSaveV116"
PREPARE_NODE = "gosick_233_PrepareSecondV116"


def root():
    return Path(folder_paths.get_input_directory()).resolve() / "minimax_h3_v116" / "history_latents"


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
        return h3_archive_v115.read_archive(archive_id)
    return folder, json.loads((folder / "replay.json").read_text(encoding="utf-8"))


def archive_sizes():
    directory = root()
    previous = h3_archive_v115.archive_sizes()
    if not directory.is_dir():
        return previous
    previous.update({
        folder.name: latent.stat().st_size
        for folder in directory.iterdir()
        if re.fullmatch(r"[0-9a-f]{32}", folder.name)
        and not folder.is_symlink()
        and (latent := folder / "first_00001.safetensors").is_file()
    })
    return previous


def delete_archives(ids):
    folders = [archive_path(archive_id) for archive_id in dict.fromkeys(ids)]
    deleted = 0
    for folder in folders:
        if folder.is_dir():
            shutil.rmtree(folder)
            deleted += 1
        else:
            deleted += h3_archive_v115.delete_archives([folder.name])
    return deleted


def replay_graph(archive_id, current_graph, easy_id, chain=None):
    _, saved = read_archive(archive_id)
    graph = copy.deepcopy(current_graph)
    easy_node = graph[easy_id]
    if easy_node["class_type"] != EASY_NODE:
        raise ValueError("当前工作流缺少 v1.16 主节点")
    easy = easy_node["inputs"]
    bundle_link = easy["h3_bundle"]
    saved_easy = saved["graph"][saved["easy_id"]]["inputs"]
    saved_bundle = saved["graph"][str(saved_easy["h3_bundle"][0])]
    graph[str(bundle_link[0])] = copy.deepcopy(saved_bundle)
    easy.update(saved_easy, h3_bundle=bundle_link, media_manifest=saved["manifest"], second_pass_enabled=True)
    config = {"history_source": archive_id, "run_id": uuid.uuid4().hex}
    if chain:
        config.update(chain, enabled=True, merge_first_enabled=False, merge_second_enabled=True)
    outputs = []
    for node_id, node in graph.items():
        inputs = node["inputs"]
        if node["class_type"] == PREPARE_NODE:
            inputs.pop("latent", None)
        if chain:
            if (node["class_type"] == "gosick_233_SaveChainV116" and inputs["branch"] == "second"
                    and str(inputs["h3_context"][0]) == easy_id):
                inputs.pop("handover_video", None)
                inputs["filename_prefix"] = "video/H3_v116_合并再次二采"
                outputs.append(node_id)
        elif node["class_type"] == SECOND_SAVE:
            switch = graph.get(str(inputs["video"][0]), {})
            if switch.get("class_type") == "gosick_233_TrimMvV116":
                inputs["video"] = switch["inputs"]["video"]
                switch = graph.get(str(inputs["video"][0]), {})
            if switch.get("class_type") == "gosick_233_MiniMaxH3SecondPassSwitch":
                inputs["video"] = switch["inputs"]["二采视频"]
            inputs.update(second_pass_enabled=True, 开启保存二采=True,
                          filename_prefix="video/H3_v116_再次二采")
            outputs.append(node_id)
    if len(outputs) != 1:
        raise ValueError("当前工作流缺少二采合并保存节点" if chain else "当前工作流需要一个独立二采保存节点")
    if saved.get("mv_visible_frames") and not chain:
        trim_id = str(max(int(node_id) for node_id in graph if node_id.isdigit()) + 1)
        saver = graph[outputs[0]]["inputs"]
        graph[trim_id] = {"class_type": "gosick_233_TrimMvV116",
                          "inputs": {"video": saver["video"], "h3_context": [easy_id, 1]}}
        saver["video"] = [trim_id, 0]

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
    loaders = [node["inputs"] for node in graph.values() if node["class_type"] == "gosick_233_SecondModelLoaderV116"]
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


def replay_merged_graphs(merge, current_graph, easy_id):
    segments = merge["segments"]
    sizes = archive_sizes()
    for index, segment in enumerate(segments, 1):
        if not sizes.get(segment["archive_id"]) or segment["handover"] is None:
            raise ValueError(f"合并记录的第 {index} 段缺少一采 Latent 或交接数据")
    if merge.get("source_video") and merge["settings"].get("include_uploaded_source"):
        _v110_asset_path(merge["source_video"])
    chain_id = uuid.uuid4().hex
    graphs = []
    for index, segment in enumerate(segments, 1):
        chain = dict(merge["settings"], chain_id=chain_id, index=index, total=len(segments),
                     history_handover=segment["handover"])
        if index == 1 and merge.get("source_video"):
            chain["source_video"] = merge["source_video"]
        graphs.append(replay_graph(segment["archive_id"], current_graph, easy_id, chain))
    return chain_id, graphs


class ArchiveFirstV116:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"latent": ("LATENT",), "h3_context": ("MINIMAX_H3_CONTEXT",),
                             "archive_id": ("STRING",)},
                "hidden": {"prompt": "PROMPT", "unique_id": "UNIQUE_ID"}}

    CATEGORY = "gosick_233/MiniMax H3 v1.16"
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
            music = getattr(h3_context, "mv_reference_audio", None)
            if music is not None:
                save_file({"waveform": music["waveform"].contiguous()}, folder / REFERENCE_FILE,
                          metadata={"rate": str(music["sample_rate"])})
            anchor = h3_context.second_anchor_image
            if anchor is not None:
                pixels = (anchor[0, ..., :3].detach().cpu().clamp(0, 1) * 255).round().byte().numpy()
                Image.fromarray(pixels).save(folder / "anchor.png")
            if getattr(h3_context, "mv_second_tail", None) is not None:
                save_tail(folder / TAIL_FILE, h3_context.mv_second_tail)
            metadata = {"graph": prompt, "easy_id": easy_id,
                        "manifest": json.dumps(manifest, ensure_ascii=False),
                        "seconds": h3_context.history_seconds, "head_frames": h3_context.head_frames,
                        "anchor_index": h3_context.second_anchor_index}
            if getattr(h3_context, "mv_visible_frames", 0):
                metadata["mv_visible_frames"] = h3_context.mv_visible_frames
            (folder / "replay.json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
            folder.rename(target)
        return {"ui": {"text": ["一采 Latent 已保留"]}}
