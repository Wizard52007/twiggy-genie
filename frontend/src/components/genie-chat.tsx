"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowRight,
  Bot,
  History,
  Loader2,
  MessageSquarePlus,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiClientError } from "@/lib/api-client";
import type {
  AgentChatResponse,
  ConversationState,
  ConversationSummaryOut,
  MessageOut,
  OrderOut,
  SafeOrderPreview,
  ToolExecutionRecord,
} from "@/lib/types";
import { cn, DIET_LABELS, formatRelativeTime } from "@/lib/utils";
import { useAuth } from "./auth-provider";
import { OrderPreviewCard } from "./order-preview-card";
import { ToolTraceList } from "./tool-trace-list";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Skeleton } from "./ui/skeleton";

const SUGGESTED_PROMPTS = [
  "Find spicy vegetarian food under ₹300.",
  "Suggest Jain-friendly restaurants.",
  "Find Chinese food without peanuts.",
  "Order something high-protein.",
  "Help me discover something new.",
] as const;

interface ChatDisplayMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  toolTrace?: ToolExecutionRecord[];
  preview?: SafeOrderPreview | null;
  order?: OrderOut | null;
  clarificationNeeded?: boolean;
  provider?: string;
}

function mapPersistedMessages(messages: MessageOut[]): ChatDisplayMessage[] {
  const out: ChatDisplayMessage[] = [];
  let pendingTraces: ToolExecutionRecord[] = [];

  for (const m of messages) {
    if (m.role === "tool") {
      const calls = m.tool_calls ?? [];
      const results = m.tool_results ?? [];
      pendingTraces = calls.map((call, idx) => {
        const res = results[idx];
        const ok = Boolean(res?.ok ?? true);
        return {
          tool_name: String(call.name ?? res?.tool_name ?? "tool"),
          arguments: (call.arguments as Record<string, unknown>) ?? {},
          ok,
          duration_ms: 0,
          error_code: (res?.error_code ?? res?.error?.code ?? null) as string | null,
          error_message: (res?.error?.message ?? null) as string | null,
          summary: (res?.summary ?? null) as string | null,
        };
      });
      continue;
    }
    if (m.role === "user") {
      pendingTraces = [];
      out.push({ id: m.id, role: "user", content: m.content });
    } else if (m.role === "assistant") {
      out.push({
        id: m.id,
        role: "assistant",
        content: m.content,
        toolTrace: pendingTraces.length > 0 ? pendingTraces : undefined,
      });
      pendingTraces = [];
    }
  }
  return out;
}

