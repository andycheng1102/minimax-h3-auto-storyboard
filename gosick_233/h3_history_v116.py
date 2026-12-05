"""Persistent history of completed v1.16 video generation, never AI prompt jobs."""

from contextlib import contextmanager
from datetime import datetime, timezone
from functools import wraps
import json
import logging
import math
from io import BytesIO
from pathlib import Path
import sqlite3
import uuid

from .h3_archive_v116 import archive_sizes


VIDEO_EXTENSIONS = {".mp4", ".webm", ".mkv", ".mov", ".avi"}
FIRST_SAVER = "gosick_233_MiniMaxH3ConditionalFirstPassSaveVideo"
SECOND_SAVERS = {"gosick_233_ConditionalSecondPassSaveV116", "gosick_233_MiniMaxH3ConditionalSaveVideo"}


def _history_videos(graph: dict, outputs: dict, easy_id: str, second_enabled: bool, merged_output=None) -> list[dict]:
    videos = {}
    for saver_id, output in outputs.items():
        node = graph.get(str(saver_id), {})
        node_type = node.get("class_type")
        inputs = node.get("inputs", {})
        merged = node_type == "gosick_233_SaveChainV116"
        if merged_output is not None and merged != merged_output:
            continue
        if node_type == FIRST_SAVER and inputs.get("二采时保存一采", False) is not False:
            branch = "first"
        elif merged:
            branch = inputs.get("branch")
        elif node_type in SECOND_SAVERS and second_enabled and inputs.get("开启保存二采", True) is not False and inputs.get("second_pass_enabled", True) is not False:
            branch = "second"
        else:
            continue
        if branch not in {"first", "second"} or not _depends_on(graph, str(saver_id), easy_id):
            continue
        for key in ("images", "videos", "gifs"):
            for item in output.get(key) or []:
                if not isinstance(item, dict) or item.get("type") != "output":
                    continue
                filename = str(item.get("filename", ""))
                if Path(filename).suffix.lower() not in VIDEO_EXTENSIONS:
                    continue
                # Keep one preview per pass, preferring the standalone clip.
                previous = videos.get(branch)
                if previous and (merged or not previous.get("merged")):
                    continue
                video = dict(branch=branch, filename=filename,
                             subfolder=str(item.get("subfolder") or ""), type="output")
                if merged:
                    video["merged"] = True
                videos[branch] = video
    return [videos[branch] for branch in sorted(videos)]


def _sampling_seeds(graph: dict, easy_id: str, second_enabled: bool, config: dict) -> list[dict]:
    """Read submitted sampler noise seeds, preserving uint64 precision as text."""
    seeds = []
    for sampler_id, node in graph.items():
        if node.get("class_type") == "SamplerCustomAdvanced":
            branch = "first"
            if config.get("resume_second"):
                continue
        elif node.get("class_type") == "gosick_233_H3TiledSampler" and second_enabled:
            branch = "second"
        else:
            continue
        if not _depends_on(graph, str(sampler_id), easy_id):
            continue
        noise = node.get("inputs", {}).get("noise")
        if not isinstance(noise, list) or len(noise) != 2:
            continue
        source = graph.get(str(noise[0]), {})
        if source.get("class_type") != "RandomNoise":
            continue
        value = source.get("inputs", {}).get("noise_seed")
        if isinstance(value, list) and len(value) == 2:
            primitive = graph.get(str(value[0]), {})
            if primitive.get("class_type") == "PrimitiveInt":
                value = primitive.get("inputs", {}).get("value")
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**64:
            record = dict(branch=branch, seed=str(value))
            if record not in seeds:
                seeds.append(record)
    return sorted(seeds, key=lambda record: record["branch"])


def _depends_on(graph: dict, node_id: str, target: str) -> bool:
    pending, visited = [str(node_id)], set()
    while pending:
        current = pending.pop()
        if current == target:
            return True
        if current in visited:
            continue
        visited.add(current)
        for value in graph.get(current, {}).get("inputs", {}).values():
            if isinstance(value, list) and len(value) == 2 and isinstance(value[1], int) and str(value[0]) in graph:
                pending.append(str(value[0]))
    return False


