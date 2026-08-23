import asyncio
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from app.core.text import normalize_text
from app.models.domain import Rubro
from app.schemas.menu import (
    MenuCategoryResult,
    MenuItemResult,
    MenuOptionGroupResult,
    MenuOptionResult,
)


class MenuRepository(Protocol):
    async def list_categories(self, rubro: Rubro | None = None) -> list[MenuCategoryResult]: ...

    async def search_items(self, query: str, rubro: Rubro | None = None) -> list[MenuItemResult]: ...

    async def get_item(self, identifier: str | UUID, rubro: Rubro | None = None) -> MenuItemResult | None: ...

    async def get_item_options(self, item_id: UUID) -> list[MenuOptionGroupResult]: ...

    async def set_availability(self, item_id: UUID, *, active: bool | None = None, available: bool | None = None) -> MenuItemResult: ...



def _stable_id(*parts: str) -> UUID:
    return uuid5(NAMESPACE_URL, "las-rondas/" + "/".join(parts))


class InMemoryMenuRepository(MenuRepository):
    """Seed-backed catalog adapter for tests and local development."""

    def __init__(self, seed_path: Path | None = None) -> None:
        path = seed_path or Path(__file__).resolve().parents[2] / "data" / "menu_seed.json"
        source = json.loads(path.read_text(encoding="utf-8"))
        self.categories = {
            row["slug"]: MenuCategoryResult(
                id=_stable_id("category", row["slug"]), rubro=Rubro(row["rubro"]), slug=row["slug"],
                name=row["name"], display_order=row["display_order"], active=True,
            )
            for row in source["categories"]
        }
        self.items: dict[UUID, MenuItemResult] = {}
        self._items_by_normalized_name: dict[tuple[Rubro, str], UUID] = {}
        for rubro_value, category_slug, name, price, *description in source["items"]:
            rubro = Rubro(rubro_value)
            item_id = _stable_id("item", rubro.value, category_slug, normalize_text(name))
            self.items[item_id] = MenuItemResult(
                id=item_id, rubro=rubro, category=self.categories[category_slug], name=name,
                description=description[0] if description else None, dine_in_price=price, pickup_price=price,
                active=True, available=True, orderable=True,
            )
            self._items_by_normalized_name[(rubro, normalize_text(name))] = item_id
        self._item_options: dict[UUID, list[MenuOptionGroupResult]] = {}
        for group in source["option_groups"]:
            group_id = _stable_id("group", group["rubro"], group["name"])
            option_group = MenuOptionGroupResult(
                id=group_id, name=group["name"], required=group["required"], selection_min=0,
                selection_max=None,
                options=[MenuOptionResult(
                    id=_stable_id("option", group["rubro"], group["name"], name), name=name, price_delta=price
                ) for name, price in group["options"]],
            )
            for name in group.get("applies_to", []):
                item_id = self._items_by_normalized_name[(Rubro(group["rubro"]), normalize_text(name))]
                self._item_options.setdefault(item_id, []).append(option_group)

    def set_availability(self, item_id: UUID, *, active: bool | None = None, available: bool | None = None) -> MenuItemResult:
        item = self.items[item_id]
        changes = {key: value for key, value in {"active": active, "available": available}.items() if value is not None}
        changes["orderable"] = changes.get("active", item.active) and changes.get("available", item.available)
        updated = item.model_copy(update=changes)
        self.items[item_id] = updated
        return updated


    async def list_categories(self, rubro: Rubro | None = None) -> list[MenuCategoryResult]:
        return sorted(
            [category for category in self.categories.values() if category.active and (rubro is None or category.rubro is rubro)],
            key=lambda category: (category.rubro.value, category.display_order),
        )

    async def search_items(self, query: str, rubro: Rubro | None = None) -> list[MenuItemResult]:
        term = normalize_text(query)
        if not term:
            return []
        return [
            item for item in self.items.values()
            if (rubro is None or item.rubro is rubro)
            and (
                term in normalize_text(item.name)
                or (item.description and term in normalize_text(item.description))
                or term in normalize_text(item.category.name)
                or term in item.category.slug
            )
        ]

    async def get_item(self, identifier: str | UUID, rubro: Rubro | None = None) -> MenuItemResult | None:
        try:
            item = self.items.get(UUID(str(identifier)))
        except ValueError:
            item = None
        if item is None:
            normalized = normalize_text(str(identifier))
            candidates: Iterable[tuple[tuple[Rubro, str], UUID]] = self._items_by_normalized_name.items()
            for (candidate_rubro, name), item_id in candidates:
                if name == normalized and (rubro is None or candidate_rubro is rubro):
                    item = self.items[item_id]
                    break
        return item if item and (rubro is None or item.rubro is rubro) else None

    async def get_item_options(self, item_id: UUID) -> list[MenuOptionGroupResult]:
        return self._item_options.get(item_id, [])


