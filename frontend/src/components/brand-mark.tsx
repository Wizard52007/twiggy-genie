import { Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";

export function BrandMark({
  inverted = false,
  compact = false,
  className,
}: {
  inverted?: boolean;
  compact?: boolean;
  className?: string;
}) {
  return (
    <div className={cn("inline-flex items-center gap-2.5 select-none", className)}>
      <span
        className={cn(
          "flex h-9 w-9 shrink-0 items-center justify-center rounded-xl",
          inverted ? "bg-brand text-white" : "bg-charcoal text-white",
        )}
        aria-hidden="true"
      >
        <Sparkles className="h-4.5 w-4.5" strokeWidth={2.2} />
      </span>
      {!compact && (
        <div className="flex flex-col leading-none">
          <span
            className={cn(
              "text-[15px] font-bold tracking-tight",
              inverted ? "text-white" : "text-ink",
            )}
          >
            Twiggy Genie
          </span>
          <span
            className={cn(
              "mt-0.5 text-[11px] font-medium",
              inverted ? "text-white/65" : "text-muted",
            )}
          >
            AI food ordering
          </span>
        </div>
      )}
    </div>
  );
}
