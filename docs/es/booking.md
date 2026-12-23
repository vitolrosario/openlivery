# Citas (fork)

> Read in English: [booking.md](../en/booking.md)

Este fork permite que cada cliente reciba citas. Los agentes del cliente consultan horas libres, agendan, buscan y cancelan citas dentro de la conversación, en todos los canales. La agencia y el portal del cliente ven y gestionan la misma agenda. No interviene ningún calendario externo: los servicios, el horario y las citas viven en la base de datos de OpenLivery.

## Qué configura un negocio

- **Servicios:** nombre, descripción, duración (de 5 minutos a 12 horas), precio y moneda opcionales, y si se puede reservar. Un cliente puede tener hasta 100.
- **Horario:** rangos abiertos por día de la semana en la hora del negocio, hasta 4 por día. Dos rangos forman un descanso, y un día sin rangos está cerrado.
- **Días cerrados:** feriados y días libres. No se puede reservar en ellos.
- **Ajustes:**
  - *Horarios cada* N minutos (de 5 a 120, por defecto 30).
  - *Anticipación mínima* (por defecto 60 minutos).
  - *Reservar hasta* N días adelante (por defecto 30).
  - *Citas a la misma hora* (por defecto 1), para sillas, salas o personas que atienden a la vez.

Las horas están en la zona horaria del cliente, que se configura en la pestaña **Detalles** del cliente. Si el cliente queda en UTC, la pantalla de Citas muestra un aviso.

## Cómo se calculan las horas libres

No se calcula nada por adelantado. Para un día y un servicio, los rangos abiertos se dividen cada *horarios cada* minutos. Una hora de inicio se conserva si el servicio completo cabe dentro del rango, ya pasó la anticipación mínima, el día está dentro de la ventana de reserva y no está cerrado, y hay menos citas confirmadas superpuestas que *citas a la misma hora*. Las citas de cualquier servicio cuentan para ese límite.

Al agendar, se bloquea la fila de ajustes del cliente mientras se revisa y se guarda la cita. Dos clientes que piden el último cupo a la vez no pueden quedarse ambos con él.

## Quién lo gestiona

- **La agencia**, desde la página del cliente, en la pestaña **Citas**.
- **El cliente**, desde su portal, en **Citas** del menú principal. Todas las personas con sesión ven la agenda y pueden agendar, mover y cancelar citas, igual que atienden el inbox. Los servicios, el horario, los días cerrados y los ajustes solo aparecen para los roles con `booking.manage`, que tienen los administradores del portal. La API aplica la misma división.

## La agenda

La agenda tiene cuatro vistas. Cada navegador recuerda la última que se usó, y los teléfonos empiezan en la lista.

- **Mes:** el mes en cuadrícula, con hasta tres citas por día y "+N más". Los días cerrados aparecen rayados. Al hacer clic en un día se abre en la vista de día.
- **Semana:** una cuadrícula por horas de lunes a domingo, con un bloque por cita del tamaño de su duración y las citas superpuestas una al lado de otra. Las horas abiertas son blancas y una línea roja marca la hora actual. Al hacer clic en una hora vacía se empieza una cita nueva ahí. En el teléfono, la semana se desplaza de lado.
- **Día:** la misma cuadrícula para un día, junto al panel **Horas libres**. Eliges un servicio y haces clic en una hora libre para agendarla.
- **Lista:** los próximos 30 días, agrupados por día.

Al hacer clic en una cita se ve cuándo es, el teléfono, su código y quién la agendó, y se pueden editar sus notas, cambiarle la hora o cancelarla. La agenda se actualiza cada 30 segundos, así que las citas que agenda el agente aparecen solas.

El personal puede agendar fuera del horario, por ejemplo un favor para un cliente habitual, pero nunca en un horario que ya está lleno. El agente solo agenda horas que la consulta de disponibilidad ofreció.

## Cómo lo usa el agente

Cuando el cliente de un agente tiene al menos un servicio reservable, el agente recibe cuatro herramientas integradas:

- `check_availability(service, date)` devuelve las horas libres del día, o los próximos días con espacio. Las horas vienen en la hora del negocio, junto con la fecha de hoy allí.
- `book_appointment(service, start, customer_name, customer_phone, notes)` agenda una de las horas ofrecidas y devuelve un código de reserva de 6 caracteres.
- `find_appointments()` lista las próximas citas de la persona que escribe en el chat.
- `cancel_appointment(reference)` cancela una de ellas, por su código.

