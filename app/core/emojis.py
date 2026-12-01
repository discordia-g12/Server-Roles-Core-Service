"""Reglas de los emojis personalizados de un servidor."""

import re
import uuid

# PENDIENTE DE DEFINIR por el equipo: la CONSIGNA no dice cuántos emojis tiene un servidor sin boost, solo que el
# nivel 1 de boost da "+20 slots". Valor provisorio:
EMOJI_BASE_SLOTS = 0
EMOJI_BOOST_SLOTS = 20  # nivel 1 de boost (5 boosts), los niveles 2 y 3 no dan emojis extra en la consigna
EMOJI_BOOST_LEVEL = 1

EMOJI_NAME_MIN_LENGTH = 2
EMOJI_NAME_MAX_LENGTH = 32
_NAME_PATTERN = re.compile(rf"^[A-Za-z0-9_]{{{EMOJI_NAME_MIN_LENGTH},{EMOJI_NAME_MAX_LENGTH}}}$")


def emoji_slots(boost_level: int) -> int:
    """Cuántos emojis activos puede tener el servidor con ese nivel de boost."""
    return EMOJI_BASE_SLOTS + (EMOJI_BOOST_SLOTS if boost_level >= EMOJI_BOOST_LEVEL else 0)


def clean_emoji_name(name: str | None) -> str | None:
    """El nombre sin espacios de los costados ni los dos puntos de `:nombre:`, o None si no es válido
    (2 a 32 letras, números o guiones bajos)."""
    cleaned = (name or "").strip().strip(":")
    return cleaned if _NAME_PATTERN.match(cleaned) else None


def normalize_emoji_name(name: str) -> str:
    """Para comparar: `Pelota` y `pelota` son el mismo emoji."""
    return name.lower()


# Un emoji personalizado dentro del texto de un mensaje: `<:nombre:id>`, o `<a:nombre:id>` si es animado
EMOJI_TOKEN_PATTERN = re.compile(
    rf"<a?:([A-Za-z0-9_]{{{EMOJI_NAME_MIN_LENGTH},{EMOJI_NAME_MAX_LENGTH}}}):"
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})>"
)


def extract_emoji_tokens(content: str) -> list[tuple[str, uuid.UUID]]:
    """Los emojis personalizados del texto como (nombre, id), uno por cada aparición y en orden."""
    return [(name, uuid.UUID(emoji_id)) for name, emoji_id in EMOJI_TOKEN_PATTERN.findall(content)]


def extract_emoji_ids(content: str) -> list[uuid.UUID]:
    """Los ids de los emojis personalizados que menciona el texto, sin repetir y en orden de aparición."""
    return list(dict.fromkeys(emoji_id for _, emoji_id in extract_emoji_tokens(content)))


def strip_emoji_tokens(content: str) -> str:
    """El texto sin los tokens de emojis personalizados (cada uno queda como un espacio): lo que escribió la
    persona, sin el nombre del emoji, que lo eligió quien lo subió al servidor."""
    return EMOJI_TOKEN_PATTERN.sub(" ", content)
