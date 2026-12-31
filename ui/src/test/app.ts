import { vi } from "vitest";
import type { ConnectedDevice, Release, Settings, UpdateJob } from "../lib/types";

export const device: ConnectedDevice = {
  board: "zv300 gl Ver.A", product: "zv300", loader: null, firmware: "10.00.59.41", activated: true,
  serial: "SERIAL1234", release: "01.00.0900", rollback: 1, port: "usb:1:7", updates: true, tried: true,
  activates: true,
};

export const release = (version: string, listed: boolean | null = true): Release =>
  ({ version, date: "2026-12-01", notes: "", listed });

export const settings: Settings = {
  find: true, choose: false, updates: true, beta: false, test: false, skipped: null, new_device_id: false,
  user_agent: null, proxy: null, downloads: 2,
};

export const job = (values: Partial<UpdateJob>): UpdateJob => ({ state: "running", version: "01.00.1500", ...values });

type Answer = unknown | ((body: string | undefined) => unknown);

/** Answers requests like the app does, by method and path. Returns what was asked. */
export function serve(answers: Record<string, Answer>) {
  const asked: { path: string; body?: string }[] = [];
  vi.stubGlobal("fetch", async (url: string, { method, body }: { method: string; body?: string }) => {
    const path = `${method} ${url.replace("/api/", "")}`;
    asked.push({ path, body });
    const answer = answers[path];
    if (answer === undefined) return { ok: false, json: async () => ({ error: `no answer for ${path}` }) };
    const value = typeof answer === "function" ? await answer(body) : answer;
    if (value instanceof Error) return { ok: false, json: async () => ({ error: value.message }) };
    return { ok: true, json: async () => value };
  });
  return asked;
}
