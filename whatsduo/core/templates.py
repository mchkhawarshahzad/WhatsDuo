"""Message template store — clipboard-only by design.

WhatsApp Web does not expose a supported API for the compose box, so templates
are **copied to the clipboard** for the user to paste. There is deliberately no
`runJavaScript`, no DOM injection and no "insert into chat" control.
See docs/RESTRICTIONS.md.
"""

from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass
from typing import Any, Iterable

MAX_TEMPLATES = 100
MAX_TITLE_LENGTH = 120
MAX_BODY_LENGTH = 4000


@dataclass
class MessageTemplate:
    id: str
    title: str
    body: str
    created_ts: float = 0.0

    @classmethod
    def from_dict(cls, data: Any) -> "MessageTemplate | None":
        if not isinstance(data, dict):
            return None
        template_id = data.get("id")
        title = data.get("title")
        body = data.get("body")
        if not isinstance(template_id, str) or not template_id or len(template_id) > 64:
            return None
        if not isinstance(title, str) or not isinstance(body, str):
            return None
        title, body = title.strip(), body.strip()
        if not title or not body:
            return None
        try:
            created = float(data.get("created_ts", 0))
        except (TypeError, ValueError):
            created = 0.0
        if not math.isfinite(created):
            created = 0.0
        return cls(
            id=template_id,
            title=title[:MAX_TITLE_LENGTH],
            body=body[:MAX_BODY_LENGTH],
            created_ts=created,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "body": self.body,
            "created_ts": self.created_ts,
        }


class TemplateStore:
    """Small bounded list sharing its backing list with :class:`AppConfig`."""

    def __init__(self, records: Iterable[MessageTemplate] | None = None, max_items: int = MAX_TEMPLATES) -> None:
        self.max_items = max(1, int(max_items))
        if isinstance(records, list):
            # Keep AppConfig's list identity so CRUD writes through immediately.
            self.records: list[MessageTemplate] = records
            del self.records[self.max_items :]
        else:
            self.records = list(records or [])[: self.max_items]

    def add(self, title: str, body: str, *, now: float | None = None) -> MessageTemplate:
        clean_title = " ".join(title.split())[:MAX_TITLE_LENGTH]
        clean_body = body.strip()[:MAX_BODY_LENGTH]
        if not clean_title or not clean_body:
            raise ValueError("A template needs both a title and a body")
        if len(self.records) >= self.max_items:
            raise ValueError(f"Template limit reached ({self.max_items})")
        template = MessageTemplate(
            id=f"tpl-{uuid.uuid4().hex[:12]}",
            title=clean_title,
            body=clean_body,
            created_ts=now if now is not None else time.time(),
        )
        self.records.append(template)
        return template

    def update(self, template_id: str, *, title: str | None = None, body: str | None = None) -> MessageTemplate:
        template = self.get(template_id)
        if template is None:
            raise KeyError(template_id)
        if title is not None:
            clean = " ".join(title.split())[:MAX_TITLE_LENGTH]
            if not clean:
                raise ValueError("Title must not be empty")
            template.title = clean
        if body is not None:
            clean = body.strip()[:MAX_BODY_LENGTH]
            if not clean:
                raise ValueError("Body must not be empty")
            template.body = clean
        return template

    def remove(self, template_id: str) -> bool:
        before = len(self.records)
        self.records[:] = [t for t in self.records if t.id != template_id]
        return len(self.records) != before

    def get(self, template_id: str) -> MessageTemplate | None:
        return next((t for t in self.records if t.id == template_id), None)

    def search(self, query: str) -> list[MessageTemplate]:
        needle = (query or "").strip().casefold()
        if not needle:
            return list(self.records)
        return [t for t in self.records if needle in t.title.casefold() or needle in t.body.casefold()]

    def clear(self) -> None:
        self.records.clear()

    def as_dicts(self) -> list[dict[str, Any]]:
        return [t.to_dict() for t in self.records]
