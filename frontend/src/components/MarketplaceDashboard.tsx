import React, { useState } from "react";
import { id, en, zh } from "../locales/i18n";

type Locale = "id" | "en" | "zh";

interface ApprovalItem {
  id: string;
  storeName: string;
  platform: "Shopee" | "TikTok Shop";
  actionType: "UPDATE_PRICE" | "UPDATE_STOCK" | "UPDATE_ADS_BUDGET";
  skuOrCampaign: string;
  oldValue: string;
  newValue: string;
  expiresAt: string;
  status: "pending" | "executed" | "rejected";
}

interface SkuProfitItem {
  sku: string;
  productName: string;
  platform: "Shopee" | "TikTok Shop";
  revenue: number;
  cogs: number;
  adminFee: number;
  adsSpend: number;
  netProfit: number;
  marginPercent: number;

export function MarketplaceDashboard() {
  const [locale, setLocale] = useState<Locale>("id");
  const t = locale === "id" ? id : locale === "en" ? en : zh;

  const [approvals, setApprovals] = useState<ApprovalItem[]>([
    {
      id: "apr-001",
      storeName: "Toko Resmi Jakarta",
      platform: "Shopee",
      actionType: "UPDATE_PRICE",
      skuOrCampaign: "SKU-KEMEJA-WHT-L",
      oldValue: "Rp 120.000",
      newValue: "Rp 135.000",
      expiresAt: "2026-12-15 23:59",
      status: "pending",
    },
    {
      id: "apr-002",
      storeName: "Official TikTok Store",
      platform: "TikTok Shop",
      actionType: "UPDATE_ADS_BUDGET",
  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 p-6 font-sans">
      <header className="flex flex-col md:flex-row justify-between items-start md:items-center pb-6 border-b border-slate-800 gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2">
            <span className="w-3 h-3 rounded-full bg-emerald-500 inline-block"></span>
            {t.title}
          </h1>
          <p className="text-sm text-slate-400 mt-1">
            Shopee & TikTok Shop Connector • OAuth 2.0 Secure • NUMERIC(18,2)
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="flex bg-slate-900 p-1 rounded-lg border border-slate-800">
            {(["id", "en", "zh"] as Locale[]).map((l) => (
              <button
                key={l}
                onClick={() => setLocale(l)}
                className={`px-3 py-1 text-xs font-medium rounded-md uppercase transition-colors ${
                  locale === l ? "bg-emerald-600 text-white" : "text-slate-400 hover:text-white"
                }`}
              >
                {l}
              </button>
            ))}
          </div>
          <button className="bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-semibold px-4 py-2 rounded-lg shadow">
            {t.connectOAuth}
          </button>
        </div>
      </header>

      skuOrCampaign: "Kampanye GMV Max - Sepatu",
      <main className="mt-8 grid grid-cols-1 gap-8">
        <section className="bg-slate-900/80 border border-slate-800 rounded-xl p-6 shadow-xl">
          <div className="flex justify-between items-center mb-4">
            <h2 className="text-lg font-semibold text-white">{t.actions}</h2>
            <span className="text-xs bg-amber-500/10 text-amber-400 border border-amber-500/20 px-2.5 py-1 rounded-full font-medium">
              {approvals.filter((a) => a.status === "pending").length} Pending
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {approvals.map((item) => (
              <div
                key={item.id}
                className="border rounded-xl p-5 bg-slate-900 border-amber-500/40 shadow-lg flex flex-col justify-between"
              >
                <div>
                  <div className="flex justify-between items-start mb-3">
                    <span className="text-xs px-2 py-0.5 rounded font-semibold bg-orange-500/20 text-orange-400">
                      {item.platform} • {item.storeName}
                    </span>
                    <span className="text-xs text-slate-400">ID: {item.id}</span>
                  </div>
                  <h3 className="font-medium text-white mb-2">
                    {item.actionType}: <span className="text-emerald-400 font-mono">{item.skuOrCampaign}</span>
                  </h3>
                  <div className="grid grid-cols-2 gap-2 bg-slate-950/60 p-3 rounded-lg border border-slate-800 my-3 text-sm">
                    <div>
                      <span className="text-slate-400 text-xs block">{t.oldValue}</span>
                      <span className="font-mono text-slate-300 line-through">{item.oldValue}</span>
                    </div>
                    <div>
                      <span className="text-slate-400 text-xs block">{t.newValue}</span>
                      <span className="font-mono text-emerald-400 font-semibold">{item.newValue}</span>
                    </div>
                  </div>
                </div>
                <div className="mt-5 pt-4 border-t border-slate-800 flex items-center justify-between">
                  <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-amber-500/10 text-amber-400">
                    {item.status}
                  </span>
                  {item.status === "pending" && (
                    <div className="flex gap-2">
                      <button
                        onClick={() => handleAction(item.id, "rejected")}
                        className="px-3 py-1.5 text-xs font-medium text-rose-400 hover:bg-rose-500/10 rounded-lg border border-rose-500/20"
                      >
                        {t.reject}
                      </button>
                      <button
                        onClick={() => handleAction(item.id, "executed")}
                        className="px-3 py-1.5 text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg"
                      >
                        {t.approve}
                      </button>
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>

      oldValue: "Rp 500.000 / hari",
      newValue: "Rp 350.000 / hari",
      expiresAt: "2026-12-16 12:00",
      status: "pending",
    },
  ]);

  const [skuProfits] = useState<SkuProfitItem[]>([
        <section className="bg-slate-900/80 border border-slate-800 rounded-xl p-6 shadow-xl overflow-x-auto">
          <h2 className="text-lg font-semibold text-white mb-4">{t.netProfit} per SKU</h2>
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-slate-800 text-xs text-slate-400 uppercase">
                <th className="py-3 px-4">{t.sku}</th>
                <th className="py-3 px-4 text-right">{t.revenue}</th>
                <th className="py-3 px-4 text-right">{t.cogs}</th>
                <th className="py-3 px-4 text-right">{t.netProfit}</th>
                <th className="py-3 px-4 text-right">{t.margin}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 text-sm">
              {skuProfits.map((item) => (
                <tr key={item.sku} className="hover:bg-slate-800/30">
                  <td className="py-4 px-4 font-medium text-white">{item.productName} ({item.sku})</td>
                  <td className="py-4 px-4 text-right font-mono text-slate-300">{formatCurrency(item.revenue)}</td>
                  <td className="py-4 px-4 text-right font-mono text-slate-400">{formatCurrency(item.cogs)}</td>
                  <td className="py-4 px-4 text-right font-mono font-semibold text-emerald-400">{formatCurrency(item.netProfit)}</td>
                  <td className="py-4 px-4 text-right font-mono font-semibold text-emerald-400">{item.marginPercent}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </main>
    </div>
  );
}

export default MarketplaceDashboard;

    {
      sku: "SKU-KEMEJA-WHT-L",
      productName: "Kemeja Oxford Putih L",
      platform: "Shopee",
      revenue: 15000000,
      cogs: 7500000,
      adminFee: 900000,
      adsSpend: 1500000,
      netProfit: 5100000,
      marginPercent: 34.0,
    },
    {
      sku: "SKU-SEPATU-RUN-42",
      productName: "Sepatu Running Pria 42",
      platform: "TikTok Shop",
      revenue: 28000000,
      cogs: 14000000,
      adminFee: 1680000,
      adsSpend: 4500000,
      netProfit: 7820000,
      marginPercent: 27.9,
    },
  ]);

  const handleAction = (id: string, newStatus: "executed" | "rejected") => {
    setApprovals(
      approvals.map((item) =>
        item.id === id ? { ...item, status: newStatus } : item
      )
    );
  };

  const formatCurrency = (val: number) => {
    return new Intl.NumberFormat("id-ID", {
      style: "currency",
      currency: "IDR",
      maximumFractionDigits: 0,
    }).format(val);
  };

}
