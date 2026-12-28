# Despliegue en un servidor (VPS)

En un servidor OpenRun está encendido 24 h (la rutina diaria se ejecuta aunque el Mac esté apagado), con HTTPS y accesible desde cualquier sitio.

## Imagen

Se construye desde el `Dockerfile` del repositorio (un contenedor: API + web compilada; amd64 y arm64). No hay imagen pública que descargar, así que el primer arranque tarda unos minutos. Con Docker Compose, desde un clon del repo:

```bash
cp .env.example .env    # pon al menos OPENRUN_PASSWORD (12+ caracteres)
docker compose up -d    # http://localhost:8000; delante, un proxy con HTTPS (Caddy, Traefik, Coolify…)
```

Los datos viven en el volumen `/data`:

| Ruta | Contenido |
|---|---|
| `/data/openrun.db` | Base de datos SQLite (modo WAL) |
| `/data/garmin/` | Tokens de sesión de Garmin |
| `/data/secret.key` | Clave para firmar sesiones (se genera sola) |
| `/data/backups/` | Copia diaria de la base de datos (14 días) |
| `/data/vapid.pem` | Clave de las notificaciones push (se genera sola; si se borra, cada móvil tiene que volver a activarlas) |
| `/data/garmin/users/<id>/` | Tokens de Garmin de cada usuario (el administrador usa `/data/garmin/`) |

El contenedor corre sin root (uid 1000), con `TZ=Europe/Madrid` y healthcheck en `/api/health`.

## Variables de entorno

