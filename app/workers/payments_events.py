"""
Consumidor de payments.events: aplica el nivel de boost de cada servidor (ADR-008 de Payments) y hasta cuándo
tiene Premium cada usuario (ADR-011 de Payments).

- Cola propia y durable (`server_roles_payments_events`), atada a `server.boost_level_changed`,
  `premium.activated` y `premium.renewed`. Cada routing key tiene su handler.
- Cada mensaje se procesa en su transacción y se confirma (ack) después del commit. Si el proceso se corta antes,
  RabbitMQ lo vuelve a entregar: los dos handlers son idempotentes (ignoran lo repetido y lo viejo).
- Un mensaje que no se puede procesar (mal formado, o falla la base) va a la DLQ `server_roles_payments_events.dlq`
  en vez de reintentarse para siempre y trabar la cola. Se puede revisar y volver a mandar desde el panel de
  RabbitMQ.

Corre en su propio contenedor (`server-roles-payments-consumer`, misma imagen que la API):
`python -m app.workers.payments_events`. Toca /tmp/payments-events-heartbeat cada 10 s mientras está conectado; el
healthcheck del contenedor falla si tiene más de 30 s.
"""

import asyncio
import json
import logging
import signal
from pathlib import Path

import aio_pika
from aio_pika.abc import AbstractIncomingMessage

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.services.boost_level import apply_boost_level, parse_boost_level_changed
from app.services.premium import PREMIUM_ROUTING_KEYS, apply_premium, parse_premium_event

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("payments_events")

BOOST_ROUTING_KEY = "server.boost_level_changed"
ROUTING_KEYS = (BOOST_ROUTING_KEY, *PREMIUM_ROUTING_KEYS)
HEARTBEAT = Path("/tmp/payments-events-heartbeat")  # nosec B108 # archivo de liveness dentro del contenedor
HEARTBEAT_INTERVAL_SECONDS = 10
RECONNECT_DELAY_SECONDS = 5


async def _boost_level(db, payload: dict, message_id: str | None) -> None:
    change = parse_boost_level_changed(payload)
    changed = await apply_boost_level(db, change)
    logger.info(
        "Nivel de boost de %s: %s (%s, message_id=%s)",
        change.server_id,
        change.level,
        "aplicado" if changed else "sin cambios",
        message_id,
    )


async def _premium(db, payload: dict, message_id: str | None) -> None:
    period = parse_premium_event(payload)
    await apply_premium(db, period)
    logger.info("Premium de %s hasta %s (message_id=%s)", period.user_id, period.premium_until, message_id)


HANDLERS = {BOOST_ROUTING_KEY: _boost_level, **dict.fromkeys(PREMIUM_ROUTING_KEYS, _premium)}


async def handle_message(message: AbstractIncomingMessage, sessions=AsyncSessionLocal) -> None:
    """Procesa un mensaje. Si lanza, `message.process` lo rechaza sin reencolar (va a la DLQ)."""
    async with message.process(requeue=False):
        handler = HANDLERS.get(message.routing_key)
        if handler is None:
            raise ValueError(f"Routing key sin handler: {message.routing_key}")
        payload = json.loads(message.body)
        async with sessions() as db:
            await handler(db, payload, message.message_id)


async def _declare(channel: aio_pika.abc.AbstractChannel) -> aio_pika.abc.AbstractQueue:
    # El mismo exchange que declara Payments (topic, durable): declararlo acá también no falla si ya existe
    exchange = await channel.declare_exchange(settings.payments_exchange, aio_pika.ExchangeType.TOPIC, durable=True)
    dlq_name = f"{settings.payments_queue}.dlq"
    await channel.declare_queue(dlq_name, durable=True)
    queue = await channel.declare_queue(
        settings.payments_queue,
        durable=True,
        # Un mensaje rechazado va a la DLQ por el exchange por defecto
        arguments={"x-dead-letter-exchange": "", "x-dead-letter-routing-key": dlq_name},
    )
    for routing_key in ROUTING_KEYS:
        await queue.bind(exchange, routing_key=routing_key)
    return queue


async def run(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            connection = await aio_pika.connect_robust(settings.rabbitmq_url)
        except Exception as exc:
            logger.warning("No se pudo conectar a RabbitMQ (%s); se reintenta en %ss", exc, RECONNECT_DELAY_SECONDS)
            await _wait(stop, RECONNECT_DELAY_SECONDS)
            continue

        async with connection:
            channel = await connection.channel()
            await channel.set_qos(prefetch_count=10)
            queue = await _declare(channel)
            await queue.consume(handle_message)
            logger.info("Escuchando %s en la cola %s", ", ".join(ROUTING_KEYS), settings.payments_queue)
            while not stop.is_set():
                if not connection.is_closed:
                    HEARTBEAT.touch()
                await _wait(stop, HEARTBEAT_INTERVAL_SECONDS)


async def _wait(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def main() -> None:
    """docker stop manda SIGTERM: deja de consumir y sale (lo no confirmado lo vuelve a entregar RabbitMQ)."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await run(stop)


if __name__ == "__main__":
    asyncio.run(main())
