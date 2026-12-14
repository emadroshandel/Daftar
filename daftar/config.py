"""Configuration loading (TOML) with sensible defaults."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass
class STTConfig:
    engine: str = "faster-whisper"
    model: str = "large-v3"
    device: str = "cuda"
    compute_type: str = "float16"
    beam_size: int = 5
    vad: bool = True
    vocabulary: list[str] = field(default_factory=list)


@dataclass
class LLMConfig:
    backend: str = "ollama"
    base_url: str = "http://localhost:11434"
    model: str = "qwen3.6:27b"
    api_key: str = ""
    temperature: float = 0.2
    num_ctx: int = 16384
    keep_alive: str = "15m"
    timeout_s: float = 600


@dataclass
class OutputConfig:
    timezone: str = ""
    release_language: str = "en"
    summary_language: str = "same"
    diary_translation: str = ""


@dataclass
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8765


@dataclass
class Project:
    name: str
    aliases: list[str] = field(default_factory=list)


@dataclass
class Config:
    data_dir: Path = Path("~/daftar-data").expanduser()
    stt: STTConfig = field(default_factory=STTConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    projects: list[Project] = field(default_factory=list)
    source: Path | None = None

    @property
    def tz(self) -> tzinfo | None:
        return ZoneInfo(self.output.timezone) if self.output.timezone else None

    def now(self) -> datetime:
        return datetime.now(self.tz).astimezone(self.tz) if self.tz else datetime.now().astimezone()


def _fill(dc, data: dict):
    for k, v in (data or {}).items():
        if hasattr(dc, k):
            setattr(dc, k, v)
    return dc


def candidate_paths() -> list[Path]:
    paths = []
    if os.environ.get("DAFTAR_CONFIG"):
        paths.append(Path(os.environ["DAFTAR_CONFIG"]).expanduser())
    paths.append(Path.cwd() / "config.toml")
    paths.append(Path(__file__).resolve().parent.parent / "config.toml")
    paths.append(Path("~/.config/daftar/config.toml").expanduser())
    return paths


def load_config(path: str | Path | None = None) -> Config:
    cfg = Config()
    paths = [Path(path).expanduser()] if path else candidate_paths()
    for p in paths:
        if p.is_file():
            with open(p, "rb") as f:
                raw = tomllib.load(f)
            cfg.source = p
            if "paths" in raw and "data_dir" in raw["paths"]:
                cfg.data_dir = Path(raw["paths"]["data_dir"]).expanduser()
            _fill(cfg.stt, raw.get("stt"))
            _fill(cfg.llm, raw.get("llm"))
            _fill(cfg.output, raw.get("output"))
            _fill(cfg.server, raw.get("server"))
            cfg.projects = [
                Project(name=p_["name"], aliases=list(p_.get("aliases", [])))
                for p_ in raw.get("projects", [])
                if p_.get("name")
            ]
            break
    if os.environ.get("DAFTAR_DATA_DIR"):
        cfg.data_dir = Path(os.environ["DAFTAR_DATA_DIR"]).expanduser()
    return cfg
