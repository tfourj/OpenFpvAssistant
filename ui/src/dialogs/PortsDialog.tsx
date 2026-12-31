import { Problem, Spinner } from "../components/common";
import { Dialog } from "../components/Dialog";
import { closePorts, openPorts, ports, tryPort } from "../state/ports";
import type { Port } from "../lib/types";

function PortButton({ port: { name, kind, product } }: { port: Port }) {
  const { trying } = ports.use();
  const id = "0x" + product.toString(16).padStart(4, "0");
  return (
    <button className="port" disabled={trying !== null} onClick={() => tryPort(name)}>
      {trying === name && <Spinner />}
      <span>{kind === "usb" ? "USB" : "Serial port"}, product {id}</span>
      <small>{name.replace(/^usb:(\d+):(\d+)$/, "bus $1, address $2")}</small>
    </button>
  );
}

export function PortsDialog() {
  const { open, loaded, list, error, trying } = ports.use();
  return (
    <Dialog id="ports" open={open} onClose={closePorts} title="Choose device">
      <div id="ports-body" className="steps" aria-live="polite">
        <Problem text={error} />
        {list?.map(port => <PortButton key={port.name} port={port} />)}
        {loaded && !list?.length && <p>{list ? "No DJI device is plugged in" : "The device is in use"}</p>}
        {loaded && <button disabled={trying !== null} onClick={() => openPorts()}>Search again</button>}
      </div>
    </Dialog>
  );
}
