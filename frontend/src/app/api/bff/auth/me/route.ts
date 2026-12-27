import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";
import { setCsrfCookie } from "@/lib/server/security";

export async function GET(req: Request) {
  const resp = await proxyToBackend(req, "/api/auth/me", { requireAuth: true });
  const out = await forwardJsonResponse(resp, req);
  if (out.ok && !req.headers.get("cookie")?.includes("twiggy_csrf=")) {
    setCsrfCookie(out, req);
  }
  return out;
}
