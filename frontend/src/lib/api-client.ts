import type {
  AddressOut,
  AgentChatResponse,
  ApiErrorPayload,
  AuthSessionResponse,
  CartOut,
  ConversationDetailOut,
  ConversationSummaryOut,
  Diet,
  DishOut,
  HealthResponse,
  MenuResponse,
  OrderListResponse,
  OrderOut,
  OrderTrackingResponse,
  RestaurantFilters,
  RestaurantListResponse,
  RestaurantOut,
  SafeOrderPreview,
  UserOut,
  UserProfileOut,
} from "./types";

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

const CSRF_COOKIE_NAME = "twiggy_csrf";
const CSRF_HEADER_NAME = "x-csrf-token";

let memoryCsrfToken: string | null = null;

function readCsrfCookie(): string | null {
  if (typeof document === "undefined") return memoryCsrfToken;
  const match = document.cookie
    .split(";")
    .map((p) => p.trim())
    .find((p) => p.startsWith(`${CSRF_COOKIE_NAME}=`));
  if (!match) return memoryCsrfToken;
  return decodeURIComponent(match.slice(CSRF_COOKIE_NAME.length + 1));
}

async function ensureCsrfToken(): Promise<string> {
  const existing = readCsrfCookie();
  if (existing) {
    memoryCsrfToken = existing;
    return existing;
  }
  const resp = await fetch("/api/bff/auth/csrf", {
    method: "GET",
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!resp.ok) {
    throw new ApiClientError(resp.status, "CSRF_INIT_FAILED", "Could not initialize secure session.");
  }
  const data = (await resp.json()) as { csrf_token: string };
  memoryCsrfToken = data.csrf_token;
  return data.csrf_token;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  idempotencyKey?: string;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, signal, idempotencyKey } = options;
  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  if (method !== "GET") {
    headers[CSRF_HEADER_NAME] = await ensureCsrfToken();
  }

  let resp: Response;
  try {
    resp = await fetch(path, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      credentials: "same-origin",
      cache: "no-store",
      signal,
    });
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new ApiClientError(0, "REQUEST_ABORTED", "Request was cancelled.");
    }
    throw new ApiClientError(
      0,
      "NETWORK_ERROR",
      "Network connection failed. Check your connection and try again.",
    );
  }

  if (resp.status === 204) {
    return undefined as T;
  }

  const text = await resp.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }

  if (!resp.ok) {
    const errPayload = parsed as Partial<ApiErrorPayload> | null;
    const errObj = errPayload?.error;
    // FastAPI 422 validation fallback
    if (!errObj && parsed && typeof parsed === "object" && "detail" in parsed) {
      const detail = (parsed as { detail: unknown }).detail;
      const msg = Array.isArray(detail)
        ? detail
            .map((d) =>
              d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : "",
            )
            .filter(Boolean)
            .join("; ")
        : String(detail);
      throw new ApiClientError(resp.status, "VALIDATION_ERROR", msg || "Invalid request input.");
    }
    throw new ApiClientError(
      resp.status,
      errObj?.code ?? `HTTP_${resp.status}`,
      errObj?.message ?? `Request failed (${resp.status}).`,
      (errObj?.details as Record<string, unknown> | undefined) ?? {},
    );
  }

  return parsed as T;
}

