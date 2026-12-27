import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";

export async function GET(req: Request) {
  const url = new URL(req.url);
  const qs = url.searchParams.toString();
  const resp = await proxyToBackend(req, `/api/restaurants${qs ? `?${qs}` : ""}`, {
    requireAuth: false,
    includeAuthIfPresent: true,
  });
  return forwardJsonResponse(resp, req);
}
