"""وكيل تحليل الصور: يشغّل كل مفتاح موثّق ثم يدمج القراءات بنظرية دوبوا–براد."""

from __future__ import annotations

import asyncio

from app.modules.rag_imaging.evidence import fuse_readings
from app.modules.rag_imaging.providers import analyze_with_credential


# يشغّل النماذج الموثّقة على المعاينة نفسها ويعيد الدمج مع سجل كل مصدر.
async def analyze_study(credentials: list[dict], png_bytes: bytes, context: dict) -> dict:
    if not credentials:
        return {
            "status": "skipped",
            "reason": "no_verified_keys",
            "readings": [],
            "fusion": fuse_readings([]),
        }
    if not png_bytes:
        return {
            "status": "skipped",
            "reason": "no_preview",
            "readings": [],
            "fusion": fuse_readings([]),
        }

    tasks = [
        analyze_with_credential(
            item["provider"],
            item["api_key"],
            item.get("base_url"),
            item.get("model_name"),
            png_bytes,
            context,
        )
        for item in credentials
    ]
    readings = await asyncio.gather(*tasks)
    fusion = fuse_readings(list(readings))
    succeeded = [item for item in readings if item.get("ok")]
    status = "completed" if succeeded else "failed"
    return {
        "status": status,
        "reason": None if succeeded else "all_models_failed",
        "readings": list(readings),
        "fusion": fusion,
        "models_used": len(succeeded),
        "models_failed": len(readings) - len(succeeded),
    }
