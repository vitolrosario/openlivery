# Catálogo de productos (fork)

> Read in English: [products.md](../en/products.md)

Este fork agrega un catálogo de productos a cada cliente. Los agentes del cliente responden con él en vivo, así que un cambio de precio o de inventario hecho en el panel o en el portal del cliente llega al siguiente mensaje de un cliente final. Nadie tiene que editar un PDF y volver a subirlo.

El catálogo convive con la base de conocimiento y no cambia nada de ella. Los PDF, las preguntas y respuestas y los **Archivos para enviar** funcionan como antes.

## Qué guarda un producto

| Campo | Notas |
| --- | --- |
| Nombre | Obligatorio, hasta 120 caracteres. |
| SKU | Opcional, único dentro del catálogo del cliente (sin distinguir mayúsculas). |
| Descripción | Hasta 2.000 caracteres. El agente la lee para describir el producto. |
| Precio | Cero o más, con dos decimales. |
| Moneda | Código ISO de 3 letras. Un producto nuevo empieza en la moneda por defecto del cliente (DOP salvo que se cambie), y cada producto puede usar otra, como USD. El agente siempre da el precio en la moneda del producto y nunca convierte. |
| Cantidad | Solo informativa. Vacía significa que no se lleva inventario; `0` significa agotado. Nada la descuenta. |
| Visible para los agentes | Los productos ocultos se conservan, pero los agentes nunca los ven. |
| Fotos | Hasta 8, en orden; la primera es la portada. Las imágenes se redimensionan y recodifican igual que en la biblioteca de archivos (lado mayor de 1600 px, JPEG o PNG). |

Un cliente puede tener hasta 1.000 productos.

## Quién lo edita

- **La agencia**, desde la página del cliente, en la pestaña **Productos**.
- **El cliente**, desde su portal, en **Configuración → Productos**. Solo los roles del portal con el permiso `products.manage` pueden cambiar algo. Los administradores lo tienen y los agentes no (`apps/api/app/portal_permissions.py`). Cualquier usuario con sesión en el portal puede leer el catálogo por la API.

Las dos puertas editan las mismas filas.

## Cómo lo usa el agente

Cuando el cliente de un agente tiene al menos un producto visible, el agente recibe dos herramientas integradas en todos los canales (WhatsApp, el widget web, los canales sociales y el playground):

- `search_products(query)` devuelve hasta cinco productos con nombre, SKU, precio, moneda, disponibilidad y una descripción breve. La disponibilidad es `available` o `sold_out`. Una cantidad controlada llega también como `units_in_stock`, y `few_left` marca 5 o menos. Una cantidad sin control llega como `available`, sin cifra. El agente solo habla de inventario cuando quedan pocas unidades o el cliente pregunta. Si le preguntan cuántas hay de un producto sin control de inventario, dice que está disponible y pregunta cuántas necesita, sin mencionar que no se lleva inventario. La búsqueda ignora mayúsculas y acentos, así que "camara" encuentra "Cámara", y una búsqueda vacía lista los primeros productos.
- `send_product_photo(product)` envía hasta tres fotos del producto indicado por SKU o nombre, como adjuntos por el canal de la conversación. Los agentes de voz no reciben esta herramienta.

Las reglas de uso van en las descripciones de las herramientas, en el idioma del prompt del agente. Le indican buscar antes de dar un precio o la disponibilidad, usar la moneda del producto, avisar cuando algo está agotado y no inventar productos nunca.

### Desactivarlo para un agente

La pestaña **Conocimiento** del editor del agente tiene el interruptor **Usar el catálogo de productos**. Está activado por defecto. Si se desactiva, ese agente no recibe las herramientas de productos y los demás agentes del cliente las conservan.

## API

Puerta de la agencia, con sesión de la agencia:

- `GET`/`PUT /api/clients/{client_id}/products/settings`, con cuerpo `{"default_currency": "DOP"}`
- `GET`/`POST /api/clients/{client_id}/products`
- `PATCH`/`DELETE /api/clients/{client_id}/products/{product_id}`
- `POST /api/clients/{client_id}/products/{product_id}/images` (multipart `file`)
- `PUT /api/clients/{client_id}/products/{product_id}/images/order`, con cuerpo `{"image_ids": [...]}`
- `DELETE /api/clients/{client_id}/products/{product_id}/images/{image_id}`
- `GET /api/clients/{client_id}/products/{product_id}/images/{image_id}/content`
- `GET`/`PUT /api/agents/{agent_id}/products/settings`, con cuerpo `{"products_enabled": true}`

Puerta del portal: las mismas rutas del catálogo bajo `/api/portal/{slug}/products`. Las escrituras requieren `products.manage`.

## Base de datos

Las tablas son `products`, `product_images`, `client_product_settings` y `agent_product_settings`. Tienen su propio entorno de Alembic en `apps/api/migrations/products/`, que registra su revisión en la tabla `alembic_version_products`. El contenedor lo aplica justo después de las migraciones principales:

```bash
alembic upgrade head
alembic -c migrations/products/alembic.ini upgrade head
```

En una instalación local, ejecuta ambos comandos desde `apps/api`. `make migrate` ejecuta los dos.
