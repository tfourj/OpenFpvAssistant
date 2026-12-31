import { get, post } from "../lib/api";
import { pause } from "../lib/format";
import { createStore } from "../lib/store";
import type { ConnectedDevice, DeviceReply, Port } from "../lib/types";
import { askAccess, closeAccess } from "./access";
import { leaveDevice } from "./navigation";
import { refreshStatus } from "./settings";
import { during } from "./tasks";

type View =
  | { kind: "none" | "device" | "idle" }
  | { kind: "searching"; text: string }
  | { kind: "error"; text: string };

export const devices = createStore({
  connected: null as ConnectedDevice | null,
  demo: false,
  reading: false,
  /** What the start page shows in place of the connected device. */
  view: { kind: "none" } as View,
  options: { find: true, choose: false },
});

// What was plugged in when the device was last read, and how often a failed reading is still repeated.
let ports: string | null = "";
let attempts = 0;
let loading: Promise<ConnectedDevice | null> | null = null;

export const isPluggedIn = () => Boolean(ports);

/** Makes what is plugged in count as new, so it is read again. */
export const forgetPorts = () => { ports = null; };

const searching = (text: string): View => ({ kind: "searching", text });

function startReading(reading: Promise<DeviceReply>) {
  loading = readDevice(reading).finally(() => { loading = null; });
  return loading;
}

/** Reads the connected device. Everyone who asks while it is read gets the same result. */
export const loadDevice = () => loading ?? startReading(get<DeviceReply>("device"));

async function readDevice(reading: Promise<DeviceReply>) {
  const before = devices.get().connected;
  devices.set({ reading: true });
  // A quick answer would hide the spinner before anyone sees it.
  const visible = before && pause(500);
  let missed = false;
  try {
    if (!before) devices.set({ view: searching(ports ? "Connecting…" : "Looking for devices…") });
    const { device, demo, port, updates, tried, activates } =
      await (before ? during("Looking for a device", reading) : reading);
    if (device) {
      const connected = { ...device, port, updates, tried, activates };
      devices.set({ connected, demo, view: { kind: "device" } });
    } else {
      const view: View = devices.get().options.find ? searching("Waiting for a device") : { kind: "idle" };
      devices.set({ connected: null, view });
      missed = true;
    }
  } catch (error) {
    const view: View = attempts ? searching("Connecting…") : { kind: "error", text: (error as Error).message };
    devices.set({ connected: null, view });
  }
  // The reading may have reset the connection, which is no reason to read again.
  ports = portKey(await readPorts()) ?? ports;
  // It was plugged in while the search ended.
  if (missed && ports) attempts ||= 1;
  await visible;
  devices.set({ reading: false });
  const { connected } = devices.get();
  if (connected) closeAccess();
  else if (ports) askAccess();
  return connected;
}

/** Returns what is plugged in, or null if that cannot be told now. */
export async function readPorts() {
  try {
    const reply = await get<{ busy: boolean; ports: Port[] }>("device/ports");
    return reply.busy ? null : reply.ports;
  } catch { return null; }
}

const portKey = (list: Port[] | null) => list && list.map(port => `${port.name} ${port.product}`).join();

/** Reads only the device on this port. Returns why that failed, or null. */
export async function choosePort(port: string) {
  await loading;
  attempts = 0;
  let failed: string | null = null;
  const reading = post<DeviceReply>("device/choose", { port });
  reading.catch(error => { failed = error.message; });
  return await startReading(reading) ? null : failed ?? "The device did not answer";
}

/** Notices devices that come and go. A device is only read after something changed. */
export async function watchDevices() {
  for (;;) {
    await pause(1500);
    if (!document.hidden && !loading) await checkPorts();
  }
}

async function checkPorts() {
  const list = await readPorts();
  if (!list) return;
  const now = portKey(list);
  const { connected, options } = devices.get();
  if (!options.find) {
    if (loading) return;
    if (connected && !list.some(port => port.name === connected.port)) {
      devices.set({ connected: null, view: { kind: "idle" } });
      refreshStatus();
    }
    leaveDevice();
    return;
  }
  if (now !== ports) {
    attempts = 2;
    ports = now;
    // A device that starts can come and go before it stays.
    await pause(700);
    if (portKey(await readPorts()) !== now) {
      ports = null;
      return;
    }
  } else if (now && !connected && attempts) attempts--;
  else if (now || !connected) {
    leaveDevice();
    return;
  }
  if (await loadDevice()) attempts = 0;
  leaveDevice();
  refreshStatus();
}

export function applyOptions({ find, choose }: { find: boolean; choose: boolean }) {
  const { options, connected } = devices.get();
  // Turned on again, so what is plugged in counts as new.
  if (find && !options.find) ports = null;
  devices.set({ options: { find, choose } });
  if (!connected && !loading && !find) devices.set({ view: { kind: "idle" } });
}
