import { useState } from "react";
import { AccountMenu } from "./components/AccountMenu";
import { Icon } from "./components/Icon";
import { Tasks } from "./components/Tasks";
import { AccessDialog } from "./dialogs/AccessDialog";
import { ActivationDialog } from "./dialogs/ActivationDialog";
import { FilesDialog } from "./dialogs/FilesDialog";
import { LogsDialog } from "./dialogs/LogsDialog";
import { PortsDialog } from "./dialogs/PortsDialog";
import { ReleaseDialog } from "./dialogs/ReleaseDialog";
import { SignInDialog } from "./dialogs/SignInDialog";
import { UpdateDialog } from "./dialogs/UpdateDialog";
import { appVersion } from "./lib/format";
import { Home } from "./pages/Home";
import { Product } from "./pages/Product";
import { SettingsPage } from "./pages/settings/SettingsPage";
import { files, openFiles } from "./state/files";
import { navigation, openSettings } from "./state/navigation";

function Header({ onLogs }: { onLogs: () => void }) {
  const { job } = files.use();
  return (
    <div className="bar"><div>
      <div className="brand"><b>OpenFpv</b>Assistant</div>
      <div className="tools">
        {job && !job.ready && (
          <button id="add-files" onClick={() => openFiles().catch(() => {})}>
            <Icon name="failed" />Add DJI files
          </button>
        )}
        <button id="show-logs" aria-haspopup="dialog" onClick={onLogs}><Icon name="logs" />Logs</button>
        <button id="show-settings" aria-label="Settings" title="Settings" onClick={openSettings}>
          <Icon name="settings" />
        </button>
        <AccountMenu />
      </div>
    </div></div>
  );
}

function Page() {
  const { page, product, shown } = navigation.use();
  if (page === "settings") return <SettingsPage />;
  // Another device or list starts over.
  if (page === "product" && product) return <Product key={`${product} ${shown?.serial}`} product={product} />;
  return <Home />;
}

export function App() {
  const [logsOpen, setLogsOpen] = useState(false);
  return (
    <>
      <Header onLogs={() => setLogsOpen(true)} />
      <main>
        <Page />
        <p id="version" className="muted">{appVersion()}</p>
      </main>
      <Tasks />
      <SignInDialog />
      <FilesDialog />
      <ActivationDialog />
      <UpdateDialog />
      <PortsDialog />
      <AccessDialog />
      <LogsDialog open={logsOpen} onClose={() => setLogsOpen(false)} />
      <ReleaseDialog />
    </>
  );
}
