import hashlib
import logging
from datetime import date, datetime, timezone, timedelta

import requests

from .base import BaseFetcher, FetchedItem, FetchResult
from .rss import _strip_html


logger = logging.getLogger(__name__)
MAX_PAGES = 10


class FederalRegisterFetcher(BaseFetcher):
    def fetch(self) -> FetchResult:
        search_term = self.config.get("search_term", "cybersecurity")
        days_back = self.config.get("days_back", 30)
        category_hint = self.config.get("category_hint", "policy")

        since = self.config.get("start_date") or (
            datetime.now(timezone.utc) - timedelta(days=days_back)
        ).strftime("%Y-%m-%d")
        before = self.config.get("end_date")

        url = "https://www.federalregister.gov/api/v1/documents.json"
        params = {
            "conditions[term]": search_term,
            "conditions[publication_date][gte]": since,
            # WHY: the API has no "lt" and ignores it without an error; the 2026-11
            # issue took in six documents from after its window.
            **({"conditions[publication_date][lte]":
                (date.fromisoformat(before) - timedelta(days=1)).isoformat()} if before else {}),
            "per_page": 50,
            "order": "newest",
            "fields[]": ["title", "abstract", "html_url", "publication_date", "document_number", "type"],
        }
        items = []
        seen = set()
        pages_fetched = 0
        page_cap_reached = False
        received = set()
        problems = []
        for _ in range(MAX_PAGES):
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                data = {}
            results = data.get("results")
            if not isinstance(results, list):
                # A search without matches may leave the list out, but then says count 0.
                if data.get("count") != 0:
                    if pages_fetched:  # Keep the good pages; say the rest is missing.
                        problems.append(f"page {pages_fetched + 1} has no result list")
                        break
                    raise RuntimeError("Federal Register response has no result list")
                results = []
            pages_fetched += 1
            # WHY: count distinct documents; a repeat on a later page can hide a missing one.
            received |= {doc.get("document_number") or doc.get("html_url") for doc in results}
            for doc in results:
                published = doc.get("publication_date") or ""
                if published and (published < (self.config.get("start_date") or "")
                                  or (before and published >= before)):
                    continue
                document_number = doc.get("document_number")
                if document_number is not None:
                    if document_number in seen:
                        continue
                    seen.add(document_number)
                doc_id = hashlib.sha256(
                    doc.get("document_number", doc.get("html_url", "")).encode()
                ).hexdigest()[:16]
                abstract = _strip_html(doc.get("abstract", "") or "")
                items.append(
                    FetchedItem(
                        id=doc_id,
                        title=_strip_html(doc.get("title", "")),
                        url=doc.get("html_url", ""),
                        published=doc.get("publication_date", ""),
                        summary=abstract,
                        category_hint=category_hint,
                    )
                )

            url = data.get("next_page_url")
            if not url:
                if isinstance(data.get("count"), int) and len(received) < data["count"]:
                    problems.append(f"received {len(received)} of {data['count']} documents")
                break
            # The API continuation URL already carries the original query parameters.
            params = None
        else:
            page_cap_reached = True
            logger.warning(
                "Federal Register collection reached the %s-page cap; "
                "more results remain and collection is incomplete",
                MAX_PAGES,
            )

        return FetchResult(
            source=self.name,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            items=items,
            pages_fetched=pages_fetched,
            page_cap_reached=page_cap_reached,
            # Publication-date query bounds cover the requested window server-side.
            window_start_reached=True,
            problems=problems,
        )