export function GenieChat({ onOpenCart }: { onOpenCart: () => void }) {
  const { user, markSessionExpired } = useAuth();
  const queryClient = useQueryClient();

  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatDisplayMessage[]>([]);
  const [convState, setConvState] = useState<ConversationState>("IDLE");
  const [activePreview, setActivePreview] = useState<SafeOrderPreview | null>(null);
  const [activeProvider, setActiveProvider] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [chatError, setChatError] = useState<string | null>(null);
  const [loadingConv, setLoadingConv] = useState(false);
  const [mobileHistoryOpen, setMobileHistoryOpen] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const endRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  const conversationsQuery = useQuery({
    queryKey: ["conversations"],
    queryFn: ({ signal }) => api.agent.listConversations(signal),
    enabled: Boolean(user),
  });

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, activePreview]);

  const handleApiError = useCallback(
    (err: unknown, fallback: string) => {
      if (err instanceof ApiClientError && err.status === 401) {
        markSessionExpired();
        return;
      }
      setChatError(err instanceof ApiClientError ? err.message : fallback);
    },
    [markSessionExpired],
  );

  const startNewConversation = useCallback(() => {
    setActiveConvId(null);
    setMessages([]);
    setConvState("IDLE");
    setActivePreview(null);
    setActiveProvider(null);
    setChatError(null);
    setMobileHistoryOpen(false);
    inputRef.current?.focus();
  }, []);

  const loadConversation = useCallback(
    async (conv: ConversationSummaryOut) => {
      setLoadingConv(true);
      setChatError(null);
      setMobileHistoryOpen(false);
      try {
        const detail = await api.agent.getConversation(conv.id);
        setActiveConvId(detail.id);
        setConvState(detail.state);
        setActiveProvider(detail.provider);
        setMessages(mapPersistedMessages(detail.messages));
        setActivePreview(null);
      } catch (err) {
        handleApiError(err, "Could not load that conversation.");
      } finally {
        setLoadingConv(false);
      }
    },
    [handleApiError],
  );

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.agent.deleteConversation(id),
    onSuccess: (_data, id) => {
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
      if (activeConvId === id) {
        startNewConversation();
      }
      setDeletingId(null);
    },
    onError: (err) => {
      setDeletingId(null);
      handleApiError(err, "Could not delete conversation.");
    },
  });

  const chatMutation = useMutation({
    mutationFn: ({ message, convId }: { message: string; convId: string | null }) =>
      api.agent.chat({ conversation_id: convId, message }),
    onSuccess: (res: AgentChatResponse) => {
      setActiveConvId(res.conversation_id);
      setConvState(res.state);
      setActiveProvider(res.provider);
      setChatError(null);

      if (res.preview) {
        setActivePreview({ ...res.preview, source: "agent" });
      } else if (res.state !== "AWAITING_CONFIRMATION") {
        setActivePreview(null);
      }

      setMessages((prev) => [
        ...prev,
        {
          id: `assistant-${Date.now()}`,
          role: "assistant",
          content: res.response,
          toolTrace: res.tool_trace,
          preview: res.preview ? { ...res.preview, source: "agent" } : null,
          order: res.order,
          clarificationNeeded: res.clarification_needed,
          provider: res.provider,
        },
      ]);

      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
      void queryClient.invalidateQueries({ queryKey: ["cart"] });
      if (res.order) {
        void queryClient.invalidateQueries({ queryKey: ["orders"] });
      }
    },
    onError: (err) => {
      handleApiError(err, "Genie ran into a problem. Please try again.");
    },
  });

  const sendMessage = useCallback(
    (rawText: string) => {
      const text = rawText.trim();
      if (!text || chatMutation.isPending) return;
      setChatError(null);
      setInput("");
      setMessages((prev) => [
        ...prev,
        { id: `user-${Date.now()}`, role: "user", content: text },
      ]);
      chatMutation.mutate({ message: text, convId: activeConvId });
    },
    [activeConvId, chatMutation],
  );

  const handleConfirmPreview = (highValueConfirmed: boolean) => {
    if (!activeConvId || chatMutation.isPending) return;
    const msg =
      activePreview?.requires_high_value_confirm && highValueConfirmed
        ? "Confirm high value order"
        : "Confirm order";
    sendMessage(msg);
  };

  const handleCancelPreview = () => {
    if (!activeConvId || chatMutation.isPending) return;
    sendMessage("Cancel it");
  };

  const sidebarContent = (
    <div className="flex h-full flex-col">
      <div className="p-3.5 border-b border-border">
        <Button onClick={startNewConversation} className="w-full justify-start" variant="dark">
          <MessageSquarePlus className="h-4 w-4" />
          New conversation
        </Button>
      </div>

      <div className="flex-1 overflow-y-auto p-2.5 space-y-1">
        <p className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-muted">
          History
        </p>

        {conversationsQuery.isLoading && (
          <div className="space-y-2 px-1">
            <Skeleton className="h-11 w-full" />
            <Skeleton className="h-11 w-full" />
            <Skeleton className="h-11 w-full" />
          </div>
        )}

        {conversationsQuery.isError && (
          <p className="px-2 py-3 text-xs text-danger">Could not load conversation history.</p>
        )}

        {!conversationsQuery.isLoading &&
          !conversationsQuery.isError &&
          (conversationsQuery.data?.length ?? 0) === 0 && (
            <p className="px-2 py-4 text-xs text-muted leading-relaxed">
              Your past food searches and orders will appear here.
            </p>
          )}

        {conversationsQuery.data?.map((conv) => {
          const active = activeConvId === conv.id;
          return (
            <div
              key={conv.id}
              className={cn(
                "group flex items-center gap-1 rounded-xl px-2 py-1.5 transition-colors",
                active ? "bg-mint border border-mint-border" : "hover:bg-surface-muted border border-transparent",
              )}
            >
              <button
                type="button"
                onClick={() => void loadConversation(conv)}
                className="min-w-0 flex-1 text-left py-0.5"
              >
                <p
                  className={cn(
                    "truncate text-xs font-semibold",
                    active ? "text-brand" : "text-ink",
                  )}
                >
                  {conv.title || "Untitled conversation"}
                </p>
                <p className="mt-0.5 flex items-center gap-1.5 text-[10.5px] text-muted">
                  <span>{formatRelativeTime(conv.updated_at)}</span>
                  <span aria-hidden="true">·</span>
                  <span className="uppercase">{conv.state.replaceAll("_", " ")}</span>
                </p>
              </button>
              <button
                type="button"
                onClick={() => {
                  setDeletingId(conv.id);
                  deleteMutation.mutate(conv.id);
                }}
                disabled={deletingId === conv.id}
                aria-label={`Delete conversation ${conv.title || ""}`}
                className="shrink-0 rounded-lg p-1.5 text-muted opacity-70 transition-opacity hover:bg-danger-soft hover:text-danger group-hover:opacity-100"
              >
                {deletingId === conv.id ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Trash2 className="h-3.5 w-3.5" />
                )}
              </button>
            </div>
          );
        })}
      </div>

      {user && (
        <div className="border-t border-border p-3.5 text-xs space-y-1.5 bg-surface-muted/40">
          <div className="flex items-center gap-1.5 text-brand font-semibold">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
            <span>Active guardrails</span>
          </div>
          <p className="text-muted">
            {DIET_LABELS[user.profile.diet] ?? user.profile.diet} · {user.profile.city}
            {user.profile.budget_inr ? ` · Budget ₹${user.profile.budget_inr}` : ""}
          </p>
          {user.profile.allergens.length > 0 && (
            <p className="text-[11px] text-muted">
              Excluding: {user.profile.allergens.join(", ")}
            </p>
          )}
        </div>
      )}
    </div>
  );

  return (
    <div className="mx-auto flex h-full max-w-[1440px] min-h-0">
      {/* Desktop sidebar */}
      <aside
        aria-label="Conversation history"
        className="hidden lg:flex w-[276px] shrink-0 flex-col border-r border-border bg-surface"
      >
        {sidebarContent}
      </aside>

      {/* Main chat pane */}
      <section className="flex min-w-0 flex-1 flex-col bg-background">
        {/* Sub-header */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border bg-surface/65 px-4 py-2.5 sm:px-6">
          <div className="flex items-center gap-2 min-w-0">
            <Button
              variant="outline"
              size="sm"
              className="lg:hidden h-8 px-2.5"
              onClick={() => setMobileHistoryOpen(true)}
            >
              <History className="h-3.5 w-3.5" /> History
            </Button>
            <div className="min-w-0">
              <p className="truncate text-xs font-semibold text-ink">
                {activeConvId ? "Active conversation" : "New chat with Genie"}
              </p>
              <p className="text-[11px] text-muted">
                State: <span className="font-mono">{convState}</span>
                {activeProvider ? ` · Provider: ${activeProvider}` : ""}
              </p>
            </div>
          </div>

          <Button variant="ghost" size="sm" onClick={startNewConversation} className="lg:hidden">
            <MessageSquarePlus className="h-4 w-4" /> New
          </Button>
        </div>

        {/* Messages area */}
        <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6">
          <div className="mx-auto flex max-w-3xl flex-col gap-5">
            {loadingConv ? (
              <div className="space-y-4">
                <Skeleton className="h-14 w-2/3" />
                <Skeleton className="h-20 w-4/5" />
                <Skeleton className="h-12 w-1/2 ml-auto" />
              </div>
            ) : messages.length === 0 ? (
              <motion.div
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.28 }}
                className="flex flex-col items-center py-8 sm:py-14 text-center"
              >
                <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-mint text-brand border border-mint-border shadow-xs">
                  <Sparkles className="h-7 w-7" />
                </div>
                <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-ink">
                  Hey! I&apos;m Genie. What are you craving today?
                </h1>
                <p className="mt-2 max-w-md text-sm text-muted leading-relaxed">
                  Tell me your cravings, spice level, diet, or budget. I&apos;ll search real menus,
                  verify every policy check on the server, and wait for your confirmation before
                  placing any order.
                </p>

                <div className="mt-7 grid w-full max-w-xl grid-cols-1 gap-2 sm:grid-cols-2">
                  {SUGGESTED_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => sendMessage(prompt)}
                      className="group flex items-center justify-between gap-2 rounded-xl border border-border bg-surface px-4 py-3 text-left text-xs font-medium text-ink shadow-xs transition-all hover:border-brand/50 hover:bg-mint/35"
                    >
                      <span>{prompt}</span>
                      <ArrowRight className="h-3.5 w-3.5 shrink-0 text-muted transition-transform group-hover:translate-x-0.5 group-hover:text-brand" />
                    </button>
                  ))}
                </div>
              </motion.div>
            ) : (
              <AnimatePresence initial={false}>
                {messages.map((msg) => (
                  <motion.div
                    key={msg.id}
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.2 }}
                    className={cn(
                      "flex flex-col",
                      msg.role === "user" ? "items-end" : "items-start",
                    )}
                  >
                    <div
                      className={cn(
                        "max-w-[92%] sm:max-w-[82%] rounded-2xl px-4 py-3 text-sm leading-relaxed",
                        msg.role === "user"
                          ? "bg-charcoal text-white rounded-br-md"
                          : "border border-border bg-surface text-ink rounded-bl-md shadow-[var(--shadow-card)]",
                      )}
                    >
                      {msg.role === "assistant" && (
                        <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold text-brand">
                          <Bot className="h-3.5 w-3.5" />
                          <span>Genie</span>
                          {msg.clarificationNeeded && (
                            <Badge variant="amber" className="ml-1 px-1.5 py-0 text-[10px]">
                              Clarification
                            </Badge>
                          )}
                        </div>
                      )}
                      <p className="whitespace-pre-wrap break-words">{msg.content}</p>
                    </div>

                    {msg.role === "assistant" && msg.toolTrace && msg.toolTrace.length > 0 && (
                      <div className="w-full max-w-[92%] sm:max-w-[82%]">
                        <ToolTraceList traces={msg.toolTrace} />
                      </div>
                    )}

                    {msg.role === "assistant" && msg.order && (
                      <div className="mt-2.5 flex w-full max-w-[92%] sm:max-w-[82%] flex-wrap items-center justify-between gap-2 rounded-xl border border-mint-border bg-mint px-4 py-3 text-xs">
                        <div>
                          <p className="font-bold text-brand">
                            Order {msg.order.id} · {msg.order.status}
                          </p>
                          <p className="text-ink/80">
                            {msg.order.restaurant_name} · ETA {msg.order.eta_minutes} min
                          </p>
                        </div>
                        <Button asChild size="sm" variant="default">
                          <Link href={`/orders?highlight=${encodeURIComponent(msg.order.id)}`}>
                            Track order
                          </Link>
                        </Button>
                      </div>
                    )}
                  </motion.div>
                ))}
              </AnimatePresence>
            )}

            {/* Active order preview requiring explicit confirmation */}
            {convState === "AWAITING_CONFIRMATION" && activePreview && (
              <OrderPreviewCard
                preview={activePreview}
                mode="agent"
                confirming={chatMutation.isPending}
                onConfirm={handleConfirmPreview}
                onModifyCart={onOpenCart}
                onCancel={handleCancelPreview}
              />
            )}

            {/* Pending state */}
            {chatMutation.isPending && (
              <div className="flex items-center gap-2.5 rounded-2xl border border-border bg-surface px-4 py-3 text-sm text-muted self-start shadow-xs">
                <Loader2 className="h-4 w-4 animate-spin text-brand" />
                <span>Genie is checking real menus and safety rules…</span>
              </div>
            )}

            {chatError && (
              <div
                role="alert"
                className="rounded-xl border border-danger/30 bg-danger-soft px-4 py-3 text-xs font-medium text-danger"
              >
                {chatError}
              </div>
            )}

            <div ref={endRef} />
          </div>
        </div>

        {/* Composer */}
        <div className="shrink-0 border-t border-border bg-surface px-4 py-3 sm:px-6">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              sendMessage(input);
            }}
            className="mx-auto flex max-w-3xl items-end gap-2"
          >
            <label htmlFor="genie-message-input" className="sr-only">
              Message Genie
            </label>
            <textarea
              id="genie-message-input"
              ref={inputRef}
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  sendMessage(input);
                }
              }}
              placeholder="Ask Genie for a meal, filter, or order…"
              className="max-h-32 min-h-[44px] flex-1 resize-none overflow-y-auto rounded-2xl border border-border bg-background px-4 py-2.5 text-sm leading-snug text-ink placeholder:truncate placeholder:text-muted focus-visible:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/20"
            />
            <Button
              type="submit"
              disabled={!input.trim() || chatMutation.isPending}
              className="h-[44px] px-4 rounded-2xl shrink-0"
              aria-label="Send message"
            >
              {chatMutation.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <>
                  <Send className="h-4 w-4" />
                  <span className="hidden sm:inline">Send</span>
                </>
              )}
            </Button>
          </form>
        </div>
      </section>

      {/* Mobile history sheet */}
      <DialogPrimitive.Root open={mobileHistoryOpen} onOpenChange={setMobileHistoryOpen}>
        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-charcoal/40 backdrop-blur-[2px] lg:hidden" />
          <DialogPrimitive.Content
            aria-label="Conversation history"
            className="fixed inset-y-0 left-0 z-50 flex w-[290px] flex-col border-r border-border bg-surface shadow-float focus:outline-none lg:hidden"
          >
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <DialogPrimitive.Title className="text-sm font-bold text-ink">
                Conversations
              </DialogPrimitive.Title>
              <DialogPrimitive.Close
                aria-label="Close history"
                className="rounded-lg p-1 text-muted hover:bg-surface-muted"
              >
                <X className="h-4 w-4" />
              </DialogPrimitive.Close>
            </div>
            <div className="flex-1 min-h-0">{sidebarContent}</div>
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>
      </DialogPrimitive.Root>
    </div>
  );
}
