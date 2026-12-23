"""Fork: the built-in tools that let an agent book appointments.

``check_availability``, ``book_appointment``, ``find_appointments`` and
``cancel_appointment`` are built for every reply in ``tools.runner`` (the same
marked line as the product tools), so every channel gets them. The rules ride
in the tool descriptions, in the agent's prompt language, and the times the
model reads are already in the business's clock.

The customer is identified by the phone the conversation's Contact section
gives the model; cancelling also needs the booking's reference, so knowing
someone's number is not enough to cancel their appointment.
"""

import json
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from ..models import Agent, now_utc
from . import booking
from .tools.specs import ToolSpec

CHECK_TOOL = "check_availability"
BOOK_TOOL = "book_appointment"
FIND_TOOL = "find_appointments"
CANCEL_TOOL = "cancel_appointment"
MAX_TIMES_PER_DAY = 12

_WEEKDAYS = {
    "es": ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
}

_TEXT = {
    "es": {
        "check": (
            "Consulta los horarios libres del negocio para un servicio. Úsala SIEMPRE antes de proponer u ofrecer "
            "una hora, y nunca inventes horarios. Las horas que devuelve ya están en la hora local del negocio. "
            "Si el día pedido no tiene horarios, la respuesta trae los próximos días con espacio: ofrécelos. "
            "Ofrece pocas opciones a la vez (dos o tres) en lugar de leer la lista completa."
        ),
        "book": (
            "Agenda una cita. Úsala solo cuando el cliente ya eligió el servicio y una hora que check_availability "
            "devolvió, y tienes su nombre. Para el teléfono usa el de la sección Contacto si existe; si no, pídelo. "
            "No digas que la cita quedó agendada hasta que esta herramienta responda con éxito; entonces confirma "
            "servicio, día, hora y el código de reserva. Si responde que la hora ya no está libre, consulta de nuevo "
            "y ofrece otra. Para cambiar una cita, agenda la nueva y luego cancela la anterior."
        ),
        "find": "Busca las próximas citas del cliente por su teléfono (el de la sección Contacto si existe).",
        "cancel": (
            "Cancela una cita. Necesita el código de reserva y el teléfono con que se agendó; si el cliente no "
            "recuerda el código, búscalo antes con find_appointments. Confirma con el cliente antes de cancelar."
        ),
        "service": "El servicio, tal como aparece en la lista.",
        "date": "El día pedido, en formato AAAA-MM-DD. Vacío para los próximos días con espacio.",
        "start": "La hora elegida, tal como la devolvió check_availability (AAAA-MM-DD HH:MM).",
        "name": "Nombre del cliente.",
        "phone": "Teléfono del cliente.",
        "notes": "Detalles útiles para el negocio (opcional).",
        "reference": "El código de reserva.",
        "services": "Servicios que se pueden agendar",
    },
    "en": {
        "check": (
            "Check the business's open times for a service. ALWAYS use it before offering a time, and never invent "
            "times. The times it returns are already in the business's local time. If the requested day has none, "
            "the answer lists the next days with room: offer those. Offer a few options at a time (two or three) "
            "instead of reading the whole list."
        ),
        "book": (
            "Book an appointment. Use it only once the customer picked the service and a time check_availability "
            "returned, and you have their name. For the phone use the one in the Contact section when there is one; "
            "otherwise ask. Do not say it is booked until this tool succeeds; then confirm the service, day, time and "
            "booking reference. If it says the time is no longer free, check again and offer another. To change an "
            "appointment, book the new one and then cancel the old one."
        ),
        "find": "Find the customer's upcoming appointments by their phone (the one in the Contact section when there is one).",
        "cancel": (
            "Cancel an appointment. It needs the booking reference and the phone it was booked with; if the customer "
            "does not remember the reference, look it up with find_appointments first. Confirm with the customer before "
            "cancelling."
        ),
        "service": "The service, as it appears in the list.",
        "date": "The requested day, as YYYY-MM-DD. Empty for the next days with room.",
        "start": "The chosen time, exactly as check_availability returned it (YYYY-MM-DD HH:MM).",
        "name": "The customer's name.",
        "phone": "The customer's phone.",
        "notes": "Anything useful for the business (optional).",
        "reference": "The booking reference.",
        "services": "Services that can be booked",
    },
}


def _lang(agent: Agent) -> str:
    return agent.prompt_language if agent.prompt_language in _TEXT else "es"


