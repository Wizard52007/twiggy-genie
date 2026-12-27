"use client";

import { Clock, MapPin, Moon, Star } from "lucide-react";
import Image from "next/image";
import { useState } from "react";
import { FALLBACK_CUISINE_IMAGE, getCuisineImage } from "@/lib/cuisine-images";
import type { RestaurantOut } from "@/lib/types";
import { cn, formatPriceBand } from "@/lib/utils";
import { Badge } from "./ui/badge";

export function RestaurantCard({
  restaurant,
  onSelect,
  selected = false,
  compact = false,
}: {
  restaurant: RestaurantOut;
  onSelect?: (restaurant: RestaurantOut) => void;
  selected?: boolean;
  compact?: boolean;
}) {
  const [imgSrc, setImgSrc] = useState(() => getCuisineImage(restaurant.cuisine));

  return (
    <article
      className={cn(
        "group relative flex flex-col overflow-hidden rounded-2xl border bg-surface transition-all duration-200 shadow-[var(--shadow-card)]",
        selected ? "border-brand ring-2 ring-brand/20" : "border-border hover:border-brand/40",
        onSelect && "cursor-pointer",
      )}
    >
      <button
        type="button"
        onClick={() => onSelect?.(restaurant)}
        className="flex h-full w-full flex-col text-left focus-visible:outline-none"
        aria-pressed={onSelect ? selected : undefined}
      >
        <div className={cn("relative w-full overflow-hidden bg-surface-muted", compact ? "aspect-[16/9]" : "aspect-[16/10]")}>
          <Image
            src={imgSrc}
            alt={`Illustrative ${restaurant.cuisine} cuisine photograph for ${restaurant.name}`}
            fill
            sizes="(max-width: 640px) 100vw, (max-width: 1200px) 50vw, 33vw"
            onError={() => setImgSrc(FALLBACK_CUISINE_IMAGE)}
            className={cn(
              "object-cover transition-transform duration-300 group-hover:scale-[1.03]",
              !restaurant.is_open && "grayscale opacity-75",
            )}
          />
          <div className="absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-black/55 to-transparent" />

          <div className="absolute left-3 top-3 flex flex-wrap gap-1.5">
            <Badge variant={restaurant.is_open ? "mint" : "danger"} className="shadow-sm">
              {restaurant.is_open ? "Open" : "Closed"}
            </Badge>
            {restaurant.is_overnight && (
              <Badge variant="dark" className="shadow-sm">
                <Moon className="h-3 w-3" /> Late night
              </Badge>
            )}
          </div>

          <span className="absolute bottom-2 left-3 rounded-md bg-black/55 px-2 py-0.5 text-[10px] font-medium text-white/90 backdrop-blur-[2px]">
            Illustrative cuisine photo
          </span>

          <div className="absolute bottom-2 right-3 inline-flex items-center gap-1 rounded-lg bg-surface/95 px-2 py-0.5 text-xs font-bold text-ink shadow-sm tabular-nums">
            <Star className="h-3 w-3 fill-amber text-amber" />
            {Number(restaurant.rating).toFixed(1)}
          </div>
        </div>

        <div className="flex flex-1 flex-col gap-2 p-4">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <h3 className="truncate text-[15px] font-bold tracking-tight text-ink">
                {restaurant.name}
              </h3>
              <p className="text-xs font-medium text-muted">
                {restaurant.cuisine} · <span className="font-mono">{restaurant.id}</span>
              </p>
            </div>
            <span
              className="shrink-0 rounded-lg bg-surface-muted px-2 py-0.5 text-xs font-semibold text-ink tabular-nums"
              title={`Price band ${restaurant.price_band}`}
            >
              {formatPriceBand(restaurant.price_band)}
            </span>
          </div>

          {!compact && restaurant.untrusted_description && (
            <p className="line-clamp-2 text-xs leading-relaxed text-muted">
              {restaurant.untrusted_description}
            </p>
          )}

          <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 pt-1 text-xs text-muted">
            <span className="inline-flex items-center gap-1">
              <MapPin className="h-3.5 w-3.5 shrink-0" />
              {restaurant.city}
              {restaurant.distance_km !== null && restaurant.distance_km !== undefined && (
                <span className="tabular-nums">({Number(restaurant.distance_km).toFixed(1)} km)</span>
              )}
            </span>
            {restaurant.eta_estimate_minutes !== null &&
              restaurant.eta_estimate_minutes !== undefined && (
                <span className="inline-flex items-center gap-1 font-medium text-ink tabular-nums">
                  <Clock className="h-3.5 w-3.5 shrink-0 text-brand" />
                  {restaurant.eta_estimate_minutes} min
                </span>
              )}
            <span className="ml-auto text-[11px] tabular-nums">{restaurant.open_hours}</span>
          </div>
        </div>
      </button>
    </article>
  );
}
