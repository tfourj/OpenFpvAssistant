import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { App } from "../App";
import { devices } from "../state/devices";
import { checkRollback } from "../state/firmware";
import { closeProduct, openProduct } from "../state/navigation";
import { device, release, serve } from "./app";

const lists = {
  "GET firmware/zv300": {
    releases: [release("01.00.1500"), release("01.00.0900"), release("01.00.0600"), release("01.00.0300", false)],
    checked: 1, error: null,
  },
  "GET firmware/zv300/downloads": {
    versions: { "01.00.1500": true, "01.00.0600": true, "01.00.0900": false },
    levels: { "01.00.1500": 2, "01.00.0600": 0 }, show: "Show in Finder",
  },
};

const row = (version: string) => within(screen.getByText(version, { selector: ".version" }).closest("li")!);

async function openList(shown: typeof device | null) {
  devices.set({ connected: device, view: { kind: "device" } });
  render(<App />);
  openProduct("zv300", shown);
  await screen.findByText("01.00.1500", { selector: ".version" });
}

test("a rollback level is compared with the device", () => {
  expect(checkRollback(undefined, 1)).toMatchObject({ blocked: false, text: "" });
  expect(checkRollback(0, null)).toMatchObject({ blocked: false, text: "" });
  expect(checkRollback(1, 1)).toMatchObject({ blocked: false, text: "" });
  expect(checkRollback(2, 1)).toMatchObject({ blocked: false, text: "No downgrade after this" });
  expect(checkRollback(0, 1)).toMatchObject({ blocked: true, text: "Blocked, device needs 1" });
});

test("versions the device refuses cannot be installed", async () => {
  serve(lists);
  await openList(device);
  await waitFor(() => expect(row("01.00.0900").getByText("Installed")).toBeTruthy());
  expect(row("01.00.1500").getByText("Latest")).toBeTruthy();
  expect(row("01.00.1500").getByText("Rollback: 2").className).toContain("raised");
  expect(row("01.00.1500").getByRole<HTMLButtonElement>("button").disabled).toBe(false);
  expect(row("01.00.0600").getByText("Rollback: 0").className).not.toContain("raised");
  expect(row("01.00.0600").getByRole<HTMLButtonElement>("button").disabled).toBe(true);
  expect(row("01.00.0900").getByRole("button").textContent).toBe("Download & Install");
  expect(row("01.00.0300").queryByRole("button")).toBeNull();
});

test("files of a version are managed without a device", async () => {
  const asked = serve({
    ...lists, "POST firmware/zv300/remove/01.00.1500": {}, "GET downloads": { downloads: [] },
    "POST firmware/zv300/show/01.00.1500": new Error("it is gone"),
  });
  await openList(null);
  const buttons = (version: string) => row(version).getAllByRole("button").map(button => button.textContent);
  expect(buttons("01.00.1500")).toEqual(["Show in Finder", "Re-download", "Remove"]);
  expect(buttons("01.00.0900")).toEqual(["Continue download", "Remove"]);

  await userEvent.click(row("01.00.1500").getByText("Show in Finder"));
  expect(await row("01.00.1500").findByText("it is gone")).toBeTruthy();

  const wasRemoved = () => asked.some(({ path }) => path.includes("/remove/"));
  await userEvent.click(row("01.00.1500").getByText("Remove"));
  expect(wasRemoved()).toBe(false);
  await userEvent.click(row("01.00.1500").getByText("Confirm remove"));
  await waitFor(() => expect(wasRemoved()).toBe(true));
});

test("a failed check keeps the list", async () => {
  serve({ ...lists, "POST firmware/zv300/check": new Error("DJI does not answer") });
  await openList(device);
  await userEvent.click(screen.getByText("Recheck firmware"));
  expect(await screen.findByText("DJI does not answer")).toBeTruthy();
  expect(row("01.00.1500")).toBeTruthy();
});

test("a running download is shown as a task and can be cancelled", async () => {
  const download = {
    id: "x", product: "zv300", version: "01.00.0900", state: "running", done: 5e6, total: 1e7, speed: 1e6,
  };
  const asked = serve({
    ...lists, "POST firmware/zv300/download/01.00.0900": { downloads: [download] },
    "GET downloads": { downloads: [download] },
    "POST downloads/cancel/x": { downloads: [{ ...download, state: "stopped" }] },
  });
  await openList(null);
  await userEvent.click(row("01.00.0900").getByText("Continue download"));
  await waitFor(() => expect(row("01.00.0900").getByRole("button").textContent).toBe("Downloading"));
  expect(row("01.00.0900").getByRole<HTMLButtonElement>("button").disabled).toBe(true);
  expect(document.getElementById("task-percent")!.textContent).toBe("50%");
  await userEvent.click(document.getElementById("task-toggle")!);
  expect(screen.getByText("DJI Goggles N3 · 5.0 MB of 10.0 MB · 1.0 MB/s, 5 s left")).toBeTruthy();
  await userEvent.click(screen.getByLabelText("Cancel: Downloading 01.00.0900"));
  expect(asked.some(({ path }) => path === "POST downloads/cancel/x")).toBe(true);
  expect(document.getElementById("task-title")!.textContent).toBe("Download 01.00.0900 cancelled");
  expect(document.getElementById("task-panel")!.hidden).toBe(false);
});

test("an import goes on while another page is open", async () => {
  let answer = (_: unknown) => {};
  serve({ ...lists, "POST firmware-import": () => new Promise(resolve => { answer = resolve; }) });
  render(<App />);
  await userEvent.upload(document.querySelector<HTMLInputElement>("#import-files")!, new File(["x"], "a.cfg.sig"));
  const button = () => screen.getByRole<HTMLButtonElement>("button", { name: "Import files" });
  expect(button().disabled).toBe(true);
  act(() => openProduct("zv300"));
  act(() => closeProduct());
  expect(button().disabled).toBe(true);
  act(() => openProduct("zv300"));
  await act(async () => answer(new Error("a file is missing")));
  act(() => closeProduct());
  expect(await screen.findByText("a file is missing")).toBeTruthy();
  expect(button().disabled).toBe(false);
});
