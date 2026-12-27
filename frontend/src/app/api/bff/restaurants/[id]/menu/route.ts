import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";

export async function GET(req: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  const url = new URL(req.url);
  const qs = url.searchParams.toString();
  const resp = await proxyToBackend(
    req,
    `/api/restaurants/${encodeURIComponent(id)}/menu${qs ? `?${qs}` : ""}`,
    { requireAuth: false, includeAuthIfPresent: true },
  );
  return forwardJsonResponse(resp, req);
}
