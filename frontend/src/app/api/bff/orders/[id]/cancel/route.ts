import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";
import { verifyCsrf } from "@/lib/server/security";

export async function POST(req: Request, context: { params: Promise<{ id: string }> }) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;
  const { id } = await context.params;
  let body: unknown = {};
  try {
    const text = await req.text();
    if (text) body = JSON.parse(text);
  } catch {
    body = {};
  }
  const resp = await proxyToBackend(req, `/api/orders/${encodeURIComponent(id)}/cancel`, {
    method: "POST",
    body,
  });
  return forwardJsonResponse(resp, req);
}
