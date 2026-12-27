import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold tracking-tight whitespace-nowrap",
  {
    variants: {
      variant: {
        neutral: "bg-surface-muted text-ink border border-border",
        mint: "bg-mint text-brand border border-mint-border",
        amber: "bg-amber-soft text-[#9a5b0c] border border-amber/35",
        danger: "bg-danger-soft text-danger border border-danger/25",
        dark: "bg-charcoal text-white",
        outline: "bg-transparent text-muted border border-border",
      },
    },
    defaultVariants: {
      variant: "neutral",
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}

export { Badge, badgeVariants };
