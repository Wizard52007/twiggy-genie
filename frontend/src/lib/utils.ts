import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatINR(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") {
    return "₹0.00";
  }
  const num = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(num)) {
    return `₹${value}`;
  }
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(num);
}

export function formatCompactINR(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "₹0";
  const num = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(num)) return `₹${value}`;
  const isWhole = Math.abs(num - Math.round(num)) < 0.001;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: isWhole ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(num);
}

export function formatSpiceLabel(level: number): string {
  if (level <= 0) return "No spice";
  if (level === 1) return "Very mild";
  if (level === 2) return "Mild";
  if (level === 3) return "Medium";
  if (level === 4) return "Spicy";
  return "Fiery";
}

export function formatPriceBand(band: number): string {
  const clamped = Math.max(1, Math.min(4, Math.round(band)));
  return "₹".repeat(clamped);
}

export function formatRelativeTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const diffMs = Date.now() - date.getTime();
  const diffMins = Math.floor(diffMs / 60000);
  if (diffMins < 1) return "Just now";
  if (diffMins < 60) return `${diffMins}m ago`;
  const diffHrs = Math.floor(diffMins / 60);
  if (diffHrs < 24) return `${diffHrs}h ago`;
  const diffDays = Math.floor(diffHrs / 24);
  if (diffDays < 7) return `${diffDays}d ago`;
  return date.toLocaleDateString("en-IN", { month: "short", day: "numeric" });
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatAddress(addr: Record<string, unknown> | null | undefined): string {
  if (!addr) return "Default saved address";
  const parts = [addr.label, addr.line1, addr.city]
    .map((p) => (typeof p === "string" ? p.trim() : ""))
    .filter(Boolean);
  return parts.length > 0 ? parts.join(" · ") : "Default saved address";
}

export const SUPPORTED_CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Pune",
  "Chennai",
] as const;

export const SUPPORTED_CUISINES = [
  "South Indian",
  "North Indian",
  "Street Food",
  "Chinese",
  "Biryani",
  "Desserts",
  "Healthy",
  "Seafood",
] as const;

export const COMMON_ALLERGENS = [
  "peanut",
  "dairy",
  "soy",
  "egg",
  "gluten",
  "shellfish",
  "tree_nut",
] as const;

export const DIET_LABELS: Record<string, string> = {
  veg: "Vegetarian",
  jain: "Jain",
  eggetarian: "Eggetarian",
  nonveg: "Non-Veg",
};

const FRIENDLY_TOOL_NAMES: Record<string, { label: string; active: string }> = {
  search_restaurants: { label: "Searched restaurants", active: "Searching restaurants" },
  get_menu: { label: "Retrieved menu", active: "Retrieving menu" },
  add_to_cart: { label: "Updated cart", active: "Updating cart" },
  view_cart: { label: "Reviewed cart & bill", active: "Calculating bill" },
  preview_order: { label: "Prepared order preview", active: "Preparing preview" },
  place_order: { label: "Placed order", active: "Placing order" },
  track_order: { label: "Checked order status", active: "Checking order status" },
  cancel_order: { label: "Cancelled order", active: "Cancelling order" },
};

export function getFriendlyToolLabel(toolName: string, ok: boolean, errorCode?: string | null): string {
  const entry = FRIENDLY_TOOL_NAMES[toolName];
  if (!entry) return ok ? toolName.replaceAll("_", " ") : `Blocked ${toolName.replaceAll("_", " ")}`;
  if (!ok) {
    if (errorCode === "DIET_VIOLATION" || errorCode === "ALLERGEN_VIOLATION") {
      return `Dietary / allergen check blocked (${entry.label})`;
    }
    if (errorCode === "BUDGET_EXCEEDED") return "Budget check exceeded";
    if (errorCode === "CONFIRMATION_REQUIRED" || errorCode === "HIGH_VALUE_CONFIRM_REQUIRED") {
      return "Waiting for explicit confirmation";
    }
    return `${entry.label} failed`;
  }
  return entry.label;
}

export function stripSecretFields<T>(value: T): T {
  const redacted = new Set(["confirmation_token", "authorization", "token", "password"]);
  if (Array.isArray(value)) {
    return value.map((item) => stripSecretFields(item)) as unknown as T;
  }
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      if (redacted.has(k.toLowerCase())) continue;
      out[k] = stripSecretFields(v);
    }
    return out as T;
  }
  return value;
}
