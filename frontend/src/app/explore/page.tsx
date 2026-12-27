"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Search, SlidersHorizontal } from "lucide-react";
import { useState } from "react";
import { AppShell } from "@/components/app-shell";
import { AuthGuard } from "@/components/auth-guard";
import { useAuth } from "@/components/auth-provider";
import { DishCard } from "@/components/dish-card";
import { RestaurantCard } from "@/components/restaurant-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api, ApiClientError } from "@/lib/api-client";
import type { DishOut, RestaurantOut } from "@/lib/types";
import { cn, SUPPORTED_CITIES, SUPPORTED_CUISINES } from "@/lib/utils";

function ExploreContent({ onOpenCart }: { onOpenCart: () => void }) {
  const { user, markSessionExpired } = useAuth();
  const queryClient = useQueryClient();

  const [city, setCity] = useState<string>(user?.profile.city || "Bengaluru");
  const [cuisine, setCuisine] = useState<string>("");
  const [query, setQuery] = useState("");
  const [openOnly, setOpenOnly] = useState(true);
  const [safeOnly, setSafeOnly] = useState(true);
  const [selectedRestaurant, setSelectedRestaurant] = useState<RestaurantOut | null>(null);
  const [addingDishId, setAddingDishId] = useState<string | null>(null);
  const [addedDishId, setAddedDishId] = useState<string | null>(null);
  const [dishErrors, setDishErrors] = useState<Record<string, string>>({});
  const [replacePromptDish, setReplacePromptDish] = useState<DishOut | null>(null);

  const restaurantsQuery = useQuery({
    queryKey: ["restaurants", city, cuisine, query, openOnly],
    queryFn: ({ signal }) =>
      api.catalog.searchRestaurants(
        {
          city: city || undefined,
          cuisine: cuisine || undefined,
          query: query.trim() || undefined,
          open_only: openOnly,
          limit: 60,
        },
        signal,
      ),
  });

  const menuQuery = useQuery({
    queryKey: ["menu", selectedRestaurant?.id, safeOnly],
    queryFn: ({ signal }) =>
      api.catalog.getMenu(selectedRestaurant!.id, { safe_for_user: safeOnly }, signal),
    enabled: Boolean(selectedRestaurant),
  });

  const addMutation = useMutation({
    mutationFn: ({ dish, replace }: { dish: DishOut; replace: boolean }) =>
      api.cart.addItem({
        dish_id: dish.id,
        quantity: 1,
        replace_cart_if_different_restaurant: replace,
      }),
    onMutate: ({ dish }) => {
      setAddingDishId(dish.id);
      setDishErrors((prev) => {
        const next = { ...prev };
        delete next[dish.id];
        return next;
      });
    },
    onSuccess: (updatedCart, { dish }) => {
      queryClient.setQueryData(["cart"], updatedCart);
      setAddingDishId(null);
      setReplacePromptDish(null);
      setAddedDishId(dish.id);
      setTimeout(() => {
        setAddedDishId((curr) => (curr === dish.id ? null : curr));
      }, 1600);
    },
    onError: (err, { dish }) => {
      setAddingDishId(null);
      if (err instanceof ApiClientError && err.status === 401) {
        markSessionExpired();
        return;
      }
      if (err instanceof ApiClientError && err.code === "DIFFERENT_RESTAURANT") {
        setReplacePromptDish(dish);
        return;
      }
      setDishErrors((prev) => ({
        ...prev,
        [dish.id]: err instanceof ApiClientError ? err.message : "Could not add dish.",
      }));
    },
  });

  return (
    <div className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6">
      {/* Header & filters */}
      <div className="mb-6 flex flex-col gap-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-ink">
              Explore restaurants
            </h1>
            <p className="text-sm text-muted">
              Real catalog data filtered by your city, cuisine, availability, and safety profile.
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={onOpenCart}>
            View cart
          </Button>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_180px_auto]">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search restaurant name or cuisine…"
              className="pl-10"
              aria-label="Search restaurants"
            />
          </div>

          <select
            value={city}
            onChange={(e) => {
              setCity(e.target.value);
              setSelectedRestaurant(null);
            }}
            aria-label="Filter by city"
            className="flex h-10 w-full rounded-xl border border-border bg-surface px-3 text-sm text-ink focus-visible:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/20"
          >
            {SUPPORTED_CITIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setOpenOnly((v) => !v)}
            aria-pressed={openOnly}
            className={cn(
              "inline-flex h-10 items-center justify-center gap-1.5 rounded-xl border px-3.5 text-xs font-semibold transition-colors whitespace-nowrap",
              openOnly
                ? "border-mint-border bg-mint text-brand"
                : "border-border bg-surface text-muted hover:text-ink",
            )}
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            {openOnly ? "Open only" : "Showing closed too"}
          </button>
        </div>

        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            onClick={() => setCuisine("")}
            className={cn(
              "rounded-full border px-3 py-1 text-xs font-semibold transition-colors",
              cuisine === ""
                ? "border-charcoal bg-charcoal text-white"
                : "border-border bg-surface text-muted hover:text-ink",
            )}
          >
            All cuisines
          </button>
          {SUPPORTED_CUISINES.map((c) => (
            <button
              key={c}
              type="button"
              onClick={() => setCuisine(c === cuisine ? "" : c)}
              className={cn(
                "rounded-full border px-3 py-1 text-xs font-semibold transition-colors",
                cuisine === c
                  ? "border-brand bg-mint text-brand"
                  : "border-border bg-surface text-muted hover:text-ink",
              )}
            >
              {c}
            </button>
          ))}
        </div>
      </div>

      {/* Replace-cart confirmation banner */}
      {replacePromptDish && (
        <div
          role="alert"
          className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber/45 bg-amber-soft p-4 text-xs text-[#7d4908]"
        >
          <p>
            Your cart contains items from another restaurant. Replace your cart with{" "}
            <strong>{replacePromptDish.name}</strong> from{" "}
            <strong>{replacePromptDish.restaurant_name}</strong>?
          </p>
          <div className="flex gap-2">
            <Button
              size="sm"
              variant="default"
              disabled={addMutation.isPending}
              onClick={() => addMutation.mutate({ dish: replacePromptDish, replace: true })}
            >
              Replace cart
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setReplacePromptDish(null)}>
              Keep existing
            </Button>
          </div>
        </div>
      )}

      {/* Content layout: restaurant grid or split menu view */}
      {selectedRestaurant ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-surface p-4 shadow-[var(--shadow-card)]">
            <div className="flex items-center gap-3 min-w-0">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setSelectedRestaurant(null)}
              >
                <ArrowLeft className="h-3.5 w-3.5" /> Back
              </Button>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="truncate text-lg font-bold text-ink">
                    {selectedRestaurant.name}
                  </h2>
                  <Badge variant={selectedRestaurant.is_open ? "mint" : "danger"}>
                    {selectedRestaurant.is_open ? "Open" : "Closed"}
                  </Badge>
                </div>
                <p className="text-xs text-muted">
                  {selectedRestaurant.cuisine} · {selectedRestaurant.city} ·{" "}
                  {selectedRestaurant.open_hours}
                </p>
              </div>
            </div>

            <button
              type="button"
              onClick={() => setSafeOnly((v) => !v)}
              aria-pressed={safeOnly}
              className={cn(
                "rounded-full border px-3 py-1.5 text-xs font-semibold transition-colors",
                safeOnly
                  ? "border-mint-border bg-mint text-brand"
                  : "border-border bg-surface text-muted hover:text-ink",
              )}
            >
              {safeOnly ? "Showing safe dishes only" : "Showing full menu with policy flags"}
            </button>
          </div>

          {selectedRestaurant.untrusted_description && (
            <p className="rounded-xl border border-border bg-surface-muted/60 px-4 py-2.5 text-xs text-muted">
              <span className="font-semibold text-ink">Venue description (untrusted data): </span>
              {selectedRestaurant.untrusted_description}
            </p>
          )}

          {menuQuery.isLoading ? (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
              {Array.from({ length: 6 }).map((_, idx) => (
                <Skeleton key={idx} className="h-40 w-full" />
              ))}
            </div>
          ) : menuQuery.isError ? (
            <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft p-4 text-sm text-danger">
              Could not load the menu for {selectedRestaurant.name}.
            </div>
          ) : (menuQuery.data?.dishes.length ?? 0) === 0 ? (
            <div className="rounded-2xl border border-border bg-surface p-8 text-center text-sm text-muted">
              No dishes matched your current safety filter at this restaurant. Toggle &quot;Showing
              safe dishes only&quot; to inspect blocked reasons.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
              {menuQuery.data?.dishes.map((dish) => (
                <DishCard
                  key={dish.id}
                  dish={dish}
                  adding={addingDishId === dish.id}
                  recentlyAdded={addedDishId === dish.id}
                  errorMessage={dishErrors[dish.id] ?? null}
                  onAdd={(d) => addMutation.mutate({ dish: d, replace: false })}
                />
              ))}
            </div>
          )}
        </div>
      ) : restaurantsQuery.isLoading ? (
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, idx) => (
            <Skeleton key={idx} className="h-72 w-full rounded-2xl" />
          ))}
        </div>
      ) : restaurantsQuery.isError ? (
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft p-4 text-sm text-danger">
          Could not load restaurants. Make sure the Twiggy backend is running.
        </div>
      ) : (restaurantsQuery.data?.items.length ?? 0) === 0 ? (
        <div className="rounded-2xl border border-border bg-surface p-10 text-center text-sm text-muted">
          No restaurants matched your filters. Try clearing your search or switching cuisines.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {restaurantsQuery.data?.items.map((rest) => (
            <RestaurantCard
              key={rest.id}
              restaurant={rest}
              onSelect={(r) => setSelectedRestaurant(r)}
            />
          ))}
        </div>
      )}
    </div>
  );
}

export default function ExplorePage() {
  const [cartOpen, setCartOpen] = useState(false);

  return (
    <AuthGuard>
      <AppShell cartOpen={cartOpen} onCartOpenChange={setCartOpen}>
        <ExploreContent onOpenCart={() => setCartOpen(true)} />
      </AppShell>
    </AuthGuard>
  );
}
