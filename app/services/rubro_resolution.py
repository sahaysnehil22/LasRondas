from app.models.domain import Rubro
from app.schemas.business import BusinessStatus, RubroResolution, RubroResolutionReason


class RubroResolver:
    def resolve(
        self,
        *,
        candidate_rubros: list[Rubro],
        business_status: BusinessStatus,
        active_rubro: Rubro | None = None,
        active_cart_rubro: Rubro | None = None,
        explicit_selected_rubro: Rubro | None = None,
    ) -> RubroResolution:
        candidates = list(dict.fromkeys(candidate_rubros))
        if active_cart_rubro:
            if not candidates or candidates == [active_cart_rubro]:
                return RubroResolution(rubro=active_cart_rubro, reason=RubroResolutionReason.ACTIVE_CART_LOCKED)
            return RubroResolution(
                rubro=active_cart_rubro, candidate_rubros=candidates,
                requires_explicit_confirmation=True, reason=RubroResolutionReason.ACTIVE_CART_LOCKED,
            )
        if len(candidates) == 1:
            return RubroResolution(rubro=candidates[0], candidate_rubros=candidates, reason=RubroResolutionReason.MENU_MATCH)
        open_rubros = [
            status.rubro for status in (business_status.cevicheria, business_status.carnes) if status.is_open
        ]
        if business_status.is_overlap:
            if explicit_selected_rubro:
                return RubroResolution(
                    rubro=explicit_selected_rubro, candidate_rubros=candidates,
                    reason=RubroResolutionReason.EXPLICIT_SELECTION,
                )
            return RubroResolution(
                candidate_rubros=candidates or open_rubros, requires_customer_choice=True,
                reason=RubroResolutionReason.AMBIGUOUS_OVERLAP,
            )
        if explicit_selected_rubro and explicit_selected_rubro in open_rubros:
            return RubroResolution(
                rubro=explicit_selected_rubro, candidate_rubros=candidates,
                reason=RubroResolutionReason.EXPLICIT_SELECTION,
            )
        if len(open_rubros) == 1:
            return RubroResolution(rubro=open_rubros[0], candidate_rubros=candidates, reason=RubroResolutionReason.ONLY_OPEN_RUBRO)
        if active_rubro and active_rubro in open_rubros:
            return RubroResolution(rubro=active_rubro, candidate_rubros=candidates, reason=RubroResolutionReason.EXPLICIT_SELECTION)
        return RubroResolution(candidate_rubros=candidates, requires_customer_choice=True, reason=RubroResolutionReason.NO_CLEAR_MATCH)