def build_booking_specs(db: Session, agent: Agent) -> list[ToolSpec]:
    """The booking tools for this agent, or none when the agent has booking
    turned off or its client has no active service."""
    if not booking.agent_booking_enabled(db, agent.id) or not booking.has_active_services(db, agent.client_id):
        return []
    lang = _lang(agent)
    text, weekdays = _TEXT[lang], _WEEKDAYS[lang]
    client_id = agent.client_id
    zone = booking.client_zone(db, client_id)
    services = booking.list_services(db, client_id, active_only=True)
    by_name = {service.name: service for service in services}

    def service_named(name: str):
        name = (name or "").strip()
        return by_name.get(name) or next((s for s in services if s.name.casefold() == name.casefold()), None)

    def day_label(day: date) -> str:
        return f"{weekdays[day.weekday()]} {day.isoformat()}"

    def local_now() -> datetime:
        return now_utc().astimezone(zone)

    def today_line() -> dict:
        now = local_now()
        return {"today": day_label(now.date()), "now": now.strftime("%H:%M"), "timezone": zone.key}

    def check_handler(args: dict) -> tuple[str, bool]:
        service = service_named(str(args.get("service") or ""))
        if service is None:
            return "Unknown service. The services are: " + ", ".join(by_name), True
        raw = str(args.get("date") or "").strip()
        start_day = local_now().date()
        if raw:
            try:
                start_day = date.fromisoformat(raw[:10])
            except ValueError:
                return f"'{raw}' is not a date like 2026-01-31", True
        days = []
        if raw:
            starts = booking.available_starts(db, client_id, service, start_day)
            if starts:
                days = [(start_day, starts)]
        if not days:
            days = booking.next_open_days(db, client_id, service, start_day + (timedelta(days=1) if raw else timedelta()))
        result = {
            **today_line(),
            "service": service.name, "duration_minutes": service.duration_minutes,
            "requested_day_available": bool(raw) and bool(days) and days[0][0] == start_day,
            "days": [
                {"day": day_label(day), "times": [f"{day.isoformat()} {s.strftime('%H:%M')}" for s in starts[:MAX_TIMES_PER_DAY]]}
                for day, starts in days
            ],
        }
        if not days:
            result["note"] = "No open times in the coming weeks. Say so; do not invent times."
        return json.dumps(result, ensure_ascii=False), False

    def book_handler(args: dict) -> tuple[str, bool]:
        service = service_named(str(args.get("service") or ""))
        if service is None:
            return "Unknown service. The services are: " + ", ".join(by_name), True
        raw = str(args.get("start") or "").strip().replace("T", " ")
        try:
            start = datetime.strptime(raw[:16], "%Y-%m-%d %H:%M").replace(tzinfo=zone)
        except ValueError:
            return f"'{raw}' is not a time like 2026-01-31 15:30. Use one check_availability returned.", True
        try:
            appointment = booking.book(
                db, client_id, service, start, customer_name=str(args.get("customer_name") or ""),
                customer_phone=str(args.get("customer_phone") or ""), notes=str(args.get("notes") or ""),
                source="agent", agent_id=agent.id,
            )
        except booking.BookingError as exc:
            if exc.status_code == 409:
                return "That time is no longer available. Check availability again and offer another time.", True
            return exc.detail, True
        local = appointment.start_at.astimezone(zone)
        return json.dumps({
            "booked": True, "reference": appointment.reference, "service": appointment.service_name,
            "day": day_label(local.date()), "time": local.strftime("%H:%M"),
            "ends": appointment.end_at.astimezone(zone).strftime("%H:%M"), "customer_name": appointment.customer_name,
        }, ensure_ascii=False), False

    def _rows(appointments) -> list[dict]:
        return [
            {"reference": a.reference, "service": a.service_name, "day": day_label(a.start_at.astimezone(zone).date()),
             "time": a.start_at.astimezone(zone).strftime("%H:%M")}
            for a in appointments
        ]

    def find_handler(args: dict) -> tuple[str, bool]:
        phone = str(args.get("customer_phone") or "")
        if not booking.phones_match(phone, phone):
            return "That is not a valid phone number; ask for it.", True
        found = booking.upcoming_for_phone(db, client_id, phone)
        return json.dumps({**today_line(), "appointments": _rows(found)}, ensure_ascii=False), False

    def cancel_handler(args: dict) -> tuple[str, bool]:
        appointment = booking.find_by_reference(db, client_id, str(args.get("reference") or ""))
        if (appointment is None or appointment.status != "confirmed"
                or not booking.phones_match(appointment.customer_phone, str(args.get("customer_phone") or ""))):
            return "No upcoming appointment matches that reference and phone. Look it up with find_appointments.", True
        if appointment.end_at <= now_utc():
            return "That appointment is already in the past.", True
        booking.cancel(db, appointment)
        return json.dumps({"cancelled": True, "reference": appointment.reference, **_rows([appointment])[0]}, ensure_ascii=False), False

    listing = "\n".join(
        f"- {s.name} ({s.duration_minutes} min" + (f", {s.price:,.2f} {s.currency or ''}".rstrip() if s.price is not None else "") + ")"
        + (f": {' '.join(s.description.split())[:160]}" if s.description else "")
        for s in services
    )
    service_prop = {"type": "string", "description": text["service"], "enum": list(by_name)}
    phone_prop = {"type": "string", "description": text["phone"]}
    return [
        ToolSpec(
            name=CHECK_TOOL, description=f"{text['check']}\n{text['services']}:\n{listing}",
            input_schema={"type": "object", "properties": {"service": service_prop, "date": {"type": "string", "description": text["date"]}}, "required": ["service"]},
            handler=check_handler,
        ),
        ToolSpec(
            name=BOOK_TOOL, description=text["book"],
            input_schema={
                "type": "object",
                "properties": {
                    "service": service_prop, "start": {"type": "string", "description": text["start"]},
                    "customer_name": {"type": "string", "description": text["name"]}, "customer_phone": phone_prop,
                    "notes": {"type": "string", "description": text["notes"]},
                },
                "required": ["service", "start", "customer_name", "customer_phone"],
            },
            handler=book_handler,
        ),
        ToolSpec(
            name=FIND_TOOL, description=text["find"],
            input_schema={"type": "object", "properties": {"customer_phone": phone_prop}, "required": ["customer_phone"]},
            handler=find_handler,
        ),
        ToolSpec(
            name=CANCEL_TOOL, description=text["cancel"],
            input_schema={
                "type": "object",
                "properties": {"reference": {"type": "string", "description": text["reference"]}, "customer_phone": phone_prop},
                "required": ["reference", "customer_phone"],
            },
            handler=cancel_handler,
        ),
    ]
