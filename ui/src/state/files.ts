import { get, messageOf, post, upload } from "../lib/api";
import { pause } from "../lib/format";
import { createStore } from "../lib/store";
import type { FilesJob } from "../lib/types";
import { loadAccount } from "./account";
import { loadFirmware } from "./firmware";
import { navigation } from "./navigation";
import { showSettings } from "./settings";

/** What the app needs from DJI Assistant 2, until it is there. */
export const files = createStore({
  open: false,
  /** Unknown until the app was asked. */
  job: null as FilesJob | null,
  /** The name of an installer that is being read. */
  sending: null as string | null,
});

let following = false;

export function showFiles(job: FilesJob) {
  files.set({ job, open: !job.ready, sending: null });
  // Closing the dialog does not stop a download.
  if (!job.ready && job.state === "running") followFiles(job);
}

export const openFiles = async () => showFiles(await get<FilesJob>("assistant"));

export async function downloadFiles() {
  try { showFiles(await post<FilesJob>("assistant/download")); }
  catch (error) { showFiles({ ready: false, error: messageOf(error) }); }
}

async function followFiles(job: FilesJob) {
  if (following) return;
  following = true;
  try {
    while (job.state === "running") {
      files.set({ job });
      await pause(500);
      job = await get<FilesJob>("assistant");
    }
  } catch (error) { job = { ready: false, error: messageOf(error) }; }
  following = false;
  changed(job);
}

export async function sendInstaller(file: File) {
  files.set({ sending: file.name });
  try { changed(await upload<FilesJob>("assistant/installer", file)); }
  catch (error) { showFiles({ ready: false, error: messageOf(error) }); }
}

function changed(job: FilesJob) {
  showFiles(job);
  showSettings();
  if (!job.ready) return;
  loadAccount();
  const { page, product, shown } = navigation.get();
  if (page === "product" && product) loadFirmware(product, shown);
}
