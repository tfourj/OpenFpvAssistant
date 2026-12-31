import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { App } from "../App";
import type { UsbAccess } from "../lib/types";
import { openSettings } from "../state/navigation";
import { serve, settings } from "./app";

const storage = {
  firmware: 2e9, versions: 1, assistant: 3e6, cache: 5e3, logs: 0, zadig: 0, free: 5e10, folder: "/firmware",
  show: "Show in Finder",
};

function open(access: UsbAccess, more: Record<string, unknown> = {}) {
  const asked = serve({
    "GET assistant": { ready: true, source: "saved" }, "GET account": { source: null, available: [], names: {} },
    "GET device/access": access, "GET settings": settings, "GET storage": storage, ...more,
  });
  render(<App />);
  openSettings();
  return asked;
}

const rowOf = async (text: string) => within((await screen.findByText(text)).closest("li")!);

test("status, storage and options are listed", async () => {
  const asked = open(null, { "POST settings/choose/on": { ...settings, choose: true } });
  expect((await rowOf("Saved in the app")).getByText("Files from DJI")).toBeTruthy();
  expect((await rowOf("Firmware")).getByText("1 version, 2.0 GB")).toBeTruthy();
  expect((await rowOf("Version lists")).getByRole("button", { name: "Clear" })).toBeTruthy();
  expect((await rowOf("DJI account")).getByRole("button", { name: "Sign in" })).toBeTruthy();
  expect(screen.queryByText("USB access")).toBeNull();
  await userEvent.click(screen.getByLabelText("Choose device manually"));
  expect(asked.some(({ path }) => path === "POST settings/choose/on")).toBe(true);
});

test("an option that cannot be saved goes back", async () => {
  open(null);
  const option = await screen.findByLabelText<HTMLInputElement>("Include beta versions");
  await userEvent.click(option);
  await waitFor(() => expect(option.disabled).toBe(false));
  expect(option.checked).toBe(false);
});

test("the number of downloads can be chosen", async () => {
  open(null, { "POST settings/downloads/4": { ...settings, downloads: 4 } });
  const row = await rowOf("Downloads at once");
  const button = (name: string) => row.getByRole<HTMLButtonElement>("button", { name });
  expect(button("2").getAttribute("aria-pressed")).toBe("true");
  await userEvent.click(button("4"));
  await waitFor(() => expect(button("4").getAttribute("aria-pressed")).toBe("true"));
  // One that cannot be saved does not count.
  await userEvent.click(button("1"));
  await waitFor(() => expect(button("1").disabled).toBe(false));
  expect(button("4").getAttribute("aria-pressed")).toBe("true");
});

test("a proxy that is refused can be corrected", async () => {
  open(null, {
    "POST settings/proxy": (body: string) =>
      body.includes("bad") ? new Error("not a proxy") : { ...settings, proxy: "127.0.0.1:8080" },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Change Proxy" }));
  const input = screen.getByRole("textbox", { name: "Proxy" });
  await userEvent.type(input, "bad{Enter}");
  expect(await screen.findByText("not a proxy")).toBeTruthy();
  await userEvent.clear(input);
  await userEvent.type(input, "127.0.0.1:8080{Enter}");
  expect((await rowOf("Proxy")).getByText("127.0.0.1:8080")).toBeTruthy();
  expect((document.getElementById("request") as HTMLDialogElement).open).toBe(false);
});

test("linux offers to allow access", async () => {
  const access = { system: "linux", state: "missing", command: "sudo something" } as const;
  open(access, { "POST device/access/allow": new Error("it was refused") });
  await userEvent.click(await screen.findByRole("button", { name: "Allow…" }));
  await userEvent.click(screen.getByRole("button", { name: "Allow" }));
  expect(await screen.findByText("it was refused")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Do it manually" }));
  expect(screen.getByText("sudo something")).toBeTruthy();
});

test("windows shows the steps and zadig for a missing driver", async () => {
  open(
    { system: "windows", state: "missing", chosen: "auto", kind: null, interface: 3, driver: null },
    { "GET zadig": { saved: "2.9" }, "POST zadig/check": { newer: "3.0" } },
  );
  await userEvent.click(await screen.findByRole("button", { name: "Show steps" }));
  expect(screen.getByText(/Pick BULK Interface \(Interface 3\)/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Open Zadig" }));
  expect(await screen.findByRole("button", { name: "Update to 3.0 and open" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Open 2.9" })).toBeTruthy();
});
