import { get, messageOf, post } from "../lib/api";
import { dialogsClosed } from "../lib/dom";
import { createStore } from "../lib/store";
import type { LinuxAccess, UsbAccess } from "../lib/types";
import { devices, forgetPorts, isPluggedIn } from "./devices";
import { refreshStatus } from "./settings";

/** The question how to get access when Linux does not let the app open the device that is plugged in. */
export const access = createStore({
  open: false,
  step: "ask" as "ask" | "manual" | "reconnect",
  busy: false,
  error: null as string | null,
  current: null as LinuxAccess | null,
});

// Asked once on its own, after that only from Settings.
let asked = false;

export async function askAccess() {
  if (asked) return;
  asked = true;
  await dialogsClosed();
  try {
    const current = await get<UsbAccess>("device/access");
    const isMissing = current?.system === "linux" && current.state === "missing";
    if (!isMissing || devices.get().connected || !isPluggedIn()) asked = false;
    else openAccess(current);
  } catch { /* It stays available in Settings. */ }
}

export const openAccess = (current: LinuxAccess) =>
  access.set({ open: true, step: "ask", busy: false, error: null, current });

export const closeAccess = () => {
  if (access.get().open) access.set({ open: false });
};

export async function allowAccess() {
  access.set({ busy: true, error: null });
  try {
    const { state } = await post<LinuxAccess>("device/access/allow");
    // It is tried with the new access.
    forgetPorts();
    access.set(state === "reconnect" ? { step: "reconnect", busy: false } : { open: false, busy: false });
  } catch (error) { access.set({ busy: false, error: messageOf(error) }); }
  refreshStatus();
}
