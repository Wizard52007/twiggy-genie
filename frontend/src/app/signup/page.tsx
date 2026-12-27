"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { AlertCircle, Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { useAuth } from "@/components/auth-provider";
import { AuthShell } from "@/components/auth-shell";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiClientError } from "@/lib/api-client";
import type { Diet } from "@/lib/types";
import { cn, COMMON_ALLERGENS, DIET_LABELS, SUPPORTED_CITIES } from "@/lib/utils";

const signupSchema = z.object({
  display_name: z.string().trim().min(1, "Enter your name.").max(80),
  email: z.string().trim().email("Enter a valid email address."),
  password: z.string().min(8, "Password must be at least 8 characters.").max(128),
  city: z.enum(SUPPORTED_CITIES),
  diet: z.enum(["veg", "jain", "eggetarian", "nonveg"]),
  budget: z
    .string()
    .optional()
    .refine(
      (v) => !v || v.trim() === "" || (Number(v) > 0 && Number.isInteger(Number(v))),
      "Budget must be a whole positive INR amount.",
    ),
});

type SignupFormValues = z.infer<typeof signupSchema>;

export default function SignupPage() {
  const { signup } = useAuth();
  const router = useRouter();
  const [selectedAllergens, setSelectedAllergens] = useState<string[]>([]);
  const [activeDiet, setActiveDiet] = useState<Diet>("veg");
  const [formError, setFormError] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<SignupFormValues>({
    resolver: zodResolver(signupSchema),
    defaultValues: {
      display_name: "",
      email: "",
      password: "",
      city: "Bengaluru",
      diet: "veg",
      budget: "",
    },
  });

  const toggleAllergen = (alg: string) => {
    setSelectedAllergens((prev) =>
      prev.includes(alg) ? prev.filter((item) => item !== alg) : [...prev, alg],
    );
  };

  const onSubmit = async (values: SignupFormValues) => {
    setFormError(null);
    try {
      const budgetNum =
        values.budget && values.budget.trim() !== "" ? Number(values.budget.trim()) : null;
      await signup({
        display_name: values.display_name,
        email: values.email,
        password: values.password,
        city: values.city,
        diet: values.diet as Diet,
        allergens: selectedAllergens,
        budget: budgetNum,
      });
      router.replace("/");
    } catch (err) {
      setFormError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to create your account. Please try again.",
      );
    }
  };

  return (
    <AuthShell
      title="Create your account"
      subtitle="Set your diet, allergens, city, and budget so Genie protects every order automatically."
    >
      {formError && (
        <div
          role="alert"
          className="mb-4 flex items-start gap-2 rounded-xl border border-danger/30 bg-danger-soft p-3 text-xs font-medium text-danger"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{formError}</span>
        </div>
      )}

      <form onSubmit={handleSubmit(onSubmit)} className="space-y-3.5" noValidate>
        <div className="space-y-1">
          <label htmlFor="signup-name" className="text-xs font-semibold text-ink">
            Display name
          </label>
          <Input id="signup-name" placeholder="Aarav Sharma" {...register("display_name")} />
          {errors.display_name && (
            <p className="text-xs text-danger">{errors.display_name.message}</p>
          )}
        </div>

        <div className="space-y-1">
          <label htmlFor="signup-email" className="text-xs font-semibold text-ink">
            Email address
          </label>
          <Input id="signup-email" type="email" autoComplete="email" placeholder="you@example.com" {...register("email")} />
          {errors.email && <p className="text-xs text-danger">{errors.email.message}</p>}
        </div>

        <div className="space-y-1">
          <label htmlFor="signup-password" className="text-xs font-semibold text-ink">
            Password (min 8 characters)
          </label>
          <Input id="signup-password" type="password" autoComplete="new-password" placeholder="At least 8 characters" {...register("password")} />
          {errors.password && <p className="text-xs text-danger">{errors.password.message}</p>}
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <label htmlFor="signup-city" className="text-xs font-semibold text-ink">
              City
            </label>
            <select
              id="signup-city"
              className="flex h-10 w-full rounded-xl border border-border bg-surface px-3 text-sm text-ink focus-visible:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/20"
              {...register("city")}
            >
              {SUPPORTED_CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label htmlFor="signup-budget" className="text-xs font-semibold text-ink">
              Max budget (INR, optional)
            </label>
            <Input
              id="signup-budget"
              type="number"
              min={1}
              step={1}
              placeholder="e.g. 500"
              {...register("budget")}
            />
            {errors.budget && <p className="text-xs text-danger">{errors.budget.message}</p>}
          </div>
        </div>

        <fieldset className="space-y-1.5">
          <legend className="text-xs font-semibold text-ink">Dietary preference</legend>
          <div className="grid grid-cols-2 gap-2">
            {(["veg", "jain", "eggetarian", "nonveg"] as const).map((diet) => (
              <button
                key={diet}
                type="button"
                onClick={() => {
                  setActiveDiet(diet);
                  setValue("diet", diet);
                }}
                aria-pressed={activeDiet === diet}
                className={cn(
                  "rounded-xl border px-3 py-2 text-xs font-semibold transition-colors",
                  activeDiet === diet
                    ? "border-brand bg-mint text-brand"
                    : "border-border bg-surface text-muted hover:text-ink",
                )}
              >
                {DIET_LABELS[diet]}
              </button>
            ))}
          </div>
        </fieldset>

        <fieldset className="space-y-1.5">
          <legend className="text-xs font-semibold text-ink">
            Allergens to exclude (optional)
          </legend>
          <div className="flex flex-wrap gap-1.5">
            {COMMON_ALLERGENS.map((alg) => {
              const active = selectedAllergens.includes(alg);
              return (
                <button
                  key={alg}
                  type="button"
                  onClick={() => toggleAllergen(alg)}
                  aria-pressed={active}
                  className={cn(
                    "rounded-full border px-2.5 py-1 text-[11px] font-semibold capitalize transition-colors",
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

        <Button type="submit" className="w-full h-11 mt-2" disabled={isSubmitting}>
          {isSubmitting ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" /> Creating account…
            </>
          ) : (
            "Create account"
          )}
        </Button>
      </form>

      <p className="mt-5 text-center text-xs text-muted">
        Already have an account?{" "}
        <Link href="/login" className="font-semibold text-brand hover:underline">
          Sign in
        </Link>
      </p>
    </AuthShell>
  );
}
