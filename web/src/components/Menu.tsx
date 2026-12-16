// A button that opens a list of actions. Arrow keys move, Enter picks, Escape closes
// and gives the focus back to the button (WAI-ARIA menu button pattern).
import type { ComponentChildren } from "preact";
import { useEffect, useId, useRef, useState } from "preact/hooks";
import { ChevronDown } from "lucide-preact";
import "./Menu.css";

export interface MenuItem {
  label: string;
  hint?: string;
  href?: string;
  download?: boolean;
  onSelect?: () => void;
  danger?: boolean;
}

interface Props {
  label: ComponentChildren;
  items: MenuItem[];
  variant?: "primary" | "secondary" | "ghost";
  align?: "start" | "end";
  icon?: ComponentChildren;
  /** A line of context above the actions; it is read, not picked. */
  caption?: ComponentChildren;
}

export function Menu({ label, items, variant = "secondary", align = "end", icon, caption }: Props) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);

  const entries = () => Array.from(list.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? []);
  const close = (focusButton = true) => {
    setOpen(false);
    if (focusButton) button.current?.focus();
  };

  useEffect(() => {
    if (!open) return;
    entries()[0]?.focus();
    const away = (event: MouseEvent) => {
      if (!list.current?.contains(event.target as Node) && event.target !== button.current) close(false);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);

  const onKey = (event: KeyboardEvent) => {
    const all = entries();
    const at = all.indexOf(document.activeElement as HTMLElement);
    if (event.key === "ArrowDown") all[(at + 1) % all.length]?.focus();
    else if (event.key === "ArrowUp") all[(at - 1 + all.length) % all.length]?.focus();
    else if (event.key === "Home") all[0]?.focus();
    else if (event.key === "End") all[all.length - 1]?.focus();
    else if (event.key === "Escape" || event.key === "Tab") close(event.key === "Escape");
    else return;
    if (event.key !== "Tab") event.preventDefault();
  };

  return (
    <div class="menu">
      <button
        ref={button}
        type="button"
        class={`btn btn-${variant}`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown") {
            event.preventDefault();
            setOpen(true);
          }
        }}
      >
        {icon && <span class="btn-icon" aria-hidden="true">{icon}</span>}
        <span>{label}</span>
        <span class="btn-icon" aria-hidden="true"><ChevronDown /></span>
      </button>
      {open && (
        <div ref={list} id={id} role="menu" class={`menu-list menu-${align}`} onKeyDown={onKey}>
          {caption && <div role="presentation" class="menu-caption">{caption}</div>}
          {items.map((item) => {
            const body = (
              <>
                <span>{item.label}</span>
                {item.hint && <span class="menu-hint">{item.hint}</span>}
              </>
            );
            const cls = `menu-item ${item.danger ? "menu-danger" : ""}`;
            return item.href ? (
              <a role="menuitem" tabIndex={-1} class={cls} href={item.href} download={item.download} onClick={() => close()}>
                {body}
              </a>
            ) : (
              <button
                role="menuitem"
                tabIndex={-1}
                type="button"
                class={cls}
                onClick={() => {
                  close();
                  item.onSelect?.();
                }}
              >
                {body}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