### Qué citas puede gestionar un chat

Un cliente solo puede buscar y cancelar sus propias citas. Quién es sale de la conversación, nunca de un teléfono o nombre que escriba:

- **WhatsApp y llamadas:** el número que trae el propio canal. Las citas agendadas con ese número son suyas, sin importar dónde se agendaron, incluso si las agendó el personal.
- **Cualquier canal:** las citas agendadas en el mismo chat o para el mismo contacto.
- **Todo lo demás** se rechaza. Decir "mi número es 809…" con el número de otra persona no encuentra nada, y un código que pertenece a otra persona no cancela.

Una cita agendada desde un chat queda vinculada a ese chat y a su contacto. En WhatsApp toma el número del chat, salvo que el cliente dé otro, por ejemplo al agendar para un familiar, y en ambos casos la sigue gestionando quien la agendó.

El **playground** es la excepción. Ahí el personal ensaya como cualquier cliente, así que el teléfono que recibe la herramienta se toma tal cual.

Los teléfonos coinciden aunque se escriban distinto ("809-555-1234" y "18095551234" son el mismo número).

Las reglas van en las descripciones de las herramientas, en el idioma del prompt del agente. Le indican no inventar ni ofrecer una hora que la consulta no devolvió, no decir que la cita quedó agendada antes de que la herramienta responda con éxito, y confirmar después el servicio, el día, la hora y el código. Para cambiar una cita, el agente agenda la nueva hora y luego cancela la anterior.

Mantén las instrucciones del agente coherentes con el horario configurado aquí. Si las instrucciones dicen "lunes a viernes, de 9 a 5" y el horario incluye el sábado, el agente puede repetirle las instrucciones al cliente.

### Desactivarlo para un agente

La pestaña **Conocimiento** del editor del agente tiene el interruptor **Agendar citas**, activado por defecto. Si se desactiva, ese agente no recibe las herramientas de citas.

## Todavía no incluido

- Recordatorios antes de la cita. Los seguimientos y las plantillas de WhatsApp son donde irían.
- Avisarle al negocio de cada cita nueva.
- Personal con calendario propio (quién atiende a quién). *Citas a la misma hora* solo cubre cupos intercambiables.
- Sincronizar con Google Calendar u Outlook.

## API

Puerta de la agencia, con sesión de la agencia, bajo `/api/clients/{client_id}/booking`. Puerta del portal, las mismas rutas bajo `/api/portal/{slug}/booking`.

- `GET`/`PUT .../settings`
- `GET`/`POST .../services`, `PATCH`/`DELETE .../services/{service_id}`
- `GET`/`PUT .../hours`, con cuerpo `{"ranges": [{"weekday": 0, "start_time": "09:00", "end_time": "13:00"}]}`. `weekday` 0 es lunes.
- `GET`/`POST .../closures`, `DELETE .../closures/{closure_id}`
- `GET .../availability?service_id=&date=AAAA-MM-DD`
- `GET .../appointments?from=AAAA-MM-DD&to=AAAA-MM-DD&include_cancelled=false` (tres meses como máximo)
- `POST .../appointments`, con cuerpo `{"service_id": ..., "start": "AAAA-MM-DDTHH:MM", "customer_name": ..., "customer_phone": ..., "notes": ...}`
- `PATCH .../appointments/{appointment_id}`, para cambiar `start`, el nombre, el teléfono o las notas, o `{"status": "cancelled"}`

Las horas que se envían y se devuelven como `start`, `start_local` y `end_local` están en la hora local del negocio. `start_at` y `end_at` son los instantes en UTC.

`GET`/`PUT /api/agents/{agent_id}/booking/settings`, con cuerpo `{"booking_enabled": true}`.

## Base de datos

Las tablas son `booking_settings`, `booking_services`, `booking_hours`, `booking_closures`, `appointments` y `agent_booking_settings`. Las crea `p0002_booking` en el entorno de migraciones del fork (`apps/api/migrations/products/`), que el contenedor aplica después de las migraciones principales.
