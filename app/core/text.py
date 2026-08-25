import re
import unicodedata


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", value.casefold()).strip()


def normalize_quechua_spanish(value: str) -> str:
    """Normalizes Quechua and Spanish location names in Huamanga:
    - Strips accents and lowers case
    - Converts Quechua phonemes: cc/qu/q -> k, hu/gu -> w, ll -> y, v -> b, z/x -> s
    - Strips non-alphanumeric characters
    """
    if not value:
        return ""
    norm = normalize_text(value).lower()
    norm = norm.replace("cc", "k").replace("qu", "k").replace("q", "k")
    norm = norm.replace("hu", "w").replace("gu", "w")
    norm = norm.replace("ll", "y")
    norm = norm.replace("v", "b")
    norm = norm.replace("z", "s").replace("x", "s")
    return "".join(c for c in norm if c.isalnum())

