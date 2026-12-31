/* Browser handoff only. PKCE verifiers and provider keys stay on the server. */
(() => {
  let pending = false, cancelled = false, message = "";
  const sleep = ms => new Promise(resolve => window.setTimeout(resolve, ms));
  window.LibertariumOpenRouter = {
    get pending() { return pending; },
    get message() { return message; },
    cancel() { cancelled = true; },
    async connect({ api, beforeStart, connected, changed }) {
      if (pending) return;
      let popup, id, saved = false;
      const update = text => { message = text; changed(); };
      try {
        // Open during the click, before awaiting requests (popup blockers).
        popup = window.open("about:blank", "_blank", "popup,width=620,height=760");
        if (!popup) throw new Error("Allow this site's sign-in popup, then connect again. You can also paste an API key.");
        popup.opener = null;
        pending = true; cancelled = false;
        update("Opening OpenRouter…");
        await beforeStart();
        if (cancelled) throw new Error("OpenRouter sign-in was cancelled.");
        const start = await api("/api/settings/openrouter/start", { method: "POST", body: "{}" });
        id = start.id;
        const url = new URL(start.authorization_url);
        if (url.origin !== "https://openrouter.ai" || url.pathname !== "/auth" || !id) {
          throw new Error("The server returned an invalid OpenRouter connection. Retry after reloading.");
        }
        popup.location.replace(url.href);
        update("Finish sign-in in the OpenRouter window. This page will update automatically.");
        const deadline = Date.now() + 630000;
        while (Date.now() < deadline) {
          const result = await api("/api/settings/openrouter/status", {
            method: "POST", body: JSON.stringify({ id, cancel: cancelled }),
          });
          if (result.status === "connected") {
            saved = true;
            await connected();
            update("OpenRouter key saved locally. Model access has not been checked.");
            return;
          }
          if (!["pending", "exchanging"].includes(result.status)) {
            throw new Error(result.message || "OpenRouter sign-in was cancelled. Connect again when ready.");
          }
          if (result.status === "exchanging") update("Finishing the OpenRouter connection…");
          // COOP can sever the popup reference. A closed WindowProxy alone is
          // not proof that the user cancelled; use our explicit Cancel button.
          await sleep(1500);
        }
        throw new Error("OpenRouter sign-in timed out. Connect again when ready.");
      } catch (error) {
        update(saved ? "OpenRouter key saved, but the page could not refresh. Use Recheck connections." : error.message);
      } finally {
        try { popup?.close(); } catch (_) {}
        if (id) {
          try { await api("/api/settings/openrouter/status", { method: "POST", body: JSON.stringify({ id, cancel: true }) }); } catch (_) {}
        }
        pending = false; changed();
      }
    },
  };
})();
