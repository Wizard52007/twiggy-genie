import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";
import { clearPreviewCookie, verifyCsrf } from "@/lib/server/security";

export async function POST(req: Request) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;
  const body = await req.json();
  const resp = await proxyToBackend(req, "/api/cart/items", { method: "POST", body });
  const out = await forwardJsonResponse(resp, req);
  if (out.ok) clearPreviewCookie(out, req);
  return out;
}
