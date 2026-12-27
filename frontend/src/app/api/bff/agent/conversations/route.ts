import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";

export async function GET(req: Request) {
  const resp = await proxyToBackend(req, "/api/agent/conversations");
  return forwardJsonResponse(resp, req);
}
