<script>
  import { onMount } from "svelte";
  import { appState, toast } from "../lib/appState.svelte.js";
  import * as api from "../lib/api.js";

  let loaded = $state(false);
  let isAdmin = $state(false);
  let saEmail = $state("");
  let saJson = $state("");
  let pollSync = $state(false);
  let busySave = $state(false);
  let busyTest = $state(false);
  let busyPoll = $state(false);
  let testResult = $state(""); // "" | ok:<email> | err:<msg>
  let testSubject = $state("team@thinkcloud.dev");
  let fileInput;

  // mailbox add
  let newName = $state("");
  let newEmail = $state("");
  let newImportHistory = $state(false); // add-mailbox form: import existing Gmail history? default OFF = new mail only
  let busyAdd = $state(false);
  let busyWatch = $state(""); // inbox id being watched
  let mailboxes = $state([]); // admin list from settings API
  let newUserIds = $state([]); // agents to grant access to the new mailbox
  let savingMb = $state(""); // id being toggled/deleted
  let busyOAuth = $state(""); // mailbox id being connected/disconnected
  let oauthInfo = $state(null); // { clientConfigured, tokenKeySet, redirectUri }

  // labels
  let labels = $state([]);
  let newLabel = $state("");
  let newLabelColor = $state("#0b57d0");
  // canned responses
  let canned = $state([]);
  let newCannedTitle = $state("");
  let newCannedBody = $state("");

  // ticket automations (follow-up / auto-close)
  let auto = $state({
    followup_enabled: false,
    followup_delay_h: 48,
    followup_interval_h: 48,
    followup_max: 2,
    autoclose_enabled: true,
    followup_subject: "",
    followup_body: ""
  });
  let busyAuto = $state(false);

  // SLA config
  let slaEnabled = $state(true);
  let slaHours = $state(24);
  let busySla = $state(false);

  // admin mention visibility
  let admins = $state([]);          // [{id,name,email}] all superusers
  let mentionAdminIds = $state([]); // ids opted in to @mentions

  // CSAT (customer satisfaction surveys on close) — off by default
  let csatEnabled = $state(false);
  let busyCsat = $state(false);

  // Agent signatures (admin edits on the agent's behalf). Edits bind directly
  // to the agent object (appState.users is a deep $state proxy, so nested
  // mutation is allowed) and are persisted with Save — no drafts object that
  // would be mutated during render (Svelte 5 forbids state_unsafe_mutation).
  let busySig = $state(""); // userId being saved
  async function saveAgentSig(u) {
    busySig = u.id;
    try {
      const r = await api.adminSaveAgentSignature(u.id, { signature: u.signature || "", signature_auto: !!u.signature_auto });
      u.signature = r.signature || "";
      u.signature_auto = !!r.signature_auto;
      if (appState.users[u.id]) { appState.users[u.id].signature = u.signature; appState.users[u.id].signature_auto = u.signature_auto; }
      toast("success", "Signature saved for " + (u.name || u.email));
    } catch (err) {
      toast("error", err?.message || "Save failed");
    } finally {
      busySig = "";
    }
  }

  // Tabbed settings navigation
  let tab = $state("connection"); // connection | mailboxes | content | automation | people

  const agentOptions = $derived(Object.values(appState.users).filter((u) => (u.kind || 'agent') !== 'admin'));

  async function refresh() {
    try {
      const s = await api.getSettings();
      isAdmin = true;
      saEmail = s.serviceAccountEmail || "";
      pollSync = !!s.pollSync;
      admins = s.admins || [];
      mentionAdminIds = s.mentionAdminIds || [];
      if (typeof s.slaEnabled === "boolean") slaEnabled = s.slaEnabled;
      if (typeof s.slaHours === "number") slaHours = s.slaHours;
      if (typeof s.csatEnabled === "boolean") csatEnabled = s.csatEnabled;
      oauthInfo = s.oauth || null;
    } catch (e) {
      isAdmin = false;
      if (e?.status !== 401 && e?.status !== 403) toast("error", e?.message || "Failed to load settings");
    } finally {
      loaded = true;
    }
    if (isAdmin) {
      await loadMailboxes();
      try {
        const lb = await api.listLabels();
        labels = (lb.items || []).map((l) => ({ id: l.id, name: l.name, color: l.color || "" }));
      } catch (_) {}
      try {
        const cr = await api.listCanned();
        canned = (cr.items || []).map((c) => ({ id: c.id, title: c.title, body: c.body }));
      } catch (_) {}
      try {
        const a = await api.getAutomations();
        if (a && a.automation) auto = Object.assign({}, auto, a.automation);
      } catch (_) {}
    }
  }

  onMount(() => {
    // Back from Google's consent screen: /settings?mb_oauth=ok|error&mb=..&reason=..
    const q = new URLSearchParams(window.location.search);
    const res = q.get("mb_oauth");
    if (res) {
      tab = "mailboxes";
      if (res === "ok") toast("success", "Mailbox connected to Google. New mail will sync within a minute.");
      else toast("error", q.get("reason") || "Connecting the mailbox failed.");
      history.replaceState(history.state, "", window.location.pathname);
    }
    refresh();
  });

  async function connectMb(mb) {
    busyOAuth = mb.id;
    try {
      const r = await api.startMailboxOAuth(mb.id);
      window.location.assign(r.url);
    } catch (e) {
      toast("error", e?.message || "Could not start the Google sign-in");
      busyOAuth = "";
    }
  }

  async function disconnectMb(mb) {
    if (!confirm(`Disconnect ${mb.email_address}? Sync and sending for this mailbox stop until it is connected again.`)) return;
    busyOAuth = mb.id;
    try {
      await api.disconnectMailboxOAuth(mb.id);
      toast("success", "Disconnected " + mb.email_address);
      await loadMailboxes();
    } catch (e) {
      toast("error", e?.message || "Disconnect failed");
    } finally {
      busyOAuth = "";
    }
  }

  async function saveKey() {
    if (!saJson.trim()) return;
    busySave = true;
    try {
      const r = await api.saveServiceAccount(saJson);
      saEmail = r.serviceAccountEmail || saEmail;
      saJson = "";
      toast("success", "Service account saved");
      await refresh();
    } catch (e) {
      toast("error", e?.message || "Invalid key");
    } finally {
      busySave = false;
    }
  }

  async function removeKey() {
    if (!confirm("Remove the stored service account key?")) return;
    try {
      await api.removeServiceAccount();
      saEmail = "";
      toast("success", "Key removed");
      await refresh();
    } catch (e) {
      toast("error", e?.message || "Could not remove");
    }
  }

  async function runTest() {
    busyTest = true;
    testResult = "";
    try {
      const r = await api.testConnection(testSubject.trim(), saJson.trim() || undefined);
      testResult = "ok:" + (r.emailAddress || "") + " · history " + (r.historyId || "-") + " · msgs " + (r.messagesTotal ?? "-");
    } catch (e) {
      testResult = "err:" + (e?.message || String(e));
    } finally {
      busyTest = false;
    }
  }

  async function togglePoll(ev) {
    busyPoll = true;
    try {
      const r = await api.setPollSync(ev.target.checked);
      pollSync = !!r.pollSync;
      toast("success", pollSync ? "Poll sync enabled (every minute)" : "Poll sync disabled");
    } catch (e) {
      toast("error", e?.message || "Failed to update sync mode");
    } finally {
      busyPoll = false;
    }
  }

  function onFile(e) {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      try {
        JSON.parse(reader.result); // validate
        saJson = reader.result;
        toast("success", "Key file loaded — press Save");
      } catch (_) {
        toast("error", "That file is not valid JSON (service-account key file)");
      }
    };
    reader.readAsText(file);
  }

  async function addInbox() {
    if (!newName.trim() || !newEmail.trim()) return;
    busyAdd = true;
    try {
      const r = await api.createMailbox({
        name: newName.trim(),
        email_address: newEmail.trim().toLowerCase(),
        allowed_user_ids: newUserIds,
        is_active: true,
        import_history: newImportHistory
      });
      toast("success",
        (newImportHistory
          ? "Mailbox created — existing mail imports once it is connected"
          : "Mailbox created — new mail only") +
        " · now click “Connect with Google” and sign in as " + r.inbox.email_address);
      newName = "";
      newEmail = "";
      newUserIds = [];
      newImportHistory = false;
      await refresh();
      await api.loadSession();
    } catch (e) {
      toast("error", e?.message || "Could not create mailbox");
    } finally {
      busyAdd = false;
    }
  }

  async function toggleInbox(id) {
    savingMb = id;
    const mb = mailboxes.find((m) => m.id === id);
    try {
      await api.updateMailbox(id, { is_active: !mb.is_active });
      await refresh();
    } catch (e) {
      toast("error", e?.message || "Update failed");
    } finally {
      savingMb = "";
    }
  }

  async function removeInbox(id) {
    if (!confirm("Delete this mailbox and its threads?")) return;
    savingMb = id;
    try {
      await api.deleteMailbox(id);
      await refresh();
      await api.loadSession();
    } catch (e) {
      toast("error", e?.message || "Delete failed");
    } finally {
      savingMb = "";
    }
  }

  function toggleNewAgent(id) {
    newUserIds = newUserIds.includes(id) ? newUserIds.filter((x) => x !== id) : [...newUserIds, id];
  }

  async function saveMbAgents(mb) {
    const ids = mb.allowed_users.map((u) => u.id);
    try {
      await api.updateMailbox(mb.id, { allowed_user_ids: ids });
      toast("success", "Access updated");
    } catch (e) {
      toast("error", e?.message || "Update failed");
    }
  }



  async function addLabel() {
    if (!newLabel.trim()) return;
    try {
      await api.createLabelRecord({ name: newLabel.trim(), color: newLabelColor });
      newLabel = "";
      const lb = await api.listLabels();
      labels = (lb.items || []).map((l) => ({ id: l.id, name: l.name, color: l.color || "" }));
    } catch (e) {
      toast("error", e?.message || "Could not add label");
    }
  }

  async function removeLabel(id) {
    if (!confirm("Delete this label?")) return;
    try {
      await api.deleteLabelRecord(id);
      const lb = await api.listLabels();
      labels = (lb.items || []).map((l) => ({ id: l.id, name: l.name, color: l.color || "" }));
    } catch (e) {
      toast("error", e?.message || "Delete failed");
    }
  }

  async function addCanned() {
    if (!newCannedTitle.trim() || !newCannedBody.trim()) return;
    try {
      await api.createCannedRecord({ title: newCannedTitle.trim(), body: newCannedBody.trim() });
      newCannedTitle = "";
      newCannedBody = "";
      const cr = await api.listCanned();
      canned = (cr.items || []).map((c) => ({ id: c.id, title: c.title, body: c.body }));
    } catch (e) {
      toast("error", e?.message || "Could not add canned response");
    }
  }

  async function removeCanned(id) {
    if (!confirm("Delete this canned response?")) return;
    try {
      await api.deleteCannedRecord(id);
      const cr = await api.listCanned();
      canned = (cr.items || []).map((c) => ({ id: c.id, title: c.title, body: c.body }));
    } catch (e) {
      toast("error", e?.message || "Delete failed");
    }
  }

  async function saveMentionPrefs() {
    busyAuto = true;
    try {
      const r = await api.saveMentionAdmins(mentionAdminIds);
      mentionAdminIds = r.mentionAdminIds || [];
      await api.loadDirectory();
      toast("success", "Mention preferences saved");
    } catch (e) {
      toast("error", e?.message || "Save failed");
    } finally {
      busyAuto = false;
    }
  }

  function toggleAdminMention(id) {
    mentionAdminIds = mentionAdminIds.includes(id)
      ? mentionAdminIds.filter((x) => x !== id)
      : [...mentionAdminIds, id];
  }

  // A click, so the browser will actually show the permission prompt. It is
  // this, not the call site, that makes the prompt appear at all.
  async function enableDesktopNotifs() {
    if (api.notificationState() === "unsupported") {
      toast("info", "This browser can't show desktop notifications");
      return;
    }
    const before = Notification.permission;
    const res = await api.askNotificationPermission();
    if (res === "granted") toast("success", "Notifications enabled");
    else if (res === "denied") {
      toast("error", before === "denied"
        ? "Notifications are blocked for this site — allow them in the browser's site settings."
        : "Notifications were blocked — allow them in the browser's site settings.");
    } else {
      toast("info", "No answer from the browser — try again, and allow notifications when asked.");
    }
    api.ensureNotifications();
  }

  async function saveAuto() {
    busyAuto = true;
    try {
      const r = await api.saveAutomations(auto);
      auto = r.automation || auto;
      toast("success", "Automation settings saved");
    } catch (e) {
      toast("error", e?.message || "Save failed");
    } finally {
      busyAuto = false;
    }
  }

  async function saveSla() {
    busySla = true;
    try {
      const r = await api.saveSla({ sla_enabled: slaEnabled, sla_hours: parseInt(slaHours, 10) || 24 });
      slaEnabled = !!r.slaEnabled;
      slaHours = Number(r.slaHours) || 24;
      appState.slaConfig = { enabled: slaEnabled, hours: slaHours };
      toast("success", "SLA settings saved");
    } catch (e) {
      toast("error", e?.message || "Save failed");
    } finally {
      busySla = false;
    }
  }

  async function saveCsat() {
    busyCsat = true;
    try {
      const r = await api.saveCsat(csatEnabled);
      csatEnabled = !!r.csatEnabled;
      toast("success", csatEnabled ? "CSAT surveys enabled" : "CSAT surveys disabled");
    } catch (e) {
      toast("error", e?.message || "Save failed");
    } finally {
      busyCsat = false;
    }
  }

  async function startWatch(inboxId) {
    busyWatch = inboxId;
    try {
      const r = await api.pbRequest("POST", `/mailbox/inboxes/${inboxId}/watch`);
      toast("success", "Watch started · historyId " + (r.historyId || "-"));
    } catch (e) {
      toast("error", (e?.message || "Watch failed") + " — enable Poll sync (below) as the fallback");
    } finally {
      busyWatch = "";
    }
  }

  async function loadMailboxes() {
    try {
      const mb = await api.listMailboxes();
      mailboxes = mb.inboxes || [];
    } catch (_) {}
  }

  // Settings tabs follow the WAI-ARIA tabs pattern: one tab stop for the
  // strip, arrows/Home/End move between tabs (selection follows focus).
  const SETTINGS_TABS = [
    { id: "connection", label: "Connection" },
    { id: "mailboxes", label: "Mailboxes" },
    { id: "content", label: "Content" },
    { id: "automation", label: "Automation" },
    { id: "people", label: "People" }
  ];
  function onTabKey(e) {
    const ids = SETTINGS_TABS.map((t) => t.id);
    let i = ids.indexOf(tab);
    if (e.key === "ArrowRight") i = (i + 1) % ids.length;
    else if (e.key === "ArrowLeft") i = (i - 1 + ids.length) % ids.length;
    else if (e.key === "Home") i = 0;
    else if (e.key === "End") i = ids.length - 1;
    else return;
    e.preventDefault();
    tab = ids[i];
    requestAnimationFrame(() => document.getElementById("stab-" + ids[i])?.focus());
  }
