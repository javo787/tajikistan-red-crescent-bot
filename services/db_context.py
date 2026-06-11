from motor.motor_asyncio import AsyncIOMotorClient
from config import MONGODB_URI
from datetime import datetime
from bson import ObjectId

client = AsyncIOMotorClient(MONGODB_URI)
db = client["jhat_bot"]


async def get_past_context(report_type: str) -> str:
    """Возвращает строку-контекст из прошлых отчётов для AI промпта."""
    cursor = db.reports.find(
        {"type": report_type},
        {"period_label": 1, "full_text": 1, "structured_data": 1, "date_created": 1}
    ).sort("date_created", -1).limit(3)

    reports = await cursor.to_list(length=3)

    if not reports:
        return "Ҳисоботҳои гузашта ёфт нашуданд."

    lines = []
    for r in reports:
        lines.append(
            f"--- {r.get('period_label', '')} ({r.get('date_created', '')[:10]}) ---\n"
            f"{r.get('full_text', '')[:800]}\n"
        )
    return "\n".join(lines)


async def save_report(data: dict):
    await db.reports.insert_one({
        "type":           data.get("report_type"),
        "period_label":   data.get("period_label"),
        "period_start":   data.get("period_start"),
        "period_end":     data.get("period_end"),
        "full_text":      _build_full_text(data),
        "structured_data": data.get("stats", {}),
        "date_created":   datetime.utcnow().isoformat(),
        "addressee":      data.get("addressee_name"),
        "signatory":      data.get("signatory_name"),
        "raw_data":       data,
    })


async def get_recent_reports(limit: int = 5):
    cursor = db.reports.find(
        {},
        {"period_label": 1, "type": 1, "date_created": 1}
    ).sort("date_created", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def get_report_by_id(report_id: str):
    return await db.reports.find_one({"_id": ObjectId(report_id)})


def _build_full_text(data: dict) -> str:
    sections = "\n".join([
        f"{s['number']}. {s['text']}"
        for s in data.get("sections", [])
    ])
    return f"{data.get('intro_paragraph', '')}\n\n{sections}\n\n{data.get('financial_note', '')}"
