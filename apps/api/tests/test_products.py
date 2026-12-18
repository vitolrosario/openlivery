"""Fork: the client's product catalog. The two doors (agency and portal), the
settings, the search and the tools that let an agent answer from it."""
import json
from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from app.models import Agent
from app.models_products import Product, ProductImage
from app.services import ai as ai_module
from app.services import products as catalog
from app.services.product_tools import PHOTO_TOOL, SEARCH_TOOL, build_product_specs
from conftest import TestingSession
from test_agent_tools import _ScriptedLLM, _patch_httpx, _setup_agent, _text_reply, _tool_call_reply


def _png(width: int = 40, height: int = 40) -> bytes:
    out = BytesIO()
    Image.new("RGB", (width, height), (10, 120, 200)).save(out, format="PNG")
    return out.getvalue()


def _client_of(agent_id: str) -> str:
    with TestingSession() as db:
        return str(db.get(Agent, agent_id).client_id)


def _product(client: TestClient, client_id: str, **fields) -> dict:
    payload = {"name": "Silla Nórdica", "price": "4500", "quantity": 12, **fields}
    response = client.post(f"/api/clients/{client_id}/products", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _image(client: TestClient, base: str, product_id: str, data: bytes | None = None):
    return client.post(f"{base}/{product_id}/images", files={"file": ("foto.png", data or _png(), "image/png")})


# --- Agency door --------------------------------------------------------------


def test_the_agency_manages_a_clients_catalog(authenticated_client: TestClient):
    client = authenticated_client
    client_id = _client_of(_setup_agent(client))
    base = f"/api/clients/{client_id}/products"

    # A new client sells in DOP until told otherwise; a product may use any currency.
    assert client.get(f"{base}/settings").json() == {"default_currency": "DOP"}
    chair = _product(client, client_id, sku="SN-01", description="Madera de roble")
    assert chair["currency"] == "DOP" and chair["price"] == "4500.00" and chair["quantity"] == 12
    lamp = _product(client, client_id, name="Lámpara", price="49.9", currency="usd", quantity=None)
    assert lamp["currency"] == "USD" and lamp["quantity"] is None

    assert client.put(f"{base}/settings", json={"default_currency": "eur"}).json() == {"default_currency": "EUR"}
    assert _product(client, client_id, name="Mesa")["currency"] == "EUR"
    assert client.put(f"{base}/settings", json={"default_currency": "D0P"}).status_code == 422

    # Partial updates: an explicit null stops tracking stock; omitted fields stay.
    updated = client.patch(f"{base}/{chair['id']}", json={"price": "4200.5", "quantity": None})
    assert updated.status_code == 200, updated.text
    assert updated.json()["price"] == "4200.50" and updated.json()["quantity"] is None
    assert updated.json()["sku"] == "SN-01" and updated.json()["description"] == "Madera de roble"

    # SKUs are unique per client, ignoring case; validation is enforced.
    assert client.post(base, json={"name": "Otra", "sku": "sn-01"}).status_code == 409
    assert client.post(base, json={"name": "Otra", "price": "-1"}).status_code == 422
    assert client.post(base, json={"name": "Otra", "quantity": -3}).status_code == 422
    assert client.post(base, json={"name": "Otra", "currency": "DOLLARS"}).status_code == 422

    # Images: normalized, listed in order, reordered, deleted.
    first = _image(client, base, chair["id"])
    assert first.status_code == 201, first.text
    assert first.json()["mime"] == "image/jpeg" and first.json()["filename"] == "foto.jpg"
    second = _image(client, base, chair["id"]).json()
    content = client.get(f"{base}/{chair['id']}/images/{first.json()['id']}/content")
    assert content.status_code == 200 and content.headers["content-type"].startswith("image/jpeg")
    reordered = client.put(f"{base}/{chair['id']}/images/order", json={"image_ids": [second["id"], first.json()["id"]]})
    assert [image["id"] for image in reordered.json()["images"]] == [second["id"], first.json()["id"]]
    assert client.put(f"{base}/{chair['id']}/images/order", json={"image_ids": [second["id"]]}).status_code == 422
    assert _image(client, base, chair["id"], b"not an image").status_code == 400
    pdf = client.post(f"{base}/{chair['id']}/images", files={"file": ("a.pdf", b"%PDF-1.4 hello", "application/pdf")})
    assert pdf.status_code == 400
    assert client.delete(f"{base}/{chair['id']}/images/{second['id']}").status_code == 204

    listed = client.get(base).json()
    assert [p["name"] for p in listed] == ["Silla Nórdica", "Lámpara", "Mesa"]
    assert len(listed[0]["images"]) == 1

    assert client.delete(f"{base}/{lamp['id']}").status_code == 204
    assert client.get(f"{base}/{lamp['id']}/images/x/content").status_code == 422
    assert [p["name"] for p in client.get(base).json()] == ["Silla Nórdica", "Mesa"]


def test_image_limit(authenticated_client: TestClient, monkeypatch):
    client = authenticated_client
    client_id = _client_of(_setup_agent(client))
    base = f"/api/clients/{client_id}/products"
    chair = _product(client, client_id)
    monkeypatch.setattr(catalog, "MAX_IMAGES_PER_PRODUCT", 1)
    assert _image(client, base, chair["id"]).status_code == 201
    assert _image(client, base, chair["id"]).status_code == 409


def test_another_agencys_client_is_out_of_reach(authenticated_client: TestClient):
    from conftest import login_legacy_owner

    client = authenticated_client
    client_id = _client_of(_setup_agent(client))
    chair = _product(client, client_id)
    login_legacy_owner(client)
    assert client.get(f"/api/clients/{client_id}/products").status_code == 404
    assert client.patch(f"/api/clients/{client_id}/products/{chair['id']}", json={"price": "1"}).status_code == 404
    assert client.get(f"/api/clients/{client_id}/products/settings").status_code == 404


def test_deleting_a_client_removes_its_catalog(authenticated_client: TestClient):
    client = authenticated_client
    client_id = _client_of(_setup_agent(client))
    chair = _product(client, client_id)
    assert _image(client, f"/api/clients/{client_id}/products", chair["id"]).status_code == 201
    response = client.request("DELETE", f"/api/clients/{client_id}")
    assert response.status_code in (200, 204), response.text
    with TestingSession() as db:
        assert db.scalars(select(Product)).all() == []
        assert db.scalars(select(ProductImage)).all() == []


# --- Portal door --------------------------------------------------------------


def _portal(client: TestClient, client_id: str) -> str:
    customer = client.get(f"/api/clients/{client_id}").json()
    for email in ("owner@shop.do", "helper@shop.do"):
        created = client.post(f"/api/clients/{client_id}/portal-users", json={"name": "P", "email": email, "password": "secure-portal"})
        assert created.status_code == 201, created.text
    assert client.patch(f"/api/clients/{client_id}/portal", json={"portal_enabled": True}).status_code == 200
    return customer["portal_slug"]


def _sign_in(client: TestClient, slug: str, email: str) -> dict:
    response = client.post(f"/api/portal/{slug}/login", json={"email": email, "password": "secure-portal"})
    assert response.status_code == 200, response.text
    return response.json()


def test_portal_admins_manage_and_agents_only_read(authenticated_client: TestClient):
    client = authenticated_client
    client_id = _client_of(_setup_agent(client))
    chair = _product(client, client_id)
    slug = _portal(client, client_id)
    base = f"/api/portal/{slug}/products"

    session = _sign_in(client, slug, "owner@shop.do")
    assert "products.manage" in session["permissions"]
    created = client.post(base, json={"name": "Sofá", "price": "30000"})
    assert created.status_code == 201, created.text
    assert client.patch(f"{base}/{chair['id']}", json={"price": "3999"}).json()["price"] == "3999.00"
    assert _image(client, base, chair["id"]).status_code == 201
    assert client.put(f"{base}/settings", json={"default_currency": "USD"}).status_code == 200

    session = _sign_in(client, slug, "helper@shop.do")
    assert "products.manage" not in session["permissions"]
    assert [p["name"] for p in client.get(base).json()] == ["Silla Nórdica", "Sofá"]
    assert client.get(f"{base}/settings").json() == {"default_currency": "USD"}
    image_id = client.get(base).json()[0]["images"][0]["id"]
    assert client.get(f"{base}/{chair['id']}/images/{image_id}/content").status_code == 200
    assert client.post(base, json={"name": "Nope"}).status_code == 403
    assert client.patch(f"{base}/{chair['id']}", json={"price": "1"}).status_code == 403
    assert client.delete(f"{base}/{chair['id']}").status_code == 403
    assert _image(client, base, chair["id"]).status_code == 403
    assert client.put(f"{base}/settings", json={"default_currency": "EUR"}).status_code == 403

    # Both doors edit the same rows.
    assert client.get(f"/api/clients/{client_id}/products").json()[0]["price"] == "3999.00"


def test_a_portal_session_cannot_reach_another_clients_products(authenticated_client: TestClient):
    client = authenticated_client
    first_id = _client_of(_setup_agent(client))
    other = client.post("/api/clients", json={"name": "Otra Tienda", "is_active": True}).json()
    foreign = _product(client, other["id"], name="Ajeno")
    slug = _portal(client, first_id)
    _sign_in(client, slug, "owner@shop.do")
    base = f"/api/portal/{slug}/products"
    assert client.get(base).json() == []
    assert client.patch(f"{base}/{foreign['id']}", json={"price": "1"}).status_code == 404
    assert client.delete(f"{base}/{foreign['id']}").status_code == 404
    assert client.get(f"/api/portal/{other['portal_slug']}/products").status_code == 401


# --- Search -------------------------------------------------------------------


def test_search_ignores_case_and_accents_and_hides_inactive(authenticated_client: TestClient):
    client = authenticated_client
    client_id = _client_of(_setup_agent(client))
    _product(client, client_id, name="Cámara Reflex", sku="CAM-1", description="Lente 18-55")
    _product(client, client_id, name="Silla roja", description="Silla de comedor")
    _product(client, client_id, name="Mesa de centro", description="Combina con la silla roja")
    hidden = _product(client, client_id, name="Silla azul")
    client.patch(f"/api/clients/{client_id}/products/{hidden['id']}", json={"active": False})

    with TestingSession() as db:
        names = lambda q: [p.name for p in catalog.search(db, client_id, q)]
        assert names("camara") == ["Cámara Reflex"]
        assert names("cam-1") == ["Cámara Reflex"]
        assert names("SILLAS") == ["Silla roja", "Mesa de centro"]
        assert names("silla azul") == ["Silla roja", "Mesa de centro"]
        assert names("bicicleta") == []
        assert names("") == ["Cámara Reflex", "Silla roja", "Mesa de centro"]
        assert catalog.stock_status(None) == "not_tracked"
        assert catalog.stock_status(0) == "out_of_stock"
        assert catalog.stock_status(3) == "low"
        assert catalog.stock_status(50) == "in_stock"


# --- Agent tools ----------------------------------------------------------------


def test_tools_only_when_the_client_has_active_products_and_the_agent_allows_it(authenticated_client: TestClient):
    client = authenticated_client
    agent_id = _setup_agent(client)
    client_id = _client_of(agent_id)
    second = client.post("/api/agents", json={
        "client_id": client_id, "provider": "openrouter", "model": "gpt-5", "name": "Otro",
        "instructions": "", "personality": "", "is_active": True,
    }).json()

    with TestingSession() as db:
        assert build_product_specs(db, db.get(Agent, agent_id)) == []
    chair = _product(client, client_id)
    client.patch(f"/api/clients/{client_id}/products/{chair['id']}", json={"active": False})
    with TestingSession() as db:
        assert build_product_specs(db, db.get(Agent, agent_id)) == []
    client.patch(f"/api/clients/{client_id}/products/{chair['id']}", json={"active": True})

    assert client.get(f"/api/agents/{agent_id}/products/settings").json() == {"products_enabled": True}
    assert client.put(f"/api/agents/{agent_id}/products/settings", json={"products_enabled": False}).status_code == 200
    with TestingSession() as db:
        assert build_product_specs(db, db.get(Agent, agent_id)) == []
        assert [s.name for s in build_product_specs(db, db.get(Agent, second["id"]))] == [SEARCH_TOOL, PHOTO_TOOL]


def test_search_tool_reports_live_price_and_stock(authenticated_client: TestClient):
    client = authenticated_client
    agent_id = _setup_agent(client)
    client_id = _client_of(agent_id)
    _product(client, client_id, name="Silla roja", price="4500", quantity=3, sku="SR-1")
    _product(client, client_id, name="Silla verde", price="25", currency="USD", quantity=0)
    _product(client, client_id, name="Silla gris", quantity=None)

    with TestingSession() as db:
        search = build_product_specs(db, db.get(Agent, agent_id))[0]
        result, is_error = search.handler({"query": "silla"})
    rows = {row["name"]: row for row in json.loads(result)["results"]}
    assert not is_error
    assert rows["Silla roja"]["price"] == "4,500.00" and rows["Silla roja"]["currency"] == "DOP"
    assert rows["Silla roja"]["availability"] == "available"
    assert rows["Silla roja"]["units_in_stock"] == 3 and rows["Silla roja"]["few_left"] is True
    assert rows["Silla verde"]["currency"] == "USD" and rows["Silla verde"]["availability"] == "sold_out"
    # Untracked stock reads as plain availability: no number and nothing to explain.
    assert rows["Silla gris"]["availability"] == "available"
    assert "units_in_stock" not in rows["Silla gris"] and "few_left" not in rows["Silla gris"]
    assert "not_tracked" not in result and "not tracked" not in result
    with TestingSession() as db:
        search = build_product_specs(db, db.get(Agent, agent_id))[0]
        assert json.loads(search.handler({"query": "bicicleta"})[0])["results"] == []


def test_playground_answers_from_the_catalog_and_sends_photos(authenticated_client: TestClient, monkeypatch):
    client = authenticated_client
    agent_id = _setup_agent(client)
    client_id = _client_of(agent_id)
    chair = _product(client, client_id, name="Silla roja", sku="SR-1")
    _image(client, f"/api/clients/{client_id}/products", chair["id"])

    llm_calls: list[dict] = []
    _patch_httpx(monkeypatch, ai_module, _ScriptedLLM([
        _tool_call_reply("call_1", SEARCH_TOOL, '{"query": "silla roja"}'),
        _tool_call_reply("call_2", PHOTO_TOOL, '{"product": "SR-1"}'),
        _text_reply("La silla roja cuesta 4,500.00 DOP. Te envío la foto."),
    ], llm_calls))
    conversation = client.post("/api/conversations", json={"agent_id": agent_id}).json()
    detail = client.post(f"/api/conversations/{conversation['id']}/messages", json={"content": "¿Cuánto cuesta la silla roja?"})
    assert detail.status_code == 200, detail.text

    offered = [tool["function"]["name"] for tool in llm_calls[0]["payload"]["tools"]]
    assert offered == [SEARCH_TOOL, PHOTO_TOOL]
    tool_messages = [m for m in llm_calls[-1]["payload"]["messages"] if m["role"] == "tool"]
    assert "4,500.00" in tool_messages[0]["content"]
    assert "being delivered" in tool_messages[1]["content"]
    assistant = [m for m in detail.json()["messages"] if m["role"] == "assistant"]
    assert assistant[0]["content"].startswith("La silla roja")
    assert any(a["kind"] == "image" for m in assistant for a in m.get("attachments") or [])
