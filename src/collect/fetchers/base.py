from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List
import json
import os
import tempfile


@dataclass
class FetchedItem:
    id: str
    title: str
    url: str
    published: str
    summary: str
    category_hint: str

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "url": self.url,
            "published": self.published,
            "summary": self.summary,
            "category_hint": self.category_hint,
        }


@dataclass
class FetchResult:
    source: str
    fetched_at: str
    items: List[FetchedItem]
    status: str = "ok"
    pages_fetched: int | None = None
    page_cap_reached: bool | None = None
    # None means no comparable dated entry/window, or coverage is not reported.
    window_start_reached: bool | None = None
    # Evidence that the response was incomplete; any entry makes the source partial.
    problems: List[str] = field(default_factory=list)
    # Worth a health warning, but not a coverage gap.
    notes: List[str] = field(default_factory=list)
    # Set on what the publisher's own list added to a month (src/collect/archive.py): start, end, listed, added.
    archive: dict | None = None

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "fetched_at": self.fetched_at,
            "items": [item.to_dict() for item in self.items],
            "status": self.status,
            "pages_fetched": self.pages_fetched,
            "page_cap_reached": self.page_cap_reached,
            "window_start_reached": self.window_start_reached,
            **({"problems": self.problems} if self.problems else {}),
            **({"notes": self.notes} if self.notes else {}),
            **({"archive": self.archive} if self.archive else {}),
        }


class BaseFetcher(ABC):
    def __init__(self, name: str, config: dict):
        self.name = name
        self.config = config

    @abstractmethod
    def fetch(self) -> FetchResult:
        pass

    def save(self, result: FetchResult, output_dir: str, *, capture: bool = False) -> str:
        os.makedirs(output_dir, exist_ok=True)
        if capture:
            # WHY: retain same-day snapshots; docs/adr/0002-frequent-capture-for-short-feeds.md.
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            with tempfile.NamedTemporaryFile(
                mode="w", dir=output_dir, prefix=f"{self.name}_capture_{stamp}_",
                suffix=".tmp", delete=False,
            ) as f:
                json.dump(dict(result.to_dict(), capture=True), f, indent=2)
            # Publish only complete JSON; interrupted writes remain ignored .tmp files.
            filepath = f.name.removesuffix(".tmp") + ".json"
            os.replace(f.name, filepath)
            return filepath
        date_stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        filename = f"{self.name}_{date_stamp}.json"
        filepath = os.path.join(output_dir, filename)
        # WHY: a half-written file here stopped preparation and broke the health of
        # every captured source, so publish only complete JSON (ticket 203).
        with tempfile.NamedTemporaryFile(mode="w", dir=output_dir, prefix=f"{filename}_",
                                         suffix=".tmp", delete=False) as f:
            json.dump(result.to_dict(), f, indent=2)
        os.replace(f.name, filepath)
        return filepath
