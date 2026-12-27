"use client";

import {
  CheckCircle2,
  ChefHat,
  Clock,
  MapPin,
  Navigation,
  PackageCheck,
  Receipt,
  Truck,
  XCircle,
} from "lucide-react";
import { useState } from "react";
import type { OrderOut, OrderStatus } from "@/lib/types";
import { cn, formatAddress, formatDateTime, formatINR } from "@/lib/utils";
import { LiveTrackingPanel } from "./live-tracking-panel";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";

const STANDARD_STEPS: Array<{ status: OrderStatus; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { status: "PLACED", label: "Placed", icon: Receipt },
  { status: "ACCEPTED", label: "Accepted", icon: CheckCircle2 },
  { status: "PREPARING", label: "Preparing", icon: ChefHat },
  { status: "OUT_FOR_DELIVERY", label: "Out for delivery", icon: Truck },
  { status: "DELIVERED", label: "Delivered", icon: PackageCheck },
];

const STATUS_BADGE: Record<
  OrderStatus,
  { variant: "mint" | "amber" | "danger" | "neutral" | "dark"; label: string }
> = {
  PLACED: { variant: "amber", label: "Placed" },
  ACCEPTED: { variant: "amber", label: "Accepted" },
  PREPARING: { variant: "dark", label: "Preparing" },
  READY: { variant: "mint", label: "Ready" },
  PICKED_UP: { variant: "dark", label: "Picked up" },
  OUT_FOR_DELIVERY: { variant: "mint", label: "Out for delivery" },
  DELIVERED: { variant: "mint", label: "Delivered" },
  CANCELLED: { variant: "danger", label: "Cancelled" },
  REJECTED: { variant: "danger", label: "Rejected" },
};

function getReachedStatuses(order: OrderOut): Set<OrderStatus> {
  const seen = new Set<OrderStatus>();
  seen.add(order.status);
  for (const evt of order.events) {
    seen.add(evt.to_status);
  }
  return seen;
}

