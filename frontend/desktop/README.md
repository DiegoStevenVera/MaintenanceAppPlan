# MaintenanceApp Desktop — prueba de concepto

Rama independiente `feature/desktop-poc`, basada en `develop` (0044). No modifica el iPad, los servicios DEV/QA ni sus bases de datos. El prototipo no es apto para trabajos reales ni para reemplazar los documentos oficiales.

## Alcance

- Tauri 2 + React/TypeScript/Vite, interfaz en español, instalación prevista para Windows 11 x64. Rust inicia el ejecutable Python/FastAPI local, en un puerto loopback aleatorio, con token de sesión; el proceso vigila al padre para finalizar al cerrar. Las peticiones de la ventana nativa pasan por un comando Rust con lista de rutas permitidas, sin exponer el token al frontend. Sin Node/Python instalado por el usuario final. Windows WebView2 con instalador offline.
- Un libro **nuevo** `DESKTOP-POC.xlsx`, con `_meta` y tres hojas de prueba: `maintenance_activities`, `maintenance_reports`, `report_versions`. Los nombres y columnas implementadas son un subconjunto del esquema 0044, no un reemplazo de todas sus tablas. La prueba no usa credenciales ni exportaciones reales.
- Consulta, filtrado, alta de borrador preventivo/correctivo, PDF de prueba (FastAPI + Jinja2 + WeasyPrint, como el backend existente), detección de revisión obsoleta y reintento idempotente. El PDF de prueba no usa el formato oficial ni firma documentos. Los servicios actuales dependen directamente de SQLAlchemy/PostgreSQL; reutilizarlos exige extraer interfaces de repositorio y almacenamiento, no copiar consultas SQL a Excel.
- PGlite verifica un retorno relacional a un motor PostgreSQL embebido con tablas temporales de staging. No carga ni toca una base real. En el futuro faltan proyecto, subsistema, usuario creador, catálogos y otras relaciones requeridas para una importación plena; no inventarlos.

## Configuración de datos (v0.2.0)

Desde el menú lateral, elegir **Configuración de datos** → Local o SharePoint / OneDrive. El selector nativo acepta la carpeta local previamente sincronizada, no una URL. Elegir estación escritora o solo consulta (por defecto al cambiar a carpeta compartida), pulsar Verificar conexión y revisar el nombre/ruta, revisión y permisos locales. Solo el escritor puede crear un libro vacío cuando aún no existe; una configuración previamente guardada que pierde el archivo no lo recrea. Guardar configuración cambia la fuente, conserva la anterior intacta y guarda las preferencias en `data-source.json` dentro de los datos locales de la aplicación, fuera de la biblioteca compartida. Abrir carpeta utiliza el explorador del sistema. No hay conexión directa a Graph, sincronización automática desde la app ni transferencia de registros entre libros. La verificación no acredita el estado remoto de OneDrive.

## Concurrencia y OneDrive

La versión preliminar **no** implementa un bloqueo distribuido. Un lock evita carreras solo entre procesos que comparten el mismo sistema de archivos local. La revisión del libro evita sobreescribir una revisión ya visible; `os.replace` publica un archivo completo en ese equipo, no en todos los equipos. OneDrive puede propagar cambios con retraso, duplicar versiones o indicar conflictos. Dos equipos no deben tener modo escritor al mismo tiempo.

Para una futura prueba piloto: sincronizar una biblioteca SharePoint **dedicada para pruebas**, verificar que el fichero está siempre disponible localmente, permitir lectura a las demás estaciones y designar un único escritor con permisos de carpeta acordes. Los otros usuarios pueden preparar borradores locales, pero la cola de propuestas y su consolidación por el responsable todavía deben implementarse. No sustituir esto por un archivo de bloqueo sincronizado. Una prueba real con dos equipos, pérdida de red y duplicado de sincronización es obligatoria antes de habilitar datos reales. No se requiere registro en Entra ID para usar una biblioteca ya sincronizada, pero sí autorización corporativa de almacenamiento/procesamiento de archivos.

## Desarrollo y empaquetado

