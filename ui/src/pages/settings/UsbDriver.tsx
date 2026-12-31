import { useState } from "react";
import { Problem } from "../../components/common";
import { post } from "../../lib/api";
import type { DriverChoice, WindowsAccess } from "../../lib/types";
import { forgetPorts } from "../../state/devices";
import { refreshStatus } from "../../state/settings";
import { checkZadig, downloadZadig, openZadig, runZadig, updateZadig, zadig } from "../../state/zadig";
import { Row } from "./common";

const driverNames: Record<DriverChoice, string> = { auto: "Automatic", winusb: "WinUSB", dji: "DJI Assistant 2" };

function ZadigButtons() {
  const { saved, newer, busy, error } = zadig.use();
  const button = (text: string, label: string, action: () => Promise<void>) => (
    <button key={text} onClick={() => runZadig(label, action)}>{text}</button>
  );
  const buttons = () => {
    if (busy) return <button disabled>{busy}</button>;
    if (!saved) return button("Download Zadig", "Downloading…", downloadZadig);
    if (newer) {
      return [
        button(`Update to ${newer} and open`, "Downloading…", updateZadig),
        button(`Open ${saved}`, "Opening…", openZadig),
      ];
    }
    return button("Open Zadig", "Opening…", checkZadig);
  };
  return (
    <>
      <span className="choices">
        {buttons()}
        {error && saved && !busy && button("Download again", "Downloading…", downloadZadig)}
      </span>
      <Problem text={error} />
    </>
  );
}

function stepsFor({ chosen, kind, interface: number }: WindowsAccess) {
  if (chosen !== "dji") {
    return [
      "Close DJI Assistant 2, then open Zadig and allow it to make changes.",
      `Pick BULK Interface (Interface ${number}) in the list. Leave the other interfaces alone.`,
      "If it is not in the list, choose Options > List All Devices.",
      "Choose WinUSB on the right of the arrow, then Replace Driver or Install Driver.",
      "Reconnect the device.",
    ];
  }
  if (kind === "winusb") {
    return [
      "Open Device Manager and expand Universal Serial Bus devices.",
      `Open BULK Interface (Interface ${number}) and choose Driver > Roll Back Driver.`,
      "Reconnect the device.",
    ];
  }
  return ["Install DJI Assistant 2 (Consumer Drones Series), which brings the driver.", "Reconnect the device."];
}

/** Shows which driver Windows has for the device, and how to get the chosen one. */
export function DriverStatus({ access }: { access: WindowsAccess }) {
  // The choice whose steps are open, so they stay open when the status is updated.
  const [open, setOpen] = useState<DriverChoice | null>(null);
  const { state, chosen, kind, interface: number, driver } = access;
  if (state === "unknown") return <Row name="USB driver" value="Connect a device to check" />;
  if (state === "ready") return <Row name="USB driver" value={kind ? driverNames[kind] : ""} state="good" />;
  const value = chosen === "auto" ? "Missing" : `${driverNames[chosen]} missing`;
  return (
    <>
      <Row name="USB driver" value={value} state="bad" title={`Interface ${number} uses ${driver ?? "no driver"}`}>
        <button onClick={() => setOpen(open === chosen ? null : chosen)}>Show steps</button>
      </Row>
      <li hidden={open !== chosen}>
        {kind && (
          <p>
            The device already has a driver that works, {driverNames[kind]}. Choose Automatic below to use it, or
            replace it:
          </p>
        )}
        <ol>{stepsFor(access).map(text => <li key={text}>{text}</li>)}</ol>
        {chosen !== "dji" && <ZadigButtons />}
        {chosen === "auto" && <p>Installing DJI Assistant 2 instead also brings a driver that works.</p>}
      </li>
    </>
  );
}

/** Lets the user choose the driver on Windows. */
export function DriverOption({ access }: { access: WindowsAccess }) {
  const [chosen, setChosen] = useState(access.chosen);
  const [busy, setBusy] = useState(false);
  const choose = async (value: string) => {
    setBusy(true);
    try {
      setChosen((await post<WindowsAccess>(`settings/driver/${value}`)).chosen);
      // It is tried with this driver.
      forgetPorts();
    } catch { /* The old choice stays. */ }
    setBusy(false);
    refreshStatus();
  };
  return (
    <li className="row">
      <span className="grow">USB driver</span>
      <span className="choices" role="group" aria-label="USB driver">
        {Object.entries(driverNames).map(([value, text]) => (
          <button key={value} aria-pressed={value === chosen} disabled={busy} onClick={() => choose(value)}>
            {text}
          </button>
        ))}
      </span>
    </li>
  );
}
