import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";
import { verifyCsrf } from "@/lib/server/security";

export async function GET(req: Request) {
  const resp = await proxyToBackend(req, "/api/addresses");
  return forwardJsonResponse(resp, req);
}

export async function POST(req: Request) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;
  const body = await req.json();
  const resp = await proxyToBackend(req, "/api/addresses", { method: "POST", body });
  return forwardJsonResponse(resp, req);
}
