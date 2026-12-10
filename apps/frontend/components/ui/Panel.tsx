"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";

/**
 * A side panel over the page (item editor, forms). A native <dialog> opened modally, so
 * focus is trapped, Escape closes it, and the page behind is inert.
 */
export function Panel({
  title,
  open,
  onClose,
  children,
}: {
  title: string;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal?.();
    if (!open && dialog.open) dialog.close?.();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === ref.current) onClose();
      }}
      className="m-0 ml-auto h-dvh max-h-dvh w-full max-w-full overscroll-contain bg-white p-0 shadow-card backdrop:bg-ink/30 tablet:max-w-xl"
    >
      {open && (
        <div className="flex h-full flex-col">
          <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-4 pt-[max(1rem,env(safe-area-inset-top))] tablet:px-5">
            <h2 id={titleId} className="min-w-0 text-base font-semibold">
              {title}
            </h2>
            <button type="button" onClick={onClose} className="shrink-0 rounded-button px-2.5 py-1.5 text-muted hover:bg-paper">
              Close
            </button>
          </header>
          <div className="flex-1 overflow-y-auto overscroll-contain px-4 py-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] tablet:px-5">
            {children}
          </div>
        </div>
      )}
    </dialog>
  );
}
