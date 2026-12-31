/** Requests to the server. Errors always carry a message that can be shown to the user. */

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly field: string | null = null,
  ) {
    super(message);
  }
}

let csrfToken = "";
let onSignedOut = () => {};

export function setCsrfToken(token: string) {
  csrfToken = token;
}

export function whenSignedOut(listener: () => void) {
  onSignedOut = listener;
}

const OFFLINE = "The server cannot be reached. Check your connection and try again.";

function problem(status: number, text: string): ApiError {
  try {
    const body = JSON.parse(text) as { message?: string; field?: string | null };
    if (body.message) return new ApiError(body.message, status, body.field ?? null);
  } catch {
    // The answer came from a proxy and not from the app.
  }
  if (status === 413) return new ApiError("The file is larger than the server accepts.", status);
  return new ApiError(`The server answered with an error (${status}). Try again.`, status);
}

async function send(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      signal,
      credentials: "same-origin",
      headers: {
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(method === "GET" ? {} : { "X-CSRF-Token": csrfToken }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(OFFLINE, 0);
  }
  if (!response.ok) {
    const failure = problem(response.status, await response.text());
    if (response.status === 401 && !path.startsWith("/auth/")) onSignedOut();
    throw failure;
  }
  return response;
}

const json = async <T>(response: Promise<Response>) => (await (await response).json()) as T;

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => json<T>(send("GET", path, undefined, signal)),
  post: <T>(path: string, body: unknown = {}, signal?: AbortSignal) => json<T>(send("POST", path, body, signal)),
  put: <T>(path: string, body: unknown) => json<T>(send("PUT", path, body)),
  patch: <T>(path: string, body: unknown) => json<T>(send("PATCH", path, body)),
  delete: <T>(path: string) => json<T>(send("DELETE", path)),
};

/** Saves the answer of a request as a file. Without a body it is a GET request. */
export async function download(path: string, body?: unknown) {
  const response = await send(body === undefined ? "GET" : "POST", path, body);
  const name = /filename\*=UTF-8''([^;]+)/.exec(response.headers.get("Content-Disposition") ?? "")?.[1];
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name ? decodeURIComponent(name) : "download";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Sends a file with progress, which fetch cannot report. */
export function upload<T>(path: string, file: File, onProgress: (share: number) => void, signal: AbortSignal): Promise<T> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `/api${path}`);
    request.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
    request.setRequestHeader("X-CSRF-Token", csrfToken);
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (event) => event.lengthComputable && onProgress(event.loaded / event.total);
    request.onload = () => {
      if (request.status >= 200 && request.status < 300) resolve(JSON.parse(request.responseText) as T);
      else reject(problem(request.status, request.responseText));
    };
    request.onerror = () => reject(new ApiError(OFFLINE, 0));
    request.onabort = () => reject(new DOMException("cancelled", "AbortError"));
    signal.addEventListener("abort", () => request.abort());
    request.send(file);
  });
}

export const messageOf = (error: unknown) =>
  error instanceof Error && error.message ? error.message : "Something went wrong. Try again.";
