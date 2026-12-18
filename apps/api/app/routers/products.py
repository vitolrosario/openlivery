"""Fork: the client's product catalog over HTTP.

The same routes are served twice, through two doors that edit the same rows:

* ``/clients/{client_id}/products`` for the agency, checked against the
  signed-in user's agency;
* ``/portal/{slug}/products`` for the client's portal, where anyone signed in
  can read and only a role holding ``products.manage`` can change anything.

Both are built by ``_catalog_routes`` from a dependency that resolves the client
the caller may act for, so the two doors cannot drift apart.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Callable

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import Agent, Client, User
from ..portal_permissions import PRODUCTS_MANAGE
from ..services import products as catalog
from ..services.attachments import content_disposition
from ..services.media_library import MAX_IMAGE_UPLOAD_BYTES
from .portal import _portal_client, require_permission


# --- Schemas ----------------------------------------------------------------


class ProductImageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    mime: str
    filename: str
    size_bytes: int
    position: int


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    description: str
    sku: str | None
    price: Decimal
    currency: str
    quantity: int | None
    active: bool
    position: int
    images: list[ProductImageOut]
    created_at: datetime
    updated_at: datetime


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=catalog.MAX_NAME_CHARS)
    description: str = Field(default="", max_length=catalog.MAX_DESCRIPTION_CHARS)
    sku: str | None = Field(default=None, max_length=catalog.MAX_SKU_CHARS)
    price: Decimal = Field(default=Decimal("0"), ge=0)
    # Empty takes the client's default currency.
    currency: str | None = Field(default=None, max_length=3)
    # Empty means stock is not tracked.
    quantity: int | None = Field(default=None, ge=0)
    active: bool = True


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=catalog.MAX_NAME_CHARS)
    description: str | None = Field(default=None, max_length=catalog.MAX_DESCRIPTION_CHARS)
    sku: str | None = Field(default=None, max_length=catalog.MAX_SKU_CHARS)
    price: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=3)
    quantity: int | None = Field(default=None, ge=0)
    active: bool | None = None


class ImageOrder(BaseModel):
    image_ids: list[uuid.UUID]


class CatalogSettings(BaseModel):
    default_currency: str = Field(min_length=3, max_length=3)


class AgentCatalogSettings(BaseModel):
    products_enabled: bool


def _raise(exc: catalog.ProductError):
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


# --- Shared routes ------------------------------------------------------------


def _catalog_routes(router: APIRouter, prefix: str, resolve: Callable, write: list) -> None:
    """Register the catalog routes under ``prefix`` on ``router``. ``resolve``
    is a dependency returning the ``Client`` the caller may act for; ``write``
    are the extra dependencies a change requires."""

    @router.get(f"{prefix}/settings", response_model=CatalogSettings)
    def get_settings(client: Client = Depends(resolve), db: Session = Depends(get_db)):
        return CatalogSettings(default_currency=catalog.default_currency(db, client.id))

    @router.put(f"{prefix}/settings", response_model=CatalogSettings, dependencies=write)
    def put_settings(payload: CatalogSettings, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            return CatalogSettings(default_currency=catalog.set_default_currency(db, client.id, payload.default_currency))
        except catalog.ProductError as exc:
            _raise(exc)

    @router.get(prefix, response_model=list[ProductOut])
    def list_products(client: Client = Depends(resolve), db: Session = Depends(get_db)):
        return catalog.list_products(db, client.id)

    @router.post(prefix, response_model=ProductOut, status_code=status.HTTP_201_CREATED, dependencies=write)
    def create_product(payload: ProductCreate, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            return catalog.create_product(db, client.id, payload.model_dump())
        except catalog.ProductError as exc:
            _raise(exc)

    @router.patch(f"{prefix}/{{product_id}}", response_model=ProductOut, dependencies=write)
    def update_product(product_id: uuid.UUID, payload: ProductUpdate, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            return catalog.update_product(db, client.id, product_id, payload.model_dump(exclude_unset=True))
        except catalog.ProductError as exc:
            _raise(exc)

    @router.delete(f"{prefix}/{{product_id}}", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def delete_product(product_id: uuid.UUID, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            catalog.delete_product(db, client.id, product_id)
        except catalog.ProductError as exc:
            _raise(exc)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post(f"{prefix}/{{product_id}}/images", response_model=ProductImageOut, status_code=status.HTTP_201_CREATED, dependencies=write)
    async def upload_image(product_id: uuid.UUID, file: UploadFile = File(...), client: Client = Depends(resolve), db: Session = Depends(get_db)):
        data = await file.read(MAX_IMAGE_UPLOAD_BYTES + 1)
        try:
            return catalog.add_image(db, client.id, product_id, data, file.content_type, file.filename)
        except catalog.ProductError as exc:
            _raise(exc)

    @router.put(f"{prefix}/{{product_id}}/images/order", response_model=ProductOut, dependencies=write)
    def reorder_images(product_id: uuid.UUID, payload: ImageOrder, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            return catalog.reorder_images(db, client.id, product_id, payload.image_ids)
        except catalog.ProductError as exc:
            _raise(exc)

    @router.delete(f"{prefix}/{{product_id}}/images/{{image_id}}", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def delete_image(product_id: uuid.UUID, image_id: uuid.UUID, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            catalog.delete_image(db, client.id, product_id, image_id)
        except catalog.ProductError as exc:
            _raise(exc)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get(f"{prefix}/{{product_id}}/images/{{image_id}}/content")
    def image_content(product_id: uuid.UUID, image_id: uuid.UUID, client: Client = Depends(resolve), db: Session = Depends(get_db)):
        try:
            image = catalog.get_image(db, client.id, product_id, image_id)
        except catalog.ProductError as exc:
            _raise(exc)
        return Response(
            content=catalog.image_bytes(db, image),
            media_type=image.mime,
            headers={
                "Cache-Control": "private, max-age=3600",
                "Vary": "Origin",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": content_disposition(image.filename, inline=True),
            },
        )


# --- Agency door --------------------------------------------------------------


router = APIRouter(tags=["Products"])


def _agency_client(client_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Client:
    client = db.scalar(select(Client).where(Client.id == client_id, Client.agency_id == user.agency_id))
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


_catalog_routes(router, "/clients/{client_id}/products", _agency_client, [])


def _agency_agent(agent_id: uuid.UUID, db: Session, user: User) -> Agent:
    agent = db.scalar(select(Agent).where(Agent.id == agent_id, Agent.agency_id == user.agency_id, Agent.deleted_at.is_(None)))
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


@router.get("/agents/{agent_id}/products/settings", response_model=AgentCatalogSettings)
def get_agent_settings(agent_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agent = _agency_agent(agent_id, db, user)
    return AgentCatalogSettings(products_enabled=catalog.agent_products_enabled(db, agent.id))


@router.put("/agents/{agent_id}/products/settings", response_model=AgentCatalogSettings)
def put_agent_settings(agent_id: uuid.UUID, payload: AgentCatalogSettings, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    agent = _agency_agent(agent_id, db, user)
    return AgentCatalogSettings(products_enabled=catalog.set_agent_products_enabled(db, agent.id, payload.products_enabled))


# --- Portal door --------------------------------------------------------------


portal_router = APIRouter(tags=["Products"])
_catalog_routes(portal_router, "/portal/{slug}/products", _portal_client, [Depends(require_permission(PRODUCTS_MANAGE))])
