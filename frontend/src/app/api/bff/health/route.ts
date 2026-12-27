import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";

export async function GET(req: Request) {
  const resp = await proxyToBackend(req, "/api/health", {
    requireAuth: false,
    includeAuthIfPresent: false,
  });
  return forwardJsonResponse(resp, req);
}