import time

import structlog

logger = structlog.get_logger()


def _execute_query(builder: Any, max_retries: int = 3) -> Any:
    for attempt in range(1, max_retries + 1):
        try:
            return builder.execute()
        except Exception as exc:
            if attempt == max_retries:
                logger.exception("supabase_query_failed_after_retries", attempt=attempt)
                raise
            logger.warning("supabase_query_retry", attempt=attempt, error=str(exc))
            time.sleep(0.2 * (2 ** (attempt - 1)))


class SupabaseMenuRepository(MenuRepository):
    def __init__(self, client: object) -> None:
        self._client = client

    @staticmethod
    def _category(raw: dict) -> MenuCategoryResult:
        return MenuCategoryResult.model_validate(raw)

    def _item(self, raw: dict) -> MenuItemResult:
        category = raw.pop("menu_categories")
        return MenuItemResult(
            **raw, category=self._category(category), orderable=bool(raw["active"] and raw["available"])
        )

    async def list_categories(self, rubro: Rubro | None = None) -> list[MenuCategoryResult]:
        def query() -> list[MenuCategoryResult]:
            try:
                request = self._client.table("menu_categories").select("*").eq("active", True).order("display_order")
                if rubro:
                    request = request.eq("rubro", rubro.value)
                res = _execute_query(request)
                return [self._category(row) for row in res.data] if res and res.data else []
            except Exception:
                logger.exception("supabase_list_categories_failed")
                return []
        return await asyncio.to_thread(query)

    async def search_items(self, query: str, rubro: Rubro | None = None) -> list[MenuItemResult]:
        term = normalize_text(query)
        if not term:
            return []
        def search() -> list[MenuItemResult]:
            try:
                cat_request = self._client.table("menu_categories").select("id,name,slug")
                if rubro:
                    cat_request = cat_request.eq("rubro", rubro.value)
                cat_res = _execute_query(cat_request)
                all_cats = cat_res.data if cat_res and cat_res.data else []
                matched_cat_ids = [
                    c["id"] for c in all_cats
                    if term in normalize_text(c.get("name", "")) or term in c.get("slug", "")
                ]

                request = self._client.table("menu_items").select("*,menu_categories(*)")
                if rubro:
                    request = request.eq("rubro", rubro.value)

                item_res = _execute_query(request)
                rows = item_res.data if item_res and item_res.data else []
                results = []
                for row in rows:
                    norm_name = row.get("normalized_name") or normalize_text(row.get("name", ""))
                    norm_desc = normalize_text(row.get("description") or "")
                    if term in norm_name or term in norm_desc or row.get("category_id") in matched_cat_ids:
                        results.append(self._item(row))
                return results
            except Exception:
                logger.exception("supabase_search_items_failed", query=query)
                return []
        return await asyncio.to_thread(search)



    async def get_item(self, identifier: str | UUID, rubro: Rubro | None = None) -> MenuItemResult | None:
        def query() -> MenuItemResult | None:
            request = self._client.table("menu_items").select("*,menu_categories(*)")
            try:
                request = request.eq("id", str(UUID(str(identifier))))
            except ValueError:
                request = request.eq("normalized_name", normalize_text(str(identifier)))
            if rubro:
                request = request.eq("rubro", rubro.value)
            response = request.maybe_single().execute()    
            raw = response.data if response is not None else None
            return self._item(raw) if raw else None
        return await asyncio.to_thread(query)

    async def get_item_options(self, item_id: UUID) -> list[MenuOptionGroupResult]:
        def query() -> list[MenuOptionGroupResult]:
            rows = self._client.table("menu_item_option_groups").select(
                "option_groups(id,name,required,selection_min,selection_max,options(id,name,price_delta,active,display_order))"
            ).eq("menu_item_id", str(item_id)).execute().data
            groups = []
            for row in rows:
                group = row["option_groups"]
                groups.append(MenuOptionGroupResult(
                    id=group["id"], name=group["name"], required=group["required"],
                    selection_min=group["selection_min"], selection_max=group["selection_max"],
                    options=[MenuOptionResult(id=option["id"], name=option["name"], price_delta=option["price_delta"])
                             for option in group["options"] if option["active"]],
                ))
            return groups
        return await asyncio.to_thread(query)

    async def set_availability(self, item_id: UUID, *, active: bool | None = None, available: bool | None = None) -> MenuItemResult:
        def update() -> MenuItemResult:
            changes = {key: value for key, value in {"active": active, "available": available}.items() if value is not None}
            self._client.table("menu_items").update(changes).eq("id", str(item_id)).execute()
            raw = self._client.table("menu_items").select("*,menu_categories(*)").eq("id", str(item_id)).single().execute().data
            return self._item(raw)
        return await asyncio.to_thread(update)



