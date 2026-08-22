from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.services.business_hours import BusinessHoursService

LIMA = ZoneInfo("America/Lima")


def at(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=LIMA)


@pytest.mark.parametrize(
    ("moment", "cevicheria_open", "carnes_open"),
    [
        (at(2025, 1, 6, 5), True, False),
        (at(2025, 1, 6, 16, 59), True, False),
        (at(2025, 1, 6, 17), False, True),
        (at(2025, 1, 6, 0), False, False),
        (at(2025, 1, 7, 0), False, False),
    ],
)
def test_weekday_hours_boundaries_and_midnight(moment, cevicheria_open, carnes_open) -> None:
    status = BusinessHoursService().get_business_status(moment)
    assert status.cevicheria.is_open is cevicheria_open
    assert status.carnes.is_open is carnes_open
    assert status.timezone == "America/Lima"


@pytest.mark.parametrize("moment", [at(2025, 1, 3, 13), at(2025, 1, 4, 15), at(2025, 1, 5, 16, 59)])
def test_friday_saturday_sunday_overlap(moment) -> None:
    status = BusinessHoursService().get_business_status(moment)
    assert status.cevicheria.is_open
    assert status.carnes.is_open
    assert status.is_overlap


def test_next_opening_and_closing_are_structured() -> None:
    status = BusinessHoursService().get_business_status(at(2025, 1, 6, 4, 30))
    assert status.cevicheria.next_opening_at == at(2025, 1, 6, 5)
    assert status.carnes.next_opening_at == at(2025, 1, 6, 17)
