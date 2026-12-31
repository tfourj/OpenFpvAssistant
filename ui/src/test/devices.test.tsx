import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { App } from "../App";
import { devices, loadDevice } from "../state/devices";
import { navigation, openProduct } from "../state/navigation";
import { device, serve } from "./app";

const { port, updates, tried, activates, ...info } = device;
const found = { device: info, port, updates, tried, activates, demo: false };
const nothing = { ...found, device: null, port: null };
const plugged = { busy: false, ports: [{ name: "usb:1:7", kind: "usb", product: 0x1020 }] };

test("a connected device keeps its card with a spinner while it is read again", async () => {
  serve({ "GET device": found, "GET device/ports": plugged });
  render(<App />);
  await act(() => loadDevice());
  const list = document.getElementById("devices")!;
  expect(list.className).toBe("cards");
  await userEvent.click(screen.getByText("Refresh"));
  expect(list.className).toBe("cards reading");
  expect(list.querySelector(".card .spinner")).toBeTruthy();
  await waitFor(() => expect(list.className).toBe("cards"));
});

test("the page of a device closes when a refresh does not find it", async () => {
  const answers: Record<string, unknown> = { "GET device": found, "GET device/ports": plugged };
  serve(answers);
  render(<App />);
  await act(() => loadDevice());
  act(() => openProduct("zv300", devices.get().connected));
  answers["GET device"] = nothing;
  await userEvent.click(screen.getByText("Refresh"));
  await waitFor(() => expect(navigation.get().page).toBe("home"));
  expect(screen.getByText("Waiting for a device")).toBeTruthy();
});

test("a device that is not activated opens the activation once", async () => {
  serve({ "GET activation": { state: "idle" } });
  render(<App />);
  const fresh = { ...device, serial: "NEW", activated: false };
  act(() => openProduct("zv300", fresh));
  expect(await screen.findByText("Activation needs your DJI account.")).toBeTruthy();
  const dialog = document.getElementById("activation") as HTMLDialogElement;
  await userEvent.click(document.getElementById("activation-close")!);
  expect(dialog.open).toBe(false);
  act(() => openProduct("zv300", fresh));
  expect(dialog.open).toBe(false);
  await userEvent.click(screen.getByRole("button", { name: "Activate" }));
  expect(dialog.open).toBe(true);
});
