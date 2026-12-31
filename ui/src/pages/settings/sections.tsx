import { useState } from "react";
import { IconButton } from "../../components/Icon";
import { RequestDialog, type RequestOption } from "../../dialogs/RequestDialog";
import { get, messageOf, post } from "../../lib/api";
import { appVersion, bytes, nameOf } from "../../lib/format";
import type { Account, FilesJob, LinuxAccess, Settings, Storage, UsbAccess } from "../../lib/types";
import { openAccess } from "../../state/access";
import { nameOfAccount, openSignIn } from "../../state/account";
import { applyOptions, devices } from "../../state/devices";
import { openFiles } from "../../state/files";
import { findNewer, openRelease, release } from "../../state/release";
import { showSettings, useSection } from "../../state/settings";
import { loadZadig } from "../../state/zadig";
import { ChoiceRow, ErrorRow, OptionRow, Row, Value, type ValueState } from "./common";
import { DriverOption, DriverStatus } from "./UsbDriver";

const fileSources = { installed: "From DJI Assistant 2", saved: "Saved in the app", chosen: "From your own copy" };

const accessStates: Record<LinuxAccess["state"], [string, ValueState]> = {
  ready: ["Allowed", "good"], reconnect: ["Reconnect the device", "bad"], missing: ["udev rule missing", "bad"],
};

async function loadStatus() {
  const [files, account, access] = await Promise.all([
    get<FilesJob>("assistant"), get<Account>("account"), get<UsbAccess>("device/access"),
  ]);
  if (access?.system === "windows" && access.state === "missing") await loadZadig();
  return { files, account, access };
}

/** Shows whether Linux lets the app open devices. Other systems need nothing. */
function AccessRow({ access }: { access: LinuxAccess }) {
  const [value, state] = accessStates[access.state];
  return (
    <Row name="USB access" value={value} state={state}>
      {access.state === "missing" && <button onClick={() => openAccess(access)}>Allow…</button>}
    </Row>
  );
}

export function StatusRows() {
  const { value, error } = useSection("status", loadStatus);
  const { connected } = devices.use();
  if (error) return <ErrorRow text={error} />;
  if (!value) return null;
  const { files, account, access } = value;
  return (
    <>
      {connected ? <Row name="Device" value={nameOf(connected.product)} state="good" />
        : <Row name="Device" value="Not connected" />}
      {access?.system === "windows" && <DriverStatus access={access} />}
      {access?.system === "linux" && <AccessRow access={access} />}
      {files.ready ? <Row name="Files from DJI" value={files.source ? fileSources[files.source] : ""} state="good" />
        : <Row name="Files from DJI" value="Missing" state="bad"><button onClick={openFiles}>Add</button></Row>}
      {account.source ? <Row name="DJI account" value={nameOfAccount(account, account.source)} state="good" />
        : (
          <Row name="DJI account" value="Not signed in">
            <button onClick={() => openSignIn(showSettings)}>Sign in</button>
          </Row>
        )}
    </>
  );
}

async function loadDeviceOptions() {
  const [settings, access] = await Promise.all([get<Settings>("settings"), get<UsbAccess>("device/access")]);
  applyOptions(settings);
  return { settings, access };
}

export function DeviceRows() {
  const { value, error } = useSection("devices", loadDeviceOptions);
  if (error) return <ErrorRow text={error} />;
  if (!value) return null;
  const { settings, access } = value;
  return (
    <>
      <OptionRow name="find" text="Find devices automatically" on={settings.find} onChanged={applyOptions} />
      <OptionRow name="choose" text="Choose device manually" on={settings.choose} onChanged={applyOptions} />
      {access?.system === "windows" && <DriverOption access={access} />}
    </>
  );
}

const downloadCounts = ["1", "2", "3", "4"].map((count): [string, string] => [count, count]);

const chooseDownloads = async (count: string) =>
  String((await post<Settings>(`settings/downloads/${count}`)).downloads);

export function DownloadRows() {
  const { value: settings, error } = useSection("downloads", loadSettings);
  if (error) return <ErrorRow text={error} />;
  if (!settings) return null;
  return (
    <ChoiceRow
      text="Downloads at once" choices={downloadCounts} chosen={String(settings.downloads)} onChoose={chooseDownloads}
    />
  );
}

