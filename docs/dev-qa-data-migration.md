# Guía de migración de datos: DEV y QA

Fecha de preparación: 11/12/2026 · Zona horaria operativa: America/Lima.

**Objetivo:** cargar nuevas fuentes de mantenimiento en PostgreSQL, comprobar el resultado en DEV y repetir la carga aprobada en QA. Esta guía no ejecuta comandos. La alineación de QA con el esquema `20261210_0037` fue una actualización de estructura, no una importación de datos.

## 1. Qué preparar y quién lo proporciona

| Fuente | Disponibilidad y acción | Qué alimenta |
| --- | --- | --- |
| `docs/OldVersionApp/Database/WBS_V2.xlsx` | Existe. Pedir la exportación vigente si hubo cambios. | Catálogos, usuarios legados, ubicaciones, equipos, componentes, plantillas, tareas, pruebas y herramientas legadas. Vaciar o renombrar una hoja soportada no equivale a excluirla. |
| `docs/OldVersionApp/Database/BD_Storage.xlsx` | Existe. Pedir una exportación del mismo corte que WBS. | Actividades programadas y ejecutadas, SAP, reportes preventivos/correctivos, participantes, calibraciones, movimientos y referencias a archivos. |
| `docs/OldVersionApp/Database/PCON_File.xlsx` | La hoja disponible es `PLAN DE CONSERVACIÓN 2025`. Pedir el PCON aprobado del año objetivo o exportarlo del sistema que lo gestiona. | Plan anual. No lo lee `import-all`. No sustituir el año en el archivo de 2025 para simular un plan nuevo. |
| `docs/HERRAMIENTAS/INVENTARIO_HERRAMIENTAS.xlsx` y `docs/HERRAMIENTAS/FOTOS/` | Existen. Confirmar la fecha de corte, almacenes y si se necesitan cargar de nuevo. | Inventario físico, catálogo y fotos de etiquetas. Carga independiente y protegida cuando hay movimientos. No confundir con la pestaña Stock de componentes y repuestos. |
| `ATS_Modelos.xlsx` | **Nuevo.** Seguridad/operaciones debe entregar modelos aprobados por plantilla preventiva. | `maintenance_ats_templates`. No se copian borradores, firmas ni modelos de prueba de DEV. |
| `Checklists_Operativos.xlsx` | **Nuevo si no están publicados.** Si existen en la app, exportar las revisiones aprobadas desde el entorno fuente. | Revisiones operativas por plantilla, enlazadas al catálogo de herramientas. Distintas de `tbl_Tools_Activity` del WBS. |
| `Evidencias/` y `Manifiesto_Archivos.csv` | **Pedir según alcance.** Exportar archivos y manifiesto desde SharePoint/repositorio autorizado o desde el almacenamiento de la app. | PDFs, XLSX de calibración, fotos, certificados y otros archivos referenciados. El importador legado registra las referencias; no descarga ni copia su contenido. |
| `Ajustes_App.xlsx` o exportación PostgreSQL + almacenamiento | **Solo si hay que conservar cambios que no están en los Excel legados.** Identificar el sistema fuente y los registros aprobados. | Ubicaciones y slots editados, stock y movimientos, horarios, cargos, permisos, PCON publicado, imágenes y documentos firmados reales. |
| Manuales y bitácora del chatbot | **Opcional, fuera de la importación SQL.** Usar solo la colección autorizada. | En DEV ya están `bitacorarga_conocimiento.md` y el manual `ML2-AST-GEN-G-000-GRAL-SSATS-GEN-MN-3500-0A`. Para QA se copian las fuentes autorizadas en Markdown y se reconstruye el índice, no se copia el índice de DEV. |

**No pedir otro Excel para Reporte de Charla.** El formulario `FR-0072.1` y el formato ATS ya están en la app. Los reportes se generan por actividad; solo conservar PDFs reales ya emitidos si se incluyeron en el alcance y se puede mantener su relación con la actividad. No generar documentos retroactivos. El SQLite de **Línea ATS**, `backend/data/ats_line/dc_sys_source.sqlite3`, se empaqueta con el backend y no pertenece a la carga PostgreSQL de mantenimiento.

### Entrega y control de versiones

