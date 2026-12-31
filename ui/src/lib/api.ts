// The part of the address after # is a secret only this page has.
const token = location.hash.slice(1);

async function send<T>(path: string, options: RequestInit): Promise<T> {
  const headers = { "X-Token": token, ...options.headers };
  const reply = await fetch("/api/" + path, { ...options, headers });
  const result = await reply.json();
  if (!reply.ok) throw new Error(result.error);
  return result;
}

export const get = <T>(path: string) => send<T>(path, { method: "GET" });

export const post = <T>(path: string, values?: object) =>
  send<T>(path, { method: "POST", body: values && JSON.stringify(values) });

/** Sends the contents of files. */
export const upload = <T>(path: string, body: Blob, headers?: Record<string, string>) =>
  send<T>(path, { method: "POST", body, headers });

export const messageOf = (error: unknown) => error instanceof Error ? error.message : String(error);
