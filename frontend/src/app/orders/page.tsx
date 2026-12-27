"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Package, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { AppShell } from "@/components/app-shell";
import { AuthGuard } from "@/components/auth-guard";
import { useAuth } from "@/components/auth-provider";
import { OrderTracker } from "@/components/order-tracker";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api, ApiClientError } from "@/lib/api-client";

const ACTIVE_STATUSES = new Set([
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "READY",
  "PICKED_UP",
  "OUT_FOR_DELIVERY",
]);

function OrdersContent() {
  const { markSessionExpired } = useAuth();
  const queryClient = useQueryClient();
  const searchParams = useSearchParams();
  const highlightId = searchParams.get("highlight");
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [cancelErrors, setCancelErrors] = useState<Record<string, string>>({});

  const ordersQuery = useQuery({
    queryKey: ["orders"],
    queryFn: ({ signal }) => api.orders.list(signal),
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      return items.some((o) => ACTIVE_STATUSES.has(o.status)) ? 5000 : false;
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (orderId: string) => api.orders.cancel(orderId, "Cancelled by customer"),
    onMutate: (orderId) => {
      setCancellingId(orderId);
      setCancelErrors((prev) => {
        const next = { ...prev };
        delete next[orderId];
        return next;
      });
    },
    onSuccess: () => {
      setCancellingId(null);
      void queryClient.invalidateQueries({ queryKey: ["orders"] });
    },
    onError: (err, orderId) => {
      setCancellingId(null);
      if (err instanceof ApiClientError && err.status === 401) {
        markSessionExpired();
        return;
      }
      setCancelErrors((prev) => ({
        ...prev,
        [orderId]:
          err instanceof ApiClientError ? err.message : "Could not cancel this order.",
      }));
    },
  });

  const orders = ordersQuery.data?.items ?? [];

  return (
    <div className="mx-auto max-w-4xl px-4 py-6 sm:px-6">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink">Your orders</h1>
          <p className="text-sm text-muted">
            Live order progress synced directly from the backend. Active orders refresh every 5
            seconds.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void ordersQuery.refetch()}
          disabled={ordersQuery.isFetching}
        >
          <RefreshCw className={`h-3.5 w-3.5 ${ordersQuery.isFetching ? "animate-spin" : ""}`} />
          Refresh
        </Button>
      </div>

      {ordersQuery.isLoading ? (
        <div className="space-y-4">
          <Skeleton className="h-52 w-full rounded-2xl" />
          <Skeleton className="h-52 w-full rounded-2xl" />
        </div>
      ) : ordersQuery.isError ? (
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft p-4 text-sm text-danger">
          Could not load your orders. Please try again.
        </div>
      ) : orders.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-3 rounded-2xl border border-border bg-surface px-6 py-16 text-center shadow-[var(--shadow-card)]">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-surface-muted text-muted">
            <Package className="h-6 w-6" />
          </div>
          <p className="text-base font-semibold text-ink">No orders yet</p>
          <p className="max-w-sm text-xs text-muted">
            Chat with Genie or explore restaurants to place your first confirmed order.
          </p>
          <Button asChild className="mt-2">
            <Link href="/">Ask Genie</Link>
          </Button>
        </div>
      ) : (
        <div className="space-y-4">
          {orders.map((order) => (
            <OrderTracker
              key={order.id}
              order={order}
              highlighted={highlightId === order.id}
              cancelling={cancellingId === order.id}
              errorMessage={cancelErrors[order.id] ?? null}
              onCancel={(id) => cancelMutation.mutate(id)}
              onStatusObserved={() => {
                void queryClient.invalidateQueries({ queryKey: ["orders"] });
              }}
            />
          ))}
        </div>
      )}
    </div>
  );
}

export default function OrdersPage() {
  return (
    <AuthGuard>
      <AppShell>
        <Suspense fallback={<div className="mx-auto max-w-4xl p-6"><Skeleton className="h-52 w-full" /></div>}>
          <OrdersContent />
        </Suspense>
      </AppShell>
    </AuthGuard>
  );
}
