import { forwardJsonResponse, proxyToBackend } from "@/lib/server/backend";
import { verifyCsrf } from "@/lib/server/security";
import { stripSecretFields } from "@/lib/utils";

export async function POST(req: Request) {
  const csrfError = verifyCsrf(req);
  if (csrfError) return csrfError;
  const body = await req.json();
  const resp = await proxyToBackend(req, "/api/agent/chat", {
    method: "POST",
    body,
    timeoutMs: 90000,
  });
  return forwardJsonResponse(resp, req, (data) => stripSecretFields(data));
}
