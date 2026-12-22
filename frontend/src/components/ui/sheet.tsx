import { cn } from "cn";
import { XIcon } from "lucide-react";
import { Dialog as Primitive } from "radix-ui";
import { type ComponentProps, type ReactNode, useState } from "react";
import { Button } from "./button";

export const Sheet = Primitive.Root;
export const SheetTitle = Primitive.Title;
export const SheetDescription = Primitive.Description;

/** A side panel, 420px wide, or the whole screen on a phone. */
export function SheetContent({
  className,
  children,
  ...props
}: ComponentProps<typeof Primitive.Content> & { children: ReactNode }) {
  // Closing gives the focus back to whatever opened the panel, so the keyboard keeps its place.
  const [opener] = useState(() => document.activeElement);
  return (
    <Primitive.Portal>
      <Primitive.Overlay className="fixed inset-0 z-40 bg-(--scrim)" />
      <Primitive.Content
        className={cn(
          "fixed inset-y-0 right-0 z-50 flex w-full animate-slide-in flex-col overflow-y-auto overscroll-contain bg-background shadow-lift sm:w-[420px]",
          className,
        )}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (opener instanceof HTMLElement) opener.focus();
        }}
        {...props}
      >
        {children}
        <Primitive.Close asChild>
          <Button variant="icon" aria-label="Close" className="absolute top-3 right-3">
            <XIcon aria-hidden />
          </Button>
        </Primitive.Close>
      </Primitive.Content>
    </Primitive.Portal>
  );
}
