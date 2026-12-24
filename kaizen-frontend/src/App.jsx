import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDown } from "lucide-react";

import Sidebar from "./components/Sidebar";
import Header from "./components/Header";
import Orb from "./components/Orb";
import ChatInput from "./components/ChatInput";
import ChatMessage from "./components/ChatMessage";
import ControlPanel from "./components/ControlPanel";
import VoiceControls from "./voice/VoiceControls";
import AuthScreen from "./components/AuthScreen";
import { firebaseAuth, firebaseEnabled, firebaseLogout, observeFirebaseUser } from "./firebase";
import { useVoiceController } from "./voice/useVoiceController";

import "./App.css";

const DEFAULT_PROD_API_URL = "https://kaizen-ai-mj8m.onrender.com";
const isLocalHost =
  typeof window !== "undefined" &&
  (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1");

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ||
  (isLocalHost ? "http://127.0.0.1:8001" : DEFAULT_PROD_API_URL)
).replace(/\/+$/, "");

function resolveEffectiveTheme(themeSetting) {
  if (themeSetting === "system" && typeof window !== "undefined" && window.matchMedia) {
    return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  return themeSetting === "light" ? "light" : "dark";
}

function App() {
  const [sessionToken, setSessionToken] = useState(() => localStorage.getItem("kaizen_session_token") || "");
  const [authUser, setAuthUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [conversations, setConversations] = useState([]);
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [health, setHealth] = useState(null);
  const [healthStatus, setHealthStatus] = useState("unknown");
  const [panelOpen, setPanelOpen] = useState(false);
  const [panelTab, setPanelTab] = useState("settings");
  const [pendingAction, setPendingAction] = useState(null);
  const [processingPhase, setProcessingPhase] = useState("");
  const [isResearching, setIsResearching] = useState(false);
  const [deepResearch, setDeepResearch] = useState(false);
  const [responseStyle, setResponseStyle] = useState(() => {
    try {
      const preferences = JSON.parse(localStorage.getItem("kaizen-ui-preferences") || "{}");
      return preferences.responseLength?.toLowerCase() || preferences.response_length?.toLowerCase() || "concise";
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
  const [appSettings, setAppSettings] = useState(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try {
      const preferences = JSON.parse(localStorage.getItem("kaizen-ui-preferences") || "{}");
      return (preferences.sidebarPreference || preferences.sidebar_preference) === "collapsed";
    } catch { return false; }
  });
  const [selectedModel, setSelectedModel] = useState(() => localStorage.getItem("kaizen-selected-model") || "");
  const selectedModelRef = useRef(selectedModel);
  const [attachments, setAttachments] = useState([]);
  const [localConversations, setLocalConversations] = useState([]);
  const messagesEndRef = useRef(null);
  const messagesContainerRef = useRef(null);
  const isUserNearBottomRef = useRef(true);
  const abortControllerRef = useRef(null);
  const authUserRef = useRef(null);
  const toastTimerRef = useRef(null);
  const voice = useVoiceController({
    loading,
    onFinalTranscript: (text) => sendMessage(text),
  });

  useEffect(() => {
    authUserRef.current = authUser;
  }, [authUser]);

  const showToast = useCallback((message, duration = 2000, force = false) => {
    if (!force && appSettings?.notifications === false) return;
    setToast(message);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), duration);
  }, [appSettings?.notifications]);

  const authHeaders = useCallback((headers = {}) => {
    const next = { ...headers };
    if (sessionToken) next.Authorization = `Bearer ${sessionToken}`;
    return next;
  }, [sessionToken]);

  const applySettings = useCallback((nextSettings) => {
    if (!nextSettings) return;
    setAppSettings(nextSettings);
    const nextTheme = nextSettings.theme || "dark";
    setTheme(nextTheme);
    if (nextSettings.model) setSelectedModel(nextSettings.model);
    if (nextSettings.response_length) {
      setResponseStyle(nextSettings.response_length.toLowerCase());
    }
    if (nextSettings.sidebar_preference) {
      setSidebarCollapsed(nextSettings.sidebar_preference === "collapsed");
    }
    const fontSize = nextSettings.font_size || "medium";
    document.documentElement.dataset.fontSize = fontSize;
    const prefs = {
      theme: nextTheme,
      fontSize,
      font_size: fontSize,
      language: nextSettings.language || "English",
      assistantName: nextSettings.assistant_name || "KAIZEN",
      assistant_name: nextSettings.assistant_name || "KAIZEN",
      responseLength: nextSettings.response_length || "Concise",
      response_length: nextSettings.response_length || "Concise",
      responseAnimationSpeed: nextSettings.response_animation_speed || "fast",
      response_animation_speed: nextSettings.response_animation_speed || "fast",
      tone: nextSettings.tone || "Balanced",
      customInstructions: nextSettings.custom_instructions || "",
      sidebarPreference: nextSettings.sidebar_preference || "expanded",
      sidebar_preference: nextSettings.sidebar_preference || "expanded",
      enterToSend: nextSettings.enter_to_send !== false,
      enter_to_send: nextSettings.enter_to_send !== false,
      notifications: nextSettings.notifications !== false,
    };
    setLocalPreferences(prefs);
    localStorage.setItem("kaizen-ui-preferences", JSON.stringify(prefs));
  }, []);

  useEffect(() => {
    let active = true;

    const verifyExistingToken = async (token) => {
      const headers = token ? { Authorization: `Bearer ${token}` } : {};
      const res = await fetch(`${API_BASE_URL}/auth/me`, {
        headers,
        credentials: "include",
      });
      if (!res.ok) {
        const err = new Error("Session invalid");
        err.status = res.status;
        throw err;
      }
      return res.json();
    };

    if (firebaseEnabled && firebaseAuth) {
      const unsubscribe = observeFirebaseUser(async (firebaseUser) => {
        if (!active) return;
        if (!firebaseUser) {
          localStorage.removeItem("kaizen_session_token");
          setSessionToken("");
          setAuthUser(null);
          setAuthChecking(false);
          return;
        }

        const storedToken = localStorage.getItem("kaizen_session_token") || "";
        if (storedToken) {
          try {
            const meData = await verifyExistingToken(storedToken);
            if (!active) return;
            setSessionToken(storedToken);
            setAuthUser(meData.user);
            setAuthChecking(false);
            return;
          } catch (error) {
            if (error.status !== 401 && authUserRef.current) {
              if (active) setAuthChecking(false);
              return;
            }
          }
        }

        try {
          let idToken = await firebaseUser.getIdToken(false);
          let response = await fetch(`${API_BASE_URL}/auth/firebase/session`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "include",
            body: JSON.stringify({ id_token: idToken }),
          });
          if (response.status === 401) {
            idToken = await firebaseUser.getIdToken(true);
            response = await fetch(`${API_BASE_URL}/auth/firebase/session`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              credentials: "include",
              body: JSON.stringify({ id_token: idToken }),
            });
          }
          const data = await response.json().catch(() => ({}));
          if (!response.ok) {
            const err = new Error(data.detail || "Could not restore Firebase session");
            err.status = response.status;
            throw err;
          }
          if (!active) return;
          localStorage.setItem("kaizen_session_token", data.session_token);
          setSessionToken(data.session_token);
          setAuthUser(data.user);
        } catch (error) {
          if (!active) return;
          if (error.status === 401 || error.status === 403 || !storedToken) {
            localStorage.removeItem("kaizen_session_token");
            setSessionToken("");
            setAuthUser(null);
          }
        } finally {
          if (active) setAuthChecking(false);
        }
      });

      return () => {
        active = false;
        unsubscribe();
      };
    }

    const storedToken = localStorage.getItem("kaizen_session_token") || "";
    verifyExistingToken(storedToken)
      .then((data) => {
        if (!active) return;
        setAuthUser(data.user);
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
  }, []);

  useEffect(() => {
    selectedModelRef.current = selectedModel;
  }, [selectedModel]);

  const refreshHealth = useCallback(async ({ refresh = false, modelOverride = null, showChecking = false } = {}) => {
    if (showChecking) setHealthStatus("checking");
    const params = new URLSearchParams();
    const targetModel = modelOverride ?? selectedModelRef.current;
    if (targetModel) params.set("model", targetModel);
    if (refresh) params.set("refresh", "true");
    const query = params.toString();
    try {
      const res = await fetch(`${API_BASE_URL}/health${query ? `?${query}` : ""}`);
      if (!res.ok) throw new Error("Health check failed");
      const data = await res.json();
      setHealth(data);
      setHealthStatus("checked");
      return data;
    } catch {
      setHealth(null);
      setHealthStatus("error");
      return null;
    }
  }, []);

  useEffect(() => {
    if (!authUser) return;
    let active = true;
    queueMicrotask(() => {
      if (active) setHealthStatus("checking");
    });
    const loadConversationsAndSettings = async () => {
      try {
        const params = new URLSearchParams();
        if (selectedModelRef.current) params.set("model", selectedModelRef.current);
        const healthUrl = `${API_BASE_URL}/health${params.toString() ? `?${params.toString()}` : ""}`;
        const [conversationRes, healthRes, settingsRes] = await Promise.all([
          fetch(`${API_BASE_URL}/conversations`, { headers: authHeaders(), credentials: "include" }),
          fetch(healthUrl),
          fetch(`${API_BASE_URL}/settings`, { headers: authHeaders(), credentials: "include" }),
        ]);
        if (!active) return;
        if (conversationRes.status === 401) {
          localStorage.removeItem("kaizen_session_token");
          setSessionToken("");
          setAuthUser(null);
          return;
        }
        if (conversationRes.ok) {
          const data = await conversationRes.json();
          setConversations(data.conversations || []);
        }
        if (healthRes.ok) {
          setHealth(await healthRes.json());
          setHealthStatus("checked");
        } else {
          setHealth(null);
          setHealthStatus("error");
        }
        if (settingsRes.ok) {
          const settingsData = await settingsRes.json();
          if (settingsData.settings) applySettings(settingsData.settings);
        }
      } catch (error) {
        console.error("KAIZEN status error:", error);
        if (active) {
          setHealth(null);
          setHealthStatus("error");
        }
      }
    };
    loadConversationsAndSettings();
    const interval = window.setInterval(() => {
      if (active) refreshHealth({ refresh: false });
    }, 30000);
    const handleOnline = () => {
      if (active) refreshHealth({ refresh: true, showChecking: true });
    };
    const handleVisibility = () => {
      if (active && document.visibilityState === "visible") {
        refreshHealth({ refresh: false });
      }
    };
    window.addEventListener("online", handleOnline);
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      active = false;
      window.clearInterval(interval);
      window.removeEventListener("online", handleOnline);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [authUser, authHeaders, applySettings, refreshHealth]);

  const scrollToBottomIfNear = useCallback(() => {
    const container = messagesContainerRef.current;
    if (!container || !isUserNearBottomRef.current) return;
    container.scrollTop = container.scrollHeight;
  }, []);

  useEffect(() => {
    if (isUserNearBottomRef.current) {
      messagesEndRef.current?.scrollIntoView({ behavior: loading ? "auto" : "smooth" });
    }
  }, [messages.length, loading]);

  useEffect(() => {
    const applyResolvedTheme = () => {
      document.documentElement.dataset.theme = resolveEffectiveTheme(theme);
    };
    applyResolvedTheme();
    localStorage.setItem("kaizen-theme", theme);
    if (theme !== "system" || !window.matchMedia) return undefined;
    const mediaQuery = window.matchMedia("(prefers-color-scheme: light)");
    mediaQuery.addEventListener("change", applyResolvedTheme);
    return () => mediaQuery.removeEventListener("change", applyResolvedTheme);
  }, [theme]);

  useEffect(() => {
    const fontSize = localPreferences?.fontSize || localPreferences?.font_size || "medium";
    document.documentElement.dataset.fontSize = fontSize;
  }, [localPreferences?.fontSize, localPreferences?.font_size]);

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
      const detail = event.detail || {};
      setLocalPreferences(detail);
      if (detail.theme) setTheme(detail.theme);
      if (detail.responseLength || detail.response_length) {
        setResponseStyle((detail.responseLength || detail.response_length).toLowerCase());
      }
      if (detail.sidebarPreference || detail.sidebar_preference) {
        setSidebarCollapsed((detail.sidebarPreference || detail.sidebar_preference) === "collapsed");
      }
    };
    window.addEventListener("kaizen-preferences-change", handleLocalPreferences);
    return () => {
      window.removeEventListener("storage", handleStorage);
      window.removeEventListener("kaizen-preferences-change", handleLocalPreferences);
    };
  }, []);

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
    const response = await fetch(`${API_BASE_URL}/conversations`, { headers: authHeaders(), credentials: "include" });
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
        credentials: "include",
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
          credentials: "include",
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

    isUserNearBottomRef.current = true;
    setShowScrollBottom(false);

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
        credentials: "include",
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
          credentials: "include",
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
        updateLastAssistant(() => ({ role: "assistant", message: data.kaizen_response, streaming: false }));
        if (appSettings?.voice_enabled !== false) voice.speakResponse(data.kaizen_response);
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
      let receivedDone = false;
      let startedTokens = false;

      const handleStreamEvent = (event) => {
        if (event.type === "research") {
          setIsResearching(true);
          setProcessingPhase("Searching and checking web sources");
          voice.setVoicePhase("Preparing response");
        } else if (event.type === "token" && event.content) {
          streamedText += event.content;
          if (!startedTokens) {
            startedTokens = true;
            setProcessingPhase("Preparing response");
            setIsResearching(false);
            voice.setVoicePhase("Preparing response");
          }
          updateLastAssistant(() => ({
            role: "assistant",
            message: streamedText,
            streaming: true,
            sources: event.sources || [],
          }));
        } else if (event.type === "done") {
          receivedDone = true;
          updateLastAssistant(() => ({
            role: "assistant",
            message: event.answer || streamedText,
            streaming: false,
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
          const finalAnswer = event.answer || streamedText;
          if (
            finalAnswer.includes("cannot connect to Ollama") ||
            finalAnswer.includes("authenticate with the remote Ollama") ||
            finalAnswer.includes("Ollama API error") ||
            finalAnswer.includes("cannot connect to the Gemini API")
          ) {
            refreshHealth({ refresh: true });
          }
          if (appSettings?.voice_enabled !== false) {
            voice.speakResponse(finalAnswer);
          }
        }
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          if (!line.trim()) continue;
          handleStreamEvent(JSON.parse(line));
        }
      }
      if (buffer.trim()) {
        handleStreamEvent(JSON.parse(buffer));
      }
      if (!receivedDone) {
        updateLastAssistant((item) => ({ ...item, streaming: false }));
        setIsResearching(false);
        setProcessingPhase("");
        voice.setVoicePhase("Completed");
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
        refreshHealth({ refresh: true });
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
      credentials: "include",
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
      fetch(`${API_BASE_URL}/conversations/${conversation.id}`, { method: "DELETE", headers: authHeaders(), credentials: "include" })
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
    setHealthStatus("checking");
    try {
      await fetch(`${API_BASE_URL}/settings`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({ model }),
      });
    } catch {
      setToast("Model saved locally; backend update failed");
      window.setTimeout(() => setToast(null), 2200);
    } finally {
      refreshHealth({ refresh: true, modelOverride: model, showChecking: true });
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
    const distanceFromBottom = element.scrollHeight - element.scrollTop - element.clientHeight;
    isUserNearBottomRef.current = distanceFromBottom < 120;
    setShowScrollBottom(distanceFromBottom > 160);
  };

  const handleThemeChange = async (nextTheme) => {
    setTheme(nextTheme);
    setAppSettings((current) => (current ? { ...current, theme: nextTheme } : current));
    setLocalPreferences((current) => {
      const next = { ...current, theme: nextTheme };
      localStorage.setItem("kaizen-ui-preferences", JSON.stringify(next));
      return next;
    });
    try {
      await fetch(`${API_BASE_URL}/settings`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({ theme: nextTheme }),
      });
    } catch {
      // Keep local theme if backend is temporarily unreachable
    }
  };

  const handleSidebarCollapsedChange = async (collapsed) => {
    setSidebarCollapsed(collapsed);
    const sidebarPreference = collapsed ? "collapsed" : "expanded";
    setAppSettings((current) => (current ? { ...current, sidebar_preference: sidebarPreference } : current));
    setLocalPreferences((current) => {
      const next = { ...current, sidebarPreference, sidebar_preference: sidebarPreference };
      localStorage.setItem("kaizen-ui-preferences", JSON.stringify(next));
      return next;
    });
    try {
      await fetch(`${API_BASE_URL}/settings`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({ sidebar_preference: sidebarPreference }),
      });
    } catch {
      // Ignore network error for sidebar toggle
    }
  };

  const handleResponseStyleChange = async (style) => {
    setResponseStyle(style);
    const formatted = style[0].toUpperCase() + style.slice(1);
    setAppSettings((current) => (current ? { ...current, response_length: formatted } : current));
    setLocalPreferences((current) => {
      const next = { ...current, responseLength: formatted, response_length: formatted };
      localStorage.setItem("kaizen-ui-preferences", JSON.stringify(next));
      return next;
    });
    try {
      await fetch(`${API_BASE_URL}/settings`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({ response_length: formatted }),
      });
    } catch {
      // Ignore network error for quick style switch
    }
  };

  const handleAuthenticated = (token, user) => {
    if (token) localStorage.setItem("kaizen_session_token", token);
    setSessionToken(token || "");
    setAuthUser(user);
    setAuthChecking(false);
  };

  const handleLogout = async () => {
    await firebaseLogout().catch(() => null);
    fetch(`${API_BASE_URL}/auth/logout`, { method: "POST", credentials: "include" }).catch(() => null);
    localStorage.removeItem("kaizen_session_token");
    setSessionToken("");
    setAuthUser(null);
    setConversations([]);
    setMessages([]);
    setActiveConversationId(null);
    setPanelOpen(false);
    setAuthChecking(false);
  };

  const handleCopyMessage = useCallback((text, index) => {
    copyResponse(text);
    setCopiedMessage(index);
    window.setTimeout(() => setCopiedMessage(null), 1400);
  }, []);

  if (authChecking) {
    return (
      <main className="auth-loading">
        <span className="auth-loading-mark"><span /></span>
        <span>Securely opening your workspace...</span>
      </main>
    );
  }

  if (!authUser) {
    return <AuthScreen apiBase={API_BASE_URL} onAuthenticated={handleAuthenticated} />;
  }

  const assistantName = localPreferences?.assistantName || localPreferences?.assistant_name || "KAIZEN";

  return (
    <div className="app-container">
      {open && <button className="mobile-sidebar-overlay" type="button" onClick={() => setOpen(false)} aria-label="Close navigation" />}

      <Sidebar
        open={open}
        setOpen={setOpen}
        collapsed={sidebarCollapsed}
        onCollapsedChange={handleSidebarCollapsedChange}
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
          healthStatus={healthStatus}
          isModelLoading={loading}
          onRetryHealth={() => refreshHealth({ refresh: true, showChecking: true })}
          chatTitle={conversations.find((item) => item.id === activeConversationId)?.title}
          selectedModel={selectedModel}
          models={health?.ollama?.models}
          onModelChange={handleModelChange}
          theme={theme}
          onThemeChange={handleThemeChange}
          onShare={shareConversation}
          onExport={() => exportConversation("md")}
        />

        <section className={`chat-area ${messages.length > 0 ? "has-messages" : ""}`}>

          <div className="welcome-section">
            <Orb />

            <div className="welcome-text">
              <h1>
                Hello! I'm <span>{assistantName === "KAIZEN" ? "KAIZEN AI" : assistantName}</span>. How can I help you today?
              </h1>

              <p>
                Your Intelligent Personal AI Assistant
              </p>
            </div>
          </div>

          <div className="messages-container" ref={messagesContainerRef} onScroll={handleMessagesScroll}>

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
              <ChatMessage
                key={index}
                msg={msg}
                index={index}
                assistantName={assistantName}
                animationSpeed={localPreferences?.responseAnimationSpeed || localPreferences?.response_animation_speed || "fast"}
                isResearching={isResearching}
                feedback={feedbackStatus[index]}
                copied={copiedMessage === index}
                onCopy={handleCopyMessage}
                onRegenerate={regenerateResponse}
                onSubmitFeedback={submitFeedback}
                onEditUserMessage={editUserMessage}
                onRenderProgress={scrollToBottomIfNear}
              />
            ))}

            <div ref={messagesEndRef} />

          </div>

          {showScrollBottom && (
            <button
              type="button"
              className="scroll-bottom-button"
              onClick={() => {
                isUserNearBottomRef.current = true;
                messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
              }}
              aria-label="Scroll to latest message"
            >
              <ArrowDown size={15} />
            </button>
          )}

          <div className="chat-input-area">
            {appSettings?.voice_enabled !== false && (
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
            )}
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
        user={authUser}
        onLogout={handleLogout}
        open={panelOpen}
        tab={panelTab}
        onClose={() => setPanelOpen(false)}
        currentSettings={appSettings}
        onSettingsSync={applySettings}
        onSettingsSaved={(saved) => {
          applySettings(saved);
          setPanelOpen(false);
          showToast("Settings saved.", 2000, true);
        }}
        pendingAction={pendingAction}
        onActionResult={(result) => {
          setPendingAction(null);
          showToast(result.message || "Action result received.", 2200, true);
        }}
      />

    </div>
  );
}

export default App;
