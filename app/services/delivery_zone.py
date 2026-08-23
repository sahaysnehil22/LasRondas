from app.core.text import normalize_text
from app.models.delivery_zone import DeliveryZone
from app.repositories.delivery_zone import DeliveryZoneRepository
from app.schemas.delivery_zone import DeliveryZoneMatchResult, DeliveryZoneResult

OUTSIDE_HUAMANGA_KEYWORDS = {
    "lima", "cusco", "arequipa", "trujillo", "chiclayo", "huancayo", "puno", "tacna",
    "piura", "iquitos", "tarapoto", "pucallpa", "cajamarca", "huanta", "la mar", "cangallo",
}


class DeliveryZoneService:
    def __init__(self, repository: DeliveryZoneRepository) -> None:
        self._repo = repository

    async def resolve_location(self, address_text: str) -> DeliveryZoneMatchResult:
        if not address_text or not address_text.strip():
            return DeliveryZoneMatchResult(
                matched=False,
                message="No address provided.",
            )

        norm_address = normalize_text(address_text)

        # Check for explicit outside-Huamanga keywords
        words = set(norm_address.split())
        if words.intersection(OUTSIDE_HUAMANGA_KEYWORDS):
            return DeliveryZoneMatchResult(
                matched=False,
                outside_coverage=True,
                message="Delivery is only available within Huamanga, Ayacucho.",
            )

        zones = await self._repo.list_all()

        # Step 1: Strong keyword / alias matching
        exact_matches: list[DeliveryZone] = []
        for zone in zones:
            # Check exact match or full alias inclusion in norm_address
            if zone.normalized_name in norm_address:
                exact_matches.append(zone)
                continue
            for alias in zone.aliases:
                if alias in norm_address:
                    exact_matches.append(zone)
                    break

        # Remove duplicates while preserving order
        unique_matches = list({z.id: z for z in exact_matches}.values())

        if len(unique_matches) == 1:
            z = unique_matches[0]
            res = DeliveryZoneResult(
                id=z.id,
                name=z.name,
                fee=z.fee,
                fee_range_display=z.fee_range_display,
                requires_staff_quote=z.requires_staff_quote,
            )
            fee_desc = f"S/ {z.fee}" if z.fee is not None else (z.fee_range_display or "staff quote required")
            return DeliveryZoneMatchResult(
                matched=True,
                zone=res,
                message=f"Delivery zone identified: {z.name} ({fee_desc}). Present the order summary with this delivery fee to the customer now.",
            )

        if len(unique_matches) > 1:
            # If one match is longer/more specific (e.g. "puente enace" vs "enace" or "mollepata 2" vs "mollepata 1"), prefer longer match
            sorted_by_length = sorted(unique_matches, key=lambda item: len(item.normalized_name), reverse=True)
            top = sorted_by_length[0]
            second = sorted_by_length[1]
            if len(top.normalized_name) > len(second.normalized_name) + 3:
                res = DeliveryZoneResult(
                    id=top.id,
                    name=top.name,
                    fee=top.fee,
                    fee_range_display=top.fee_range_display,
                    requires_staff_quote=top.requires_staff_quote,
                )
                fee_desc = f"S/ {top.fee}" if top.fee is not None else (top.fee_range_display or "staff quote required")
                return DeliveryZoneMatchResult(
                    matched=True,
                    zone=res,
                    message=f"Delivery zone identified: {top.name} ({fee_desc}). Present the order summary with this delivery fee to the customer now.",
                )


            candidates = [
                DeliveryZoneResult(
                    id=item.id,
                    name=item.name,
                    fee=item.fee,
                    fee_range_display=item.fee_range_display,
                    requires_staff_quote=item.requires_staff_quote,
                )
                for item in unique_matches[:4]
            ]
            return DeliveryZoneMatchResult(
                matched=False,
                ambiguous=True,
                candidates=candidates,
                message="Multiple delivery zones match the provided address. Please specify your exact zone or reference point.",
            )

        return DeliveryZoneMatchResult(
            matched=False,
            message="No matching Huamanga delivery zone found. Please provide a clear zone or landmark.",
        )
