"use client";
// Fork: products. The catalog editor, shared by the agency's client page and
// the client's portal: both point it at their own API base and the rows are
// the same.
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, ImagePlus, LoaderCircle, Package, Pencil, Plus, Save, Trash2, X } from "lucide-react";
import { Alert, EmptyState, Modal } from "@/components/ui";
import { useToast } from "@/components/toast";
import { api, apiUrl, messageFrom } from "@/lib/api";
import { useProductsT, type ProductsT } from "@/lib/products/i18n";
import { CURRENCIES, MAX_IMAGES, type CatalogSettings, type Product } from "./types";
import styles from "./products.module.css";

type Draft = { name: string; sku: string; description: string; price: string; currency: string; quantity: string; active: boolean };

function draftOf(product: Product | null, currency: string): Draft {
  if (!product) return { name: "", sku: "", description: "", price: "", currency, quantity: "", active: true };
  return {
    name: product.name, sku: product.sku ?? "", description: product.description, price: String(Number(product.price)),
    currency: product.currency, quantity: product.quantity === null ? "" : String(product.quantity), active: product.active,
  };
}

function formatPrice(price: string, currency: string): string {
  const value = Number(price);
  return `${value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${currency}`;
}

function stockLabel(t: ProductsT, quantity: number | null): string {
  if (quantity === null) return t("stockNotTracked");
  if (quantity <= 0) return t("stockOut");
  return t("stockUnits", { count: quantity });
}

function CurrencySelect({ value, onChange, disabled }: { value: string; onChange: (value: string) => void; disabled?: boolean }) {
  const options = CURRENCIES.includes(value) ? CURRENCIES : [value, ...CURRENCIES];
  return <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}>{options.map((code) => <option key={code} value={code}>{code}</option>)}</select>;
}

export function ProductCatalog({ base, canManage }: { base: string; canManage: boolean }) {
  const t = useProductsT();
  const toast = useToast();
  const [products, setProducts] = useState<Product[] | null>(null);
  const [settings, setSettings] = useState<CatalogSettings>({ default_currency: "DOP" });
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<Product | "new" | null>(null);
  const [deleting, setDeleting] = useState<Product | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [items, current] = await Promise.all([api<Product[]>(base), api<CatalogSettings>(`${base}/settings`)]);
      setProducts(items);
      setSettings(current);
    } catch (err) { setError(messageFrom(err)); }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return products ?? [];
    return (products ?? []).filter((p) => p.name.toLowerCase().includes(needle) || (p.sku ?? "").toLowerCase().includes(needle));
  }, [products, query]);

  async function changeCurrency(code: string) {
    setError("");
    try { setSettings(await api<CatalogSettings>(`${base}/settings`, { method: "PUT", body: JSON.stringify({ default_currency: code }) })); }
    catch (err) { setError(messageFrom(err)); }
  }

  function replace(product: Product) {
    setProducts((items) => {
      const list = items ?? [];
      return list.some((p) => p.id === product.id) ? list.map((p) => (p.id === product.id ? product : p)) : [...list, product];
    });
  }

  async function remove(product: Product) {
    setBusy(true); setError("");
    try {
      await api(`${base}/${product.id}`, { method: "DELETE" });
      setProducts((items) => (items ?? []).filter((p) => p.id !== product.id));
      setDeleting(null);
      toast.success(t("deleted"));
    } catch (err) { setError(messageFrom(err)); } finally { setBusy(false); }
  }

  return <section className="form-section">
    <div className="section-copy"><h2>{t("title")}</h2><p>{t("copy")}</p>{!canManage && <p className="field-help">{t("readOnly")}</p>}</div>
    <div className="form-fields">
      <div className={styles.currencyRow}>
        <label>{t("defaultCurrency")}<CurrencySelect value={settings.default_currency} onChange={changeCurrency} disabled={!canManage} /></label>
        <span className="field-help">{t("defaultCurrencyHint")}</span>
      </div>
      <div className={styles.toolbar}>
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("search")} aria-label={t("search")} />
        {canManage && <button type="button" className="button primary" onClick={() => setEditing("new")}><Plus size={15} /> {t("newProduct")}</button>}
      </div>
      {error && <Alert>{error}</Alert>}
      {products === null ? <p className="field-help"><LoaderCircle className="spin" size={14} /></p>
        : !products.length ? <EmptyState icon={<Package />} title={t("empty")} description={t("emptyHint")} />
        : <div className={styles.list}>
          {visible.map((product) => <div key={product.id} className={`${styles.row}${product.active ? "" : ` ${styles.hidden}`}`}>
            {product.images[0] ? <img className={styles.thumb} src={apiUrl(`${base}/${product.id}/images/${product.images[0].id}/content`)} alt="" /> : <span className={styles.thumb}><Package size={20} /></span>}
            <div className={styles.info}>
              <strong>{product.name}</strong>
              <small>{product.sku ? `${product.sku} · ` : ""}{t("photos", { count: product.images.length })}</small>
              <div className={styles.badges}>
                <span className={`${styles.badge}${product.quantity === 0 ? ` ${styles.out}` : ""}`}>{stockLabel(t, product.quantity)}</span>
                {!product.active && <span className={styles.badge}>{t("inactive")}</span>}
              </div>
            </div>
            <span className={styles.price}>{formatPrice(product.price, product.currency)}</span>
            {canManage && <div className={styles.actions}>
              <button type="button" className="icon-button" title={t("edit")} aria-label={t("edit")} onClick={() => setEditing(product)}><Pencil size={15} /></button>
              <button type="button" className="icon-button danger" title={t("delete")} aria-label={t("delete")} onClick={() => setDeleting(product)}><Trash2 size={15} /></button>
            </div>}
          </div>)}
          {!visible.length && <p className="muted">{t("noMatch")}</p>}
        </div>}
    </div>
    {editing && <ProductEditor base={base} product={editing === "new" ? null : editing} defaultCurrency={settings.default_currency}
      onSaved={(product) => { replace(product); setEditing(product); }} onClose={() => setEditing(null)} />}
    <Modal open={!!deleting} title={t("delete")} onClose={() => setDeleting(null)}>
      <div className="modal-form">
        <p className="modal-copy">{deleting ? t("deleteConfirm", { name: deleting.name }) : ""}</p>
        <div className="modal-actions"><button type="button" className="button" onClick={() => setDeleting(null)}>{t("cancel")}</button><button type="button" className="button danger" disabled={busy} onClick={() => deleting && remove(deleting)}>{busy ? <LoaderCircle className="spin" size={16} /> : <><Trash2 size={15} /> {t("delete")}</>}</button></div>
      </div>
    </Modal>
  </section>;
}

