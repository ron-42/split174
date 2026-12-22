import { cn } from "cn";
import type { ComponentProps } from "react";

export function Skeleton({ className, ...props }: ComponentProps<"div">) {
  return (
    <div
      aria-hidden
      className={cn("animate-breathe rounded-(--radius) bg-hairline", className)}
      {...props}
    />
  );
}
