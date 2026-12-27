"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Loader2, MapPin, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { useState } from "react";
import { AppShell } from "@/components/app-shell";
import { AuthGuard } from "@/components/auth-guard";
import { useAuth } from "@/components/auth-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, ApiClientError } from "@/lib/api-client";
import type { Diet } from "@/lib/types";
import { cn, COMMON_ALLERGENS, DIET_LABELS, SUPPORTED_CITIES } from "@/lib/utils";

function ProfileContent() {
  const { user, updateLocalProfile, markSessionExpired } = useAuth();
  const queryClient = useQueryClient();

  const [diet, setDiet] = useState<Diet>(user?.profile.diet ?? "veg");
  const [city, setCity] = useState<string>(user?.profile.city ?? "Bengaluru");
  const [allergens, setAllergens] = useState<string[]>(user?.profile.allergens ?? []);
  const [budget, setBudget] = useState<string>(
    user?.profile.budget_inr ? String(user.profile.budget_inr) : "",
  );
  const [profileMsg, setProfileMsg] = useState<string | null>(null);
  const [profileErr, setProfileErr] = useState<string | null>(null);

  const [addrLabel, setAddrLabel] = useState("Home");
  const [addrLine, setAddrLine] = useState("");
  const [addrErr, setAddrErr] = useState<string | null>(null);

  const addressesQuery = useQuery({
    queryKey: ["addresses"],
    queryFn: ({ signal }) => api.profile.listAddresses(signal),
    enabled: Boolean(user),
  });

  const saveProfileMutation = useMutation({
    mutationFn: () =>
      api.profile.update({
        diet,
        city,
        allergens,
        budget: budget.trim() ? Number(budget.trim()) : null,
      }),
    onSuccess: (updated) => {
      updateLocalProfile(updated);
      setProfileErr(null);
      setProfileMsg("Profile preferences saved and enforced immediately.");
      void queryClient.invalidateQueries({ queryKey: ["cart"] });
      void queryClient.invalidateQueries({ queryKey: ["menu"] });
    },
    onError: (err) => {
      setProfileMsg(null);
      if (err instanceof ApiClientError && err.status === 401) {
        markSessionExpired();
        return;
      }
      setProfileErr(err instanceof ApiClientError ? err.message : "Could not update profile.");
    },
  });

  const addAddressMutation = useMutation({
    mutationFn: () =>
      api.profile.createAddress({
        label: addrLabel.trim() || "Saved",
        city,
        line1: addrLine.trim(),
        is_default: (addressesQuery.data?.length ?? 0) === 0,
      }),
    onSuccess: () => {
      setAddrLine("");
      setAddrErr(null);
      void queryClient.invalidateQueries({ queryKey: ["addresses"] });
    },
    onError: (err) => {
      setAddrErr(err instanceof ApiClientError ? err.message : "Could not add address.");
    },
  });

  const deleteAddressMutation = useMutation({
    mutationFn: (id: string) => api.profile.deleteAddress(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["addresses"] });
    },
  });

  const toggleAllergen = (alg: string) => {
    setAllergens((prev) =>
      prev.includes(alg) ? prev.filter((a) => a !== alg) : [...prev, alg],
    );
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6 px-4 py-6 sm:px-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink">Profile &amp; Safety Rules</h1>
        <p className="text-sm text-muted">
          Signed in as <strong className="text-ink">{user?.display_name}</strong>
          {user?.email ? ` (${user.email})` : ""}
        </p>
      </div>

      {/* Dietary & Budget Rules */}
      <section className="rounded-2xl border border-border bg-surface p-5 sm:p-6 shadow-[var(--shadow-card)] space-y-5">
        <div className="flex items-center gap-2 border-b border-border pb-3">
          <ShieldCheck className="h-5 w-5 text-brand" />
          <div>
            <h2 className="text-base font-bold text-ink">Server-enforced preferences</h2>
            <p className="text-xs text-muted">
              These guardrails apply across Genie chat, restaurant browsing, cart, and checkout.
            </p>
          </div>
        </div>

        <fieldset className="space-y-2">
          <legend className="text-xs font-semibold text-ink">Diet</legend>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {(["veg", "jain", "eggetarian", "nonveg"] as const).map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDiet(d)}
                aria-pressed={diet === d}
                className={cn(
                  "rounded-xl border px-3 py-2 text-xs font-semibold transition-colors",
                  diet === d
                    ? "border-brand bg-mint text-brand"
                    : "border-border bg-surface text-muted hover:text-ink",
                )}
              >
                {DIET_LABELS[d]}
              </button>
            ))}
          </div>
        </fieldset>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="profile-city" className="text-xs font-semibold text-ink">
              City
            </label>
            <select
              id="profile-city"
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="flex h-10 w-full rounded-xl border border-border bg-surface px-3 text-sm text-ink focus-visible:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/20"
            >
              {SUPPORTED_CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="profile-budget" className="text-xs font-semibold text-ink">
              Max payable budget (INR, optional)
            </label>
            <Input
              id="profile-budget"
              type="number"
              min={1}
              step={1}
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
              placeholder="Leave blank for no cap"
            />
          </div>
        </div>

        <fieldset className="space-y-2">
          <legend className="text-xs font-semibold text-ink">
            Allergens to exclude (checked independently of diet)
          </legend>
          <div className="flex flex-wrap gap-2">
            {COMMON_ALLERGENS.map((alg) => {
              const active = allergens.includes(alg);
              return (
                <button
                  key={alg}
                  type="button"
                  onClick={() => toggleAllergen(alg)}
                  aria-pressed={active}
                  className={cn(
                    "rounded-full border px-3 py-1 text-xs font-semibold capitalize transition-colors",
                    active
                      ? "border-danger/40 bg-danger-soft text-danger"
                      : "border-border bg-surface text-muted hover:text-ink",
                  )}
                >
                  {alg.replaceAll("_", " ")}
                </button>
              );
            })}
          </div>
        </fieldset>

        {profileMsg && (
          <div className="flex items-center gap-2 rounded-xl border border-mint-border bg-mint px-3.5 py-2.5 text-xs font-medium text-brand">
            <Check className="h-4 w-4" /> {profileMsg}
          </div>
        )}
        {profileErr && (
          <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-xs text-danger">
            {profileErr}
          </div>
        )}

        <Button
          onClick={() => saveProfileMutation.mutate()}
          disabled={saveProfileMutation.isPending}
        >
          {saveProfileMutation.isPending ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" /> Saving…
            </>
          ) : (
            "Save preferences"
          )}
        </Button>
      </section>

      {/* Saved Addresses */}
      <section className="rounded-2xl border border-border bg-surface p-5 sm:p-6 shadow-[var(--shadow-card)] space-y-4">
        <div className="flex items-center gap-2 border-b border-border pb-3">
          <MapPin className="h-5 w-5 text-brand" />
          <div>
            <h2 className="text-base font-bold text-ink">Saved delivery addresses</h2>
            <p className="text-xs text-muted">
              Orders can only deliver to saved addresses owned by your account.
            </p>
          </div>
        </div>

        <ul className="space-y-2">
          {addressesQuery.data?.map((addr) => (
            <li
              key={addr.id}
              className="flex items-center justify-between gap-3 rounded-xl border border-border bg-surface-muted/50 px-3.5 py-2.5 text-xs"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-bold text-ink">{addr.label}</span>
                  {addr.is_default && <Badge variant="mint">Default</Badge>}
                </div>
                <p className="text-muted truncate">
                  {addr.line1}, {addr.city}
                </p>
              </div>
              <Button
                variant="ghost"
                size="iconSm"
                aria-label={`Delete address ${addr.label}`}
                onClick={() => deleteAddressMutation.mutate(addr.id)}
              >
                <Trash2 className="h-3.5 w-3.5 text-danger" />
              </Button>
            </li>
          ))}
        </ul>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!addrLine.trim()) {
              setAddrErr("Enter a street address line.");
              return;
            }
            addAddressMutation.mutate();
          }}
          className="grid grid-cols-1 gap-2.5 sm:grid-cols-[120px_1fr_auto]"
        >
          <Input
            value={addrLabel}
            onChange={(e) => setAddrLabel(e.target.value)}
            placeholder="Label"
            aria-label="Address label"
          />
          <Input
            value={addrLine}
            onChange={(e) => setAddrLine(e.target.value)}
            placeholder="Street address, area, landmark"
            aria-label="Street address"
          />
          <Button type="submit" variant="dark" disabled={addAddressMutation.isPending}>
            <Plus className="h-4 w-4" /> Add
          </Button>
        </form>
        {addrErr && <p className="text-xs text-danger">{addrErr}</p>}
      </section>
    </div>
  );
}

export default function ProfilePage() {
  return (
    <AuthGuard>
      <AppShell>
        <ProfileContent />
      </AppShell>
    </AuthGuard>
  );
}
