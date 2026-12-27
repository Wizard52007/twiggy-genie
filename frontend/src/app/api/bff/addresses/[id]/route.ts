import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";
import { verifyCsrf } from "@/lib/server/security";

export async function PATCH(req: Request, context: { params: Promise<{ id: string }> }) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;
  const { id } = await context.params;
  const body = await req.json();
  const resp = await proxyToBackend(req, `/api/addresses/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body,
  });
  return forwardJsonResponse(resp, req);
}

export async function DELETE(req: Request, context: { params: Promise<{ id: string }> }) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;
  const { id } = await context.params;
  const resp = await proxyToBackend(req, `/api/addresses/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
  return forwardJsonResponse(resp, req);
}
