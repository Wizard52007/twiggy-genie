import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";
import { verifyCsrf } from "@/lib/server/security";

export async function PATCH(req: Request) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;
  const body = await req.json();
  const resp = await proxyToBackend(req, "/api/profile", { method: "PATCH", body });
  return forwardJsonResponse(resp, req);
}
