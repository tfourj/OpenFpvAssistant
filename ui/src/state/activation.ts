import { get, messageOf, post } from "../lib/api";
import { pause } from "../lib/format";
import { createStore } from "../lib/store";
import type { ActivationCheck, ActivationJob, ConnectedDevice } from "../lib/types";
import { account, openSignIn } from "./account";
import { loadDevice } from "./devices";
import { navigation } from "./navigation";
import { endTask, setTask } from "./tasks";

type Step =
  | { kind: "reading"; text: string }
  | { kind: "account" }
  | { kind: "confirm"; found: ActivationCheck }
  | { kind: "running"; text: string }
  | { kind: "done" }
  | { kind: "failed"; title: string; text: string; again: boolean };

const startText = "Reading the device…";
const start: Step = { kind: "reading", text: startText };

export const activation = createStore({
  open: false, device: null as ConnectedDevice | null, step: start as Step,
});

let turn = 0;
const closed = new Set<string | null>();

export const wasActivationClosed = (device: ConnectedDevice) => closed.has(device.serial);

export function closeActivation() {
  turn++;
  closed.add(activation.get().device?.serial ?? null);
  activation.set({ open: false });
}

/** Returns a function that shows a step, unless the dialog was closed or opened again since. */
function currentTurn() {
  const own = turn;
  const isCurrent = () => own === turn;
  const show = (step: Step) => { if (isCurrent()) activation.set({ step }); };
  return { isCurrent, show };
}

export async function openActivation(device: ConnectedDevice) {
  turn++;
  const { isCurrent, show } = currentTurn();
  activation.set({ open: true, device, step: start });
  try {
    const running = await get<ActivationJob>("activation");
    if (!isCurrent()) return;
    if (running.state === "running") return followActivation(running);
    if (!account.get().source) return show({ kind: "account" });
    const check = post<ActivationCheck>("activation/check");
    showReading(check);
    show({ kind: "confirm", found: await check });
  } catch (error) {
    show({ kind: "failed", title: "Cannot activate", text: messageOf(error), again: true });
  }
}

export function signInToActivate() {
  const { device } = activation.get();
  closeActivation();
  openSignIn(() => { if (device) openActivation(device); });
}

/** Shows what is being read until the check has ended. */
async function showReading(check: Promise<unknown>) {
  const { isCurrent, show } = currentTurn();
  let reading = true;
  const ended = () => { reading = false; };
  check.then(ended, ended);
  while (reading && isCurrent()) {
    try {
      const { step } = await get<{ step: string | null }>("activation/reading");
      if (reading) show({ kind: "reading", text: step ?? startText });
    } catch { /* The check itself reports what went wrong. */ }
    await pause(250);
  }
}

export async function startActivation(found: ActivationCheck) {
  const { show } = currentTurn();
  let job: ActivationJob;
  try { job = await post<ActivationJob>("activation/start", { id: found.id }); }
  catch (error) {
    return show({ kind: "failed", title: "Activation did not start", text: messageOf(error), again: false });
  }
  followActivation(job);
}

async function followActivation(job: ActivationJob) {
  const { show } = currentTurn();
  while (job.state === "running") {
    const text = job.step ?? "Starting";
    setTask("activation", { title: "Activating", detail: text });
    show({ kind: "running", text });
    await pause(400);
    // Keep following after the dialog is closed, so the details stay right.
    try { job = await get<ActivationJob>("activation"); }
    catch (error) { job = { state: "failed", error: messageOf(error) }; }
  }
  endTask("activation");
  if (job.state !== "done") {
    return show({ kind: "failed", title: "Activation failed", text: job.error ?? "", again: false });
  }
  show({ kind: "done" });
  const fresh = await loadDevice();
  if (fresh && navigation.get().shown?.serial === fresh.serial) navigation.set({ shown: fresh });
}
