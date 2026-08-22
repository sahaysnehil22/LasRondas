import asyncio
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Any

from app.core.text import normalize_text
from app.models.delivery_zone import DeliveryZone

RAW_ZONES_DATA: list[dict[str, Any]] = [
    # --- Tier 5 soles ---
    {"id": "piscotambo", "name": "Piscotambo", "fee": "5.00", "aliases": ["piscotambo"]},
    {"id": "puente-enace", "name": "Puente Enace", "fee": "5.00", "aliases": ["puente enace"]},
    {"id": "escuela-licenciados", "name": "Escuela Licenciados", "fee": "5.00", "aliases": ["escuela licenciados", "escuela de licenciados"]},
    {"id": "mercado-nery", "name": "Mdo. Nery", "fee": "5.00", "aliases": ["mercado nery", "mdo nery", "nery"]},
    {"id": "agricultura", "name": "Agricultura", "fee": "5.00", "aliases": ["agricultura"]},
    {"id": "parque-ingenieros", "name": "Parque Ingenieros", "fee": "5.00", "aliases": ["parque ingenieros"]},
    {"id": "emadi", "name": "Emadi", "fee": "5.00", "aliases": ["emadi"]},
    {"id": "residencia", "name": "Residencia", "fee": "5.00", "aliases": ["residencia"]},
    {"id": "calvario", "name": "Calvario", "fee": "5.00", "aliases": ["calvario", "plaza mayor calvario"]},
    {"id": "magdalena", "name": "Magdalena", "fee": "5.00", "aliases": ["magdalena"]},
    {"id": "zoologico", "name": "Zoológico", "fee": "5.00", "aliases": ["zoologico", "zoo"]},
    {"id": "aqua-azul", "name": "Aqua Azul", "fee": "5.00", "aliases": ["aqua azul", "agua azul"]},
    {"id": "ipd", "name": "IPD", "fee": "5.00", "aliases": ["ipd", "estadio ipd"]},
    {"id": "colegio-guaman-poma", "name": "Colegio Guamán Poma", "fee": "5.00", "aliases": ["colegio guaman poma", "guaman poma"]},
    {"id": "electrocentro", "name": "Electrocentro", "fee": "5.00", "aliases": ["electrocentro"]},

    # --- Tier 6 soles ---
    {"id": "enace-norte", "name": "Enace (zona norte)", "fee": "6.00", "aliases": ["enace norte", "enace terminal wari", "enace"]},
    {"id": "posta-licenciados", "name": "Posta Licenciados", "fee": "6.00", "aliases": ["posta licenciados"]},
    {"id": "mecanicos", "name": "Mecánicos", "fee": "6.00", "aliases": ["mecanicos"]},
    {"id": "nazarenas", "name": "Nazarenas", "fee": "6.00", "aliases": ["nazarenas"]},
    {"id": "piscotambo-franja", "name": "Piscotambo (franja)", "fee": "6.00", "aliases": ["piscotambo franja"]},
    {"id": "puente-nuevo", "name": "Puente Nuevo", "fee": "6.00", "aliases": ["puente nuevo"]},

    # --- Tier 7 soles ---
    {"id": "terminal-wari", "name": "Terminal Wari", "fee": "7.00", "aliases": ["terminal wari", "wari terminal"]},
    {"id": "artesanos", "name": "Artesanos", "fee": "7.00", "aliases": ["artesanos"]},
    {"id": "covadonga", "name": "Covadonga", "fee": "7.00", "aliases": ["covadonga"]},
    {"id": "entrada-picota", "name": "Entrada Picota", "fee": "7.00", "aliases": ["entrada picota", "picota"]},
    {"id": "torres", "name": "Torres", "fee": "7.00", "aliases": ["torres"]},
    {"id": "morro-de-arica", "name": "Morro de Arica", "fee": "7.00", "aliases": ["morro de arica"]},
    {"id": "barrios-altos", "name": "Barrios Altos", "fee": "7.00", "aliases": ["barrios altos"]},
    {"id": "posta-belen", "name": "Posta Belén", "fee": "7.00", "aliases": ["posta belen", "belen"]},
    {"id": "puca-cruz", "name": "Puca Cruz", "fee": "7.00", "aliases": ["puca cruz"]},
    {"id": "san-juan", "name": "San Juan", "fee": "7.00", "aliases": ["san juan"]},
    {"id": "sr-de-quinuapata", "name": "Sr. de Quinuapata", "fee": "7.00", "aliases": ["sr de quinuapata", "senor de quinuapata", "quinuapata"]},

    # --- Tier S/9 soles (Upper limit of S/8–9) ---
    {"id": "san-carlos", "name": "San Carlos", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["san carlos"]},
    {"id": "unsch", "name": "UNSCH", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["unsch", "universidad unsch", "universidad san cristobal"]},
    {"id": "aeropuerto", "name": "Aeropuerto", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["aeropuerto"]},
    {"id": "posta-conchopata", "name": "Posta Conchopata", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["posta conchopata", "conchopata"]},
    {"id": "pio-max", "name": "Pío Max", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["pio max"]},
    {"id": "parque-banderas", "name": "Parque Banderas", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["parque banderas", "banderas"]},
    {"id": "puente-ejercito", "name": "Puente Ejército", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["puente ejercito"]},
    {"id": "cementerio", "name": "Cementerio", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["cementerio"]},
    {"id": "plaza-vea", "name": "Plaza Vea", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["plaza vea"]},
    {"id": "santa-ana-alameda", "name": "Santa Ana / Alameda", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["santa ana", "alameda"]},
    {"id": "mirador-acuchimay", "name": "Mirador Acuchimay", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["mirador acuchimay", "acuchimay"]},
    {"id": "las-americas", "name": "Las Américas", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["las americas", "americas"]},
    {"id": "skate-park", "name": "Skate Park", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["skate park"]},
    {"id": "arco-carmen-alto", "name": "Arco Carmen Alto", "fee": "9.00", "fee_range_display": "S/ 8.00 - S/ 9.00", "requires_staff_quote": False, "aliases": ["carmen alto", "arco carmen alto"]},

    # --- Tier S/12 soles (Upper limit of S/10–12) ---
    {"id": "grass-compadre", "name": "Grass Compadre", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["grass compadre"]},
    {"id": "penal-yanamilla", "name": "Penal Yanamilla", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["penal yanamilla", "yanamilla"]},
    {"id": "san-jose-1", "name": "San José 1", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["san jose 1", "san jose"]},
    {"id": "san-jose-2", "name": "San José 2", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["san jose 2"]},
    {"id": "hospital-regional", "name": "Hospital Regional", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["hospital regional"]},
    {"id": "santa-elena", "name": "Santa Elena", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["santa elena"]},
    {"id": "pilacucho", "name": "Pilacucho", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["pilacucho"]},
    {"id": "cuchipampa", "name": "Cuchipampa", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["cuchipampa"]},
    {"id": "andamarca", "name": "Andamarca", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["andamarca"]},
    {"id": "charkikanka", "name": "Charkikanka", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["charkikanka"]},
    {"id": "estadio-americas", "name": "Estadio Américas", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["estadio americas"]},
    {"id": "los-olivos", "name": "Los Olivos", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["los olivos"]},
    {"id": "arco-magisterial", "name": "Arco Magisterial", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["arco magisterial"]},
    {"id": "asoc-tinajeras", "name": "Asoc. Tinajeras", "fee": "12.00", "fee_range_display": "S/ 10.00 - S/ 12.00", "requires_staff_quote": False, "aliases": ["tinajeras", "asoc tinajeras"]},

    # --- Tier S/13 soles (Upper limit of S/11–13) ---
    {"id": "mollepata-1", "name": "Mollepata 1", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["mollepata 1", "mollepata"]},
    {"id": "totora", "name": "Totora", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["totora"]},
    {"id": "totora-2", "name": "Totora 2 / Puentes", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["totora 2", "puentes totora"]},
    {"id": "inti-raymi", "name": "Inti Raymi", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["inti raymi"]},
    {"id": "villa-san-cristobal", "name": "Villa San Cristóbal", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["villa san cristobal"]},
    {"id": "cholo-sotil", "name": "Cholo Sotil", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["cholo sotil"]},
    {"id": "enace-sur", "name": "Enace (zona sur)", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["enace sur"]},
    {"id": "quicapata", "name": "Quicapata", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["quicapata"]},
    {"id": "escuela-policias", "name": "Escuela de Policías", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["escuela de policias", "escuela policias"]},
    {"id": "puma-wasi", "name": "Puma Wasi", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["puma wasi"]},
    {"id": "warpa-pichu", "name": "Warpa Pichu", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["warpa pichu"]},
    {"id": "parque-miraflores", "name": "Parque Miraflores", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["parque miraflores", "miraflores"]},
    {"id": "essalud", "name": "Essalud", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["essalud", "hospital essalud"]},
    {"id": "cruz-roja", "name": "Cruz Roja", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["cruz roja"]},
    {"id": "curva-llamagas", "name": "Curva Llamagas", "fee": "13.00", "fee_range_display": "S/ 11.00 - S/ 13.00", "requires_staff_quote": False, "aliases": ["curva llamagas", "llamagas"]},

    # --- Tier S/18 soles (Upper limit of S/15–18) ---
    {"id": "mollepata-2", "name": "Mollepata 2", "fee": "18.00", "fee_range_display": "S/ 15.00 - S/ 18.00", "requires_staff_quote": False, "aliases": ["mollepata 2"]},
    {"id": "grifo-tambinito", "name": "Grifo Tambinito", "fee": "18.00", "fee_range_display": "S/ 15.00 - S/ 18.00", "requires_staff_quote": False, "aliases": ["grifo tambinito", "tambinito"]},
    {"id": "yanama", "name": "Yanama", "fee": "18.00", "fee_range_display": "S/ 15.00 - S/ 18.00", "requires_staff_quote": False, "aliases": ["yanama"]},

]


