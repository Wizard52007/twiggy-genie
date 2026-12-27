/**
 * Illustrative cuisine-specific fallback photography stored locally under `public/images/`.
 *
 * Transparency note (§5.F): The supplied dataset contains no restaurant-specific
 * photographs. These studio-lit images represent cuisine categories only and are
 * explicitly labeled as illustrative in the UI.
 */

const CUISINE_IMAGE_MAP: Record<string, string> = {
  "south indian": "/images/cuisines/south-indian.jpg",
  "north indian": "/images/cuisines/north-indian.jpg",
  "street food": "/images/cuisines/street-food.jpg",
  chinese: "/images/cuisines/chinese.jpg",
  biryani: "/images/cuisines/biryani.jpg",
  desserts: "/images/cuisines/desserts.jpg",
  healthy: "/images/cuisines/healthy.jpg",
  seafood: "/images/cuisines/seafood.jpg",
};

export const FALLBACK_CUISINE_IMAGE = "/images/cuisines/north-indian.jpg";
export const AUTH_HERO_IMAGE = "/images/auth-hero.jpg";

export function getCuisineImage(cuisine: string | null | undefined): string {
  if (!cuisine) return FALLBACK_CUISINE_IMAGE;
  return CUISINE_IMAGE_MAP[cuisine.trim().toLowerCase()] ?? FALLBACK_CUISINE_IMAGE;
}
