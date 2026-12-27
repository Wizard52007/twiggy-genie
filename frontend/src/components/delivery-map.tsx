"use client";

import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Crosshair } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { MapContainer, Marker, Polyline, Popup, TileLayer, useMap } from "react-leaflet";
import { splitRouteAtProgress, type LatLngTuple } from "@/lib/route-geometry";
import type { OrderTrackingResponse } from "@/lib/types";

function makeRestaurantIcon() {
  return L.divIcon({
    className: "twiggy-map-icon",
    iconSize: [34, 34],
    iconAnchor: [17, 17],
    popupAnchor: [0, -18],
    html: `<div style="width:34px;height:34px;border-radius:12px;background:#171A21;border:2.5px solid #FFFFFF;display:flex;align-items:center;justify-content:center;box-shadow:0 4px 12px rgba(23,26,33,0.28);color:#FFFFFF;">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/><path d="M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7"/></svg>
    </div>`,
  });
}

function makeCustomerIcon() {
  return L.divIcon({
    className: "twiggy-map-icon",
    iconSize: [34, 34],
    iconAnchor: [17, 17],
    popupAnchor: [0, -18],
    html: `<div style="width:34px;height:34px;border-radius:9999px;background:#2E9D68;border:2.5px solid #FFFFFF;display:flex;align-items:center;justify-content:center;box-shadow:0 4px 12px rgba(46,157,104,0.35);color:#FFFFFF;">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>
    </div>`,
  });
}

function makeRiderIcon(active: boolean) {
  const pulseClass = active ? " twiggy-rider-pulse" : "";
  return L.divIcon({
    className: "twiggy-map-icon",
    iconSize: [38, 38],
    iconAnchor: [19, 19],
    popupAnchor: [0, -20],
    html: `<div class="${pulseClass.trim()}" style="width:38px;height:38px;border-radius:9999px;background:#F5A34A;border:3px solid #171A21;display:flex;align-items:center;justify-content:center;box-shadow:0 4px 12px rgba(23,26,33,0.28);color:#171A21;">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="18.5" cy="17.5" r="3.5"/><circle cx="5.5" cy="17.5" r="3.5"/><circle cx="15" cy="5" r="1"/><path d="M12 17.5V14l-3-3 4-3 2 3h2"/></svg>
    </div>`,
  });
}

function RouteBoundsController({
  points,
  fitTrigger,
}: {
  points: LatLngTuple[];
  fitTrigger: number;
}) {
  const map = useMap();
  const fittedRef = useRef(false);

  useEffect(() => {
    if (points.length === 0) return;
    if (fittedRef.current && fitTrigger === 0) return;
    const bounds = L.latLngBounds(points);
    if (bounds.isValid()) {
      map.fitBounds(bounds, {
        paddingTopLeft: [46, 54],
        paddingBottomRight: [46, 46],
        maxZoom: 16,
      });
      fittedRef.current = true;
    }
  }, [map, points, fitTrigger]);

  return null;
}

