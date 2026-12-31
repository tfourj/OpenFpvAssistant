import { useEffect, useRef, type ComponentProps, type ReactNode } from "react";

interface Props extends Omit<ComponentProps<"dialog">, "open" | "onClose" | "title"> {
  id: string;
  open: boolean;
  onClose: () => void;
  /** Cannot be closed, only answered. */
  locked?: boolean;
  /** Left out if the dialog shows its own heading. */
  title?: string;
  before?: ReactNode;
}

/** A dialog in front of the page. What is in it only exists while it is open. */
export function Dialog({ id, open, onClose, locked = false, title, before, children, ...props }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const show = () => {
    dialog.current?.showModal();
    dialog.current?.querySelector<HTMLElement>("[data-focus]")?.focus();
  };

  useEffect(() => {
    if (open && !dialog.current?.open) show();
    if (!open && dialog.current?.open) dialog.current.close();
  }, [open]);

  const closed = () => {
    // The event can arrive after the dialog was opened again.
    if (dialog.current?.open || !open) return;
    // Browsers can close a dialog on a second Escape without asking.
    if (locked) show();
    else onClose();
  };

  return (
    <dialog
      {...props}
      ref={dialog}
      id={id}
      aria-labelledby={`${id}-title`}
      onClose={closed}
      onCancel={event => { if (locked) event.preventDefault(); }}
    >
      <button id={`${id}-close`} className="plain close" aria-label="Close" hidden={locked} onClick={onClose}>
        ✕
      </button>
      {before}
      {title !== undefined && <h2 id={`${id}-title`}>{title}</h2>}
      {open && children}
    </dialog>
  );
}
