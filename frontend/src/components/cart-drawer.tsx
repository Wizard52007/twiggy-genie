"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Loader2, Minus, Plus, ShoppingBag, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { api, ApiClientError } from "@/lib/api-client";
import type { SafeOrderPreview } from "@/lib/types";
import { formatINR } from "@/lib/utils";
import { VegIndicator } from "./dish-card";
import { OrderPreviewCard } from "./order-preview-card";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Skeleton } from "./ui/skeleton";

export function CartPanel({ onClose }: { onClose?: () => void }) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const [actionError, setActionError] = useState<string | null>(null);
  const [preview, setPreview] = useState<SafeOrderPreview | null>(null);
  const idempotencyKeyRef = useRef<string | null>(null);

  const cartQuery = useQuery({
    queryKey: ["cart"],
    queryFn: ({ signal }) => api.cart.get(signal),
  });

  const updateMutation = useMutation({
    mutationFn: ({ itemId, qty }: { itemId: string; qty: number }) =>
      qty <= 0 ? api.cart.removeItem(itemId) : api.cart.updateItem(itemId, qty),
    onSuccess: (updated) => {
      queryClient.setQueryData(["cart"], updated);
      setPreview(null);
      setActionError(null);
    },
    onError: (err) => {
      setActionError(err instanceof ApiClientError ? err.message : "Could not update cart.");
    },
  });

  const previewMutation = useMutation({
    mutationFn: () => api.orders.preview(),
    onSuccess: (data) => {
      idempotencyKeyRef.current = `cart-${data.confirmation_id}`;
      setPreview(data);
      setActionError(null);
    },
    onError: (err) => {
      setActionError(err instanceof ApiClientError ? err.message : "Could not generate preview.");
    },
  });

  const placeMutation = useMutation({
    mutationFn: ({ confirmationId, hv }: { confirmationId: string; hv: boolean }) =>
      api.orders.placeFromPreview({
        confirmation_id: confirmationId,
        high_value_confirmed: hv,
        idempotency_key: idempotencyKeyRef.current || `cart-${confirmationId}`,
      }),
    onSuccess: (order) => {
      setPreview(null);
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["cart"] });
      void queryClient.invalidateQueries({ queryKey: ["orders"] });
      onClose?.();
      router.push(`/orders?highlight=${encodeURIComponent(order.id)}`);
    },
    onError: (err) => {
      setActionError(
        err instanceof ApiClientError ? err.message : "Could not place order. Please review cart.",
      );
      if (err instanceof ApiClientError && err.code === "CONFIRMATION_INVALIDATED") {
        setPreview(null);
      }
    },
  });

  if (cartQuery.isLoading) {
    return (
      <div className="space-y-3 p-4">
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-28 w-full" />
      </div>
    );
  }

  if (cartQuery.isError) {
    return (
      <div className="p-4">
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft p-3 text-xs text-danger">
          Could not load your cart. Please refresh and try again.
        </div>
      </div>
    );
  }

  const cart = cartQuery.data;
  if (!cart || cart.items.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-3 px-6 py-14 text-center">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-surface-muted text-muted">
          <ShoppingBag className="h-6 w-6" />
        </div>
        <div className="space-y-1">
          <p className="text-sm font-semibold text-ink">Your cart is empty</p>
          <p className="text-xs text-muted">
            Ask Genie for recommendations or browse restaurants to add dishes.
          </p>
        </div>
      </div>
    );
  }

  const gstPercent = (Number(cart.pricing.gst_rate) * 100).toFixed(0);
  const busy = updateMutation.isPending || previewMutation.isPending || placeMutation.isPending;

  return (
    <div className="flex h-full flex-col gap-4">
      <div className="flex items-center justify-between gap-2 border-b border-border pb-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-bold text-ink">
            {cart.restaurant_name ?? "Your cart"}
          </p>
          <p className="text-[11px] font-mono text-muted">
            {cart.restaurant_id} · Cart v{cart.version}
          </p>
        </div>
        <Badge variant={cart.restaurant_is_open === false ? "danger" : "mint"}>
          {cart.restaurant_is_open === false ? "Closed" : `${cart.items.length} item${cart.items.length === 1 ? "" : "s"}`}
        </Badge>
      </div>

      {cart.warnings.length > 0 && (
        <div className="space-y-1.5 rounded-xl border border-amber/40 bg-amber-soft p-3 text-xs text-[#7d4908]">
          {cart.warnings.map((w, i) => (
            <p key={i} className="flex items-start gap-1.5">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>{w}</span>
            </p>
          ))}
        </div>
      )}

      {actionError && (
        <div
          role="alert"
          className="rounded-xl border border-danger/30 bg-danger-soft p-3 text-xs font-medium text-danger"
        >
          {actionError}
        </div>
      )}

      {preview ? (
        <OrderPreviewCard
          preview={preview}
          mode="cart"
          confirming={placeMutation.isPending}
          errorMessage={actionError}
          onConfirm={(hv) =>
            placeMutation.mutate({ confirmationId: preview.confirmation_id, hv })
          }
          onModifyCart={() => setPreview(null)}
          onCancel={() => setPreview(null)}
        />
      ) : (
        <>
          <ul className="flex-1 space-y-2.5 overflow-y-auto pr-1">
            {cart.items.map((item) => (
              <li
                key={item.id}
                className="flex items-start justify-between gap-3 rounded-xl border border-border bg-surface p-3"
              >
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-1.5">
                    <VegIndicator vegType={item.veg_type} />
                    <span className="truncate text-sm font-semibold text-ink">
                      {item.dish_name}
                    </span>
                  </div>
                  <p className="text-xs text-muted tabular-nums">
                    {formatINR(item.unit_price_inr)} each · Line {formatINR(item.line_total_inr)}
                  </p>
                  {!item.eligible_for_user && item.blocked_reasons.length > 0 && (
                    <p className="text-[11px] font-medium text-danger">
                      {item.blocked_reasons.join(" · ")}
                    </p>
                  )}
                </div>

                <div className="flex items-center gap-1 shrink-0">
                  <Button
                    size="iconSm"
                    variant="outline"
                    disabled={busy}
                    onClick={() => updateMutation.mutate({ itemId: item.id, qty: item.quantity - 1 })}
                    aria-label={item.quantity === 1 ? `Remove ${item.dish_name}` : `Decrease quantity of ${item.dish_name}`}
                  >
                    {item.quantity === 1 ? (
                      <Trash2 className="h-3.5 w-3.5 text-danger" />
                    ) : (
                      <Minus className="h-3.5 w-3.5" />
                    )}
                  </Button>
                  <span className="w-6 text-center text-xs font-bold tabular-nums text-ink">
                    {item.quantity}
                  </span>
                  <Button
                    size="iconSm"
                    variant="outline"
                    disabled={busy || item.quantity >= 50}
                    onClick={() => updateMutation.mutate({ itemId: item.id, qty: item.quantity + 1 })}
                    aria-label={`Increase quantity of ${item.dish_name}`}
                  >
                    <Plus className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </li>
            ))}
          </ul>

          {/* Authoritative backend pricing summary */}
          <div className="space-y-1.5 rounded-xl border border-border bg-surface-muted/70 p-3.5 text-xs">
            <div className="flex justify-between text-muted">
              <span>Subtotal</span>
              <span className="font-medium text-ink tabular-nums">
                {formatINR(cart.pricing.subtotal_inr)}
              </span>
            </div>
            <div className="flex justify-between text-muted">
              <span>GST ({gstPercent}% simulated)</span>
              <span className="font-medium text-ink tabular-nums">
                {formatINR(cart.pricing.gst_inr)}
              </span>
            </div>
            <div className="flex justify-between text-muted">
              <span>Delivery fee (prototype)</span>
              <span className="font-medium text-ink tabular-nums">
                {formatINR(cart.pricing.delivery_fee_inr)}
              </span>
            </div>
            <div className="flex justify-between border-t border-border pt-2 text-sm font-bold text-ink">
              <span>Payable total</span>
              <span className="text-brand tabular-nums">
                {formatINR(cart.pricing.payable_total_inr)}
              </span>
            </div>
            <p className="text-[10.5px] text-muted">
              Prices calculated authoritatively by Twiggy backend.
            </p>
          </div>

          <Button
            className="w-full"
            disabled={busy || cart.restaurant_is_open === false}
            onClick={() => previewMutation.mutate()}
          >
            {previewMutation.isPending ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" /> Preparing preview…
              </>
            ) : (
              "Preview order & checkout"
            )}
          </Button>
        </>
      )}
    </div>
  );
}
