import { useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ArrowDown, Check, Copy, RotateCcw, ThumbsDown, ThumbsUp } from "lucide-react";

import Sidebar from "./components/Sidebar";
import Header from "./components/Header";
import Orb from "./components/Orb";
import ChatInput from "./components/ChatInput";
import ControlPanel from "./components/ControlPanel";
import VoiceControls from "./voice/VoiceControls";
import AuthScreen from "./components/AuthScreen";
import { firebaseAuth, firebaseEnabled, firebaseLogout, observeFirebaseUser } from "./firebase";
import { useVoiceController } from "./voice/useVoiceController";

import "./App.css";

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8001"
).replace(/\/+$/, "");

function CodeBlock({ inline, className, children, ...props }) {
  const [copied, setCopied] = useState(false);
  const code = String(children).replace(/\n$/, "");
  const language = className?.replace("language-", "") || "text";

  if (inline) return <code className={className} {...props}>{children}</code>;

  const copyCode = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="code-block">
      <div className="code-block-header">
        <span>{language}</span>
        <button type="button" onClick={copyCode} aria-label="Copy code">
          {copied ? <Check size={13} /> : <Copy size={13} />}
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre><code className={className} {...props}>{children}</code></pre>
    </div>
  );
}

function App() {
  const [sessionToken, setSessionToken] = useState(() => localStorage.getItem("kaizen_session_token") || "");
  const [authUser, setAuthUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(Boolean(localStorage.getItem("kaizen_session_token")));
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [conversations, setConversations] = useState([]);
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [health, setHealth] = useState(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [panelTab, setPanelTab] = useState("settings");
  const [pendingAction, setPendingAction] = useState(null);
  const [processingPhase, setProcessingPhase] = useState("");
  const [isResearching, setIsResearching] = useState(false);
  const [deepResearch, setDeepResearch] = useState(false);
  const [responseStyle, setResponseStyle] = useState(() => {
    try {
      const preferences = JSON.parse(localStorage.getItem("kaizen-ui-preferences") || "{}");
      return preferences.responseLength?.toLowerCase() || "concise";
    } catch { return "concise"; }
  });
  const [feedbackStatus, setFeedbackStatus] = useState({});
  const [copiedMessage, setCopiedMessage] = useState(null);
  const [showScrollBottom, setShowScrollBottom] = useState(false);
  const [pinnedConversationIds, setPinnedConversationIds] = useState(() => {
    try { return JSON.parse(localStorage.getItem("kaizen-pinned-chats") || "[]"); }
    catch { return []; }
  });
  const [archivedConversationIds, setArchivedConversationIds] = useState(() => {
    try { return JSON.parse(localStorage.getItem("kaizen-archived-chats") || "[]"); }
    catch { return []; }
  });
  const [toast, setToast] = useState(null);
  const [theme, setTheme] = useState(() => localStorage.getItem("kaizen-theme") || "dark");
  const [localPreferences, setLocalPreferences] = useState(() => {
    try { return JSON.parse(localStorage.getItem("kaizen-ui-preferences") || "{}"); }
    catch { return {}; }
  });
  const [selectedModel, setSelectedModel] = useState(() => localStorage.getItem("kaizen-selected-model") || "");
  const [attachments, setAttachments] = useState([]);
  const [localConversations, setLocalConversations] = useState(() => {
    return [];
  });
  const messagesEndRef = useRef(null);
  const abortControllerRef = useRef(null);
  const voice = useVoiceController({
    loading,
    onFinalTranscript: (text) => sendMessage(text),
  });

  const authHeaders = useCallback((headers = {}) => ({
    ...headers,
    Authorization: `Bearer ${sessionToken}`,
  }), [sessionToken]);

  useEffect(() => {
    if (!firebaseEnabled || !firebaseAuth) return undefined;
    let active = true;
    const unsubscribe = observeFirebaseUser(async (firebaseUser) => {
      if (!active) return;
      if (!firebaseUser) {
        localStorage.removeItem("kaizen_session_token");
        setSessionToken("");
        setAuthUser(null);
        setAuthChecking(false);
        return;
      }
      try {
        const idToken = await firebaseUser.getIdToken(true);
        const response = await fetch(`${API_BASE_URL}/auth/firebase/session`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({ id_token: idToken }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Could not restore Firebase session");
        localStorage.setItem("kaizen_session_token", data.session_token);
        setSessionToken(data.session_token);
        setAuthUser(data.user);
      } catch {
        localStorage.removeItem("kaizen_session_token");
        setSessionToken("");
        setAuthUser(null);
      } finally {
        setAuthChecking(false);
      }
    });
    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  useEffect(() => {
    if (!sessionToken) {
      return;
    }
    let active = true;
    fetch(`${API_BASE_URL}/auth/me`, { headers: authHeaders(), credentials: "include" })
      .then((response) => response.ok ? response.json() : Promise.reject())
      .then((data) => {
        if (active) setAuthUser(data.user);
      })
      .catch(() => {
        if (!active) return;
        localStorage.removeItem("kaizen_session_token");
        setSessionToken("");
        setAuthUser(null);
      })
      .finally(() => {
        if (active) setAuthChecking(false);
      });
    return () => { active = false; };
  }, [sessionToken, authHeaders]);

  useEffect(() => {
    if (!sessionToken) return;
    const loadConversations = async () => {
      try {
        const [conversationRes, healthRes] = await Promise.all([
          fetch(`${API_BASE_URL}/conversations`, { headers: { Authorization: `Bearer ${sessionToken}` } }),
          fetch(`${API_BASE_URL}/health`),
        ]);
        if (conversationRes.ok) {
          const data = await conversationRes.json();
          setConversations([...(data.conversations || []), ...localConversations]);
        }
        if (healthRes.ok) setHealth(await healthRes.json());
      } catch (error) {
        console.error("KAIZEN status error:", error);
        setHealth(null);
      }
    };
    loadConversations();
    const interval = window.setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/health`);
        if (res.ok) setHealth(await res.json());
      } catch {
        setHealth(null);
      }
    }, 30000);
    return () => {
      window.clearInterval(interval);
    };
  }, [sessionToken, localConversations, authHeaders]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("kaizen-theme", theme);
  }, [theme]);

  useEffect(() => {
    localStorage.setItem("kaizen-pinned-chats", JSON.stringify(pinnedConversationIds));
  }, [pinnedConversationIds]);

  useEffect(() => {
    localStorage.setItem("kaizen-archived-chats", JSON.stringify(archivedConversationIds));
  }, [archivedConversationIds]);

  useEffect(() => {
    localStorage.setItem("kaizen-selected-model", selectedModel);
  }, [selectedModel]);

  useEffect(() => {
    const handleStorage = (event) => {
      if (event.key === "kaizen-ui-preferences") {
        try { setLocalPreferences(JSON.parse(event.newValue || "{}")); }
        catch { setLocalPreferences({}); }
      }
    };
    window.addEventListener("storage", handleStorage);
    const handleLocalPreferences = (event) => {
      setLocalPreferences(event.detail || {});
      if (event.detail?.theme) setTheme(event.detail.theme);
    };
    window.addEventListener("kaizen-preferences-change", handleLocalPreferences);
    return () => {
      window.removeEventListener("storage", handleStorage);
      window.removeEventListener("kaizen-preferences-change", handleLocalPreferences);
    };
  }, [authHeaders]);

  useEffect(() => {
    if (!authUser?.id) return;
    const storageKey = `kaizen-local-conversations:${authUser.id}`;
    const timer = window.setTimeout(() => {
      try {
        const scoped = JSON.parse(localStorage.getItem(storageKey) || "[]");
        setLocalConversations(scoped);
      } catch {
        setLocalConversations([]);
      }
    }, 0);
    return () => window.clearTimeout(timer);
  }, [authUser?.id]);

  useEffect(() => {
    if (!authUser?.id) return;
    localStorage.setItem(`kaizen-local-conversations:${authUser.id}`, JSON.stringify(localConversations));
  }, [authUser?.id, localConversations]);

  const refreshConversations = async () => {
    const response = await fetch(`${API_BASE_URL}/conversations`, { headers: authHeaders() });
    if (response.ok) {
      const data = await response.json();
      setConversations([...(data.conversations || []), ...localConversations]);
    }
  };

  const startNewConversation = async () => {
    try {
      const response = await fetch(`${API_BASE_URL}/conversations`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ title: "New Conversation" }),
      });
      if (!response.ok) throw new Error("Could not create conversation");
      const data = await response.json();
      setActiveConversationId(data.conversation.id);
      setMessages([]);
      setFeedbackStatus({});
      await refreshConversations();
    } catch (error) {
      console.error("KAIZEN conversation error:", error);
    } finally {
      setOpen(false);
    }
  };

  useEffect(() => {
    const handleShortcut = (event) => {
      const command = event.ctrlKey || event.metaKey;
      if (command && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen(true);
        window.setTimeout(() => document.querySelector(".conversation-search input")?.focus(), 100);
      }
      if (command && event.shiftKey && event.key.toLowerCase() === "o") {
        event.preventDefault();
        fetch(`${API_BASE_URL}/conversations`, {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ title: "New Conversation" }),
        }).then((response) => response.ok ? response.json() : null).then((data) => {
          if (!data?.conversation) return;
          setActiveConversationId(data.conversation.id);
          setMessages([]);
          setFeedbackStatus({});
          setConversations((current) => [data.conversation, ...current.filter((item) => item.id !== data.conversation.id)]);
        }).catch(() => setToast("Could not create a new conversation"));
      }
      if (event.key === "Escape") {
        setOpen(false);
        setPanelOpen(false);
      }
    };
    window.addEventListener("keydown", handleShortcut);
    return () => window.removeEventListener("keydown", handleShortcut);
  }, [authHeaders]);

  const selectConversation = async (conversationId) => {
    const localConversation = localConversations.find((item) => item.id === conversationId);
    if (localConversation) {
      setActiveConversationId(conversationId);
      setMessages(localConversation.messages || []);
      setFeedbackStatus({});
      setOpen(false);
      return;
    }
    try {
      const response = await fetch(`${API_BASE_URL}/conversations/${conversationId}/messages`, { headers: authHeaders() });
      if (!response.ok) throw new Error("Could not load conversation");
      const data = await response.json();
      setActiveConversationId(conversationId);
      setMessages(data.messages || []);
      setFeedbackStatus({});
    } catch (error) {
      console.error("KAIZEN conversation error:", error);
    } finally {
      setOpen(false);
    }
  };

  const renameConversation = async (conversation) => {
    const title = window.prompt("Rename conversation", conversation.title);
    if (!title?.trim()) return;
    if (conversation.imported) {
      setLocalConversations((current) => current.map((item) => item.id === conversation.id ? { ...item, title: title.trim() } : item));
      setConversations((current) => current.map((item) => item.id === conversation.id ? { ...item, title: title.trim() } : item));
      return;
    }
    const response = await fetch(`${API_BASE_URL}/conversations/${conversation.id}`, {
      method: "PATCH",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ title: title.trim() }),
    });
    if (response.ok) await refreshConversations();
  };

  const deleteConversation = async (conversation) => {
    if (!window.confirm(`Delete "${conversation.title}"?`)) return;
    if (conversation.imported) {
      setLocalConversations((current) => current.filter((item) => item.id !== conversation.id));
      setConversations((current) => current.filter((item) => item.id !== conversation.id));
      if (activeConversationId === conversation.id) {
        setActiveConversationId(null);
        setMessages([]);
      }
      return;
    }
    const response = await fetch(`${API_BASE_URL}/conversations/${conversation.id}`, { method: "DELETE", headers: authHeaders() });
    if (!response.ok) return;
    if (activeConversationId === conversation.id) {
      setActiveConversationId(null);
      setMessages([]);
    }
    await refreshConversations();
  };

  const openPanel = (tab) => {
    setPanelTab(tab);
    setPanelOpen(true);
  };

  const sendMessage = async (message) => {
    const trimmed = message.trim();
    if (!trimmed || loading) return;
    if (attachments.length > 0) {
      await Promise.all(attachments.map(async (file) => {
        if (![".txt", ".md", ".csv", ".json", ".pdf"].some((extension) => file.name.toLowerCase().endsWith(extension))) return;
        const form = new FormData();
        form.append("file", file);
        await fetch(`${API_BASE_URL}/rag/upload`, { method: "POST", headers: authHeaders(), body: form }).catch(() => null);
      }));
      setAttachments([]);
    }
    if (abortControllerRef.current) abortControllerRef.current.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;
    voice.resetSpokenResponse();
    voice.setVoicePhase("Thinking");
    setProcessingPhase("Understanding the question");
    setIsResearching(false);

    const userMessage = {
      role: "user",
      message: trimmed,
    };

    setMessages((prev) => [
      ...prev,
      userMessage,
      { role: "assistant", message: "", streaming: true },
    ]);
    setLoading(true);

    const updateLastAssistant = (updater) => {
      setMessages((prev) => {
        const next = [...prev];
        const lastIndex = next.length - 1;
        if (lastIndex >= 0 && next[lastIndex].role === "assistant") {
          next[lastIndex] = updater(next[lastIndex]);
        }
        return next;
      });
    };

    try {
      const response = await fetch(`${API_BASE_URL}/chat/stream`, {
        method: "POST",
        headers: authHeaders({
          "Content-Type": "application/json",
        }),
        body: JSON.stringify({
          message: trimmed,
          conversation_id: activeConversationId,
          deep_research: deepResearch,
          response_style: responseStyle,
        }),
        signal: controller.signal,
      });

      if (response.status === 404) {
        // Fallback for legacy non-streaming backend instances
        const legacyRes = await fetch(`${API_BASE_URL}/chat`, {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({
            message: trimmed,
            conversation_id: activeConversationId,
            deep_research: deepResearch,
            response_style: responseStyle,
          }),
          signal: controller.signal,
        });
        if (!legacyRes.ok) throw new Error("Backend connection failed");
        const data = await legacyRes.json();
        if (data.status !== "success") throw new Error(data.message || "KAIZEN response failed");
        updateLastAssistant(() => ({ role: "assistant", message: data.kaizen_response }));
        voice.speakResponse(data.kaizen_response);
        if (data.pending_action) {
          setPendingAction(data.pending_action);
          setPanelTab("actions");
          setPanelOpen(true);
        }
        return;
      }

      if (!response.ok || !response.body) {
        throw new Error("Backend connection failed");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let streamedText = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          if (!line.trim()) continue;
          const event = JSON.parse(line);
          if (event.type === "research") {
            setIsResearching(true);
            setProcessingPhase("Searching and checking web sources");
            voice.setVoicePhase("Preparing response");
          } else if (event.type === "token" && event.content) {
            streamedText += event.content;
            setProcessingPhase("Preparing response");
            setIsResearching(false);
            voice.setVoicePhase("Preparing response");
            updateLastAssistant(() => ({
              role: "assistant",
              message: streamedText,
              streaming: true,
              sources: event.sources || [],
            }));
          } else if (event.type === "done") {
            updateLastAssistant(() => ({
              role: "assistant",
              message: event.answer || streamedText,
              sources: event.sources || [],
            }));
            setIsResearching(false);
            setProcessingPhase("");
            voice.setVoicePhase("Completed");
            setLoading(false);
            if (event.pending_action) {
              setPendingAction(event.pending_action);
              setPanelTab("actions");
              setPanelOpen(true);
            }
            voice.speakResponse(event.answer || streamedText);
          }
        }
      }
    } catch (error) {
      console.error("KAIZEN Error:", error);
      if (error.name === "AbortError") {
        updateLastAssistant((item) => ({
          ...item,
          message: `${item.message || ""}\n\nGeneration stopped.`,
          streaming: false,
        }));
      } else {
        updateLastAssistant(() => ({
          role: "assistant",
          message: "Sorry! I am unable to connect to my AI brain. Please try again.",
        }));
      }
      setProcessingPhase("");
      setIsResearching(false);
      voice.setVoicePhase(error.name === "AbortError" ? "Completed" : "Error");
    } finally {
      abortControllerRef.current = null;
      setLoading(false);
    }
  };

  const stopGeneration = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setLoading(false);
    setProcessingPhase("");
    setIsResearching(false);
    voice.setVoicePhase("Completed");
  };

  const copyResponse = async (text) => {
    const copyText = text || "";
    try {
      await navigator.clipboard.writeText(copyText);
      setToast("Copied to clipboard");
      window.setTimeout(() => setToast(null), 1800);
    } catch {
      setToast("Could not copy the response");
      window.setTimeout(() => setToast(null), 2200);
    }
  };

  const editUserMessage = (index) => {
    const current = messages[index]?.message;
    if (!current) return;
    const edited = window.prompt("Edit your message", current);
    if (!edited?.trim()) return;
    setMessages((prev) => prev.slice(0, index));
    sendMessage(edited.trim());
  };

  const regenerateResponse = (index) => {
    const question = messages[index - 1]?.message;
    if (!question) return;
    setMessages((prev) => prev.slice(0, index));
    sendMessage(question);
  };

  const submitFeedback = async (index, rating) => {
    const question = messages[index - 1]?.message;
    const answer = messages[index]?.message;
    if (!question || !answer) return;
    let correction = null;
    if (rating === "incorrect") {
      correction = window.prompt("What should KAIZEN have answered?", "");
      if (correction === null) return;
    }
    const response = await fetch(`${API_BASE_URL}/feedback`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        question,
        answer,
        rating,
        correction: correction || null,
        failure_category: rating === "incorrect" ? "incorrect" : null,
        conversation_id: activeConversationId,
      }),
    });
    if (response.ok) {
      setFeedbackStatus((current) => ({ ...current, [index]: rating }));
      setToast("Feedback saved");
      window.setTimeout(() => setToast(null), 1600);
    } else {
      setToast("Could not submit feedback");
      window.setTimeout(() => setToast(null), 2200);
    }
  };

  const togglePinned = (conversationId) => {
    setPinnedConversationIds((current) => current.includes(conversationId)
      ? current.filter((id) => id !== conversationId)
      : [...current, conversationId]);
  };

  const toggleArchived = (conversationId) => {
    setArchivedConversationIds((current) => current.includes(conversationId)
      ? current.filter((id) => id !== conversationId)
      : [...current, conversationId]);
  };

  const clearAllConversations = async () => {
    if (!window.confirm("Delete all conversations? This cannot be undone.")) return;
    await Promise.all(conversations.map((conversation) =>
      fetch(`${API_BASE_URL}/conversations/${conversation.id}`, { method: "DELETE", headers: authHeaders() })
    ));
    setConversations([]);
    setLocalConversations([]);
    setActiveConversationId(null);
    setMessages([]);
    setToast("All conversations cleared");
    window.setTimeout(() => setToast(null), 1800);
  };

  const handleModelChange = async (model) => {
    setSelectedModel(model);
    try {
      await fetch(`${API_BASE_URL}/settings`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ model }),
      });
    } catch {
      setToast("Model saved locally; backend update failed");
      window.setTimeout(() => setToast(null), 2200);
    }
  };

  const exportConversation = (format = "md") => {
    if (!messages.length) {
      setToast("There is no conversation to export");
      window.setTimeout(() => setToast(null), 1800);
      return;
    }
    const title = activeConversationId
      ? conversations.find((item) => item.id === activeConversationId)?.title || "Kaizen Conversation"
      : "Kaizen Conversation";
    let content;
    let mime;
    let extension;
    if (format === "json") {
      content = JSON.stringify({ title, messages }, null, 2);
      mime = "application/json";
      extension = "json";
    } else if (format === "txt") {
      content = messages.map((item) => `${item.role === "user" ? "You" : "KAIZEN"}:\n${item.message}`).join("\n\n");
      mime = "text/plain";
      extension = "txt";
    } else {
      content = `# ${title}\n\n${messages.map((item) => `## ${item.role === "user" ? "You" : "KAIZEN"}\n\n${item.message}`).join("\n\n")}`;
      mime = "text/markdown";
      extension = "md";
    }
    const url = URL.createObjectURL(new Blob([content], { type: `${mime};charset=utf-8` }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${title.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "").toLowerCase() || "kaizen-chat"}.${extension}`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const shareConversation = async () => {
    const title = activeConversationId
      ? conversations.find((item) => item.id === activeConversationId)?.title || "KAIZEN conversation"
      : "KAIZEN conversation";
    try {
      await navigator.clipboard.writeText(`${title}\n${window.location.href}`);
      setToast("Conversation link copied");
    } catch {
      setToast("Could not copy the conversation link");
    }
    window.setTimeout(() => setToast(null), 1800);
  };

  const handleMessagesScroll = (event) => {
    const element = event.currentTarget;
    setShowScrollBottom(element.scrollHeight - element.scrollTop - element.clientHeight > 160);
  };

  const handleResponseStyleChange = (style) => {
    setResponseStyle(style);
    setLocalPreferences((current) => {
      const next = { ...current, responseLength: style[0].toUpperCase() + style.slice(1) };
      localStorage.setItem("kaizen-ui-preferences", JSON.stringify(next));
      return next;
    });
  };

  const handleAuthenticated = (token, user) => {
    localStorage.setItem("kaizen_session_token", token);
    setSessionToken(token);
    setAuthUser(user);
  };

  const handleLogout = () => {
    firebaseLogout().catch(() => null);
    fetch(`${API_BASE_URL}/auth/logout`, { method: "POST", credentials: "include" }).catch(() => null);
    localStorage.removeItem("kaizen_session_token");
    setSessionToken("");
    setAuthUser(null);
    setMessages([]);
    setActiveConversationId(null);
  };

  if (authChecking) {
    return (
      <main className="auth-loading">
        <span className="auth-loading-mark"><span /></span>
        <span>Securely opening your workspace...</span>
      </main>
    );
  }

  if (!sessionToken || !authUser) {
    return <AuthScreen apiBase={API_BASE_URL} onAuthenticated={handleAuthenticated} />;
  }

  return (
    <div className="app-container">
      {open && <button className="mobile-sidebar-overlay" type="button" onClick={() => setOpen(false)} aria-label="Close navigation" />}

      <Sidebar
        open={open}
        setOpen={setOpen}
        onNewChat={startNewConversation}
        conversations={conversations}
        activeConversationId={activeConversationId}
        onSelectConversation={selectConversation}
        onRenameConversation={renameConversation}
        onDeleteConversation={deleteConversation}
        onOpenPanel={openPanel}
        pinnedIds={pinnedConversationIds}
        archivedIds={archivedConversationIds}
        onTogglePin={togglePinned}
        onToggleArchive={toggleArchived}
        onClearAll={clearAllConversations}
        onLogout={handleLogout}
        user={authUser}
      />

      <main className="main-content">

        <Header
          setOpen={setOpen}
          health={health}
          chatTitle={conversations.find((item) => item.id === activeConversationId)?.title}
          selectedModel={selectedModel}
          models={health?.ollama?.models}
          onModelChange={handleModelChange}
          theme={theme}
          onThemeChange={setTheme}
          onShare={shareConversation}
          onExport={() => exportConversation("md")}
        />

        <section className={`chat-area ${messages.length > 0 ? "has-messages" : ""}`}>

          <div className="welcome-section">
            <Orb />

            <div className="welcome-text">
              <h1>
                Hello! I'm <span>KAIZEN AI</span>. How can I help you today?
              </h1>

              <p>
                Your Intelligent Personal AI Assistant
              </p>
            </div>
          </div>

          <div className="messages-container" onScroll={handleMessagesScroll}>

            {messages.length === 0 && (
              <div className="prompt-grid" aria-label="Example prompts">
                {[
                  ["Explain something to me", "Explain quantum computing in simple terms"],
                  ["Write code", "Create a Python REST API example"],
                  ["Create an image", "Describe an image idea for KAIZEN to generate"],
                  ["Analyse a document", "Upload a document and summarize its key points"],
                  ["Help me with my studies", "Create a study plan for JavaScript fundamentals"],
                  ["Search the web", "Search online for the latest FastAPI news"],
                ].map(([title, prompt]) => (
                  <button
                    type="button"
                    className="prompt-card"
                    key={title}
                    onClick={() => sendMessage(prompt)}
                  >
                    {title}
                  </button>
                ))}
              </div>
            )}

            {messages.map((msg, index) => (
              <div
                key={index}
                className={`message ${msg.role === "user" ? "user-message" : "kaizen-message"}`}
              >
                <div className="message-content">
                  <strong>
                    {msg.role === "user" ? "You" : "KAIZEN"}
                  </strong>

                  {msg.message ? (
                    <div className="message-text">
                      {msg.role === "assistant" ? (
                        <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ code: CodeBlock }}>{msg.message}</ReactMarkdown>
                      ) : (
                        <span className="plain-message">{msg.message}</span>
                      )}
                    </div>
                  ) : (
                    msg.streaming ? <span className="thinking-dots" aria-label={isResearching ? "Searching the web" : "Preparing response"}><i /><i /><i /></span> : ""
                  )}
                  {msg.role === "assistant" && msg.sources?.length > 0 && (
                    <div className="message-sources">
                      <strong>Sources</strong>
                      {msg.sources.map((source, sourceIndex) => (
                        source.type === "web" && source.detail ? (
                          <a
                            key={`${source.detail}-${sourceIndex}`}
                            href={source.detail}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            {source.label}
                          </a>
                        ) : (
                          <span key={`${source.label}-${sourceIndex}`}>{source.label}</span>
                        )
                      ))}
                    </div>
                  )}
                  {msg.role === "assistant" && msg.message && !msg.streaming && (
                    <div className="feedback-actions">
                      <button
                        onClick={() => {
                          copyResponse(msg.message);
                          setCopiedMessage(index);
                          window.setTimeout(() => setCopiedMessage(null), 1400);
                        }}
                        aria-label="Copy response"
                      >
                        {copiedMessage === index ? <Check size={13} /> : <Copy size={13} />}
                        {copiedMessage === index ? "Copied" : "Copy"}
                      </button>
                      <button onClick={() => regenerateResponse(index)} aria-label="Regenerate response"><RotateCcw size={13} />Regenerate</button>
                      <button
                        className={feedbackStatus[index] === "correct" ? "selected" : ""}
                        onClick={() => submitFeedback(index, "correct")}
                        aria-label="Mark response as helpful"
                      ><ThumbsUp size={13} />Helpful</button>
                      <button
                        className={feedbackStatus[index] === "incorrect" ? "selected" : ""}
                        onClick={() => submitFeedback(index, "incorrect")}
                        aria-label="Mark response as incorrect"
                      ><ThumbsDown size={13} />Incorrect</button>
                      {feedbackStatus[index] && <span>Feedback saved</span>}
                    </div>
                  )}
                  {msg.role === "user" && (
                    <div className="feedback-actions">
                      <button onClick={() => editUserMessage(index)} aria-label="Edit and resend message">Edit</button>
                    </div>
                  )}
                </div>
              </div>
            ))}

            <div ref={messagesEndRef} />

          </div>

          {showScrollBottom && (
            <button
              type="button"
              className="scroll-bottom-button"
              onClick={() => messagesEndRef.current?.scrollIntoView({ behavior: "smooth" })}
              aria-label="Scroll to latest message"
            >
              <ArrowDown size={15} />
            </button>
          )}

          <div className="chat-input-area">
            <VoiceControls
              micEnabled={voice.micEnabled}
              kaizenVoiceEnabled={voice.voiceEnabled}
              listening={voice.listening}
              speaking={voice.speaking}
              continuous={voice.continuousConversation}
              micError={voice.micError}
              voicePhase={voice.voicePhase}
              processingPhase={processingPhase}
              isResearching={isResearching}
              onMicToggle={voice.toggleMic}
              onKaizenVoiceToggle={voice.toggleKaizenVoice}
              onContinuousToggle={voice.toggleContinuousConversation}
              onPushToTalkStart={() => voice.startListening(true)}
              onPushToTalkStop={() => voice.stopListening(false)}
              onStopSpeaking={voice.stopSpeaking}
              onEmergencyStop={() => {
                voice.emergencyStop();
                if (abortControllerRef.current) {
                  abortControllerRef.current.abort();
                  abortControllerRef.current = null;
                }
                setLoading(false);
                setProcessingPhase("");
                setIsResearching(false);
              }}
            />
            <ChatInput
              onSend={sendMessage}
              onAttachment={() => openPanel("rag")}
              onVoiceInput={voice.toggleMic}
              disabled={loading}
              loading={loading}
              isResearching={isResearching}
              processingPhase={processingPhase}
              deepResearch={deepResearch}
              onDeepResearchChange={setDeepResearch}
              responseStyle={responseStyle}
              onResponseStyleChange={handleResponseStyleChange}
              voiceTranscript={voice.voiceTranscript}
              onVoiceTranscriptConsumed={() => {
                voice.setVoiceTranscript("");
              }}
              onStopGeneration={stopGeneration}
              attachments={attachments}
              onAttachmentsChange={setAttachments}
              enterToSend={localPreferences?.enterToSend !== false}
            />
          </div>

        </section>

      </main>

      {toast && <div className="toast" role="status" aria-live="polite">{toast}</div>}

      <ControlPanel
        key={panelTab}
        apiBase={API_BASE_URL}
        sessionToken={sessionToken}
        userId={authUser?.id}
        open={panelOpen}
        tab={panelTab}
        onClose={() => setPanelOpen(false)}
        pendingAction={pendingAction}
        onActionResult={(result) => {
          setPendingAction(null);
          setToast(result.message || "Action result received.");
          window.setTimeout(() => setToast(null), 2200);
        }}
      />

    </div>
  );
}

export default App;
