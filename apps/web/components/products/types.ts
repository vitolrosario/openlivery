// Fork: products. Shapes of the catalog API (apps/api/app/routers/products.py).

export type ProductImage = { id: string; mime: string; filename: string; size_bytes: number; position: number };

export type Product = {
  id: string;
  name: string;
  description: string;
  sku: string | null;
  /** A decimal string, e.g. "4500.00". */
  price: string;
  currency: string;
  /** null when stock is not tracked. */
  quantity: number | null;
  active: boolean;
  position: number;
  images: ProductImage[];
  created_at: string;
  updated_at: string;
};

export type CatalogSettings = { default_currency: string };

export const MAX_IMAGES = 8;

/** Offered in the pickers; any other ISO code a product already carries is kept. */
export const CURRENCIES = ["DOP", "USD", "EUR", "MXN", "COP", "PEN", "CLP", "ARS", "GTQ", "CRC", "HNL", "NIO", "PAB", "BRL", "CAD", "GBP"];
