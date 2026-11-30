"""
Beneficios de los niveles de boost que aplica Server-Roles (ADR-001 de Payments §2.10). El nivel lo decide Payments
y llega con el evento server.boost_level_changed (app/workers/payments_events.py).
"""

MAX_BOOST_LEVEL = 3

# Nivel 1: el ícono del servidor puede ser animado (GIF o WebP animado)
ANIMATED_ICON_LEVEL = 1
# Nivel 2: banner del servidor
BANNER_LEVEL = 2
# Nivel 3: URL de invitación propia (vanity URL). Si el servidor baja del nivel, se libera
VANITY_INVITE_LEVEL = 3
