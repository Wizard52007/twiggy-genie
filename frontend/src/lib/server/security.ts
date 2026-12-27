import { randomBytes, timingSafeEqual } from "node:crypto";
import { NextResponse } from "next/server";
import {
  CSRF_COOKIE_NAME,
  CSRF_HEADER_NAME,
  PREVIEW_COOKIE_NAME,
  SESSION_COOKIE_NAME,
  isSecureCookie,
} from "./config";

export function generateCsrfToken(): string {
  return randomBytes(32).toString("base64url");
}

export function parseCookieHeader(cookieHeader: string | null, name: string): string | null {
  if (!cookieHeader) return null;
  const pairs = cookieHeader.split(";");
  for (const pair of pairs) {
    const idx = pair.indexOf("=");
    if (idx === -1) continue;
    const key = pair.slice(0, idx).trim();
    if (key === name) {
      try {
        return decodeURIComponent(pair.slice(idx + 1).trim());
      } catch {
        return pair.slice(idx + 1).trim();
      }
    }
  }
  return null;
}

export function getSessionToken(req: Request): string | null {
  return parseCookieHeader(req.headers.get("cookie"), SESSION_COOKIE_NAME);
}

export function getPreviewContext(
  req: Request,
): { confirmation_id: string; confirmation_token: string } | null {
  const raw = parseCookieHeader(req.headers.get("cookie"), PREVIEW_COOKIE_NAME);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as { confirmation_id?: unknown; confirmation_token?: unknown };
    if (
      typeof parsed.confirmation_id === "string" &&
      typeof parsed.confirmation_token === "string" &&
      parsed.confirmation_id &&
      parsed.confirmation_token
    ) {
      return {
        confirmation_id: parsed.confirmation_id,
        confirmation_token: parsed.confirmation_token,
      };
    }
  } catch {
    return null;
  }
  return null;
}

function safeEqual(a: string, b: string): boolean {
  const bufA = Buffer.from(a);
  const bufB = Buffer.from(b);
  if (bufA.length !== bufB.length) return false;
  return timingSafeEqual(bufA, bufB);
}

/**
 * Validates same-origin + double-submit CSRF header on every state-changing BFF route.
 * Returns a NextResponse error if rejected, or null when valid.
 */
export function verifyCsrf(req: Request): NextResponse | null {
  const origin = req.headers.get("origin");
  const host = req.headers.get("x-forwarded-host") || req.headers.get("host");
  if (origin && host) {
    try {
      const originHost = new URL(origin).host;
      if (originHost.toLowerCase() !== host.split(",")[0].trim().toLowerCase()) {
        return NextResponse.json(
          {
            error: {
              code: "CSRF_ORIGIN_MISMATCH",
              message: "Cross-origin state-changing request rejected.",
              details: {},
            },
          },
          { status: 403 },
        );
      }
    } catch {
      return NextResponse.json(
        {
          error: {
            code: "CSRF_ORIGIN_INVALID",
            message: "Invalid request origin.",
            details: {},
          },
        },
        { status: 403 },
      );
    }
  }

  const cookieToken = parseCookieHeader(req.headers.get("cookie"), CSRF_COOKIE_NAME);
  const headerToken = req.headers.get(CSRF_HEADER_NAME);
  if (!cookieToken || !headerToken || !safeEqual(cookieToken, headerToken.trim())) {
    return NextResponse.json(
      {
        error: {
          code: "CSRF_VALIDATION_FAILED",
          message: "Missing or invalid CSRF token. Please refresh and try again.",
          details: {},
        },
      },
      { status: 403 },
    );
  }
  return null;
}

export function setSessionCookie(
  res: NextResponse,
  req: Request,
  token: string,
  expiresAtIso: string,
): void {
  const parsedExpiry = new Date(expiresAtIso);
  const validExpiry = Number.isNaN(parsedExpiry.getTime())
    ? new Date(Date.now() + 24 * 60 * 60 * 1000)
    : parsedExpiry;

  res.cookies.set(SESSION_COOKIE_NAME, token, {
    httpOnly: true,
    secure: isSecureCookie(req),
    sameSite: "lax",
    path: "/",
    expires: validExpiry,
  });
}

export function clearSessionCookie(res: NextResponse, req: Request): void {
  res.cookies.set(SESSION_COOKIE_NAME, "", {
    httpOnly: true,
    secure: isSecureCookie(req),
    sameSite: "lax",
    path: "/",
    maxAge: 0,
  });
}

export function setCsrfCookie(res: NextResponse, req: Request, token?: string): string {
  const value = token || generateCsrfToken();
  res.cookies.set(CSRF_COOKIE_NAME, value, {
    httpOnly: false,
    secure: isSecureCookie(req),
    sameSite: "lax",
    path: "/",
    maxAge: 24 * 60 * 60,
  });
  return value;
}

export function setPreviewCookie(
  res: NextResponse,
  req: Request,
  confirmationId: string,
  confirmationToken: string,
  expiresAtIso: string,
): void {
  const parsedExpiry = new Date(expiresAtIso);
  const validExpiry = Number.isNaN(parsedExpiry.getTime())
    ? new Date(Date.now() + 10 * 60 * 1000)
    : parsedExpiry;

  res.cookies.set(
    PREVIEW_COOKIE_NAME,
    JSON.stringify({ confirmation_id: confirmationId, confirmation_token: confirmationToken }),
    {
      httpOnly: true,
      secure: isSecureCookie(req),
      sameSite: "lax",
      path: "/",
      expires: validExpiry,
    },
  );
}

export function clearPreviewCookie(res: NextResponse, req: Request): void {
  res.cookies.set(PREVIEW_COOKIE_NAME, "", {
    httpOnly: true,
    secure: isSecureCookie(req),
    sameSite: "lax",
    path: "/",
    maxAge: 0,
  });
}
