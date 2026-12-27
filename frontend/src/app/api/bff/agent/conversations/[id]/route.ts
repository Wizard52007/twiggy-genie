import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";
import { verifyCsrf } from "@/lib/server/security";

export async function GET(req: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  const resp = await proxyToBackend(req, `/api/agent/conversations/${encodeURIComponent(id)}`);
  return forwardJsonResponse(resp, req);
}

export async function DELETE(req: Request, context: { params: Promise<{ id: string }> }) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;
  const { id } = await context.params;
  const resp = await proxyToBackend(req, `/api/agent/conversations/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
  return forwardJsonResponse(resp, req);
}
