"use client";

import { AlertTriangle, Clock, Loader2, MapPin, ShieldCheck, ShoppingBag } from "lucide-react";
import { useEffect, useState } from "react";
import type { SafeOrderPreview } from "@/lib/types";
import { formatAddress, formatDateTime, formatINR } from "@/lib/utils";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";

export function OrderPreviewCard({
  preview,
  confirming = false,
  errorMessage,
  onConfirm,
  onModifyCart,
  onCancel,
  mode = "agent",
}: {
  preview: SafeOrderPreview;
  confirming?: boolean;
  errorMessage?: string | null;
  onConfirm: (highValueConfirmed: boolean) => void;
  onModifyCart?: () => void;
  onCancel?: () => void;
  mode?: "agent" | "cart";
}) {
  const [hvAck, setHvAck] = useState(false);
  const [isExpired, setIsExpired] = useState(false);
  const needsHv = preview.requires_high_value_confirm;

  useEffect(() => {
    const expiryMs = new Date(preview.expires_at).getTime();
    if (!Number.isFinite(expiryMs)) return;
    const remaining = expiryMs - Date.now();
    const delay = remaining <= 0 ? 0 : Math.min(remaining, 2_147_483_647);
    const timer = window.setTimeout(() => setIsExpired(true), delay);
    return () => window.clearTimeout(timer);
  }, [preview.expires_at]);

  const confirmDisabled = confirming || isExpired || preview.exceeds_budget || (needsHv && !hvAck);
  const gstPercent = (Number(preview.pricing.gst_rate) * 100).toFixed(0);

  return (
    <section
      aria-label="Order preview awaiting confirmation"
      className="rounded-2xl border-2 border-brand/30 bg-surface p-4 sm:p-5 shadow-[var(--shadow-card)]"
    >
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border pb-3">
        <div className="space-y-0.5">
          <div className="flex items-center gap-2">
            <ShoppingBag className="h-4 w-4 text-brand" />
            <h3 className="text-sm font-bold tracking-tight text-ink">
              Review Order · {preview.restaurant_name}
            </h3>
          </div>
          <p className="text-[11px] font-mono text-muted">
            Preview {preview.confirmation_id.slice(0, 8)}… · Expires {formatDateTime(preview.expires_at)}
          </p>
        </div>
        <Badge variant={isExpired ? "danger" : needsHv ? "amber" : "mint"}>
          {isExpired ? "Expired" : needsHv ? "High-value check" : "Awaiting confirmation"}
        </Badge>
      </div>

      {/* Items */}
      <ul className="divide-y divide-border/70 py-2 text-sm">
        {preview.items.map((item, idx) => (
          <li
            key={`${item.dish_id ?? item.dish_name ?? idx}-${idx}`}
            className="flex items-center justify-between gap-3 py-2"
          >
            <div className="min-w-0">
              <p className="truncate font-medium text-ink">
                {item.dish_name ?? item.name ?? item.dish_id}
              </p>
              <p className="text-xs text-muted tabular-nums">
                Qty {item.quantity}
                {item.unit_price_inr !== undefined ? ` × ${formatINR(item.unit_price_inr)}` : ""}
              </p>
            </div>
            <span className="shrink-0 font-semibold text-ink tabular-nums">
              {formatINR(item.line_total_inr)}
            </span>
          </li>
        ))}
      </ul>

      {/* Authoritative backend pricing breakdown */}
      <div className="space-y-1.5 rounded-xl bg-surface-muted/80 p-3.5 text-xs">
        <div className="flex justify-between text-muted">
          <span>Item subtotal</span>
          <span className="tabular-nums font-medium text-ink">
            {formatINR(preview.pricing.subtotal_inr)}
          </span>
        </div>
        <div className="flex justify-between text-muted">
          <span>GST ({gstPercent}% prototype simulation)</span>
          <span className="tabular-nums font-medium text-ink">
            {formatINR(preview.pricing.gst_inr)}
          </span>
        </div>
        <div className="flex justify-between text-muted">
          <span>Delivery fee (prototype)</span>
          <span className="tabular-nums font-medium text-ink">
            {formatINR(preview.pricing.delivery_fee_inr)}
          </span>
        </div>
        <div className="flex justify-between border-t border-border pt-2 text-sm font-bold text-ink">
          <span>Final payable total</span>
          <span className="tabular-nums text-brand">
            {formatINR(preview.pricing.payable_total_inr)}
          </span>
        </div>
      </div>

      {/* Delivery & ETA */}
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-muted">
        <span className="inline-flex items-center gap-1">
          <Clock className="h-3.5 w-3.5 text-brand" />
          ETA {preview.eta_minutes} min ({Number(preview.distance_km).toFixed(1)} km)
        </span>
        <span className="inline-flex items-center gap-1">
          <MapPin className="h-3.5 w-3.5 text-muted" />
          {formatAddress(preview.delivery_address)}
        </span>
      </div>

      {/* Budget or Expiry warnings */}
      {preview.exceeds_budget && (
        <div
          role="alert"
          className="mt-3 flex items-start gap-2 rounded-xl border border-danger/30 bg-danger-soft p-3 text-xs text-danger"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            This payable total exceeds your profile budget. Modify your cart or raise your budget in
            Profile before confirming.
          </span>
        </div>
      )}

      {isExpired && (
        <div
          role="alert"
          className="mt-3 rounded-xl border border-danger/30 bg-danger-soft p-3 text-xs text-danger"
        >
          This preview has expired. Please request a fresh preview before confirming.
        </div>
      )}

      {/* High-value confirmation gate (> ₹2,000 payable) */}
      {needsHv && !isExpired && (
        <label className="mt-3 flex cursor-pointer items-start gap-2.5 rounded-xl border border-amber/40 bg-amber-soft p-3 text-xs text-[#7d4908]">
          <input
            type="checkbox"
            checked={hvAck}
            onChange={(e) => setHvAck(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded accent-[#2e9d68]"
          />
          <span>
            <strong>High-value order confirmation:</strong> I explicitly confirm placing this order
            above ₹{preview.pricing.high_value_threshold_inr} (
            {formatINR(preview.pricing.payable_total_inr)} payable).
          </span>
        </label>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="mt-3 rounded-xl border border-danger/30 bg-danger-soft p-3 text-xs font-medium text-danger"
        >
          {errorMessage}
        </div>
      )}

      <div className="mt-4 flex flex-col gap-2 sm:flex-row">
        <Button
          onClick={() => onConfirm(needsHv && hvAck)}
          disabled={confirmDisabled}
          className="flex-1"
        >
          {confirming ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" /> Confirming…
            </>
          ) : (
            <>
              <ShieldCheck className="h-4 w-4" />
              {needsHv ? "Confirm high-value order" : "Confirm order"}
            </>
          )}
        </Button>
        {onModifyCart && (
          <Button variant="outline" onClick={onModifyCart} disabled={confirming}>
            Modify cart
          </Button>
        )}
        {onCancel && (
          <Button variant="ghost" onClick={onCancel} disabled={confirming}>
            Cancel
          </Button>
        )}
      </div>

      <p className="mt-2.5 text-[11px] text-muted">
        {mode === "agent"
          ? "Clicking Confirm sends an explicit confirmation reply through Genie; the server validates ownership, expiry, diet, allergens, and payable budget."
          : "Server validates the sealed confirmation snapshot atomically before placing the order."}
      </p>
    </section>
  );
}
