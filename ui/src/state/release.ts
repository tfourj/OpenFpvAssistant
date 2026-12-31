import { get, post } from "../lib/api";
import { dialogsClosed } from "../lib/dom";
import { createStore } from "../lib/store";
import type { Settings } from "../lib/types";

/** The newer version of the app that was found last, or null, and whether its dialog is open. */
export const release = createStore({ found: null as string | null, open: false });

export const openRelease = (version: string) => post(`release/open/${version}`);
export const skipRelease = (version: string) => post(`release/skip/${version}`);
export const closeRelease = () => release.set({ open: false });

export async function findNewer() {
  const { version } = await get<{ version: string | null }>("release");
  release.set({ found: version });
  return version;
}

/** Tells about a newer version of the app once no other dialog is open. */
export async function checkRelease() {
  try {
    const { updates, skipped } = await get<Settings>("settings");
    if (!updates) return;
    const version = await findNewer();
    if (!version || version === skipped) return;
    await dialogsClosed();
    release.set({ open: true });
  } catch { /* It can be checked again in Settings. */ }
}
