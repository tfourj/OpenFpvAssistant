/** What the app answers, see server.py. */

export interface DeviceInfo {
  board: string;
  product: string;
  loader: string | null;
  firmware: string | null;
  activated: boolean | null;
  serial: string | null;
  release: string | null;
  rollback: number | null;
}

export interface DeviceReply {
  device: DeviceInfo | null;
  port: string | null;
  demo: boolean;
  updates: boolean;
  tried: boolean;
  activates: boolean;
}

export type ConnectedDevice = DeviceInfo & Pick<DeviceReply, "port" | "updates" | "tried" | "activates">;

export interface Port {
  name: string;
  kind: string;
  product: number;
}

export interface Release {
  version: string;
  date: string;
  notes: string;
  /** Null if DJI's list could not be read. */
  listed: boolean | null;
}

export interface ReleasesReply {
  releases: Release[];
  checked: number | null;
  error: string | null;
}

export interface DownloadsReply {
  /** Versions on this computer and whether each one is complete. */
  versions: Record<string, boolean>;
  /** The anti-rollback level of each of them, if its config tells. */
  levels: Record<string, number>;
  show: string;
}

export interface FoundRelease {
  before: string | null;
  after: string | null;
  exact: boolean;
}

export type JobState = "waiting" | "running" | "stopping" | "stopped" | "failed" | "done";

export interface Download {
  id: string;
  product: string;
  version: string;
  state: JobState;
  done: number;
  total: number;
  /** Bytes per second, null while that cannot be told. */
  speed: number | null;
  error?: string;
}

export interface UpdateJob {
  state: "idle" | "running" | "confirm" | "done" | "failed";
  phase?: "download" | "send" | "install";
  version?: string;
  step?: string;
  percent?: number | null;
  id?: string;
  warning?: string | null;
  error?: string;
  started?: boolean;
}

export type AccountSource = "app" | "assistant";

export interface Account {
  source: AccountSource | null;
  available: AccountSource[];
  names: Partial<Record<AccountSource, string>>;
}

export interface ActivationCheck {
  id: string;
  product: string;
  serial_end: string;
  package: string | null;
  source: AccountSource;
  tried: boolean;
}

export interface ActivationJob {
  state: "idle" | "running" | "done" | "failed";
  step?: string;
  error?: string;
}

export interface FilesJob {
  ready: boolean;
  state?: "idle" | "running" | "done" | "failed";
  size?: number;
  error?: string;
  source?: "installed" | "saved" | "chosen";
}

export type DriverChoice = "auto" | "winusb" | "dji";

export interface LinuxAccess {
  system: "linux";
  state: "ready" | "reconnect" | "missing";
  command: string;
}

export interface WindowsAccess {
  system: "windows";
  state: "unknown" | "ready" | "missing";
  chosen: DriverChoice;
  kind: "winusb" | "dji" | null;
  interface: number;
  driver: string | null;
}

export type UsbAccess = LinuxAccess | WindowsAccess | null;

export interface Settings {
  /** How many versions are downloaded at once. */
  downloads: number;
  find: boolean;
  choose: boolean;
  updates: boolean;
  beta: boolean;
  test: boolean;
  skipped: string | null;
  new_device_id: boolean;
  user_agent: string | null;
  proxy: string | null;
}

export interface Storage {
  firmware: number;
  versions: number;
  assistant: number;
  cache: number;
  logs: number;
  zadig: number;
  free: number;
  folder: string;
  show: string;
}

export interface LogEntry {
  id: number;
  time: number;
  kind: string;
  text: string;
}
