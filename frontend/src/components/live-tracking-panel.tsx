"use client";

import { useQuery } from "@tanstack/react-query";
import {
  CheckCircle2,
  ChefHat,
  Clock,
  Navigation,
  PackageCheck,
  Radio,
  RefreshCw,
  Route,
  Truck,
  XCircle,
} from "lucide-react";
import dynamic from "next/dynamic";
import { useEffect } from "react";
import { api, ApiClientError } from "@/lib/api-client";
import { formatRouteSourceLabel } from "@/lib/route-geometry";
import type { OrderStatus } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Skeleton } from "./ui/skeleton";

const DynamicDeliveryMap = dynamic(
  () => import("./delivery-map").then((mod) => mod.DeliveryMap),
  {
    ssr: false,
    loading: () => <Skeleton className="h-[270px] w-full rounded-2xl sm:h-[330px] lg:h-[370px]" />,
  },
);

const TRACKING_STAGES = [
  { key: "CONFIRMED", label: "Order confirmed", icon: CheckCircle2 },
  { key: "PREPARING", label: "Preparing", icon: ChefHat },
  { key: "OUT_FOR_DELIVERY", label: "Out for delivery", icon: Truck },
  { key: "DELIVERED", label: "Delivered", icon: PackageCheck },
] as const;

function getStageIndex(status: OrderStatus): number {
  if (status === "PLACED" || status === "ACCEPTED") return 0;
  if (status === "PREPARING" || status === "READY") return 1;
  if (status === "OUT_FOR_DELIVERY" || status === "PICKED_UP") return 2;
  if (status === "DELIVERED") return 3;
  return -1;
}

