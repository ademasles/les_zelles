import type { ComponentChildren } from "preact";
import { UserRound } from "lucide-preact";
import { lang, setLanguage, t } from "../lib/i18n";
import { PRODUCT, TAGLINE } from "../lib/product";
import { auth, info, signOut } from "../lib/session";
import { Menu } from "./Menu";
import "./TopBar.css";

export function TopBar({ trail }: { trail?: ComponentChildren }) {
  const who = auth.value.state === "in" ? auth.value.me : null;
  return (
    <header class="topbar">
      <a
        class="skip-link"
        href="#main"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById("main")?.focus();
        }}
      >
        {t("Skip to content")}
      </a>
      <a class="wordmark" href="#/">
        {PRODUCT}
        <span class="tagline">{t(TAGLINE)}</span>
      </a>
      <nav class="trail" aria-label={t("Where you are")}>
        {trail}
      </nav>
      <div class="topbar-end">
        <div class="lang" role="group" aria-label={t("Language")}>
          {(["fr", "en"] as const).map((code) => (
            <button
              type="button"
              aria-pressed={lang.value === code}
              lang={code}
              onClick={() => void setLanguage(code)}
            >
              {code.toUpperCase()}
            </button>
          ))}
        </div>
        {who && (
          <Menu
            variant="ghost"
            icon={<UserRound />}
            label={who.name ?? t("Signed in")}
            caption={who.role === "admin" ? t("Administrator on this server") : t("Member on this server")}
            items={[
              ...(who.role === "admin" ? [{ label: t("People"), hint: t("Who may sign in, and their keys"), href: "#/people" }] : []),
              ...(info.value?.labs ? [{ label: t("Previous interface"), hint: t("For the Labs tabs, kept for one release"), href: "/classic/" }] : []),
              { label: t("Sign out"), hint: t("Forget the key on this browser"), onSelect: () => void signOut() },
            ]}
          />
        )}
      </div>
    </header>
  );
}
