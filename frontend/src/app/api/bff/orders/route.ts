import { NextResponse } from "next/server";
import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";
import { clearPreviewCookie, getPreviewContext, verifyCsrf } from "@/lib/server/security";

export async function GET(req: Request) {
  const resp = await proxyToBackend(req, "/api/orders");
  return forwardJsonResponse(resp, req);
}

export async function POST(req: Request) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;

  let body: Record<string, unknown>;
  try {
    body = (await req.json()) as Record<string, unknown>;
  } catch {
    return NextResponse.json(
      { error: { code: "INVALID_JSON", message: "Invalid JSON body.", details: {} } },
      { status: 400 },
    );
  }

  // Attach sealed HttpOnly confirmation_token strictly server-side if ID matches.
  const sealed = getPreviewContext(req);
  const reqConfId = typeof body.confirmation_id === "string" ? body.confirmation_id : "";
  const forwardBody: Record<string, unknown> = {
    confirmation_id: reqConfId,
    high_value_confirmed: Boolean(body.high_value_confirmed),
    ...(typeof body.idempotency_key === "string" ? { idempotency_key: body.idempotency_key } : {}),
  };
  if (sealed && sealed.confirmation_id === reqConfId) {
    forwardBody.confirmation_token = sealed.confirmation_token;
  }

  const extraHeaders: Record<string, string> = {};
  const idem = req.headers.get("idempotency-key");
  if (idem) extraHeaders["Idempotency-Key"] = idem;

  const resp = await proxyToBackend(req, "/api/orders", {
    method: "POST",
    body: forwardBody,
    extraHeaders,
  });
  const out = await forwardJsonResponse(resp, req);
  if (out.ok) clearPreviewCookie(out, req);
  return out;
}
