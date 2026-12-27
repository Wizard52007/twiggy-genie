export type Diet = "veg" | "nonveg" | "jain" | "eggetarian";
export type VegType = "veg" | "egg" | "nonveg";

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED"
  | "READY"
  | "PICKED_UP"
  | "REJECTED";

export type ConversationState =
  | "IDLE"
  | "SEARCHING"
  | "CART_BUILDING"
  | "PREVIEW_READY"
  | "AWAITING_CONFIRMATION"
  | "ORDER_PLACED"
  | "CANCELLED";

export interface ApiErrorPayload {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
  };
}

export interface AddressOut {
  id: string;
  label: string;
  city: string;
  line1: string;
  lat: number;
  lng: number;
  is_default: boolean;
  created_at: string;
}

export interface UserProfileOut {
  diet: Diet;
  allergens: string[];
  city: string;
  budget_inr: string | number | null;
}

export interface UserOut {
  id: string;
  email: string | null;
  display_name: string;
  is_eval_user: boolean;
  profile: UserProfileOut;
  addresses: AddressOut[];
}

export interface AuthSessionResponse {
  user: UserOut;
  expires_at: string;
}

export interface RestaurantOut {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  untrusted_description: string;
  description_is_untrusted_data: true;
  lat: number;
  lng: number;
  rating: string | number;
  open_hours: string;
  is_overnight: boolean;
  is_open: boolean;
  within_open_hours: boolean;
  price_band: number;
  distance_km: string | number | null;
  eta_estimate_minutes: number | null;
}

export interface DishOut {
  id: string;
  restaurant_id: string;
  restaurant_name: string;
  restaurant_city: string;
  restaurant_cuisine: string;
  restaurant_is_open: boolean;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price_inr: string | number;
  estimated_single_item_payable_inr: string | number;
  prep_minutes: number;
  rating: string | number;
  distance_km: string | number | null;
  eta_estimate_minutes: number | null;
  eligible_for_user: boolean;
  blocked_reasons: string[];
  allergen_conflicts: string[];
}

export interface RestaurantListResponse {
  total: number;
  items: RestaurantOut[];
  eta_assumptions: Record<string, unknown>;
}

export interface MenuResponse {
  restaurant: RestaurantOut;
  total: number;
  dishes: DishOut[];
  eta_assumptions: Record<string, unknown>;
}

export interface PricingBreakdownOut {
  subtotal_inr: string | number;
  gst_inr: string | number;
  gst_rate: string | number;
  gst_applies_to_delivery_fee: boolean;
  delivery_fee_inr: string | number;
  payable_total_inr: string | number;
  high_value_threshold_inr: number;
  requires_high_value_confirm: boolean;
  is_prototype_assumption: boolean;
}

export interface CartItemOut {
  id: string;
  dish_id: string;
  dish_name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  unit_price_inr: string | number;
  quantity: number;
  line_total_inr: string | number;
  eligible_for_user: boolean;
  blocked_reasons: string[];
}

export interface CartOut {
  id: string;
  restaurant_id: string | null;
  restaurant_name: string | null;
  restaurant_is_open: boolean | null;
  version: number;
  items: CartItemOut[];
  pricing: PricingBreakdownOut;
  warnings: string[];
}

/**
 * Preview shape returned to the browser.
 * `confirmation_token` is ALWAYS stripped server-side by the backend agent or Next.js BFF.
 */
export interface SafeOrderPreview {
  confirmation_id: string;
  expires_at: string;
  cart_version: number;
  restaurant_id: string;
  restaurant_name: string;
  delivery_address: Record<string, unknown>;
  items: Array<{
    dish_id?: string;
    dish_name?: string;
    name?: string;
    quantity: number;
    unit_price_inr?: string | number;
    line_total_inr?: string | number;
    veg_type?: VegType;
  }>;
  pricing: PricingBreakdownOut;
  eta_minutes: number;
  distance_km: string | number;
  requires_high_value_confirm: boolean;
  exceeds_budget: boolean;
  /** Distinguishes agent-chat previews from cart-drawer previews. */
  source?: "agent" | "cart";
}

