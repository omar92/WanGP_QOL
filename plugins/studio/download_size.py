"""Best-effort, fingerprint-cached download estimates for WanGP Studio."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, urlparse

import requests
from huggingface_hub import constants

from shared import model_dropdowns
from shared.utils.download import _download_relpath

_slots = threading.BoundedSemaphore(4)
_CACHE_VERSION = 1


class DownloadSizeCache:
    """Thread-safe persistent cache mapping remote URLs and target fingerprints to byte sizes."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self._lock = threading.Lock()
        self._urls: dict[str, int] = {}
        self._targets: dict[str, dict[str, object]] = {}
        self._trees: dict[str, list[list[object]]] = {}
        self._dirty = False
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict) or data.get("version") != _CACHE_VERSION:
            return
        urls = data.get("urls")
        if isinstance(urls, dict):
            for url, size in urls.items():
                if isinstance(url, str) and isinstance(size, int) and size > 0:
                    self._urls[url] = size
        targets = data.get("targets")
        if isinstance(targets, dict):
            for key, entry in targets.items():
                if (
                    isinstance(key, str)
                    and isinstance(entry, dict)
                    and isinstance(entry.get("fingerprint"), str)
                    and isinstance(entry.get("bytes"), int)
                    and entry["bytes"] > 0
                ):
                    self._targets[key] = {
                        "fingerprint": entry["fingerprint"],
                        "bytes": entry["bytes"],
                        "url_count": int(entry.get("url_count") or 0),
                        "updated_at": int(entry.get("updated_at") or 0),
                    }
        trees = data.get("trees")
        if isinstance(trees, dict):
            for key, items in trees.items():
                if isinstance(key, str) and isinstance(items, list):
                    valid = [
                        [row[0], int(row[1])]
                        for row in items
                        if isinstance(row, (list, tuple))
                        and len(row) == 2
                        and isinstance(row[0], str)
                        and isinstance(row[1], int)
                        and row[1] > 0
                    ]
                    if valid:
                        self._trees[key] = valid

    def get_url(self, url: str) -> int | None:
        with self._lock:
            return self._urls.get(url)

    def set_url(self, url: str, size: int) -> None:
        if not isinstance(size, int) or size <= 0:
            return
        with self._lock:
            if self._urls.get(url) != size:
                self._urls[url] = size
                self._dirty = True

    def has_target(self, key: str) -> bool:
        with self._lock:
            return key in self._targets

    def get_target(self, key: str, fingerprint: str) -> int | None:
        with self._lock:
            entry = self._targets.get(key)
            if entry and entry.get("fingerprint") == fingerprint:
                return int(entry["bytes"])
            return None

    def set_target(self, key: str, fingerprint: str, total_bytes: int, url_count: int) -> None:
        if total_bytes <= 0:
            return
        with self._lock:
            prev = self._targets.get(key)
            if prev and prev.get("fingerprint") == fingerprint and prev.get("bytes") == total_bytes:
                return
            self._targets[key] = {
                "fingerprint": fingerprint,
                "bytes": int(total_bytes),
                "url_count": int(url_count),
                "updated_at": int(time.time()),
            }
            self._dirty = True

    def delete_target(self, key: str) -> bool:
        with self._lock:
            if key in self._targets:
                del self._targets[key]
                self._dirty = True
                return True
            return False

    def get_tree(self, repo_id: str, source: str) -> list[tuple[str, int]] | None:
        tree_key = f"{repo_id}:{source}"
        with self._lock:
            items = self._trees.get(tree_key)
            if not items:
                return None
            return [(str(row[0]), int(row[1])) for row in items]

    def set_tree(self, repo_id: str, source: str, entries: list[tuple[str, int]]) -> None:
        if not entries:
            return
        tree_key = f"{repo_id}:{source}"
        payload = [[url, int(size)] for url, size in entries if size > 0]
        if not payload:
            return
        with self._lock:
            self._trees[tree_key] = payload
            for url, size in payload:
                self._urls[url] = size
            self._dirty = True

    def flush(self) -> None:
        if self.path is None:
            return
        with self._lock:
            if not self._dirty:
                return
            snapshot = {
                "version": _CACHE_VERSION,
                "urls": dict(self._urls),
                "targets": dict(self._targets),
                "trees": dict(self._trees),
            }
            self._dirty = False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex[:8]}.tmp")
            tmp.write_text(json.dumps(snapshot, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            with self._lock:
                self._dirty = True

    def clear(self) -> None:
        with self._lock:
            self._urls.clear()
            self._targets.clear()
            self._trees.clear()
            self._dirty = False
        if self.path is not None:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass


def _is_hf_resolve_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.netloc.lower().endswith("huggingface.co") and "/resolve/" in parsed.path


@lru_cache(maxsize=2048)
def _file_size(url):
    # Failures raise so they are never cached.
    if _is_hf_resolve_url(url):
        with requests.head(url, allow_redirects=False, timeout=(4, 6),
                           headers={"Accept-Encoding": "identity"}) as response:
            if 300 <= response.status_code < 400:
                linked = int(response.headers.get("X-Linked-Size") or 0)
                if linked > 0:
                    return linked
            elif response.status_code == 200:
                size = int(response.headers.get("Content-Length") or 0)
                if size > 0:
                    return size
    with requests.head(url, allow_redirects=True, timeout=(4, 6),
                       headers={"Accept-Encoding": "identity"}) as response:
        if response.status_code != 200:
            raise ValueError("Metadata unavailable")
        size = int(response.headers.get("Content-Length") or 0)
        if size <= 0:
            raise ValueError("Unknown file size")
        return size


def clear_caches() -> None:
    _file_size.cache_clear()


def _repo_tree_urls(
    repo_id: str,
    source: str,
    *,
    cache: DownloadSizeCache | None = None,
    cache_only: bool = False,
) -> list[str]:
    if cache is not None:
        cached = cache.get_tree(repo_id, source)
        if cached is not None:
            for url, size in cached:
                cache.set_url(url, size)
            return [url for url, _ in cached]
    if cache_only or constants.HF_HUB_OFFLINE or not repo_id:
        raise ValueError("Unlisted repository folder")
    clean_source = "/".join(part for part in (source or "").split("/") if part)
    suffix = f"/{quote(clean_source)}" if clean_source else ""
    api_url = f"{constants.ENDPOINT}/api/models/{repo_id}/tree/main{suffix}"
    response = requests.get(api_url, params={"recursive": "true"}, timeout=(4, 8))
    if response.status_code != 200:
        raise ValueError("Unlisted repository folder")
    items = response.json()
    if not isinstance(items, list):
        raise ValueError("Unlisted repository folder")
    entries: list[tuple[str, int]] = []
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "file":
            continue
        item_path = str(item.get("path") or "").lstrip("/")
        size = int(item.get("size") or 0)
        if item_path and size > 0:
            url = f"{constants.ENDPOINT}/{repo_id}/resolve/main/{quote(item_path)}"
            entries.append((url, size))
    if not entries:
        raise ValueError("Unlisted repository folder")
    if cache is not None:
        cache.set_tree(repo_id, source, entries)
    return [url for url, _ in entries]


def _repo_missing_urls(
    locate_file_fn,
    locate_folder_fn,
    repos,
    *,
    cache: DownloadSizeCache | None = None,
    cache_only: bool = False,
):
    repo_list = repos if isinstance(repos, list) else ([repos] if repos else [])
    for repo in repo_list:
        if not isinstance(repo, dict):
            continue
        repo_id = repo.get("repoId") or ""
        sources = repo.get("sourceFolderList") or []
        targets = repo.get("targetFolderList") or [None] * len(sources)
        file_groups = repo.get("fileList") or []
        for source, target, files in zip(sources, targets, file_groups, strict=True):
            file_list = files if isinstance(files, (list, tuple)) else ([files] if files else [])
            if not file_list:
                folder = os.path.join(target or "", source)
                if locate_folder_fn is None or locate_folder_fn(folder) is None:
                    yield from _repo_tree_urls(repo_id, source, cache=cache, cache_only=cache_only)
                continue
            for name in file_list:
                if locate_file_fn(_download_relpath(source, name, target)) is None:
                    path = quote("/".join(filter(None, (source, name))))
                    yield f"{constants.ENDPOINT}/{repo_id}/resolve/main/{path}"


def _missing_urls(host, model_type, definition, *, cache: DownloadSizeCache | None = None, cache_only: bool = False):
    deps = host._get_dropdown_deps()
    for entry in model_dropdowns.get_missing_core_file_entries_for_status(deps, model_type):
        yield entry["filename"]

    directory = deps.get_lora_dir(model_type)
    for key in ("preload_URLs", "VAE_URLs", "loras"):
        urls = (definition.get(key) if key == "VAE_URLs" else
                deps.get_model_recursive_prop(model_type, key, return_list=True))
        for url in ([urls] if isinstance(urls, str) else urls or []):
            if not url:
                continue
            if key == "loras":
                missing = not os.path.isfile(deps.get_lora_local_path(directory, url))
            else:
                missing = deps.get_local_model_filename(url, lora_dir=directory) is None
            if missing:
                yield url

    base = host.get_base_model_type(model_type)
    handler = host.model_types_handlers[base]
    repos = handler.query_model_files(lambda url: [url.split("/")[-1]] if url else [], base, definition)
    yield from _repo_missing_urls(
        lambda rel: host.fl.locate_file(rel, error_if_none=False),
        lambda folder: host.fl.locate_folder(folder, error_if_none=False),
        repos,
        cache=cache,
        cache_only=cache_only,
    )


def _packages_missing_urls(packages, locate_file_fn, locate_folder_fn=None, *, cache: DownloadSizeCache | None = None, cache_only: bool = False):
    yield from _repo_missing_urls(
        locate_file_fn,
        locate_folder_fn,
        packages,
        cache=cache,
        cache_only=cache_only,
    )


def soundtrack_missing_urls(method: str, *, cache: DownloadSizeCache | None = None, cache_only: bool = False) -> list[str]:
    from postprocessing import audio_processors
    from shared.utils import files_locator

    handler = audio_processors.find_processor(method)
    if handler is None or not handler.enabled():
        return []
    packages = getattr(handler, "query_download_defs", lambda: [])() or []
    return list(dict.fromkeys(_packages_missing_urls(
        packages,
        lambda rel: files_locator.locate_file(rel, error_if_none=False),
        lambda folder: files_locator.locate_folder(folder, error_if_none=False),
        cache=cache,
        cache_only=cache_only,
    )))


def _upscaler_exists(root: Path, files_locator, rel: str) -> bool:
    if files_locator.locate_file(rel, error_if_none=False) is not None:
        return True
    name = Path(rel).name
    if not name:
        return False
    search_dirs = [root / "ckpts", root / "models"]
    return any((d / name).is_file() or any(d.rglob(name)) for d in search_dirs if d.is_dir())


def postprocess_missing_urls(
    label: str,
    *,
    process_id: str = "",
    process_type: str = "",
    cache: DownloadSizeCache | None = None,
    cache_only: bool = False,
) -> list[str]:
    from postprocessing import audio_processors, spatial_upsamplers, temporal_upsamplers
    from shared.utils import files_locator

    if process_type in ("voice_replacement", "audio_edit", "soundtrack") and process_id:
        handler = audio_processors.find_processor(process_id)
        if handler is None:
            return []
        packages = getattr(handler, "query_download_defs", lambda: [])() or []
        return list(dict.fromkeys(_packages_missing_urls(
            packages,
            lambda rel: files_locator.locate_file(rel, error_if_none=False),
            lambda folder: files_locator.locate_folder(folder, error_if_none=False),
            cache=cache,
            cache_only=cache_only,
        )))

    wanted = label.strip().casefold()
    if not wanted or wanted == "lanczos":
        return []

    handlers = []
    for module, kind in ((spatial_upsamplers, "spatial"), (temporal_upsamplers, "temporal")):
        fn = getattr(module, "upsampler_handlers", None)
        if fn:
            handlers += list(fn(getattr(module, "UPSAMPLER_TYPE_POSTPROCESSING", kind), True))

    matched_entries = []
    for handler in handlers:
        inventory_fn = getattr(handler, "query_checkpoint_inventory", None)
        if not inventory_fn:
            continue
        for entry in inventory_fn() or []:
            name = str(entry.get("name") or "").strip().casefold()
            variant = str(entry.get("variant") or "").casefold()
            if not name:
                continue
            if "pid upsampler" in name:
                if not variant or variant not in wanted or name != wanted.replace(variant, "").replace("  ", " "):
                    continue
            elif name not in wanted:
                continue
            if variant and variant not in wanted and "seedvr2" in wanted:
                continue
            defs = entry.get("download_defs") or []
            if defs:
                matched_entries.append(defs)

    if not matched_entries:
        return []

    root = Path(__file__).resolve().parents[2]
    candidates: list[list[str]] = []
    for defs in matched_entries:
        try:
            entry_missing = list(dict.fromkeys(_packages_missing_urls(
                defs,
                lambda rel: True if _upscaler_exists(root, files_locator, rel) else None,
                lambda folder: files_locator.locate_folder(folder, error_if_none=False),
                cache=cache,
                cache_only=cache_only,
            )))
        except ValueError:
            continue
        if not entry_missing:
            return []
        candidates.append(entry_missing)
    return candidates[0] if candidates else []


def _url_fingerprint(urls: list[str]) -> str:
    payload = "\n".join(sorted(urls)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def estimate_urls_bytes(
    target_key: str,
    urls: list[str],
    *,
    cache: DownloadSizeCache | None = None,
    cache_only: bool = False,
) -> int | None:
    unique = list(dict.fromkeys(u for u in urls if u))
    if not unique:
        if cache is not None and cache.delete_target(target_key) and not cache_only:
            cache.flush()
        return None
    if any(not str(url).startswith(("https://", "http://")) for url in unique):
        return None

    fingerprint = _url_fingerprint(unique)
    if cache is not None:
        cached_total = cache.get_target(target_key, fingerprint)
        if cached_total is not None:
            return cached_total

    if cache_only:
        if cache is not None:
            cache.delete_target(target_key)
        return None

    known_total = 0
    uncached: list[str] = []
    for url in unique:
        size = cache.get_url(url) if cache is not None else None
        if size is not None:
            known_total += size
        else:
            uncached.append(url)

    if not uncached:
        if cache is not None:
            cache.set_target(target_key, fingerprint, known_total, len(unique))
            cache.flush()
        return known_total or None

    if constants.HF_HUB_OFFLINE:
        return None

    if not _slots.acquire(timeout=2.0):
        return None
    try:
        deadline = time.monotonic() + 25
        fetched_total = 0
        if len(uncached) <= 2:
            for url in uncached:
                if time.monotonic() >= deadline:
                    return None
                size = _file_size(url)
                fetched_total += size
                if cache is not None:
                    cache.set_url(url, size)
        else:
            with ThreadPoolExecutor(max_workers=min(6, len(uncached))) as pool:
                futures = {pool.submit(_file_size, url): url for url in uncached}
                for future in as_completed(futures, timeout=max(1.0, deadline - time.monotonic())):
                    url = futures[future]
                    size = future.result()
                    fetched_total += size
                    if cache is not None:
                        cache.set_url(url, size)
        total = known_total + fetched_total
        if cache is not None and total > 0:
            cache.set_target(target_key, fingerprint, total, len(unique))
            cache.flush()
        return total or None
    except Exception:
        if cache is not None:
            cache.flush()
        raise
    finally:
        _slots.release()


def remaining_bytes(
    host,
    model_type: str,
    *,
    cache: DownloadSizeCache | None = None,
    cache_only: bool = False,
) -> int | None:
    definition = host.get_model_def(model_type)
    if not definition:
        return None
    try:
        urls = list(dict.fromkeys(_missing_urls(host, model_type, definition, cache=cache, cache_only=cache_only)))
    except ValueError:
        return None
    return estimate_urls_bytes(f"model:{model_type}", urls, cache=cache, cache_only=cache_only)


def remaining_soundtrack_bytes(
    method: str,
    model_type: str,
    *,
    cache: DownloadSizeCache | None = None,
    cache_only: bool = False,
) -> int | None:
    try:
        urls = soundtrack_missing_urls(method, cache=cache, cache_only=cache_only)
    except ValueError:
        return None
    return estimate_urls_bytes(f"model:{model_type}", urls, cache=cache, cache_only=cache_only)


def remaining_postprocess_bytes(
    kind: str,
    process_id: str,
    label: str,
    *,
    process_type: str = "",
    cache: DownloadSizeCache | None = None,
    cache_only: bool = False,
) -> int | None:
    try:
        urls = postprocess_missing_urls(
            label,
            process_id=process_id,
            process_type=process_type,
            cache=cache,
            cache_only=cache_only,
        )
    except ValueError:
        return None
    return estimate_urls_bytes(f"postprocess:{kind}:{process_id}", urls, cache=cache, cache_only=cache_only)


def remaining_preset_bytes(
    model_type: str,
    preset_id: str,
    urls: list[str],
    *,
    cache: DownloadSizeCache | None = None,
    cache_only: bool = False,
) -> int | None:
    clean = [str(u) for u in urls if isinstance(u, str) and u.startswith(("https://", "http://"))]
    return estimate_urls_bytes(f"preset:{model_type}:{preset_id}", clean, cache=cache, cache_only=cache_only)