const loadStorage = () => get<Storage>("storage");

export function StorageRows() {
  const { value: storage, error, run } = useSection("storage", loadStorage);
  if (error) return <ErrorRow text={error} />;
  if (!storage) return null;
  const { firmware, versions, assistant, cache, logs, zadig, free, folder, show } = storage;
  const open = () => run(async () => {
    await post("storage/show");
    return loadStorage();
  });
  const clear = (kind: string) => (
    // The page shows the size of what is left.
    <button onClick={() => run(() => post<Storage>(`storage/clear/${kind}`))}>Clear</button>
  );
  const count = versions === 1 ? "1 version" : `${versions} versions`;
  return (
    <>
      <Row name="Firmware" value={versions ? `${count}, ${bytes(firmware)}` : "Empty"} title={folder}>
        <IconButton icon="folder" className="show" onClick={open}>{show}</IconButton>
      </Row>
      <Row name="Files from DJI" value={bytes(assistant)} />
      <Row name="Version lists" value={bytes(cache)}>{cache > 0 && clear("cache")}</Row>
      <Row name="Logs" value={bytes(logs)}>{logs > 0 && clear("logs")}</Row>
      {zadig > 0 && <Row name="Zadig" value={bytes(zadig)}>{clear("zadig")}</Row>}
      <Row name="Free space" value={bytes(free)} />
    </>
  );
}

const loadSettings = () => get<Settings>("settings");

export function RequestRows() {
  const { value: settings, error, run } = useSection("requests", loadSettings);
  const [option, setOption] = useState<RequestOption | null>(null);
  if (error) return <ErrorRow text={error} />;
  if (!settings) return null;
  const change = (chosen: RequestOption) => (
    <button aria-label={`Change ${chosen.title}`} onClick={() => setOption(chosen)}>Change</button>
  );
  const saved = (values: Settings) => {
    setOption(null);
    run(async () => values);
  };
  const { user_agent, proxy } = settings;
  const note = "The captcha page does not use the proxy.";
  return (
    <>
      <Row name="User agent" value={user_agent ?? "Default"}>
        {change({ name: "user_agent", title: "User agent", value: user_agent, placeholder: "Default" })}
      </Row>
      <Row name="Proxy" value={proxy ?? "Not set"}>
        {change({ name: "proxy", title: "Proxy", value: proxy, placeholder: "127.0.0.1:8080", note })}
      </Row>
      <OptionRow name="new_device_id" text="New device ID for each sign in" on={settings.new_device_id} />
      <RequestDialog option={option} onSaved={saved} onClose={() => setOption(null)} />
    </>
  );
}

function VersionRow() {
  const { found } = release.use();
  const [status, setStatus] = useState<{ text: string; state?: ValueState } | null>(null);
  const [busy, setBusy] = useState(false);
  const check = async () => {
    setBusy(true);
    setStatus({ text: "Checking…" });
    try { setStatus(await findNewer() ? null : { text: "Up to date", state: "good" }); }
    catch (error) { setStatus({ text: messageOf(error), state: "bad" }); }
    setBusy(false);
  };
  const shown = status ?? (found ? { text: `${found} is available`, state: "good" as const } : { text: "" });
  return (
    <li className="row">
      <span className="grow">{appVersion()}</span>
      <Value {...shown} />
      <span className="actions">
        {found && <button onClick={() => openRelease(found)}>Open on GitHub</button>}
        <button disabled={busy} onClick={check}>Check now</button>
      </span>
    </li>
  );
}

export function ReleaseRows() {
  const { value: settings, error } = useSection("releases", loadSettings);
  if (error) return <ErrorRow text={error} />;
  if (!settings) return null;
  const { test, updates, beta } = settings;
  return (
    <>
      <VersionRow />
      {test ? <Row name="Check on start" value="Off in test builds" />
        : <OptionRow name="updates" text="Check on start" on={updates} />}
      <OptionRow
        name="beta" text="Include beta versions" on={beta} onChanged={() => release.set({ found: null })}
      />
    </>
  );
}
