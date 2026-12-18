"use client";
// Fork: products. The agent editor's switch for answering from the client's
// catalog. Saved on its own, like the media library next to it.
import { useEffect, useState } from "react";
import Link from "next/link";
import { Package } from "lucide-react";
import { useToast } from "@/components/toast";
import { api, messageFrom } from "@/lib/api";
import { useProductsT } from "@/lib/products/i18n";
import type { Product } from "./types";

export function AgentProductsToggle({ agentId, clientId }: { agentId: string; clientId: string }) {
  const t = useProductsT();
  const toast = useToast();
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [active, setActive] = useState<number | null>(null);

  useEffect(() => {
    api<{ products_enabled: boolean }>(`/agents/${agentId}/products/settings`).then((s) => setEnabled(s.products_enabled)).catch(() => setEnabled(null));
    api<Product[]>(`/clients/${clientId}/products`).then((items) => setActive(items.filter((p) => p.active).length)).catch(() => setActive(null));
  }, [agentId, clientId]);

  async function change(next: boolean) {
    setEnabled(next);
    try { await api(`/agents/${agentId}/products/settings`, { method: "PUT", body: JSON.stringify({ products_enabled: next }) }); }
    catch (err) { setEnabled(!next); toast.error(messageFrom(err)); }
  }

  if (enabled === null) return null;
  return <section className="panel documents-panel">
    <div className="panel-head"><div><h3><Package size={16} /> {t("tab")}</h3><p>{t("agentToggleHint")}</p></div></div>
    <label className="switch-row"><span><strong>{t("agentToggle")}</strong><small>{active !== null ? t("agentToggleCount", { count: active }) : ""} <Link className="table-link" href={`/clients/${clientId}/products`}>{t("agentToggleManage")}</Link></small></span><input type="checkbox" checked={enabled} onChange={(e) => change(e.target.checked)} /></label>
  </section>;
}
