import { Window } from "happy-dom";

const baseUrl = Deno.env.get("TEST_BASE_URL") ?? "http://127.0.0.1:5000";
const nativeFetch = globalThis.fetch.bind(globalThis);
let windowInstance;

function resolveFetchInput(input) {
  if (typeof input === "string") {
    return new URL(input, baseUrl).toString();
  }
  if (input instanceof URL) {
    return new URL(input.toString(), baseUrl).toString();
  }
  if (input instanceof Request) {
    return input;
  }
  return new URL(String(input), baseUrl).toString();
}

function realFetch(input, init) {
  if (input instanceof Request) {
    return nativeFetch(input, init);
  }
  return nativeFetch(resolveFetchInput(input), init);
}

function installGlobals(instance) {
  Object.assign(globalThis, {
    window: instance,
    document: instance.document,
    location: instance.location,
    navigator: instance.navigator,
    HTMLElement: instance.HTMLElement,
    HTMLInputElement: instance.HTMLInputElement,
    Node: instance.Node,
    Event: instance.Event,
    CustomEvent: instance.CustomEvent,
    KeyboardEvent: instance.KeyboardEvent,
    MouseEvent: instance.MouseEvent,
    DOMParser: instance.DOMParser,
    MutationObserver: instance.MutationObserver,
  });

  globalThis.fetch = realFetch;
  instance.fetch = realFetch;
  instance.renderCardContent = (_el, _content) => {};
  globalThis.confirm = () => false;
}

export function ensureCardDeckTestEnv() {
  if (!windowInstance) {
    windowInstance = new Window({ url: `${baseUrl}/cards/` });
    installGlobals(windowInstance);
  }
  return windowInstance;
}

export function getBaseUrl() {
  ensureCardDeckTestEnv();
  return baseUrl;
}

export function getNativeFetch() {
  ensureCardDeckTestEnv();
  return nativeFetch;
}

export function resetDom() {
  ensureCardDeckTestEnv();
  document.body.innerHTML = "";
}
