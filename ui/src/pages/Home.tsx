import { useRef, type ChangeEvent } from "react";
import { Card, Problem, Spinner } from "../components/common";
import { Icon } from "../components/Icon";
import { names } from "../lib/format";
import { devices, loadDevice } from "../state/devices";
import { importFiles, importing } from "../state/firmware";
import { openProduct } from "../state/navigation";
import { openPorts } from "../state/ports";

function ConnectedDevice() {
  const { connected, demo, view } = devices.use();
  if (view.kind === "none") return null;
  if (view.kind === "idle") return <p className="empty">No device connected</p>;
  if (view.kind === "error") return <Problem text={view.text} />;
  if (view.kind === "searching") {
    return <div className="searching"><Spinner /><span>{view.text}</span></div>;
  }
  if (!connected) return null;
  const state = [demo && "Demo", connected.activated === false && "Not activated"].filter(Boolean).join(" · ");
  return (
    <Card product={connected.product} state={state} onOpen={() => openProduct(connected.product, connected)} />
  );
}

function ImportButton() {
  const input = useRef<HTMLInputElement>(null);
  const { busy } = importing.use();
  const chosen = ({ target }: ChangeEvent<HTMLInputElement>) => {
    const files = [...target.files ?? []];
    // The same files can be chosen again after an error.
    target.value = "";
    importFiles(files);
  };
  return (
    <>
      <button id="import" className="end" disabled={busy} onClick={() => input.current?.click()}>
        <Icon name="folder" />Import files
      </button>
      <input id="import-files" type="file" multiple hidden ref={input} onChange={chosen} />
    </>
  );
}

export function Home() {
  const { reading, options } = devices.use();
  const { error } = importing.use();
  return (
    <div id="home">
      <div className="head">
        <h1>Connected devices</h1>
        {options.choose && <button id="choose" className="end" onClick={() => openPorts()}>Choose device</button>}
        <button id="refresh" className="end" disabled={reading} onClick={() => loadDevice()}>
          <Icon name="refresh" />Refresh
        </button>
      </div>
      <div id="devices" className={reading ? "cards reading" : "cards"} aria-live="polite"><ConnectedDevice /></div>
      <div className="head">
        <h2>Firmware browser</h2>
        <ImportButton />
      </div>
      <div id="import-error" role="alert"><Problem text={error} /></div>
      <div id="products" className="cards">
        {Object.keys(names).map(id => <Card key={id} product={id} away onOpen={() => openProduct(id)} />)}
      </div>
    </div>
  );
}
