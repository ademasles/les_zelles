// The people who may sign in to this server, for an administrator: add someone, give a
// new key, stop a key. A key is shown once, when it is made; the server keeps its hash.
import { useEffect, useState } from "preact/hooks";
import { Copy, UserPlus } from "lucide-preact";
import { Button } from "../components/Button";
import { Field } from "../components/Field";
import { TopBar } from "../components/TopBar";
import { people, type Person } from "../lib/api";
import { date, t } from "../lib/i18n";
import { auth } from "../lib/session";
import "./Tenders.css";
import "./People.css";

function KeyOnce({ name, keyText, onDone }: { name: string; keyText: string; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div class="key-once" role="status">
      <p>
        <strong>{t("{name}'s key", { name })}</strong> {t("Give it to them now: it is shown this once and cannot be found again.")}
      </p>
      <div class="key-row">
        <code class="mono">{keyText}</code>
        <Button
          icon={<Copy />}
          onClick={() =>
            void navigator.clipboard.writeText(keyText).then(() => setCopied(true))
          }
        >
          {copied ? t("Copied") : t("Copy")}
        </Button>
        <Button variant="ghost" onClick={onDone}>{t("Done")}</Button>
      </div>
    </div>
  );
}

export function People() {
  const me = auth.value.state === "in" ? auth.value.me : null;
  const [rows, setRows] = useState<Person[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [admin, setAdmin] = useState(false);
  const [given, setGiven] = useState<{ name: string; key: string } | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = () => people.list().then(setRows, (e: Error) => setError(e.message));
  useEffect(() => void load(), []);

  const act = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const add = (e: Event) => {
    e.preventDefault();
    if (!name.trim()) return;
    void act(async () => {
      setGiven(await people.add(name.trim(), admin ? "admin" : "member"));
      setName("");
      setAdmin(false);
    });
  };

  if (me && me.role !== "admin") {
    return (
      <>
        <TopBar trail={<span class="here">{t("People")}</span>} />
        <main id="main" tabIndex={-1} class="page">
          <h1>{t("People")}</h1>
          <p class="muted">{t("Only an administrator manages who may sign in.")}</p>
        </main>
      </>
    );
  }

  return (
    <>
      <TopBar
        trail={
          <>
            <a href="#/">{t("Tenders")}</a>
            <span class="sep" aria-hidden="true">/</span>
            <span class="here">{t("People")}</span>
          </>
        }
      />
      <main id="main" tabIndex={-1} class="page people">
        <div class="page-head">
          <div>
            <h1>{t("People")}</h1>
            <p class="muted small">{t("Each person signs in with a key of their own; what they add and change carries their name.")}</p>
          </div>
        </div>

        <form class="people-add" onSubmit={add}>
          <Field label={t("Name")} value={name} maxLength={64} autoComplete="off" onInput={(e) => setName((e.target as HTMLInputElement).value)} />
          <label class="people-admin small">
            <input type="checkbox" checked={admin} onChange={(e) => setAdmin((e.target as HTMLInputElement).checked)} />
            {t("Administrator (also deletes tenders and manages people)")}
          </label>
          <Button type="submit" variant="primary" icon={<UserPlus />} disabled={busy || !name.trim()}>
            {t("Add")}
          </Button>
        </form>

        {given && <KeyOnce name={given.name} keyText={given.key} onDone={() => setGiven(null)} />}
        {error && <p class="notice-error" role="alert">{t(error)}</p>}

        {rows && (
          <table class="grid">
            <thead>
              <tr>
                <th scope="col">{t("Name")}</th>
                <th scope="col">{t("Role")}</th>
                <th scope="col">{t("Added on")}</th>
                <th scope="col">{t("State")}</th>
                <th scope="col"><span class="visually-hidden">{t("Actions")}</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => {
                const self = me?.name?.toLowerCase() === p.name.toLowerCase();
                return (
                  <tr>
                    <td>{p.name}{self && <span class="faint small"> ({t("you")})</span>}</td>
                    <td>{p.role === "admin" ? t("Administrator") : t("Member")}</td>
                    <td class="nowrap">{date(p.created_at)}</td>
                    <td>
                      {p.revoked_at ? (
                        <span class="status status-failed">{t("Key stopped on {date}", { date: date(p.revoked_at) })}</span>
                      ) : (
                        <span class="status status-done">{t("Can sign in")}</span>
                      )}
                    </td>
                    <td>
                      <div class="people-acts">
                      {confirm === p.name ? (
                        <>
                          <span class="small">{t("Stop {name}'s key now?", { name: p.name })}</span>
                          <Button variant="danger" disabled={busy} onClick={() => void act(async () => { await people.revoke(p.name); setConfirm(null); })}>
                            {t("Stop the key")}
                          </Button>
                          <Button variant="ghost" onClick={() => setConfirm(null)}>{t("Cancel")}</Button>
                        </>
                      ) : (
                        <>
                          <Button disabled={busy} onClick={() => void act(async () => setGiven(await people.newKey(p.name)))}>
                            {p.revoked_at ? t("Give a key again") : t("New key")}
                          </Button>
                          {!p.revoked_at && !self && (
                            <Button variant="ghost" disabled={busy} onClick={() => setConfirm(p.name)}>
                              {t("Stop the key")}
                            </Button>
                          )}
                        </>
                      )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </main>
    </>
  );
}
