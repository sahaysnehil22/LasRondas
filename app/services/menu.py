from uuid import UUID

from app.core.text import normalize_text
from app.models.domain import Rubro
from app.repositories.menu import MenuRepository
from app.schemas.menu import (
    AvailabilityResult,
    MenuCategoryResult,
    MenuItemResult,
    MenuOptionGroupResult,
)


class MenuItemNotFoundError(LookupError):
    pass


class InvalidItemOptionError(ValueError):
    pass


class MenuService:
    def __init__(self, repository: MenuRepository) -> None:
        self._repository = repository

    async def get_menu_categories(self, rubro: Rubro | None = None) -> list[MenuCategoryResult]:
        return await self._repository.list_categories(rubro)

    async def search_menu(self, query: str, rubro: Rubro | None = None) -> list[MenuItemResult]:
        return await self._repository.search_items(query, rubro)

    async def get_menu_item(self, identifier: str | UUID, rubro: Rubro | None = None) -> MenuItemResult:
        item = await self._repository.get_item(identifier, rubro)
        if item is None:
            raise MenuItemNotFoundError(f"No menu item found for {identifier!r}.")
        return item

    async def get_item_options(self, item_id: UUID) -> list[MenuOptionGroupResult]:
        await self.get_menu_item(item_id)
        return await self._repository.get_item_options(item_id)

    async def check_item_availability(self, item_id: UUID) -> AvailabilityResult:
        try:
            item = await self.get_menu_item(item_id)
        except MenuItemNotFoundError:
            return AvailabilityResult(item_id=item_id, exists=False, active=False, available=False, orderable=False)
        return AvailabilityResult(
            item_id=item.id, exists=True, active=item.active, available=item.available, orderable=item.orderable
        )

    async def set_item_availability(self, item_id: UUID, *, available: bool) -> MenuItemResult:
        await self.get_menu_item(item_id)
        res = self._repository.set_availability(item_id, available=available)
        if hasattr(res, "__await__"):
            res = await res
        return res



    async def validate_item_options(self, item_id: UUID, selected_option_ids: list[UUID]) -> list[UUID]:
        item = await self.get_menu_item(item_id)
        if not item.orderable:
            raise InvalidItemOptionError("Cannot customize an inactive or unavailable item.")
        groups = await self.get_item_options(item_id)
        valid_options = {option.id for group in groups for option in group.options}
        invalid = set(selected_option_ids) - valid_options
        if invalid:
            raise InvalidItemOptionError("One or more selected options do not belong to this item.")
        if len(set(selected_option_ids)) != len(selected_option_ids):
            raise InvalidItemOptionError("An option cannot be selected more than once.")
        selected = set(selected_option_ids)
        for group in groups:
            count = sum(option.id in selected for option in group.options)
            if count < group.selection_min or (group.selection_max is not None and count > group.selection_max):
                raise InvalidItemOptionError("The selected options do not satisfy this item's option rules.")
        return selected_option_ids

    async def matching_rubros(self, request_text: str) -> list[Rubro]:
        term = normalize_text(request_text)
        if not term:
            return []
        searchable_terms = {term, *(word for word in term.split() if len(word) >= 3)}
        rubros = set()
        for searchable_term in searchable_terms:
            rubros.update(item.rubro for item in await self.search_menu(searchable_term))
        for category in await self.get_menu_categories():
            category_name = normalize_text(category.name)
            if any(searchable_term in category_name or category_name in searchable_term for searchable_term in searchable_terms):
                rubros.add(category.rubro)
        return sorted(rubros, key=lambda rubro: rubro.value)
