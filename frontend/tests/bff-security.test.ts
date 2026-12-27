import { afterEach, describe, expect, it, vi } from "vitest";
import { POST as loginPOST } from "@/app/api/bff/auth/login/route";
import { POST as previewPOST } from "@/app/api/bff/orders/preview/route";
import { generateCsrfToken, verifyCsrf } from "@/lib/server/security";
import { stripSecretFields } from "@/lib/utils";

describe("BFF security & CSRF protections", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("rejects state-changing requests missing CSRF token or header mismatch", async () => {
    const reqMissing = new Request("http://localhost:3000/api/bff/cart/items", {
      method: "POST",
      headers: { host: "localhost:3000", origin: "http://localhost:3000" },
    });
    const resMissing = verifyCsrf(reqMissing);
    expect(resMissing?.status).toBe(403);
    expect(await resMissing?.json()).toMatchObject({
      error: { code: "CSRF_VALIDATION_FAILED" },
    });

    const reqMismatch = new Request("http://localhost:3000/api/bff/cart/items", {
      method: "POST",
      headers: {
        host: "localhost:3000",
        origin: "http://localhost:3000",
        cookie: "twiggy_csrf=token-a",
        "x-csrf-token": "token-b",
      },
    });
    const resMismatch = verifyCsrf(reqMismatch);
    expect(resMismatch?.status).toBe(403);
  });

  it("rejects cross-origin state-changing requests", async () => {
    const csrf = generateCsrfToken();
    const req = new Request("http://localhost:3000/api/bff/auth/login", {
      method: "POST",
      headers: {
        host: "localhost:3000",
        origin: "https://evil.example.com",
        cookie: `twiggy_csrf=${csrf}`,
        "x-csrf-token": csrf,
      },
    });
    const res = verifyCsrf(req);
    expect(res?.status).toBe(403);
    expect(await res?.json()).toMatchObject({
      error: { code: "CSRF_ORIGIN_MISMATCH" },
    });
  });

  it("stores backend bearer token ONLY in HttpOnly cookie on login", async () => {
    const csrf = generateCsrfToken();
    const secretBearer = "SECRET-BACKEND-BEARER-TOKEN-XYZ";
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          token: secretBearer,
          token_type: "bearer",
          expires_at: "2026-12-25T12:00:00+00:00",
          user: {
            id: "u1",
            email: "a@example.com",
            display_name: "Asha",
            is_eval_user: false,
            profile: { diet: "veg", allergens: [], city: "Bengaluru", budget_inr: 500 },
            addresses: [],
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const req = new Request("http://localhost:3000/api/bff/auth/login", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        host: "localhost:3000",
        origin: "http://localhost:3000",
        cookie: `twiggy_csrf=${csrf}`,
        "x-csrf-token": csrf,
      },
      body: JSON.stringify({ email: "a@example.com", password: "password123" }),
    });
    const res = await loginPOST(req);
    expect(res.status).toBe(200);
    const bodyText = await res.text();
    expect(bodyText).not.toContain(secretBearer);
    expect(bodyText).toContain("Asha");

    const setCookie = res.headers.get("set-cookie") ?? "";
    expect(setCookie).toContain("twiggy_session=");
    expect(setCookie.toLowerCase()).toContain("httponly");
    expect(setCookie.toLowerCase()).toContain("samesite=lax");
  });

  it("strips confirmation_token from order preview response and seals it in HttpOnly cookie", async () => {
    const csrf = generateCsrfToken();
    const secretConfirm = "SECRET-CONFIRM-TOKEN-999";
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          confirmation_id: "conf-abc",
          confirmation_token: secretConfirm,
          expires_at: "2026-12-25T12:10:00+00:00",
          cart_version: 2,
          restaurant_id: "R001",
          restaurant_name: "Chaat Hub 1",
          delivery_address: { city: "Bengaluru" },
          items: [{ dish_id: "D0009", dish_name: "Rava Upma", quantity: 1, line_total_inr: "228.00" }],
          pricing: {
            subtotal_inr: "228.00",
            gst_inr: "11.40",
            gst_rate: "0.05",
            gst_applies_to_delivery_fee: false,
            delivery_fee_inr: "20.00",
            payable_total_inr: "259.40",
            high_value_threshold_inr: 2000,
            requires_high_value_confirm: false,
            is_prototype_assumption: true,
          },
          eta_minutes: 30,
          distance_km: "2.1",
          requires_high_value_confirm: false,
          exceeds_budget: false,
        }),
        { status: 201, headers: { "Content-Type": "application/json" } },
      ),
    );

    const req = new Request("http://localhost:3000/api/bff/orders/preview", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        host: "localhost:3000",
        origin: "http://localhost:3000",
        cookie: `twiggy_csrf=${csrf}; twiggy_session=sess-tok`,
        "x-csrf-token": csrf,
      },
      body: "{}",
    });
    const res = await previewPOST(req);
    expect(res.status).toBe(201);
    const bodyText = await res.text();
    expect(bodyText).not.toContain(secretConfirm);
    expect(bodyText).toContain("259.40");
    const cookieHeader = res.headers.get("set-cookie") ?? "";
    expect(cookieHeader).toContain("twiggy_confirm_ctx=");
    expect(cookieHeader.toLowerCase()).toContain("httponly");
  });

  it("recursively redacts secret keys from traces/payloads", () => {
    const cleaned = stripSecretFields({
      tool: "place_order",
      confirmation_token: "secret",
      nested: { authorization: "Bearer abc", password: "pw", safe: 42 },
    });
    expect(cleaned).toEqual({ tool: "place_order", nested: { safe: 42 } });
  });
});