def _sampling_settings(graph, easy_id, second_enabled, config):
    easy = graph[easy_id]["inputs"]

    def upstream(link, kinds):
        pending = [link]
        seen = set()
        while pending:
            value = pending.pop()
            if not isinstance(value, list) or len(value) != 2:
                continue
            node_id = str(value[0])
            if node_id in seen or node_id not in graph:
                continue
            seen.add(node_id)
            node = graph[node_id]
            inputs = node.get("inputs", {})
            if node.get("class_type") in kinds:
                return inputs
            pending.extend(reversed(list(inputs.values())))
        return {}

    def value(item):
        if isinstance(item, list):
            return upstream(item, {"PrimitiveInt", "PrimitiveFloat"}).get("value")
        return item

    bundle = upstream(easy.get("h3_bundle"), {"gosick_233_MiniMaxH3EasyLoader"})
    models = [bundle.get("fl2va_model"), bundle.get("ref2va_model")]
    if easy.get("mode") == "ref2va":
        models.reverse()
    first_model = next((model for model in models if model and model.lower() not in {"无", "none"}), None)
    settings = {}
    for node_id, node in graph.items():
        kind = node.get("class_type")
        if kind == "SamplerCustomAdvanced" and not (config.get("history_source") or config.get("resume_second")):
            branch = "first"
        elif kind == "gosick_233_H3TiledSampler" and second_enabled:
            branch = "second"
        else:
            continue
        if not _depends_on(graph, node_id, easy_id):
            continue
        inputs = node.get("inputs", {})
        scheduler = upstream(inputs.get("sigmas"), {"BasicScheduler"})
        refiner = upstream(inputs.get("sigmas"), {"gosick_233_H3SigmaRefiner"})
        sampler = upstream(inputs.get("sampler"), {"KSamplerSelect"})
        model = first_model
        upscale = {}
        if branch == "second":
            loader = upstream(scheduler.get("model"), {"gosick_233_SecondModelLoaderV116", "UNETLoader"})
            model = loader.get("unet_name") or first_model
            upscale = upstream(inputs.get("latent_image"), {"gosick_233_MinimaxH3LatentUpscaler3DV116"})
        details = {"model": model, "steps": value(scheduler.get("steps")),
                   "extra_steps": value(refiner.get("extra_steps")),
                   "denoise": value(scheduler.get("denoise")),
                   "scheduler": scheduler.get("scheduler"), "sampler": sampler.get("sampler_name")}
        if upscale.get("mode") == "scale by multiplier":
            details["scale"] = value(upscale.get("mode.scale"))
        elif upscale.get("mode") == "target dimensions":
            width, height = (value(upscale.get(f"mode.{axis}")) for axis in ("width", "height"))
            if width and height:
                details["upscale_target"] = f"{width} × {height}"
        elif upscale.get("mode") == "megapixels":
            megapixels = value(upscale.get("mode.megapixels"))
            if megapixels:
                details["upscale_target"] = f"{megapixels} MP"
        settings[branch] = {key: item for key, item in details.items() if item is not None}
    return settings


class GenerationHistoryStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def merge_standalone_history(self, previous: Path):
        if not previous.is_file():
            return
        with self._connect() as connection:
            connection.execute("ATTACH DATABASE ? AS previous_history", (str(previous),))
            connection.execute("BEGIN IMMEDIATE")
            fields = "id, job_id, segment_index, segment_count, created_at, prompt, seconds, mode"
            connection.execute(f"""
                INSERT INTO main.entries ({fields})
                SELECT {fields} FROM previous_history.entries WHERE true ORDER BY seq
                ON CONFLICT(id) DO NOTHING
            """)
            for table in ("entry_details", "favorites", "latent_history", "sampling_history", "pending"):
                connection.execute(f"""
                    INSERT OR IGNORE INTO main.{table}
                    SELECT * FROM previous_history.{table}
                """)
        previous.rename(previous.with_name(f"{previous.stem}.before-sharing{previous.suffix}"))

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS entries (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
                    job_id TEXT NOT NULL, segment_index INTEGER NOT NULL,
                    segment_count INTEGER NOT NULL, created_at TEXT NOT NULL,
                    prompt TEXT NOT NULL, seconds REAL NOT NULL, mode TEXT NOT NULL,
                    UNIQUE(job_id, segment_index)
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pending (
                    chain_id TEXT NOT NULL, node_id TEXT NOT NULL, segment_index INTEGER NOT NULL,
                    data TEXT NOT NULL, PRIMARY KEY(chain_id, node_id, segment_index)
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS entry_details (
                    entry_id TEXT PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE,
                    videos TEXT NOT NULL, seeds TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS favorites (
                    entry_id TEXT PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS latent_history (
                    entry_id TEXT PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE,
                    archive_id TEXT NOT NULL, original_id TEXT, settings TEXT
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS sampling_history (
                    entry_id TEXT PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE,
                    settings TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS merged_history (
                    entry_id TEXT PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE,
                    data TEXT NOT NULL
                )
            """)
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _insert(connection, records):
        added = 0
        for row in records:
            cursor = connection.execute("""
                INSERT INTO entries (id, job_id, segment_index, segment_count, created_at, prompt, seconds, mode)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, segment_index) DO NOTHING
            """, (row["id"], row["job_id"], row["segment_index"], row["segment_count"], row["created_at"],
                  row["prompt"], row["seconds"], row["mode"]))
            if cursor.rowcount:
                connection.execute("INSERT INTO entry_details VALUES (?, ?, ?)", (
                    row["id"], json.dumps(row.get("videos", []), ensure_ascii=False),
                    json.dumps(row.get("seeds", [])),
                ))
                if row.get("archive_id"):
                    connection.execute("INSERT INTO latent_history VALUES (?, ?, ?, ?)", (
                        row["id"], row["archive_id"], row.get("original_id") or row["id"],
                        json.dumps(row.get("replay_settings")),
                    ))
                if row.get("sampling_settings"):
                    connection.execute("INSERT INTO sampling_history VALUES (?, ?)", (
                        row["id"], json.dumps(row["sampling_settings"], ensure_ascii=False),
                    ))
                if row.get("merge"):
                    connection.execute("INSERT INTO merged_history VALUES (?, ?)", (
                        row["id"], json.dumps(row["merge"], ensure_ascii=False),
                    ))
                added += 1
        return added

    def record_completed(self, prompt_id: str, graph: dict, outputs: dict) -> int:
        """Called only after successful task completion and output saving."""
        video_nodes = [str(node_id) for node_id, output in outputs.items() if any(
            isinstance(item, dict) and item.get("type") == "output"
            and Path(str(item.get("filename", ""))).suffix.lower() in VIDEO_EXTENSIONS
            for key in ("images", "videos", "gifs") for item in (output.get(key) or [])
        )]
        added = 0
        for node_id, node in graph.items():
            if node.get("class_type") != "gosick_233_MiniMaxH3EasyV116":
                continue
            inputs = node.get("inputs", {})
            prompt = inputs.get("prompt")
            seconds = inputs.get("seconds")
            if not isinstance(prompt, str) or not prompt.strip() or not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not math.isfinite(seconds) or not 1 <= seconds <= 30:
                continue
            try:
                config = json.loads(inputs.get("continuation_config") or "{}")
                if not isinstance(config, dict):
                    config = {}
            except (TypeError, ValueError):
                config = {}
            source = config.get("history_source")
            archive_id = source or config.get("archive_id")
            chain_id = str(config.get("chain_id") or "")
            index = max(1, min(128, int(config.get("index") or 1)))
            total = max(index, min(128, int(config.get("total") or 1)))
            has_video = any(_depends_on(graph, saver, str(node_id)) for saver in video_nodes)
            merging = (config.get("enabled")
                       and (config.get("merge_first_enabled") or (inputs.get("second_pass_enabled") and config.get("merge_second_enabled")))
                       and any(item.get("class_type") == "gosick_233_SaveChainV116" and _depends_on(graph, str(saver), str(node_id))
                               for saver, item in graph.items()))
            merges = [output["merge_history"][0] for saver, output in outputs.items()
                      if output.get("merge_history") and _depends_on(graph, str(saver), str(node_id))]
            merge = merges[-1] if merges else None
            if source and config.get("enabled") and not merge and not has_video:
                continue
            if not has_video and not (merging and chain_id and index < total):
                continue
            record = dict(id=uuid.uuid4().hex, job_id=f"{prompt_id}:{node_id}", segment_index=index,
                          segment_count=total, created_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                          prompt=prompt, seconds=seconds, mode=str(inputs.get("mode") or ""),
                          videos=_history_videos(graph, outputs, str(node_id), bool(inputs.get("second_pass_enabled")),
                                                 False if merge else None),
                          seeds=_sampling_seeds(graph, str(node_id), bool(inputs.get("second_pass_enabled")), config))
            record["sampling_settings"] = _sampling_settings(
                graph, str(node_id), bool(inputs.get("second_pass_enabled")), config,
            )
            with self._connect() as connection:
                if archive_id:
                    record["archive_id"] = archive_id
                if source:
                    original = connection.execute(
                        "SELECT original_id FROM latent_history WHERE archive_id=? LIMIT 1",
                        (source,),
                    ).fetchone()
                    if original:
                        record["original_id"] = original[0]
                    record["replay_settings"] = config.get("replay_settings")
                if not has_video:
                    # Merged-only batches publish prompts once the final MP4 exists.
                    connection.execute("""
                        INSERT INTO pending (chain_id, node_id, segment_index, data) VALUES (?, ?, ?, ?)
                        ON CONFLICT(chain_id, node_id, segment_index) DO UPDATE SET data=excluded.data
                    """, (chain_id, str(node_id), index, json.dumps(record, ensure_ascii=False)))
                else:
                    records = []
                    if merging and chain_id and index == total:
                        records = [json.loads(row[0]) for row in connection.execute(
                            "SELECT data FROM pending WHERE chain_id=? AND node_id=? ORDER BY segment_index",
                            (chain_id, str(node_id)),
                        )]
                        connection.execute("DELETE FROM pending WHERE chain_id=? AND node_id=?", (chain_id, str(node_id)))
                    if not (merge and source and config.get("enabled")):
                        records.append(record)
                    if merge:
                        records.append(dict(
                            record, id=uuid.uuid4().hex, job_id=f"{prompt_id}:{node_id}:merge",
                            segment_index=1, seconds=round(merge["seconds"], 3), merge=merge,
                            archive_id=None, original_id=None, replay_settings=None,
                            videos=_history_videos(graph, outputs, str(node_id), bool(inputs.get("second_pass_enabled")), True),
                        ))
                    added += self._insert(connection, records)
        return added

    def get_merge(self, entry_id):
        with self._connect() as connection:
            row = connection.execute("SELECT data FROM merged_history WHERE entry_id=?", (entry_id,)).fetchone()
        if row is None:
            raise ValueError("合并历史记录不存在")
        return json.loads(row[0])

    def list_entries(self, limit: int = 50, before: int | None = None,
                     search: str = "", favorites_only: bool = False, entry_id: str = "", latent_originals_only: bool = False, original_archive_id: str = "") -> dict:
        if not 1 <= limit <= 100 or (before is not None and before <= 0):
            raise ValueError("历史分页参数无效")
        if not isinstance(search, str) or len(search) > 500 or not isinstance(favorites_only, bool):
            raise ValueError("历史筛选参数无效")
        search = search.strip()
        filters, parameters = [], []
        if search:
            # Literal substring search also handles %, _ and quote characters.
            filters.append("instr(lower(entries.prompt), lower(?)) > 0")
            parameters.append(search)
        if favorites_only:
            filters.append("favorites.entry_id IS NOT NULL")
        if entry_id:
            filters.append("entries.id = ?")
            parameters.append(entry_id)
        if original_archive_id:
            filters.append("latent_history.archive_id = ? AND latent_history.original_id = entries.id")
            parameters.append(original_archive_id)
        sizes = archive_sizes()
        def group_bytes(data):
            segments = json.loads(data)["segments"] if data else []
            lengths = [sizes.get(segment["archive_id"], 0) if segment.get("handover") else 0 for segment in segments]
            return sum(lengths) if lengths and all(lengths) else 0

        if latent_originals_only:
            filters.append("((latent_history.original_id = entries.id AND has_latent(latent_history.archive_id)) OR has_group_latent(merged_history.data))")
        joins = ("FROM entries LEFT JOIN entry_details ON entries.id=entry_details.entry_id "
                 "LEFT JOIN favorites ON entries.id=favorites.entry_id "
                 "LEFT JOIN latent_history ON entries.id=latent_history.entry_id "
                 "LEFT JOIN sampling_history ON entries.id=sampling_history.entry_id "
                 "LEFT JOIN merged_history ON entries.id=merged_history.entry_id")
        where = " WHERE " + " AND ".join(filters) if filters else ""
        with self._connect() as connection:
            if latent_originals_only:
                connection.create_function("has_latent", 1, lambda archive_id: int(sizes.get(archive_id, 0) > 0))
                connection.create_function("has_group_latent", 1, lambda data: int(group_bytes(data) > 0))
            all_total = connection.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
            favorite_total = connection.execute("SELECT COUNT(*) FROM favorites").fetchone()[0]
            total = connection.execute("SELECT COUNT(*) " + joins + where, parameters).fetchone()[0]
            if before is not None:
                filters.append("seq < ?")
                parameters.append(before)
            page_where = " WHERE " + " AND ".join(filters) if filters else ""
            rows = connection.execute("SELECT entries.*, videos, seeds, merged_history.data AS merge_data, favorites.entry_id IS NOT NULL AS favorite, "
                                      "archive_id, CASE WHEN original_id <> entries.id THEN original_id END AS original_id, latent_history.settings AS replay_settings, sampling_history.settings AS sampling_settings " + joins + page_where + " ORDER BY seq DESC LIMIT ?", parameters + [limit + 1]).fetchall()
        entries = [dict(row) for row in rows[:limit]]
        for entry in entries:
            entry["videos"] = json.loads(entry["videos"] or "[]")
            entry["seeds"] = json.loads(entry["seeds"] or "[]")
            entry["favorite"] = bool(entry["favorite"])
            merge_data = entry.pop("merge_data")
            entry["merged"] = bool(merge_data)
            entry["latent_bytes"] = group_bytes(merge_data) if merge_data else sizes.get(entry["archive_id"], 0)
            entry["replay_settings"] = json.loads(entry["replay_settings"] or "null")
            entry["sampling_settings"] = json.loads(entry["sampling_settings"] or "null")
        return {"entries": entries, "total": total, "has_more": len(rows) > limit,
                "next_before": entries[-1]["seq"] if len(rows) > limit else None,
                "latent_total_bytes": sum(sizes.values()), "all_total": all_total, "favorite_total": favorite_total, "clearable_total": all_total - favorite_total}

    def set_favorite(self, entry_id: str, favorite: bool) -> dict:
        if not isinstance(entry_id, str) or not entry_id or len(entry_id) > 128 or not isinstance(favorite, bool):
            raise ValueError("收藏参数无效")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if not connection.execute("SELECT 1 FROM entries WHERE id=?", (entry_id,)).fetchone():
                raise FileNotFoundError("历史记录已删除，请刷新")
            if favorite:
                connection.execute("INSERT INTO favorites VALUES (?) ON CONFLICT(entry_id) DO NOTHING", (entry_id,))
            else:
                connection.execute("DELETE FROM favorites WHERE entry_id=?", (entry_id,))
        return {"id": entry_id, "favorite": favorite}

    def thumbnail(self, entry_id: str, branch: str, output_directory: Path) -> bytes:
        """Decode a small JPEG from a recorded standalone video, using CPU only."""
        if branch not in {"first", "second"}:
            raise FileNotFoundError("视频预览不存在")
        with self._connect() as connection:
            row = connection.execute("SELECT videos FROM entry_details WHERE entry_id=?", (entry_id,)).fetchone()
        video = next((item for item in json.loads(row[0]) if item["branch"] == branch), None) if row else None
        if not video:
            raise FileNotFoundError("视频预览不存在")
        root = Path(output_directory).resolve()
        path = (root / video["subfolder"] / video["filename"]).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in VIDEO_EXTENSIONS:
            raise FileNotFoundError("视频文件已移动或删除")
        import av

        with av.open(str(path)) as container:
            stream = container.streams.video[0]
            stream.codec_context.thread_count = 1
            frame = next(container.decode(stream))
            image = frame.to_image().convert("RGB")
        image.thumbnail((320, 180))
        result = BytesIO()
        image.save(result, format="JPEG", quality=80)
        return result.getvalue()

    def delete_entries(self, ids: list[str]) -> int:
        if not isinstance(ids, list) or not ids or len(ids) > 10000 or any(not isinstance(value, str) or len(value) > 128 for value in ids):
            raise ValueError("请选择有效历史记录")
        unique_ids = list(dict.fromkeys(ids))
        with self._connect() as connection:
            deleted = 0
            for offset in range(0, len(unique_ids), 500):
                chunk = unique_ids[offset:offset + 500]
                deleted += connection.execute(f"DELETE FROM entries WHERE id IN ({','.join('?' for _ in chunk)})", chunk).rowcount
            return deleted

    def clear(self) -> int:
        with self._connect() as connection:
            deleted = connection.execute("DELETE FROM entries WHERE NOT EXISTS (SELECT 1 FROM favorites WHERE favorites.entry_id=entries.id)").rowcount
            connection.execute("DELETE FROM pending")
            return deleted


def install_completion_hook(queue, store: GenerationHistoryStore):
    if getattr(queue, "_h3_v116_history_hook", False):
        return
    original = queue.task_done

    @wraps(original)
    def task_done(item_id, history_result, *args, **kwargs):
        status = kwargs.get("status", args[0] if args else None)
        queued = None
        if status and status.completed and status.status_str == "success":
            with queue.mutex:
                candidate = queue.currently_running.get(item_id)
                if candidate and any(node.get("class_type") == "gosick_233_MiniMaxH3EasyV116" for node in candidate[2].values()):
                    queued = candidate
        if queued:
            try:
                store.record_completed(queued[1], queued[2], history_result.get("outputs", {}))
            except Exception:
                logging.exception("[H3 v1.16] Video completed, but generation history could not be saved")
        return original(item_id, history_result, *args, **kwargs)

    queue.task_done = task_done
    queue._h3_v116_history_hook = True
