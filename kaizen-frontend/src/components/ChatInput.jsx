import { useEffect, useRef, useState } from "react";
import { ArrowUp, Globe2, Mic, Paperclip, Square, X } from "lucide-react";

function ChatInput({
  onSend,
  disabled,
  voiceTranscript = "",
  onVoiceTranscriptConsumed,
  loading = false,
  onStopGeneration,
  onVoiceInput,
  isResearching = false,
  processingPhase = "",
  deepResearch = false,
  onDeepResearchChange,
  responseStyle = "concise",
  onResponseStyleChange,
  attachments = [],
  onAttachmentsChange,
  enterToSend = true,
}) {
  const [message, setMessage] = useState("");
  const textareaRef = useRef(null);
  const fileInputRef = useRef(null);
  const [attachmentError, setAttachmentError] = useState("");

  useEffect(() => {
    if (!textareaRef.current) return;
    textareaRef.current.style.height = "auto";
    textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 140)}px`;
  }, [message, voiceTranscript]);

  const handleSend = () => {
    const text = (voiceTranscript || message).trim();

    if (!text || disabled) return;

    onSend(text);
    setMessage("");
    if (onVoiceTranscriptConsumed) onVoiceTranscriptConsumed();
  };

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey && enterToSend) {
      e.preventDefault();
      handleSend();
    }
  };

  const addFiles = (fileList) => {
    const allowed = [".txt", ".md", ".csv", ".json", ".pdf", ".png", ".jpg", ".jpeg", ".webp"];
    const valid = [];
    for (const file of Array.from(fileList || [])) {
      const extension = `.${file.name.split(".").pop()?.toLowerCase()}`;
      if (!allowed.includes(extension)) {
        setAttachmentError(`${file.name}: unsupported file type.`);
        continue;
      }
      if (file.size > 10 * 1024 * 1024) {
        setAttachmentError(`${file.name}: file is larger than 10 MB.`);
        continue;
      }
      valid.push(file);
    }
    if (valid.length) setAttachmentError("");
    onAttachmentsChange?.([...attachments, ...valid].slice(0, 5));
  };

  const removeAttachment = (index) => {
    onAttachmentsChange?.(attachments.filter((_, itemIndex) => itemIndex !== index));
  };

  return (
    <div
      className="chat-container"
      onDragOver={(event) => event.preventDefault()}
      onDrop={(event) => {
        event.preventDefault();
        addFiles(event.dataTransfer.files);
      }}
    >
      {loading && (
        <div className="generation-status" role="status">
          <span className="generation-spinner" />
          <span>{isResearching ? "Searching web" : processingPhase || "Preparing"}</span>
        </div>
      )}
      <div className="chat-input">
        <input
          ref={fileInputRef}
          className="hidden-file-input"
          type="file"
          multiple
          accept=".txt,.md,.csv,.json,.pdf,.png,.jpg,.jpeg,.webp"
          onChange={(event) => addFiles(event.target.files)}
        />
        {attachments.length > 0 && (
          <div className="attachment-chips" aria-label="Attached files">
            {attachments.map((file, index) => (
              <span className="attachment-chip" key={`${file.name}-${file.size}-${index}`}>
                <span>{file.name}</span>
                <button type="button" onClick={() => removeAttachment(index)} aria-label={`Remove ${file.name}`}><X size={12} /></button>
              </span>
            ))}
          </div>
        )}
        {attachmentError && <div className="attachment-error" role="alert">{attachmentError}</div>}
        <textarea
          ref={textareaRef}
          rows={1}
          placeholder="Ask KAIZEN anything..."
          value={voiceTranscript || message}
          onChange={(e) => {
            setMessage(e.target.value);
            if (voiceTranscript && onVoiceTranscriptConsumed) onVoiceTranscriptConsumed();
          }}
          onKeyDown={handleKeyDown}
          disabled={disabled}
        />

        <div className="chat-input-tools">
          <button className="tool-button" type="button" aria-label="Attach document" title="Attach document" onClick={() => fileInputRef.current?.click()}>
            <Paperclip size={16} />
          </button>
          <button className="tool-button" type="button" aria-label="Voice input" title="Voice input" onClick={onVoiceInput}>
            <Mic size={16} />
          </button>
          <button
            type="button"
            className={`research-toggle ${deepResearch ? "active" : ""}`}
            onClick={() => onDeepResearchChange?.(!deepResearch)}
            aria-pressed={deepResearch}
            aria-label="Toggle deep internet research"
            title="Deep internet research"
          >
            <Globe2 size={15} />
          </button>
          <select
            className="reply-style-select"
            value={responseStyle}
            onChange={(event) => onResponseStyleChange?.(event.target.value)}
            aria-label="Reply style"
          >
            <option value="concise">Concise</option>
            <option value="balanced">Balanced</option>
            <option value="detailed">Detailed</option>
          </select>
          {loading ? (
            <button className="send-btn stop-generation" type="button" onClick={onStopGeneration} aria-label="Stop generation" title="Stop">
              <Square size={14} fill="currentColor" />
            </button>
          ) : (
            <button
              className="send-btn"
              type="button"
              onClick={handleSend}
              disabled={disabled || !(voiceTranscript || message).trim()}
              aria-label="Send message"
              title="Send"
            >
              <ArrowUp size={17} />
            </button>
          )}
        </div>
      </div>

      <p className="input-note">
        KAIZEN AI can make mistakes. Verify important information.
      </p>
    </div>
  );
}

export default ChatInput;