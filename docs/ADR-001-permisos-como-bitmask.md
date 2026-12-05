# ADR-001: Permisos como bitmask

- **Estado:** Aceptado
- **Fecha:** 08/09/2026

## Contexto

El [ADR 0003](https://github.com/discordia-g12/org-docs/blob/main/docs/architecture/decisions/0003-database-per-service-strategy.md)
del sistema define las tablas `roles` y `permissions` de esta base, pero no cómo se relacionan. Hacía falta un
modelo que:

- responda "¿este usuario puede hacer X en este canal?" de forma barata: se consulta en la API y en cada acción de
  chat y voz;
- soporte excepciones por canal, por rol o por miembro, como Discord.

## Decisión

- Cada permiso es **un bit** de un `BIGINT`. `roles.permissions_bitmask` guarda lo que da el rol; un miembro tiene la
  unión (`OR`) de sus roles.
- La tabla `permissions` es solo un catálogo (bit, nombre, descripción) que se siembra por migración. El chequeo no
  la consulta: los bits viven en `app/core/permissions.py`.
- `channel_permission_overrides` guarda `allow_bitmask` y `deny_bitmask` por canal, atados a un rol **o** a un
  miembro (nunca ambos, por `CheckConstraint`).
- Cálculo en un canal: primero las excepciones de rol y después las del miembro, que las pisan:
  `efectivo = (base & ~deny) | allow`.
- **El dueño no es un rol:** si `user_id == servers.owner_id` tiene todos los permisos, sin mirar bitmasks. Así no
  puede perder acceso porque alguien edite o borre un rol. `ADMINISTRATOR` también da todos.
- Al crear un servidor se crea un rol por defecto (`is_default`) con permisos básicos
  (`DEFAULT_ROLE_PERMISSIONS`); todo miembro lo recibe al unirse.

## Alternativas descartadas

- **Una fila por permiso otorgado (`role_permissions`):** cada chequeo necesita un JOIN o `EXISTS` y genera cientos
  de filas por servidor, para un conjunto de permisos fijo y conocido.
- **Una columna booleana por permiso:** cada permiso nuevo exige cambiar el esquema.
- **Rol "admin" editable para el dueño:** cualquiera con `MANAGE_ROLES` podría editarlo o borrarlo.

## Consecuencias

- El chequeo es una operación de bits en memoria. El modelo es el mismo que usa Discord, la referencia del TP.
- Hay lugar para 64 permisos (hoy 24). Pasarlos requeriría un segundo bitmask u otro tipo de columna.
- Un permiso nuevo hay que agregarlo en dos lugares (`Permission` y una migración del catálogo); pueden
  desincronizarse.
- En SQL los permisos no se leen sin decodificar el bitmask.
