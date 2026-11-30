import re
import unicodedata


def normalize(text: str) -> str:
    """Minúscula, sin tildes y con los espacios colapsados: 'Pálabra  MALA' -> 'palabra mala'."""
    decomposed = unicodedata.normalize("NFKD", text)
    without_marks = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(without_marks.casefold().split())


def find_banned_words(content: str, normalized_words: list[str]) -> list[str]:
    """Palabras de la lista que aparecen en `content`, completas (no dentro de otra palabra)."""
    if not normalized_words:
        return []
    alternatives = "|".join(re.escape(word) for word in sorted(set(normalized_words), key=len, reverse=True))
    pattern = re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)")
    return sorted({match.group(0) for match in pattern.finditer(normalize(content))})
