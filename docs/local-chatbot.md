# Chatbot local: validación del entorno

## Paso 1: completado

- Entorno validado: MacBook Pro M1 Max con 32 GB de memoria unificada, Ollama en la Mac
  y FastAPI en el contenedor DEV. El contenedor llega a Ollama mediante
  `http://host.docker.internal:11434`; Ollama escucha en `127.0.0.1:11434`.
- Modelo elegido: `gemma4:12b-it-q4_K_M` (8,0 GB en disco), con contexto inicial de
  4.096 tokens para chat de texto. Resolvió tres ejercicios ficticios en español:
  resumen fiel, seguimiento de conversación y reconocimiento de información faltante.
  El primer texto llegó en 5,55 s en frío y 0,31–0,44 s con el modelo cargado.
- El 25 de noviembre de 2026 se verificó desde el contenedor DEV el listado de modelos
  y la respuesta progresiva de `/api/chat`: 17 fragmentos de texto, 0,44 s hasta el
  primero y 0,84 s en total, con el modelo ya cargado. Son mediciones puntuales,
  no una prueba de carga o concurrencia.
- Open WebUI queda como herramienta de pruebas, fuera del recorrido de la app.

## Paso 2: servicio FastAPI

- Ambos endpoints usan el token de acceso de la app. El chat no ejecuta herramientas.
  DEV usa `host.docker.internal:11434`;
  los demás entornos quedan deshabilitados si no se configuran. La URL no se expone
  al iPad y no hay alternativa automática en la nube.
- `POST /api/v1/chat/stream` recibe `request_id` (UUID generado por el cliente) y
  `messages` (lista de objetos con `role` y `content`, empezando y terminando en
  `user` y alternando con `assistant`). FastAPI no almacena el historial. El cliente
  no puede seleccionar ni el modelo, ni el prompt de sistema, ni herramientas.
- La respuesta es NDJSON UTF-8: un objeto por línea. `{"type":"delta","text":"…"}`
  entrega los extractos después de verificarlos. El flujo termina con `done`
  (`reason`: `stop`), `cancelled` o `error` (`code`: `timeout`,
  `ollama_unavailable` o `knowledge_unavailable`, y `message`).
  Antes de abrir el flujo se devuelven errores HTTP: 401 sin sesión válida,
  409 por consulta duplicada activa, 422 por datos inválidos, 429 si está ocupado
  y 503 cuando el chat está deshabilitado. Sin permiso de consulta, devuelve 403.
- `POST /api/v1/chat/{request_id}/cancel` solicita cancelar una consulta activa
  del mismo usuario (202); el flujo confirma con `cancelled` al cerrar la conexión
  a Ollama. Una consulta inexistente, ajena o ya cerrada devuelve 404. Cerrar la
  conexión del cliente también interrumpe la generación, incluso antes del primer texto.
- Límites iniciales: 15 mensajes, 3.000 caracteres por mensaje y 10.000 bytes de
  texto total; Ollama tiene 8.192 tokens de contexto y, por defecto, 1.536 de salida
  (`OLLAMA_CHAT_MAX_OUTPUT_TOKENS`, configurable en el servidor). El límite
  de bytes no equivale a un conteo exacto de tokens. `OLLAMA_CHAT_TIMEOUT_SECONDS`
  (120 por defecto) y `OLLAMA_CHAT_CONCURRENCY` (1 por defecto) se configuran en
  el servidor. Las consultas activas y el límite son por proceso: mantener un
  trabajador para DEV; no hay coordinación entre múltiples réplicas.

## Paso 3: chat en SwiftUI

- **Chatbot** es una pestaña autenticada. El historial vive en memoria y se
  reinicia al cambiar de sesión. En pantallas anchas se muestra a la izquierda;
  en pantallas estrechas se abre desde **Conversaciones**.