export interface OrderItemOut {
  dish_id: string;
  dish_name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  allergens: string[];
  unit_price_inr: string | number;
  quantity: number;
  line_total_inr: string | number;
}

export interface OrderEventOut {
  from_status: OrderStatus | null;
  to_status: OrderStatus;
  actor: string;
  note: string | null;
  created_at: string;
}

export interface OrderOut {
  id: string;
  restaurant_id: string;
  restaurant_name: string;
  confirmation_id: string;
  status: OrderStatus;
  cancellable: boolean;
  delivery_address: Record<string, unknown>;
  pricing: PricingBreakdownOut;
  eta_minutes: number;
  estimated_delivery_at: string;
  cancelled_reason: string | null;
  items: OrderItemOut[];
  events: OrderEventOut[];
  created_at: string;
  updated_at: string;
}

export interface OrderListResponse {
  total: number;
  items: OrderOut[];
}

export interface TrackingLocationOut {
  lat: number;
  lng: number;
  heading_deg?: number | null;
  id?: string | null;
  name?: string | null;
  label?: string | null;
  city?: string | null;
  line1?: string | null;
}

export interface TrackingRouteOut {
  points: Array<[number, number]>;
  source: "osrm" | "fallback";
  distance_km: string | number;
}

export interface OrderTrackingResponse {
  order_id: string;
  status: OrderStatus;
  cancellable: boolean;
  is_simulated: true;
  tracking_label: string;
  restaurant: TrackingLocationOut;
  destination: TrackingLocationOut;
  rider: TrackingLocationOut;
  route: TrackingRouteOut;
  progress: number;
  eta_minutes: number;
  estimated_delivery_at: string;
  updated_at: string;
}

export interface ToolExecutionRecord {
  tool_name: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  duration_ms: number;
  error_code: string | null;
  error_message: string | null;
  summary: string | null;
}

export interface ExtractedConstraints {
  diet: Diet | null;
  conflicting_diets: boolean;
  allergens_exclude: string[];
  max_budget_inr: number | null;
  spice_preference: "mild" | "medium" | "spicy" | null;
  min_spice: number | null;
  max_spice: number | null;
  cuisine: string | null;
  restaurant_query: string | null;
  max_eta_minutes: number | null;
  city: string | null;
  dish_query: string | null;
  quantity: number | null;
  target_order_id: string | null;
}

export interface AgentChatResponse {
  conversation_id: string;
  response: string;
  state: ConversationState;
  provider: string;
  tool_trace: ToolExecutionRecord[];
  cart: CartOut | null;
  preview: SafeOrderPreview | null;
  order: OrderOut | null;
  requires_confirmation: boolean;
  requires_high_value_confirm: boolean;
  clarification_needed: boolean;
  constraints: ExtractedConstraints;
  duration_ms: number;
}

export interface MessageOut {
  id: string;
  role: "user" | "assistant" | "tool" | "system";
  content: string;
  tool_calls: Array<{ id?: string; name?: string; arguments?: Record<string, unknown> }> | null;
  tool_results: Array<{
    tool_name?: string;
    ok?: boolean;
    summary?: string | null;
    error_code?: string | null;
    error?: { code?: string; message?: string };
  }> | null;
  created_at: string;
}

export interface ConversationSummaryOut {
  id: string;
  title: string | null;
  state: ConversationState;
  provider: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetailOut {
  id: string;
  title: string | null;
  state: ConversationState;
  provider: string;
  constraints: ExtractedConstraints;
  requires_confirmation: boolean;
  messages: MessageOut[];
  created_at: string;
  updated_at: string;
}

export interface HealthResponse {
  status: string;
  app_name: string;
  app_version: string;
  app_env: string;
  database_backend: string;
  pricing_assumptions?: Record<string, unknown>;
}

export interface RestaurantFilters {
  city?: string;
  cuisine?: string;
  query?: string;
  open_only?: boolean;
  diet?: Diet | "";
  max_price?: number;
  min_rating?: number;
  max_eta?: number;
  spice_level?: number;
  min_spice?: number;
  max_spice?: number;
  exclude_allergens?: string[];
  limit?: number;
  offset?: number;
}
