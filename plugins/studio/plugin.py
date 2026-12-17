# Copyright (c) 2026 WanGP_QOL - part of WanGP, WanGP Community License 2.0 (see LICENSE.txt)
"""WanGP Studio: task-first modern media generator web app (/studio/)."""
from __future__ import annotations

import json
import threading
from pathlib import Path

import gradio as gr

from shared.utils.plugins import WAN2GPPlugin

PlugIn_Name = "Studio Dev"
PlugIn_Id = "StudioDev"
WEB_PATH = "/studio-dev"


class StudioPlugin(WAN2GPPlugin):
    def __init__(self):
        super().__init__()
        self.name = PlugIn_Name
        # Single source of truth: plugin_info.json (bumped per AGENTS.md).
        try:
            self.version = str(json.loads(Path(__file__).with_name("plugin_info.json").read_text(encoding="utf-8"))["version"])
        except Exception:
            self.version = "0.0.0"
        self.description = "Task-first media generator for video, image, audio, speech, and 3D."
        self._service = None
        self._lock = threading.Lock()

    def setup_ui(self):
        # Only the globals service.py actually uses. (plugin.deepy is a
        # property on the WAN2GPPlugin base class, not a requested global.)
        for name in (
            "server_config",
            "get_model_def",
            "enhance_prompt",
            "get_prompt_enhancer_choices",
            "exec_prompt_enhancer_engine",
        ):
            self.request_global(name)
        self.add_tab(tab_id=PlugIn_Id, label=PlugIn_Name, component_constructor=self.create_ui, position=1)
        self.register_web_app(WEB_PATH, self.create_web_app)

    @property
    def service(self):
        with self._lock:
            if self._service is None:
                from .service import StudioService
                self._service = StudioService(self)
            return self._service

    def create_web_app(self):
        from .api import create_app
        return create_app(self.service)

    def create_ui(self):
        gr.HTML(
            f"""<div class="wangp-addon-web-view">
  <iframe data-src=".{WEB_PATH}/?embedded=1" title="Studio" allow="fullscreen; clipboard-write" style="width:100%;height:calc(100vh - 150px);min-height:640px;border:0;background:#0b0d12"></iframe>
</div>
""",
            padding=False,
        )