export const api = {
  health: (signal?: AbortSignal) => request<HealthResponse>("/api/bff/health", { signal }),

  auth: {
    csrf: async () => {
      const tok = await ensureCsrfToken();
      return { csrf_token: tok };
    },
    me: (signal?: AbortSignal) => request<UserOut>("/api/bff/auth/me", { signal }),
    login: (payload: { email: string; password: string }) =>
      request<AuthSessionResponse>("/api/bff/auth/login", { method: "POST", body: payload }),
    signup: (payload: {
      email: string;
      password: string;
      display_name: string;
      diet: Diet;
      allergens: string[];
      city: string;
      budget?: number | null;
    }) =>
      request<AuthSessionResponse>("/api/bff/auth/signup", {
        method: "POST",
        body: {
          ...payload,
          budget: payload.budget && payload.budget > 0 ? payload.budget : undefined,
        },
      }),
    logout: () => request<void>("/api/bff/auth/logout", { method: "POST" }),
  },

  profile: {
    update: (payload: {
      diet?: Diet;
      allergens?: string[];
      city?: string;
      budget?: number | null;
    }) => request<UserProfileOut>("/api/bff/profile", { method: "PATCH", body: payload }),
    listAddresses: (signal?: AbortSignal) => request<AddressOut[]>("/api/bff/addresses", { signal }),
    createAddress: (payload: {
      label: string;
      city: string;
      line1: string;
      is_default?: boolean;
    }) => request<AddressOut>("/api/bff/addresses", { method: "POST", body: payload }),
    deleteAddress: (id: string) =>
      request<void>(`/api/bff/addresses/${encodeURIComponent(id)}`, { method: "DELETE" }),
  },

  catalog: {
    searchRestaurants: (filters: RestaurantFilters = {}, signal?: AbortSignal) => {
      const params = new URLSearchParams();
      if (filters.city) params.set("city", filters.city);
      if (filters.cuisine) params.set("cuisine", filters.cuisine);
      if (filters.query) params.set("query", filters.query);
      if (filters.open_only !== undefined) params.set("open_only", String(filters.open_only));
      if (filters.diet) params.set("diet", filters.diet);
      if (filters.max_price) params.set("max_price", String(filters.max_price));
      if (filters.min_rating !== undefined) params.set("min_rating", String(filters.min_rating));
      if (filters.max_eta) params.set("max_eta", String(filters.max_eta));
      if (filters.spice_level !== undefined) params.set("spice_level", String(filters.spice_level));
      if (filters.min_spice !== undefined) params.set("min_spice", String(filters.min_spice));
      if (filters.max_spice !== undefined) params.set("max_spice", String(filters.max_spice));
      if (filters.exclude_allergens?.length) {
        for (const a of filters.exclude_allergens) {
          params.append("exclude_allergens", a);
        }
      }
      if (filters.limit) params.set("limit", String(filters.limit));
      if (filters.offset) params.set("offset", String(filters.offset));
      const qs = params.toString();
      return request<RestaurantListResponse>(`/api/bff/restaurants${qs ? `?${qs}` : ""}`, {
        signal,
      });
    },
    getRestaurant: (id: string, signal?: AbortSignal) =>
      request<RestaurantOut>(`/api/bff/restaurants/${encodeURIComponent(id)}`, { signal }),
    getMenu: (
      id: string,
      opts: {
        diet?: Diet | "";
        max_price?: number;
        min_spice?: number;
        max_spice?: number;
        query?: string;
        safe_for_user?: boolean;
      } = {},
      signal?: AbortSignal,
    ) => {
      const params = new URLSearchParams();
      if (opts.diet) params.set("diet", opts.diet);
      if (opts.max_price) params.set("max_price", String(opts.max_price));
      if (opts.min_spice !== undefined) params.set("min_spice", String(opts.min_spice));
      if (opts.max_spice !== undefined) params.set("max_spice", String(opts.max_spice));
      if (opts.query) params.set("query", opts.query);
      if (opts.safe_for_user !== undefined) params.set("safe_for_user", String(opts.safe_for_user));
      const qs = params.toString();
      return request<MenuResponse>(
        `/api/bff/restaurants/${encodeURIComponent(id)}/menu${qs ? `?${qs}` : ""}`,
        { signal },
      );
    },
    getDish: (id: string, signal?: AbortSignal) =>
      request<DishOut>(`/api/bff/dishes/${encodeURIComponent(id)}`, { signal }),
  },

  cart: {
    get: (signal?: AbortSignal) => request<CartOut>("/api/bff/cart", { signal }),
    addItem: (payload: {
      dish_id: string;
      quantity?: number;
      replace_cart_if_different_restaurant?: boolean;
    }) => request<CartOut>("/api/bff/cart/items", { method: "POST", body: payload }),
    updateItem: (itemId: string, quantity: number) =>
      request<CartOut>(`/api/bff/cart/items/${encodeURIComponent(itemId)}`, {
        method: "PATCH",
        body: { quantity },
      }),
    removeItem: (itemId: string) =>
      request<CartOut>(`/api/bff/cart/items/${encodeURIComponent(itemId)}`, { method: "DELETE" }),
  },

  orders: {
    preview: (addressId?: string | null) =>
      request<SafeOrderPreview>("/api/bff/orders/preview", {
        method: "POST",
        body: addressId ? { address_id: addressId } : {},
      }),
    placeFromPreview: (payload: {
      confirmation_id: string;
      high_value_confirmed?: boolean;
      idempotency_key: string;
    }) =>
      request<OrderOut>("/api/bff/orders", {
        method: "POST",
        body: {
          confirmation_id: payload.confirmation_id,
          high_value_confirmed: Boolean(payload.high_value_confirmed),
          idempotency_key: payload.idempotency_key,
        },
        idempotencyKey: payload.idempotency_key,
      }),
    list: (signal?: AbortSignal) => request<OrderListResponse>("/api/bff/orders", { signal }),
    get: (orderId: string, signal?: AbortSignal) =>
      request<OrderOut>(`/api/bff/orders/${encodeURIComponent(orderId)}`, { signal }),
    tracking: (orderId: string, signal?: AbortSignal) =>
      request<OrderTrackingResponse>(
        `/api/bff/orders/${encodeURIComponent(orderId)}/tracking`,
        { signal },
      ),
    cancel: (orderId: string, reason?: string) =>
      request<OrderOut>(`/api/bff/orders/${encodeURIComponent(orderId)}/cancel`, {
        method: "POST",
        body: reason ? { reason } : {},
      }),
  },

  agent: {
    chat: (payload: { conversation_id?: string | null; message: string }, signal?: AbortSignal) =>
      request<AgentChatResponse>("/api/bff/agent/chat", {
        method: "POST",
        body: {
          ...(payload.conversation_id ? { conversation_id: payload.conversation_id } : {}),
          message: payload.message,
        },
        signal,
      }),
    listConversations: (signal?: AbortSignal) =>
      request<ConversationSummaryOut[]>("/api/bff/agent/conversations", { signal }),
    getConversation: (conversationId: string, signal?: AbortSignal) =>
      request<ConversationDetailOut>(
        `/api/bff/agent/conversations/${encodeURIComponent(conversationId)}`,
        { signal },
      ),
    deleteConversation: (conversationId: string) =>
      request<void>(`/api/bff/agent/conversations/${encodeURIComponent(conversationId)}`, {
        method: "DELETE",
      }),
  },
};
