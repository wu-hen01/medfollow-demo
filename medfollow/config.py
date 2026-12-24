"""运行配置：SQLite 路径与可选的 OpenAI-compatible LLM。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT_DIR / "data" / "medfollow.db"


@dataclass
class Settings:
    db_path: Path = DEFAULT_DB_PATH
    openai_api_key: str = ""
    openai_base_url: str = ""
    openai_model: str = "gpt-4o-mini"

    @property
    def llm_configured(self) -> bool:
        return bool(self.openai_api_key.strip())


def load_dotenv_file(path: Optional[Path] = None) -> None:
    """极简 .env 读取：不覆盖已存在的系统环境变量。"""

    env_path = path or (ROOT_DIR / ".env")
    if not env_path.exists():
        return
    try:
        lines = env_path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key, value)


def load_settings() -> Settings:
    load_dotenv_file()
    raw_db = os.getenv("MEDFOLLOW_DB", "").strip()
    db_path = Path(raw_db) if raw_db else DEFAULT_DB_PATH
    if not db_path.is_absolute():
        db_path = (ROOT_DIR / db_path).resolve()
    api_key = (os.getenv("MEDFOLLOW_LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()
    base_url = (os.getenv("MEDFOLLOW_LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "").strip()
    model = (
        os.getenv("MEDFOLLOW_LLM_MODEL")
        or os.getenv("OPENAI_MODEL")
        or "gpt-4o-mini"
    ).strip()
    return Settings(
        db_path=db_path,
        openai_api_key=api_key,
        openai_base_url=base_url,
        openai_model=model,
    )
