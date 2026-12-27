import { NextResponse } from "next/server";
import { CSRF_COOKIE_NAME } from "@/lib/server/config";
import { generateCsrfToken, parseCookieHeader, setCsrfCookie } from "@/lib/server/security";

export async function GET(req: Request) {
  const existing = parseCookieHeader(req.headers.get("cookie"), CSRF_COOKIE_NAME);
  const token = existing || generateCsrfToken();
  const res = NextResponse.json({ csrf_token: token }, { status: 200 });
  if (!existing) {
    setCsrfCookie(res, req, token);
  }
  return res;
}
