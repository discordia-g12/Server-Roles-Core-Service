# ADR-003: Métricas de crecimiento de miembros del servidor

- **Estado:** Aceptado. Antes ADR 0012 de la organización; se movió acá porque solo involucra a este servicio.
- **Fecha:** 10/11/2026

## Contexto
La historia #72 pide que quien administra un servidor vea la evolución de sus miembros día a día en un período elegido. Restricciones:

- `server_members` solo guarda el estado actual: no hay fecha ni causa de las bajas (abandono, expulsión, baneo).
- Solo pueden verlo el propietario y quienes tienen `MANAGE_SERVER` o `ADMINISTRATOR`.
- Tiene que verse igual en web y mobile.

## Decisión
1. **Tabla append-only `server_member_events` en Server-Roles** (Postgres): `server_id`, `user_id`, `event_type` (`joined`, `left`, `kicked`, `banned`) y `created_at`, con índice `(server_id, created_at)`.
2. **El evento se registra en la misma transacción** que cada operación: crear el servidor (el propietario entra como `joined`), aceptar una invitación, abandonar, expulsar y banear.
3. **La migración hace backfill:** crea un `joined` por cada miembro existente.
4. **La serie se calcula en cada consulta.** Se parte de los eventos anteriores al inicio del período (si no hay, del conteo actual) y se acumula día a día, con altas y bajas. Acepta `?days=7|14|30` (por defecto 30) o `start_date` y `end_date`.
5. **Acceso:** `GET /api/v1/servers/{server_id}/metrics/member-growth`. Sin permisos, 403; servidor inexistente, 404.
6. **Clientes:** hook `useMemberGrowthQuery` en `@discordia/core` y un gráfico en web y en Ajustes del servidor de mobile.

## Alternativas descartadas
- **Snapshots diarios por cron:** agregan un proceso programado que sincronizar en desarrollo y en cada deploy, y no dicen la causa de cada baja.

## Consecuencias
- Sin batch ni workers, y con trazabilidad de cuándo y por qué entró o salió cada miembro.
- La tabla crece con la rotación de miembros.
- Cada consulta recorre los eventos del período; los índices lo mantienen barato con los tamaños actuales (sin medir con carga).
