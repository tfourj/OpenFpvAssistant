import { get, messageOf, post } from "../lib/api";
import { pause } from "../lib/format";
import { createStore } from "../lib/store";
import type { ConnectedDevice, Release, UpdateJob } from "../lib/types";
import { refreshSaved } from "./firmware";
import { refreshShown } from "./navigation";
import { endTask, setTask } from "./tasks";

type Step =
  | { kind: "choose"; device: ConnectedDevice; release: Release }
  | { kind: "progress" | "downgrade" | "confirm"; job: UpdateJob }
  | { kind: "done" }
  | { kind: "failed"; title: string; text: string };

export const update = createStore({
  open: false,
  step: { kind: "done" } as Step,
  /** An answer is on its way. The next step allows another one. */
  answering: false,
});

let turn = 0;

/** A locked step cannot be closed, only answered. */
export const isLocked = (step: Step) => ["progress", "downgrade", "confirm"].includes(step.kind);

const show = (step: Step) => update.set({ open: true, step, answering: false });

export const closeUpdate = () => update.set({ open: false });

export const openUpdate = (device: ConnectedDevice, release: Release) => show({ kind: "choose", device, release });

export async function startUpdate(device: ConnectedDevice, version: string) {
  const values = { product: device.product, version, serial: device.serial };
  try { followUpdate(await post<UpdateJob>("update/start", values)); }
  catch (error) { show({ kind: "failed", title: "The update did not start", text: messageOf(error) }); }
}

/** A failed answer usually means that the update has moved on, which the next reading shows. */
export async function answerUpdate(answer: "install" | "cancel", id?: string) {
  update.set({ answering: true });
  try { await post(`update/${answer}`, id ? { id } : undefined); } catch { /* See above. */ }
  const lost: UpdateJob = { state: "failed", error: "the app does not answer", started: answer === "install" };
  followUpdate(await get<UpdateJob>("update").catch(() => lost));
}

export const confirmDowngrade = (job: UpdateJob) => show({ kind: "confirm", job });

export const titleOf = (job: UpdateJob) =>
  `${job.phase === "install" ? "Installing" : "Preparing"} ${job.version}`;

export async function followUpdate(job: UpdateJob) {
  const own = ++turn;
  if (job.state !== "running") refreshSaved();
  while (job.state === "running") {
    setTask("update", { title: titleOf(job), detail: job.step, percent: job.percent });
    show({ kind: "progress", job });
    await pause(400);
    try { job = await get<UpdateJob>("update"); }
    catch { /* Keep the last step, the device goes on without the app. */ }
    if (own !== turn) return;
    if (job.state !== "running") refreshSaved();
  }
  endTask("update");
  if (job.state === "confirm") show({ kind: job.warning ? "downgrade" : "confirm", job });
  else if (job.state === "done") {
    show({ kind: "done" });
    refreshShown();
  } else if (job.state === "failed") {
    const title = job.started ? "The update failed" : "Nothing was installed";
    show({ kind: "failed", title, text: job.error ?? "" });
  }
}

/** Shows an update that was running before the page was opened. */
export async function resumeUpdate() {
  try {
    const job = await get<UpdateJob>("update");
    if (job.state === "running" || job.state === "confirm") followUpdate(job);
  } catch { /* There is nothing to show then. */ }
}
