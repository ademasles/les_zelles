import type { ButtonHTMLAttributes, ComponentChildren } from "preact";
import "./Button.css";

type Variant = "primary" | "secondary" | "ghost" | "danger";

interface Props extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "icon" | "type"> {
  variant?: Variant;
  icon?: ComponentChildren;
  type?: "button" | "submit";
  disabled?: boolean;
  children?: ComponentChildren;
}

export function Button({ variant = "secondary", icon, type = "button", children, class: cls, ...rest }: Props) {
  return (
    <button type={type} class={`btn btn-${variant} ${cls ?? ""}`} {...rest}>
      {icon && <span class="btn-icon" aria-hidden="true">{icon}</span>}
      {children && <span>{children}</span>}
    </button>
  );
}
