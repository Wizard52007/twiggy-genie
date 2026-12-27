"use client";

import { AlertTriangle, Check, Flame, Leaf, Loader2, Plus, ShieldAlert } from "lucide-react";
import type { DishOut, VegType } from "@/lib/types";
import { cn, formatINR, formatSpiceLabel } from "@/lib/utils";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";

export function VegIndicator({ vegType }: { vegType: VegType }) {
  const color =
    vegType === "veg"
      ? "border-brand text-brand"
      : vegType === "egg"
        ? "border-amber text-amber"
        : "border-danger text-danger";
  const dot = vegType === "veg" ? "bg-brand" : vegType === "egg" ? "bg-amber" : "bg-danger";
  const label =
    vegType === "veg" ? "Vegetarian" : vegType === "egg" ? "Contains egg" : "Non-vegetarian";

  return (
    <span
      className={cn(
        "inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-[4px] border-[1.5px]",
        color,
      )}
      title={label}
      aria-label={label}
    >
      <span className={cn("h-2 w-2 rounded-full", dot)} />
    </span>
  );
}

export function DishCard({
  dish,
  onAdd,
  adding = false,
  recentlyAdded = false,
  errorMessage,
}: {
  dish: DishOut;
  onAdd?: (dish: DishOut) => void;
  adding?: boolean;
  recentlyAdded?: boolean;
  errorMessage?: string | null;
}) {
  return (
    <article
      className={cn(
        "flex flex-col gap-3 rounded-2xl border bg-surface p-4 transition-all duration-150 shadow-[var(--shadow-card)]",
        dish.eligible_for_user
          ? "border-border hover:border-brand/35"
          : "border-danger/25 bg-danger-soft/20",
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex items-center gap-2">
            <VegIndicator vegType={dish.veg_type} />
            <h4 className="truncate text-[14.5px] font-bold tracking-tight text-ink">
              {dish.name}
            </h4>
          </div>
          <p className="text-[11px] font-mono text-muted">
            {dish.id} · {dish.prep_minutes} min prep · ★ {Number(dish.rating).toFixed(1)}
          </p>
        </div>

        <div className="text-right shrink-0">
          <p className="text-[15px] font-bold text-ink tabular-nums">{formatINR(dish.price_inr)}</p>
          <p className="text-[11px] text-muted tabular-nums">
            ~{formatINR(dish.estimated_single_item_payable_inr)} est. payable
          </p>
        </div>
      </div>

      {/* Metadata pills: Jain, Spice 0-5, Allergens */}
      <div className="flex flex-wrap items-center gap-1.5">
        {dish.jain_friendly && (
          <Badge variant="mint">
            <Leaf className="h-3 w-3" /> Jain
          </Badge>
        )}
        <Badge variant={dish.spice_level >= 4 ? "amber" : "neutral"}>
          <Flame className={cn("h-3 w-3", dish.spice_level >= 4 ? "text-[#c46e0b]" : "text-muted")} />
          {formatSpiceLabel(dish.spice_level)} ({dish.spice_level}/5)
        </Badge>
        {dish.allergens.length > 0 ? (
          dish.allergens.map((alg) => {
            const isConflict = dish.allergen_conflicts.includes(alg);
            return (
              <Badge key={alg} variant={isConflict ? "danger" : "outline"}>
                {isConflict && <AlertTriangle className="h-3 w-3" />}
                {alg.replaceAll("_", " ")}
              </Badge>
            );
          })
        ) : (
          <Badge variant="outline">No listed allergens</Badge>
        )}
      </div>

      {!dish.eligible_for_user && dish.blocked_reasons.length > 0 && (
        <div className="flex items-start gap-2 rounded-xl border border-danger/25 bg-danger-soft px-3 py-2 text-xs text-danger">
          <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{dish.blocked_reasons.join(" · ")}</span>
        </div>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="rounded-xl border border-danger/30 bg-danger-soft px-3 py-2 text-xs font-medium text-danger"
        >
          {errorMessage}
        </div>
      )}

      <div className="mt-auto flex items-center justify-between gap-2 pt-1">
        <span className="text-[11px] text-muted truncate">
          {dish.restaurant_name}
          {!dish.restaurant_is_open ? " (Closed)" : ""}
        </span>
        {onAdd && (
          <Button
            size="sm"
            variant={recentlyAdded ? "mint" : dish.eligible_for_user && dish.restaurant_is_open ? "default" : "outline"}
            disabled={adding || !dish.restaurant_is_open}
            onClick={() => onAdd(dish)}
            aria-label={`Add ${dish.name} to cart`}
          >
            {adding ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> Adding
              </>
            ) : recentlyAdded ? (
              <>
                <Check className="h-3.5 w-3.5" /> Added
              </>
            ) : (
              <>
                <Plus className="h-3.5 w-3.5" /> Add
              </>
            )}
          </Button>
        )}
      </div>
    </article>
  );
}