Desde la raíz del worktree, preparar entorno Python (preferir 3.12, como backend) y frontend:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r frontend/desktop/requirements.txt
cd frontend/desktop
npm ci
npm run build
```

En Mac con Pango instalado vía Homebrew, exportar `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` (ajustar a la instalación). En Windows, en el equipo de construcción, instalar las dependencias nativas compatibles de WeasyPrint y configurar `POC_WEASYPRINT_DLL_DIR` con sus DLL de Pango y dependencias; el script las incorpora al ejecutable. Validar el PDF en una máquina sin esas herramientas. El empaquetado de Python no sustituye las dependencias nativas.

```sh
# Desde frontend/desktop, en macOS:
../../.venv/bin/python service/package_sidecar.py
npm run tauri icon icon.svg
npm run tauri build -- --debug --no-bundle
# Para compilar la aplicación Mac instalable local (bundle .app):
npm run tauri build -- --debug --bundles app
# Para generar instalador Windows en una máquina Windows, con el Python de build:
# python service/package_sidecar.py
# npm run tauri icon icon.svg
# npm run tauri build -- --bundles nsis,msi
```

El instalador Windows no está validado desde Mac. Se requieren build Windows, firma/allowlist corporativa, prueba en Windows limpio sin runtimes de desarrollo y revisión de PDF. En macOS las dependencias Homebrew siguen siendo necesarias para esta prueba. La aplicación Mac se compiló y abrió con éxito: `src-tauri/target/debug/bundle/macos/MaintenanceApp Desktop POC.app` (~61 MiB), con Python 3.9 disponible en el entorno de construcción de este Mac; verificar también Python 3.12 en Windows antes de incorporar el backend operativo.

Por defecto el ejecutable usa un directorio `synthetic` en sus datos locales. Para una biblioteca de prueba ya sincronizada, `MAINTENANCE_POC_ROOT` indica la carpeta (no el archivo); el modo es consulta salvo `MAINTENANCE_POC_WRITER=1`, reservado al único escritor. No introducir rutas de los Excel reales. La aplicación crea o abre únicamente `DESKTOP-POC.xlsx` con marcador de esquema sintético.

Vista web de desarrollo (dos terminales, desde `frontend/desktop`):

```sh
../../.venv/bin/python service/main.py --root ../../tmp/desktop-poc --writer --token desktop-poc-local-preview
npm run dev
```

Abrir `http://127.0.0.1:1420`. Este modo es exclusivamente de desarrollo, utiliza un token conocido y no es distribución final.

## Verificación

```sh
# Desde frontend/desktop:
../../.venv/bin/python -m pytest -q service/test_poc.py
node service/roundtrip.mjs
npm run build
```

Prueba SQL: crea dos registros sintéticos, escribe Excel, lo reabre y exporta tres tablas, carga el motor PostgreSQL PGlite en memoria y compara columnas, UUID y vínculos; prueba rechazo de FK inexistente. No valida una migración sobre una base Alembic 0044 completa.

| Prueba | Estado |
| --- | --- |
| Escribir y recuperar Excel de prueba | Verificada por API y tests |
| Dos escritores locales sobre la misma revisión | Verificada: uno confirma, uno recibe conflicto; reintento conserva ambos registros |
| Repetir solicitud y rechazar modo consulta | Verificada; no duplica y devuelve 403 |
| PDF de borrador con WeasyPrint | Verificada en Mac por API y desde la aplicación empaquetada: se abrió la vista previa PDF con el título, SAP, observaciones e identificador del borrador |
| Retorno Excel → staging PostgreSQL | Verificada con PGlite: 2 actividades, 2 reportes, 2 versiones, igualdad de campos y FK |
| Frontend React y aplicación Tauri Mac | TypeScript/Vite y bundle correctos. Validación visual nativa: libro inicialmente vacío, alta preventiva, mensaje de guardado, revisión 1 y fila visible; relectura independiente de Excel confirmó una actividad, un reporte y una versión relacionados. Se conserva ese registro sintético únicamente para demostración. |
| Instalador Windows y sincronización SharePoint real | Pendientes; no disponibles desde esta prueba local |

La prueba concurrente local usó dos instancias de repositorio contra la misma carpeta, no dos computadoras sincronizando por OneDrive. No equivale a aceptación de escritura concurrente distribuida. No se ejecutó el traspaso a PostgreSQL DEV/QA ni se evaluó el PDF oficial.

## Próximo paso después de la prueba

1. Construir y probar instalador en Windows limpio; no habilitar datos operativos.
2. Probar carpeta SharePoint/OneDrive de ensayo en dos PCs, con un único escritor y lectores; probar pérdida de conexión y recuperación.
3. Diseñar y probar consolidación secuencial de propuestas multiusuario, adaptadores de repositorios y exportación de esquema completo desde metadata SQLAlchemy/Alembic. CSV/Excel para tablas y biblioteca de documentos para binarios; preservar UUID y referencias, nunca exportar contraseñas ni tokens.
4. Probar importación completa e idempotente con una base PostgreSQL desechable en revisión 0044 y referencias reales autorizadas. Reutilizar servicios Python y templates PDF; los módulos de mantenimiento, stock, ATS y firmas siguen pendientes de implementación en Desktop.
5. Al disponer de servidor, la misma interfaz Desktop se conecta a la API FastAPI central junto al iPad. Retirar el modo Excel después de la conciliación final, conservando los archivos y auditoría.
