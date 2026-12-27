import Image from "next/image";
import { ShieldCheck, Sparkles, UtensilsCrossed } from "lucide-react";
import { AUTH_HERO_IMAGE } from "@/lib/cuisine-images";
import { BrandMark } from "./brand-mark";

export function AuthShell({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle: string;
  children: React.ReactNode;
}) {
  return (
    <div className="grid min-h-screen w-full lg:grid-cols-[1.08fr_1fr] bg-background">
      {/* Editorial food hero panel (desktop / laptop) */}
      <aside className="relative hidden lg:flex flex-col justify-between overflow-hidden bg-charcoal p-10 text-white">
        <Image
          src={AUTH_HERO_IMAGE}
          alt="Illustrative spread of Indian dishes including biryani, masala dosa, salad, and chai"
          fill
          priority
          sizes="(min-width: 1024px) 54vw, 100vw"
          className="object-cover opacity-55"
        />
        <div className="absolute inset-0 bg-gradient-to-t from-charcoal via-charcoal/55 to-charcoal/45" />

        <div className="relative z-10">
          <BrandMark inverted />
        </div>

        <div className="relative z-10 max-w-md space-y-6">
          <div className="space-y-3">
            <p className="inline-flex items-center gap-1.5 rounded-full bg-white/12 px-3 py-1 text-xs font-medium text-white backdrop-blur-sm border border-white/15">
              <Sparkles className="h-3.5 w-3.5 text-amber" />
              Your AI-powered food ordering companion
            </p>
            <h1 className="text-4xl font-bold leading-[1.12] tracking-tight">
              Crave naturally.
              <br />
              Order safely.
            </h1>
            <p className="text-[15px] leading-relaxed text-white/80">
              Tell Genie your mood, spice level, diet, and budget. Every allergen check, payable
              bill, and order confirmation is enforced deterministically on the server.
            </p>
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs text-white/85">
            <div className="flex items-start gap-2 rounded-xl bg-white/10 p-3 backdrop-blur-sm border border-white/10">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-[#5dd59b]" />
              <span>Strict diet, allergen & payable-budget enforcement</span>
            </div>
            <div className="flex items-start gap-2 rounded-xl bg-white/10 p-3 backdrop-blur-sm border border-white/10">
              <UtensilsCrossed className="mt-0.5 h-4 w-4 shrink-0 text-amber" />
              <span>120 restaurants &amp; 3,000 dishes across 6 cities</span>
            </div>
          </div>

          <p className="text-[11px] text-white/55">
            Illustrative photography representing Indian cuisine categories, not specific venue
            photographs.
          </p>
        </div>
      </aside>

      {/* Form panel */}
      <main className="flex flex-col items-center justify-center px-5 py-10 sm:px-8">
        <div className="w-full max-w-[440px]">
          <div className="mb-8 flex justify-center lg:hidden">
            <BrandMark />
          </div>
          <div className="rounded-2xl border border-border bg-surface p-6 sm:p-8 shadow-[var(--shadow-card)]">
            <div className="mb-6 space-y-1.5">
              <h2 className="text-2xl font-bold tracking-tight text-ink">{title}</h2>
              <p className="text-sm text-muted">{subtitle}</p>
            </div>
            {children}
          </div>
          <p className="mt-5 text-center text-xs text-muted">
            Sessions are stored in secure HttpOnly cookies — never in localStorage or URLs.
          </p>
        </div>
      </main>
    </div>
  );
}