- Congelar un único paquete por corte. Registrar fecha, responsable, versión, SHA-256, cantidad de filas por hoja y destino de cada fuente. DEV y QA deben usar los **mismos archivos y hashes**, no dos versiones parecidas.
- Conservar los nombres de hojas y encabezados del [anexo](#anexo-encabezados-reales-de-los-excel-legados). Primera fila de encabezados, sin títulos extra encima. Mantener IDs y referencias existentes; preservar como texto los códigos que llevan ceros iniciales. Exportar valores calculados: el lector usa `data_only=True` y no recalcula fórmulas.
- Distinguir incorporaciones y actualizaciones de bajas. Si una fila ya no aparece en el nuevo archivo, `import-all` no elimina por sí solo su registro en PostgreSQL. Acordar las bajas antes de la carga.
- Mantener Excel, adjuntos y respaldos fuera de Git. Compartirlos solo por un canal autorizado. No transferir contraseñas, hashes de contraseñas, sesiones, tokens, firmas de prueba ni datos personales innecesarios.

## 2. Estructura de los archivos

### 2.1 WBS y Storage

Los dos archivos son **libros existentes**, no plantillas para rearmar a mano. El anexo lista las **31 hojas de WBS y 15 de Storage** que lee el código, con su clave y encabezados observados en los archivos del proyecto. Una hoja adicional que no está en la lista no se importa por el solo hecho de estar en el libro. El validador revisa existencia, claves y duplicados; el ensayo contra PostgreSQL comprueba relaciones y lógica de negocio.

- Clave repetida con contenido idéntico: se cuenta y omite el duplicado. Clave repetida con contenido distinto: corregir el archivo.
- WBS debe preceder a Storage: usuarios, equipos, ubicaciones, plantillas y catálogos deben existir antes de resolver el historial.
- Storage ya crea parte de la planificación a partir de `tbl_Scheduled_Activities`. Al sumar PCON, conciliar contra estas actividades; no crear el mismo trabajo dos veces.
- Los consumibles legados y otras hojas fuera de los importadores no quedan cubiertos automáticamente. Documentar el faltante o cargarlos por un flujo aprobado.

### 2.2 Herramientas

`INVENTARIO_HERRAMIENTAS.xlsx` se lee desde la **hoja activa**. Debe contener estos encabezados; se muestran en su forma normalizada:

```text
CODIGO_MODELO, GABINETE, ETIQUETA, CANTIDAD, NOMBRE, DESCRIPCION, ARMARIO,
ESTADO, EMPRESA, CLASIFICACION, CATEGORIA, UBICACION, CODIGO, OBSERVACIONES
```

`NOMBRE` es obligatorio en una fila no vacía. `CANTIDAD` debe ser numérica y no negativa; no dejarla vacía si se espera stock. `UBICACION` debe identificar un almacén existente si se proporciona. `CODIGO` identifica la unidad cuando corresponde; `ETIQUETA` referencia `FOTOS/<etiqueta>/` con JPG, JPEG, PNG, WEBP o HEIC. El comando exige que exista el directorio de fotos, aunque una fila particular puede no tener imagen; revisar ese conteo.

**Advertencia:** el ID de inventario depende del número de fila de origen. No reordenar o reutilizar filas de una carga existente sin reconciliar su identidad. El importador rechaza reimportar el inventario cuando ya tiene movimientos. `--replace` elimina registros de la importación anterior y, en ejecución real, su carpeta de fotos; no es parte del flujo normal. La copia de fotos no tiene rollback de PostgreSQL: respaldar archivos, no solo la base.

### 2.3 PCON, ATS y checklists: formatos de entrega propuestos

Estas estructuras son **contratos propuestos para preparar las fuentes**, no nombres de hojas reconocidos por la CLI actual. Las claves deben ser estables: preferir ID legado o código acordado y, si ya existe, conservar el ID de PostgreSQL. No cruzar solo por un nombre visible.

| Archivo / hoja | Columnas a entregar | Relación y validación |
| --- | --- | --- |
| `PCON_AAAA.xlsx` / `PlanAnual` | `anio`, `mes`, `plantilla_codigo`, `alcance_tipo`, `alcance_codigo`, `cantidad`, `referencia_origen` | Una línea por año/mes/plantilla/alcance. Mes 1–12, cantidad no negativa. Alcance identificable (equipo, grupo o ubicación, según el plan). Se puede entregar la matriz aprobada con columnas de enero a diciembre si incluye estos identificadores. |
| `PCON_AAAA.xlsx` / `Programacion` (si existe) | `actividad_id_origen`, `plantilla_codigo`, `alcance_codigo`, `inicio_local`, `fin_local`, `estado`, `orden_trabajo`, `sap` | Solo fechas/horas ya programadas. Usar America/Lima y conciliar con `tbl_Scheduled_Activities`. No inferir fecha o turno de un cupo anual. |
| `ATS_Modelos.xlsx` / `Modelos` | `plantilla_codigo`, `revision`, `referencia_aprobacion`, `fecha_aprobacion`, `otros_epp`, `otros_colectiva` | Un modelo por plantilla y revisión; revisión entera positiva. Los datos de aprobación son evidencia del paquete, no columnas de la tabla actual. |
| `ATS_Modelos.xlsx` / `Tareas` | `plantilla_codigo`, `revision`, `orden_tarea`, `tarea` | De 1 a 30 tareas por modelo, orden único; texto de hasta 240 caracteres. |
| `ATS_Modelos.xlsx` / `Peligros` | `plantilla_codigo`, `revision`, `orden_tarea`, `orden_peligro`, `peligro`, `riesgo`, `consecuencia`, `medida_control` | De 1 a 4 filas por tarea. Los cuatro textos son obligatorios, hasta 240 caracteres cada uno. |
| `ATS_Modelos.xlsx` / `Protecciones` | `plantilla_codigo`, `revision`, `grupo`, `opcion` | Solo opciones marcadas. Grupos `requirements`, `ppe`, `collective` y valores aceptados por `OPTIONS` en [safety_analysis.py](../backend/src/modules/maintenance_execution/application/safety_analysis.py). Si se marca `Otros`, completar el texto correspondiente. |
| `Checklists_Operativos.xlsx` / `Revisiones` | `plantilla_codigo`, `revision_origen`, `referencia_aprobacion`, `vigente` | Identificar la revisión aprobada por plantilla. No reemplazar snapshots de reportes ya iniciados o finalizados. |
| `Checklists_Operativos.xlsx` / `Elementos` | `plantilla_codigo`, `revision_origen`, `orden`, `herramienta_id_o_codigo`, `cantidad`, `unidad`, `observaciones` | Resolver contra el catálogo después del inventario. Confirmar ubicación/almacén cuando afecte al descuento de stock. No inventar referencias o unidades. |

**Cómo deben entrar:**

- **PCON:** hoy se puede gestionar desde la administración del plan anual de la app; no hay un comando `import-pcon` en `legacy_import`. Para carga masiva hace falta un importador que traduzca el Excel, concilie los trabajos existentes y valide el total por año, mes y alcance antes de publicar el plan.
- **ATS:** resolver `plantilla_codigo` a `maintenance_template_id` y agrupar todas las hojas por plantilla/revisión. Convertir tareas y peligros ordenados a `rows[].task` y `rows[].hazards[]` con `hazard`, `risk`, `consequence`, `control`. Incluir `requirements`, `ppe`, `collective`, `other_ppe`, `other_collective`. Validar con `ATSContent` con título/ubicación representativos, igual que al preparar el ATS; título, ubicación, participantes y revisión de condiciones los determina la actividad. No precargar firmas ni registrar un modelo no aprobado. Persistir en `maintenance_ats_templates` por `(maintenance_template_id, revision)`; la app usa la revisión mayor. Actualmente **no hay cargador masivo de ATS**. No activar `PREVENTIVE_ATS_REQUIRED=true` en QA hasta verificar la cobertura de preventivos vigentes. Un modelo de prueba no habilita el inicio fuera de DEV.
- **Checklists:** se pueden publicar desde la administración de checklists preventivos. No hay comando masivo en `legacy_import`; si se automatiza, debe pasar por la validación de publicación y conservar sus revisiones y snapshots. No sobreescribir el checklist con el listado legado de herramientas.

### 2.4 Manifiesto de archivos y datos creados en la app

Para cada archivo real, entregar `Manifiesto_Archivos.csv` con `entidad_origen`, `id_origen`, `tipo`, `ruta_o_url_original`, `ruta_relativa_entrega`, `nombre_archivo`, `sha256`, `bytes`. No poner credenciales ni enlaces con tokens. Resolver la entidad de destino (actividad, versión del reporte, activo, herramienta, etc.), copiar el binario al almacenamiento del entorno que corresponda y verificar apertura. Las columnas legadas como `Path_URL`, `Path_image`, `URL_File` o `Path_File` son referencias, no el archivo.

Si se preparan ajustes manuales pequeños, el archivo `Ajustes_App.xlsx` puede separar `Cargos` (usuario legado, cargo laboral), `Slots` (tipo/equipo, código de slot, padre, orden), `Existencias` (artículo, almacén, unidad, saldo al corte) y `Permisos` (rol, módulo, nivel aprobado). Son formatos de conciliación, no importadores. Para historial de movimientos, firmas o reportes, preferir una exportación selectiva PostgreSQL y su almacenamiento, con IDs y dependencias preservados. No reconstruir un historial desde un saldo ni mezclar datos de prueba con operación. El `db_backup.sql` histórico no se debe restaurar sobre DEV o QA como paso rutinario: una restauración total es otro procedimiento y requiere un destino aislado.

## 3. Qué ejecuta realmente cada comando

| Comando / punto de entrada | Flujo interno y efecto |
| --- | --- |
| `alembic upgrade head` | `backend/migrations/env.py` aplica en orden los scripts de `backend/migrations/versions/`. Cambia el **esquema**; no carga los Excel ni los modelos ATS. |
| `python -m legacy_import validate --kind wbs\|storage --file ...` | `legacy_import/__main__.py` entra a `cli.py`. `workbook.py` abre el libro y comprueba hojas, claves y duplicados según `WBS_SHEETS` o `STORAGE_SHEETS`. No escribe en la base. |
| `python -m legacy_import import-all` | `cli.py` abre **una transacción**; llama primero a `WBSImporter.run` en `wbs.py` y después a `StorageImporter.run` en `storage.py`. Ambos usan `ImportContext` para mapeos, hashes, auditoría y upserts. `--strict` revierte si hay fallos de filas; `--dry-run` revierte también una simulación correcta. |
| `import-wbs --all` / `import-storage --all` | Llaman únicamente al importador de ese libro. Usar Storage solo si el WBS requerido ya existe. `--table NOMBRE` sirve para diagnóstico con dependencias presentes; no es el flujo inicial. |
| `python -m legacy_import import-tool-inventory` | Llama a `tool_inventory.py`; valida la hoja activa y sus ubicaciones, vincula catálogo/unidades, actualiza inventario y asocia fotos. Acepta `--dry-run`, **no** `--strict`. |
| `python -m app.knowledge_index` | Complemento opcional del chatbot. Lee Markdown autorizado en el almacenamiento del propio entorno y reconstruye su índice. No importa PDF directamente ni modifica los datos de mantenimiento. |

Auditoría de los libros legados: `data_import_batches`, `data_import_row_results`, `legacy_record_mappings`. Las filas de auditoría de una simulación se revierten; conservar su salida y código de retorno. Las reejecuciones de WBS/Storage reconocen filas por ID de origen y hash. Revisar posibles colisiones con ediciones de la app cuando cambió una fila de origen. No usar `--force` por defecto.

## 4. Procedimiento de ejecución

### 4.1 Preparación del entorno y del paquete

1. Confirmar código aprobado y backend/app del entorno correspondiente. En QA, conservar la configuración QA, no la URL de DEV. Comprobar el entorno efectivo, la base y el volumen antes de cualquier comando con escritura.
2. Respaldar **PostgreSQL y almacenamiento** de ese entorno. Verificar el listado de `pg_restore` y que el respaldo de archivos pueda abrirse. Guardarlos fuera de Git. Si ya existe inventario con movimientos, acordar la conciliación antes de decidir una reimportación.
3. Preparar un directorio absoluto de solo lectura para las fuentes. Para los comandos siguientes, el paquete contiene `WBS_V2.xlsx`, `BD_Storage.xlsx`, `INVENTARIO_HERRAMIENTAS.xlsx` y `FOTOS/` en su raíz. PCON, ATS, checklists y archivos pueden estar en subcarpetas; no los consumen estos comandos.
4. Comprobar que el esquema está en el `head` del checkout. Ejecutar `alembic upgrade head` solo si falta, después del respaldo. No usar `down -v`, `db-seed` ni restaurar un respaldo de DEV sobre QA para esta carga.

### 4.2 Comandos disponibles (desde `backend/`)

Los ejemplos usan Docker Compose y montan las fuentes como solo lectura. Adaptar `ENV_FILE_PATH` y `STORAGE_HOST_PATH` en el shell a **rutas absolutas del entorno original** cuando se despliegue desde otra copia Git; no crear por error otro almacenamiento ni otro volumen.

```bash
TARGET=dev                            # repetir con TARGET=qa solo tras aprobar DEV
ENV_FILE="environments/$TARGET/.env"
SRC="/ruta/absoluta/paquete-validado"

dc() { docker compose --env-file "$ENV_FILE" "$@"; }
importer() {
  dc run --rm --no-deps -v "$SRC:/migration:ro" backend python -m legacy_import "$@"
}

# Confirmar base y migración actuales. Si falta esquema, respaldar y actualizar.
dc exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT current_database(), version_num FROM alembic_version;"'
dc exec -T backend alembic current
dc exec -T backend alembic heads
# Si corresponde, con la imagen del commit aprobado:
# dc run --rm --no-deps backend alembic upgrade head

importer validate --kind wbs --file /migration/WBS_V2.xlsx
importer validate --kind storage --file /migration/BD_Storage.xlsx

importer import-all --wbs-file /migration/WBS_V2.xlsx \
  --storage-file /migration/BD_Storage.xlsx --strict --dry-run
```

Solo después de revisar la salida y aprobar la carga del entorno, ejecutar en la misma sesión:

```bash
importer import-all --wbs-file /migration/WBS_V2.xlsx \
  --storage-file /migration/BD_Storage.xlsx --strict

# Solo si el inventario es parte del alcance y no choca con movimientos:
importer import-tool-inventory --file /migration/INVENTARIO_HERRAMIENTAS.xlsx \
  --photos-dir /migration/FOTOS --dry-run
```

Después de revisar el ensayo de inventario y respaldar también los archivos:

```bash
importer import-tool-inventory --file /migration/INVENTARIO_HERRAMIENTAS.xlsx \
  --photos-dir /migration/FOTOS
```

La simulación combinada de WBS y Storage no deja los almacenes en PostgreSQL para el ensayo de herramientas. Si los almacenes todavía no existen, probar la secuencia completa en una base desechable o simular el inventario **después** de confirmar el import legado en ese entorno. Cada importación es una operación separada: si la de herramientas falla, no se revierte el `import-all` ya confirmado.

### 4.3 Orden después de la carga básica

1. Resolver y vincular evidencias y datos exclusivos de la app que se aprobaron para migrar. No importar el historial de QA desde DEV sin seleccionar los registros reales.
2. Completar PCON y los catálogos faltantes por sus flujos aprobados. Publicar checklists una vez resueltos herramientas y almacenes. Cargar modelos ATS aprobados con validación de cobertura; si falta el importador, tratar ese paso como pendiente, no como completado por Alembic.
3. Reindexar el chatbot solo si entra en alcance: colocar Markdown en `storage/chat-knowledge/sources/{manuales,bitacoras}/` del entorno y ejecutar `dc exec -T backend python -m app.knowledge_index` cuando estén configurados el servicio de modelos, el modelo de embeddings y los permisos. No llevar automáticamente el histórico de chats, un índice viejo ni secretos.
4. Guardar el acta de validación de DEV con revisión, hashes, cifras y excepciones aprobadas. En QA, repetir respaldo, validaciones, simulación y carga con el mismo paquete. Los resultados de registros insertados/actualizados pueden variar por los datos anteriores; revisar diferencias, no forzar igualdad de conteos globales.

## 5. Criterios de aceptación y recuperación

| Comprobación | Resultado esperado |
| --- | --- |
| Importación | Código de salida 0 en validación y simulación; cero filas fallidas; duplicados, avisos y referencias sin correspondencia explicados. Comparar inserciones, cambios y omisiones por hoja. |
| Usuarios | Administración lista las personas esperadas; cargos laborales correctos, cuentas activas y permisos por entorno. No asumir que todos los roles tienen permiso de Stock. |
| Inventario | Stock de componentes y Herramientas abren para perfiles autorizados. Comparar saldo por almacén, cantidades y fotos de muestra. Revisar movimientos ya existentes. |
| Preventivos, correctivos y PCON | Verificar SAP y participantes de muestra, equipos/componentes y sus vínculos, calibración y planificación del año objetivo sin duplicados. |
| Folio y archivos | Generar y abrir un PDF preventivo de prueba sin dejar registros persistentes; verificar calibración donde aplica, apertura de evidencias históricas y que ATS/Charla se distingan cuando existan. No regenerar PDFs firmados para cambiarles el formato. |
| ATS y checklists | Cobertura de modelos por preventivo vigente, revisiones aprobadas, requisitos válidos y catálogo/almacén resueltos. Verificar en prueba controlada que el flujo de firma e inicio respeta los requisitos del entorno. |
| Recuperación | Si falla la simulación, corregir fuente o regla antes de escribir. Si falla tras confirmar una carga, detener las cargas siguientes, comparar auditoría y archivos y evaluar recuperación con el respaldo del **mismo entorno**. Una restauración completa debe ensayarse en una base aislada y autorizarse antes de tocar el entorno activo. |

Referencias internas: [Importación legada](legacy-data-import.md), [entornos](environment-setup.md), [herramientas y checklists](tool-administration.md), [ATS](preventive-safety-analysis.md), [Reporte de Charla](preventive-training-record.md) y [chatbot](local-chatbot.md).

## Anexo: encabezados reales de los Excel legados

Inventario extraído de la primera fila de las hojas que el código procesa en los archivos presentes. **No todas las columnas son obligatorias para todas las filas**: conservar el diseño original y usar el ensayo estricto para validar su contenido. No agregar números de documento, firmas ni otros datos personales solo porque se va a migrar el libro.

### WBS_V2.xlsx

| Hoja | Clave | Encabezados observados |
| --- | --- | --- |
| `tbl_Proyect` | `ID_Proyect` | `Site`, `Proyect`, `Phase`, `System`, `Subsystem`, `ID_Proyect`, `FK_Subsystem`, `FK_Stage` |
| `tbl_Work_Area` | `ID_Work_Area` | `ID_Work_Area`, `Name` |
| `tbl_Subsystem` | `ID_Subsystem` | `ID_Subsystem`, `Subsystem` |
| `tbl_Stage` | `ID_Stage` | `ID_Stage`, `Phase`, `Stage` |
| `tbl_Equipment_Category` | `ID_Equipment_Category` | `ID_Equipment_Category`, `EquipmentN1`, `EquipmentN2`, `FK_Subsystem` |
| `tbl_EquipmentKind` | `ID_EquipmentKind` | `ID_EquipmentKind`, `Description` |
| `tbl_TypeSlot` | `ID_TypeSlot` | `ID_TypeSlot`, `Name` |
| `tbl_ComponentStatus` | `ID_ComponentStatus` | `ID_ComponentStatus`, `Name` |
| `tbl_MovementType` | `ID_MovementType` | `ID_MovementType`, `Name` |
| `tbl_LocationType` | `ID_LocationType` | `ID_LocationType`, `Name` |
| `tbl_Manufacturer` | `ID_Manufacturer` | `ID_Manufacturer`, `Name` |
| `tbl_TypeActivity` | `ID_TypeActivity` | `ID_TypeActivity`, `Name` |
| `tbl_Area` | `ID_Area` | `ID_Area`, `AreaN1`, `AreaN2`, `AreaN3`, `AreaN4` |
| `tbl_ComponentType` | `ID_ComponentType` | `ID_ComponentType`, `PartNumber`, `Name`, `IsSerialized`, `INVENTORY_CODE_ETIQUETADO`, `FK_Subsystem`, `Description` |
| `tbl_Equipment` | `ID_Equipment` | `ID_Equipment`, `EquipmentN1`, `EquipmentN2`, `EquipmentN3`, `FK_Equipment_Category`, `Subsystem`, `FK_Manufacturer`, `FK_EquipmentKind`, `FK_Stage`, `FK_Area` |
| `tbl_Location` | `ID_Location` | `ID_Location`, `FK_LocationType`, `Name`, `FK_Equipment` |
| `tbl_SlotLocation` | `ID_SlotLocation` | `ID_SlotLocation`, `NameSlotLocation`, `FK_TypeSlot`, `FK_FatherSlotLocation`, `Level`, `Is_LeafLevel`, `Seq`, `Path`, `IsInstallPointComponent`, `FK_EquipmentKind`, `IsInstallPointConsumable` |
| `tbl_Component` | `ID_Component` | `ID_Component`, `FK_ComponentType`, `SerialNumber`, `Name`, `ManufactureDate`, `Model`, `Manufacturer`, `FK_Status`, `FK_CurrentLocation`, `LastMovementAt`, `FK_SlotLocation` |
| `tbl_Documentation` | `ID_Documentation` | `ID_Documentation`, `Documentation_name`, `Documentation_Link`, `Tags`, `Title`, `FK_Area_Documentation` |
| `tbl_SlotImage` | `ID_SlotImage` | `ID_SlotImage`, `FK_EquipmentKind`, `Name`, `Url`, `FK_SlotLocation`, `FK_Documentation`, `Page` |
| `tbl_Activity` | `ID_Activity` | `ID_Activity`, `ActivityN1`, `ActivityN2`, `ActivityN3_Resume`, `ActivityN3_Detail`, `ActivityN4`, `Report_Code`, `Subsystem`, `System`, `Manual_Ref`, `Manual_Ref_Link`, `PagManual_Ini`, `PagManual_End`, `Frequency`, `FK_Subsystem` |
| `tbl_Activity_Task` | `ID_Activity_Task` | `ID_Activity_Task`, `Report_Code`, `Task`, `Comment`, `Page_Task`, `Num_Task` |
| `tbl_Test_Task` | `ID_Test_Task` | `ID_Test_Task`, `FK_Activity`, `FK_Activity_Task`, `NameTest`, `TypeResult`, `TestNum_Task`, `Threshold_Min_Test`, `Threshold_Max_Test`, `Prefix`, `Unit` |
| `tbl_Test_Result` | `ID_Test_Result` | `ID_Test_Result`, `FK_Test_Task`, `Result`, `Result_Default` |
| `tbl_Conclusion` | `ID_Conclusion` | `ID_Conclusion`, `FK_Activity`, `Conclusion_resume`, `Conclusion_description` |
| `tbl_Personal_Activity` | `ID_Personal_Activity` | `Report_Code`, `Personal`, `N_persons`, `Hours`, `ID_Personal_Activity` |
| `tbl_Tools_Activity` | `ID_Tool_Activity` | `ID_Tool_Activity`, `Report_Code`, `Name_Serie`, `Q_tools`, `Hours` |
| `tbl_Equipment_Activity_Area` | `ID_Equipment_Activity_Area` | `ID_Equipment_Activity_Area`, `ID_Equipment`, `ID_Activity`, `ID_Area`, `Name_Activity_Equipment`, `Notes` |
| `tbl_Worker` | `ID_Worker` | `ID_Worker`, `Name`, `Active`, `Path_Sign`, `Coordinator`, `Area`, `Email`, `Role` |
| `tbl_Tool` | `ID_Tool` | `ID_Tool`, `Model`, `Description`, `Serie`, `Brand`, `Name_short`, `Name_Serie` |
| `tbl_Certification` | `ID_Certification` | `ID_Certification`, `Calibration_Company`, `Certification_Number`, `Calibration_Date`, `Certificate_Validity`, `Next_Calibration`, `FK_Tool`, `Active`, `Path` |

### BD_Storage.xlsx

| Hoja | Clave | Encabezados observados |
| --- | --- | --- |
| `tbl_WorkMaintenanceCorrective` | `ID_WorkMaintenanceCorrective` | `ID_WorkMaintenanceCorrective`, `Date`, `Hour`, `Code`, `Name`, `TypeWork`, `Is_Finished` |
| `tbl_Scheduled_Activities` | `ID_Scheduled_Activities` | `ID_Scheduled_Activities`, `Report_Code`, `Month_Name`, `Month`, `Year`, `Item`, `Total_hours`, `Q_workers`, `FK_Equipment_Activity_Area`, `Date_Activity_Scheduled`, `Turn`, `Date_Activity_Done`, `Order_SAP`, `OT`, `Is_Done`, `FK_Maintenance_Storage` |
| `Maintenance_Storage` | `ID` | `ID`, `Site`, `Proyect`, `Phase`, `System`, `ManualRef`, `Frequency`, `Code`, `InformCode`, `Worker`, `Date`, `DateEnd`, `Year`, `Month`, `Month_Name`, `Week`, `Day`, `Day_Name`, `HourInit`, `HourEnd`, `TimeMaintenanceMinutes`, `EquipmentN1`, `EquipmentN2`, `EquipmentN3`, `ActivityType`, `Activity`, `MaintenanceType`, `Subsystem`, `AreaN1`, `AreaN2`, `AreaN3`, `AreaN4`, `Conclusion`, `AditionalComments`, `RealCreatedAt_Hour`, `RealFinishedAt_Hour`, `UserCreation`, `EmailUserCreation`, `FK_Scheduled_Activities` |
| `tbl_CorrectiveReports_Detail` | `ID_CorrectiveReport` | `ID_CorrectiveReport`, `FK_Maintenance_Storage`, `NumReport`, `1_Site`, `1_Proyect`, `1_Phase`, `1_System`, `1_AreaN1`, `1_AreaN2`, `1_AreaN3`, `1_FK_AreaN4`, `1_AreaN4`, `1_SubsystemSAP`, `1_FK_EquipmentReported`, `1_EquipmentCatReported`, `1_EquipmentN2Reported`, `1_EquipmentN3Reported`, `1_NameSAP`, `1_CodeSAP`, `1_DateCreationNotification`, `1_HourCreationNotification`, `1_Workers`, `2_FK_EquipmentReal`, `2_EquipmentN1Real`, `2_EquipmentN2Real`, `2_EquipmentN3Real`, `2_EquipmentCatReal`, `2_SubsystemID`, `2_SubsystemReal`, `2_IsCriticalElement`, `3_RecordedSymptomSAP`, `3_TechDescription`, `3_OperationalImpact`, `4_FailureType`, `5_ActivitiesDoneResume`, `7_FunctionalTest`, `7_ResultTest`, `7_ReleasedService`, `7_ResponsibleValidation`, `8_ResponseDate`, `8_ResponseHour`, `8_StartCorrectiveServiceDate`, `8_StartCorrectiveServiceHour`, `8_EndCorrectiveServiceDate`, `8_EndCorrectiveServiceHour`, `8_LiberationDate`, `8_LiberationHour`, `9_Conclusion`, `9_AditionalComments`, `RealStartDate`, `RealFinishedDate`, `UserCreationReport`, `EmailCreationReport`, `FK_WorkMaintenance`, `EndReportPoint` |
| `tbl_CorrectiveActivities` | `ID_CorrectiveActivities` | `ID_CorrectiveActivities`, `FK_MaintenanceStorage`, `FK_TypeActivity`, `NameActivity`, `Description`, `DateIni`, `HourIni`, `DateEnd`, `HourEnd`, `Order` |
| `tbl_Workers_Activity` | `ID_Workers_Activity` | `ID_Workers_Activity`, `FK_Maintenance_Storage`, `FK_Worker` |
| `Tools_Activity` | `ID_Tool_Activity` | `ID_Tool_Activity`, `FK_Maintenance_Storage`, `FK_Tool`, `FK_Certification` |
| `Tasks_activity` | `ID_Tasks_activity` | `ID_Maintenance_Storage`, `Task`, `Check`, `Comment`, `ID_Tasks_activity` |
| `tbl_Test_Result_Activity` | `ID_Test_Result_Activity` | `ID_Test_Result_Activity`, `FK_Tasks_activity`, `FK_Test_Task`, `Name_Test`, `Result`, `FK_Activity_Task` |
| `Images_Activity` | `ID_Image` | `ID_Activity`, `Path_image`, `Path_URL`, `Name_image`, `Title`, `ID_Image`, `BLOCK_ID` |
| `tbl_Reports` | `Id_Doc` | `Id_Doc`, `FK_Maintenance_Storage`, `URL_File`, `Path_File`, `Format`, `Report_Type`, `Name_File` |
| `tbl_Calibration` | `ID_Calibration` | `ID_Calibration`, `FK_Maintenance_Storage`, `FK_Report`, `CDV`, `Frequency`, `Date_Calibration`, `Location`, `Type_CDV`, `Number_CDV`, `Jumpers`, `Rail_Current`, `TCA9` |
| `tbl_ComponentMovement` | `ID_ComponentMovement` | `ID_ComponentMovement`, `FK_CorrectiveActivities`, `FK_Component`, `ComponentName_SN`, `FK_FromLocation`, `FromLocationName`, `FK_ToLocation`, `ToLocationName`, `FK_FromSlotLocation`, `FK_ToSlotLocation`, `FK_StatusComponent`, `StatusComponentName`, `FK_MovementType`, `MovementTypeName`, `MovedAt`, `FK_Maintenance`, `Notes`, `MovementKey` |
| `tbl_WorkOrderComponent` | `ID_WorkOrderComponent` | `ID_WorkOrderComponent`, `FK_Maintenance`, `FK_CorrectiveActivities`, `FK_Equipment`, `EquipmentName`, `FK_Component`, `ComponentName`, `FK_MovementType`, `MovementTypeName`, `FK_StatusComponent`, `StatusComponentName`, `DateAction`, `Notes` |
| `tbl_InstalledComponent` | `ID_InstalledComponent` | `ID_InstalledComponent`, `FK_Component`, `FK_Equipment`, `FK_SlotLocation`, `InstalledAt`, `RemovedAt`, `FK_Maintenance` |
