from __future__ import annotations

import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "DocIntel AI"
    app_env: str = "production"
    api_key: str = ""
    max_upload_mb: int = 100
    upload_dir: str = "/tmp/docintel_uploads" if os.getenv("VERCEL") else "./data/uploads"

    # MongoDB Atlas / Local MongoDB (leave empty for local zero-config mongomock-motor)
    mongodb_uri: str = ""
    mongodb_db_name: str = "docintel_ai"

    # LLM Extraction settings (Groq primary; optional Gemini/OpenAI; automatic local fallback)
    llm_provider: str = "auto"  # auto | groq | gemini | openai | local
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_vision_model: str = "qwen/qwen3.8-27b"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    # Validation tolerances
    amount_tolerance: float = 0.02

    # Processing concurrency
    max_worker_concurrency: int = 4
    ocr_min_text_chars_per_page: int = 40
    max_pdf_pages_warning: int = 1500

    # CORS
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def upload_path(self) -> Path:
        # Vercel filesystem is read-only outside /tmp
        target = "/tmp/docintel_uploads" if self.is_vercel else self.upload_dir
        path = Path(target)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_vercel(self) -> bool:
        return bool(os.getenv("VERCEL"))


settings = Settings()
