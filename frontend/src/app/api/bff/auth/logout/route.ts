import { NextResponse } from "next/server";
import { proxyToBackend } from "@/lib/server/backend";
import {
  clearPreviewCookie,
  clearSessionCookie,
  getSessionToken,
  verifyCsrf,
} from "@/lib/server/security";

export async function POST(req: Request) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;

  if (getSessionToken(req)) {
    // Best-effort revocation on the backend; cookies are cleared regardless.
    await proxyToBackend(req, "/api/auth/logout", { method: "POST", requireAuth: false });
  }

  const res = new NextResponse(null, { status: 204 });
  clearSessionCookie(res, req);
  clearPreviewCookie(res, req);
  return res;
}
