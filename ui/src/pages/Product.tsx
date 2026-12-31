import { useEffect, useState } from "react";
import { Details, Problem } from "../components/common";
import { Icon } from "../components/Icon";
import { describeCheck, nameOf } from "../lib/format";
import type { ConnectedDevice } from "../lib/types";
import { openActivation } from "../state/activation";
import { devices } from "../state/devices";
import { describeRelease, firmware, loadFirmware } from "../state/firmware";
import { goBack, navigation, openProduct, refreshShown } from "../state/navigation";
import { ReleaseRow } from "./ReleaseRow";

/** The installed release, which may have to be looked up first. */
function InstalledRelease({ device }: { device: ConnectedDevice }) {
  const { checks } = firmware.use();
  const [found, setFound] = useState<string | null>(null);
  useEffect(() => {
    if (device.release || !device.firmware) return;
    let current = true;
    setFound(null);
    describeRelease(device).then(text => { if (current) setFound(text); });
    return () => { current = false; };
  }, [device, checks]);
  return device.release ?? (device.firmware ? found ?? "Checking…" : "Unknown");
}

function DeviceDetails({ device }: { device: ConnectedDevice }) {
  const activated = device.activated === null ? "Unknown" : device.activated ? "Yes" : "No";
  return (
    <section id="details" className="panel">
      <Details rows={[
        ["Firmware", <InstalledRelease device={device} />],
        ["Firmware module", device.firmware ?? "Unknown"],
        ["Activated", activated],
        ["Serial number", device.serial ?? "Unknown"],
        ["Board", device.board],
      ]} />
      {device.activates && device.activated === false && (
        <button className="main" onClick={() => openActivation(device)}>Activate</button>
      )}
    </section>
  );
}

function FirmwareList() {
  const { releases, error } = firmware.use();
  if (error) return <Problem text={error} />;
  if (!releases) return <p className="empty">Loading firmware…</p>;
  if (!releases.length) return <p className="empty">No firmware listed</p>;
  const latest = releases.find(release => release.listed);
  return (
    <ul>
      {releases.map(release => (
        <ReleaseRow key={release.version} release={release} latest={release === latest} />
      ))}
    </ul>
  );
}

export function Product({ product }: { product: string }) {
  const { shown } = navigation.use();
  const { reading } = devices.use();
  const { busy, checked, checkError } = firmware.use();
  return (
    <div id="product">
      <div className="head">
        <button id="back" aria-label="Back" onClick={goBack}><Icon name="back" /></button>
        <h1 id="name" className="name">{nameOf(product)}</h1>
        {shown && reading && <span id="reading" className="spinner" role="status" aria-label="Refreshing" />}
        {shown && (
          <button id="refresh-device" className="end" disabled={reading} onClick={refreshShown}>
            <Icon name="refresh" />Refresh
          </button>
        )}
      </div>
      {shown && <DeviceDetails device={shown} />}
      <div className="head">
        <span id="checked" className="muted" role="status">
          {checkError ? <Problem text={checkError} /> : checked !== null && describeCheck(checked)}
        </span>
        {shown && (
          <button id="get-firmware" className="link end" onClick={() => openProduct(product, null, shown)}>
            Download firmware files
          </button>
        )}
        <button id="check" className="end" disabled={busy} onClick={() => loadFirmware(product, shown, true)}>
          <Icon name="refresh" />Recheck firmware
        </button>
      </div>
      <section id="firmware" className="panel" aria-live="polite"><FirmwareList /></section>
    </div>
  );
}
