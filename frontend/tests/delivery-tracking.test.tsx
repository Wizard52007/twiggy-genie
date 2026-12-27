import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as trackingGET } from "@/app/api/bff/orders/[id]/tracking/route";
import { LiveTrackingPanel } from "@/components/live-tracking-panel";
import { interpolateAlongPolyline, splitRouteAtProgress } from "@/lib/route-geometry";
import type { OrderTrackingResponse } from "@/lib/types";

vi.mock("next/dynamic", () => ({
  default: () =>
    function MockDeliveryMap({ tracking }: { tracking: OrderTrackingResponse }) {
      return (
        <div data-testid="mock-delivery-map">
          Map {tracking.order_id} ({tracking.route.source}, {Math.round(tracking.progress * 100)}%)
        </div>
      );
    },
}));

const sampleTracking: OrderTrackingResponse = {
  order_id: "ORD-LIVE123456",
  status: "OUT_FOR_DELIVERY",
  cancellable: false,
  is_simulated: true,
  tracking_label: "Simulated live tracking",
  restaurant: { id: "R001", name: "Chaat Hub 1", lat: 12.9716, lng: 77.5946, city: "Bengaluru" },
  destination: { label: "Home", city: "Bengaluru", line1: "Indiranagar", lat: 12.9784, lng: 77.6408 },
  rider: { lat: 12.975, lng: 77.6177, heading_deg: 82.0 },
  route: {
    points: [
      [12.9716, 77.5946],
      [12.975, 77.6177],
      [12.9784, 77.6408],
    ],
    source: "osrm",
    distance_km: "5.12",
  },
  progress: 0.5,
  eta_minutes: 14,
  estimated_delivery_at: new Date(Date.now() + 14 * 60 * 1000).toISOString(),
  updated_at: new Date().toISOString(),
};

function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("Live Delivery Tracking", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("interpolates and splits polyline strictly along route endpoints", () => {
    const pts: Array<[number, number]> = [
      [12.97, 77.59],
      [12.97, 77.61],
      [12.97, 77.63],
    ];
    expect(interpolateAlongPolyline(pts, 0)).toEqual([12.97, 77.59]);
    expect(interpolateAlongPolyline(pts, 0.5)).toEqual([12.97, 77.61]);
    expect(interpolateAlongPolyline(pts, 1)).toEqual([12.97, 77.63]);

    const split = splitRouteAtProgress(pts, 0.25);
    expect(split.rider[0]).toBeCloseTo(12.97, 5);
    expect(split.rider[1]).toBeCloseTo(77.6, 5);
    expect(split.traveled[0]).toEqual([12.97, 77.59]);
    expect(split.remaining[split.remaining.length - 1]).toEqual([12.97, 77.63]);
  });

  it("renders active simulated live tracking state, 4-stage card, ETA, and map", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify(sampleTracking), { status: 200 }),
    );
    renderWithQuery(
      <LiveTrackingPanel orderId="ORD-LIVE123456" orderStatus="OUT_FOR_DELIVERY" />,
    );
    await waitFor(() => {
      expect(screen.getByText("Simulated live tracking")).toBeInTheDocument();
    });
    expect(screen.getByText("Order confirmed")).toBeInTheDocument();
    expect(screen.getByText("Preparing")).toBeInTheDocument();
    expect(screen.getByText("Out for delivery")).toBeInTheDocument();
    expect(screen.getByText("Delivered")).toBeInTheDocument();
    expect(screen.getByText("ETA 14 min")).toBeInTheDocument();
    expect(screen.getByText("OpenStreetMap · OSRM road route")).toBeInTheDocument();
    expect(screen.getByTestId("mock-delivery-map")).toBeInTheDocument();
    expect(screen.getByText("50%")).toBeInTheDocument();
  });

  it("renders delivered and cancelled terminal states cleanly", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ ...sampleTracking, status: "DELIVERED", progress: 1, eta_minutes: 0 }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ...sampleTracking,
            order_id: "ORD-CANCEL1",
            status: "CANCELLED",
            progress: 0.2,
            eta_minutes: 0,
            route: { ...sampleTracking.route, source: "fallback" },
          }),
          { status: 200 },
        ),
      );

    renderWithQuery(<LiveTrackingPanel orderId="ORD-LIVE123456" orderStatus="DELIVERED" />);
    await waitFor(() => {
      expect(screen.getByText(/live tracking complete/i)).toBeInTheDocument();
    });
    expect(screen.getByText("100%")).toBeInTheDocument();

    renderWithQuery(<LiveTrackingPanel orderId="ORD-CANCEL1" orderStatus="CANCELLED" />);
    await waitFor(() => {
      expect(screen.getByText(/simulated rider movement stopped/i)).toBeInTheDocument();
    });
    expect(screen.getByText("Fallback curved route")).toBeInTheDocument();
  });

  it("renders retryable error state when tracking endpoint fails", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({ error: { code: "NOT_FOUND", message: "Order not found." } }),
        { status: 404 },
      ),
    );
    renderWithQuery(<LiveTrackingPanel orderId="ORD-MISSING" orderStatus="PLACED" />);
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Order not found.");
    });
    expect(screen.getByRole("button", { name: /Retry/i })).toBeInTheDocument();
  });

  it("BFF tracking route attaches HttpOnly bearer token server-side and rejects unauth", async () => {
    const unauthReq = new Request("http://localhost:3000/api/bff/orders/ORD-1/tracking");
    const unauthRes = await trackingGET(unauthReq, { params: Promise.resolve({ id: "ORD-1" }) });
    expect(unauthRes.status).toBe(401);

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify(sampleTracking), { status: 200 }),
    );
    const authReq = new Request("http://localhost:3000/api/bff/orders/ORD-LIVE123456/tracking", {
      headers: { cookie: "twiggy_session=secret-bearer-token" },
    });
    const authRes = await trackingGET(authReq, {
      params: Promise.resolve({ id: "ORD-LIVE123456" }),
    });
    expect(authRes.status).toBe(200);
    const passedHeaders = fetchSpy.mock.calls[0]?.[1]?.headers as Record<string, string>;
    expect(passedHeaders.Authorization).toBe("Bearer secret-bearer-token");
    expect(await authRes.text()).not.toContain("secret-bearer-token");
  });
});
