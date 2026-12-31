export const names: Record<string, string> = {
  zv902: "DJI Goggles 3",
  zv300: "DJI Goggles N3",
  za530: "DJI O4 Air Unit",
  za5305: "DJI O4 Air Unit Pro",
};

export const nameOf = (product: string) => names[product] ?? product;
export const isAirUnit = (product: string) => ["za530", "za5305"].includes(product);

export const megabytes = (size: number) => (size / 1e6).toFixed(1) + " MB";

export function bytes(size: number) {
  if (size >= 1e9) return (size / 1e9).toFixed(1) + " GB";
  if (size >= 1e6) return megabytes(size);
  return size ? Math.ceil(size / 1e3) + " KB" : "Empty";
}

export function describeCheck(seconds: number) {
  const time = new Date(seconds * 1000);
  const today = time.toDateString() === new Date().toDateString();
  const options: Intl.DateTimeFormatOptions = { ...(!today && { dateStyle: "medium" }), timeStyle: "short" };
  return "Checked " + time.toLocaleString([], options);
}

export const pause = (time: number) => new Promise<void>(resolve => setTimeout(resolve, time));

/** The version of the app, which it writes into the page. */
export const appVersion = () => {
  const version = document.querySelector<HTMLMetaElement>('meta[name="version"]')?.content ?? "";
  return version.startsWith("v") ? version : "development";
};
