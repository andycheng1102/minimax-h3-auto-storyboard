"""Persistent history of completed v1.14 video generation, never AI prompt jobs."""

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


VIDEO_EXTENSIONS = {".mp4", ".webm", ".mkv", ".mov", ".avi"}
FIRST_SAVER = "gosick_233_MiniMaxH3ConditionalFirstPassSaveVideo"
SECOND_SAVERS = {"gosick_233_ConditionalSecondPassSaveV114", "gosick_233_MiniMaxH3ConditionalSaveVideo"}


def _standalone_videos(graph: dict, outputs: dict, easy_id: str, second_enabled: bool) -> list[dict]:
    videos = []
    for saver_id, output in outputs.items():
        node = graph.get(str(saver_id), {})
        inputs = node.get("inputs", {})
        if node.get("class_type") == FIRST_SAVER and inputs.get("二采时保存一采", False) is not False:
            branch = "first"
        elif node.get("class_type") in SECOND_SAVERS and second_enabled and inputs.get("开启保存二采", True) is not False and inputs.get("second_pass_enabled", True) is not False:
            branch = "second"
        else:
            continue
        if not _depends_on(graph, str(saver_id), easy_id):
            continue
        for key in ("images", "videos", "gifs"):
            for item in output.get(key) or []:
                if not isinstance(item, dict) or item.get("type") != "output":
                    continue
                filename = str(item.get("filename", ""))
                if Path(filename).suffix.lower() not in VIDEO_EXTENSIONS:
                    continue
                # Only one standalone result per sampling branch is shown.
                if any(video["branch"] == branch for video in videos):
                    continue
                videos.append(dict(branch=branch, filename=filename,
                                   subfolder=str(item.get("subfolder") or ""), type="output"))
    return sorted(videos, key=lambda video: video["branch"])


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


class GenerationHistoryStore:
    def __init__(self, path: Path):
        self.path = Path(path)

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
            if node.get("class_type") != "gosick_233_MiniMaxH3EasyV114":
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
            chain_id = str(config.get("chain_id") or "")
            index = max(1, min(128, int(config.get("index") or 1)))
            total = max(index, min(128, int(config.get("total") or 1)))
            has_video = any(_depends_on(graph, saver, str(node_id)) for saver in video_nodes)
            merging = (config.get("enabled")
                       and (config.get("merge_first_enabled") or (inputs.get("second_pass_enabled") and config.get("merge_second_enabled")))
                       and any(item.get("class_type") == "gosick_233_SaveChainV114" and _depends_on(graph, str(saver), str(node_id))
                               for saver, item in graph.items()))
            if not has_video and not (merging and chain_id and index < total):
                continue
            record = dict(id=uuid.uuid4().hex, job_id=f"{prompt_id}:{node_id}", segment_index=index,
                          segment_count=total, created_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                          prompt=prompt, seconds=seconds, mode=str(inputs.get("mode") or ""),
                          videos=_standalone_videos(graph, outputs, str(node_id), bool(inputs.get("second_pass_enabled"))),
                          seeds=_sampling_seeds(graph, str(node_id), bool(inputs.get("second_pass_enabled")), config))
            with self._connect() as connection:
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
                    added += self._insert(connection, records + [record])
        return added

    def list_entries(self, limit: int = 50, before: int | None = None,
                     search: str = "", favorites_only: bool = False) -> dict:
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
        joins = "FROM entries LEFT JOIN entry_details ON entries.id=entry_details.entry_id LEFT JOIN favorites ON entries.id=favorites.entry_id"
        where = " WHERE " + " AND ".join(filters) if filters else ""
        with self._connect() as connection:
            all_total = connection.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
            favorite_total = connection.execute("SELECT COUNT(*) FROM favorites").fetchone()[0]
            total = connection.execute("SELECT COUNT(*) " + joins + where, parameters).fetchone()[0]
            if before is not None:
                filters.append("seq < ?")
                parameters.append(before)
            page_where = " WHERE " + " AND ".join(filters) if filters else ""
            rows = connection.execute("SELECT entries.*, videos, seeds, favorites.entry_id IS NOT NULL AS favorite "
                                      + joins + page_where + " ORDER BY seq DESC LIMIT ?", parameters + [limit + 1]).fetchall()
        entries = [dict(row) for row in rows[:limit]]
        for entry in entries:
            entry["videos"] = json.loads(entry["videos"] or "[]")
            entry["seeds"] = json.loads(entry["seeds"] or "[]")
            entry["favorite"] = bool(entry["favorite"])
        return {"entries": entries, "total": total, "has_more": len(rows) > limit,
                "next_before": entries[-1]["seq"] if len(rows) > limit else None,
                "all_total": all_total, "favorite_total": favorite_total, "clearable_total": all_total - favorite_total}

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
    if getattr(queue, "_h3_v114_history_hook", False):
        return
    original = queue.task_done

    @wraps(original)
    def task_done(item_id, history_result, *args, **kwargs):
        status = kwargs.get("status", args[0] if args else None)
        queued = None
        if status and status.completed and status.status_str == "success":
            with queue.mutex:
                candidate = queue.currently_running.get(item_id)
                if candidate and any(node.get("class_type") == "gosick_233_MiniMaxH3EasyV114" for node in candidate[2].values()):
                    queued = candidate
        result = original(item_id, history_result, *args, **kwargs)
        if queued:
            try:
                store.record_completed(queued[1], queued[2], history_result.get("outputs", {}))
            except Exception:
                logging.exception("[H3 v1.14] Video completed, but generation history could not be saved")
        return result

    queue.task_done = task_done
    queue._h3_v114_history_hook = True
