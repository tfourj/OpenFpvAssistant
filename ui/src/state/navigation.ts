import { focusSoon } from "../lib/dom";
import { createStore } from "../lib/store";
import type { ConnectedDevice } from "../lib/types";
import { openActivation, wasActivationClosed } from "./activation";
import { devices, loadDevice } from "./devices";
import { loadFirmware, markInstalled } from "./firmware";

export const navigation = createStore({
  page: "home" as "home" | "product" | "settings",
  product: null as string | null,
  /** The device whose page is open, and the one to go back to from the firmware browser. */
  shown: null as ConnectedDevice | null,
  previous: null as ConnectedDevice | null,
});

/** Closes the page of a device that is gone, but not under an open dialog. */
export function leaveDevice() {
  if (document.querySelector("dialog[open]:not(#logs)")) return;
  const { connected } = devices.get();
  const isGone = (device: ConnectedDevice | null) => device !== null && connected?.serial !== device.serial;
  const { page, shown, previous } = navigation.get();
  if (isGone(previous)) navigation.set({ previous: null });
  if (!isGone(shown)) return;
  if (page === "settings") navigation.set({ product: null, shown: null, previous: null });
  else closeProduct();
}

export function openProduct(
  product: string, device: ConnectedDevice | null = null, previous: ConnectedDevice | null = null,
) {
  navigation.set({ page: "product", product, shown: device, previous });
  focusSoon("back");
  loadFirmware(product, device);
  // Closing the dialog once is enough, the button in the details opens it again.
  if (device?.activates && device.activated === false && !wasActivationClosed(device)) openActivation(device);
}

export function goBack() {
  const { previous } = navigation.get();
  if (previous) openProduct(previous.product, previous);
  else closeProduct();
}

export function closeProduct() {
  navigation.set({ page: "home", product: null, shown: null, previous: null });
  focusSoon("refresh");
}

/** Reads the device of the open page again. The page closes if the device is gone. */
export async function refreshShown() {
  const before = navigation.get().shown;
  const fresh = await loadDevice();
  if (!before || navigation.get().shown !== before) return;
  if (fresh?.serial !== before.serial) return leaveDevice();
  navigation.set({ shown: fresh });
  markInstalled();
}

export function openSettings() {
  if (navigation.get().page === "settings") return closeSettings();
  navigation.set({ page: "settings" });
  focusSoon("settings-back");
}

export function closeSettings() {
  navigation.set({ page: navigation.get().product ? "product" : "home" });
  focusSoon("show-settings");
}
