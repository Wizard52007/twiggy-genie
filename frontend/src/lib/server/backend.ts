import { NextResponse } from "next/server";
import { getBackendBaseUrl } from "./config";
import { clearSessionCookie, getSessionToken } from "./security";

export interface BackendFetchOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  requireAuth?: boolean;
  includeAuthIfPresent?: boolean;
  extraHeaders?: Record<string, string>;
  timeoutMs?: number;
}

/**
 * Calls the FastAPI backend exclusively from Next.js server-side Route Handlers,
 * attaching the HttpOnly session bearer token without ever exposing it to browser JS.
 */
export async function proxyToBackend(
  req: Request,
  backendPath: string,
  options: BackendFetchOptions = {},
): Promise<Response | NextResponse> {
  const {
    method = "GET",
    body,
    requireAuth = true,
    includeAuthIfPresent = true,
    extraHeaders = {},
    timeoutMs = 60000,
  } = options;

  const token = getSessionToken(req);
  if (requireAuth && !token) {
    return NextResponse.json(
      {
        error: {
          code: "MISSING_TOKEN",
          message: "Please sign in to continue.",
          details: {},
        },
      },
      { status: 401 },
    );
  }

  const headers: Record<string, string> = {
    Accept: "application/json",
    ...extraHeaders,
  };
  if (token && (requireAuth || includeAuthIfPresent)) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(`${getBackendBaseUrl()}${backendPath}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      cache: "no-store",
      signal: controller.signal,
    });
  } catch (err) {
    const isAbort = err instanceof Error && err.name === "AbortError";
    return NextResponse.json(
      {
        error: {
          code: isAbort ? "BACKEND_TIMEOUT" : "BACKEND_UNAVAILABLE",
          message: isAbort
            ? "The server took too long to respond. Please try again."
            : "Could not reach the Twiggy backend service. Verify it is running on port 8000.",
          details: {},
        },
      },
      { status: isAbort ? 504 : 503 },
    );
  } finally {
    clearTimeout(timer);
  }
}

export async function forwardJsonResponse(
  backendResp: Response | NextResponse,
  req: Request,
  transform?: (data: unknown) => unknown,
): Promise<NextResponse> {
  if (backendResp instanceof NextResponse) {
    return backendResp;
  }
  if (backendResp.status === 204) {
    return new NextResponse(null, { status: 204 });
  }
  const text = await backendResp.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = {
        error: {
          code: "INVALID_BACKEND_RESPONSE",
          message: "Received an unexpected response from the server.",
          details: {},
        },
      };
    }
  }
  const payload =
    backendResp.ok && transform && parsed !== null ? transform(parsed) : parsed;
  const out = NextResponse.json(payload ?? {}, { status: backendResp.status });
  if (backendResp.status === 401) {
    clearSessionCookie(out, req);
  }
  return out;
}
