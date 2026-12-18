"""Fork: the client's product catalog, independent of HTTP.

Every function takes the ``client_id`` it acts for and filters by it, so the
routers only have to establish which client the caller may act for (the agency
through ownership, the portal through its session).
"""

import re
import unicodedata
import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..models_products import AgentProductSettings, ClientProductSettings, Product, ProductImage
from ..models import now_utc
from .media_library import IMAGE_MIMES, MAX_IMAGE_UPLOAD_BYTES, MediaValidationError, guess_mime, normalize_upload

DEFAULT_CURRENCY = "DOP"
MAX_PRODUCTS_PER_CLIENT = 1000
MAX_IMAGES_PER_PRODUCT = 8
MAX_NAME_CHARS = 120
MAX_SKU_CHARS = 64
MAX_DESCRIPTION_CHARS = 2000
MAX_PRICE = Decimal("9999999999.99")
# Under this many units the agent says how many are left.
LOW_STOCK_THRESHOLD = 5

_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


@dataclass
class ProductError(Exception):
    """Why a change was refused; the router turns it into an HTTP status."""

    status_code: int
    detail: str


# --- Settings ---------------------------------------------------------------


def normalize_currency(value: str | None) -> str:
    code = (value or "").strip().upper()
    if not _CURRENCY_RE.match(code):
        raise ProductError(422, "The currency must be a 3-letter ISO code, such as DOP or USD")
    return code


def default_currency(db: Session, client_id: uuid.UUID) -> str:
    row = db.get(ClientProductSettings, client_id)
    return row.default_currency if row else DEFAULT_CURRENCY


def set_default_currency(db: Session, client_id: uuid.UUID, currency: str) -> str:
    code = normalize_currency(currency)
    row = db.get(ClientProductSettings, client_id)
    if row is None:
        db.add(ClientProductSettings(client_id=client_id, default_currency=code))
    else:
        row.default_currency = code
        row.updated_at = now_utc()
    db.commit()
    return code


def agent_products_enabled(db: Session, agent_id: uuid.UUID) -> bool:
    row = db.get(AgentProductSettings, agent_id)
    return row.products_enabled if row else True


def set_agent_products_enabled(db: Session, agent_id: uuid.UUID, enabled: bool) -> bool:
    row = db.get(AgentProductSettings, agent_id)
    if row is None:
        db.add(AgentProductSettings(agent_id=agent_id, products_enabled=enabled))
    else:
        row.products_enabled = enabled
        row.updated_at = now_utc()
    db.commit()
    return enabled


# --- Products ---------------------------------------------------------------


def _clean_name(value: str | None) -> str:
    name = " ".join((value or "").split())
    if not name:
        raise ProductError(422, "The product needs a name")
    if len(name) > MAX_NAME_CHARS:
        raise ProductError(422, f"The name can have at most {MAX_NAME_CHARS} characters")
    return name


def _clean_description(value: str | None) -> str:
    description = (value or "").strip()
    if len(description) > MAX_DESCRIPTION_CHARS:
        raise ProductError(422, f"The description can have at most {MAX_DESCRIPTION_CHARS} characters")
    return description


def _clean_sku(db: Session, client_id: uuid.UUID, value: str | None, *, except_id: uuid.UUID | None = None) -> str | None:
    sku = (value or "").strip()
    if not sku:
        return None
    if len(sku) > MAX_SKU_CHARS:
        raise ProductError(422, f"The SKU can have at most {MAX_SKU_CHARS} characters")
    query = select(Product.id).where(Product.client_id == client_id, func.lower(Product.sku) == sku.lower())
    if except_id:
        query = query.where(Product.id != except_id)
    if db.scalar(query):
        raise ProductError(409, f"Another product already uses the SKU '{sku}'")
    return sku


def _clean_price(value) -> Decimal:
    try:
        price = Decimal(str(value if value is not None else "0")).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise ProductError(422, "The price must be a number") from exc
    if price < 0 or price > MAX_PRICE:
        raise ProductError(422, "The price must be zero or more")
    return price


