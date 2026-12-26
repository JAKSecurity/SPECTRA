import hashlib
from datetime import datetime, timezone, timedelta

import requests

from .base import BaseFetcher, FetchedItem, FetchResult


class CISAKEVFetcher(BaseFetcher):
    def fetch(self) -> FetchResult:
        days_back = self.config.get("days_back", 30)
        category_hint = self.config.get("category_hint", "threats")

        cutoff = self.config.get("start_date") or (
            datetime.now(timezone.utc) - timedelta(days=days_back)
        ).strftime("%Y-%m-%d")
        end_date = self.config.get("end_date")

        resp = requests.get(
            "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json",
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

        items = []
        catalog = data.get("vulnerabilities")
        if not isinstance(catalog, list):
            raise RuntimeError("CISA KEV response has no vulnerability list")
        problems = []
        if isinstance(data.get("count"), int) and len(catalog) < data["count"]:
            problems.append(f"catalog holds {len(catalog)} of {data['count']} entries")
        for vuln in catalog:
            date_added = vuln.get("dateAdded", "")
            if date_added < cutoff:
                continue
            if end_date and date_added >= end_date:
                continue

            cve_id = vuln.get("cveID", "")
            item_id = hashlib.sha256(cve_id.encode()).hexdigest()[:16]
            vendor = vuln.get("vendorProject", "")
            product = vuln.get("product", "")
            title = f"{cve_id}: {vuln.get('vulnerabilityName', '')}"
            due = vuln.get("dueDate", "")
            summary = vuln.get("shortDescription", "")
            if due:
                summary += f" Remediation due by {due}."

            items.append(
                FetchedItem(
                    id=item_id,
                    title=title,
                    url=f"https://nvd.nist.gov/vuln/detail/{cve_id}",
                    published=date_added,
                    summary=summary,
                    category_hint=category_hint,
                )
            )

        return FetchResult(
            source=self.name,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            items=items,
            pages_fetched=1,
            page_cap_reached=False,
            # One parsed full-catalog download covers the window before local filtering.
            window_start_reached=True,
            problems=problems,
        )
