from datetime import datetime
from uuid import UUID

from app.models.domain import Rubro
from app.schemas.business import BusinessStatus, RubroResolution
from app.schemas.menu import (
    AvailabilityResult,
    MenuCategoryResult,
    MenuItemResult,
    MenuOptionGroupResult,
)
from app.services.business_hours import BusinessHoursService
from app.services.menu import MenuService
from app.services.rubro_resolution import RubroResolver


class MenuToolOperations:
    """Typed, conversation-free operations intended for Phase 4 tool bindings."""

    def __init__(self, menu: MenuService, business_hours: BusinessHoursService, resolver: RubroResolver) -> None:
        self._menu = menu
        self._business_hours = business_hours
        self._resolver = resolver

    def get_business_status(self, now: datetime | None = None) -> BusinessStatus:
        return self._business_hours.get_business_status(now)

    def get_available_rubros(self, now: datetime | None = None) -> list[Rubro]:
        status = self.get_business_status(now)
        return [item.rubro for item in (status.cevicheria, status.carnes) if item.is_open]

    async def get_menu_categories(self, rubro: Rubro | None = None) -> list[MenuCategoryResult]:
        return await self._menu.get_menu_categories(rubro)

    async def search_menu(self, query: str, rubro: Rubro | None = None) -> list[MenuItemResult]:
        return await self._menu.search_menu(query, rubro)

    async def get_menu_image(self, rubro: Rubro | None = None) -> dict[str, str]:
        if rubro == Rubro.CARNES:
            return {
                "image_url": "https://iysmjnaiswfmnwtoqfgm.supabase.co/storage/v1/object/public/menu-photos/Carnes_y_Parrillas.jpeg",
                "caption": "Carta de Carnes & Parrillas - Las Rondas",
                "rubro": "carnes",
            }
        return {
            "image_url": "https://iysmjnaiswfmnwtoqfgm.supabase.co/storage/v1/object/public/menu-photos/Ceviche.jpeg",
            "caption": "Carta de Cevichería - Las Rondas",
            "rubro": "cevicheria",
        }



    async def get_menu_item(self, identifier: str | UUID, rubro: Rubro | None = None) -> MenuItemResult:

        return await self._menu.get_menu_item(identifier, rubro)

    async def get_item_options(self, item_id: UUID) -> list[MenuOptionGroupResult]:
        return await self._menu.get_item_options(item_id)

    async def check_item_availability(self, item_id: UUID) -> AvailabilityResult:
        return await self._menu.check_item_availability(item_id)

    async def resolve_rubro(
        self, *, request_text: str, now: datetime | None = None, active_rubro: Rubro | None = None,
        active_cart_rubro: Rubro | None = None, explicit_selected_rubro: Rubro | None = None,
    ) -> RubroResolution:
        return self._resolver.resolve(
            candidate_rubros=await self._menu.matching_rubros(request_text),
            business_status=self.get_business_status(now), active_rubro=active_rubro,
            active_cart_rubro=active_cart_rubro, explicit_selected_rubro=explicit_selected_rubro,
        )
