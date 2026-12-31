import { useEffect, useState, type ComponentProps } from "react";
import { Problem } from "../components/common";
import { IconButton } from "../components/Icon";
import { messageOf, post } from "../lib/api";
import type { ConnectedDevice, Download, Release } from "../lib/types";
import { devices } from "../state/devices";
import { checkRollback, firmware, refreshSaved, type Rollback } from "../state/firmware";
import { navigation } from "../state/navigation";
import { isActive, loadDownloads, showDownloads, tasks } from "../state/tasks";
import { openUpdate } from "../state/update";

const rollbackHelp = "Anti-rollback level. Once a version is installed, the device refuses versions with a lower level,"
  + " so you cannot go back to them.";

/** Red for every level above 0, since the device refuses lower ones once such a version is installed. */
const RollbackPill = ({ level }: { level: number }) => (
  <span className={level > 0 ? "pill level raised" : "pill level"} tabIndex={0}>
    {`Rollback: ${level}`}
    <span className="tip" role="tooltip">{rollbackHelp}</span>
  </span>
);

interface InstallProps {
  device: ConnectedDevice;
  release: Release;
  rollback: Rollback;
  saved: boolean;
}

function InstallButton({ device, release, rollback, saved }: InstallProps) {
  const text = saved ? "Install" : "Download & Install";
  return (
    <IconButton
      icon="install"
      className="get"
      aria-label={`${text} ${release.version}`}
      disabled={rollback.blocked}
      onClick={() => openUpdate(device, release)}
    >
      {text}
    </IconButton>
  );
}

/** Has to be clicked twice, the second time within four seconds. */
function RemoveButton({ version, onRemove }: { version: string; onRemove: () => void }) {
  const [asking, setAsking] = useState(false);
  useEffect(() => {
    if (!asking) return;
    const timer = setTimeout(() => setAsking(false), 4000);
    return () => clearTimeout(timer);
  }, [asking]);
  const text = asking ? "Confirm remove" : "Remove";
  const click = () => {
    setAsking(!asking);
    if (asking) onRemove();
  };
  return (
    <IconButton
      icon="remove"
      className={asking ? "danger asking" : "danger"}
      aria-label={`${text} ${version}`}
      onClick={click}
    >
      {text}
    </IconButton>
  );
}

interface FileProps {
  product: string;
  release: Release;
  /** Whether the saved files are complete, undefined if there are none. */
  saved: boolean | undefined;
  onError: (text: string | null) => void;
}

/** The buttons for the files of a version. An incomplete one can be continued or removed. */
function FileButtons({ product, release: { version, listed }, saved, onError }: FileProps) {
  const { downloads } = tasks.use();
  const { showLabel } = firmware.use();
  const run = async (action: () => Promise<unknown>) => {
    onError(null);
    try { await action(); }
    catch (error) { onError(messageOf(error)); }
  };
  const send = <T,>(action: string) => post<T>(`firmware/${product}/${action}/${version}`);
  const download = (action: string) => () => run(async () =>
    showDownloads((await send<{ downloads: Download[] }>(action)).downloads));
  const remove = () => run(async () => {
    await send("remove");
    await loadDownloads();
    await refreshSaved();
  });
  const label = (text: string): Pick<ComponentProps<"button">, "aria-label"> & { children: string } =>
    ({ "aria-label": `${text} ${version}`, children: text });

  const queued = downloads.find(d => d.product === product && d.version === version && isActive(d));
  if (queued) {
    const text = queued.state === "waiting" ? "Waiting" : "Downloading";
    return <IconButton icon="download" className="get" disabled {...label(text)} />;
  }
  if (saved === undefined) {
    return <IconButton icon="download" className="get" onClick={download("download")} {...label("Download")} />;
  }
  return (
    <>
      {saved && (
        <IconButton icon="folder" className="show" onClick={() => run(() => send("show"))} {...label(showLabel)} />
      )}
      {listed && saved && (
        <IconButton icon="refresh" className="get" onClick={download("download-again")} {...label("Re-download")} />
      )}
      {listed && !saved && (
        <IconButton icon="download" className="get" onClick={download("download")} {...label("Continue download")} />
      )}
      <RemoveButton version={version} onRemove={remove} />
    </>
  );
}

export function ReleaseRow({ release, latest }: { release: Release; latest: boolean }) {
  const { product, shown } = navigation.use();
  const { connected } = devices.use();
  const { saved, levels, installed } = firmware.use();
  const [error, setError] = useState<string | null>(null);
  if (!product) return null;
  const { version, listed } = release;
  const files = saved[version];
  const rollback = checkRollback(levels[version], connected?.product === product ? connected.rollback : null);
  const origin = listed === false ? "Not offered by DJI" : release.date;
  const state = [origin, files && "Downloaded", rollback.text].filter(Boolean).join(" · ");
  // DJI does not send versions it does not list. Files that are saved can still be installed and managed.
  const usable = listed || (shown ? files : files !== undefined);
  const notes = release.notes.replace(/^•\s*/gm, "• ");
  return (
    <li>
      <div className="row">
        <div className="row release">
          <span className="version">{version}</span>
          <span className="pills">
            {latest && <span className="pill">Latest</span>}
            {installed === version && <span className="pill">Installed</span>}
            {rollback.level !== undefined && <RollbackPill level={rollback.level} />}
          </span>
          <span className="muted state">{state}</span>
        </div>
        {(!shown || shown.updates) && (
          <div className="actions">
            {usable && shown && (
              <InstallButton device={shown} release={release} rollback={rollback} saved={Boolean(files)} />
            )}
            {usable && !shown && <FileButtons product={product} release={release} saved={files} onError={setError} />}
          </div>
        )}
      </div>
      {notes && <p className="notes">{notes}</p>}
      <div><Problem text={error} /></div>
    </li>
  );
}
