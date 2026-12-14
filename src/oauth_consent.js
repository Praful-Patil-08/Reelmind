"use strict";

const signin = document.getElementById("signin");
const consent = document.getElementById("consent");
const status = document.getElementById("status");
const approve = document.getElementById("approve");
const deny = document.getElementById("deny");
const authorizationId = new URLSearchParams(location.search).get("authorization_id") || "";
const validRequest = /^[A-Za-z0-9_-]{1,128}$/.test(authorizationId);
const authorizationPath = "/oauth/authorizations/" + encodeURIComponent(authorizationId);
let accessToken;

async function authRequest(path, options = {}) {
  const headers = new Headers(options.headers);
  headers.set("apikey", config.key);
  if (accessToken) headers.set("Authorization", "Bearer " + accessToken);
  if (options.body) headers.set("Content-Type", "application/json");
  const result = await fetch(config.issuer + path, {
    ...options,
    headers,
    cache: "no-store",
    redirect: "error",
    credentials: "omit",
  });
  if (!result.ok) throw new Error("Request rejected");
  return result.json();
}

function returnToChatGPT(value) {
  const redirect = new URL(value);
  const expected = new URL(config.callback);
  if (redirect.origin !== expected.origin || redirect.pathname !== expected.pathname ||
      redirect.username || redirect.password || redirect.hash) {
    throw new Error("Unexpected callback");
  }
  accessToken = undefined;
  location.assign(redirect.href);
}

signin.hidden = !validRequest;
if (validRequest) status.textContent = "Sign in to review the request.";

signin.addEventListener("submit", async event => {
  event.preventDefault();
  if (!validRequest) return;
  const submit = signin.querySelector("button");
  const password = document.getElementById("password");
  submit.disabled = true;
  status.textContent = "Signing in…";
  try {
    const body = JSON.stringify({email: document.getElementById("email").value, password: password.value});
    password.value = "";
    accessToken = undefined;
    const session = await authRequest("/token?grant_type=password", {method: "POST", body});
    if (typeof session.access_token !== "string" || !session.access_token) throw new Error("Missing session");
    accessToken = session.access_token;
    const details = await authRequest(authorizationPath);
    if (details.redirect_url && config.clientId) {
      returnToChatGPT(details.redirect_url);
      return;
    }
    if (details.redirect_uri !== config.callback || typeof details.client?.id !== "string") {
      throw new Error("Unexpected OAuth client");
    }
    if (!config.clientId) {
      accessToken = undefined;
      signin.hidden = true;
      status.textContent = "ReelMind setup is pending. OAuth client ID: " + details.client.id;
      return;
    }
    if (details.client.id !== config.clientId) throw new Error("Unexpected OAuth client");
    document.getElementById("details").textContent = "Requested by " + (details.client.name || "ChatGPT") + ".";
    signin.hidden = true;
    status.textContent = "";
    consent.hidden = false;
  } catch {
    accessToken = undefined;
    status.textContent = "Could not verify this request. Check your sign-in or start a new connection from ChatGPT.";
  } finally {
    submit.disabled = false;
  }
});

async function decide(action) {
  if (!accessToken || !config.clientId) return;
  approve.disabled = deny.disabled = true;
  try {
    const reply = await authRequest(authorizationPath + "/consent",
      {method: "POST", body: JSON.stringify({action})});
    returnToChatGPT(reply.redirect_url);
  } catch {
    status.textContent = "Could not complete the request. Start a new connection from ChatGPT.";
    accessToken = undefined;
  }
}

approve.addEventListener("click", () => decide("approve"));
deny.addEventListener("click", () => decide("deny"));
