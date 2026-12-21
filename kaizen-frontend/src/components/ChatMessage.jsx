import { memo, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Check, Copy, RotateCcw, ThumbsDown, ThumbsUp } from "lucide-react";

const REMARK_PLUGINS = [remarkGfm];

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

const MARKDOWN_COMPONENTS = { code: CodeBlock };

const ANIMATION_RATES = {
  fast: { minStep: 6, factor: 0.45 },
  normal: { minStep: 3, factor: 0.28 },
  relaxed: { minStep: 2, factor: 0.16 },
};

function StreamingMarkdown({ text, streaming, animationSpeed = "fast", onRenderProgress }) {
  const [displayedLength, setDisplayedLength] = useState(() => (streaming ? 0 : text.length));
  const displayedLengthRef = useRef(streaming ? 0 : text.length);
  const targetTextRef = useRef(text);
  const speedRef = useRef(animationSpeed);
  const rafRef = useRef(null);

  useEffect(() => {
    speedRef.current = animationSpeed;
  }, [animationSpeed]);

  useEffect(() => {
    targetTextRef.current = text;
    if (!streaming) {
      if (rafRef.current) {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      displayedLengthRef.current = text.length;
      return;
    }

    if (displayedLengthRef.current > text.length) {
      displayedLengthRef.current = 0;
    }

    const tick = () => {
      const target = targetTextRef.current.length;
      const current = displayedLengthRef.current;
      if (current < target) {
        const remaining = target - current;
        const rate = ANIMATION_RATES[speedRef.current] || ANIMATION_RATES.fast;
        const step = Math.max(rate.minStep, Math.ceil(remaining * rate.factor));
        const nextLength = Math.min(target, current + step);
        displayedLengthRef.current = nextLength;
        setDisplayedLength(nextLength);
        onRenderProgress?.();
        if (nextLength < target) {
          rafRef.current = window.requestAnimationFrame(tick);
        } else {
          rafRef.current = null;
        }
      } else {
        rafRef.current = null;
      }
    };

    if (!rafRef.current && displayedLengthRef.current < text.length) {
      rafRef.current = window.requestAnimationFrame(tick);
    }
  }, [text, streaming, onRenderProgress]);

  useEffect(() => {
    return () => {
      if (rafRef.current) {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, []);

  const visibleText = streaming ? text.slice(0, displayedLength) : text;

  return (
    <div className={streaming ? "streaming-markdown" : undefined}>
      <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={MARKDOWN_COMPONENTS}>
        {visibleText}
      </ReactMarkdown>
      {streaming && <span className="streaming-cursor" aria-hidden="true" />}
    </div>
  );
}

const ChatMessage = memo(function ChatMessage({
  msg,
  index,
  assistantName = "KAIZEN",
  animationSpeed = "fast",
  isResearching,
  feedback,
  copied,
  onCopy,
  onRegenerate,
  onSubmitFeedback,
  onEditUserMessage,
  onRenderProgress,
}) {
  const isUser = msg.role === "user";

  return (
    <div className={`message ${isUser ? "user-message" : "kaizen-message"}`}>
      <div className="message-content">
        <strong>{isUser ? "You" : (assistantName || "KAIZEN")}</strong>

        {msg.message ? (
          <div className="message-text">
            {isUser ? (
              <span className="plain-message">{msg.message}</span>
            ) : (
              <StreamingMarkdown
                text={msg.message}
                streaming={Boolean(msg.streaming)}
                animationSpeed={animationSpeed}
                onRenderProgress={onRenderProgress}
              />
            )}
          </div>
        ) : (
          msg.streaming ? (
            <span className="thinking-dots" aria-label={isResearching ? "Searching the web" : "Preparing response"}>
              <i /><i /><i />
            </span>
          ) : ""
        )}

        {!isUser && msg.sources?.length > 0 && (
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

        {!isUser && msg.message && !msg.streaming && (
          <div className="feedback-actions">
            <button
              type="button"
              onClick={() => onCopy(msg.message, index)}
              aria-label="Copy response"
            >
              {copied ? <Check size={13} /> : <Copy size={13} />}
              {copied ? "Copied" : "Copy"}
            </button>
            <button
              type="button"
              onClick={() => onRegenerate(index)}
              aria-label="Regenerate response"
            >
              <RotateCcw size={13} />Regenerate
            </button>
            <button
              type="button"
              className={feedback === "correct" ? "selected" : ""}
              onClick={() => onSubmitFeedback(index, "correct")}
              aria-label="Mark response as helpful"
            >
              <ThumbsUp size={13} />Helpful
            </button>
            <button
              type="button"
              className={feedback === "incorrect" ? "selected" : ""}
              onClick={() => onSubmitFeedback(index, "incorrect")}
              aria-label="Mark response as incorrect"
            >
              <ThumbsDown size={13} />Incorrect
            </button>
            {feedback && <span>Feedback saved</span>}
          </div>
        )}

        {isUser && (
          <div className="feedback-actions">
            <button type="button" onClick={() => onEditUserMessage(index)} aria-label="Edit and resend message">
              Edit
            </button>
          </div>
        )}
      </div>
    </div>
  );
});

export default ChatMessage;
