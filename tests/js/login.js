import { assert, assertEquals, assertMatch } from "@std/assert";

import { getBaseUrl, getNativeFetch } from "./card-deck-test-env.js";

const USERNAME = "testuser";
const PASSWORD = "testpassword123";

// The JS methods under test make authenticated requests and send CSRF headers.
// We log in once per test run so every helper can reuse the same session cookie
// and token instead of paying the login round-trip in every test case.
let loginStatePromise;

function toCookieHeader(setCookieValue) {
  return setCookieValue.split(";", 1)[0];
}

// Flask's session cookie name (config SESSION_COOKIE_NAME default).
const SESSION_COOKIE_NAME = "session";

function getSetCookie(headers) {
  // A login response can carry more than one Set-Cookie: with Flask-Login
  // `session_protection = 'strong'`, the login response also clears
  // `remember_token`, and that clearing cookie can come first. Pick the
  // session cookie by name rather than blindly taking the first entry.
  const all = typeof headers.getSetCookie === "function"
    ? headers.getSetCookie()
    : [headers.get("set-cookie")].filter(Boolean);
  const session = all.find((cookie) => cookie.startsWith(`${SESSION_COOKIE_NAME}=`));
  return session ?? all[0] ?? null;
}

async function performLogin() {
  const baseUrl = getBaseUrl();
  const nativeFetch = getNativeFetch();

  // The real app keeps CSRF enabled, so the helper follows the same browser
  // flow as production: fetch the login page, extract the CSRF token, then
  // submit the credentials with the session cookie set by that GET.
  const loginPage = await nativeFetch(new URL("/login", baseUrl));
  assertEquals(loginPage.status, 200);

  const loginPageCookie = getSetCookie(loginPage.headers);
  assert(loginPageCookie, "expected login page to set a session cookie");

  const loginHtml = await loginPage.text();
  const tokenMatch = loginHtml.match(/name="csrf_token"\s+value="([^"]+)"/);
  assertMatch(loginHtml, /csrf_token/);
  assert(tokenMatch, "expected csrf token on login page");
  const csrfToken = tokenMatch[1];

  const formData = new FormData();
  formData.set("username", USERNAME);
  formData.set("password", PASSWORD);
  formData.set("csrf_token", csrfToken);

  const loginResponse = await nativeFetch(new URL("/login", baseUrl), {
    method: "POST",
    body: formData,
    headers: {
      Cookie: toCookieHeader(loginPageCookie),
    },
    redirect: "manual",
  });

  assertEquals(loginResponse.status, 302);

  const sessionCookie = getSetCookie(loginResponse.headers) ?? loginPageCookie;
  assert(sessionCookie, "expected login response to include a session cookie");
  await loginResponse.body?.cancel();

  return {
    baseUrl,
    csrfToken,
    sessionCookie: toCookieHeader(sessionCookie),
  };
}

export async function loginOnce() {
  if (!loginStatePromise) {
    loginStatePromise = performLogin();
  }
  return loginStatePromise;
}

export async function fetchAsUser(input, init = {}) {
  const { baseUrl, csrfToken, sessionCookie } = await loginOnce();
  const nativeFetch = getNativeFetch();

  const headers = new Headers(init.headers ?? {});
  // The component talks to the real Flask server, so the helper attaches the
  // same cookie and CSRF header that browser-driven requests would carry.
  headers.set("Cookie", sessionCookie);
  if (!headers.has("X-CSRFToken")) {
    headers.set("X-CSRFToken", csrfToken);
  }

  const requestUrl =
    input instanceof Request ? input : new URL(String(input), baseUrl).toString();

  return nativeFetch(requestUrl, {
    ...init,
    headers,
  });
}
