from uuid import UUID

from app.schemas.payments import (
    CustomerPaymentStatusResult,
    PaymentInstructionsInput,
    PaymentInstructionsResult,
    PaymentProofInput,
    PaymentProofResult,
    PaymentStatusInput,
)
from app.services.payments import PaymentError, PaymentService


class PaymentToolOperations:
    def __init__(self, service: PaymentService, customer_id: UUID) -> None:
        self._service = service
        self._customer_id = customer_id

    async def get_payment_instructions(self, input_data: PaymentInstructionsInput) -> PaymentInstructionsResult:
        return await self._service.get_payment_instructions(payment_method=input_data.payment_method)

    async def submit_payment_proof(self, input_data: PaymentProofInput) -> PaymentProofResult:
        try:
            return await self._service.submit_payment_proof(
                customer_id=self._customer_id,
                order_id=input_data.order_id,
                payment_method=input_data.payment_method,
                payment_reference=input_data.payment_reference,
            )
        except PaymentError as exc:
            raise ValueError(exc.message) from exc

    async def get_payment_status(self, input_data: PaymentStatusInput) -> CustomerPaymentStatusResult:
        try:
            return await self._service.get_payment_status(
                customer_id=self._customer_id,
                order_id=input_data.order_id,
            )
        except PaymentError as exc:
            raise ValueError(exc.message) from exc
