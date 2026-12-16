"""Best-effort download estimates for the Studio model picker."""
import os
import threading
import time
from functools import lru_cache
from urllib.parse import quote

import requests
from huggingface_hub import constants

from shared import model_dropdowns
from shared.utils.download import _download_relpath

_slots = threading.BoundedSemaphore(2)


@lru_cache(maxsize=2048)
def _file_size(url):
    # requests preserves HEAD on redirects. Failures raise so they are never cached.
    with requests.head(url, allow_redirects=True, timeout=(2, 3),
                       headers={"Accept-Encoding": "identity"}) as response:
        if response.status_code != 200:
            raise ValueError("Metadata unavailable")
        size = int(response.headers.get("Content-Length") or 0)
        if size <= 0:
            raise ValueError("Unknown file size")
        return size


def _missing_urls(host, model_type, definition):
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
    for repo in repos if isinstance(repos, list) else [repos]:
        sources = repo["sourceFolderList"]
        targets = repo.get("targetFolderList") or [None] * len(sources)
        for source, target, files in zip(sources, targets, repo["fileList"], strict=True):
            if not files:
                folder = os.path.join(target or "", source)
                if host.fl.locate_folder(folder, error_if_none=False) is None:
                    raise ValueError("Unlisted repository folder")
                continue
            for name in files:
                if host.fl.locate_file(_download_relpath(source, name, target), error_if_none=False) is None:
                    path = quote("/".join(filter(None, (source, name))))
                    yield f"{constants.ENDPOINT}/{repo['repoId']}/resolve/main/{path}"


def remaining_bytes(host, model_type):
    if constants.HF_HUB_OFFLINE or not _slots.acquire(blocking=False):
        return None
    try:
        definition = host.get_model_def(model_type)
        if not definition:
            return None
        deadline = time.monotonic() + 10
        total = 0
        for url in dict.fromkeys(_missing_urls(host, model_type, definition)):
            if not url.startswith(("https://", "http://")) or time.monotonic() >= deadline:
                return None
            total += _file_size(url)
        return total or None
    finally:
        _slots.release()
