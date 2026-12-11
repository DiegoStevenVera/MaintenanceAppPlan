# ATS de mantenimiento preventivo

El ATS de Análisis de Trabajo Seguro se prepara, revisa y firma con conexión antes
de iniciar un preventivo. No aplica a correctivos ni se crea retroactivamente.
El Registro de Entrenamiento es un documento separado y no participa en este
flujo.

## Uso

1. Abre **ATS** en el preventivo programado y prepara el borrador. Revisa la
   tarea, ubicación, equipo de protección, requisitos, secuencia y ejecutantes.
2. Cada ejecutante seleccionado aparece de inmediato y firma su campo en la tablet.
   **Guardar borrador** guarda el avance sin firmar. Al confirmar una firma,
   también se guardan los cambios pendientes del formulario. El
   supervisor o ingeniero a cargo firma la autorización con su sesión activa.
   Los espacios de Jefe de Grupo y SSOMA quedan vacíos. Si se guarda un cambio
   al contenido o al personal firmado, se invalidan las firmas anteriores.
3. Con las firmas completas, pulsa **Generar ATS** al final del formulario.
   El servidor valida la revisión y las firmas, fija la hora de inicio impresa
   en el ATS y guarda el PDF definitivo. Generar no inicia el mantenimiento.
   La acción **Iniciar mantenimiento** sigue en el detalle del preventivo y
   registra su propia hora una vez que el ATS esté generado. Solo la persona
   que firmó como supervisor puede iniciar la actividad.
4. El folio vuelve a usar el ATS firmado: preventivo + ATS, o preventivo +
   calibración + ATS. Cada PDF se puede abrir y adjuntar al correo del folio.

La nota de ocho horas se reproduce del formato de referencia. No existe una
regla de vigencia ni bloqueo por duración.

## Despliegue y modelos

La revisión Alembic `20261210_0036` agrega `maintenance_ats_templates` y
`maintenance_ats`. La obligación se activa por entorno mediante
`PREVENTIVE_ATS_REQUIRED=true`. Antes de activarla fuera de DEV hay que
registrar los modelos aprobados para las plantillas preventivas vigentes. En
DEV, si no hay un modelo aprobado, el borrador se presenta como **Datos de
prueba** y su PDF lleva una advertencia. Un ATS de prueba no puede habilitar
un inicio fuera de DEV.

Cada modelo tiene la clave `(maintenance_template_id, revision)`. La revisión
más alta se copia en la actividad al preparar el ATS; se toma de
`maintenance_ats_templates.content`. El JSON se valida con `ATSContent`:
incluye `rows` con `task` y entre una y cuatro entradas en `hazards`, cada
una con `hazard`, `risk`, `consequence` y `control`. Los borradores y modelos
anteriores con un peligro por tarea se leen como una única entrada de `hazards`.
El PDF dibuja cuatro filas por tarea y deja vacías las que no corresponden.
El modelo puede incluir selecciones por defecto de `requirements`, `ppe` y
`collective`. No se almacenan firmas o confirmación de revisión en el modelo.

La plantilla de impresión `safety_analysis.html` reproduce el formato
ML2-AST-SSO-0069.1-FR, versión 06, aprobada el 12/02/2024. Presenta tres
tareas en la primera página y cuatro por página de continuación, con cinco
filas de firmas como mínimo al final. Solo se rellena la autorización de
supervisión o ingeniería a cargo; Jefe de Grupo y SSOMA quedan en blanco.
Al generar se guarda el HTML con las firmas, la hora fijada por el servidor
y el PDF. Abrirlo o generar el folio de nuevo no altera el formato ni la hora
de los ATS ya emitidos.
