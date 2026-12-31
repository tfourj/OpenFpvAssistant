import { createStore } from "../lib/store";
import type { Port } from "../lib/types";
import { choosePort, readPorts } from "./devices";

/** The list of what is plugged in, so one device can be read even if it is not found on its own. */
export const ports = createStore({
  open: false,
  loaded: false,
  /** Null if the USB connection is in use. */
  list: null as Port[] | null,
  error: null as string | null,
  /** The port that is being read. */
  trying: null as string | null,
});

export async function openPorts(error: string | null = null) {
  ports.set({ open: true, trying: null });
  const list = await readPorts();
  if (ports.get().open) ports.set({ loaded: true, list, error });
}

export const closePorts = () => ports.set({ open: false });

export async function tryPort(name: string) {
  ports.set({ trying: name });
  const error = await choosePort(name);
  if (!error) closePorts();
  else if (ports.get().open) openPorts(error);
}
