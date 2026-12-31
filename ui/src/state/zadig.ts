import { get, messageOf, post } from "../lib/api";
import { createStore } from "../lib/store";
import { refreshStatus } from "./settings";

/** Kept here, so leaving the settings does not lose what is going on. */
export const zadig = createStore({
  saved: null as string | null, newer: null as string | null, busy: "", error: null as string | null,
});

export const loadZadig = async () => zadig.set(await get<{ saved: string | null }>("zadig"));

/** Runs one step with Zadig and shows how it went. */
export async function runZadig(busy: string, action: () => Promise<void>) {
  zadig.set({ busy, error: null });
  try { await action(); }
  catch (error) { zadig.set({ error: messageOf(error) }); }
  zadig.set({ busy: "" });
  await refreshStatus();
}

export async function downloadZadig() {
  await post("zadig/download");
  zadig.set({ newer: null });
}

export async function openZadig() {
  zadig.set({ newer: null });
  await post("zadig/open");
}

export async function updateZadig() {
  await downloadZadig();
  await openZadig();
}

/** Asks before a saved Zadig is replaced with a newer one. */
export async function checkZadig() {
  const { newer } = await post<{ newer: string | null }>("zadig/check");
  zadig.set({ newer });
  if (!newer) await openZadig();
}
