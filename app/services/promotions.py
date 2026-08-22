from app.models.domain import Rubro
from app.schemas.operational import PromotionResult


class PromotionService:
    """Isolated promotions framework extension point.

    Preserves exact Phase 5A/5B authoritative pricing by default.
    """

    def __init__(self, promotions_repository: object = None) -> None:
        self._repo = promotions_repository

    async def list_active_promotions(self, rubro: Rubro | None = None) -> list[PromotionResult]:
        if self._repo is None:
            return []
        # Fallback when repo is provided
        return []
