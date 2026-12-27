export const SESSION_COOKIE_NAME = "twiggy_session";
export const CSRF_COOKIE_NAME = "twiggy_csrf";
export const PREVIEW_COOKIE_NAME = "twiggy_confirm_ctx";
export const CSRF_HEADER_NAME = "x-csrf-token";

export function getBackendBaseUrl(): string {
  const raw = process.env.BACKEND_API_URL || "http://127.0.0.1:8000";
  return raw.replace(/\/+$/, "");
}

export function isSecureCookie(req: Request): boolean {
  if (process.env.FORCE_SECURE_COOKIES === "true") {
    return true;
  }
  const proto = req.headers.get("x-forwarded-proto");
  if (proto) {
    return proto.split(",")[0].trim().toLowerCase() === "https";
  }
  try {
    const parsed = new URL(req.url);
    return parsed.protocol === "https:";
  } catch {
    return process.env.NODE_ENV === "production";
  }
}
