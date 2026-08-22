from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.models.domain import Rubro
from app.schemas.business import BusinessStatus, RubroBusinessStatus

LIMA = ZoneInfo("America/Lima")


def _hours(day: datetime, rubro: Rubro) -> tuple[time, time]:
    weekend_schedule = day.weekday() >= 4
    if rubro is Rubro.CEVICHERIA:
        return time(5), time(17)
    return (time(13), time(0)) if weekend_schedule else (time(17), time(0))


def _window(day: datetime, rubro: Rubro) -> tuple[datetime, datetime]:
    opening, closing = _hours(day, rubro)
    starts_at = datetime.combine(day.date(), opening, tzinfo=LIMA)
    ends_at = datetime.combine(day.date(), closing, tzinfo=LIMA)
    if closing <= opening:
        ends_at += timedelta(days=1)
    return starts_at, ends_at


class BusinessHoursService:
    timezone = "America/Lima"

    def get_business_status(self, now: datetime | None = None) -> BusinessStatus:
        current_time = (now or datetime.now(LIMA)).astimezone(LIMA)
        cevicheria = self._rubro_status(current_time, Rubro.CEVICHERIA)
        carnes = self._rubro_status(current_time, Rubro.CARNES)
        return BusinessStatus(
            current_time=current_time,
            timezone=self.timezone,
            cevicheria=cevicheria,
            carnes=carnes,
            is_overlap=cevicheria.is_open and carnes.is_open,
        )

    def _rubro_status(self, now: datetime, rubro: Rubro) -> RubroBusinessStatus:
        for offset in (-1, 0):
            starts_at, ends_at = _window(now + timedelta(days=offset), rubro)
            if starts_at <= now < ends_at:
                return RubroBusinessStatus(rubro=rubro, is_open=True, next_closing_at=ends_at)
        for offset in range(8):
            starts_at, _ = _window(now + timedelta(days=offset), rubro)
            if starts_at > now:
                return RubroBusinessStatus(rubro=rubro, is_open=False, next_opening_at=starts_at)
        raise RuntimeError("Could not determine next business opening.")
