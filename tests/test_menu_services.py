import pytest

from app.models.domain import Rubro
from app.repositories.menu import InMemoryMenuRepository
from app.services.menu import InvalidItemOptionError, MenuService


@pytest.fixture
def repository() -> InMemoryMenuRepository:
    return InMemoryMenuRepository()


@pytest.fixture
def service(repository: InMemoryMenuRepository) -> MenuService:
    return MenuService(repository)


@pytest.mark.asyncio
async def test_category_lookup_and_normalized_exact_item_lookup(service: MenuService) -> None:
    categories = await service.get_menu_categories(Rubro.CEVICHERIA)
    assert any(category.slug == "refrescantes" for category in categories)
    item = await service.get_menu_item("ceviche mixto", Rubro.CEVICHERIA)
    assert item.name == "Ceviche mixto"


@pytest.mark.asyncio
async def test_partial_menu_search(service: MenuService) -> None:
    results = await service.search_menu("pescado", Rubro.CEVICHERIA)
    assert any(item.name == "Ceviche de pescado" for item in results)


@pytest.mark.asyncio
async def test_category_name_search(service: MenuService) -> None:
    results = await service.search_menu("Platos para familias", Rubro.CEVICHERIA)
    assert len(results) > 0
    assert any(item.name == "Titanic Cevichero" for item in results)


@pytest.mark.asyncio
async def test_get_menu_image_tool(service: MenuService, repository: InMemoryMenuRepository) -> None:
    from app.services.business_hours import BusinessHoursService
    from app.services.rubro_resolution import RubroResolver
    from app.tools.menu import MenuToolOperations
    
    ops = MenuToolOperations(service, BusinessHoursService(), RubroResolver())
    cevi = await ops.get_menu_image(Rubro.CEVICHERIA)
    carnes = await ops.get_menu_image(Rubro.CARNES)
    assert "Ceviche.jpeg" in cevi["image_url"]
    assert "Carnes%20y%20Parrillas.jpeg" in carnes["image_url"]




@pytest.mark.asyncio
async def test_unavailable_and_inactive_items_exist_but_are_not_orderable(
    service: MenuService, repository: InMemoryMenuRepository
) -> None:
    item = await service.get_menu_item("Ceviche de pescado")
    repository.set_availability(item.id, available=False)
    unavailable = await service.get_menu_item(item.id)
    assert not unavailable.orderable
    assert not (await service.check_item_availability(item.id)).orderable
    repository.set_availability(item.id, active=False, available=True)
    inactive = await service.get_menu_item(item.id)
    assert not inactive.orderable


@pytest.mark.asyncio
async def test_valid_options_are_item_scoped_and_invalid_options_are_rejected(service: MenuService) -> None:
    ceviche = await service.get_menu_item("Ceviche de pescado")
    ceviche_groups = await service.get_item_options(ceviche.id)
    assert {group.name for group in ceviche_groups} == {"Sal del ceviche", "Cebolla", "Ají", "Adicionales"}
    choclo = next(option for group in ceviche_groups for option in group.options if option.name == "Choclo")
    assert await service.validate_item_options(ceviche.id, [choclo.id]) == [choclo.id]
    meat = await service.get_menu_item("Picaña ciudad de lago — Argentino, 400 gr")
    meat_option = (await service.get_item_options(meat.id))[0].options[0]
    with pytest.raises(InvalidItemOptionError):
        await service.validate_item_options(ceviche.id, [meat_option.id])
