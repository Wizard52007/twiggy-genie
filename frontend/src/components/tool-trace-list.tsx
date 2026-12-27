"use client";

import { AlertCircle, CheckCircle2, ChevronDown, ChevronRight, Wrench } from "lucide-react";
import { useState } from "react";
import type { ToolExecutionRecord } from "@/lib/types";
import { cn, getFriendlyToolLabel, stripSecretFields } from "@/lib/utils";

/**
 * Renders ONLY real completed/failed tool execution traces returned by `/api/agent/chat`.
 * Never fabricates streaming or intermediate tool events.
 */
export function ToolTraceList({ traces }: { traces: ToolExecutionRecord[] }) {
  const [expanded, setExpanded] = useState(false);

  if (!traces.length) return null;

  const failedCount = traces.filter((t) => !t.ok).length;

  return (
    <div className="mt-2.5 rounded-xl border border-border bg-surface-muted/65">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs font-medium text-muted transition-colors hover:text-ink"
      >
        <span className="inline-flex items-center gap-1.5">
          <Wrench className="h-3.5 w-3.5 shrink-0 text-brand" />
          <span>
            {traces.length} tool step{traces.length === 1 ? "" : "s"} completed
            {failedCount > 0 ? ` · ${failedCount} blocked` : ""}
          </span>
        </span>
        <span className="inline-flex items-center gap-1 text-[11px]">
          {expanded ? "Hide details" : "Inspect"}
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5" />
          )}
        </span>
      </button>

      {/* Compact step pills always visible */}
      <div className="flex flex-wrap gap-1.5 px-3 pb-2.5">
        {traces.map((trace, idx) => (
          <span
            key={`${trace.tool_name}-${idx}`}
            className={cn(
              "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium",
              trace.ok
                ? "border-mint-border bg-mint/70 text-brand"
                : "border-danger/25 bg-danger-soft text-danger",
            )}
          >
            {trace.ok ? (
              <CheckCircle2 className="h-3 w-3 shrink-0" />
            ) : (
              <AlertCircle className="h-3 w-3 shrink-0" />
            )}
            <span>{getFriendlyToolLabel(trace.tool_name, trace.ok, trace.error_code)}</span>
            <span className="font-mono text-[10px] opacity-75 tabular-nums">
              {Math.round(trace.duration_ms)}ms
            </span>
          </span>
        ))}
      </div>

      {expanded && (
        <div className="space-y-2 border-t border-border px-3 py-2.5">
          {traces.map((trace, idx) => (
            <div
              key={`${trace.tool_name}-detail-${idx}`}
              className="rounded-lg border border-border bg-surface p-2.5 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono font-semibold text-ink">{trace.tool_name}</span>
                <span
                  className={cn(
                    "font-mono text-[10px] font-semibold uppercase",
                    trace.ok ? "text-brand" : "text-danger",
                  )}
                >
                  {trace.ok ? "ok" : trace.error_code || "blocked"} · {trace.duration_ms.toFixed(1)}
                  ms
                </span>
              </div>
              {trace.summary && <p className="mt-1 text-muted">{trace.summary}</p>}
              {trace.error_message && (
                <p className="mt-1 text-danger">{trace.error_message}</p>
              )}
              <pre className="mt-2 overflow-x-auto rounded-md bg-surface-muted p-2 font-mono text-[10.5px] leading-relaxed text-ink">
                {JSON.stringify(stripSecretFields(trace.arguments), null, 2)}
              </pre>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
