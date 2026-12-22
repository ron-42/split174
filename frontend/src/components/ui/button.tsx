import { type VariantProps, cva } from "class-variance-authority";
import { cn } from "cn";
import { Slot } from "radix-ui";
import type { ComponentProps } from "react";

/** Every button is at least 44px tall. Use one `solid` per view. */
const buttonVariants = cva(
  "inline-flex min-h-11 shrink-0 items-center justify-center gap-2 rounded-(--radius) text-sm font-medium whitespace-nowrap transition-[background-color,border-color,opacity,transform] duration-150 active:scale-[0.98] disabled:pointer-events-none disabled:opacity-45 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        solid: "bg-ink px-5 text-background hover:opacity-85",
        outline: "border border-control bg-background px-4 hover:border-ink hover:bg-surface",
        ghost: "px-3 text-ink-2 hover:bg-surface hover:text-ink",
        link: "min-h-0 px-0 text-ink underline decoration-control underline-offset-4 hover:decoration-ink",
        icon: "size-11 text-ink-2 hover:bg-surface hover:text-ink",
      },
    },
    defaultVariants: { variant: "outline" },
  },
);

export function Button({
  className,
  variant,
  asChild = false,
  type = "button",
  ...props
}: ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const styles = cn(buttonVariants({ variant }), className);
  if (asChild) return <Slot.Root className={styles} {...props} />;
  return <button type={type} className={styles} {...props} />;
}
