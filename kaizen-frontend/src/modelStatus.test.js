import assert from "node:assert/strict";
import test from "node:test";
import { getModelStatusInfo } from "./modelStatus.js";

test("1. Ollama running and qwen3.5:4b installed and loaded -> online (green)", () => {
  const info = getModelStatusInfo({
    healthStatus: "checked",
    selectedModel: "qwen3.5:4b",
    isModelLoading: false,
    health: {
      ollama: {
        provider: "ollama",
        reachable: true,
        models: ["qwen3.5:4b", "nomic-embed-text:latest"],
        running_models: ["qwen3.5:4b"],
        active_model: "qwen3.5:4b",
        model_available: true,
        model_loaded: true,
      },
    },
  });
  assert.equal(info.state, "online");
  assert.match(info.tooltip, /loaded in memory/i);
});

test("2. Ollama running and qwen3.5:4b installed but idle -> online (green)", () => {
  const info = getModelStatusInfo({
    healthStatus: "checked",
    selectedModel: "qwen3.5:4b",
    isModelLoading: false,
    health: {
      ollama: {
        provider: "ollama",
        reachable: true,
        models: ["qwen3.5:4b"],
        running_models: [],
        active_model: "qwen3.5:4b",
        model_available: true,
        model_loaded: false,
      },
    },
  });
  assert.equal(info.state, "online");
  assert.match(info.tooltip, /idle/i);
});

test("3. Ollama stopped -> offline (red)", () => {
  const info = getModelStatusInfo({
    healthStatus: "checked",
    selectedModel: "qwen3.5:4b",
    isModelLoading: false,
    health: {
      ollama: {
        provider: "ollama",
        reachable: false,
        models: [],
        running_models: [],
        active_model: "qwen3.5:4b",
        model_available: false,
        model_loaded: false,
      },
    },
  });
  assert.equal(info.state, "offline");
  assert.match(info.tooltip, /unreachable/i);
});

test("4. Selected model missing -> offline (red)", () => {
  const info = getModelStatusInfo({
    healthStatus: "checked",
    selectedModel: "qwen3.5:4b",
    isModelLoading: false,
    health: {
      ollama: {
        provider: "ollama",
        reachable: true,
        models: ["llama3.2:latest"],
        running_models: [],
        active_model: "qwen3.5:4b",
        model_available: false,
      },
    },
  });
  assert.equal(info.state, "offline");
  assert.match(info.tooltip, /not available/i);
});

test("5. Checking connection -> checking (yellow)", () => {
  const info = getModelStatusInfo({
    healthStatus: "checking",
    selectedModel: "qwen3.5:4b",
    isModelLoading: false,
    health: null,
  });
  assert.equal(info.state, "checking");
});

test("6. Model generating / loading response -> checking (yellow)", () => {
  const info = getModelStatusInfo({
    healthStatus: "checked",
    selectedModel: "qwen3.5:4b",
    isModelLoading: true,
    health: {
      ollama: {
        provider: "ollama",
        reachable: true,
        models: ["qwen3.5:4b"],
        running_models: ["qwen3.5:4b"],
        active_model: "qwen3.5:4b",
        model_available: true,
      },
    },
  });
  assert.equal(info.state, "checking");
  assert.match(info.tooltip, /loading or generating/i);
});

test("7. Unknown initial state -> unknown (grey)", () => {
  const info = getModelStatusInfo({
    healthStatus: "unknown",
    selectedModel: "qwen3.5:4b",
    isModelLoading: false,
    health: null,
  });
  assert.equal(info.state, "unknown");
});

test("8. Cloud backend unable to reach local Ollama -> offline (red) with explanation", () => {
  const info = getModelStatusInfo({
    healthStatus: "checked",
    selectedModel: "qwen3.5:4b",
    isModelLoading: false,
    health: {
      ollama: {
        provider: "ollama",
        reachable: false,
        local_only_unreachable: true,
        models: [],
        active_model: "qwen3.5:4b",
      },
    },
  });
  assert.equal(info.state, "offline");
  assert.match(info.tooltip, /cloud backend/i);
});

test("9. Remote laptop tunnel offline -> offline (red) with clear laptop/tunnel message", () => {
  const info = getModelStatusInfo({
    healthStatus: "checked",
    selectedModel: "qwen3.5:4b",
    isModelLoading: false,
    health: {
      ai_provider: {
        provider: "ollama",
        environment: "cloud",
        is_local_url: false,
        reachable: false,
        error_code: "tunnel_offline",
        models: [],
        active_model: "qwen3.5:4b",
      },
    },
  });
  assert.equal(info.state, "offline");
  assert.match(info.tooltip, /tunnel is offline/i);
});

test("10. Remote tunnel auth failed -> offline (red) with OLLAMA_API_KEY message", () => {
  const info = getModelStatusInfo({
    healthStatus: "checked",
    selectedModel: "qwen3.5:4b",
    isModelLoading: false,
    health: {
      ai_provider: {
        provider: "ollama",
        environment: "cloud",
        is_local_url: false,
        reachable: false,
        error_code: "auth_failed",
        models: [],
        active_model: "qwen3.5:4b",
      },
    },
  });
  assert.equal(info.state, "offline");
  assert.match(info.tooltip, /OLLAMA_API_KEY/i);
});