export function DeliveryMap({ tracking }: { tracking: OrderTrackingResponse }) {
  const [fitTrigger, setFitTrigger] = useState(0);

  const routePoints = useMemo<LatLngTuple[]>(() => {
    if (tracking.route.points.length >= 2) {
      return tracking.route.points;
    }
    return [
      [tracking.restaurant.lat, tracking.restaurant.lng],
      [tracking.destination.lat, tracking.destination.lng],
    ];
  }, [tracking.route.points, tracking.restaurant.lat, tracking.restaurant.lng, tracking.destination.lat, tracking.destination.lng]);

  const isTerminal = tracking.status === "DELIVERED" || tracking.status === "CANCELLED";
  const isMoving = tracking.status === "OUT_FOR_DELIVERY";

  // Smooth continuous client-side interpolation toward the authoritative server progress.
  // Halts immediately when DELIVERED or CANCELLED or when user prefers reduced motion.
  const [displayProgress, setDisplayProgress] = useState(tracking.progress);
  const currentRef = useRef(tracking.progress);

  useEffect(() => {
    const target = tracking.progress;
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    if (isTerminal || !isMoving || prefersReduced || Math.abs(target - currentRef.current) < 1e-4) {
      currentRef.current = target;
      const timer = window.setTimeout(() => setDisplayProgress(target), 0);
      return () => window.clearTimeout(timer);
    }

    const startVal = currentRef.current;
    const delta = target - startVal;
    const durationMs = 1400;
    const startTs = performance.now();
    let rafId = 0;

    const tick = (now: number) => {
      const t = Math.min(1, (now - startTs) / durationMs);
      const eased = 1 - (1 - t) ** 3;
      const next = startVal + delta * eased;
      currentRef.current = next;
      setDisplayProgress(next);
      if (t < 1) {
        rafId = window.requestAnimationFrame(tick);
      }
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [tracking.progress, isMoving, isTerminal]);

  const { traveled, remaining, rider } = useMemo(
    () => splitRouteAtProgress(routePoints, displayProgress),
    [routePoints, displayProgress],
  );

  const restaurantPos: LatLngTuple = [tracking.restaurant.lat, tracking.restaurant.lng];
  const destinationPos: LatLngTuple = [tracking.destination.lat, tracking.destination.lng];
  const restaurantIcon = useMemo(() => makeRestaurantIcon(), []);
  const customerIcon = useMemo(() => makeCustomerIcon(), []);
  const riderIcon = useMemo(() => makeRiderIcon(isMoving), [isMoving]);

  const center: LatLngTuple = [
    (restaurantPos[0] + destinationPos[0]) / 2,
    (restaurantPos[1] + destinationPos[1]) / 2,
  ];

  return (
    <div>
      <div className="relative overflow-hidden rounded-2xl border border-border bg-surface-muted">
      <MapContainer
        center={center}
        zoom={13}
        scrollWheelZoom={false}
        className="twiggy-leaflet-container h-[270px] w-full sm:h-[330px] lg:h-[370px]"
        aria-label={`Simulated delivery map for order ${tracking.order_id}`}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <RouteBoundsController points={routePoints} fitTrigger={fitTrigger} />

        {/* Remaining path */}
        {remaining.length >= 2 && (
          <Polyline
            positions={remaining}
            pathOptions={{
              color: "#717784",
              weight: 4,
              opacity: 0.72,
              dashArray: "7 8",
            }}
          />
        )}

        {/* Traveled path */}
        {traveled.length >= 2 && (
          <Polyline
            positions={traveled}
            pathOptions={{
              color: "#2E9D68",
              weight: 5,
              opacity: 0.95,
            }}
          />
        )}

        <Marker position={restaurantPos} icon={restaurantIcon}>
          <Popup>
            <div className="text-xs">
              <p className="font-bold">{tracking.restaurant.name || "Restaurant"}</p>
              <p className="text-slate-600">{tracking.restaurant.city}</p>
            </div>
          </Popup>
        </Marker>

        <Marker position={destinationPos} icon={customerIcon}>
          <Popup>
            <div className="text-xs">
              <p className="font-bold">{tracking.destination.label || "Customer destination"}</p>
              <p className="text-slate-600">
                {[tracking.destination.line1, tracking.destination.city].filter(Boolean).join(", ")}
              </p>
            </div>
          </Popup>
        </Marker>

        <Marker position={rider} icon={riderIcon}>
          <Popup>
            <div className="text-xs">
              <p className="font-bold">Simulated Delivery Rider</p>
              <p className="text-slate-600">
                Progress: {Math.round(displayProgress * 100)}%
                {tracking.status === "DELIVERED" ? " (Delivered)" : ""}
                {tracking.status === "CANCELLED" ? " (Stopped — cancelled)" : ""}
              </p>
            </div>
          </Popup>
        </Marker>
      </MapContainer>
      </div>

      <button
        type="button"
        onClick={() => setFitTrigger((v) => v + 1)}
        aria-label="Fit entire delivery route"
        className="mt-2 inline-flex items-center gap-1 rounded-xl border border-border bg-surface px-2.5 py-1 text-[11px] font-semibold text-ink shadow-xs transition-colors hover:bg-surface-muted"
      >
        <Crosshair className="h-3.5 w-3.5 text-brand" />
        Fit route
      </button>
    </div>
  );
}
