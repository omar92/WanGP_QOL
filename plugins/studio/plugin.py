# Copyright (c) 2026 WanGP_QOL - part of WanGP, WanGP Community License 2.0 (see LICENSE.txt)
"""WanGP Studio: task-first modern media generator web app (/studio/)."""
from __future__ import annotations

import threading

import gradio as gr

from shared.utils.plugins import WAN2GPPlugin

PlugIn_Name = "Studio"
PlugIn_Id = "Studio"
WEB_PATH = "/studio"


class StudioPlugin(WAN2GPPlugin):
    def __init__(self):
        super().__init__()
        self.name = PlugIn_Name
        self.version = "0.1.0"
        self.description = "Task-first media generator for video, image, audio, speech, and 3D."
        self._service = None
        self._lock = threading.Lock()

    def setup_ui(self):
        for name in (
            "server_config",
            "args",
            "get_model_def",
            "get_model_handler",
            "get_base_model_type",
            "list_model_defs",
            "get_factory_settings",
            "get_lora_dir",
            "enhance_prompt",
            "get_prompt_enhancer_choices",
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
