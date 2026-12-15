import { accountKey, api } from "./study-common.js";

if (location.hash.includes("access_token=") || location.hash.includes("error=")) {
  history.replaceState(null, "", location.pathname + location.search);
}
const form = document.querySelector("#upload-export");
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const field = form.querySelector("input");
  const file = field.files[0];
  if (!file) return;
  const button = form.querySelector("button");
  const notice = form.querySelector("[role=status]");
  button.disabled = true;
  notice.textContent = "Importing saved reels…";
  try {
    const response = await fetch("/api/import", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-ReelMind-Account": accountKey },
      body: file,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    notice.textContent = `Imported ${data.new_posts} new saves. Library total: ${data.library_total}.`;
    form.reset();
  } catch (error) {
    notice.textContent = error.message || "Could not import the file.";
  } finally {
    button.disabled = false;
  }
});

const drive = document.querySelector("#drive-connection");
if (!drive.hidden) {
  const connect = drive.querySelector("#drive-connect");
  const choose = drive.querySelector("#drive-select");
  const sync = drive.querySelector("#drive-sync");
  const disconnect = drive.querySelector("#drive-disconnect");
  const message = drive.querySelector("[role=status]");
  function render(state) {
    connect.hidden = state.connected;
    choose.hidden = !state.connected;
    sync.hidden = !state.files;
    disconnect.hidden = !state.connected;
    message.textContent = state.problem || (state.files
      ? `${state.files} selected ${state.files === 1 ? "export" : "exports"} sync automatically.` : "");
  }
  async function perform(button, run) {
    button.disabled = true;
    try { await run(); }
    catch (error) { message.textContent = error.message || "Could not reach Google Drive."; }
    finally { button.disabled = false; }
  }
  connect.addEventListener("click", () => perform(connect, async () => {
    location.assign((await api("/api/drive/start", {})).url);
  }));
  sync.addEventListener("click", () => perform(sync, async () => {
    message.textContent = "Syncing your exports…";
    const result = await api("/api/drive/sync", {});
    message.textContent = `Imported ${result.new_posts} new saves from Drive.`;
  }));
  disconnect.addEventListener("click", () => perform(disconnect, async () => {
    await api("/api/drive/disconnect", {});
    render({ connected: false, files: 0 });
  }));
  api("/api/drive/status").then(render).catch(error => { message.textContent = error.message; });
}
