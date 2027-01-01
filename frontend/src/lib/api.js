export const API_HTTP =
  import.meta.env.VITE_API_HTTP ??
  (import.meta.env.DEV ? "http://127.0.0.1:8000" : "");
export const API_WS =
  import.meta.env.VITE_API_WS ??
  (import.meta.env.DEV
    ? "ws://127.0.0.1:8000"
    : `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}`);
