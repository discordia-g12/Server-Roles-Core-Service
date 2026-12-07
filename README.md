# Server-Roles-Core-Service

Servidores, canales, categorías, miembros, roles, permisos, invitaciones y moderación de Discordia. Calcula los
permisos efectivos de cada usuario y se los responde a los demás servicios. Cómo encaja con el resto:
[arquitectura del sistema](https://github.com/discordia-g12/discordia-orchestrator/blob/develop/docs/ARQUITECTURA.md).

## Stack

- **Lenguaje y framework:** Python, FastAPI.
- **Base de datos:** PostgreSQL 16, SQLAlchemy 2 async y Alembic. La base es solo de este servicio; `owner_id` y
  `user_id` son el `sub` de Auth0, sin FK.
- **Mensajería:** RabbitMQ, con Transactional Outbox para publicar.
- **Archivos:** S3 (íconos, banners y emojis de servidor).

## Requisitos

- Docker.
- Para correrlo desde el host: Python 3.12 (la versión del CI; la imagen usa 3.15).
- RabbitMQ solo para los workers. S3 solo para subir imágenes. La API anda sin ninguno de los dos.

## Correr en local

Con Docker Compose (Postgres y API con recarga; aplica las migraciones al arrancar):

```bash
docker compose up -d
curl localhost:8080/readyz      # {"status":"ready"}
```

Desde el host:

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
docker compose up -d db
alembic upgrade head
uvicorn app.main:app --reload --port 8080
```

Sin Kong adelante, la identidad se manda a mano en `X-User-Id`:

```bash
curl -X POST localhost:8080/api/v1/servers -H 'X-User-Id: auth0|local-test' -F name="Mi servidor"
curl localhost:8080/api/v1/servers -H 'X-User-Id: auth0|local-test'
```

Workers, opcionales y desde el host. Sin ellos la API funciona y los eventos esperan en la base:

```bash
docker run -d --name server-roles-rabbitmq -p 5672:5672 -p 15672:15672 \
  -e RABBITMQ_DEFAULT_USER=admin -e RABBITMQ_DEFAULT_PASS=admin rabbitmq:3-management-alpine
RABBITMQ_HOST=localhost python -m app.workers.outbox_publisher    # publica el outbox
RABBITMQ_HOST=localhost python -m app.workers.payments_events     # consume nivel de boost y Premium (otra terminal)
```

Para levantarlo con el Gateway y los demás servicios, usar el compose de
[discordia-orchestrator](https://github.com/discordia-g12/discordia-orchestrator) (`deploy/docker-compose.yml`).

## Configuración

Se leen del entorno o de `.env` (el entorno tiene prioridad).

| Variable | Default | Descripción |
|---|---|---|
| `DATABASE_HOST` | obligatoria | Host de PostgreSQL |
| `DATABASE_PORT` | `5432` | Puerto de PostgreSQL |
| `DATABASE_NAME` / `DATABASE_USER` / `DATABASE_PASSWORD` | obligatorias | Base y credenciales |
| `ENVIRONMENT` | `development` | En `development`, SQLAlchemy loguea las consultas |
| `HOST` / `PORT` | `0.0.0.0` / `8080` | Están en la configuración, pero el puerto real lo fija el comando de `uvicorn` |
| `RABBITMQ_HOST` / `RABBITMQ_PORT` | `rabbitmq` / `5672` | Broker de los workers |
| `RABBITMQ_USER` / `RABBITMQ_PASSWORD` | `admin` / `admin` | Credenciales del broker |
| `RABBITMQ_EXCHANGE` | `server.events` | Exchange donde se publican los eventos |
| `PAYMENTS_EXCHANGE` | `payments.events` | Exchange de Payments que se consume |
| `PAYMENTS_QUEUE` | `server_roles_payments_events` | Cola del consumidor (la DLQ agrega `.dlq`) |
| `AWS_REGION` | `us-east-1` | Región del bucket |
| `S3_BUCKET` | vacío | Bucket de imágenes. Sin bucket o sin claves, la subida responde `503` |
| `S3_PUBLIC_BASE_URL` | `https://<bucket>.s3.<region>.amazonaws.com` | Base de las URLs públicas |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | vacío | Claves del usuario IAM del servicio. No se commitean |

## Tests

```bash
ruff check .                              # lint
bandit -r app -ll                         # SAST
alembic check                             # modelos y migraciones coinciden (con la base migrada)
pytest --cov=app --cov-fail-under=70      # tests y cobertura
```

Los tests necesitan PostgreSQL (`docker compose up -d db` y el `.env` de ejemplo): crean y borran la base
`<DATABASE_NAME>_test`. No necesitan RabbitMQ ni S3.

Migraciones: `alembic upgrade head`, `alembic revision --autogenerate -m "..."` y `alembic downgrade -1`. Revisar
lo que genera `autogenerate`.

## API

Swagger en `http://localhost:8080/docs` (OpenAPI en `/openapi.json`). Salud: `/livez` (sin I/O) y `/readyz`
(verifica la base).

Las rutas públicas cuelgan de `/api/v1` y las que actúan en nombre de un usuario exigen `X-User-Id`, que agrega
Kong. El servicio confía en ese header: en producción no se expone sin Kong adelante.

| Recurso | Rutas |
|---|---|
| Servidores | `/servers`: crear, listar los propios, editar, borrar, salir (`/leave`) y en común con otro usuario (`/mutual/{user_id}`) |
| Apariencia | `/servers/{id}/icon`, `/banner`, `/vanity-invite`, `/emojis` |
| Canales y categorías | `/servers/{id}/channels` y `/categories` (con `/order`); permisos por rol en `/channels/{channel_id}/permissions/roles` |
| Roles | `/servers/{id}/roles`: crear, editar, ordenar, borrar, permisos, rol por defecto y miembros |
| Miembros y moderación | `/servers/{id}/members`, `/bans`, `/mutes`, `/banned-words`; crecimiento en `/metrics/member-growth` |
| Invitaciones | `/servers/{id}/invites`, `/invites/{code}` y `/invites/{code}/join` |
| Transferencia de propiedad | `/servers/{id}/transfers` |
| Backoffice (`X-User-Role: staff`) | `/admin/servers`: listar, suspender, levantar la suspensión y eliminar |

Un servidor suspendido responde `403` `server-suspended` en todas sus rutas salvo salir
([ADR-002](docs/ADR-002-suspension-de-servidores.md)). Algunos beneficios dependen del nivel de boost: ícono animado
y emojis personalizados (nivel 1; sin boost hoy hay 0 lugares, valor provisorio en `app/core/emojis.py`), banner
(nivel 2) e invitación propia (nivel 3).

### Endpoints internos

Bajo `/internal`. **No pasan por Kong y no tienen autenticación:** solo se llega por la red entre nodos.

| Ruta | Quién | Para qué |
|---|---|---|
| `GET /channels/{id}/access` | Chat | Si ve el canal, qué puede hacer en él, nivel de boost y si tiene Premium |
| `GET /users/{id}/premium` | Chat | Si tiene Premium y hasta cuándo (adjuntos en mensajes directos) |
| `GET /users/{id}/visible-channels` | Chat | Canales visibles y roles (no leídos, menciones, búsqueda) |
| `GET /servers/{id}/member-ids` | Chat | Avisar cambios del servidor |
| `POST /channels/{id}/check-message` | Chat | Palabras prohibidas y emojis antes de guardar un mensaje (`user_id` para los de Premium) |
| `GET /channels/{id}/emojis/{emoji_id}` | Chat | Validar una reacción con emoji personalizado (`?user_id=` para los de Premium) |
| `GET /channels/{id}/can-send` | Chat (versiones viejas) | Deprecado, reemplazado por `access` |
| `GET /channels/{id}/can-connect` | Voice | Entrar a una llamada y qué puede publicar |
| `POST /channels/{id}/viewers` | Notification | Filtrar quiénes ven el canal |
| `GET /servers/{id}/roles/{role_id}/member-ids` | Notification | Menciones de rol |
| `GET /servers/{id}/members/{user_id}/permissions` | Notification | Permisos de moderación |
| `GET /metrics/servers` y `/metrics/servers/{id}` | Notification | Métricas del backoffice y por servidor. Los servidores borrados no se cuentan |

### Eventos

Publica en el exchange `server.events` (topic); la routing key es el tipo de evento. Entrega *at-least-once*: los
consumidores deduplican por `message_id`.

| Eventos | Consumidores |
|---|---|
| `member.joined`, `.left`, `.kicked`, `.banned`, `.unbanned`, `.muted`, `.unmuted`, `.role_assigned`, `.role_removed` | Chat; Voice (`left`, `kicked`, `banned`); Notification (auditoría) |
| `role.created`, `.updated`, `.deleted`, `.permissions_updated`, `.channel_permissions_updated` | Chat; Notification |
| `server.updated`, `.deleted`, `.suspended`, `.unsuspended` | Chat (salvo `unsuspended`); Voice (salvo `updated`); Notification |
| `server.ownership_transferred`, `.banned_words_updated`, `.emojis_updated` | Notification |
| `channel.created`, `.updated`, `.deleted` | Notification; Chat (`deleted`) |
| `category.created`, `.updated`, `.deleted`, `channels.reordered`, `categories.reordered` | Notification (`category.*`); los `reordered` no tienen consumidor en el backend |

Consume de `payments.events`, en una sola cola (`PAYMENTS_QUEUE`):

- `server.boost_level_changed`: actualiza el nivel de boost del servidor.
- `premium.activated` y `premium.renewed`: guarda hasta cuándo el usuario tiene Premium (`user_premium`), quedándose
  con la fecha mayor. Con Premium, en mensajes y reacciones se pueden usar emojis animados y los de cualquier
  servidor del que sea miembro; sin Premium, solo los estáticos del servidor del canal (403 `premium-required` en
  reacciones). Si Chat no manda `user_id`, queda la regla de antes (los del servidor, animados o no).

Los dos son idempotentes y lo que no se puede procesar va a la DLQ.

## Estructura

```text
app/
├── api/           rutas, identidad (deps.py) y guard de suspensión (guards.py)
├── services/      lógica de negocio
├── repositories/  acceso a datos y outbox
├── models/        un archivo por tabla
├── schemas/       modelos de Pydantic
├── workers/       publicador del outbox y consumidor de Payments
├── core/          configuración y cálculo de permisos
└── db/            engine y sesión
alembic/           migraciones
tests/
```

## Deploy

- **CI** ([`.github/workflows/ci.yml`](.github/workflows/ci.yml), push y PR a `main` y `develop`): ruff, bandit,
  migraciones y pytest con cobertura mínima de 70 %. En push construye la imagen y la publica en
  `ghcr.io/discordia-g12/server-roles-service`.
- **CD** (push a `main`): el workflow del orquestador despliega la API y los dos workers en el nodo edge, y vuelve a
  la versión anterior si no quedan sanos.
- La imagen arranca solo `uvicorn`: las migraciones las corre el comando del compose.

## Documentación

- [ADR-001: Permisos como bitmask](docs/ADR-001-permisos-como-bitmask.md) — modelo de roles, excepciones por canal y dueño.
- [ADR-002: Suspensión de servidores](docs/ADR-002-suspension-de-servidores.md) — bloqueo, eventos y qué ve un miembro.
- [ADR-003: Métricas de crecimiento de miembros](docs/ADR-003-metricas-de-crecimiento-de-miembros.md) — eventos de alta y baja y serie diaria calculada al consultar.
