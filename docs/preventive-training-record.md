# Registro de Entrenamiento en Preventivos

Cada actividad preventiva programada puede tener un Registro de Entrenamiento
FR-0072.1. El capacitador abre **Registro**, prepara el borrador con su cuenta
y completa el tema, fecha, cargo y horario. La opción (8) se preselecciona;
08:00 y 08:10 son valores iniciales editables. El documento muestra la duración
como HH:MM, calculada a partir del horario de la misma fecha.

El capacitador firma una sola vez. El PDF repite su nombre y trazo en
«Capacitador» y «Responsable del Registro (19)». Cada asistente completa su
nombre, empresa/área y documento y firma en la misma tablet. El formato admite
hasta 20 asistentes. Cambiar los datos de la charla invalida las firmas; cambiar
o eliminar un asistente invalida solo la firma de esa persona.

El usuario genera el PDF con conexión. El documento se guarda como quedó
firmado, separado del ATS. El inicio valida el registro en el servidor; no se
exige que el capacitador sea quien inicia el mantenimiento. Los preventivos
antiguos sin registro no reciben documentos retroactivos. Para los que sí lo
tienen, aparece al descargar el folio, junto al ATS y los reportes aplicables.

La base de datos requiere la migración `20261210_0037`.
`PREVENTIVE_TRAINING_REQUIRED` está activo por defecto y controla el requisito
de inicio. Los correctivos no cambian en esta etapa.
