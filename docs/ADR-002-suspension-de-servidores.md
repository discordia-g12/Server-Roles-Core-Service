# ADR-002: Suspensión de servidores por el staff

- **Estado:** Aceptado
- **Fecha:** 08/11/2026

## Contexto

La consigna pide "Suspender servidor completo": el staff bloquea la actividad de un servidor mientras investiga una
denuncia, **sin borrar su contenido** (CA 1), y después puede levantar la suspensión (CA 2).

Un servidor se usa por tres caminos y los tres tienen que cerrarse: la API REST de este servicio, el chat y la voz
(que consultan el acceso por `/internal`) y las conexiones ya abiertas.

## Decisión

- Se suspende **solo por id**: el nombre no es único.
- Estado en `servers.suspended_at`, `suspended_by` y `suspension_reason` (motivo obligatorio). No se toca el
  contenido.
- Endpoints solo staff bajo `/api/v1/admin/servers`. Kong exige el rol y el servicio vuelve a chequear
  `X-User-Role` ([ADR-002 del Gateway](https://github.com/discordia-g12/Gateway/tree/main/docs)).
- **Un único guard a nivel router** (`app/api/guards.py`): toda ruta con `{server_id}` responde `403`
  `server-suspended`. Única excepción: salir del servidor.
- El cálculo de acceso a canales (`ChannelAccessService`) responde el mismo `403`, así quedan cerrados chat y voz.
  Tampoco se puede entrar por invitación.
- Las conexiones abiertas se cortan con los eventos `server.suspended` y `server.unsuspended`, por el Outbox.
- Quedan afuera **todos, incluido el dueño**: la suspensión es de la plataforma.
- El servidor **sigue en la lista** del miembro (`is_suspended: true`), sin canales ni categorías, y los clientes
  muestran un cartel "suspended".

## Alternativas descartadas

- **Suspender por nombre:** ambiguo con nombres repetidos; se puede suspender el servidor equivocado.
- **Chequear en cada servicio de dominio:** una ruta nueva podría quedar abierta.
- **Bloquear en Kong:** no sabe qué servidores están suspendidos sin preguntar en cada request, y chat y voz no
  consultan permisos a través de Kong.
- **Ocultar el servidor de la lista:** el miembro no distinguiría una suspensión de una expulsión o un borrado.
- **Borrar o archivar el contenido:** la consigna pide conservarlo.

## Consecuencias

- Una consulta más (por clave primaria) en cada ruta de un servidor.
- El dueño no puede administrar un servidor suspendido; solo salir.
- Chat y Voz tienen que consumir los eventos, y los clientes reconocer `is_suspended`, el `403` y el cierre del
  WebSocket.