export function LiveTrackingPanel({
  orderId,
  orderStatus,
  onStatusObserved,
}: {
  orderId: string;
  orderStatus: OrderStatus;
  onStatusObserved?: (status: OrderStatus) => void;
}) {
  const isTerminalFromParent = orderStatus === "DELIVERED" || orderStatus === "CANCELLED";

  const trackingQuery = useQuery({
    queryKey: ["order-tracking", orderId],
    queryFn: ({ signal }) => api.orders.tracking(orderId, signal),
    refetchInterval: (query) => {
      const latestStatus = query.state.data?.status ?? orderStatus;
      if (latestStatus === "DELIVERED" || latestStatus === "CANCELLED") {
        return false;
      }
      return 2500;
    },
    staleTime: isTerminalFromParent ? 60_000 : 1_500,
  });

  const tracking = trackingQuery.data;

  useEffect(() => {
    if (tracking && tracking.status !== orderStatus && onStatusObserved) {
      onStatusObserved(tracking.status);
    }
  }, [tracking, orderStatus, onStatusObserved]);

  if (trackingQuery.isLoading) {
    return (
      <div className="space-y-3 rounded-2xl border border-border bg-surface-muted/40 p-4">
        <div className="flex items-center justify-between">
          <Skeleton className="h-5 w-44" />
          <Skeleton className="h-5 w-24" />
        </div>
        <Skeleton className="h-[270px] w-full rounded-2xl sm:h-[330px]" />
      </div>
    );
  }

  if (trackingQuery.isError || !tracking) {
    const message =
      trackingQuery.error instanceof ApiClientError
        ? trackingQuery.error.message
        : "Could not load simulated delivery tracking right now.";
    return (
      <div
        role="alert"
        className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-danger/30 bg-danger-soft p-4 text-xs text-danger"
      >
        <span>{message}</span>
        <Button size="sm" variant="outline" onClick={() => void trackingQuery.refetch()}>
          <RefreshCw className="h-3.5 w-3.5" /> Retry
        </Button>
      </div>
    );
  }

  const stageIdx = getStageIndex(tracking.status);
  const pct = Math.round(Math.max(0, Math.min(1, tracking.progress)) * 100);
  const isCancelled = tracking.status === "CANCELLED";
  const isDelivered = tracking.status === "DELIVERED";

  return (
    <section
      aria-label={`Live tracking for order ${orderId}`}
      className="space-y-4 rounded-2xl border border-border bg-surface-muted/35 p-4"
    >
      {/* Header row with explicit "Simulated live tracking" disclosure */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={isCancelled ? "danger" : isDelivered ? "mint" : "amber"}>
            <Radio
              className={cn(
                "h-3 w-3",
                !isCancelled && !isDelivered && "animate-pulse",
              )}
            />
            {tracking.tracking_label}
          </Badge>
          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-muted">
            <Route className="h-3.5 w-3.5" />
            {formatRouteSourceLabel(tracking.route.source)}
          </span>
        </div>

        <div className="flex items-center gap-3 text-xs">
          <span className="inline-flex items-center gap-1 text-muted tabular-nums">
            <Navigation className="h-3.5 w-3.5 text-brand" />
            {Number(tracking.route.distance_km).toFixed(2)} km
          </span>
          {isDelivered ? (
            <span className="font-semibold text-brand">Delivered</span>
          ) : isCancelled ? (
            <span className="font-semibold text-danger">Stopped</span>
          ) : (
            <span className="inline-flex items-center gap-1 font-semibold text-ink tabular-nums">
              <Clock className="h-3.5 w-3.5 text-brand" />
              ETA {tracking.eta_minutes} min
            </span>
          )}
        </div>
      </div>

      {/* 4-stage live tracking status card */}
      {isCancelled ? (
        <div className="flex items-center gap-2.5 rounded-xl border border-danger/25 bg-danger-soft px-3.5 py-2.5 text-xs text-danger">
          <XCircle className="h-4 w-4 shrink-0" />
          <span>Order cancelled — simulated rider movement stopped.</span>
        </div>
      ) : (
        <div className="space-y-2.5 rounded-xl border border-border bg-surface p-3.5">
          <ol className="grid grid-cols-1 gap-2 min-[380px]:grid-cols-2 sm:grid-cols-4" aria-label="Delivery stages">
            {TRACKING_STAGES.map(({ key, label, icon: Icon }, idx) => {
              const completed = stageIdx > idx || (isDelivered && idx === 3);
              const active = stageIdx === idx && !isDelivered;
              return (
                <li
                  key={key}
                  aria-current={active ? "step" : undefined}
                  className={cn(
                    "flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-semibold leading-tight transition-colors",
                    completed
                      ? "border-mint-border bg-mint/60 text-brand"
                      : active
                        ? "border-brand bg-mint text-brand"
                        : "border-border bg-surface-muted/40 text-muted",
                  )}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0" />
                  <span>{label}</span>
                </li>
              );
            })}
          </ol>

          <div className="space-y-1">
            <div className="flex items-center justify-between text-[11px] text-muted">
              <span>
                {isDelivered
                  ? "Order arrived at destination — live tracking complete."
                  : tracking.status === "OUT_FOR_DELIVERY"
                    ? "Simulated rider is progressing along the route."
                    : "Rider will depart once the kitchen finishes preparing your order."}
              </span>
              <span className="font-mono font-semibold text-ink tabular-nums">{pct}%</span>
            </div>
            <div
              className="h-1.5 w-full overflow-hidden rounded-full bg-surface-muted"
              role="progressbar"
              aria-valuenow={pct}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label="Route progress"
            >
              <div
                className="h-full rounded-full bg-brand transition-all duration-500"
                style={{ width: `${pct}%` }}
              />
            </div>
          </div>
        </div>
      )}

      {/* Interactive Leaflet / OpenStreetMap view */}
      <DynamicDeliveryMap tracking={tracking} />

      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-sm bg-charcoal" /> Restaurant
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-amber border border-charcoal" /> Rider (simulated)
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-brand" /> Destination
          </span>
        </div>
        <span>Simulated route playback — no live rider GPS connected.</span>
      </div>
    </section>
  );
}