</script>

<div class="settings form-ui">
  <header class="page-head">
    <div>
      <h1 class="page-title">Settings</h1>
      <p class="page-sub">Workspace connection, mailboxes, content, automation and people.</p>
    </div>
  </header>
  {#if !loaded}
    <p class="muted">Loading…</p>
  {:else if !isAdmin}
    <div class="card">
      <p><strong>Admin only.</strong></p>
      <p class="muted">Sign out and sign back in with the PocketBase admin account (or use the admin sign-in on the login screen) to manage the Google connection.</p>
    </div>
  {:else}
    <div class="tabs" role="tablist" aria-label="Settings sections">
      {#each SETTINGS_TABS as st (st.id)}
        <button
          type="button"
          role="tab"
          id="stab-{st.id}"
          aria-controls="settings-panel"
          aria-selected={tab === st.id}
          tabindex={tab === st.id ? 0 : -1}
          class:on={tab === st.id}
          onclick={() => (tab = st.id)}
          onkeydown={onTabKey}
        >{st.label}</button>
      {/each}
    </div>

    <div class="tab-panel" role="tabpanel" id="settings-panel" aria-labelledby="stab-{tab}">

    {#if tab === "connection"}
    <!-- Per-mailbox Google OAuth (preferred) -->
    <section class="card">
      <h2>Google connection</h2>
      <p class="muted">Each mailbox is connected on its own: in <strong>Mailboxes</strong>, click “Connect with Google” and sign in as that mailbox. The app can then reach only the mailboxes connected this way.</p>
      {#if oauthInfo}
        <ul class="ready-list">
          <li class:ok={oauthInfo.clientConfigured} class:err={!oauthInfo.clientConfigured}>
            {oauthInfo.clientConfigured ? "✅ Google OAuth client found (the one used for Google sign-in)" : "❌ No Google OAuth client: enable Google sign-in for users first"}
          </li>
          <li class:ok={oauthInfo.tokenKeySet} class:err={!oauthInfo.tokenKeySet}>
            {oauthInfo.tokenKeySet ? "✅ Token encryption key set" : "❌ MAILBOX_TOKEN_KEY (32 characters) is not set on the server"}
          </li>
          <li class="muted">Authorized redirect URI to add to that OAuth client in Google Cloud: <code>{oauthInfo.redirectUri}</code></li>
        </ul>
      {/if}
    </section>

    <!-- Legacy: service account / domain-wide delegation -->
    <section class="card">
      <h2>Service account (legacy, domain-wide delegation)</h2>
      <p class="muted">Only needed for mailboxes that are not connected with Google above. Domain-wide delegation can reach every user in the domain; the server limits it to MAILBOX_ALLOWED_MAILBOXES.</p>
      {#if saEmail}
        <p class="ok">Connected as <strong>{saEmail}</strong></p>
        <button class="md3-btn outlined" onclick={removeKey}>Remove key</button>
      {:else}
        <p class="muted">No service-account key stored yet. Paste the JSON below (or upload the .json file).</p>
      {/if}
      <p class="muted">
        Don’t have a GCP project yet?
        <a
          href="https://shell.cloud.google.com/cloudshell/editor?cloudshell_git_repo=https://github.com/wannaco/gw-mailbox.git&cloudshell_tutorial=tutorial.md&cloudshell_workspace=."
          target="_blank"
          rel="noopener"
        >Open setup tutorial in Cloud Shell ↗</a>
      </p>
      <textarea class="sa-input" rows="6" bind:value={saJson} placeholder="Paste the full service-account JSON here"></textarea>
      <div class="row-btns">
        <button class="md3-btn primary" onclick={saveKey} disabled={busySave || !saJson.trim()}>
          {busySave ? "Saving…" : saEmail ? "Replace key" : "Save key"}
        </button>
        <label class="md3-btn tonal file-btn">
          Upload .json file
          <input type="file" accept=".json,application/json" hidden onchange={onFile} bind:this={fileInput} />
        </label>
      </div>
    </section>

    <!-- Connection test -->
    <section class="card">
      <h2>Test connection</h2>
      <label class="field-row">
        <span>Mailbox to impersonate</span>
        <input type="email" bind:value={testSubject} placeholder="team@thinkcloud.dev" />
      </label>
      <button class="md3-btn tonal" onclick={runTest} disabled={busyTest || !saEmail}>
        {busyTest ? "Testing…" : "Test with this mailbox"}
      </button>
      {#if testResult}
        <p class:ok={testResult.startsWith("ok")} class:err={testResult.startsWith("err")}>
          {testResult.startsWith("ok:") ? "✅ " + testResult.slice(3) : "❌ " + testResult.slice(4)}
        </p>
      {/if}
    </section>

    <!-- Sync mode -->
    <section class="card">
      <h2>Sync</h2>
      <label class="switch-row">
        <span>
          <strong>Poll every minute</strong>
          <span class="muted">Works with just the key — no Pub/Sub. New mail appears ~1 min after arrival.</span>
        </span>
        <input type="checkbox" checked={pollSync} onchange={togglePoll} disabled={busyPoll} />
      </label>
    </section>
    {/if}

    {#if tab === "mailboxes"}
    <section class="card">
      <h2>Mailboxes</h2>
      <p class="muted">Add the Google Workspace mailboxes you want this team to use, then click <strong>Connect with Google</strong> and sign in as that mailbox (not as yourself). New mail syncs when Poll or Watch is on.</p>
      <p class="muted">New mailboxes only receive <strong>new</strong> incoming mail by default. Tick "Import existing mail on setup" below to also pull the mail already sitting in the Gmail inbox when you add it.</p>

      <ul class="inbox-list">
        {#each mailboxes as mb (mb.id)}
          <li>
            <div class="mb-main">
              <div class="mb-title">
                <span class="inbox-name">{mb.name}</span>
                <span class="muted">{mb.email_address}</span>
                <span class="pill" class:off={!mb.is_active}>{mb.is_active ? "active" : "paused"}</span>
              </div>
              <div class="mb-auth">
                {#if mb.oauth_connected && !mb.oauth_error}
                  <span class="ok small">✅ Connected with Google as {mb.oauth_email}</span>
                {:else if mb.oauth_connected && mb.oauth_error}
                  <span class="err small">⚠️ Reconnect needed: Google no longer accepts this mailbox’s access</span>
                {:else if mb.dwd_allowed}
                  <span class="muted small">Using the legacy service account. Connect with Google to switch.</span>
                {:else}
                  <span class="err small">Not connected: no mail syncs until you connect it</span>
                {/if}
                {#if mb.sync_error && !(mb.oauth_connected && mb.oauth_error)}
                  <span class="err small">Last sync error: {mb.sync_error}</span>
                {/if}
              </div>
              <div class="mb-agents">
                <span class="muted small">Agents:</span>
                {#each agentOptions as u (u.id)}
                  <label class="ag-check">
                    <input
                      type="checkbox"
                      checked={mb.allowed_users.some((x) => x.id === u.id)}
                      onchange={(ev) => {
                        const has = mb.allowed_users.some((x) => x.id === u.id);
                        if (ev.target.checked && !has) mb.allowed_users = [...mb.allowed_users, { id: u.id, name: u.name || u.email }];
                        if (!ev.target.checked && has) mb.allowed_users = mb.allowed_users.filter((x) => x.id !== u.id);
                        saveMbAgents(mb);
                      }}
                    />{u.name || u.email}
                  </label>
                {/each}
              </div>
            </div>
            <div class="mb-actions">
              {#if !mb.oauth_connected || mb.oauth_error}
                <button class="md3-btn primary small" onclick={() => connectMb(mb)} disabled={busyOAuth === mb.id}>
                  {busyOAuth === mb.id ? "Opening Google…" : mb.oauth_connected ? "Reconnect" : "Connect with Google"}
                </button>
              {:else}
                <button class="md3-btn tonal small" onclick={() => disconnectMb(mb)} disabled={busyOAuth === mb.id}>
                  {busyOAuth === mb.id ? "Disconnecting…" : "Disconnect"}
                </button>
              {/if}
              <button class="md3-btn tonal small" onclick={() => startWatch(mb.id)} disabled={busyWatch === mb.id}>
                {busyWatch === mb.id ? "Watching…" : "Watch"}
              </button>
              <button class="md3-btn tonal small" onclick={() => toggleInbox(mb.id)} disabled={!!savingMb}>
                {mb.is_active ? "Pause" : "Activate"}
              </button>
              <button class="md3-btn tonal small danger" onclick={() => removeInbox(mb.id)} disabled={!!savingMb}>Delete</button>
            </div>
          </li>
        {:else}
          <li class="muted">No mailboxes yet — add one below.</li>
        {/each}
      </ul>

      <div class="add-inbox">
        <input type="text" bind:value={newName} placeholder="Name (Support…)" />
        <input type="email" bind:value={newEmail} placeholder="mailbox@thinkcloud.dev" />
      </div>
      <div class="add-agents">
        <span class="muted small">Agents with access:</span>
        {#each agentOptions as u (u.id)}
          <label class="ag-check">
            <input type="checkbox" checked={newUserIds.includes(u.id)} onchange={() => toggleNewAgent(u.id)} />{u.name || u.email}
          </label>
        {/each}
      </div>
      <label class="ag-check" style="margin-top:8px;display:inline-flex;gap:6px">
        <input type="checkbox" bind:checked={newImportHistory} />
        <span><strong>Import existing mail on setup</strong> <span class="muted small">— tick to also pull the mail already in this Gmail inbox when it's added; leave off to start fresh and only receive new incoming email.</span></span>
      </label>
      <div class="row-btns" style="margin-top:8px">
        <button class="md3-btn primary" onclick={addInbox} disabled={busyAdd || !newName.trim() || !newEmail.trim()}>
          {busyAdd ? "Adding…" : "Add mailbox"}
        </button>
      </div>
      <p class="hint">Tip: “Watch” needs a Pub/Sub topic configured in env (GOOGLE_PUBSUB_TOPIC). If you don't use Pub/Sub, enable Poll instead — new mail appears ~1 min later.</p>
    </section>
    {/if}

    {#if tab === "content"}

    <!-- Labels / categories -->
    <section class="card">
      <h2>Labels & categories</h2>
      <p class="muted">Extra categories you can tag onto tickets (besides the kanban statuses). Applied per-ticket from the thread panel.</p>
      <ul class="inbox-list">
        {#each labels as lb (lb.id)}
          <li>
            <span class="lbl-dot" style="background:{lb.color || '#888'}"></span>
            <span class="inbox-name">{lb.name}</span>
            <button class="md3-btn tonal small danger" onclick={() => removeLabel(lb.id)}>Delete</button>
          </li>
        {:else}
          <li class="muted">No labels yet — create some below.</li>
        {/each}
      </ul>
      <div class="add-inbox">
        <input type="text" bind:value={newLabel} placeholder="New label (e.g. VIP, Billing, Urgent)" />
        <input type="color" bind:value={newLabelColor} style="width:44px;height:40px;padding:2px" title="Label color" />
        <button class="md3-btn primary small" onclick={addLabel} disabled={!newLabel.trim()}>Add label</button>
      </div>
    </section>

    <!-- Canned responses -->
    <section class="card">
      <h2>Canned responses</h2>
      <p class="muted">Quick replies inserted with “/” in the reply editor. Type e.g. <code>/hours</code> in a reply to use one.</p>
      <ul class="inbox-list">
        {#each canned as c (c.id)}
          <li>
            <span class="inbox-name">/{c.title}</span>
            <span class="muted can-body">{c.body.replace(/\s+/g, " ").trim().slice(0, 80)}{c.body.length > 80 ? "…" : ""}</span>
            <button class="md3-btn tonal small danger" onclick={() => removeCanned(c.id)}>Delete</button>
          </li>
        {:else}
          <li class="muted">No canned responses yet — add one below.</li>
        {/each}
      </ul>
      <div class="add-inbox">
        <input type="text" bind:value={newCannedTitle} placeholder="Command (e.g. hours)" style="max-width:180px" />
      </div>
      <div style="margin:6px 0">
        <textarea class="canned-body" rows="3" bind:value={newCannedBody} placeholder="Response text… (type / + this command in a reply to insert)"></textarea>
      </div>
      <div class="row-btns">
        <button class="md3-btn primary small" onclick={addCanned} disabled={!newCannedTitle.trim() || !newCannedBody.trim()}>Add response</button>
      </div>
    </section>
    {/if}

    {#if tab === "automation"}

    <!-- Ticket automations -->
    <section class="card">
      <h2>Ticket automations</h2>
      <p class="muted">When a ticket sits in <b>Waiting on customer</b>, auto-send follow-up nudges and optionally auto-close if the customer never replies.</p>

      <label class="switch-row" style="margin:10px 0">
        <span><strong>Enable follow-ups</strong>
          <span class="muted">Send nudge emails to the customer after a delay.</span></span>
        <input type="checkbox" bind:checked={auto.followup_enabled} />
      </label>

      <div class="auto-grid">
        <label class="field-row">
          <span>Wait before first follow-up (hours)</span>
          <input type="number" min="0" bind:value={auto.followup_delay_h} />
        </label>
        <label class="field-row">
          <span>Resend every (hours)</span>
          <input type="number" min="0" bind:value={auto.followup_interval_h} />
        </label>
        <label class="field-row">
          <span>Max follow-ups before close</span>
          <input type="number" min="1" bind:value={auto.followup_max} />
        </label>
      </div>

      <label class="switch-row" style="margin:8px 0 12px">
        <span><strong>Auto-close after max follow-ups</strong>
          <span class="muted">Close the ticket if the customer hasn't replied after the last nudge (assignee gets a notification).</span></span>
        <input type="checkbox" bind:checked={auto.autoclose_enabled} />
      </label>

      <div style="margin:6px 0">
        <label class="field-row">
          <span>Email subject (optional — leave empty to reuse the ticket's exact subject so the nudge stays in the same thread)</span>
          <input type="text" bind:value={auto.followup_subject} placeholder={"Re: {{" + "subject}}"} />
        </label>
      </div>
      <label class="field-row">
        <span>Follow-up body</span>
        <textarea class="canned-body" rows="4" bind:value={auto.followup_body}
          placeholder={"Hi {{" + "customer_name}}, just checking in…"}></textarea>
        <span class="hint">Placeholders: {`{{customer_name}}`} {`{{customer_email}}`} {`{{subject}}`} {`{{inbox}}`}</span>
      </label>

      <div class="row-btns" style="margin-top:10px">
        <button class="md3-btn primary" onclick={saveAuto} disabled={busyAuto}>{busyAuto ? "Saving…" : "Save automation settings"}</button>
      </div>
    </section>

    <!-- SLA & escalation -->
    <section class="card">
      <h2>SLA &amp; escalation</h2>
      <p class="muted">Every <b>new</b> or <b>in-progress</b> ticket gets a first-response deadline (<span class="sla-now">now + {slaHours}h</span>). Tickets past their deadline surface <b class="sla-red">SLA overdue</b> in red on the list and board — and the hourly monitor escalates them (status → <i>Escalated</i>, internal note + webhook).</p>

      <label class="switch-row" style="margin:10px 0">
        <span><strong>Enable SLA tracking</strong>
          <span class="muted">When off: no SLA chips, and breaches are never auto-escalated.</span></span>
        <input type="checkbox" bind:checked={slaEnabled} />
      </label>

      <div class="auto-grid">
        <label class="field-row">
          <span>First-response SLA (hours)</span>
          <input type="number" min="1" max="8760" bind:value={slaHours} />
        </label>
      </div>
      <p class="muted" style="margin:8px 0 0">Applies to new tickets from the moment they arrive. Existing tickets keep their original deadline.</p>

      <div class="row-btns" style="margin-top:12px">
        <button class="md3-btn primary" onclick={saveSla} disabled={busySla}>{busySla ? "Saving…" : "Save SLA settings"}</button>
      </div>
    </section>
    {/if}

    {#if tab === "people"}

    <!-- Agents & signatures -->
    <section class="card">
      <h2>Agents &amp; signatures</h2>
      <p class="muted">Set an agent's email signature on their behalf (they can also edit their own from the avatar menu → My profile). The signature auto-appends to that agent's replies when they enable it.</p>
      <div style="display:grid;gap:14px;margin-top:8px">
        {#each agentOptions as u (u.id)}
          <div class="ag-sig">
            <div class="ag-sig-head">
              <strong>{u.name || u.email}</strong>
              <span class="muted">{u.email}</span>
              <label class="ag-check" style="margin-left:auto">
                <input type="checkbox" bind:checked={u.signature_auto} /> auto-insert
              </label>
            </div>
            <textarea rows="3" bind:value={u.signature} placeholder="-- \n\nName\nRole · Company…"></textarea>
            <div class="row-btns">
              <button class="md3-btn primary small" onclick={() => saveAgentSig(u)} disabled={busySig === u.id}>
                {busySig === u.id ? "Saving…" : "Save"}
              </button>
            </div>
          </div>
        {:else}
          <p class="muted">No agents yet.</p>
        {/each}
      </div>
    </section>

    <!-- Mentions & notifications -->
    <section class="card">
      <h2>Mentions &amp; notifications</h2>
      <p class="muted">Admins aren't in the agents directory, so agents can't @-mention them by default. Tick the admins below who should be mentionable (and notified) in internal notes.</p>

      <div style="margin:8px 0">
        {#each admins as a (a.id)}
          <label class="ag-check" style="display:flex;align-items:center;gap:6px;margin:4px 0">
            <input type="checkbox" checked={mentionAdminIds.includes(a.id)} onchange={() => toggleAdminMention(a.id)} />
            {a.name || a.email} <span class="muted">({a.email})</span>
          </label>
        {:else}
          <span class="muted">No admin accounts found.</span>
        {/each}
      </div>
      <div class="row-btns">
        <button class="md3-btn primary small" onclick={saveMentionPrefs} disabled={busyAuto}>Save mention preferences</button>
        <button class="md3-btn tonal small" onclick={enableDesktopNotifs}>Enable desktop notifications</button>
      </div>
      <p class="hint">Desktop notifications are requested after sign-in, or tap the button to (re)prompt.</p>
    </section>

    <!-- Customer satisfaction (CSAT) -->
    <section class="card">
      <h2>Customer satisfaction (CSAT)</h2>
      <p class="muted">When a ticket is <b>closed</b>, email the customer a 1–5 star survey link they can answer without signing in. Results appear in the thread. <b>Disabled by default</b> — no survey is ever sent until you turn this on.</p>

      <label class="switch-row" style="margin:10px 0">
        <span><strong>Send CSAT surveys on close</strong>
          <span class="muted">Emails “How did we do?” with a unique link each time a ticket is closed (skipped if a survey is already pending for that ticket).</span></span>
        <input type="checkbox" bind:checked={csatEnabled} />
      </label>

      <div class="row-btns" style="margin-top:12px">
        <button class="md3-btn primary" onclick={saveCsat} disabled={busyCsat}>{busyCsat ? "Saving…" : "Save CSAT settings"}</button>
      </div>
    </section>
    {/if}
    </div>
  {/if}

  <p class="legal">
    Includes PocketBase (MIT, © Gani Georgiev), Svelte (MIT) and the Inter typeface (OFL-1.1).
    <a href="/notices">Third-party notices</a>
  </p>
</div>

<style>
  .legal {
    margin: 26px 0 0;
    padding-top: 14px;
    border-top: 1px solid var(--m3-outline-variant);
    color: var(--m3-on-surface-variant-2);
    font: var(--m3-type-body-sm);
    text-align: center;
  }

  .legal a {
    color: var(--m3-on-surface-variant);
    text-decoration: underline;
  }

  .settings {
    max-width: 760px;
    margin: 0 auto;
    padding: 24px 20px 60px;
    height: 100%;
    overflow-y: auto;
    -webkit-overflow-scrolling: touch;
    box-sizing: border-box;
  }

  .tabs {
    display: flex;
    gap: 2px;
    /* One scrolling row; wrapping cut "Automation" off on phones. */
    flex-wrap: nowrap;
    overflow-x: auto;
    scrollbar-width: none;
    margin-bottom: 22px;
    border-bottom: 1px solid var(--m3-outline-variant);
    width: 100%;
  }
  .tabs button {
    position: relative;
    border: 0;
    background: none;
    padding: 10px 14px;
    margin-bottom: -1px;
    border-radius: 6px 6px 0 0;
    font: var(--m3-type-label-lg);
    letter-spacing: 0.01em;
    color: var(--m3-on-surface-variant);
    cursor: pointer;
    white-space: nowrap;
    transition: color 0.15s ease, background 0.15s ease;
  }
  .tabs button:hover:not(.on) {
    color: var(--m3-on-surface);
    background: var(--m3-row-hover);
  }
  .tabs button.on {
    color: var(--m3-on-surface);
    font-weight: 600;
  }
  .tabs button.on::after {
    content: "";
    position: absolute;
    left: 10px;
    right: 10px;
    bottom: -1px;
    height: 2px;
    border-radius: 2px 2px 0 0;
    background: var(--m3-primary);
  }

  /* Card surface comes from .form-ui .card (m3.css); only spacing here. */
  .card {
    margin-bottom: 16px;
  }

  h2 {
    font: var(--m3-type-title-md);
    margin-bottom: 10px;
  }

  .muted {
    color: var(--m3-on-surface-variant);
    font: var(--m3-type-body-sm);
  }

  .ok {
    color: var(--m3-success);
    font-weight: 600;
  }

  .err {
    color: var(--m3-error);
    font-weight: 600;
  }

  .sa-input {
    width: 100%;
    margin: 10px 0;
    border: 1px solid var(--m3-outline-variant);
    border-radius: var(--m3-shape-sm);
    padding: 10px;
    font-family: ui-monospace, Menlo, Consolas, monospace;
    font-size: 0.78rem;
    resize: vertical;
    background: var(--m3-surface-container-lowest);
  }

  .row-btns {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
  }

  .file-btn input {
    display: none;
  }

  .field-row {
    display: flex;
    flex-direction: column;
    gap: 6px;
    margin: 10px 0;
    font: var(--m3-type-label-md);
    color: var(--m3-on-surface-variant);
  }

  .field-row input,
  .add-inbox input {
    height: 40px;
    border: 1px solid var(--m3-outline-variant);
    border-radius: var(--m3-shape-sm);
    padding: 0 12px;
    background: var(--m3-surface-container-lowest);
    max-width: 360px;
  }

  .switch-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .sla-now { color: var(--m3-primary); font-weight: 600; }
  .sla-red { color: var(--m3-danger); font-weight: 700; }

  .switch-row > span {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .inbox-list {
    list-style: none;
    margin: 0 0 12px;
    padding: 0;
  }

  .inbox-list li {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 0;
    border-bottom: 1px solid var(--m3-outline-variant);
  }

  .mb-main {
    flex: 1;
    min-width: 0;
  }

  .mb-title {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }

  .mb-agents {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    margin-top: 6px;
  }

  .ag-check {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font: var(--m3-type-label-sm);
    color: var(--m3-on-surface-variant);
  }

  .ag-sig {
    border: 1px solid var(--m3-outline-variant);
    border-radius: var(--m3-shape-sm);
    padding: 10px 12px;
    display: grid;
    gap: 6px;
  }
  .ag-sig-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .ag-sig textarea {
    width: 100%;
    border: 1px solid var(--m3-outline-variant);
    border-radius: var(--m3-shape-sm);
    padding: 7px 9px;
    font: var(--m3-type-body-sm);
    background: var(--m3-surface-container-lowest);
    resize: vertical;
    box-sizing: border-box;
  }

  .mb-actions {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }

  .add-agents {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    margin-top: 6px;
  }

  .small {
    font: var(--m3-type-label-sm);
  }

  .lbl-dot {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    flex: 0 0 auto;
  }

  .pill.off {
    opacity: 0.55;
  }

  .danger {
    color: var(--m3-error);
  }

  .can-body {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    flex: 1;
    min-width: 0;
  }

  .canned-body {
    width: 100%;
    border: 1px solid var(--m3-outline-variant);
    border-radius: var(--m3-shape-sm);
    padding: 8px 10px;
    font: var(--m3-type-body-sm);
    background: var(--m3-surface-container-lowest);
    resize: vertical;
  }

  .auto-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 10px;
  }

  code {
    background: var(--m3-surface-container-high);
    border-radius: 4px;
    padding: 0 5px;
  }

  .mb-auth {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: 4px 0;
  }
  .ready-list {
    list-style: none;
    padding: 0;
    margin: 8px 0 0;
    display: grid;
    gap: 6px;
  }
  .ready-list code {
    word-break: break-all;
  }
  .inbox-name {
    font-weight: 600;
    min-width: 90px;
  }

  .pill {
    font: var(--m3-type-label-sm);
    background: var(--m3-surface-container-high);
    border-radius: 999px;
    padding: 2px 10px;
    color: var(--m3-on-surface-variant);
  }

  .add-inbox {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
  }

  .hint {
    margin-top: 8px;
    color: var(--m3-on-surface-variant-2);
    font: var(--m3-type-body-sm);
  }

  @media (max-width: 640px) {
    .settings-wrap,
    .wrap {
      padding: 12px 10px 28px;
    }
    .tabs {
      flex-wrap: nowrap;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      scrollbar-width: none;
    }
    .tabs::-webkit-scrollbar {
      display: none;
    }
    .tabs button {
      flex: 0 0 auto;
      white-space: nowrap;
    }
    .card {
      padding: 12px;
    }
    .field-row {
      flex-direction: column;
      align-items: stretch;
      gap: 4px;
    }
    .field-row input,
    .field-row select,
    .add-inbox input {
      max-width: none !important;
      width: 100%;
    }
  }
</style>
