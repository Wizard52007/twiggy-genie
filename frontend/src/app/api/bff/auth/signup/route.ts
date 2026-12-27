import { NextResponse } from "next/server";
import { proxyToBackend } from "@/lib/server/backend";
import { setCsrfCookie, setSessionCookie, verifyCsrf } from "@/lib/server/security";

export async function POST(req: Request) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;

  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json(
      { error: { code: "INVALID_JSON", message: "Invalid JSON request body.", details: {} } },
      { status: 400 },
    );
  }

  const backendResp = await proxyToBackend(req, "/api/auth/signup", {
    method: "POST",
    body,
    requireAuth: false,
    includeAuthIfPresent: false,
  });
  if (backendResp instanceof NextResponse) return backendResp;

  const text = await backendResp.text();
  let parsed: Record<string, unknown> = {};
  try {
    parsed = text ? (JSON.parse(text) as Record<string, unknown>) : {};
  } catch {
    return NextResponse.json(
      {
        error: {
          code: "INVALID_BACKEND_RESPONSE",
          message: "Unexpected response from authentication server.",
          details: {},
        },
      },
      { status: 502 },
    );
  }

  if (!backendResp.ok) {
    return NextResponse.json(parsed, { status: backendResp.status });
  }

  const token = typeof parsed.token === "string" ? parsed.token : "";
  const expiresAt = typeof parsed.expires_at === "string" ? parsed.expires_at : "";
  if (!token) {
    return NextResponse.json(
      { error: { code: "MISSING_TOKEN", message: "Server did not return a session token.", details: {} } },
      { status: 502 },
    );
  }

  // Keep bearer token strictly in an HttpOnly cookie.
  const res = NextResponse.json(
    { user: parsed.user, expires_at: expiresAt },
    { status: 201 },
  );
  setSessionCookie(res, req, token, expiresAt);
  setCsrfCookie(res, req);
  return res;
}
