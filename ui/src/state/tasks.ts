import { get, post } from "../lib/api";
import { megabytes, nameOf, pause, timeLeft } from "../lib/format";
import { createStore } from "../lib/store";
import type { Download, JobState } from "../lib/types";
import { refreshSaved } from "./firmware";

export interface Task {
  key: string;
  title: string;
  detail?: string;
  state: JobState;
  percent?: number | null;
  cancel?: () => void;
}

/** Everything that runs, and the downloads among it. */
export const tasks = createStore({ list: [] as Task[], downloads: [] as Download[], open: false });

let polling = false;
let count = 0;
let tidyTimer: ReturnType<typeof setTimeout> | undefined;

const downloadStates: Partial<Record<JobState, string>> = {
  waiting: "Waiting", stopping: "Stopping", stopped: "Cancelled", done: "Saved and verified",
};
const downloadTitles: Partial<Record<JobState, string>> = {
  running: "Downloading", stopping: "Downloading", done: "Downloaded",
};

export const isActive = (task: { state: JobState }) => ["waiting", "running", "stopping"].includes(task.state);

export const showTasks = (open: boolean) => {
  if (tasks.get().open !== open) tasks.set({ open });
};

function setList(list: Task[]) {
  tasks.set({ list, open: tasks.get().open && list.length > 0 });
  // Failures stay until they were seen.
  clearTimeout(tidyTimer);
  const isOver = list.length > 0 && !list.some(task => isActive(task) || task.state === "failed");
  if (isOver) tidyTimer = setTimeout(tidyTasks, 6000);
}

function tidyTasks() {
  if (tasks.get().open) tidyTimer = setTimeout(tidyTasks, 6000);
  else changeDownloads("clear");
}

/** Replaces the task with the same key in its place, or adds it. */
function withTask(list: Task[], task: Task) {
  return list.some(({ key }) => key === task.key) ? list.map(old => old.key === task.key ? task : old)
    : [...list, task];
}

export function setTask(key: string, task: Omit<Task, "key" | "state">) {
  setList(withTask(tasks.get().list, { key, state: "running", ...task }));
}

export function endTask(key: string) {
  const { list } = tasks.get();
  if (list.some(task => task.key === key)) setList(list.filter(task => task.key !== key));
}

/** Shows a request as a task, but only once it takes noticeably long. */
export async function during<T>(title: string, promise: Promise<T>): Promise<T> {
  const key = `request-${++count}`;
  const timer = setTimeout(() => setTask(key, { title }), 300);
  try { return await promise; }
  finally {
    clearTimeout(timer);
    endTask(key);
  }
}

function describeProgress({ done, total, speed }: Download) {
  if (!total) return "Starting";
  const amount = `${megabytes(done)} of ${megabytes(total)}`;
  if (speed === null || done === total) return amount;
  if (!speed) return `${amount} · Waiting for data`;
  const pace = `${megabytes(speed)}/s, ${timeLeft((total - done) / speed)}`;
  // Stays on one line.
  return `${amount} · ${pace.replaceAll(" ", "\u00a0")}`;
}

function describeDownload(download: Download): Task {
  const { id, product, version, state, done, total, error } = download;
  return {
    key: id,
    title: `${downloadTitles[state] ?? "Download"} ${version}`,
    detail: [nameOf(product), error ?? downloadStates[state] ?? describeProgress(download)].join(" · "),
    state,
    percent: total ? Math.floor(done * 100 / total) : null,
    cancel: ["waiting", "running"].includes(state) ? () => { changeDownloads(`cancel/${id}`); } : undefined,
  };
}

export function showDownloads(downloads: Download[]) {
  const before = tasks.get().downloads;
  const describe = (list: Download[]) => JSON.stringify(list.map(d => [d.id, d.state]));
  const gone = new Set(before.map(d => d.id).filter(id => !downloads.some(d => d.id === id)));
  tasks.set({ downloads });
  const kept = tasks.get().list.filter(task => !gone.has(task.key));
  setList(downloads.map(describeDownload).reduce(withTask, kept));
  if (describe(downloads) !== describe(before)) refreshSaved();
  if (downloads.some(isActive)) pollDownloads();
}

async function pollDownloads() {
  if (polling) return;
  polling = true;
  await pause(500);
  let list = tasks.get().downloads;
  try { list = (await get<{ downloads: Download[] }>("downloads")).downloads; } catch { /* Asked again below. */ }
  polling = false;
  showDownloads(list);
}

export async function changeDownloads(path: string) {
  try { showDownloads((await post<{ downloads: Download[] }>(`downloads/${path}`)).downloads); }
  catch { /* The next reading tells. */ }
}

export async function loadDownloads() {
  try { showDownloads((await get<{ downloads: Download[] }>("downloads")).downloads); }
  catch { /* There is nothing to show then. */ }
}
