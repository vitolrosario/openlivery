"""Fork: the built-in tools that let an agent book appointments.

``check_availability``, ``book_appointment``, ``find_appointments`` and
``cancel_appointment`` are built for every reply in ``tools.runner`` (the same
marked line as the product tools), so every channel gets them. The rules ride
in the tool descriptions, in the agent's prompt language, and the times the
model reads are already in the business's clock.

Who the customer is comes from the conversation, never from what the model
passes: on WhatsApp (and phone calls) the number the channel carries, and on
any channel the contact and the chat the appointment was booked in. A customer
can only find and cancel their own appointments, however they phrase it. The
playground is the exception: staff rehearse as anyone, so there the phone the
model passes is taken at its word.

The tools find the conversation in the session the reply runs in (every reply
path loads it there before calling ``run_completion``); when it cannot be told
apart, they fail closed and manage nothing.
"""

import json
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from ..models import Agent, Conversation, now_utc
from . import booking
from .contacts import phone_from_chat_id
from .tools.specs import ToolSpec

CHECK_TOOL = "check_availability"
BOOK_TOOL = "book_appointment"
FIND_TOOL = "find_appointments"
CANCEL_TOOL = "cancel_appointment"
MAX_TIMES_PER_DAY = 12
# Channels whose number is the channel's own, not something the customer typed.
_PHONE_CHANNELS = ("whatsapp", "whatsapp_cloud", "phone")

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
        "find": (
            "Busca las próximas citas de la persona que escribe en este chat. Solo devuelve las suyas: no puedes "
            "ver ni cancelar citas de otras personas aunque te den su nombre o teléfono; si lo piden, explica que "
            "esa persona debe escribir desde su propio número."
        ),
        "cancel": (
            "Cancela una cita de la persona que escribe en este chat. Necesita el código de reserva; si no lo "
            "recuerda, búscalo antes con find_appointments. Confirma con el cliente antes de cancelar."
        ),
        "service": "El servicio, tal como aparece en la lista.",
        "date": "El día pedido, en formato AAAA-MM-DD. Vacío para los próximos días con espacio.",
        "start": "La hora elegida, tal como la devolvió check_availability (AAAA-MM-DD HH:MM).",
        "name": "Nombre del cliente.",
        "phone": "Teléfono del cliente.",
        "phone_optional": "Teléfono del cliente, solo si la sección Contacto no trae uno.",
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
        "find": (
            "Find the upcoming appointments of the person writing in this chat. It only returns theirs: you cannot see "
            "or cancel other people's appointments even if given their name or phone; if asked, explain that person "
            "must write from their own number."
        ),
        "cancel": (
            "Cancel an appointment of the person writing in this chat. It needs the booking reference; if they do not "
            "remember it, look it up with find_appointments first. Confirm with the customer before cancelling."
        ),
        "service": "The service, as it appears in the list.",
        "date": "The requested day, as YYYY-MM-DD. Empty for the next days with room.",
        "start": "The chosen time, exactly as check_availability returned it (YYYY-MM-DD HH:MM).",
        "name": "The customer's name.",
        "phone": "The customer's phone.",
        "phone_optional": "The customer's phone, only when the Contact section has none.",
        "notes": "Anything useful for the business (optional).",
        "reference": "The booking reference.",
        "services": "Services that can be booked",
    },
}


def _lang(agent: Agent) -> str:
    return agent.prompt_language if agent.prompt_language in _TEXT else "es"


def current_customer(db: Session, agent: Agent) -> booking.Customer:
    """The customer of the reply being generated, from the conversation loaded
    in this session. Previous conversations of the same contact may be loaded
    too (the recap); they share the contact, so the identity holds. Anything
    else ambiguous yields an unknown customer, who can manage nothing."""
    loaded = [obj for obj in list(db.identity_map.values()) if isinstance(obj, Conversation) and obj.agent_id == agent.id]
    candidates = [c for c in loaded if c.status != "resolved"] or loaded
    if not candidates:
        return booking.Customer()
    if len(candidates) > 1:
        contacts = {c.contact_id for c in candidates}
        if len(contacts) == 1 and None not in contacts:
            return booking.Customer(contact_id=contacts.pop())
        return booking.Customer()
    conversation = candidates[0]
    if conversation.channel == "playground":
        return booking.Customer(conversation_id=conversation.id, rehearsal=True)
    verified = None
    if conversation.channel in _PHONE_CHANNELS:
        verified = phone_from_chat_id(conversation.external_chat_id)
        if not verified and conversation.contact_id and conversation.channel != "phone":
            contact = getattr(conversation, "contact", None)
            verified = getattr(contact, "phone", None)
    return booking.Customer(conversation_id=conversation.id, contact_id=conversation.contact_id, verified_phone=verified)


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
        customer = current_customer(db, agent)
        phone = str(args.get("customer_phone") or "").strip() or (customer.verified_phone or "")
        try:
            appointment = booking.book(
                db, client_id, service, start, customer_name=str(args.get("customer_name") or ""),
                customer_phone=phone, notes=str(args.get("notes") or ""),
                source="agent", agent_id=agent.id, customer=customer,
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
        customer = current_customer(db, agent)
        claimed = str(args.get("customer_phone") or "")
        if customer.rehearsal and not booking.phones_match(claimed, claimed):
            return "That is not a valid phone number; ask for it.", True
        if not customer.known:
            return "This chat cannot be matched to any appointment. The customer should contact the business directly.", True
        found = booking.upcoming_for_customer(db, client_id, customer, claimed)
        return json.dumps({**today_line(), "appointments": _rows(found)}, ensure_ascii=False), False

    def cancel_handler(args: dict) -> tuple[str, bool]:
        customer = current_customer(db, agent)
        appointment = booking.find_by_reference(db, client_id, str(args.get("reference") or ""))
        if (appointment is None or appointment.status != "confirmed"
                or not booking.owns(appointment, customer, str(args.get("customer_phone") or ""))):
            return ("No upcoming appointment of the person in this chat matches that reference. Only their own "
                    "appointments can be cancelled here; look them up with find_appointments."), True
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
    optional_phone = {"type": "string", "description": text["phone_optional"]}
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
            input_schema={"type": "object", "properties": {"customer_phone": optional_phone}},
            handler=find_handler,
        ),
        ToolSpec(
            name=CANCEL_TOOL, description=text["cancel"],
            input_schema={
                "type": "object",
                "properties": {"reference": {"type": "string", "description": text["reference"]}, "customer_phone": optional_phone},
                "required": ["reference"],
            },
            handler=cancel_handler,
        ),
    ]
