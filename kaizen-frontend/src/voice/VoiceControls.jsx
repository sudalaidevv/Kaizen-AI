import { Mic, MicOff, Volume2, VolumeX, Square, OctagonX } from "lucide-react";

function VoiceControls({
  micEnabled,
  kaizenVoiceEnabled,
  listening,
  speaking,
  continuous,
  micError,
  voicePhase,
  processingPhase,
  isResearching,
  onMicToggle,
  onKaizenVoiceToggle,
  onContinuousToggle,
  onPushToTalkStart,
  onPushToTalkStop,
  onStopSpeaking,
  onEmergencyStop,
}) {
  return (
    <div className="voice-controls" aria-label="Voice controls">
      <button type="button" className={`voice-toggle mic-toggle ${micEnabled ? "on" : "off"}`} onClick={onMicToggle} aria-pressed={micEnabled} aria-label={micEnabled ? "Turn microphone off" : "Turn microphone on"} title={micEnabled ? "Microphone on" : "Microphone off"}>
        {micEnabled ? <Mic size={18} /> : <MicOff size={18} />}
        <span className="control-label">MIC</span>
      </button>
      <button type="button" className={`voice-toggle kaizen-toggle ${kaizenVoiceEnabled ? "on" : "off"}`} onClick={onKaizenVoiceToggle} aria-pressed={kaizenVoiceEnabled} aria-label={kaizenVoiceEnabled ? "Turn Kaizen voice off" : "Turn Kaizen voice on"} title={kaizenVoiceEnabled ? "Kaizen voice on" : "Kaizen voice off"}>
        {kaizenVoiceEnabled ? <Volume2 size={18} /> : <VolumeX size={18} />}
        <span className="control-label">VOICE</span>
      </button>
      <button type="button" className="push-talk-button" onPointerDown={(event) => { event.preventDefault(); onPushToTalkStart(); }} onPointerUp={onPushToTalkStop} onPointerCancel={onPushToTalkStop} onKeyDown={(event) => { if (event.key === " " || event.key === "Enter") onPushToTalkStart(); }} onKeyUp={(event) => { if (event.key === " " || event.key === "Enter") onPushToTalkStop(); }} disabled={!micEnabled} aria-label="Hold to talk" title="Hold to talk">
        <Mic size={16} />
        <span className="control-label">Talk</span>
      </button>
      <label className="continuous-toggle">
        <input type="checkbox" checked={continuous} onChange={onContinuousToggle} aria-label="Continuous conversation" title="Continuous conversation" />
        <span className="control-label">Continuous</span>
      </label>
      <button type="button" className="stop-speak-button" onClick={onStopSpeaking} disabled={!speaking} aria-label="Stop speaking" title="Stop speaking">
        <Square size={15} />
        <span className="control-label">Stop voice</span>
      </button>
      <button type="button" className="emergency-stop-button" onClick={onEmergencyStop} aria-label="Stop generation" title="Stop generation">
        <OctagonX size={16} />
        <span className="control-label">Stop</span>
      </button>
      <div className="voice-status" aria-live="polite">
        {micError && <span className="voice-error">{micError}</span>}
        {listening && <span className="listening-indicator">● Listening</span>}
        {speaking && <span className="speaking-indicator">● Speaking</span>}
        {voicePhase && !listening && !speaking && <span className="voice-phase">● {voicePhase}</span>}
        {isResearching && <span className="research-indicator">● Web research</span>}
        {processingPhase && <span className="processing-indicator">● {processingPhase}</span>}
      </div>
    </div>
  );
}

export default VoiceControls;
