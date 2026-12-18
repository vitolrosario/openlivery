// Fork: products. The catalog's UI copy, kept out of lib/i18n/dicts so the
// fork merges upstream without touching its dictionaries. Same rules as the
// core system: English is the source of truth, Spanish mirrors its shape, and
// a key that does not exist is a type error.
import { useCallback } from "react";
import { useLanguage } from "@/lib/i18n";

const en = {
  tab: "Products",
  title: "Product catalog",
  copy: "Products, prices and stock the agents read live. Every agent of this business answers from it unless it is turned off on the agent.",
  readOnly: "You can view the catalog. Ask an admin to change it.",
  defaultCurrency: "Default currency",
  defaultCurrencyHint: "New products start in this currency. Each product can use another one.",
  search: "Search by name or SKU",
  newProduct: "New product",
  empty: "No products yet",
  emptyHint: "Add the first product so the agents can quote its price and stock.",
  noMatch: "No product matches the search.",
  inactive: "Hidden",
  stockNotTracked: "Stock not tracked",
  stockOut: "Out of stock",
  stockUnits: "{count} in stock",
  photos: "{count} photos",
  edit: "Edit",
  delete: "Delete",
  deleteConfirm: "Delete \"{name}\" and its photos? This cannot be undone.",
  cancel: "Cancel",
  save: "Save",
  saved: "Product saved",
  deleted: "Product deleted",
  formNew: "New product",
  formEdit: "Edit product",
  name: "Name",
  sku: "SKU",
  skuHint: "Optional. Unique within this catalog.",
  description: "Description",
  descriptionHint: "What the agent can tell a customer about it: size, material, colors.",
  price: "Price",
  currency: "Currency",
  quantity: "Quantity in stock",
  quantityHint: "Leave empty when you do not track stock. 0 means out of stock.",
  active: "Visible to the agents",
  activeHint: "Hidden products are kept but the agents never mention them.",
  images: "Photos",
  imagesHint: "Up to {max} photos. The first one is the cover; the agent sends up to 3.",
  imagesAfterSave: "Save the product to add photos.",
  addImage: "Add photo",
  uploading: "Uploading…",
  moveLeft: "Move left",
  moveRight: "Move right",
  removeImage: "Remove photo",
  agentToggle: "Use the product catalog",
  agentToggleHint: "Lets this agent search the business's products for live prices and stock and send their photos.",
  agentToggleCount: "{count} active products in the catalog.",
  agentToggleManage: "Manage products",
};

type Dict = typeof en;

const es: Dict = {
  tab: "Productos",
  title: "Catálogo de productos",
  copy: "Productos, precios e inventario que los agentes leen en vivo. Todos los agentes de este negocio responden con él, salvo que se desactive en el agente.",
  readOnly: "Puedes ver el catálogo. Pide a un administrador que lo cambie.",
  defaultCurrency: "Moneda por defecto",
  defaultCurrencyHint: "Los productos nuevos empiezan en esta moneda. Cada producto puede usar otra.",
  search: "Buscar por nombre o SKU",
  newProduct: "Nuevo producto",
  empty: "Todavía no hay productos",
  emptyHint: "Agrega el primer producto para que los agentes puedan dar su precio y disponibilidad.",
  noMatch: "Ningún producto coincide con la búsqueda.",
  inactive: "Oculto",
  stockNotTracked: "Sin control de inventario",
  stockOut: "Agotado",
  stockUnits: "{count} en inventario",
  photos: "{count} fotos",
  edit: "Editar",
  delete: "Eliminar",
  deleteConfirm: "¿Eliminar \"{name}\" y sus fotos? No se puede deshacer.",
  cancel: "Cancelar",
  save: "Guardar",
  saved: "Producto guardado",
  deleted: "Producto eliminado",
  formNew: "Nuevo producto",
  formEdit: "Editar producto",
  name: "Nombre",
  sku: "SKU",
  skuHint: "Opcional. Único dentro de este catálogo.",
  description: "Descripción",
  descriptionHint: "Lo que el agente puede contarle al cliente: tamaño, material, colores.",
  price: "Precio",
  currency: "Moneda",
  quantity: "Cantidad en inventario",
  quantityHint: "Déjalo vacío si no llevas inventario. 0 significa agotado.",
  active: "Visible para los agentes",
  activeHint: "Los productos ocultos se conservan, pero los agentes nunca los mencionan.",
  images: "Fotos",
  imagesHint: "Hasta {max} fotos. La primera es la portada; el agente envía hasta 3.",
  imagesAfterSave: "Guarda el producto para agregar fotos.",
  addImage: "Agregar foto",
  uploading: "Subiendo…",
  moveLeft: "Mover a la izquierda",
  moveRight: "Mover a la derecha",
  removeImage: "Quitar foto",
  agentToggle: "Usar el catálogo de productos",
  agentToggleHint: "Permite que este agente busque los productos del negocio con precios e inventario en vivo y envíe sus fotos.",
  agentToggleCount: "{count} productos activos en el catálogo.",
  agentToggleManage: "Gestionar productos",
};

export type ProductsKey = keyof Dict;
export type ProductsT = (key: ProductsKey, vars?: Record<string, string | number>) => string;

export function useProductsT(): ProductsT {
  const { lang } = useLanguage();
  return useCallback((key, vars) => {
    let text = (lang === "es" ? es : en)[key];
    for (const [name, value] of Object.entries(vars ?? {})) text = text.replaceAll(`{${name}}`, String(value));
    return text;
  }, [lang]);
}
