import { useState } from "react";
import { Icon } from "../../components/Icon";
import { loadDevice } from "../../state/devices";
import { closeSettings } from "../../state/navigation";
import { showSettings } from "../../state/settings";
import { DeviceRows, DownloadRows, ReleaseRows, RequestRows, StatusRows, StorageRows } from "./sections";

export function SettingsPage() {
  const [busy, setBusy] = useState(false);
  const check = async () => {
    setBusy(true);
    await loadDevice();
    await showSettings();
    setBusy(false);
  };
  return (
    <div id="settings">
      <div className="head">
        <button id="settings-back" aria-label="Back" onClick={closeSettings}><Icon name="back" /></button>
        <h1 className="name">Settings</h1>
        <button id="check-status" className="end" disabled={busy} onClick={check}>
          <Icon name="refresh" />Check again
        </button>
      </div>
      <section className="panel" aria-label="Status">
        <ul id="status-rows" aria-live="polite"><StatusRows /></ul>
      </section>
      <div className="head"><h2>Devices</h2></div>
      <section className="panel"><ul id="device-rows"><DeviceRows /></ul></section>
      <div className="head"><h2>Downloads</h2></div>
      <section className="panel"><ul id="download-rows"><DownloadRows /></ul></section>
      <div className="head"><h2>Storage</h2></div>
      <section className="panel"><ul id="storage-rows" aria-live="polite"><StorageRows /></ul></section>
      <div className="head"><h2>Web requests</h2></div>
      <section className="panel"><ul id="request-rows" aria-live="polite"><RequestRows /></ul></section>
      <div className="head"><h2>App updates</h2></div>
      <section className="panel"><ul id="release-rows" aria-live="polite"><ReleaseRows /></ul></section>
    </div>
  );
}
