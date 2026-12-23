"""Fork: appointments. Availability rules, the two doors, and the tools that let
an agent book, find and cancel."""
import json
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import Agent, Client
from app.models_booking import Appointment, BookingService
from app.services import ai as ai_module
from app.services import booking
from app.services.booking_tools import BOOK_TOOL, CANCEL_TOOL, CHECK_TOOL, FIND_TOOL, build_booking_specs
from conftest import TestingSession
from test_agent_tools import _ScriptedLLM, _patch_httpx, _setup_agent, _text_reply, _tool_call_reply

TZ = ZoneInfo("America/Santo_Domingo")
WEEKDAYS_9_TO_5 = [{"weekday": d, "start_time": "09:00", "end_time": "13:00"} for d in range(5)] + [
    {"weekday": d, "start_time": "14:00", "end_time": "17:00"} for d in range(5)
]


def _business(client: TestClient) -> tuple[str, str]:
    agent_id = _setup_agent(client)
    with TestingSession() as db:
        agent = db.get(Agent, agent_id)
        db.get(Client, agent.client_id).timezone = "America/Santo_Domingo"
        db.commit()
        return agent_id, str(agent.client_id)


def _next_weekday(weekday: int, after: date | None = None) -> date:
    day = (after or datetime.now(TZ).date()) + timedelta(days=1)
    while day.weekday() != weekday:
        day += timedelta(days=1)
    return day


