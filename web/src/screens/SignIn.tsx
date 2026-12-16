import { PRODUCT } from "../lib/product";
import { useState } from "preact/hooks";
import { Button } from "../components/Button";
import { Field } from "../components/Field";
import { t } from "../lib/i18n";
import { auth, signIn } from "../lib/session";
import "./SignIn.css";

export function SignIn() {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const error = auth.value.state === "out" ? auth.value.error : undefined;
  return (
    <main class="signin">
      <form
        class="signin-card"
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          await signIn(key);
          setBusy(false);
        }}
      >
        <div class="signin-head">
          <span class="wordmark">{t(PRODUCT)}</span>
          <span class="muted small">{t("For pricing exterior joinery lots")}</span>
        </div>
        <h1>{t("Sign in")}</h1>
        <Field
          label={t("Your key")}
          type="password"
          name="key"
          autocomplete="current-password"
          spellcheck={false}
          required
          value={key}
          onInput={(event) => setKey((event.currentTarget as HTMLInputElement).value)}
          hint={t("Ask this server's administrator for it. It stays in this browser until you sign out.")}
          error={error ? t(error) : undefined}
        />
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? t("Signing in…") : t("Sign in")}
        </Button>
      </form>
    </main>
  );
}
