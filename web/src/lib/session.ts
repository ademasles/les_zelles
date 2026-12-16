import { say } from "./i18n";
// Who is signed in, and what the server offers.
import { signal } from "@preact/signals";
import { ApiError, api, storeKey, storedKey, type Info, type Me } from "./api";

export type Auth = { state: "checking" } | { state: "out"; error?: string } | { state: "in"; me: Me };

export const auth = signal<Auth>({ state: "checking" });
export const info = signal<Info | null>(null);

export async function resume(): Promise<void> {
  if (!storedKey()) {
    auth.value = { state: "out" };
    return;
  }
  await enter();
}

export async function signIn(key: string): Promise<void> {
  storeKey(key.trim());
  await enter();
}

async function enter(): Promise<void> {
  try {
    const me = await api.me();
    await api.openSession();
    info.value = await api.info();
    auth.value = { state: "in", me };
  } catch (error) {
    storeKey(null);
    const refused = error instanceof ApiError && error.status === 401;
    auth.value = { state: "out", error: refused ? say("This key is not valid on this server") : say("The server cannot be reached") };
  }
}

export async function signOut(): Promise<void> {
  await api.closeSession().catch(() => undefined);
  storeKey(null);
  auth.value = { state: "out" };
}
