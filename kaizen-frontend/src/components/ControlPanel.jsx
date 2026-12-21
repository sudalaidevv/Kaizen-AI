import { useCallback, useEffect, useState } from "react";
import { X } from "lucide-react";

const DEFAULT_SETTINGS = {
  model: "",
  embedding_model: "",
  temperature: 0.25,
  max_tokens: 256,
  context_size: 2048,
  web_search_enabled: true,
  memory_enabled: true,
  history_enabled: true,
  rag_enabled: true,
  voice_enabled: true,
  keep_alive: "-1",
  language: "English",
  theme: "dark",
  font_size: "medium",
  sidebar_preference: "expanded",
  enter_to_send: true,
  assistant_name: "KAIZEN",
  response_length: "Concise",
  response_animation_speed: "fast",
  tone: "Balanced",
  custom_instructions: "",
  notifications: true,
};

function normalizeSettings(raw = {}, fallbackModel = "") {
  return {
    ...DEFAULT_SETTINGS,
    ...raw,
    model: raw?.model ?? fallbackModel ?? "",
    assistant_name: raw?.assistant_name || "KAIZEN",
    language: raw?.language || "English",
    theme: raw?.theme || "dark",
    font_size: raw?.font_size || "medium",
    sidebar_preference: raw?.sidebar_preference || "expanded",
    response_length: raw?.response_length || "Concise",
    response_animation_speed: raw?.response_animation_speed || "fast",
    tone: raw?.tone || "Balanced",
    custom_instructions: raw?.custom_instructions || "",
    enter_to_send: raw?.enter_to_send !== false,
    notifications: raw?.notifications !== false,
  };
}

