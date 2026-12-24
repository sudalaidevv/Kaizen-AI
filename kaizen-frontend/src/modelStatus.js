export function matchesModelName(target, list) {
  if (!target || !Array.isArray(list) || !list.length) return false;
  if (list.includes(target)) return true;
  if (!target.includes(":") && list.includes(`${target}:latest`)) return true;
  return false;
}

export function getModelStatusInfo({ health, healthStatus, selectedModel, isModelLoading }) {
  const ai = health?.ai_provider || health?.ollama;
  const activeModelName = selectedModel || ai?.active_model || "Default model";
  const installedModels = Array.isArray(ai?.models) ? ai.models : [];
  const runningModels = Array.isArray(ai?.running_models) ? ai.running_models : [];
  const isReachable = Boolean(ai?.reachable);

  const isModelAvailable = isReachable && (
    installedModels.length > 0 && selectedModel
      ? matchesModelName(selectedModel, installedModels)
      : ai?.model_available !== false
  );
  const isModelLoaded = isReachable && (
    Boolean(ai?.model_loaded) || matchesModelName(activeModelName, runningModels)
  );

  if (healthStatus === "checking") {
    return {
      state: "checking",
      tooltip: "Checking AI connection and model availability...",
    };
  }
  if (healthStatus === "unknown" && !health) {
    return {
      state: "unknown",
      tooltip: "Model status unknown (not yet checked). Click to check.",
    };
  }
  if (healthStatus === "error" || !health || !isReachable) {
    if (ai?.local_only_unreachable) {
      return {
        state: "offline",
        tooltip: "Local Ollama is unreachable from the cloud backend. Start local Ollama or configure a secure remote endpoint / Gemini fallback. Click to retry.",
      };
    }
    if (healthStatus === "error" || !health) {
      return {
        state: "offline",
        tooltip: "Backend health check failed. Click to retry connection.",
      };
    }
    if (ai?.error_code === "auth_failed") {
      return {
        state: "offline",
        tooltip: "Remote Ollama tunnel authentication failed. Check OLLAMA_API_KEY on Render. Click to retry.",
      };
    }
    if (ai?.error_code === "tunnel_offline" || (ai?.environment === "cloud" && ai?.is_local_url === false)) {
      return {
        state: "offline",
        tooltip: "Laptop AI server / tunnel is offline. Turn on your laptop, Ollama, and Cloudflare Tunnel, then click to retry.",
      };
    }
    return {
      state: "offline",
      tooltip: "Ollama is unreachable. Ensure Ollama is running, then click to retry.",
    };
  }
  if (!isModelAvailable) {
    return {
      state: "offline",
      tooltip: `Selected model '${activeModelName}' is not available on ${ai?.provider === "gemini" ? "Gemini" : "Ollama"}. Click to retry.`,
    };
  }
  if (isModelLoading) {
    return {
      state: "checking",
      tooltip: `${activeModelName} is loading or generating a response...`,
    };
  }
  if (ai?.provider === "gemini") {
    return {
      state: "online",
      tooltip: `Connected · Gemini cloud AI ready (${ai.active_model || activeModelName})`,
    };
  }
  if (isModelLoaded) {
    return {
      state: "online",
      tooltip: `Connected · ${activeModelName} ready (loaded in memory)`,
    };
  }
  return {
    state: "online",
    tooltip: `Connected · ${activeModelName} available (idle, loads on demand)`,
  };
}
