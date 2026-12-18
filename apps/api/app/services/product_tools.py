"""Fork: the built-in tools that let an agent answer from its client's catalog.

``search_products`` returns live names, prices and stock; ``send_product_photo``
delivers a product's images as attachments through the conversation's channel,
the way ``send_file`` does for the media library. Both are built for every
reply in ``tools.runner.run_completion`` (one marked line upstream), so every
channel gets them without touching the prompt builders: the rules for using
them ride in the tool descriptions, in the agent's prompt language.
"""

import json

from sqlalchemy.orm import Session

from ..models import Agent
from . import products as catalog
from .tool_files import ToolFile
from .tools.specs import ToolSpec

SEARCH_TOOL = "search_products"
PHOTO_TOOL = "send_product_photo"
SEARCH_LIMIT = 5
MAX_PHOTOS_PER_PRODUCT = 3

# LLM-facing text, in the language of the agent's prompt like the rest of it.
_TEXT = {
    "es": {
        "search": (
            "Busca en el catálogo de productos del negocio, que está siempre actualizado, y devuelve nombre, "
            "precio con su moneda, disponibilidad y una descripción breve. Úsala SIEMPRE antes de mencionar un "
            "precio, la disponibilidad o si el negocio vende algo; no respondas eso de memoria ni con otros "
            "documentos, porque el catálogo manda. Di el precio en la moneda que trae cada producto, sin "
            "convertirla.\n"
            "Disponibilidad: availability = available significa que se puede comprar; sold_out significa agotado "
            "(dilo con amabilidad y ofrece alternativas del catálogo si las hay). No hables de inventario ni de "
            "cantidades por tu cuenta, salvo que few_left sea true: entonces puedes comentar que quedan pocas "
            "unidades. Si el cliente pregunta cuántas hay: con units_in_stock, da esa cifra; sin units_in_stock, "
            "di que sí está disponible y pregúntale cuántas necesita para confirmárselo, sin decir que no tienes "
            "la cifra ni que no se lleva inventario.\n"
            "Nunca muestres al cliente los nombres de los campos ni sus valores internos (available, sold_out, "
            "few_left, units_in_stock). Si no hay resultados, dilo y no inventes productos. Con una búsqueda "
            "vacía obtienes los primeros productos del catálogo."
        ),
        "query": "Lo que busca el cliente: nombre, tipo de producto o SKU. Vacío para ver los primeros del catálogo.",
        "photo": (
            "Envía al cliente, como adjunto en este chat, las fotos de un producto del catálogo. Úsala cuando pida "
            "verlo. Antes búscalo con search_products. Acompáñalo con una frase corta; no pegues enlaces."
        ),
        "product": "El SKU o el nombre exacto del producto, tal como lo devolvió search_products.",
    },
    "en": {
        "search": (
            "Search the business's product catalog, which is always up to date, and get each product's name, "
            "price with its currency, availability and a short description. ALWAYS use it before quoting a price, "
            "availability or whether the business sells something; do not answer that from memory or from other "
            "documents, because the catalog wins. Quote prices in the currency each product carries, without "
            "converting.\n"
            "Availability: availability = available means it can be bought; sold_out means it is sold out (say so "
            "kindly and offer catalog alternatives if any). Do not bring up stock or quantities on your own, "
            "unless few_left is true: then you may mention that only a few are left. If the customer asks how "
            "many there are: with units_in_stock, give that number; without units_in_stock, say it is available "
            "and ask how many they need so you can confirm it, without saying you lack the number or that stock "
            "is not tracked.\n"
            "Never show the customer the field names or their internal values (available, sold_out, few_left, "
            "units_in_stock). If nothing matches, say so and never invent products. An empty query returns the "
            "first products of the catalog."
        ),
        "query": "What the customer is looking for: a product name, a kind of product or a SKU. Empty for the first products.",
        "photo": (
            "Send the customer a catalog product's photos as attachments on this chat. Use it when they ask to see "
            "it. Find it with search_products first. Add a short sentence; do not paste links."
        ),
        "product": "The product's SKU or exact name, as search_products returned it.",
    },
}


def _text(agent: Agent) -> dict:
    return _TEXT[agent.prompt_language if agent.prompt_language in _TEXT else "es"]


def _product_row(product) -> dict:
    """What the model reads about one product. Stock is phrased as what the
    customer may be told: an untracked quantity is simply available, with no
    number, so the model has nothing to explain about it."""
    status = catalog.stock_status(product.quantity)
    row = {
        "name": product.name,
        "sku": product.sku,
        "price": f"{product.price:,.2f}",
        "currency": product.currency,
        "availability": "sold_out" if status == "out_of_stock" else "available",
        "photos": len(product.images),
    }
    if status in ("in_stock", "low"):
        row["units_in_stock"] = product.quantity
    if status == "low":
        row["few_left"] = True
    if product.description:
        description = " ".join(product.description.split())
        row["description"] = description[:300] + ("…" if len(description) > 300 else "")
    return row


def build_product_specs(db: Session, agent: Agent) -> list[ToolSpec]:
    """The catalog tools for this agent, or none when the agent has the
    catalog turned off or its client has no active product."""
    if not catalog.agent_products_enabled(db, agent.id) or not catalog.has_active_products(db, agent.client_id):
        return []
    text = _text(agent)
    client_id = agent.client_id

    def search_handler(args: dict) -> tuple[str, bool]:
        query = str(args.get("query") or "").strip()[:200]
        found = catalog.search(db, client_id, query, limit=SEARCH_LIMIT)
        if not found:
            return json.dumps({"query": query, "results": [], "note": "No product matches. Do not invent one."}, ensure_ascii=False), False
        return json.dumps({"query": query, "results": [_product_row(p) for p in found]}, ensure_ascii=False), False

    specs = [
        ToolSpec(
            name=SEARCH_TOOL,
            description=text["search"],
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string", "description": text["query"]}},
                "required": ["query"],
            },
            handler=search_handler,
        )
    ]
    # A phone call cannot carry a photo.
    if agent.kind == "voice":
        return specs

    sent: set = set()

    def photo_handler(args: dict) -> tuple[str, bool, list[ToolFile]]:
        reference = str(args.get("product") or "").strip()
        product = catalog.find_by_reference(db, client_id, reference)
        if product is None:
            return f"No product matches '{reference}'. Search the catalog with {SEARCH_TOOL} first.", True, []
        if product.id in sent:
            return f"The photos of '{product.name}' were already sent in this reply; do not send them again.", False, []
        if not product.images:
            return f"'{product.name}' has no photos. Tell the customer, without promising one.", False, []
        sent.add(product.id)
        files = [
            ToolFile(data=catalog.image_bytes(db, image), mime=image.mime, filename=image.filename)
            for image in product.images[:MAX_PHOTOS_PER_PRODUCT]
        ]
        return (
            f"{len(files)} photo(s) of '{product.name}' are being delivered to the customer as attachments on this chat. "
            "Confirm it in a short sentence; do not describe them or paste a link.",
            False,
            files,
        )

    specs.append(
        ToolSpec(
            name=PHOTO_TOOL,
            description=text["photo"],
            input_schema={
                "type": "object",
                "properties": {"product": {"type": "string", "description": text["product"]}},
                "required": ["product"],
            },
            handler=photo_handler,
        )
    )
    return specs