function ControlPanel({
  apiBase,
  open,
  tab,
  onClose,
  pendingAction,
  onActionResult,
  sessionToken,
  userId,
  user,
  onLogout,
  currentSettings,
  onSettingsSaved,
  onSettingsSync,
}) {
  const authHeaders = useCallback((headers = {}) => {
    const next = { ...headers };
    if (sessionToken) next.Authorization = `Bearer ${sessionToken}`;
    return next;
  }, [sessionToken]);

  const [activeTab, setActiveTab] = useState(tab || "settings");
  const [savedSettings, setSavedSettings] = useState(() => normalizeSettings(currentSettings));
  const [draftSettings, setDraftSettings] = useState(() => normalizeSettings(currentSettings));
  const [settingsLoading, setSettingsLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [memories, setMemories] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [actionLogs, setActionLogs] = useState([]);
  const [status, setStatus] = useState("");
  const [statusType, setStatusType] = useState("info");
  const [ragStatus, setRagStatus] = useState(null);
  const [memoryKey, setMemoryKey] = useState("");
  const [memoryValue, setMemoryValue] = useState("");
  const [uploadProgress, setUploadProgress] = useState(0);
  const [models, setModels] = useState([]);
  const [modelsStatus, setModelsStatus] = useState(null);

  useEffect(() => {
    if (!open) return;
    let active = true;
    const load = async () => {
      setStatus("");
      setStatusType("info");
      try {
        if (activeTab === "settings" || activeTab === "privacy") {
          setSettingsLoading(true);
          const res = await fetch(`${apiBase}/settings`, { headers: authHeaders(), credentials: "include" });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(data.detail || "Could not load settings.");
          if (!active) return;
          const normalized = normalizeSettings(data.settings, currentSettings?.model);
          setSavedSettings(normalized);
          setDraftSettings(normalized);

          if (activeTab === "settings") {
            const [modelsRes, healthRes] = await Promise.all([
              fetch(`${apiBase}/models`, { headers: authHeaders(), credentials: "include" }),
              fetch(`${apiBase}/health`),
            ]);
            if (!active) return;
            if (modelsRes.ok) {
              const modelData = await modelsRes.json();
              setModels(modelData.installed_models || []);
              setModelsStatus(modelData);
            }
            if (healthRes.ok) {
              const healthData = await healthRes.json();
              setModelsStatus((current) => ({ ...current, ...healthData.ollama }));
            }
          }
        } else if (activeTab === "memory") {
          const res = await fetch(`${apiBase}/memory`, { headers: authHeaders(), credentials: "include" });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(data.detail || "Could not load memories.");
          if (active) setMemories(data.memories || []);
        } else if (activeTab === "rag") {
          const [docsRes, statusRes] = await Promise.all([
            fetch(`${apiBase}/rag/documents`, { headers: authHeaders(), credentials: "include" }),
            fetch(`${apiBase}/rag/status`, { headers: authHeaders(), credentials: "include" }),
          ]);
          const docsData = await docsRes.json().catch(() => ({}));
          const statusData = await statusRes.json().catch(() => ({}));
          if (active) {
            setDocuments(docsData.documents || []);
            setRagStatus(statusData);
          }
        } else if (activeTab === "actions") {
          const res = await fetch(`${apiBase}/actions/logs`, { headers: authHeaders(), credentials: "include" });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(data.detail || "Could not load action logs.");
          if (active) setActionLogs(data.logs || []);
        }
      } catch (error) {
        if (active) {
          setStatus(error.message || "Could not load panel data.");
          setStatusType("error");
        }
      } finally {
        if (active) setSettingsLoading(false);
      }
    };
    load();
    return () => { active = false; };
  }, [apiBase, open, activeTab, authHeaders, currentSettings?.model]);

  if (!open) return null;

  const updateDraft = (key, value) => {
    setDraftSettings((current) => ({ ...current, [key]: value }));
  };

  const handleCancel = () => {
    setDraftSettings(savedSettings);
    setStatus("");
    setStatusType("info");
    onClose();
  };

  const validateSettings = (candidate) => {
    if (!candidate.assistant_name?.trim()) return "Assistant name cannot be empty.";
    const temp = Number(candidate.temperature);
    if (Number.isNaN(temp) || temp < 0 || temp > 2) return "Temperature must be between 0 and 2.";
    const maxTokens = Number(candidate.max_tokens);
    if (!Number.isInteger(maxTokens) || maxTokens < 32 || maxTokens > 4096) return "Max tokens must be between 32 and 4096.";
    const contextSize = Number(candidate.context_size);
    if (!Number.isInteger(contextSize) || contextSize < 512 || contextSize > 32768) return "Context size must be between 512 and 32768.";
    return null;
  };

  const saveSettings = async (event) => {
    event.preventDefault();
    if (saving) return;

    const validationError = validateSettings(draftSettings);
    if (validationError) {
      setStatus(validationError);
      setStatusType("error");
      return;
    }

    setSaving(true);
    setStatus("");
    setStatusType("info");

    const payload = {
      ...draftSettings,
      assistant_name: draftSettings.assistant_name.trim(),
      temperature: Number(draftSettings.temperature),
      max_tokens: Number(draftSettings.max_tokens),
      context_size: Number(draftSettings.context_size),
      model: draftSettings.model || undefined,
      embedding_model: draftSettings.embedding_model || undefined,
    };

    try {
      const res = await fetch(`${apiBase}/settings`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg = Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail;
        throw new Error(msg || "Settings update failed.");
      }
      const next = normalizeSettings(data.settings);
      setSavedSettings(next);
      setDraftSettings(next);
      onSettingsSaved?.(next);
    } catch (error) {
      setStatus(error.message || "Could not save settings. Please try again.");
      setStatusType("error");
    } finally {
      setSaving(false);
    }
  };

  const updatePrivacyToggle = async (key, value) => {
    if (saving) return;
    const previous = savedSettings[key];
    setSavedSettings((cur) => ({ ...cur, [key]: value }));
    setDraftSettings((cur) => ({ ...cur, [key]: value }));
    setSaving(true);
    setStatus("");
    setStatusType("info");
    try {
      const res = await fetch(`${apiBase}/settings`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({ [key]: value }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Could not update privacy setting.");
      const next = normalizeSettings(data.settings);
      setSavedSettings(next);
      setDraftSettings(next);
      onSettingsSync?.(next);
      setStatus("Privacy preference saved.");
      setStatusType("success");
    } catch (error) {
      setSavedSettings((cur) => ({ ...cur, [key]: previous }));
      setDraftSettings((cur) => ({ ...cur, [key]: previous }));
      setStatus(error.message || "Could not update privacy setting.");
      setStatusType("error");
    } finally {
      setSaving(false);
    }
  };

  const saveMemory = async (event) => {
    event.preventDefault();
    setStatus("");
    try {
      const res = await fetch(`${apiBase}/memory`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({ memory_key: memoryKey, memory_value: memoryValue, category: "general", importance: 3 }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setStatus(data.detail || data.message || "Memory could not be saved.");
        setStatusType("error");
        return;
      }
      setMemoryKey("");
      setMemoryValue("");
      setStatus("Memory saved.");
      setStatusType("success");
      const refresh = await fetch(`${apiBase}/memory`, { headers: authHeaders(), credentials: "include" });
      if (refresh.ok) setMemories((await refresh.json()).memories || []);
    } catch {
      setStatus("Memory could not be saved.");
      setStatusType("error");
    }
  };

  const updateMemory = async (memory) => {
    const value = window.prompt("Edit memory value", memory.memory_value);
    if (value === null) return;
    const res = await fetch(`${apiBase}/memory/${encodeURIComponent(memory.memory_key)}`, {
      method: "PUT",
      headers: authHeaders({ "Content-Type": "application/json" }),
      credentials: "include",
      body: JSON.stringify({ memory_value: value, category: memory.category || "general" }),
    });
    if (!res.ok) {
      setStatus("Memory update failed.");
      setStatusType("error");
      return;
    }
    setMemories((items) => items.map((item) => item.memory_key === memory.memory_key ? { ...item, memory_value: value } : item));
  };

  const deleteMemory = async (memoryKeyToDelete) => {
    if (!window.confirm("Delete this saved memory?")) return;
    const res = await fetch(`${apiBase}/memory/${encodeURIComponent(memoryKeyToDelete)}`, { method: "DELETE", headers: authHeaders(), credentials: "include" });
    if (!res.ok) {
      setStatus("Memory deletion failed.");
      setStatusType("error");
      return;
    }
    setMemories((items) => items.filter((item) => item.memory_key !== memoryKeyToDelete));
  };

  const uploadDocument = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setStatus("");
    setUploadProgress(10);
    const form = new FormData();
    form.append("file", file);
    try {
      const res = await fetch(`${apiBase}/rag/upload`, { method: "POST", headers: authHeaders(), credentials: "include", body: form });
      setUploadProgress(80);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setStatus(data.detail || "Document upload failed.");
        setStatusType("error");
        setUploadProgress(0);
        return;
      }
      setUploadProgress(100);
      setStatus(`Uploaded ${data.document.filename}.`);
      setStatusType("success");
      const refresh = await fetch(`${apiBase}/rag/documents`, { headers: authHeaders(), credentials: "include" });
      if (refresh.ok) setDocuments((await refresh.json()).documents || []);
    } catch {
      setStatus("Document upload failed.");
      setStatusType("error");
      setUploadProgress(0);
    }
  };

  const deleteDocument = async (document) => {
    if (!window.confirm(`Delete ${document.filename}?`)) return;
    const res = await fetch(`${apiBase}/rag/documents/${encodeURIComponent(document.id)}`, { method: "DELETE", headers: authHeaders(), credentials: "include" });
    if (!res.ok) {
      setStatus("Document deletion failed.");
      setStatusType("error");
      return;
    }
    setDocuments((items) => items.filter((item) => item.id !== document.id));
  };

  const resolveAction = async (approved) => {
    if (!pendingAction) return;
    const res = await fetch(`${apiBase}/actions/confirm`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      credentials: "include",
      body: JSON.stringify({ action_id: pendingAction.action_id, approved }),
    });
    const data = await res.json().catch(() => ({}));
    onActionResult(data);
    setStatus(data.message || "Action resolved.");
    setStatusType("success");
  };

  const clearAllMemories = async () => {
    if (!window.confirm("Clear all saved memories? This cannot be undone.")) return;
    await Promise.all(memories.map((memory) =>
      fetch(`${apiBase}/memory/${encodeURIComponent(memory.memory_key)}`, { method: "DELETE", headers: authHeaders(), credentials: "include" })
    ));
    setMemories([]);
    setStatus("All memories cleared.");
    setStatusType("success");
  };

  const exportConversations = async () => {
    const conversationsRes = await fetch(`${apiBase}/conversations`, { headers: authHeaders(), credentials: "include" });
    if (!conversationsRes.ok) {
      setStatus("Could not export chat history.");
      setStatusType("error");
      return;
    }
    const conversationData = await conversationsRes.json();
    const exported = [];
    for (const conversation of conversationData.conversations || []) {
      const messagesRes = await fetch(`${apiBase}/conversations/${conversation.id}/messages`, { headers: authHeaders(), credentials: "include" });
      if (messagesRes.ok) {
        const messageData = await messagesRes.json();
        exported.push({ ...conversation, messages: messageData.messages || [] });
      }
    }
    const blob = new Blob([JSON.stringify(exported, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "kaizen-chat-history.json";
    link.click();
    URL.revokeObjectURL(url);
    setStatus("Chat history exported.");
    setStatusType("success");
  };

  const clearAllChats = async () => {
    if (!window.confirm("Delete all conversations? This cannot be undone.")) return;
    const res = await fetch(`${apiBase}/conversations`, { headers: authHeaders(), credentials: "include" });
    if (!res.ok) return;
    const data = await res.json();
    await Promise.all((data.conversations || []).map((conversation) =>
      fetch(`${apiBase}/conversations/${conversation.id}`, { method: "DELETE", headers: authHeaders(), credentials: "include" })
    ));
    window.location.reload();
  };

  const importConversations = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      const items = Array.isArray(parsed) ? parsed : parsed.conversations || [parsed];
      const storageKey = userId ? `kaizen-local-conversations:${userId}` : "kaizen-local-conversations";
      const existing = JSON.parse(window.localStorage.getItem(storageKey) || "[]");
      const merged = [...existing, ...items.map((item, index) => ({
        id: item.id || `imported-${Date.now()}-${index}`,
        title: item.title || "Imported conversation",
        messages: item.messages || [],
        imported: true,
      }))];
      window.localStorage.setItem(storageKey, JSON.stringify(merged));
      setStatus(`Imported ${items.length} conversation${items.length === 1 ? "" : "s"}. Reload to display imported history.`);
      setStatusType("success");
    } catch {
      setStatus("Import failed: choose a valid KAIZEN JSON export.");
      setStatusType("error");
    }
  };

  return (
    <div
      className="control-backdrop"
      role="dialog"
      aria-modal="true"
      onClick={(event) => {
        if (event.target === event.currentTarget) handleCancel();
      }}
    >
      <div className="control-panel">
        <div className="control-header">
          <h2>KAIZEN Controls</h2>
          <button className="icon-button" type="button" onClick={handleCancel} aria-label="Close controls">
            <X size={20} />
          </button>
        </div>
        <div className="control-tabs">
          {["settings", "memory", "rag", "actions", "privacy", "profile"].map((name) => (
            <button key={name} type="button" className={activeTab === name ? "active" : ""} onClick={() => setActiveTab(name)}>
              {name === "rag" ? "Documents" : name[0].toUpperCase() + name.slice(1)}
            </button>
          ))}
        </div>

        {status && <div className={`control-status ${statusType}`} role="status">{status}</div>}

        {activeTab === "settings" && (
          settingsLoading ? (
            <div className="control-status">Loading settings...</div>
          ) : (
            <div className="settings-sections">
              <form className="control-form" onSubmit={saveSettings}>
                <div className="settings-heading">General</div>
                <label>Application language
                  <select value={draftSettings.language} onChange={(e) => updateDraft("language", e.target.value)}>
                    <option value="English">English</option>
                    <option value="Tamil">Tamil</option>
                    <option value="Hindi">Hindi</option>
                  </select>
                </label>
                <label>Theme
                  <select value={draftSettings.theme} onChange={(e) => updateDraft("theme", e.target.value)}>
                    <option value="dark">Dark</option>
                    <option value="light">Light</option>
                    <option value="system">System</option>
                  </select>
                </label>
                <label>Font size
                  <select value={draftSettings.font_size} onChange={(e) => updateDraft("font_size", e.target.value)}>
                    <option value="small">Small</option>
                    <option value="medium">Medium</option>
                    <option value="large">Large</option>
                  </select>
                </label>
                <label>Sidebar preference
                  <select value={draftSettings.sidebar_preference} onChange={(e) => updateDraft("sidebar_preference", e.target.value)}>
                    <option value="expanded">Expanded</option>
                    <option value="collapsed">Collapsed</option>
                  </select>
                </label>
                <label className="toggle-row">
                  <span>Enter to send</span>
                  <input type="checkbox" checked={Boolean(draftSettings.enter_to_send)} onChange={(event) => updateDraft("enter_to_send", event.target.checked)} />
                </label>

                <div className="settings-heading">Personalization</div>
                <label>Assistant name
                  <input value={draftSettings.assistant_name} onChange={(e) => updateDraft("assistant_name", e.target.value)} maxLength={40} required />
                </label>
                <label>Response length
                  <select value={draftSettings.response_length} onChange={(e) => updateDraft("response_length", e.target.value)}>
                    <option value="Concise">Concise</option>
                    <option value="Balanced">Balanced</option>
                    <option value="Detailed">Detailed</option>
                  </select>
                </label>
                <label>Response animation
                  <select value={draftSettings.response_animation_speed} onChange={(e) => updateDraft("response_animation_speed", e.target.value)}>
                    <option value="fast">Fast</option>
                    <option value="normal">Normal</option>
                    <option value="relaxed">Relaxed</option>
                  </select>
                </label>
                <label>Tone
                  <select value={draftSettings.tone} onChange={(e) => updateDraft("tone", e.target.value)}>
                    <option value="Balanced">Balanced</option>
                    <option value="Friendly">Friendly</option>
                    <option value="Professional">Professional</option>
                    <option value="Technical">Technical</option>
                  </select>
                </label>
                <label className="full-field">Custom instructions
                  <textarea
                    rows={3}
                    value={draftSettings.custom_instructions}
                    onChange={(event) => updateDraft("custom_instructions", event.target.value)}
                    placeholder="Add custom instructions for how KAIZEN should respond."
                    maxLength={2000}
                  />
                </label>

                <div className="settings-heading">AI models</div>
                <label>Chat model
                  <select value={draftSettings.model || ""} onChange={(e) => updateDraft("model", e.target.value)}>
                    {models.map((model) => <option key={model.name || model} value={model.name || model}>{model.name || model}</option>)}
                    {!models.length && <option value={draftSettings.model || ""}>{draftSettings.model || "No models detected"}</option>}
                  </select>
                </label>
                <label>Embedding model
                  <input value={draftSettings.embedding_model || ""} onChange={(e) => updateDraft("embedding_model", e.target.value)} />
                </label>
                <label>Temperature
                  <input type="number" min="0" max="2" step="0.05" value={draftSettings.temperature ?? 0.25} onChange={(e) => updateDraft("temperature", e.target.value)} />
                </label>
                <label>Max tokens
                  <input type="number" min="32" max="4096" value={draftSettings.max_tokens ?? 256} onChange={(e) => updateDraft("max_tokens", e.target.value)} />
                </label>
                <label>Context size
                  <input type="number" min="512" max="32768" value={draftSettings.context_size ?? 2048} onChange={(e) => updateDraft("context_size", e.target.value)} />
                </label>
                <div className={`model-status ${modelsStatus?.reachable ? "ready" : ""}`}>
                  AI Provider: {modelsStatus?.reachable ? "Connected" : "Unavailable"} · {modelsStatus?.active_model || draftSettings.model || "No active model"}
                </div>

                <div className="settings-heading">Features</div>
                {["web_search_enabled", "memory_enabled", "history_enabled", "rag_enabled", "voice_enabled"].map((key) => (
                  <label className="toggle-row" key={key}>
                    <span>{key.replaceAll("_", " ")}</span>
                    <input type="checkbox" checked={Boolean(draftSettings[key])} onChange={(e) => updateDraft(key, e.target.checked)} />
                  </label>
                ))}
                <div className="settings-actions">
                  <button className="secondary-button" type="button" onClick={handleCancel} disabled={saving}>Cancel</button>
                  <button className="primary-button" type="submit" disabled={saving}>{saving ? "Saving..." : "Save settings"}</button>
                </div>
              </form>
            </div>
          )
        )}

        {activeTab === "memory" && (
          <div>
            <form className="control-form inline-form" onSubmit={saveMemory}>
              <input placeholder="Memory key" value={memoryKey} onChange={(e) => setMemoryKey(e.target.value)} required />
              <input placeholder="Memory value" value={memoryValue} onChange={(e) => setMemoryValue(e.target.value)} required />
              <button className="primary-button" type="submit">Add</button>
            </form>
            <button className="danger-button" type="button" onClick={clearAllMemories} disabled={!memories.length}>Clear all memories</button>
            <div className="control-list">
              {memories.map((memory) => (
                <div className="control-list-row" key={memory.memory_key}>
                  <div><strong>{memory.memory_key}</strong><span>{memory.memory_value}</span></div>
                  <div className="row-actions">
                    <button type="button" onClick={() => updateMemory(memory)}>Edit</button>
                    <button type="button" onClick={() => deleteMemory(memory.memory_key)}>Delete</button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {activeTab === "rag" && (
          <div>
            {ragStatus && (
              <div className="rag-status">
                Embeddings: {ragStatus.embedding_model_available ? "ready" : "unavailable"} · Schema: {ragStatus.schema_ready ? "ready" : "fallback"}
              </div>
            )}
            <label className="upload-box">
              <input type="file" accept=".txt,.md,.csv,.json,.pdf" onChange={uploadDocument} />
              Upload TXT, MD, CSV, JSON or PDF
            </label>
            {uploadProgress > 0 && <progress value={uploadProgress} max="100" />}
            <div className="control-list">
              {documents.map((document) => (
                <div className="control-list-row" key={document.id}>
                  <div><strong>{document.filename}</strong><span>{document.file_type} · {document.chunk_count || 0} chunks</span></div>
                  <button type="button" onClick={() => deleteDocument(document)}>Delete</button>
                </div>
              ))}
            </div>
          </div>
        )}

        {activeTab === "actions" && (
          <div>
            {pendingAction && (
              <div className="approval-card">
                <strong>Approval required</strong>
                <p>{pendingAction.explanation}</p>
                <div className="row-actions">
                  <button type="button" className="approve-button" onClick={() => resolveAction(true)}>Approve</button>
                  <button type="button" className="reject-button" onClick={() => resolveAction(false)}>Reject</button>
                </div>
              </div>
            )}
            <div className="control-list">
              {actionLogs.map((log, index) => (
                <div className="control-list-row" key={log.id || index}>
                  <div><strong>{log.action_type}</strong><span>{log.target} · {log.status}</span></div>
                </div>
              ))}
            </div>
          </div>
        )}

        {activeTab === "privacy" && (
          <div className="settings-sections">
            <div className="settings-heading">Chat management</div>
            <button className="privacy-action" type="button" onClick={exportConversations}>Export conversations</button>
            <label className="privacy-action file-import-action">
              Import conversations
              <input type="file" accept=".json,application/json" onChange={importConversations} />
            </label>
            <button className="privacy-action danger" type="button" onClick={clearAllChats}>Clear all chats</button>
            <div className="settings-heading">Data controls</div>
            <label className="toggle-row standalone">
              <span>Save chat history</span>
              <input
                type="checkbox"
                checked={Boolean(savedSettings.history_enabled)}
                disabled={saving || settingsLoading}
                onChange={(event) => updatePrivacyToggle("history_enabled", event.target.checked)}
              />
            </label>
            <label className="toggle-row standalone">
              <span>Use saved memory</span>
              <input
                type="checkbox"
                checked={Boolean(savedSettings.memory_enabled)}
                disabled={saving || settingsLoading}
                onChange={(event) => updatePrivacyToggle("memory_enabled", event.target.checked)}
              />
            </label>
            <label className="toggle-row standalone">
              <span>Notifications</span>
              <input
                type="checkbox"
                checked={Boolean(savedSettings.notifications)}
                disabled={saving || settingsLoading}
                onChange={(event) => updatePrivacyToggle("notifications", event.target.checked)}
              />
            </label>
          </div>
        )}

        {activeTab === "profile" && (
          <div className="about-card">
            <span className="brand-mark">{(user?.name || "K").slice(0, 1).toUpperCase()}</span>
            <h3>{user?.name || "KAIZEN AI"}</h3>
            <p>{user?.email || "Personal AI assistant"}</p>
            <dl>
              <div><dt>Version</dt><dd>1.0.0</dd></div>
              <div><dt>Frontend</dt><dd>React + Vite</dd></div>
              <div><dt>Backend</dt><dd>FastAPI</dd></div>
              <div><dt>Developer</dt><dd>KAIZEN AI</dd></div>
            </dl>
            <div className="profile-account-actions">
              <button type="button" onClick={() => setActiveTab("settings")}>Account settings</button>
              <button type="button" onClick={() => { onClose(); onLogout?.(); }}>Logout</button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default ControlPanel;
