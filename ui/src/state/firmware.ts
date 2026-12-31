import { get, messageOf, post, upload } from "../lib/api";
import { createStore } from "../lib/store";
import type { ConnectedDevice, DownloadsReply, FoundRelease, Release, ReleasesReply } from "../lib/types";
import { devices } from "./devices";
import { navigation, openProduct } from "./navigation";
import { during } from "./tasks";

/** The firmware of the open product. */
export const firmware = createStore({
  busy: false,
  /** Null while they are loaded. */
  releases: null as Release[] | null,
  error: null as string | null,
  checked: null as number | null,
  checkError: null as string | null,
  saved: {} as DownloadsReply["versions"],
  levels: {} as DownloadsReply["levels"],
  showLabel: "",
  /** The release on the connected device, if it is the open product and its release is known. */
  installed: null as string | null,
  /** Rises when releases have to be looked up again. */
  checks: 0,
});

/** The import of files, which goes on while another page is open. */
export const importing = createStore({ busy: false, error: null as string | null });

const knownReleases = new Map<string, Promise<FoundRelease>>();

/** Finds the installed release: the device tells it, or it is looked up by its firmware module, once for each. */
export async function findRelease(device: ConnectedDevice): Promise<FoundRelease> {
  if (device.release) return { before: device.release, after: null, exact: true };
  const path = `firmware/${device.product}/installed/${device.firmware}`;
  const known = knownReleases.get(path);
  if (known) return known;
  const found = get<FoundRelease>(path);
  knownReleases.set(path, found);
  found.catch(() => knownReleases.delete(path));
  return found;
}

export async function describeRelease(device: ConnectedDevice) {
  try {
    const { before, after, exact } = await findRelease(device);
    if (exact && before) return before;
    if (before && after) return `Between ${before} and ${after}`;
    if (after) return `Older than ${after}`;
    return before ? `Newer than ${before}` : "Unknown";
  } catch { return "Unknown"; }
}

export async function markInstalled() {
  const { product } = navigation.get();
  const { connected } = devices.get();
  const device = connected?.product === product && (connected?.release || connected?.firmware) ? connected : null;
  let installed: string | null = null;
  try {
    const release = device && await findRelease(device);
    if (release?.exact) installed = release.before;
  } catch { /* No version is marked then. */ }
  if (navigation.get().product !== product || (device && devices.get().connected !== device)) return;
  firmware.set({ installed });
}

/** Lists the firmware. The list may be a few hours old, unless again is set. Then DJI is asked in any case. */
export async function loadFirmware(product: string, device: ConnectedDevice | null, again = false) {
  const left = () => {
    const now = navigation.get();
    return now.product !== product || now.shown?.serial !== device?.serial;
  };
  firmware.set({ busy: true });
  if (!again) {
    firmware.set({
      releases: null, error: null, checked: null, checkError: null, installed: null, saved: {}, levels: {},
    });
  }
  try {
    const path = `firmware/${product}`;
    const list = again ? post<ReleasesReply>(`${path}/check`) : get<ReleasesReply>(path);
    const [{ releases, checked, error }, downloads] = await during(
      again ? "Checking for firmware" : "Loading firmware list",
      Promise.all([list, get<DownloadsReply>(`${path}/downloads`)]));
    if (again) knownReleases.clear();
    // Another product may have been opened while this one was loading.
    if (left()) return;
    firmware.set({
      busy: false, releases, error: null, checked: error ? null : checked, checkError: error,
      saved: downloads.versions, levels: downloads.levels, showLabel: downloads.show,
      checks: firmware.get().checks + (again ? 1 : 0),
    });
    markInstalled();
  } catch (error) {
    if (left()) return;
    // The list that is shown stays if only the new check failed.
    firmware.set({ busy: false, [again ? "checkError" : "error"]: messageOf(error) });
  }
}

export async function refreshSaved() {
  const { product } = navigation.get();
  if (!product) return;
  try {
    const { versions, levels } = await get<DownloadsReply>(`firmware/${product}/downloads`);
    if (navigation.get().product === product) firmware.set({ saved: versions, levels });
  } catch { /* The buttons stay as they were, the app reports an error when one is used. */ }
}

export interface Rollback {
  level: number | undefined;
  blocked: boolean;
  text: string;
}

/** Compares the anti-rollback level of a downloaded version with the connected device, which refuses lower ones. */
export function checkRollback(level: number | undefined, current: number | null): Rollback {
  if (level === undefined || current === null || level === current) return { level, blocked: false, text: "" };
  if (level < current) return { level, blocked: true, text: `Blocked, device needs ${current}` };
  return { level, blocked: false, text: "No downgrade after this" };
}

/** Imports the files of one version that was copied from another computer. */
export async function importFiles(chosen: File[]) {
  importing.set({ busy: chosen.length > 0, error: null });
  if (!chosen.length) return;
  try { await sendFiles(chosen); }
  catch (error) { importing.set({ error: messageOf(error) }); }
  importing.set({ busy: false });
}

/** The config goes first. */
async function sendFiles(chosen: File[]) {
  const isConfig = (file: File) => Number(file.name.endsWith(".cfg.sig"));
  const files = [...chosen].sort((a, b) => isConfig(b) - isConfig(a));
  const list = encodeURIComponent(JSON.stringify(files.map(file => [file.name, file.size])));
  const sending = upload<{ product: string }>("firmware-import", new Blob(files), { "X-Files": list });
  const result = await during("Importing firmware", sending);
  const { connected } = devices.get();
  const { page, product, shown } = navigation.get();
  // Another page may have been opened meanwhile.
  if (page === "home") openProduct(result.product, connected?.product === result.product ? connected : null);
  else if (product === result.product) loadFirmware(product, shown);
}
