# Product catalog (fork)

> Leer en español: [products.md](../es/products.md)

This fork adds a product catalog to each client. The client's agents answer from it live, so a price or stock change made in the dashboard or the client portal reaches the next customer message. Nobody has to edit a PDF and upload it again.

The catalog sits next to the knowledge base and changes nothing in it. PDFs, Q&A pairs and **Files to send** work as before.

## What a product holds

| Field | Notes |
| --- | --- |
| Name | Required, up to 120 characters. |
| SKU | Optional, unique within the client's catalog (ignoring case). |
| Description | Up to 2,000 characters. The agent reads it to describe the product. |
| Price | Zero or more, two decimals. |
| Currency | A 3-letter ISO code. A new product starts in the client's default currency (DOP unless changed), and each product can use another one, such as USD. The agent always quotes the product's own currency and never converts. |
| Quantity | Information only. Empty means stock is not tracked; `0` means out of stock. Nothing decrements it. |
| Visible to the agents | Hidden products are kept, but the agents never see them. |
| Photos | Up to 8, in order; the first is the cover. Images are resized and re-encoded like the media library's (longest side 1600 px, JPEG or PNG). |

A client can have up to 1,000 products.

## Who edits it

- **The agency**, from the client page, on the **Products** tab.
- **The client**, from their portal, under **Settings → Products**. Only portal roles holding the `products.manage` permission can change anything. Admins hold it and agents do not (`apps/api/app/portal_permissions.py`). Any signed-in portal user can read the catalog through the API.

Both doors edit the same rows.

## How the agent uses it

When an agent's client has at least one visible product, the agent gets two built-in tools on every channel (WhatsApp, the web widget, social channels and the playground):

- `search_products(query)` returns up to five products with name, SKU, price, currency, availability and a short description. Availability is `available` or `sold_out`. A tracked quantity also comes as `units_in_stock`, and `few_left` marks 5 or fewer. An untracked quantity reads as plain `available` with no number. The agent brings up stock only when few are left or the customer asks. Asked how many of an untracked product there are, it says the product is available and asks how many the customer needs, without mentioning that stock is not tracked. The search ignores case and accents, so "camara" finds "Cámara", and an empty query lists the first products.
- `send_product_photo(product)` sends up to three photos of the product named by SKU or name, as attachments through the conversation's channel. Voice agents do not get this tool.

The rules for using the tools are in their descriptions, in the agent's prompt language. They tell the agent to search before quoting a price or stock, to quote the product's currency, to say when something is out of stock, and never to invent products.

### Turning it off for one agent

The agent editor's **Knowledge** tab has a **Use the product catalog** switch. It is on by default. When it is off, that agent gets no product tools, while the client's other agents keep them.

## API

Agency door, authenticated as agency staff:

- `GET`/`PUT /api/clients/{client_id}/products/settings`, with body `{"default_currency": "DOP"}`
- `GET`/`POST /api/clients/{client_id}/products`
- `PATCH`/`DELETE /api/clients/{client_id}/products/{product_id}`
- `POST /api/clients/{client_id}/products/{product_id}/images` (multipart `file`)
- `PUT /api/clients/{client_id}/products/{product_id}/images/order`, with body `{"image_ids": [...]}`
- `DELETE /api/clients/{client_id}/products/{product_id}/images/{image_id}`
- `GET /api/clients/{client_id}/products/{product_id}/images/{image_id}/content`
- `GET`/`PUT /api/agents/{agent_id}/products/settings`, with body `{"products_enabled": true}`

Portal door: the same catalog routes under `/api/portal/{slug}/products`. Writes require `products.manage`.

## Database

The tables are `products`, `product_images`, `client_product_settings` and `agent_product_settings`. They have their own Alembic environment in `apps/api/migrations/products/`, which records its revision in the `alembic_version_products` table. The container applies it right after the core migrations:

```bash
alembic upgrade head
alembic -c migrations/products/alembic.ini upgrade head
```

On a local setup, run both commands from `apps/api`. `make migrate` runs both.
