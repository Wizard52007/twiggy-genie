"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import {
  Compass,
  LogOut,
  Menu,
  Package,
  ShoppingBag,
  Sparkles,
  User as UserIcon,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api-client";
import { cn, DIET_LABELS } from "@/lib/utils";
import { useAuth } from "./auth-provider";
import { BrandMark } from "./brand-mark";
import { CartPanel } from "./cart-drawer";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";

const NAV_ITEMS = [
  { href: "/", label: "Genie", icon: Sparkles },
  { href: "/explore", label: "Explore", icon: Compass },
  { href: "/orders", label: "Orders", icon: Package },
  { href: "/profile", label: "Profile", icon: UserIcon },
] as const;

export function AppShell({
  children,
  fullHeight = false,
  cartOpen: externalCartOpen,
  onCartOpenChange,
}: {
  children: React.ReactNode;
  fullHeight?: boolean;
  cartOpen?: boolean;
  onCartOpenChange?: (open: boolean) => void;
}) {
  const pathname = usePathname();
  const { user, logout } = useAuth();
  const [internalCartOpen, setInternalCartOpen] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const isCartOpen = externalCartOpen ?? internalCartOpen;
  const setCartOpen = onCartOpenChange ?? setInternalCartOpen;

  const cartQuery = useQuery({
    queryKey: ["cart"],
    queryFn: ({ signal }) => api.cart.get(signal),
    enabled: Boolean(user),
  });

  const itemCount =
    cartQuery.data?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0;

  return (
    <div
      className={cn(
        "flex flex-col bg-background",
        fullHeight ? "h-screen overflow-hidden" : "min-h-screen",
      )}
    >
      <header className="sticky top-0 z-40 shrink-0 border-b border-border bg-surface/90 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-6">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-border text-ink hover:bg-surface-muted md:hidden"
              aria-label="Open navigation menu"
            >
              <Menu className="h-4.5 w-4.5" />
            </button>
            <Link href="/" className="shrink-0">
              <BrandMark />
            </Link>
          </div>

          <nav aria-label="Primary" className="hidden md:flex items-center gap-1 rounded-2xl bg-surface-muted p-1">
            {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
              const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
              return (
                <Link
                  key={href}
                  href={href}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-sm font-semibold transition-all",
                    active
                      ? "bg-surface text-ink shadow-xs"
                      : "text-muted hover:text-ink",
                  )}
                >
                  <Icon className={cn("h-4 w-4", active && "text-brand")} />
                  {label}
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center gap-2 shrink-0">
            {user && (
              <Link
                href="/profile"
                className="hidden lg:inline-flex items-center gap-1.5 rounded-full border border-mint-border bg-mint px-3 py-1 text-xs font-semibold text-brand hover:bg-mint/75 transition-colors"
                title="View dietary & budget profile"
              >
                <span>{DIET_LABELS[user.profile.diet] ?? user.profile.diet}</span>
                <span aria-hidden="true">·</span>
                <span>{user.profile.city}</span>
              </Link>
            )}

            <Button
              variant="dark"
              size="sm"
              onClick={() => setCartOpen(true)}
              className="relative h-9 px-3"
              aria-label={`Open cart (${itemCount} items)`}
            >
              <ShoppingBag className="h-4 w-4" />
              <span className="hidden sm:inline">Cart</span>
              {itemCount > 0 && (
                <Badge variant="amber" className="ml-0.5 px-1.5 py-0 text-[10.5px] tabular-nums">
                  {itemCount}
                </Badge>
              )}
            </Button>

            <Button
              variant="ghost"
              size="icon"
              onClick={() => void logout()}
              className="hidden sm:inline-flex text-muted hover:text-ink"
              title="Sign out"
              aria-label="Sign out"
            >
              <LogOut className="h-4 w-4" />
            </Button>
          </div>
        </div>
      </header>

      <main className={cn("flex-1 min-h-0", fullHeight && "overflow-hidden")}>{children}</main>

      {/* Slide-over Cart Sheet */}
      <DialogPrimitive.Root open={isCartOpen} onOpenChange={setCartOpen}>
        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-charcoal/40 backdrop-blur-[2px]" />
          <DialogPrimitive.Content
            aria-label="Shopping cart"
            className="fixed inset-y-0 right-0 z-50 flex w-full max-w-md flex-col border-l border-border bg-surface p-5 shadow-float focus:outline-none"
          >
            <div className="mb-4 flex items-center justify-between">
              <DialogPrimitive.Title className="text-lg font-bold tracking-tight text-ink">
                Your Cart
              </DialogPrimitive.Title>
              <DialogPrimitive.Close
                aria-label="Close cart"
                className="rounded-lg p-1.5 text-muted hover:bg-surface-muted hover:text-ink"
              >
                <X className="h-4.5 w-4.5" />
              </DialogPrimitive.Close>
            </div>
            <div className="flex-1 min-h-0 overflow-y-auto">
              <CartPanel onClose={() => setCartOpen(false)} />
            </div>
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>
      </DialogPrimitive.Root>

      {/* Mobile Navigation Drawer */}
      <DialogPrimitive.Root open={mobileMenuOpen} onOpenChange={setMobileMenuOpen}>
        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-charcoal/40 backdrop-blur-[2px] md:hidden" />
          <DialogPrimitive.Content
            aria-label="Mobile navigation"
            className="fixed inset-y-0 left-0 z-50 flex w-[280px] flex-col border-r border-border bg-surface p-5 shadow-float focus:outline-none md:hidden"
          >
            <div className="mb-6 flex items-center justify-between">
              <DialogPrimitive.Title className="sr-only">Navigation</DialogPrimitive.Title>
              <BrandMark />
              <DialogPrimitive.Close
                aria-label="Close menu"
                className="rounded-lg p-1.5 text-muted hover:bg-surface-muted"
              >
                <X className="h-4.5 w-4.5" />
              </DialogPrimitive.Close>
            </div>
            <nav className="flex flex-col gap-1">
              {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
                const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
                return (
                  <Link
                    key={href}
                    href={href}
                    onClick={() => setMobileMenuOpen(false)}
                    className={cn(
                      "flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-semibold transition-colors",
                      active ? "bg-mint text-brand" : "text-ink hover:bg-surface-muted",
                    )}
                  >
                    <Icon className="h-4.5 w-4.5" />
                    {label}
                  </Link>
                );
              })}
            </nav>
            {user && (
              <div className="mt-auto space-y-3 border-t border-border pt-4">
                <div className="text-xs">
                  <p className="font-semibold text-ink truncate">{user.display_name}</p>
                  <p className="text-muted truncate">{user.email ?? "Isolated eval profile"}</p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    <Badge variant="mint">{DIET_LABELS[user.profile.diet] ?? user.profile.diet}</Badge>
                    <Badge variant="neutral">{user.profile.city}</Badge>
                  </div>
                </div>
                <Button
                  variant="outline"
                  className="w-full"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    void logout();
                  }}
                >
                  <LogOut className="h-4 w-4" /> Sign out
                </Button>
              </div>
            )}
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>
      </DialogPrimitive.Root>
    </div>
  );
}
