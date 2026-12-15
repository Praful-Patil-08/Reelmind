import { api } from "./study-common.js";

const choose = document.querySelector("#choose-exports");
const status = document.querySelector("[role=status]");

choose.addEventListener("click", async () => {
  choose.disabled = true;
  status.textContent = "";
  try {
    if (!window.gapi) throw new Error("Google Picker could not load. Reload the page and try again.");
    const credentials = await api("/api/drive/picker", {});
    await new Promise((resolve, reject) => {
      gapi.load("picker", {
        callback: resolve,
        onerror: () => reject(new Error("Google Picker could not load.")),
        timeout: 10000,
        ontimeout: () => reject(new Error("Google Picker took too long to load.")),
      });
    });
    const view = new google.picker.DocsView(google.picker.ViewId.DOCS);
    view.setIncludeFolders(false);
    new google.picker.PickerBuilder()
      .setAppId(credentials.app_id)
      .setDeveloperKey(credentials.developer_key)
      .setOAuthToken(credentials.access_token)
      .setOrigin(location.origin)
      .enableFeature(google.picker.Feature.MULTISELECT_ENABLED)
      .addView(view)
      .setCallback(async (data) => {
        const action = data[google.picker.Response.ACTION];
        if (action === google.picker.Action.CANCEL) choose.disabled = false;
        if (action !== google.picker.Action.PICKED) return;
        const files = data[google.picker.Response.DOCUMENTS].map(doc => doc[google.picker.Document.ID]);
        status.textContent = "Importing Drive exports…";
        try {
          const result = await api("/api/drive/select", files);
          status.textContent = `Connected and imported ${result.new_posts} new saves.`;
        } catch (error) {
          status.textContent = error.message || "Could not import the selected files.";
        } finally {
          choose.disabled = false;
        }
      }).build().setVisible(true);
  } catch (error) {
    status.textContent = error.message;
    choose.disabled = false;
  }
});