- El cliente consume cada línea NDJSON con el token de sesión. **Detener**,
  cambiar de conversación o salir de la pestaña cierra el flujo HTTP; FastAPI
  detecta la desconexión. Las respuestas parciales se marcan como tales y no se
  reenvían como contexto. **Reintentar** vuelve a enviar la última pregunta fallida
  o detenida sin duplicarla. El cliente conserva el historial visible; el servidor
  recupera evidencia para la última pregunta y no usa respuestas previas como fuentes.
- La pantalla no admite adjuntos. La colección la mantiene el operador en la Mac.
- Las respuestas usan Markdown nativo: encabezados, énfasis, listas, citas,
  código y tablas con desplazamiento horizontal. No se ejecuta HTML ni se cargan
  imágenes externas o enlaces del modelo.

## Paso 4: colección documental privada

Solo hay un Chatbot. Usa Gemma para seleccionar extractos de la colección y
Qwen Embedding 4B para buscarlos. No responde como chat general. Busca por
similitud y coincidencias literales; una referencia exacta desconocida no cae
automáticamente a resultados semánticos de otros casos. Si no hay coincidencias,
no llama a Gemma. Si el modelo inventa una cita, el servidor la descarta.
La primera versión devuelve extractos literales con archivo, sección y líneas,
no conclusiones generadas libremente. Los pasos ligados al registro común no
se atribuyen automáticamente a un reporte de ese registro.

Para preguntas del tipo «¿Cuáles son las conclusiones de los SAP relacionados a
ARO?», el servidor enlaza los campos SAP y Cierre por reporte, cuenta códigos
distintos y presenta la conclusión documentada con su fuente. La coincidencia se
busca en el nombre o síntoma registrado en SAP. Esta consulta de campos
estructurados no pasa por Gemma. Una pregunta de seguimiento con «de estos»
puede reutilizar el tema de la consulta anterior, pero no se deduce quién ejecutó
una intervención a partir de quién creó el reporte, figura como personal
reportado o validó el servicio.

Estructura en DEV (los otros entornos usan su propio volumen de almacenamiento):

```text
backend/runtime/dev/storage/chat-knowledge/
  sources/
    bitacoras/bitacorarga_conocimiento.md
    manuales/                       # Manuales aprobados en Markdown
  index/knowledge.sqlite3           # Derivado local, nunca editar a mano
backend/config/chat/
  system.md                         # Instrucciones del sistema
  agent-profile.md                   # Perfil y prioridades de respuesta
```

El Markdown original y el índice contienen información interna. No se incluyen
en Git ni en la imagen Docker. El índice omite campos personales estructurados y
correos; el texto libre puede contener otros datos personales. Por eso el acceso
inicial es solo para `ADMINISTRATOR`. `CHAT_KNOWLEDGE_ROLES` permite configurar
roles separados por comas tras revisar la colección; cada perfil debe tener
además acceso de lectura a **Correctivos**. No hay permisos por documento:
no mezcles en esta colección archivos con públicos autorizados distintos.

Agrega o sustituye archivos `.md` dentro del directorio correspondiente y regenera
el índice desde `backend/`:

```sh
docker compose --env-file environments/dev/.env exec backend python -m app.knowledge_index
```

El comando publica el índice de forma atómica. Si cambian documentos o el modelo
de embeddings, el chat no reutiliza un índice desactualizado. Se indexan secciones
de reportes vinculados; se omiten introducción y pasos huérfanos de la bitácora.
Para manuales PDF, primero preparar un Markdown revisado, con páginas anotadas
si deben citarse; esta versión no convierte ni indexa PDF directamente.

Puedes editar `system.md` y `agent-profile.md` directamente: Docker monta esos
archivos en solo lectura y FastAPI los vuelve a leer al consultar. Para usar otros
archivos, configura `CHAT_SYSTEM_PROMPT_PATH` o `CHAT_AGENT_PROFILE_PATH` con rutas
internas al servidor/contenedor. La verificación de citas y los permisos son
reglas del servidor y no se desactivan editando los prompts. Los ajustes
`CHAT_RETRIEVAL_TOP_K` (5) y `CHAT_RETRIEVAL_MIN_SIMILARITY` (0,50) ajustan búsqueda,
y `CHAT_EMBEDDING_MODEL` obliga a reconstruir el índice si cambia.

