import { createRoot } from "react-dom/client";
import { App } from "./App";
import { get } from "./lib/api";
import type { Settings } from "./lib/types";
import { loadAccount } from "./state/account";
import { applyOptions, devices, loadDevice, watchDevices } from "./state/devices";
import { openFiles } from "./state/files";
import { checkRelease } from "./state/release";
import { refreshStatus } from "./state/settings";
import { loadDownloads } from "./state/tasks";
import { resumeUpdate } from "./state/update";
import "./styles.css";

async function findDevices() {
  try { applyOptions(await get<Settings>("settings")); } catch { /* The usual options are used then. */ }
  if (devices.get().options.find) await loadDevice();
  refreshStatus();
  watchDevices();
}

createRoot(document.getElementById("root")!).render(<App />);
openFiles().catch(() => {});
loadAccount();
findDevices();
checkRelease();
loadDownloads();
resumeUpdate();