class DeliveryZoneRepository(ABC):
    @abstractmethod
    async def list_all(self) -> list[DeliveryZone]:
        pass

    @abstractmethod
    async def get_by_id(self, zone_id: str) -> DeliveryZone | None:
        pass


class InMemoryDeliveryZoneRepository(DeliveryZoneRepository):
    def __init__(self, data: list[dict[str, Any]] | None = None) -> None:
        self._zones: dict[str, DeliveryZone] = {}
        items = data if data is not None else RAW_ZONES_DATA
        for item in items:
            fee_val = Decimal(str(item["fee"])) if item.get("fee") is not None else None
            aliases = item.get("aliases") or []
            zone = DeliveryZone(
                id=item["id"],
                name=item["name"],
                normalized_name=normalize_text(item["name"]),
                aliases=[normalize_text(a) for a in aliases],
                fee=fee_val,
                fee_range_display=item.get("fee_range_display"),
                requires_staff_quote=bool(item.get("requires_staff_quote", False)),
            )
            self._zones[zone.id] = zone

    async def list_all(self) -> list[DeliveryZone]:
        return list(self._zones.values())

    async def get_by_id(self, zone_id: str) -> DeliveryZone | None:
        return self._zones.get(zone_id)


class SupabaseDeliveryZoneRepository(DeliveryZoneRepository):
    def __init__(self, client: Any) -> None:
        self._client = client
        self._fallback = InMemoryDeliveryZoneRepository()

    async def list_all(self) -> list[DeliveryZone]:
        def query() -> list[DeliveryZone]:
            response = self._client.table("delivery_zones").select("*").execute()
            if not response.data:
                return []
            return [
                DeliveryZone(
                    id=str(row["id"]),
                    name=row["name"],
                    normalized_name=row["normalized_name"],
                    aliases=row.get("aliases") or [],
                    fee=Decimal(str(row["fee"])) if row.get("fee") is not None else None,
                    fee_range_display=row.get("fee_range_display"),
                    requires_staff_quote=bool(row.get("requires_staff_quote", False)),
                )
                for row in response.data
            ]
        try:
            zones = await asyncio.to_thread(query)
            if zones:
                return zones
        except Exception:  # noqa: BLE001, S110
            pass

        return await self._fallback.list_all()

    async def get_by_id(self, zone_id: str) -> DeliveryZone | None:
        zones = await self.list_all()
        return next((z for z in zones if z.id == zone_id or z.name == zone_id), None)
