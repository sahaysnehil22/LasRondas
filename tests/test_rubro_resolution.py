from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.models.domain import Rubro
from app.repositories.menu import InMemoryMenuRepository
from app.schemas.business import RubroResolutionReason
from app.services.business_hours import BusinessHoursService
from app.services.menu import MenuService
from app.services.rubro_resolution import RubroResolver
from app.tools.menu import MenuToolOperations


@pytest.fixture
def tools() -> MenuToolOperations:
    return MenuToolOperations(MenuService(InMemoryMenuRepository()), BusinessHoursService(), RubroResolver())


def overlap_time() -> datetime:
    return datetime(2025, 1, 3, 14, tzinfo=ZoneInfo("America/Lima"))


@pytest.mark.asyncio
async def test_clear_seafood_request_resolves_cevicheria(tools: MenuToolOperations) -> None:
    result = await tools.resolve_rubro(request_text="Quiero un ceviche", now=overlap_time())
    assert result.rubro is Rubro.CEVICHERIA
    assert result.reason is RubroResolutionReason.MENU_MATCH


@pytest.mark.asyncio
async def test_clear_meat_request_resolves_carnes(tools: MenuToolOperations) -> None:
    result = await tools.resolve_rubro(request_text="Quiero picaña", now=overlap_time())
    assert result.rubro is Rubro.CARNES


@pytest.mark.asyncio
async def test_ambiguous_overlap_requires_customer_choice(tools: MenuToolOperations) -> None:
    result = await tools.resolve_rubro(request_text="Quiero ver el menú", now=overlap_time())
    assert result.rubro is None
    assert result.requires_customer_choice
    assert result.reason is RubroResolutionReason.AMBIGUOUS_OVERLAP


@pytest.mark.asyncio
async def test_active_cart_prevents_silent_rubro_switch(tools: MenuToolOperations) -> None:
    result = await tools.resolve_rubro(
        request_text="Quiero picaña", now=overlap_time(), active_cart_rubro=Rubro.CEVICHERIA
    )
    assert result.rubro is Rubro.CEVICHERIA
    assert result.requires_explicit_confirmation
    assert result.reason is RubroResolutionReason.ACTIVE_CART_LOCKED
