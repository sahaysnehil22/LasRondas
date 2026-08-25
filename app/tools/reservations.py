from uuid import UUID

from app.schemas.reservations import (
    CreateReservationInput,
    ReservationCancelInput,
    ReservationChangeInput,
    ReservationStatusInput,
)
from app.services.reservations import ReservationError, ReservationService


class ReservationToolOperations:
    def __init__(self, service: ReservationService, customer_id: UUID) -> None:
        self._service = service
        self._customer_id = customer_id

    async def create_reservation_request(self, input_data: CreateReservationInput) -> dict:
        try:
            res = await self._service.create_reservation(
                customer_id=self._customer_id,
                request=input_data,
            )
            return {
                "reservation_id": str(res.id),
                "status": res.status.value,
                "customer_name": res.customer_name,
                "reservation_date": res.reservation_date,
                "reservation_time": res.reservation_time,
                "party_size": res.party_size,
                "message": (
                    f"Recibimos tu solicitud de reserva a nombre de {res.customer_name} "
                    f"para el {res.reservation_date} a las {res.reservation_time} hrs "
                    f"para {res.party_size} personas. Está pendiente de revisión y confirmación por el personal."
                ),
            }
        except ReservationError as exc:
            return {
                "ok": False,
                "error_code": exc.code,
                "message": exc.message,
            }

    async def get_reservation_status(self, input_data: ReservationStatusInput) -> dict:
        try:
            res = await self._service.get_reservation_status(
                customer_id=self._customer_id,
                reservation_id=input_data.reservation_id,
            )
            msg_map = {
                "requested": "Tu reserva está registrada y pendiente de revisión por nuestro personal.",
                "under_review": "Tu reserva está siendo revisada por el personal.",
                "confirmed": "¡Tu reserva está CONFIRMADA! Te esperamos en Las Rondas.",
                "rejected": f"Tu solicitud de reserva no pudo ser confirmada. Motivo: {res.rejection_reason or 'Capacidad no disponible'}.",
                "cancelled": "Tu reserva ha sido cancelada.",
                "completed": "Tu reserva ha sido completada.",
            }
            return {
                "reservation_id": str(res.id),
                "status": res.status.value,
                "customer_name": res.customer_name,
                "reservation_date": res.reservation_date,
                "reservation_time": res.reservation_time,
                "party_size": res.party_size,
                "message": msg_map.get(res.status.value, "Estado de reserva actualizado."),
            }
        except ReservationError as exc:
            raise ValueError(exc.message) from exc

    async def request_reservation_change(self, input_data: ReservationChangeInput) -> dict:
        try:
            res = await self._service.request_reservation_change(
                customer_id=self._customer_id,
                request=input_data,
            )
            return {
                "reservation_id": str(res.id),
                "status": res.status.value,
                "reservation_date": res.reservation_date,
                "reservation_time": res.reservation_time,
                "party_size": res.party_size,
                "message": (
                    f"Actualizamos los datos de tu reserva a: fecha {res.reservation_date}, "
                    f"hora {res.reservation_time}, {res.party_size} personas. "
                    f"Estado actual: {res.status.value}."
                ),
            }
        except ReservationError as exc:
            raise ValueError(exc.message) from exc

    async def cancel_reservation_request(self, input_data: ReservationCancelInput) -> dict:
        try:
            res = await self._service.cancel_reservation_request(
                customer_id=self._customer_id,
                request=input_data,
            )
            return {
                "reservation_id": str(res.id),
                "status": res.status.value,
                "message": f"Tu reserva para el {res.reservation_date} a las {res.reservation_time} ha sido cancelada.",
            }
        except ReservationError as exc:
            raise ValueError(exc.message) from exc
