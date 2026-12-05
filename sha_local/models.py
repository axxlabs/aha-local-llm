# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""Which model sha uses: one choice for the whole household, made in the app's Settings (SPEC §3.2).

The model server runs in router mode with one model loaded at a time (`--models-max 1`); a request naming
another preset of `models.ini` makes it swap. The choice is kept encrypted in the data folder, and a model is
offered only when the model server lists it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import httpx

from .config import RENAMED
from .vault import Vault

log = logging.getLogger("sha.models")

FILE = "model.json"


@dataclass(frozen=True)
class Model:
    name: str
    note: str


# In the order the app shows them; the ids are the presets of deploy/models.ini (SPEC §3.2).
# Each named after its model file.
MODELS: dict[str, Model] = {
    "qwen3.8-27b": Model("Qwen3.8-27B-UD-IQ3_S", "Dense, all 27B used per token. Most capable. Needs 16 GB VRAM."),
    "qwen3.6-35b": Model(
        "Qwen3.6-35B-A3B-UD-Q4_K_XL",
        "Mixture of experts, 3B active per token. Fits from 12 GB VRAM + 16 GB RAM up; experts that don't fit run from"
        " RAM.",
    ),
    "qwen3.6-35b-8gb": Model(
        "Qwen3.6-35B-A3B-UD-IQ3_XXS",
        "Smaller quant of the same model. Fits from 8 GB VRAM + 16 GB RAM up; experts that don't fit run from RAM.",
    ),
}


class ModelChoice:
    def __init__(self, vault: Vault, data_dir: Path, llm, default: str) -> None:
        self.vault = vault
        self.path = data_dir / FILE
        self.llm = llm
        saved = vault.read_json(self.path, None) if self.path.exists() else None
        chosen = saved.get("model") if isinstance(saved, dict) else None
        chosen = RENAMED.get(chosen, chosen) if isinstance(chosen, str) else None
        self.llm.model = chosen if chosen in MODELS else default

    @property
    def current(self) -> str:
        return self.llm.model

    async def available(self) -> set[str]:
        """The models the model server lists (it lists the presets of models.ini)."""
        try:
            r = await self.llm.client.get(f"{self.llm.url}/models", timeout=10)
            return {m["id"] for m in r.json().get("data", []) if isinstance(m, dict) and "id" in m}
        except (httpx.HTTPError, ValueError, AttributeError):
            return set()

    async def listing(self) -> dict:
        ready = await self.available()
        choices = [{"id": k, "name": m.name, "note": m.note, "ready": k in ready} for k, m in MODELS.items()]
        return {"t": "model", "current": self.current, "choices": choices}

    async def set(self, model: str) -> bool:
        if model not in MODELS or model not in await self.available():
            return False
        if model != self.llm.model:
            self.llm.model = model
            if hasattr(self.llm, "forget_slots"):
                self.llm.forget_slots()
            self.vault.write_json(self.path, {"model": model})
            log.info("model set to %s", model)
        return True