export function OrderTracker({
  order,
  highlighted = false,
  cancelling = false,
  onCancel,
  onStatusObserved,
  errorMessage,
}: {
  order: OrderOut;
  highlighted?: boolean;
  cancelling?: boolean;
  onCancel?: (orderId: string) => void;
  onStatusObserved?: (status: OrderStatus) => void;
  errorMessage?: string | null;
}) {
  const badgeMeta = STATUS_BADGE[order.status] ?? { variant: "neutral" as const, label: order.status };
  const isTerminalNegative = order.status === "CANCELLED" || order.status === "REJECTED";
  const isActive = !isTerminalNegative && order.status !== "DELIVERED";
  const [mapExpanded, setMapExpanded] = useState(isActive || highlighted);
  const reached = getReachedStatuses(order);
  const gstPercent = (Number(order.pricing.gst_rate) * 100).toFixed(0);

  return (
    <article
      className={cn(
        "rounded-2xl border bg-surface p-5 shadow-[var(--shadow-card)] transition-all",
        highlighted ? "border-brand ring-2 ring-brand/20" : "border-border",
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border pb-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-bold tracking-tight text-ink">
              {order.restaurant_name}
            </h3>
            <Badge variant={badgeMeta.variant}>{badgeMeta.label}</Badge>
          </div>
          <p className="text-xs font-mono text-muted">
            {order.id} · Ordered {formatDateTime(order.created_at)}
          </p>
        </div>

        <div className="text-right">
          <p className="text-lg font-bold text-ink tabular-nums">
            {formatINR(order.pricing.payable_total_inr)}
          </p>
          {!isTerminalNegative && order.status !== "DELIVERED" && (
            <p className="inline-flex items-center gap-1 text-xs font-medium text-brand tabular-nums">
              <Clock className="h-3.5 w-3.5" /> ETA {order.eta_minutes} min
            </p>
          )}
        </div>
      </div>

      {/* Status Timeline — reflects ONLY actual backend status/events */}
      {isTerminalNegative ? (
        <div className="my-4 flex items-start gap-2.5 rounded-xl border border-danger/25 bg-danger-soft p-3 text-xs text-danger">
          <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">Order {badgeMeta.label.toLowerCase()}</p>
            {order.cancelled_reason && <p className="mt-0.5">{order.cancelled_reason}</p>}
          </div>
        </div>
      ) : (
        <ol
          aria-label="Order progress"
          className="my-5 grid grid-cols-2 gap-3 sm:grid-cols-5"
        >
          {STANDARD_STEPS.map(({ status, label, icon: Icon }) => {
            const done = reached.has(status);
            const current = order.status === status;
            return (
              <li
                key={status}
                className={cn(
                  "flex items-center gap-2 rounded-xl border px-3 py-2 text-xs font-semibold transition-colors",
                  current
                    ? "border-brand bg-mint text-brand"
                    : done
                      ? "border-mint-border bg-mint/45 text-ink"
                      : "border-border bg-surface-muted/40 text-muted",
                )}
                aria-current={current ? "step" : undefined}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">{label}</span>
              </li>
            );
          })}
        </ol>
      )}

      {/* Live Delivery Tracking Map Section */}
      <div className="my-4 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-ink">
            <Navigation className="h-3.5 w-3.5 text-brand" />
            Live Tracking
          </span>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setMapExpanded((prev) => !prev)}
            aria-expanded={mapExpanded}
          >
            {mapExpanded ? "Hide map" : "View delivery map"}
          </Button>
        </div>
        {mapExpanded && (
          <LiveTrackingPanel
            orderId={order.id}
            orderStatus={order.status}
            onStatusObserved={onStatusObserved}
          />
        )}
      </div>

      {/* Items */}
      <ul className="divide-y divide-border/70 text-sm">
        {order.items.map((item, idx) => (
          <li key={`${item.dish_id}-${idx}`} className="flex items-center justify-between py-2">
            <span className="text-ink">
              <span className="font-semibold tabular-nums">{item.quantity}×</span> {item.dish_name}
            </span>
            <span className="font-medium text-ink tabular-nums">
              {formatINR(item.line_total_inr)}
            </span>
          </li>
        ))}
      </ul>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-surface-muted/70 px-3.5 py-2.5 text-xs text-muted">
        <span className="inline-flex items-center gap-1.5">
          <MapPin className="h-3.5 w-3.5 shrink-0" />
          {formatAddress(order.delivery_address)}
        </span>
        <span className="tabular-nums">
          Subtotal {formatINR(order.pricing.subtotal_inr)} · GST ({gstPercent}%) {formatINR(order.pricing.gst_inr)} · Delivery {formatINR(order.pricing.delivery_fee_inr)}
        </span>
      </div>

      {/* Actual backend event log */}
      {order.events.length > 0 && (
        <details className="mt-3 text-xs">
          <summary className="cursor-pointer font-medium text-muted hover:text-ink">
            Event timeline ({order.events.length})
          </summary>
          <ul className="mt-2 space-y-1.5 border-l-2 border-border pl-3">
            {order.events.map((evt, idx) => (
              <li key={idx} className="text-muted">
                <span className="font-semibold text-ink">{evt.to_status}</span> ·{" "}
                {formatDateTime(evt.created_at)}
                {evt.note ? ` — ${evt.note}` : ""}
              </li>
            ))}
          </ul>
        </details>
      )}

      {errorMessage && (
        <div role="alert" className="mt-3 rounded-xl border border-danger/30 bg-danger-soft p-3 text-xs text-danger">
          {errorMessage}
        </div>
      )}

      {onCancel && order.cancellable && (
        <div className="mt-4 flex items-center justify-between gap-3 border-t border-border pt-3">
          <p className="text-[11px] text-muted">
            Cancellation is available only while order status is PLACED or ACCEPTED.
          </p>
          <Button
            size="sm"
            variant="dangerOutline"
            disabled={cancelling}
            onClick={() => onCancel(order.id)}
          >
            {cancelling ? "Cancelling…" : "Cancel order"}
          </Button>
        </div>
      )}
    </article>
  );
}