## Consultas de reportes en PostgreSQL

La misma pantalla ahora consulta reportes completados o cerrados en PostgreSQL.
No es necesario copiar esos reportes al índice Markdown. Usa la última versión
finalizada de cada reporte y referencias de actividad, reporte y versión. El
conteo de SAP usa los avisos numéricos distintos en Correctivos y las órdenes SAP
numéricas distintas en Preventivos, sin contar marcadores de la importación
histórica. Las preguntas por cantidad de mantenimientos cuentan actividades
distintas, no versiones ni reportes duplicados. Las consultas por identificador
de equipo también buscan en los equipos vinculados a los reportes. El listado y
los pasos se acotan para mantener la respuesta legible.

- Correctivos: SAP, síntoma, detalle, conclusión, pruebas y actividades en orden.
- Preventivos: ubicación, resultado, pasos y pruebas de la versión consultada.
- Participación: se consulta el personal seleccionado en el reporte. Esto no
  certifica quién resolvió o ejecutó el trabajo. No se comparten correos, firmas
  ni credenciales.
- En PostgreSQL, Gemma primero devuelve un plan JSON: fuente, operación, tipo
  de mantenimiento, referencia, filtros y alcance del activo. Se distingue
  lo ejecutado de lo prescrito. Si la decisión no es válida o el modelo no está
  disponible, el servidor pide aclaración sin ejecutar una consulta. El prompt
  se edita en `backend/config/chat/query-planner.md` y se lee en cada consulta
  (ruta configurable con `CHAT_QUERY_PLANNER_PATH`).
- FastAPI resuelve equipos principales, componentes físicos y tipos de componente
  en el catálogo por nombre, etiqueta, código, serie o part number según el caso.
  Un activo ambiguo o desconocido no se convierte en un conteo sin filtros.
  La consulta de inventario usa la jerarquía actual; el alcance histórico de
  componentes usa las asignaciones vigentes a la fecha del trabajo y los
  reemplazos documentados. No se usa el padre actual como prueba histórica.
- En preguntas mixtas se muestran el registro recuperado y las citas del manual
  por separado, sin inferir cumplimiento. La consulta SQL no depende del índice
  documental. Gemma no recibe acceso a PostgreSQL ni ejecuta SQL.

El servidor usa consultas parametrizadas, transacciones de solo lectura y un
límite de tiempo por consulta. Aplica por separado permisos de lectura para
Preventivos y Correctivos, y el permiso de Equipos para resolver activos.
Administradores tienen alcance global; para otros
perfiles, configura `CHAT_REPORT_AREA_SUBSYSTEMS` como JSON que asigna cada UUID
de área a sus UUID de subsistema autorizados. Los jefes usan sus áreas de
supervisión ya asignadas. Si no existe una asignación explícita, no se muestran
filas ni conteos. Configura esta relación solo si el subsistema completo
corresponde al área autorizada. La colección Markdown conserva su configuración
de roles; la bitácora histórica queda limitada a administradores.

En la auditoría de DEV, la bitácora tenía 76 SAP distintos y 103 pares
SAP/reporte. PostgreSQL coincidía con 31 SAP y 39 pares en versiones finalizadas;
los 39 tenían al menos una actividad registrada. La auditoría incluye versiones
finalizadas de actividades aún en curso; la consulta del chat las excluye. No se
retiró el histórico ni se mezclan fuentes en los totales. Por ejemplo,
«pasos del SAP de ARO en la bitácora histórica» consulta los pasos del registro
documental asociado y aclara cuándo su alcance puede ser compartido.

## Pendiente
- Pendiente para más adelante: descargar `qwen3.5:9b` y compararlo con Gemma con
  las mismas preguntas, contexto y condiciones.
