import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";

export async function GET(req: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  const resp = await proxyToBackend(req, `/api/restaurants/${encodeURIComponent(id)}`, {
    requireAuth: false,
    includeAuthIfPresent: true,
  });
  return forwardJsonResponse(resp, req);
}