function ProductEditor({ base, product, defaultCurrency, onSaved, onClose }: { base: string; product: Product | null; defaultCurrency: string; onSaved: (product: Product) => void; onClose: () => void }) {
  const t = useProductsT();
  const toast = useToast();
  const [draft, setDraft] = useState<Draft>(() => draftOf(product, defaultCurrency));
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  // The draft is read once: the editor is mounted per opening, and a product
  // that comes back from a save or a photo upload must not wipe what is typed.
  const fileRef = useRef<HTMLInputElement>(null);

  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft((d) => ({ ...d, [key]: value }));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError("");
    const body = {
      name: draft.name.trim(), sku: draft.sku.trim() || null, description: draft.description.trim(),
      price: draft.price.trim() || "0", currency: draft.currency, quantity: draft.quantity.trim() === "" ? null : Number(draft.quantity), active: draft.active,
    };
    try {
      const saved = product
        ? await api<Product>(`${base}/${product.id}`, { method: "PATCH", body: JSON.stringify(body) })
        : await api<Product>(base, { method: "POST", body: JSON.stringify(body) });
      toast.success(t("saved"));
      onSaved(saved);
      // A new product stays open so its photos can be added next.
      if (product) onClose();
    } catch (err) { setError(messageFrom(err)); } finally { setBusy(false); }
  }

  async function reload(id: string) {
    const fresh = (await api<Product[]>(base)).find((p) => p.id === id);
    if (fresh) onSaved(fresh);
  }

  async function upload(files: FileList | null) {
    if (!product || !files?.length) return;
    setUploading(true); setError("");
    try {
      for (const file of Array.from(files).slice(0, MAX_IMAGES - product.images.length)) {
        const data = new FormData();
        data.append("file", file);
        await api(`${base}/${product.id}/images`, { method: "POST", body: data });
      }
      await reload(product.id);
    } catch (err) { setError(messageFrom(err)); await reload(product.id); } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function move(index: number, delta: number) {
    if (!product) return;
    const ids = product.images.map((image) => image.id);
    const target = index + delta;
    if (target < 0 || target >= ids.length) return;
    [ids[index], ids[target]] = [ids[target], ids[index]];
    try { onSaved(await api<Product>(`${base}/${product.id}/images/order`, { method: "PUT", body: JSON.stringify({ image_ids: ids }) })); }
    catch (err) { setError(messageFrom(err)); }
  }

  async function removeImage(imageId: string) {
    if (!product) return;
    try { await api(`${base}/${product.id}/images/${imageId}`, { method: "DELETE" }); await reload(product.id); }
    catch (err) { setError(messageFrom(err)); }
  }

  return <Modal open title={product ? t("formEdit") : t("formNew")} onClose={onClose} wide>
    <form className="modal-form" onSubmit={save}>
      <div className={styles.grid2}>
        <label>{t("name")}<input value={draft.name} onChange={(e) => set("name", e.target.value)} required maxLength={120} autoFocus /></label>
        <label>{t("sku")}<input value={draft.sku} onChange={(e) => set("sku", e.target.value)} maxLength={64} /><span className="field-help">{t("skuHint")}</span></label>
      </div>
      <label>{t("description")}<textarea rows={3} value={draft.description} onChange={(e) => set("description", e.target.value)} maxLength={2000} /><span className="field-help">{t("descriptionHint")}</span></label>
      <div className={styles.grid2}>
        <div className={styles.priceRow}>
          <label>{t("price")}<input type="number" inputMode="decimal" min="0" step="0.01" value={draft.price} onChange={(e) => set("price", e.target.value)} required /></label>
          <label>{t("currency")}<CurrencySelect value={draft.currency} onChange={(code) => set("currency", code)} /></label>
        </div>
        <label>{t("quantity")}<input type="number" inputMode="numeric" min="0" step="1" value={draft.quantity} onChange={(e) => set("quantity", e.target.value)} /><span className="field-help">{t("quantityHint")}</span></label>
      </div>
      <label className="switch-row"><span><strong>{t("active")}</strong><small>{t("activeHint")}</small></span><input type="checkbox" checked={draft.active} onChange={(e) => set("active", e.target.checked)} /></label>
      <div>
        <strong>{t("images")}</strong>
        <p className="field-help">{product ? t("imagesHint", { max: MAX_IMAGES }) : t("imagesAfterSave")}</p>
        {product && <div className={styles.images}>
          {product.images.map((image, index) => <div key={image.id} className={`${styles.image}${index === 0 ? ` ${styles.cover}` : ""}`}>
            <img src={apiUrl(`${base}/${product.id}/images/${image.id}/content`)} alt="" />
            <div className={styles.imageActions}>
              <button type="button" className="icon-button" disabled={index === 0} title={t("moveLeft")} aria-label={t("moveLeft")} onClick={() => move(index, -1)}><ChevronLeft size={14} /></button>
              <button type="button" className="icon-button danger" title={t("removeImage")} aria-label={t("removeImage")} onClick={() => removeImage(image.id)}><X size={14} /></button>
              <button type="button" className="icon-button" disabled={index === product.images.length - 1} title={t("moveRight")} aria-label={t("moveRight")} onClick={() => move(index, 1)}><ChevronRight size={14} /></button>
            </div>
          </div>)}
          {product.images.length < MAX_IMAGES && <button type="button" className={styles.addImage} disabled={uploading} onClick={() => fileRef.current?.click()}>
            {uploading ? <span><LoaderCircle className="spin" size={18} /><br />{t("uploading")}</span> : <span><ImagePlus size={20} /><br />{t("addImage")}</span>}
          </button>}
          <input ref={fileRef} type="file" hidden multiple accept="image/jpeg,image/png,image/webp,image/gif" onChange={(e) => upload(e.target.files)} />
        </div>}
      </div>
      {error && <Alert>{error}</Alert>}
      <div className="modal-actions">
        <button type="button" className="button" onClick={onClose}>{t("cancel")}</button>
        <button className="button primary" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <><Save size={15} /> {t("save")}</>}</button>
      </div>
    </form>
  </Modal>;
}