def _service(client: TestClient, client_id: str, **fields) -> dict:
    payload = {"name": "Consulta", "duration_minutes": 30, **fields}
    response = client.post(f"/api/clients/{client_id}/booking/services", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# --- Availability ------------------------------------------------------------------


def test_availability_follows_hours_breaks_notice_closures_and_capacity(authenticated_client: TestClient):
    client = authenticated_client
    _, client_id = _business(client)
    base = f"/api/clients/{client_id}/booking"
    assert client.put(f"{base}/hours", json={"ranges": WEEKDAYS_9_TO_5}).status_code == 200
    long_one = _service(client, client_id, name="Limpieza", duration_minutes=90)
    monday = _next_weekday(0, datetime.now(TZ).date() + timedelta(days=2))

    with TestingSession() as db:
        service = db.get(BookingService, long_one["id"])
        starts = [s.strftime("%H:%M") for s in booking.available_starts(db, client_id, service, monday)]
    # 90 minutes fit from 9:00 to 11:30 and from 14:00 to 15:30, every 30 minutes; never across the break.
    assert starts == ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30", "14:00", "14:30", "15:00", "15:30"]

    # Weekends are closed, as is a closed day.
    with TestingSession() as db:
        service = db.get(BookingService, long_one["id"])
        assert booking.available_starts(db, client_id, service, monday + timedelta(days=5)) == []
    closure = client.post(f"{base}/closures", json={"day": monday.isoformat(), "note": "Feriado"})
    assert closure.status_code == 201
    assert client.post(f"{base}/closures", json={"day": monday.isoformat()}).status_code == 409
    assert client.get(f"{base}/availability", params={"service_id": long_one["id"], "date": monday.isoformat()}).json()["times"] == []
    client.delete(f"{base}/closures/{closure.json()['id']}")

    # One seat: a 10:00 booking blocks every start that would overlap it.
    short = _service(client, client_id, name="Consulta", duration_minutes=30)
    made = client.post(f"{base}/appointments", json={"service_id": short["id"], "start": f"{monday}T10:00", "customer_name": "Ana"})
    assert made.status_code == 201, made.text
    times = client.get(f"{base}/availability", params={"service_id": long_one["id"], "date": monday.isoformat()}).json()["times"]
    assert "09:00" not in times and "10:00" not in times and "10:30" in times
    # Staff cannot double-book a full slot either.
    again = client.post(f"{base}/appointments", json={"service_id": short["id"], "start": f"{monday}T10:00", "customer_name": "Luis"})
    assert again.status_code == 409
    # Two seats let it in.
    assert client.put(f"{base}/settings", json={"capacity": 2}).json()["capacity"] == 2
    assert client.post(f"{base}/appointments", json={"service_id": short["id"], "start": f"{monday}T10:00", "customer_name": "Luis"}).status_code == 201

    # Minimum notice and the booking window.
    with TestingSession() as db:
        service = db.get(BookingService, short["id"])
        fake_now = datetime.combine(monday, datetime.min.time(), tzinfo=TZ).replace(hour=9, minute=10).astimezone(timezone.utc)
        assert booking.available_starts(db, client_id, service, monday, now=fake_now)[0].strftime("%H:%M") == "10:30"
        far = datetime.now(TZ).date() + timedelta(days=60)
        assert booking.available_starts(db, client_id, service, _next_weekday(1, far)) == []


def test_settings_and_hours_validation(authenticated_client: TestClient):
    client = authenticated_client
    _, client_id = _business(client)
    base = f"/api/clients/{client_id}/booking"
    settings = client.get(f"{base}/settings").json()
    assert settings == {"slot_step_minutes": 30, "min_notice_minutes": 60, "max_days_ahead": 30, "capacity": 1, "timezone": "America/Santo_Domingo"}
    assert client.put(f"{base}/settings", json={"slot_step_minutes": 7}).status_code == 422
    assert client.put(f"{base}/settings", json={"capacity": 0}).status_code == 422
    overlap = [{"weekday": 0, "start_time": "09:00", "end_time": "12:00"}, {"weekday": 0, "start_time": "11:00", "end_time": "13:00"}]
    assert client.put(f"{base}/hours", json={"ranges": overlap}).status_code == 422
    assert client.put(f"{base}/hours", json={"ranges": [{"weekday": 0, "start_time": "12:00", "end_time": "09:00"}]}).status_code == 422
    assert client.post(f"{base}/services", json={"name": "X", "duration_minutes": 2}).status_code == 422
    assert client.post(f"{base}/services", json={"name": "X", "duration_minutes": 30, "currency": "DOLLAR"}).status_code == 422
    service = _service(client, client_id, price="1500", currency="dop")
    assert service["price"] == "1500.00" and service["currency"] == "DOP"


def test_deleting_a_service_keeps_its_appointments(authenticated_client: TestClient):
    client = authenticated_client
    _, client_id = _business(client)
    base = f"/api/clients/{client_id}/booking"
    service = _service(client, client_id)
    day = _next_weekday(2)
    assert client.post(f"{base}/appointments", json={"service_id": service["id"], "start": f"{day}T08:00", "customer_name": "Ana"}).status_code == 201
    assert client.delete(f"{base}/services/{service['id']}").status_code == 204
    listed = client.get(f"{base}/appointments", params={"from": day.isoformat(), "to": day.isoformat()}).json()
    assert listed[0]["service_name"] == "Consulta" and listed[0]["service_id"] is None and listed[0]["start_local"] == f"{day}T08:00"


# --- Doors -----------------------------------------------------------------------


def test_another_agency_cannot_reach_the_calendar(authenticated_client: TestClient):
    from conftest import login_legacy_owner

    client = authenticated_client
    _, client_id = _business(client)
    _service(client, client_id)
    login_legacy_owner(client)
    assert client.get(f"/api/clients/{client_id}/booking/services").status_code == 404
    assert client.get(f"/api/clients/{client_id}/booking/appointments", params={"from": "2026-01-01", "to": "2026-01-02"}).status_code == 404


def test_portal_agents_work_the_agenda_and_only_admins_configure_it(authenticated_client: TestClient):
    client = authenticated_client
    _, client_id = _business(client)
    service = _service(client, client_id)
    for email in ("owner@shop.do", "helper@shop.do"):
        assert client.post(f"/api/clients/{client_id}/portal-users", json={"name": "P", "email": email, "password": "secure-portal"}).status_code == 201
    assert client.patch(f"/api/clients/{client_id}/portal", json={"portal_enabled": True}).status_code == 200
    slug = client.get(f"/api/clients/{client_id}").json()["portal_slug"]
    base = f"/api/portal/{slug}/booking"
    day = _next_weekday(3)

    session = client.post(f"/api/portal/{slug}/login", json={"email": "helper@shop.do", "password": "secure-portal"}).json()
    assert "booking.manage" not in session["permissions"]
    made = client.post(f"{base}/appointments", json={"service_id": service["id"], "start": f"{day}T08:00", "customer_name": "Ana"})
    assert made.status_code == 201 and made.json()["source"] == "portal"
    assert client.patch(f"{base}/appointments/{made.json()['id']}", json={"status": "cancelled"}).json()["status"] == "cancelled"
    assert client.post(f"{base}/services", json={"name": "Nope", "duration_minutes": 30}).status_code == 403
    assert client.put(f"{base}/hours", json={"ranges": []}).status_code == 403
    assert client.put(f"{base}/settings", json={"capacity": 3}).status_code == 403

    session = client.post(f"/api/portal/{slug}/login", json={"email": "owner@shop.do", "password": "secure-portal"}).json()
    assert "booking.manage" in session["permissions"]
    assert client.put(f"{base}/hours", json={"ranges": WEEKDAYS_9_TO_5}).status_code == 200
    # Both doors read the same calendar.
    assert len(client.get(f"/api/clients/{client_id}/booking/hours").json()["ranges"]) == 10


# --- Agent tools -------------------------------------------------------------------


def _open_every_day(client: TestClient, client_id: str) -> None:
    ranges = [{"weekday": d, "start_time": "08:00", "end_time": "20:00"} for d in range(7)]
    assert client.put(f"/api/clients/{client_id}/booking/hours", json={"ranges": ranges}).status_code == 200


def test_tools_only_with_active_services_and_the_agent_switch_on(authenticated_client: TestClient):
    client = authenticated_client
    agent_id, client_id = _business(client)
    with TestingSession() as db:
        assert build_booking_specs(db, db.get(Agent, agent_id)) == []
    service = _service(client, client_id)
    with TestingSession() as db:
        assert [s.name for s in build_booking_specs(db, db.get(Agent, agent_id))] == [CHECK_TOOL, BOOK_TOOL, FIND_TOOL, CANCEL_TOOL]
    client.patch(f"/api/clients/{client_id}/booking/services/{service['id']}", json={"active": False})
    with TestingSession() as db:
        assert build_booking_specs(db, db.get(Agent, agent_id)) == []
    client.patch(f"/api/clients/{client_id}/booking/services/{service['id']}", json={"active": True})
    assert client.put(f"/api/agents/{agent_id}/booking/settings", json={"booking_enabled": False}).json() == {"booking_enabled": False}
    with TestingSession() as db:
        assert build_booking_specs(db, db.get(Agent, agent_id)) == []


def _load_conversation(db, conversation_id: str):
    """Put the conversation in the session, the way every reply path does."""
    from app.models import Conversation
    return db.get(Conversation, conversation_id)


def _as_channel(conversation_id: str, channel: str, chat_id: str | None = None) -> None:
    from app.models import Conversation
    with TestingSession() as db:
        conversation = db.get(Conversation, conversation_id)
        conversation.channel = channel
        conversation.external_chat_id = chat_id
        db.commit()


def test_playground_rehearses_as_anyone(authenticated_client: TestClient):
    """Staff test from the playground, so there the phone the model passes is
    taken at its word."""
    client = authenticated_client
    agent_id, client_id = _business(client)
    _open_every_day(client, client_id)
    _service(client, client_id, name="Corte de cabello", duration_minutes=45)
    day = datetime.now(TZ).date() + timedelta(days=2)
    conversation = client.post("/api/conversations", json={"agent_id": agent_id}).json()

    with TestingSession() as db:
        held = _load_conversation(db, conversation["id"])  # noqa: F841 - kept alive, as the reply paths do
        tools = {s.name: s for s in build_booking_specs(db, db.get(Agent, agent_id))}
        result = json.loads(tools[CHECK_TOOL].handler({"service": "corte de cabello", "date": day.isoformat()})[0])
        assert result["requested_day_available"] and result["timezone"] == "America/Santo_Domingo"
        first = result["days"][0]["times"][0]
        assert first == f"{day} 08:00"
        assert tools[CHECK_TOOL].handler({"service": "Masaje"})[1] is True
        booked = json.loads(tools[BOOK_TOOL].handler({
            "service": "Corte de cabello", "start": first, "customer_name": "Ana Pérez", "customer_phone": "+1 809-555-1234",
        })[0])
        assert booked["booked"] and booked["time"] == "08:00" and booked["ends"] == "08:45" and len(booked["reference"]) == 6
        again = tools[BOOK_TOOL].handler({"service": "Corte de cabello", "start": first, "customer_name": "Luis", "customer_phone": "8095550000"})
        assert again[1] is True and "no longer available" in again[0]
        odd = tools[BOOK_TOOL].handler({"service": "Corte de cabello", "start": f"{day} 08:10", "customer_name": "Luis", "customer_phone": "8095550000"})
        assert odd[1] is True

    with TestingSession() as db:
        held = _load_conversation(db, conversation["id"])  # noqa: F841 - kept alive, as the reply paths do
        tools = {s.name: s for s in build_booking_specs(db, db.get(Agent, agent_id))}
        found = json.loads(tools[FIND_TOOL].handler({"customer_phone": "18095551234"})[0])["appointments"]
        assert [a["reference"] for a in found] == [booked["reference"]]
        assert tools[CANCEL_TOOL].handler({"reference": booked["reference"], "customer_phone": "8095559999"})[1] is True
        assert json.loads(tools[CANCEL_TOOL].handler({"reference": booked["reference"].lower(), "customer_phone": "809 555 1234"})[0])["cancelled"]
    with TestingSession() as db:
        row = db.scalar(select(Appointment))
        assert row.status == "cancelled" and row.source == "agent" and str(row.agent_id) == agent_id


def test_on_whatsapp_a_customer_only_manages_their_own_appointments(authenticated_client: TestClient):
    """The number the chat comes from decides whose appointments these are,
    whatever phone or reference the customer types."""
    client = authenticated_client
    agent_id, client_id = _business(client)
    _open_every_day(client, client_id)
    service = _service(client, client_id, name="Consulta", duration_minutes=30)
    day = datetime.now(TZ).date() + timedelta(days=2)
    # Someone else's appointment, booked by staff with their number.
    other = client.post(f"/api/clients/{client_id}/booking/appointments", json={
        "service_id": service["id"], "start": f"{day}T10:00", "customer_name": "Otra Persona", "customer_phone": "18095550000",
    }).json()
    mine_by_staff = client.post(f"/api/clients/{client_id}/booking/appointments", json={
        "service_id": service["id"], "start": f"{day}T11:00", "customer_name": "Victor", "customer_phone": "809-555-1234",
    }).json()

    chat = client.post("/api/conversations", json={"agent_id": agent_id}).json()
    _as_channel(chat["id"], "whatsapp", "18095551234@s.whatsapp.net")
    with TestingSession() as db:
        held = _load_conversation(db, chat["id"])  # noqa: F841 - kept alive, as the reply paths do
        tools = {s.name: s for s in build_booking_specs(db, db.get(Agent, agent_id))}
        # Claiming the other person's number changes nothing.
        found = json.loads(tools[FIND_TOOL].handler({"customer_phone": "18095550000"})[0])["appointments"]
        assert [a["reference"] for a in found] == [mine_by_staff["reference"]]
        refused = tools[CANCEL_TOOL].handler({"reference": other["reference"], "customer_phone": "18095550000"})
        assert refused[1] is True
        booked = json.loads(tools[BOOK_TOOL].handler({
            "service": "Consulta", "start": f"{day} 12:00", "customer_name": "Victor", "customer_phone": "",
        })[0])
        assert booked["booked"]
        assert json.loads(tools[CANCEL_TOOL].handler({"reference": mine_by_staff["reference"]})[0])["cancelled"]
    with TestingSession() as db:
        rows = {a.customer_name + a.start_at.astimezone(TZ).strftime("%H"): a for a in db.scalars(select(Appointment))}
        assert rows["Otra Persona10"].status == "confirmed"
        made = rows["Victor12"]
        # Booked from the chat: the chat's number, its contact and the conversation.
        assert made.customer_phone == "18095551234" and str(made.conversation_id) == chat["id"]


def test_on_the_widget_only_what_this_chat_booked(authenticated_client: TestClient):
    """No channel number to trust: the chat and its contact are the proof."""
    client = authenticated_client
    agent_id, client_id = _business(client)
    _open_every_day(client, client_id)
    service = _service(client, client_id, name="Consulta", duration_minutes=30)
    day = datetime.now(TZ).date() + timedelta(days=2)
    stranger = client.post(f"/api/clients/{client_id}/booking/appointments", json={
        "service_id": service["id"], "start": f"{day}T10:00", "customer_name": "Otra", "customer_phone": "8095551234",
    }).json()
    chat = client.post("/api/conversations", json={"agent_id": agent_id}).json()
    _as_channel(chat["id"], "widget")
    with TestingSession() as db:
        held = _load_conversation(db, chat["id"])  # noqa: F841 - kept alive, as the reply paths do
        tools = {s.name: s for s in build_booking_specs(db, db.get(Agent, agent_id))}
        assert json.loads(tools[FIND_TOOL].handler({"customer_phone": "8095551234"})[0])["appointments"] == []
        assert tools[CANCEL_TOOL].handler({"reference": stranger["reference"], "customer_phone": "8095551234"})[1] is True
        booked = json.loads(tools[BOOK_TOOL].handler({
            "service": "Consulta", "start": f"{day} 12:00", "customer_name": "Visitante", "customer_phone": "8095557777",
        })[0])
        found = json.loads(tools[FIND_TOOL].handler({})[0])["appointments"]
        assert [a["reference"] for a in found] == [booked["reference"]]


def test_without_a_conversation_nothing_can_be_managed(authenticated_client: TestClient):
    client = authenticated_client
    agent_id, client_id = _business(client)
    _open_every_day(client, client_id)
    service = _service(client, client_id)
    day = datetime.now(TZ).date() + timedelta(days=2)
    made = client.post(f"/api/clients/{client_id}/booking/appointments", json={
        "service_id": service["id"], "start": f"{day}T10:00", "customer_name": "Ana", "customer_phone": "8095551234",
    }).json()
    with TestingSession() as db:
        tools = {s.name: s for s in build_booking_specs(db, db.get(Agent, agent_id))}
        assert tools[FIND_TOOL].handler({"customer_phone": "8095551234"})[1] is True
        assert tools[CANCEL_TOOL].handler({"reference": made["reference"], "customer_phone": "8095551234"})[1] is True


def test_a_real_whatsapp_reply_sees_the_chats_number(authenticated_client: TestClient, monkeypatch):
    """Through the actual inbound path: the conversation the tools read is the
    one the message arrived in."""
    from unittest.mock import AsyncMock
    from app.config import get_settings
    from app.services import whatsapp as whatsapp_service

    client = authenticated_client
    agent_id, client_id = _business(client)
    _open_every_day(client, client_id)
    service = _service(client, client_id, name="Consulta", duration_minutes=30)
    day = datetime.now(TZ).date() + timedelta(days=2)
    other = client.post(f"/api/clients/{client_id}/booking/appointments", json={
        "service_id": service["id"], "start": f"{day}T10:00", "customer_name": "Otra", "customer_phone": "573009990000",
    }).json()
    channel = client.put(f"/api/whatsapp/channels/{client_id}", json={"agent_id": agent_id}).json()
    monkeypatch.setattr(whatsapp_service, "bridge_command", AsyncMock(return_value={}))
    llm_calls: list[dict] = []
    _patch_httpx(monkeypatch, ai_module, _ScriptedLLM([
        _tool_call_reply("call_1", CANCEL_TOOL, json.dumps({"reference": other["reference"], "customer_phone": "573009990000"})),
        _tool_call_reply("call_2", BOOK_TOOL, json.dumps({"service": "Consulta", "start": f"{day} 12:00", "customer_name": "Sam", "customer_phone": ""})),
        _text_reply("Listo."),
    ], llm_calls))
    response = client.post(
        f"/api/internal/whatsapp/channels/{channel['id']}/inbound",
        headers={"X-Bridge-Token": get_settings().whatsapp_bridge_token},
        json={"external_message_id": "wa-1", "remote_jid": "573001112233@s.whatsapp.net", "sender_name": "Sam", "text": "Cancela la cita " + other["reference"]},
    )
    assert response.status_code == 200, response.text
    tool_messages = [m for m in llm_calls[-1]["payload"]["messages"] if m["role"] == "tool"]
    assert tool_messages[0]["content"].startswith("Tool call failed")
    assert '"booked": true' in tool_messages[1]["content"]
    with TestingSession() as db:
        rows = {a.customer_name: a for a in db.scalars(select(Appointment))}
        assert rows["Otra"].status == "confirmed"
        assert rows["Sam"].customer_phone == "573001112233" and rows["Sam"].conversation_id is not None


def test_playground_books_through_the_tools(authenticated_client: TestClient, monkeypatch):
    client = authenticated_client
    agent_id, client_id = _business(client)
    _open_every_day(client, client_id)
    _service(client, client_id, name="Consulta general", duration_minutes=30)
    day = datetime.now(TZ).date() + timedelta(days=3)

    llm_calls: list[dict] = []
    _patch_httpx(monkeypatch, ai_module, _ScriptedLLM([
        _tool_call_reply("call_1", CHECK_TOOL, json.dumps({"service": "Consulta general", "date": day.isoformat()})),
        _tool_call_reply("call_2", BOOK_TOOL, json.dumps({
            "service": "Consulta general", "start": f"{day} 09:00", "customer_name": "Ana", "customer_phone": "8095551234",
        })),
        _text_reply("Listo, tu cita quedó agendada."),
    ], llm_calls))
    conversation = client.post("/api/conversations", json={"agent_id": agent_id}).json()
    detail = client.post(f"/api/conversations/{conversation['id']}/messages", json={"content": "Quiero una cita a las 9"})
    assert detail.status_code == 200, detail.text
    offered = [tool["function"]["name"] for tool in llm_calls[0]["payload"]["tools"]]
    assert offered == [CHECK_TOOL, BOOK_TOOL, FIND_TOOL, CANCEL_TOOL]
    tool_messages = [m for m in llm_calls[-1]["payload"]["messages"] if m["role"] == "tool"]
    assert '"booked": true' in tool_messages[1]["content"]
    listed = client.get(f"/api/clients/{client_id}/booking/appointments", params={"from": day.isoformat(), "to": day.isoformat()}).json()
    assert [(a["start_local"], a["customer_name"]) for a in listed] == [(f"{day}T09:00", "Ana")]