| Variable | Obligatoria | Uso |
|---|---|---|
| `OPENRUN_PASSWORD` | Sí | Contraseña **inicial** de la cuenta de administrador (solo se usa al crearla; luego se cambia en *Ajustes › Tu cuenta*). **Mínimo 12 caracteres**: si no, el servidor no arranca |
| `OPENRUN_ADMIN_USER` | No | Usuario de la cuenta de administrador (por defecto `admin`). La cuenta se crea en el primer arranque y se queda con los datos que hubiera |
| `OPENRUN_OPEN_SIGNUP` | No | `1` permite registrarse sin invitación. Por defecto `0`: solo con enlace de invitación |
| `OPENRUN_VAPID_SUB` | No | Contacto para los servicios de notificaciones push (`mailto:…`). Las claves VAPID se generan solas en `/data/vapid.pem` |
| `OPENRUN_API_TOKEN` | No | Token de todo el servidor que actúa como administrador (≥ 32 caracteres). Cada usuario puede crear su token personal para el MCP en *Ajustes › Coach* |
| `OPENRUN_PUBLIC_URL` | Recomendada | `https://run.tudominio.com` (se muestra en *Ajustes* y en la config del MCP) |
| `OPENRUN_OPERATOR`, `OPENRUN_CONTACT`, `OPENRUN_HOSTING` | Recomendadas | Responsable de los datos, contacto y empresa de alojamiento (con país). Aparecen en las páginas públicas `/privacy` y `/terms` |
| `ANTHROPIC_API_KEY` / `OPENRUN_PROVIDER` / `GEMINI_API_KEY` / `NVIDIA_API_KEY` / `OPENRUN_MODEL` | No | Coach IA dentro de la app (`OPENRUN_PROVIDER=nvidia` para el plan gratuito de NVIDIA) |
| `OPENRUN_MODEL_FALLBACKS` / `OPENRUN_REASONING_EFFORT` | No | Modelos de respaldo (separados por comas) y nivel de razonamiento; con NVIDIA por defecto `openai/gpt-oss-20b` y `low` (primera palabra en ~5 s en vez de 15–70 s) |
| `OPENRUN_CHAT` | No | `0` desactiva y oculta el chat del coach para todos. Los comentarios diarios y semanales con IA siguen activos y los mensajes guardados se conservan |
| `OPENRUN_AI_DAILY_LIMIT` | No | Peticiones diarias al coach IA por usuario (por defecto 40; los administradores sin límite). Se cambia por usuario en *Ajustes › Usuarios* |
| `OPENRUN_BACKUP_B2_KEY_ID`, `OPENRUN_BACKUP_B2_KEY`, `OPENRUN_BACKUP_B2_BUCKET`, `OPENRUN_BACKUP_PASSPHRASE` | No | Copias cifradas en Backblaze B2 (ver [Copias fuera del servidor](#copias-fuera-del-servidor-backblaze-b2)) |
| `OPENRUN_DATABASE_URL` | No | Base de datos externa (p. ej. `postgresql+psycopg://…`); por defecto SQLite en `/data` |

En la imagen ya vienen `OPENRUN_TRUST_LOCAL=0` (detrás de un proxy nada es «local») y `OPENRUN_TRUST_PROXY=1` (IP real y HTTPS desde las cabeceras de Traefik).

Genera secretos con:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(24))"   # contraseña
python3 -c "import secrets; print(secrets.token_urlsafe(40))"   # API token
```

## Copias fuera del servidor (Backblaze B2)

La copia diaria de `/data/backups/` está en el mismo disco: protege de errores, no de perder el servidor. Con estas variables, cada copia diaria se comprime, se cifra con AES-256-GCM (clave derivada con scrypt de tu frase) y se sube a un bucket de Backblaze B2. Backblaze solo ve datos cifrados. Se guardan las 30 últimas.

1. En Backblaze, crea un bucket **privado** y una application key limitada a ese bucket (lectura y escritura).
2. Configura y reinicia:

| Variable | Valor |
|---|---|
| `OPENRUN_BACKUP_B2_KEY_ID` | keyID de la application key |
| `OPENRUN_BACKUP_B2_KEY` | applicationKey |
| `OPENRUN_BACKUP_B2_BUCKET` | nombre del bucket |
| `OPENRUN_BACKUP_PASSPHRASE` | frase larga. **Guárdala también fuera del servidor**: sin ella las copias no se pueden descifrar |
| `OPENRUN_BACKUP_B2_KEEP` | copias a conservar (por defecto `30`) |

*Ajustes › Usuarios* muestra la última copia local y la externa. Si falla la subida, los administradores reciben un push y `/api/health?deep=1` responde 503.

**Restaurar** (con las mismas variables, por ejemplo dentro del contenedor):

```bash
python -m app.offsite list
python -m app.offsite download latest /data/restaurada.db
```

Para la app, sustituye `openrun.db` por el fichero restaurado (borra también `openrun.db-wal` y `openrun.db-shm`) y vuelve a arrancarla. `python -m app.offsite decrypt <fichero> <salida.db>` descifra una copia descargada desde la web de B2.

## Sesión de Garmin

Si el servidor usa un [conector](../connectors.md) (`OPENRUN_CONNECTOR_URL` y `OPENRUN_CONNECTOR_KEY`), cada persona se conecta en la propia página de Garmin y esta sección no se aplica.

Solo se guardan los tokens de la sesión, nunca la contraseña. En *Ajustes › Datos › Garmin Connect*:

- **Desconectado**: no hay sesión guardada. Conecta con normalidad.
- **Sesión rechazada**: Garmin ha rechazado la sesión guardada. Pulsa *Volver a conectar*; la anterior se conserva hasta que la nueva funciona y queda guardada.
- **No disponible temporalmente**: no se ha podido comprobar (red, límite de peticiones o fichero ilegible). La sesión no se borra. OpenRun lo vuelve a intentar solo (al minuto, o a los 30 si Garmin está limitando) o al pulsar *Reintentar*.

Si pide volver a conectar tras cada reinicio o no puede guardar la sesión: `/data` tiene que ser un volumen persistente, el usuario 1000 del contenedor debe poder escribir en `/data/garmin` y tiene que quedar espacio en disco.

## Usuarios

- Cada usuario tiene sus propios datos: plan, entrenos, actividades, salud, carreras, chat del coach, ajustes y cuenta de Garmin. Toda tabla de datos lleva `user_id` y el filtro se aplica en el ORM (`app/tenancy.py`): una consulta sin usuario en contexto falla en vez de devolver datos de otro.
- Al actualizar desde la versión de un solo usuario, el primer arranque crea el administrador (usuario 1, `OPENRUN_ADMIN_USER`) y le asigna todos los datos existentes. Antes guarda una copia completa en `/data/openrun-pre-multiuser.db`, y la migración va en una sola transacción.
- **Invitar a alguien**: *Ajustes › Usuarios › Crear invitación* → copia el enlace (`https://…/#invitacion=…`) y envíaselo. Sirve una sola vez y caduca en 14 días. Al abrirlo, la persona elige usuario y contraseña (mínimo 10 caracteres) y conecta su Garmin en *Ajustes*.
- **¿Alguien ha olvidado la contraseña?** *Ajustes › Usuarios* › icono de llave junto a su nombre → envíale el enlace (`https://…/#restablecer=…`). Sirve una vez y caduca en 3 días; no hace falta correo.
- Al registrarse, cada persona acepta un aviso de privacidad en lenguaje claro (qué se guarda, dónde, qué se envía a la IA). Desde *Ajustes › Tu cuenta* puede descargar todos sus datos (JSON) o borrar su cuenta con su contraseña.
- El administrador puede borrar cuentas (con todos sus datos) y ve, por usuario, la última conexión, si tiene Garmin conectado y su última sincronización.
- Garmin limita las peticiones por IP y todos los usuarios comparten la del servidor: la rutina diaria y la sincronización intradía procesan como mucho 2 usuarios por minuto, y tras un error 429 se pausan 30 minutos. Los tokens de Garmin se guardan con permisos 0700/0600 (la librería necesita leerlos en claro).
- Un usuario nuevo ve la bienvenida guiada y después un tutorial de un minuto (se puede repetir desde *Ajustes › Tu cuenta › Tutorial*), con instrucciones para instalar la app en su móvil.
- El coach IA (y su API key) es común: cada usuario habla con él sobre sus propios datos. Con NVIDIA gratis el límite es de ~40 peticiones por minuto entre todos. Cada usuario tiene un máximo diario de peticiones (chat, resumen semanal, explicaciones de readiness): `OPENRUN_AI_DAILY_LIMIT`, editable por usuario en *Ajustes › Usuarios*.
- Un usuario nuevo ve una bienvenida guiada en *Hoy* hasta que crea su plan o la salta.
- Cada usuario genera su propio token para el MCP en *Ajustes › Coach › Fuera de la app (MCP)*: solo da acceso a sus datos y se puede regenerar o revocar. `OPENRUN_API_TOKEN` actúa como el administrador.

## Notificaciones

Push del navegador (Web Push con claves VAPID), sin apps de terceros. Cada usuario las activa en *Ajustes › Notificaciones* en cada dispositivo:

- **iPhone**: iOS 16.4 o superior y la app añadida a la pantalla de inicio (desde Safari: Compartir › *Añadir a pantalla de inicio*), abriéndola desde el icono.
- **Android / ordenador**: Chrome, Edge o Firefox, directamente.

Avisos: entreno del día tras la rutina de la mañana, análisis de cada carrera nueva (el servidor revisa Garmin cada ~2 h entre las 9 y las 22 h), resumen semanal los lunes y «Garmin desconectado». Cada tipo se puede apagar.

## Dominio propio

1. En el proveedor del dominio, crea un registro **A** `run.tudominio.com → <IP de tu servidor>` (y AAAA si tienes IPv6). Espera a que resuelva (`dig +short run.tudominio.com`).
2. En Coolify, app OpenRun › *Domains*: cambia el dominio provisional (p. ej. `https://openrun.<ip-con-guiones>.sslip.io`) por `https://run.tudominio.com` (puedes dejar los dos separados por coma durante el cambio). Traefik pide el certificado de Let's Encrypt solo.
3. Cambia la variable `OPENRUN_PUBLIC_URL` a la nueva dirección y redespliega.
4. En el móvil, abre la nueva dirección, inicia sesión, vuelve a añadirla a la pantalla de inicio y reactiva las notificaciones (son por dominio).

## Versiones

La versión instalada aparece al final de *Ajustes* y en `GET /api/health`. Los cambios de cada una, con notas de actualización, están en [CHANGELOG.md](../../CHANGELOG.md) (en inglés). Para actualizar con Docker Compose: `git pull && docker compose up -d --build`. Para volver a una versión anterior: `git checkout vX.Y.Z && docker compose up -d --build`.

## Monitorización

- `GET /api/health` responde siempre (lo usa el healthcheck del contenedor). `GET /api/health?deep=1` comprueba además la base de datos, que el planificador interno siga ejecutándose y que la última copia de seguridad no haya fallado; si algo va mal responde 503 con la lista de problemas.
- GitHub Actions (`.github/workflows/uptime.yml`) llama a `?deep=1` cada hora. En tu fork, guarda tu dirección como *secret* `OPENRUN_URL` del repositorio (así no sale en los logs públicos); sin él no hace nada. Si falla 3 veces seguidas, la ejecución falla y GitHub manda un email al dueño del repositorio. Para recibirlo también en el móvil: instala la app **ntfy**, suscríbete a un tema con un nombre largo y aleatorio y guárdalo como *secret* `NTFY_TOPIC`.
- Si falla la copia de seguridad diaria, los administradores reciben una notificación push.
- `.github/workflows/ci.yml` pasa los tests del backend y compila el frontend en cada push.

## Seguridad

- Toda la API pide sesión (usuario y contraseña) o el API token; solo `/api/health`, el login y el registro con invitación son públicos.
- Contraseñas guardadas con scrypt; se rechazan las más fáciles. Sesiones firmadas que caducan a los 90 días. Cambiar la contraseña, o *Ajustes › Tu cuenta › Cerrar sesión en mis otros dispositivos*, cierra las demás.
- Máximo 10 intentos fallidos (login o códigos) por dirección y 50 por cuenta cada 10 minutos. La dirección es la última de `X-Forwarded-For`: tiene que haber un solo proxy delante.
- En un servidor público cada usuario tiene un límite de peticiones y de tamaño de subida (`OPENRUN_MAX_UPLOAD_MB` para importar historial).
- Se rechazan los cambios pedidos desde otras webs y los archivos comprimidos que se expanden sin medida.
- Importar un GPX por URL solo descarga `https://` de direcciones públicas (nada de la red interna) y como mucho 8 MB. Las notificaciones solo se envían a los servicios push de Google, Mozilla, Apple y Microsoft.
- Cookie `Secure` + `HttpOnly`, HSTS, Content-Security-Policy estricta y cabeceras anti-clickjacking.
- En el propio servidor: SSH solo con claves, cortafuegos del proveedor (Docker se salta `ufw`), actualizaciones de seguridad con reinicio cuando lo pidan y copias cifradas fuera.

## Base de datos: ¿SQLite o Postgres?

SQLite en el volumen es suficiente para un solo atleta: cero mantenimiento, sin RAM extra y copia diaria automática. Postgres solo compensa con varios usuarios o varias instancias; en ese caso basta `OPENRUN_DATABASE_URL` (el driver ya va incluido; la base debe ser UTF-8). No reutilices la base de datos de otra app.

## Migrar los datos desde el Mac

1. Para OpenRun en el Mac (`launchctl unload ~/Library/LaunchAgents/com.openrun.server.plist`) para que nada escriba mientras copias.
2. Copia `~/.openrun/openrun.db` y `~/.openrun/garmin/` al volumen `/data` del contenedor (propietario uid 1000).
3. Arranca el contenedor. Garmin sigue conectado con los tokens copiados: mejor que iniciar sesión desde la IP del servidor, que Garmin puede bloquear o pedir verificación.

**Solo una instancia**: si OpenRun sigue arrancando en el Mac, las dos harían la rutina y enviarían entrenos al reloj por duplicado. Desinstala el arranque automático del Mac tras migrar.

## Coach en Claude Desktop (MCP) contra el servidor

El MCP se ejecuta en tu ordenador y llama a la API del servidor con tu token personal (*Ajustes › Coach › Fuera de la app (MCP)* › *Generar token*; esa pantalla te da la configuración lista para copiar). Con Docker, construye antes la imagen en tu ordenador (una vez, y de nuevo para actualizarla):

```bash
docker build -t openrun:local https://github.com/mandel2000/openrun.git
```

```json
{ "mcpServers": { "openrun": {
  "command": "docker",
  "args": ["run", "-i", "--rm", "-e", "OPENRUN_URL", "-e", "OPENRUN_API_TOKEN",
           "openrun:local", "python", "-m", "app.mcp_server"],
  "env": { "OPENRUN_URL": "https://run.tudominio.com", "OPENRUN_API_TOKEN": "or_…" } } } }
```

Otras opciones (desde un clon del repo, Gemini CLI, herramientas disponibles): [docs/mcp.md](../mcp.md).

## Coolify

Recurso nuevo → repositorio Git (este repo) → *Dockerfile* o *Docker Compose* → puerto 8000 → variables de entorno de arriba → dominio (certificado Let's Encrypt automático) → volumen persistente en `/data`.

Redesplegar tras un `git push`: botón *Redeploy* en Coolify, un webhook de GitHub, o la API de Coolify:

```bash
curl -s -X POST -H "Authorization: Bearer $COOLIFY_TOKEN" -H "Content-Type: application/json" \
  http://<coolify-host>:8000/api/v1/deploy -d '{"uuid":"<app-uuid>"}'
```
