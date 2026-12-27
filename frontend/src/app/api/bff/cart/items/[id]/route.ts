import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";
import { clearPreviewCookie, verifyCsrf } from "@/lib/server/security";

export async function PATCH(req: Request, context: { params: Promise<{ id: string }> }) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;
  const { id } = await context.params;
  const body = await req.json();
  const resp = await proxyToBackend(req, `/api/cart/items/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body,
  });
  const out = await forwardJsonResponse(resp, req);
  if (out.ok) clearPreviewCookie(out, req);
  return out;
}

export async function DELETE(req: Request, context: { params: Promise<{ id: string }> }) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;
  const { id } = await context.params;
  const resp = await proxyToBackend(req, `/api/cart/items/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
  const out = await forwardJsonResponse(resp, req);
  if (out.ok) clearPreviewCookie(out, req);
  return out;
}
