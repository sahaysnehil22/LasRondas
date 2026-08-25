import asyncio
import os
from typing import Any, ClassVar, Protocol

import structlog

from app.core.config import Settings
from app.schemas.reporting import OrderReportRow, ReservationReportRow

logger = structlog.get_logger(__name__)


class ReportingProvider(Protocol):
    async def export_order(self, row: OrderReportRow) -> bool: ...
    async def export_reservation(self, row: ReservationReportRow) -> bool: ...


class MockReportingProvider(ReportingProvider):
    def __init__(self) -> None:
        self.exported_orders: list[OrderReportRow] = []
        self.exported_reservations: list[ReservationReportRow] = []

    async def export_order(self, row: OrderReportRow) -> bool:
        # Idempotent upsert by order_id
        self.exported_orders = [r for r in self.exported_orders if r.order_id != row.order_id]
        self.exported_orders.append(row)
        logger.info("mock_reporting_order_exported", order_id=str(row.order_id), status=row.order_status)
        return True

    async def export_reservation(self, row: ReservationReportRow) -> bool:
        # Idempotent upsert by reservation_id
        self.exported_reservations = [r for r in self.exported_reservations if r.reservation_id != row.reservation_id]
        self.exported_reservations.append(row)
        logger.info("mock_reporting_reservation_exported", reservation_id=str(row.reservation_id), status=row.status)
        return True


class GoogleSheetsReportingProvider(ReportingProvider):
    """Google Sheets reporting provider using gspread.

    Formats authoritative rows into spreadsheet rows.
    If configuration is unconfigured or unavailable, returns False safely.
    Support for custom client_factory enables deterministic unit testing with mocks.
    """

    SCOPES: ClassVar[list[str]] = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]


    def __init__(self, settings: Settings, client_factory: Any | None = None) -> None:
        self._settings = settings
        self._client_factory = client_factory

    def _get_client(self) -> Any | None:
        if self._client_factory:
            return self._client_factory()

        spreadsheet_id = self._settings.google_sheets_spreadsheet_id
        sa_json = self._settings.google_service_account_json
        if not spreadsheet_id or not sa_json:
            return None

        try:
            import json

            import gspread
            from google.oauth2.service_account import Credentials

            raw_json = sa_json.get_secret_value() if hasattr(sa_json, "get_secret_value") else str(sa_json)
            raw_json_str = raw_json.strip()
            if raw_json_str.endswith(".json") or os.path.exists(raw_json_str):
                with open(raw_json_str, "r", encoding="utf-8") as f:
                    info = json.load(f)
            else:
                info = json.loads(raw_json_str)
            if isinstance(info, str):
                info = json.loads(info)
            if isinstance(info, dict) and "private_key" in info and isinstance(info["private_key"], str):
                info["private_key"] = info["private_key"].replace("\\n", "\n")
            creds = Credentials.from_service_account_info(info, scopes=self.SCOPES)
            return gspread.authorize(creds)



        except Exception as exc:  # noqa: BLE001
            logger.warning("google_sheets_client_init_failed", error=str(exc))
            return None

    async def export_order(self, row: OrderReportRow) -> bool:
        def _sync_export() -> bool:
            client = self._get_client()
            if not client:
                logger.info("google_sheets_unconfigured", mode="order_export_skip", order_id=str(row.order_id))
                return False

            try:
                spreadsheet_id = self._settings.google_sheets_spreadsheet_id or "mock_id"
                spreadsheet = client.open_by_key(spreadsheet_id)
                header = [
                    "Order ID", "Date", "Customer Name", "Phone", "Rubro", "Items",
                    "Fulfillment", "Payment Method", "Payment Status", "Total",
                    "Address", "Reference", "Status",
                ]
                worksheet = self._get_or_create_worksheet(spreadsheet, "Orders", header)

                cell = None
                try:
                    cell = worksheet.find(str(row.order_id), in_column=1)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("google_sheets_cell_not_found", entity="order", id=str(row.order_id), error=str(exc))

                from zoneinfo import ZoneInfo
                lima_tz = ZoneInfo("America/Lima")
                if hasattr(row.created_at, "astimezone"):
                    dt = row.created_at
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=ZoneInfo("UTC"))
                    date_str = dt.astimezone(lima_tz).strftime("%Y-%m-%d %H:%M:%S")
                else:
                    date_str = str(row.created_at)

                values = [
                    str(row.order_id),
                    date_str,

                    row.customer_name or "",
                    row.customer_phone or "",
                    str(row.rubro) if row.rubro else "",
                    row.items_summary or "",
                    str(row.fulfillment_type) if row.fulfillment_type else "",
                    str(row.payment_method) if row.payment_method else "",
                    str(row.payment_status) if row.payment_status else "",
                    str(row.total),
                    row.delivery_address or "",
                    row.delivery_reference or "",
                    str(row.order_status) if row.order_status else "",
                ]

                if cell:
                    worksheet.update(f"A{cell.row}:M{cell.row}", [values])
                else:
                    worksheet.append_row(values)

                logger.info("google_sheets_order_exported", order_id=str(row.order_id))
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("google_sheets_export_failed", entity="order", order_id=str(row.order_id), error=str(exc))
                return False

        return await asyncio.to_thread(_sync_export)

    async def export_reservation(self, row: ReservationReportRow) -> bool:
        def _sync_export() -> bool:
            client = self._get_client()
            if not client:
                logger.info("google_sheets_unconfigured", mode="reservation_export_skip", reservation_id=str(row.reservation_id))
                return False

            try:
                spreadsheet_id = self._settings.google_sheets_spreadsheet_id or "mock_id"
                spreadsheet = client.open_by_key(spreadsheet_id)
                header = [
                    "Reservation ID", "Customer Name", "Phone", "Rubro", "Date",
                    "Time", "Party Size", "Occasion", "Status", "Notes",
                ]
                worksheet = self._get_or_create_worksheet(spreadsheet, "Reservations", header)

                cell = None
                try:
                    cell = worksheet.find(str(row.reservation_id), in_column=1)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("google_sheets_cell_not_found", entity="reservation", id=str(row.reservation_id), error=str(exc))

                values = [
                    str(row.reservation_id),
                    row.customer_name or "",
                    row.customer_phone or "",
                    str(row.rubro) if row.rubro else "",
                    row.reservation_date or "",
                    row.reservation_time or "",
                    str(row.party_size),
                    row.occasion or "",
                    str(row.status) if row.status else "",
                    row.notes or "",
                ]

                if cell:
                    worksheet.update(f"A{cell.row}:J{cell.row}", [values])
                else:
                    worksheet.append_row(values)

                logger.info("google_sheets_reservation_exported", reservation_id=str(row.reservation_id))
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("google_sheets_export_failed", entity="reservation", reservation_id=str(row.reservation_id), error=str(exc))
                return False

        return await asyncio.to_thread(_sync_export)

    @staticmethod
    def _get_or_create_worksheet(spreadsheet: Any, title: str, header: list[str]) -> Any:
        try:
            return spreadsheet.worksheet(title)
        except Exception:  # noqa: BLE001
            ws = spreadsheet.add_worksheet(title=title, rows=100, cols=len(header))
            ws.append_row(header)
            return ws