def _clean_quantity(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ProductError(422, "The quantity must be a whole number, zero or more, or empty when stock is not tracked")
    return value


def list_products(db: Session, client_id: uuid.UUID) -> list[Product]:
    return list(
        db.scalars(
            select(Product)
            .options(selectinload(Product.images))
            .where(Product.client_id == client_id)
            .order_by(Product.position, Product.created_at)
        ).all()
    )


def get_product(db: Session, client_id: uuid.UUID, product_id: uuid.UUID) -> Product:
    product = db.scalar(
        select(Product).options(selectinload(Product.images)).where(Product.id == product_id, Product.client_id == client_id)
    )
    if not product:
        raise ProductError(404, "Product not found")
    return product


def create_product(db: Session, client_id: uuid.UUID, fields: dict) -> Product:
    count = db.scalar(select(func.count()).select_from(Product).where(Product.client_id == client_id)) or 0
    if count >= MAX_PRODUCTS_PER_CLIENT:
        raise ProductError(409, f"This catalog already has {MAX_PRODUCTS_PER_CLIENT} products, the maximum")
    currency = fields.get("currency")
    product = Product(
        client_id=client_id,
        name=_clean_name(fields.get("name")),
        description=_clean_description(fields.get("description")),
        sku=_clean_sku(db, client_id, fields.get("sku")),
        price=_clean_price(fields.get("price")),
        currency=normalize_currency(currency) if currency else default_currency(db, client_id),
        quantity=_clean_quantity(fields.get("quantity")),
        active=bool(fields.get("active", True)),
        position=count,
    )
    db.add(product)
    db.commit()
    return get_product(db, client_id, product.id)


def update_product(db: Session, client_id: uuid.UUID, product_id: uuid.UUID, fields: dict) -> Product:
    """Apply the fields present in ``fields``. ``quantity`` and ``sku`` may be
    set to None on purpose, so presence, not truthiness, decides."""
    product = get_product(db, client_id, product_id)
    if "name" in fields:
        product.name = _clean_name(fields["name"])
    if "description" in fields:
        product.description = _clean_description(fields["description"])
    if "sku" in fields:
        product.sku = _clean_sku(db, client_id, fields["sku"], except_id=product.id)
    if "price" in fields:
        product.price = _clean_price(fields["price"])
    if "currency" in fields:
        product.currency = normalize_currency(fields["currency"])
    if "quantity" in fields:
        product.quantity = _clean_quantity(fields["quantity"])
    if "active" in fields and fields["active"] is not None:
        product.active = bool(fields["active"])
    product.updated_at = now_utc()
    db.commit()
    return get_product(db, client_id, product.id)


def delete_product(db: Session, client_id: uuid.UUID, product_id: uuid.UUID) -> None:
    db.delete(get_product(db, client_id, product_id))
    db.commit()


# --- Images -----------------------------------------------------------------


def add_image(db: Session, client_id: uuid.UUID, product_id: uuid.UUID, data: bytes, content_type: str | None, filename: str | None) -> ProductImage:
    product = get_product(db, client_id, product_id)
    if len(product.images) >= MAX_IMAGES_PER_PRODUCT:
        raise ProductError(409, f"A product can have at most {MAX_IMAGES_PER_PRODUCT} images. Remove one first.")
    if not data:
        raise ProductError(400, "The file is empty")
    if len(data) > MAX_IMAGE_UPLOAD_BYTES:
        raise ProductError(413, f"The image exceeds the {MAX_IMAGE_UPLOAD_BYTES // (1024 * 1024)} MB limit")
    mime = guess_mime(content_type, filename, data)
    if mime not in IMAGE_MIMES:
        raise ProductError(400, "Only images (JPEG, PNG, WebP, GIF) can be added to a product")
    try:
        normalized = normalize_upload(data, mime, filename)
    except MediaValidationError as exc:
        raise ProductError(exc.status_code, exc.detail) from exc
    position = max((image.position for image in product.images), default=-1) + 1
    image = ProductImage(
        product_id=product.id, client_id=client_id, mime=normalized.mime, filename=normalized.filename,
        size_bytes=len(normalized.data), data=normalized.data, position=position,
    )
    db.add(image)
    product.updated_at = now_utc()
    db.commit()
    db.refresh(image)
    return image


def get_image(db: Session, client_id: uuid.UUID, product_id: uuid.UUID, image_id: uuid.UUID) -> ProductImage:
    image = db.scalar(
        select(ProductImage).where(
            ProductImage.id == image_id, ProductImage.product_id == product_id, ProductImage.client_id == client_id
        )
    )
    if not image:
        raise ProductError(404, "Image not found")
    return image


def image_bytes(db: Session, image: ProductImage) -> bytes:
    return db.scalar(select(ProductImage.data).where(ProductImage.id == image.id)) or b""


def delete_image(db: Session, client_id: uuid.UUID, product_id: uuid.UUID, image_id: uuid.UUID) -> None:
    db.delete(get_image(db, client_id, product_id, image_id))
    db.commit()


def reorder_images(db: Session, client_id: uuid.UUID, product_id: uuid.UUID, image_ids: list[uuid.UUID]) -> Product:
    product = get_product(db, client_id, product_id)
    by_id = {image.id: image for image in product.images}
    if set(image_ids) != set(by_id) or len(image_ids) != len(by_id):
        raise ProductError(422, "Send every image of the product exactly once, in the new order")
    for position, image_id in enumerate(image_ids):
        by_id[image_id].position = position
    db.commit()
    db.expire(product)
    return get_product(db, client_id, product_id)


# --- Search -----------------------------------------------------------------


def _fold(text: str) -> str:
    """Lowercase without accents, so "camara" finds "Cámara"."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _words(text: str) -> list[str]:
    return [word for word in re.split(r"[^\w]+", _fold(text)) if word]


def _close(term: str, word: str) -> bool:
    """A prefix ("cam" for "camara") or a plural ("sillas" for "silla").
    Short terms never match by prefix, so "a" or "de" find nothing by accident."""
    if len(term) >= 3 and word.startswith(term):
        return True
    return len(word) >= 4 and term.startswith(word) and len(term) - len(word) <= 2


def has_active_products(db: Session, client_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(Product.id).where(Product.client_id == client_id, Product.active.is_(True)).limit(1)))


def search(db: Session, client_id: uuid.UUID, query: str, limit: int = 5) -> list[Product]:
    """Active products that match ``query``, best first.

    Ranked in Python, ignoring case and accents: an exact SKU wins, then
    matches in the name, then in the description. A query that matches
    nothing returns nothing. An empty query lists the catalog in its order, so
    the agent can answer "what do you sell?"."""
    products = list(
        db.scalars(
            select(Product)
            .options(selectinload(Product.images))
            .where(Product.client_id == client_id, Product.active.is_(True))
            .order_by(Product.position, Product.created_at)
        ).all()
    )
    terms = _words(query)
    if not terms:
        return products[:limit]
    folded_query = _fold(query).strip()
    scored: list[tuple[float, int, Product]] = []
    for index, product in enumerate(products):
        sku = _fold(product.sku or "")
        name = _fold(product.name)
        name_words = set(_words(product.name))
        description_words = set(_words(product.description))
        score = 0.0
        if sku and sku == folded_query:
            score += 100
        if folded_query and folded_query in name:
            score += 20
        for term in terms:
            if term in name_words or (sku and term == sku):
                score += 5
            elif any(_close(term, word) for word in name_words):
                score += 3
            elif len(term) >= 3 and any(word == term or _close(term, word) for word in description_words):
                score += 1
        if score:
            scored.append((score, index, product))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [product for _, _, product in scored[:limit]]


def stock_status(quantity: int | None) -> str:
    if quantity is None:
        return "not_tracked"
    if quantity <= 0:
        return "out_of_stock"
    if quantity <= LOW_STOCK_THRESHOLD:
        return "low"
    return "in_stock"


def find_by_reference(db: Session, client_id: uuid.UUID, reference: str) -> Product | None:
    """The active product a tool call names, by SKU or by name."""
    folded = _fold(reference).strip()
    if not folded:
        return None
    products = db.scalars(
        select(Product).options(selectinload(Product.images)).where(Product.client_id == client_id, Product.active.is_(True))
    ).all()
    for product in products:
        if product.sku and _fold(product.sku) == folded:
            return product
    for product in products:
        if _fold(product.name) == folded:
            return product
    best = search(db, client_id, reference, limit=1)
    return best[0] if best else None
