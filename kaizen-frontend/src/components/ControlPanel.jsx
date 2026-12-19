import { useCallback, useEffect, useState } from "react";
import { X } from "lucide-react";

function ControlPanel({ apiBase, open, tab, onClose, pendingAction, onActionResult, sessionToken, userId }) {
  const authHeaders = useCallback((headers = {}) => ({ ...headers, Authorization: `Bearer ${sessionToken}` }), [sessionToken]);
  const [activeTab, setActiveTab] = useState(tab || "settings");
  const [settings, setSettings] = useState(null);
  const [memories, setMemories] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [actionLogs, setActionLogs] = useState([]);
  const [status, setStatus] = useState("");
  const [ragStatus, setRagStatus] = useState(null);
  const [memoryKey, setMemoryKey] = useState("");
  const [memoryValue, setMemoryValue] = useState("");
  const [uploadProgress, setUploadProgress] = useState(0);
  const [models, setModels] = useState([]);
  const [modelsStatus, setModelsStatus] = useState(null);
  const [localPreferences, setLocalPreferences] = useState(() => {
    const stored = window.localStorage.getItem("kaizen-ui-preferences");
    return stored ? JSON.parse(stored) : {
      theme: "dark",
      fontSize: "medium",
      language: "English",
      assistantName: "KAIZEN",
      responseLength: "Balanced",
      notifications: true,
      voiceInput: false,
      voiceOutput: false,
      sidebarPreference: "expanded",
    };
  });

  useEffect(() => {
    if (!open) return;
    const load = async () => {
      try {
        if (activeTab === "settings") {
          const res = await fetch(`${apiBase}/settings`, { headers: authHeaders() });
          const data = await res.json();
          setSettings(data.settings || {});
          const [modelsRes, healthRes] = await Promise.all([
            fetch(`${apiBase}/models`, { headers: authHeaders() }),
            fetch(`${apiBase}/health`),
          ]);
          if (modelsRes.ok) {
            const modelData = await modelsRes.json();
            setModels(modelData.installed_models || []);
            setModelsStatus(modelData);
          }
          if (healthRes.ok) {
            const healthData = await healthRes.json();
            setModelsStatus((current) => ({ ...current, ...healthData.ollama }));
          }
        } else if (activeTab === "memory") {
          const res = await fetch(`${apiBase}/memory`, { headers: authHeaders() });
          const data = await res.json();
          setMemories(data.memories || []);
        } else if (activeTab === "rag") {
          const [docsRes, statusRes] = await Promise.all([
            fetch(`${apiBase}/rag/documents`, { headers: authHeaders() }),
            fetch(`${apiBase}/rag/status`, { headers: authHeaders() }),
          ]);
          setDocuments((await docsRes.json()).documents || []);
          setRagStatus(await statusRes.json());
        } else if (activeTab === "actions") {
          const res = await fetch(`${apiBase}/actions/logs`, { headers: authHeaders() });
          const data = await res.json();
          setActionLogs(data.logs || []);
        }
      } catch (error) {
        setStatus(error.message);
      }
    };
    load();
  }, [apiBase, open, activeTab, authHeaders]);

  if (!open) return null;

  const saveSettings = async (event) => {
    event.preventDefault();
    setStatus("");
    const res = await fetch(`${apiBase}/settings`, {
      method: "PUT",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(settings),
    });
    const data = await res.json();
    if (!res.ok) {
      setStatus(data.detail?.[0]?.msg || data.detail || "Settings update failed.");
      return;
    }
    setSettings(data.settings);
    setStatus("Settings saved.");
  };

  const saveMemory = async (event) => {
    event.preventDefault();
    setStatus("");
    const res = await fetch(`${apiBase}/memory`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ memory_key: memoryKey, memory_value: memoryValue, category: "general", importance: 3 }),
    });
    const data = await res.json();
    if (!res.ok) {
      setStatus(data.detail || data.message || "Memory could not be saved.");
      return;
    }
    setMemoryKey("");
    setMemoryValue("");
    setStatus("Memory saved.");
    const refresh = await fetch(`${apiBase}/memory`, { headers: authHeaders() });
    setMemories((await refresh.json()).memories || []);
  };

  const updateMemory = async (memory) => {
    const value = window.prompt("Edit memory value", memory.memory_value);
    if (value === null) return;
    const res = await fetch(`${apiBase}/memory/${encodeURIComponent(memory.memory_key)}`, {
      method: "PUT",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ memory_value: value, category: memory.category || "general" }),
    });
    if (!res.ok) {
      setStatus("Memory update failed.");
      return;
    }
    setMemories((items) => items.map((item) => item.memory_key === memory.memory_key ? { ...item, memory_value: value } : item));
  };

  const deleteMemory = async (memoryKeyToDelete) => {
    if (!window.confirm("Delete this saved memory?")) return;
    const res = await fetch(`${apiBase}/memory/${encodeURIComponent(memoryKeyToDelete)}`, { method: "DELETE", headers: authHeaders() });
    if (!res.ok) {
      setStatus("Memory deletion failed.");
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
    const res = await fetch(`${apiBase}/rag/upload`, { method: "POST", headers: authHeaders(), body: form });
    setUploadProgress(80);
    const data = await res.json();
    if (!res.ok) {
      setStatus(data.detail || "Document upload failed.");
      setUploadProgress(0);
      return;
    }
    setUploadProgress(100);
    setStatus(`Uploaded ${data.document.filename}.`);
    const refresh = await fetch(`${apiBase}/rag/documents`, { headers: authHeaders() });
    setDocuments((await refresh.json()).documents || []);
  };

  const deleteDocument = async (document) => {
    if (!window.confirm(`Delete ${document.filename}?`)) return;
    const res = await fetch(`${apiBase}/rag/documents/${encodeURIComponent(document.id)}`, { method: "DELETE", headers: authHeaders() });
    if (!res.ok) {
      setStatus("Document deletion failed.");
      return;
    }
    setDocuments((items) => items.filter((item) => item.id !== document.id));
  };

  const resolveAction = async (approved) => {
    if (!pendingAction) return;
    const res = await fetch(`${apiBase}/actions/confirm`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ action_id: pendingAction.action_id, approved }),
    });
    const data = await res.json();
    onActionResult(data);
    setStatus(data.message || "Action resolved.");
  };

  const updatePreference = (key, value) => {
    setLocalPreferences((current) => {
      const next = { ...current, [key]: value };
      window.localStorage.setItem("kaizen-ui-preferences", JSON.stringify(next));
      document.documentElement.dataset.theme = next.theme;
      window.dispatchEvent(new CustomEvent("kaizen-preferences-change", { detail: next }));
      return next;
    });
  };

  const clearAllMemories = async () => {
    if (!window.confirm("Clear all saved memories? This cannot be undone.")) return;
    await Promise.all(memories.map((memory) =>
      fetch(`${apiBase}/memory/${encodeURIComponent(memory.memory_key)}`, { method: "DELETE", headers: authHeaders() })
    ));
    setMemories([]);
    setStatus("All memories cleared.");
  };

  const exportConversations = async () => {
    const conversationsRes = await fetch(`${apiBase}/conversations`, { headers: authHeaders() });
    if (!conversationsRes.ok) {
      setStatus("Could not export chat history.");
      return;
    }
    const conversationData = await conversationsRes.json();
    const conversations = [];
    for (const conversation of conversationData.conversations || []) {
      const messagesRes = await fetch(`${apiBase}/conversations/${conversation.id}/messages`, { headers: authHeaders() });
      if (messagesRes.ok) {
        const messageData = await messagesRes.json();
        conversations.push({ ...conversation, messages: messageData.messages || [] });
      }
    }
    const blob = new Blob([JSON.stringify(conversations, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "kaizen-chat-history.json";
    link.click();
    URL.revokeObjectURL(url);
    setStatus("Chat history exported.");
  };

  const clearAllChats = async () => {
    if (!window.confirm("Delete all conversations? This cannot be undone.")) return;
    const res = await fetch(`${apiBase}/conversations`, { headers: authHeaders() });
    if (!res.ok) return;
    const data = await res.json();
    await Promise.all((data.conversations || []).map((conversation) =>
      fetch(`${apiBase}/conversations/${conversation.id}`, { method: "DELETE", headers: authHeaders() })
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
    } catch {
      setStatus("Import failed: choose a valid KAIZEN JSON export.");
    }
  };

  return (
    <div className="control-backdrop" role="dialog" aria-modal="true">
      <div className="control-panel">
        <div className="control-header">
          <h2>KAIZEN Controls</h2>
          <button className="icon-button" onClick={onClose} aria-label="Close controls"><X size={20} /></button>
        </div>
        <div className="control-tabs">
          {["settings", "memory", "rag", "actions", "privacy", "profile"].map((name) => (
            <button key={name} className={activeTab === name ? "active" : ""} onClick={() => setActiveTab(name)}>
              {name === "rag" ? "Documents" : name[0].toUpperCase() + name.slice(1)}
            </button>
          ))}
        </div>

        {status && <div className="control-status">{status}</div>}

        {activeTab === "settings" && settings && (
          <div className="settings-sections">
            <form className="control-form" onSubmit={saveSettings}>
              <div className="settings-heading">General</div>
              <label>Application language
                <select value={localPreferences.language} onChange={(e) => updatePreference("language", e.target.value)}>
                  <option>English</option><option>Tamil</option><option>Hindi</option>
                </select>
              </label>
              <label>Theme
                <select value={localPreferences.theme} onChange={(e) => updatePreference("theme", e.target.value)}>
                  <option value="dark">Dark</option><option value="light">Light</option><option value="system">System</option>
                </select>
              </label>
              <label>Font size
                <select value={localPreferences.fontSize} onChange={(e) => updatePreference("fontSize", e.target.value)}>
                  <option value="small">Small</option><option value="medium">Medium</option><option value="large">Large</option>
                </select>
              </label>
              <label>Sidebar preference
                <select value={localPreferences.sidebarPreference} onChange={(e) => updatePreference("sidebarPreference", e.target.value)}>
                  <option value="expanded">Expanded</option><option value="collapsed">Collapsed</option>
                </select>
              </label>
              <label className="toggle-row">
                <span>Enter to send</span>
                <input type="checkbox" checked={localPreferences.enterToSend !== false} onChange={(event) => updatePreference("enterToSend", event.target.checked)} />
              </label>

              <div className="settings-heading">Personalization</div>
              <label>Assistant name<input value={localPreferences.assistantName} onChange={(e) => updatePreference("assistantName", e.target.value)} /></label>
              <label>Response length
                <select value={localPreferences.responseLength} onChange={(e) => updatePreference("responseLength", e.target.value)}>
                  <option>Concise</option><option>Balanced</option><option>Detailed</option>
                </select>
              </label>
              <label>Tone
                <select value={localPreferences.tone || "Balanced"} onChange={(e) => updatePreference("tone", e.target.value)}>
                  <option>Balanced</option><option>Friendly</option><option>Professional</option><option>Technical</option>
                </select>
              </label>
              <label className="full-field">Custom instructions<textarea rows={3} value={localPreferences.customInstructions || ""} onChange={(event) => updatePreference("customInstructions", event.target.value)} placeholder="Stored locally until a backend preference endpoint is available." /></label>

              <div className="settings-heading">AI models</div>
              <label>Chat model
                <select value={settings.model || ""} onChange={(e) => setSettings({ ...settings, model: e.target.value })}>
                  {models.map((model) => <option key={model.name || model} value={model.name || model}>{model.name || model}</option>)}
                  {!models.length && <option value={settings.model || ""}>{settings.model || "No Ollama models detected"}</option>}
                </select>
              </label>
              <label>Embedding model<input value={settings.embedding_model || ""} onChange={(e) => setSettings({ ...settings, embedding_model: e.target.value })} /></label>
              <label>Temperature<input type="number" min="0" max="2" step="0.05" value={settings.temperature ?? 0.25} onChange={(e) => setSettings({ ...settings, temperature: Number(e.target.value) })} /></label>
              <label>Max tokens<input type="number" min="32" max="4096" value={settings.max_tokens ?? 320} onChange={(e) => setSettings({ ...settings, max_tokens: Number(e.target.value) })} /></label>
              <label>Context size<input type="number" min="512" max="32768" value={settings.context_size ?? 1536} onChange={(e) => setSettings({ ...settings, context_size: Number(e.target.value) })} /></label>
              <div className={`model-status ${modelsStatus?.reachable ? "ready" : ""}`}>
                Ollama: {modelsStatus?.reachable ? "Connected" : "Unavailable"} · {modelsStatus?.active_model || settings.model || "No active model"}
              </div>

              <div className="settings-heading">Features</div>
              {["web_search_enabled", "memory_enabled", "history_enabled", "rag_enabled", "voice_enabled"].map((key) => (
                <label className="toggle-row" key={key}>
                  <span>{key.replaceAll("_", " ")}</span>
                  <input type="checkbox" checked={Boolean(settings[key])} onChange={(e) => setSettings({ ...settings, [key]: e.target.checked })} />
                </label>
              ))}
              <button className="primary-button" type="submit">Save settings</button>
            </form>
          </div>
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
                    <button onClick={() => updateMemory(memory)}>Edit</button>
                    <button onClick={() => deleteMemory(memory.memory_key)}>Delete</button>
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
                  <button onClick={() => deleteDocument(document)}>Delete</button>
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
                  <button className="approve-button" onClick={() => resolveAction(true)}>Approve</button>
                  <button className="reject-button" onClick={() => resolveAction(false)}>Reject</button>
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
            <label className="toggle-row standalone"><span>Save chat history</span><input type="checkbox" defaultChecked /></label>
            <label className="toggle-row standalone"><span>Use saved memory</span><input type="checkbox" defaultChecked={Boolean(settings?.memory_enabled)} /></label>
            <label className="toggle-row standalone"><span>Notifications</span><input type="checkbox" checked={localPreferences.notifications} onChange={(event) => updatePreference("notifications", event.target.checked)} /></label>
          </div>
        )}

        {activeTab === "profile" && (
          <div className="about-card">
            <span className="brand-mark">K</span>
            <h3>KAIZEN AI</h3>
            <p>Personal AI assistant</p>
            <dl>
              <div><dt>Version</dt><dd>1.0.0</dd></div>
              <div><dt>Frontend</dt><dd>React + Vite</dd></div>
              <div><dt>Backend</dt><dd>FastAPI</dd></div>
              <div><dt>Developer</dt><dd>KAIZEN AI</dd></div>
            </dl>
            <div className="profile-account-actions">
              <button type="button" onClick={() => setStatus("Account settings are managed by the connected service.")}>Account settings</button>
              <button type="button" onClick={() => setStatus("Logout requires an authentication endpoint.")}>Logout</button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default ControlPanel;
