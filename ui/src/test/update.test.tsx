import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { UpdateDialog } from "../dialogs/UpdateDialog";
import type { UpdateJob } from "../lib/types";
import { followUpdate, openUpdate } from "../state/update";
import { device, job, release, serve } from "./app";

const dialog = () => document.getElementById("update") as HTMLDialogElement;
const follow = (values: Partial<UpdateJob>) => act(() => followUpdate(job(values)));
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));

test("an update starts only after it was agreed to", async () => {
  const asked = serve({ "POST update/start": new Error("wait for the running downloads or update first") });
  render(<UpdateDialog />);
  act(() => openUpdate({ ...device, tried: false }, release("01.00.1500", false)));
  expect(screen.getByText(/Nobody has tried an update/)).toBeTruthy();
  expect(screen.getByText(/DJI does not offer this version/)).toBeTruthy();
  expect(asked).toEqual([]);
  await press("Send to device");
  expect(JSON.parse(asked[0].body!)).toEqual({ product: "zv300", version: "01.00.1500", serial: "SERIAL1234" });
  expect(await screen.findByText("The update did not start")).toBeTruthy();
});

test("a raised rollback level has to be accepted before the install question", async () => {
  const asked = serve({
    "POST update/install": {}, "GET update": job({ state: "failed", error: "no luck", started: true }),
  });
  render(<UpdateDialog />);
  await follow({ state: "confirm", id: "key", warning: "This version raises the level." });
  expect(screen.getByText("Downgrade will not be possible")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Install" })).toBeNull();
  expect(document.activeElement?.textContent).toBe("Cancel");
  await press("Continue anyway");
  expect(document.activeElement?.textContent).toBe("Cancel");
  expect(asked).toEqual([]);
  await press("Install");
  expect(asked[0]).toEqual({ path: "POST update/install", body: '{"id":"key"}' });
  expect(await screen.findByText("The update failed")).toBeTruthy();
  expect(screen.getByText("no luck")).toBeTruthy();
});

test("an update that keeps the level only has the install question", async () => {
  const asked = serve({
    "POST update/cancel": {}, "GET update": job({ state: "failed", error: "stopped", started: false }),
  });
  render(<UpdateDialog />);
  await follow({ state: "confirm", id: "key", warning: null });
  expect(screen.getByText("Install 01.00.1500?")).toBeTruthy();
  await press("Cancel");
  expect(await screen.findByText("Nothing was installed")).toBeTruthy();
  expect(asked.map(({ path }) => path)).toEqual(["POST update/cancel", "GET update"]);
});

test("a running update cannot be closed", async () => {
  let current = job({ phase: "install", step: "Writing", percent: 40 });
  serve({ "GET update": () => current });
  render(<UpdateDialog />);
  act(() => { followUpdate(current); });
  expect(screen.getByText("Writing · 40%")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  expect(document.getElementById("update-close")!.hidden).toBe(true);
  act(() => dialog().close());
  expect(dialog().open).toBe(true);
  current = job({ state: "done" });
  await waitFor(() => expect(screen.getByText("Updated")).toBeTruthy());
  await press("Done");
  expect(dialog().open).toBe(false);
});

test("the install question can be answered again when the answer did not arrive", async () => {
  const waiting = job({ state: "confirm", id: "key", warning: null });
  serve({ "POST update/install": new Error("lost"), "GET update": waiting });
  render(<UpdateDialog />);
  await follow(waiting);
  await press("Install");
  await waitFor(() => expect(screen.getByRole<HTMLButtonElement>("button", { name: "Install" }).disabled).toBe(false));
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Cancel" }).disabled).toBe(false);
});

test("a cancelled update cannot be continued", async () => {
  serve({ "POST update/cancel": () => new Promise(() => {}) });
  render(<UpdateDialog />);
  await follow({ state: "confirm", id: "key", warning: "This version raises the level." });
  await press("Cancel");
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Continue anyway" }).disabled).toBe(true);
});
