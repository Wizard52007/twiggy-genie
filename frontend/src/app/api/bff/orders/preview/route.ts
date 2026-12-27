import { NextResponse } from "next/server";
import { proxyToBackend } from "@/lib/server/backend";
import {
  clearSessionCookie,
  setPreviewCookie,
  verifyCsrf,
} from "@/lib/server/security";
import { stripSecretFields } from "@/lib/utils";

export async function POST(req: Request) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;

  let body: unknown = {};
  try {
    const text = await req.text();
    if (text) body = JSON.parse(text);
  } catch {
    return NextResponse.json(
      { error: { code: "INVALID_JSON", message: "Invalid JSON body.", details: {} } },
      { status: 400 },
    );
  }

  const resp = await proxyToBackend(req, "/api/orders/preview", { method: "POST", body });
  if (resp instanceof NextResponse) return resp;

  const text = await resp.text();
  const parsed = text ? (JSON.parse(text) as Record<string, unknown>) : {};
  if (!resp.ok) {
    const out = NextResponse.json(parsed, { status: resp.status });
    if (resp.status === 401) clearSessionCookie(out, req);
    return out;
  }

  // Seal confirmation_token strictly inside an HttpOnly cookie; never expose to browser JS.
  const confirmationId = typeof parsed.confirmation_id === "string" ? parsed.confirmation_id : "";
  const confirmationToken =
    typeof parsed.confirmation_token === "string" ? parsed.confirmation_token : "";
  const expiresAt = typeof parsed.expires_at === "string" ? parsed.expires_at : "";

  const sanitized = stripSecretFields({ ...parsed, source: "cart" });
  const out = NextResponse.json(sanitized, { status: resp.status });
  if (confirmationId && confirmationToken) {
    setPreviewCookie(out, req, confirmationId, confirmationToken, expiresAt);
  }
  return out;
}
