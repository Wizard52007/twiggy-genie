export type LatLngTuple = [number, number];

export function computeCumulativeArc(points: LatLngTuple[]): number[] {
  if (points.length < 2) return points.map(() => 0);
  const cum = [0];
  for (let i = 1; i < points.length; i += 1) {
    const [lat0, lng0] = points[i - 1];
    const [lat1, lng1] = points[i];
    cum.push(cum[i - 1] + Math.hypot(lat1 - lat0, lng1 - lng0));
  }
  return cum;
}

/**
 * Smoothly interpolates a rider position strictly along `points` for `progress` in `[0, 1]`.
 */
export function interpolateAlongPolyline(
  points: LatLngTuple[],
  progress: number,
): LatLngTuple {
  if (points.length === 0) return [0, 0];
  if (points.length === 1) return points[0];
  const clamped = Math.max(0, Math.min(1, progress));
  if (clamped <= 0) return points[0];
  if (clamped >= 1) return points[points.length - 1];

  const cum = computeCumulativeArc(points);
  const total = cum[cum.length - 1];
  if (total <= 1e-9) return points[points.length - 1];

  const target = total * clamped;
  for (let i = 1; i < cum.length; i += 1) {
    if (cum[i] >= target) {
      const seg = cum[i] - cum[i - 1];
      const t = seg <= 1e-12 ? 0 : (target - cum[i - 1]) / seg;
      const [lat0, lng0] = points[i - 1];
      const [lat1, lng1] = points[i];
      return [lat0 + (lat1 - lat0) * t, lng0 + (lng1 - lng0) * t];
    }
  }
  return points[points.length - 1];
}

/**
 * Splits a route polyline into `[traveled, remaining]` anchored at the interpolated rider point.
 */
export function splitRouteAtProgress(
  points: LatLngTuple[],
  progress: number,
): { traveled: LatLngTuple[]; remaining: LatLngTuple[]; rider: LatLngTuple } {
  if (points.length < 2) {
    const fallback = points[0] ?? [0, 0];
    return { traveled: [fallback], remaining: [fallback], rider: fallback };
  }
  const clamped = Math.max(0, Math.min(1, progress));
  const rider = interpolateAlongPolyline(points, clamped);
  if (clamped <= 0) {
    return { traveled: [points[0]], remaining: points, rider: points[0] };
  }
  if (clamped >= 1) {
    return { traveled: points, remaining: [points[points.length - 1]], rider: points[points.length - 1] };
  }

  const cum = computeCumulativeArc(points);
  const total = cum[cum.length - 1];
  const target = total * clamped;
  const traveled: LatLngTuple[] = [points[0]];
  let splitIdx = 1;

  for (let i = 1; i < cum.length; i += 1) {
    if (cum[i] < target) {
      traveled.push(points[i]);
      splitIdx = i + 1;
    } else {
      splitIdx = i;
      break;
    }
  }
  traveled.push(rider);
  const remaining: LatLngTuple[] = [rider, ...points.slice(splitIdx)];
  return { traveled, remaining, rider };
}

export function formatRouteSourceLabel(source: "osrm" | "fallback"): string {
  return source === "osrm" ? "OpenStreetMap · OSRM road route" : "Fallback curved route";
}
