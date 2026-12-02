from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from app.config import settings

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MongoDatabaseManager:
    """Manages async MongoDB connections (Motor for MongoDB Atlas, mongomock-motor for zero-config local/test)."""

    def __init__(self) -> None:
        self.client: Any = None
        self.db: AsyncIOMotorDatabase | Any = None
        self.is_mock: bool = False

    async def connect(self, uri: str | None = None, db_name: str | None = None, force_mock: bool = False) -> Any:
        target_uri = uri if uri is not None else settings.mongodb_uri
        target_db = db_name or settings.mongodb_db_name

        if force_mock or not target_uri:
            from mongomock_motor import AsyncMongoMockClient

            self.client = AsyncMongoMockClient()
            self.db = self.client[target_db]
            self.is_mock = True
            logger.info("Connected to mongomock-motor in-memory MongoDB (%s)", target_db)
        else:
            import certifi

            kwargs: dict[str, Any] = {
                "serverSelectionTimeoutMS": 5000,
                "maxPoolSize": 20,
            }
            if target_uri.startswith("mongodb+srv://") or "tls=true" in target_uri.lower():
                kwargs["tlsCAFile"] = certifi.where()
            self.client = AsyncIOMotorClient(target_uri, **kwargs)
            self.db = self.client[target_db]
            self.is_mock = False
            await self.client.admin.command("ping")
            logger.info("Connected to MongoDB Atlas/Server (%s) - ping OK", target_db)

        await self.ensure_indexes()
        return self.db

    async def ping(self) -> dict[str, Any]:
        import time

        if self.db is None:
            return {"connected": False, "mode": "disconnected", "error": "Database not initialized"}
        if self.is_mock:
            return {
                "connected": True,
                "mode": "mongodb_mock",
                "database": self.db.name,
                "latency_ms": 0.0,
            }
        t0 = time.perf_counter()
        try:
            await self.client.admin.command("ping")
            return {
                "connected": True,
                "mode": "mongodb_atlas",
                "database": self.db.name,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }
        except Exception as exc:
            return {
                "connected": False,
                "mode": "mongodb_atlas",
                "database": self.db.name,
                "error": str(exc),
            }

    async def ensure_indexes(self) -> None:
        if self.db is None:
            return
        try:
            # documents collection
            await self.db["documents"].create_index("id", unique=True)
            await self.db["documents"].create_index("status")
            await self.db["documents"].create_index("file_type")
            await self.db["documents"].create_index("sha256_hash")
            await self.db["documents"].create_index([("created_at", -1)])

            # document_pages collection
            await self.db["document_pages"].create_index([("document_id", 1), ("page_number", 1)])

            # extractions collection
            await self.db["extractions"].create_index("id", unique=True)
            await self.db["extractions"].create_index("document_id")
            await self.db["extractions"].create_index([("invoice_number", 1), ("supplier_name", 1)])
            await self.db["extractions"].create_index("needs_review")
            await self.db["extractions"].create_index("currency")
            await self.db["extractions"].create_index("total")

            # validation_issues collection
            await self.db["validation_issues"].create_index("document_id")
            await self.db["validation_issues"].create_index("extraction_id")
            await self.db["validation_issues"].create_index("rule_code")

            # processing_history collection
            await self.db["processing_history"].create_index([("document_id", 1), ("created_at", 1)])

            # cross_verifications collection
            await self.db["cross_verifications"].create_index("run_id")
            await self.db["cross_verifications"].create_index([("created_at", -1)])
        except Exception as exc:
            logger.warning("Index creation skipped or partial: %s", exc)

    async def close(self) -> None:
        if self.client is not None and not self.is_mock:
            self.client.close()
        self.client = None
        self.db = None

    def get_db(self) -> Any:
        if self.db is None:
            raise RuntimeError("MongoDB is not connected. Call connect() first.")
        return self.db


db_manager = MongoDatabaseManager()


async def get_db() -> Any:
    if db_manager.db is None:
        await db_manager.connect()
    return db_manager.get_db()
