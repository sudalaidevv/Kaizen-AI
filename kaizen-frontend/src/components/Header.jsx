import { useState } from "react";
import { Download, Menu, Moon, MoreVertical, Share2, Sun } from "lucide-react";
import { getModelStatusInfo } from "../modelStatus";

function Header({
  setOpen,
  health,
  healthStatus = "unknown",
  isModelLoading = false,
  onRetryHealth,
  chatTitle,
  selectedModel,
  models,
  onModelChange,
  theme,
  onThemeChange,
  onShare,
  onExport,
}) {
  const [moreOpen, setMoreOpen] = useState(false);
  const statusInfo = getModelStatusInfo({ health, healthStatus, selectedModel, isModelLoading });
  const baseModels = models?.length ? models : [selectedModel || health?.ollama?.active_model || "Default model"];
  const modelNames = Array.from(
    new Set(
      [...baseModels, selectedModel]
        .map((model) => typeof model === "string" ? model : model?.name)
        .filter(Boolean)
    )
  );

  return (
    <header className="header">
      <button className="menu-btn" onClick={() => setOpen(true)} aria-label="Open navigation"><Menu size={19} /></button>
      <div className="header-chat-title" title={chatTitle}>{chatTitle || "New conversation"}</div>
      <div className="header-actions">
        <select className="model-selector" value={selectedModel || health?.ollama?.active_model || ""} onChange={(event) => onModelChange?.(event.target.value)} aria-label="Select AI model">
          {modelNames.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
        <button
          type="button"
          className="model-status-dot-btn"
          onClick={() => onRetryHealth?.()}
          title={statusInfo.tooltip}
          aria-label={statusInfo.tooltip}
        >
          <span className={`model-status-dot ${statusInfo.state}`} />
        </button>
        <div className="header-more">
          <button type="button" className="header-icon-button" onClick={() => setMoreOpen((value) => !value)} aria-expanded={moreOpen} aria-label="More conversation options" title="More">
            <MoreVertical size={16} />
          </button>
          {moreOpen && (
            <div className="header-more-menu">
              <button type="button" onClick={() => { onShare(); setMoreOpen(false); }}><Share2 size={14} /> Share</button>
              <button type="button" onClick={() => { onExport(); setMoreOpen(false); }}><Download size={14} /> Export Markdown</button>
              <button type="button" onClick={() => { onThemeChange(theme === "dark" ? "light" : "dark"); setMoreOpen(false); }}>
                {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />} {theme === "dark" ? "Light mode" : "Dark mode"}
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}

export default Header;
