import { useCallback, useEffect, useRef, useState } from "react";
import { readVoicePreferences } from "./voicePreferences";

export function useVoiceController({ loading, onFinalTranscript }) {
  const [initialPreferences] = useState(readVoicePreferences);
  const [micEnabled, setMicEnabled] = useState(initialPreferences.micEnabled);
  const [voiceEnabled, setVoiceEnabled] = useState(initialPreferences.kaizenVoiceEnabled);
  const [continuousConversation, setContinuousConversation] = useState(
    initialPreferences.continuousConversation
  );
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [micError, setMicError] = useState("");
  const [voiceTranscript, setVoiceTranscript] = useState("");
  const [voicePhase, setVoicePhaseState] = useState("Completed");

  const micEnabledRef = useRef(initialPreferences.micEnabled);
  const voiceEnabledRef = useRef(initialPreferences.kaizenVoiceEnabled);
  const continuousRef = useRef(initialPreferences.continuousConversation);
  const speakingRef = useRef(false);
  const voicePhaseRef = useRef("Completed");
  const recognitionRef = useRef(null);
  const pushToTalkRef = useRef(false);
  const pendingVoiceSendRef = useRef(null);
  const startListeningRef = useRef(null);
  const lastRecognizedRef = useRef("");
  const spokenResponseRef = useRef("");
  const loadingRef = useRef(loading);
  const onFinalTranscriptRef = useRef(onFinalTranscript);

  useEffect(() => {
    loadingRef.current = loading;
  }, [loading]);

  useEffect(() => {
    onFinalTranscriptRef.current = onFinalTranscript;
  }, [onFinalTranscript]);

  const persistVoicePreferences = useCallback((next = {}) => {
    const preferences = {
      micEnabled: micEnabledRef.current,
      kaizenVoiceEnabled: voiceEnabledRef.current,
      continuousConversation: continuousRef.current,
      ...next,
    };
    try {
      localStorage.setItem("kaizen_voice_preferences", JSON.stringify(preferences));
    } catch {
      // Voice controls remain usable if storage is unavailable.
    }
  }, []);

  const setVoicePhase = useCallback((phase) => {
    voicePhaseRef.current = phase;
    setVoicePhaseState(phase);
  }, []);

  const stopListening = useCallback((releaseMicrophone = true) => {
    setListening(false);
    setVoicePhase("Stopped");
    pushToTalkRef.current = false;
    const recognition = recognitionRef.current;
    recognitionRef.current = null;
    if (!recognition) return;
    try {
      if (releaseMicrophone) recognition.abort();
      else recognition.stop();
    } catch {
      // Recognition may already be stopped.
    }
  }, [setVoicePhase]);

  const startListening = useCallback(async (pushToTalk = false) => {
    if (!micEnabledRef.current) return;
    const SpeechRecognition =
      window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setMicError("Speech-to-text is not supported by this browser.");
      setListening(false);
      return;
    }

    try {
      if (navigator.mediaDevices?.getUserMedia) {
        const permissionStream = await navigator.mediaDevices.getUserMedia({
          audio: true,
        });
        permissionStream.getTracks().forEach((track) => track.stop());
      }
    } catch (error) {
      micEnabledRef.current = false;
      setMicEnabled(false);
      persistVoicePreferences({ micEnabled: false });
      setListening(false);
      setMicError(
        error.name === "NotAllowedError"
          ? "Microphone permission denied."
          : "Could not access the microphone."
      );
      return;
    }

    try {
      if (recognitionRef.current) recognitionRef.current.abort();

      const recognition = new SpeechRecognition();
      recognitionRef.current = recognition;
      recognition.lang = navigator.language?.toLowerCase().startsWith("ta")
        ? "ta-IN"
        : "en-IN";
      recognition.interimResults = true;
      recognition.continuous = continuousRef.current || pushToTalk;
      recognition.maxAlternatives = 1;
      pushToTalkRef.current = pushToTalk;

      recognition.onstart = () => {
        setListening(true);
        setMicError("");
        setVoicePhase("Listening");
      };

      recognition.onresult = (event) => {
        let finalTranscript = "";
        let interimTranscript = "";
        for (let index = event.resultIndex; index < event.results.length; index += 1) {
          const transcript = event.results[index][0].transcript;
          if (event.results[index].isFinal) finalTranscript += transcript;
          else interimTranscript += transcript;
        }

        const transcript = (finalTranscript || interimTranscript).trim();
        if (!transcript) return;
        setVoiceTranscript(transcript);

        if (finalTranscript.trim()) {
          setVoicePhase("Recognizing speech");
          const finalText = finalTranscript.trim();
          setVoiceTranscript(finalText);

          if (lastRecognizedRef.current !== finalText && !loadingRef.current) {
            lastRecognizedRef.current = finalText;
            if (pendingVoiceSendRef.current) {
              window.clearTimeout(pendingVoiceSendRef.current);
            }
            pendingVoiceSendRef.current = window.setTimeout(() => {
              pendingVoiceSendRef.current = null;
              if (micEnabledRef.current) onFinalTranscriptRef.current(finalText);
              setVoiceTranscript("");
            }, continuousRef.current ? 250 : 900);
          }
        } else {
          setVoicePhase("Listening");
        }
      };

      recognition.onerror = (event) => {
        setListening(false);
        setVoicePhase("Error");
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          micEnabledRef.current = false;
          setMicEnabled(false);
          persistVoicePreferences({ micEnabled: false });
          setMicError("Microphone permission denied.");
        } else if (event.error === "no-speech") {
          setMicError("No speech detected.");
        } else if (event.error !== "aborted") {
          setMicError(`Speech recognition error: ${event.error}`);
        }
      };

      recognition.onend = () => {
        setListening(false);
        recognitionRef.current = null;
        if (!loadingRef.current && !speakingRef.current) {
          setVoicePhase("Stopped");
        }
        if (
          micEnabledRef.current &&
          continuousRef.current &&
          !pushToTalkRef.current &&
          !speakingRef.current
        ) {
          window.setTimeout(() => startListeningRef.current?.(false), 300);
        }
      };

      recognition.onnomatch = () => {
        setListening(false);
        setVoicePhase("Error");
        setMicError("Speech could not be recognized. Please try again.");
      };
      recognition.start();
    } catch (error) {
      setListening(false);
      setMicError(`Could not start microphone: ${error.message}`);
    }
  }, [persistVoicePreferences, setVoicePhase]);

  useEffect(() => {
    startListeningRef.current = startListening;
  }, [startListening]);

  const speakResponse = useCallback((text) => {
    if (!voiceEnabledRef.current || !text || !("speechSynthesis" in window)) {
      speakingRef.current = false;
      setSpeaking(false);
      return;
    }
    if (spokenResponseRef.current === text) return;
    spokenResponseRef.current = text;
    window.speechSynthesis.cancel();

    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = /[\u0B80-\u0BFF]/.test(text) ? "ta-IN" : "en-IN";
    utterance.onstart = () => {
      speakingRef.current = true;
      setSpeaking(true);
      setVoicePhase("Speaking");
    };
    utterance.onend = () => {
      speakingRef.current = false;
      setSpeaking(false);
      setVoicePhase("Completed");
      if (micEnabledRef.current && continuousRef.current) {
        window.setTimeout(() => startListeningRef.current?.(false), 300);
      }
    };
    utterance.onerror = () => {
      speakingRef.current = false;
      setSpeaking(false);
    };
    window.speechSynthesis.speak(utterance);
  }, [setVoicePhase]);

  const resetSpokenResponse = useCallback(() => {
    spokenResponseRef.current = "";
  }, []);

  const toggleMic = useCallback(() => {
    const next = !micEnabledRef.current;
    micEnabledRef.current = next;
    setMicEnabled(next);
    setMicError("");
    persistVoicePreferences({ micEnabled: next });
    if (next) startListening(false);
    else {
      if (pendingVoiceSendRef.current) {
        window.clearTimeout(pendingVoiceSendRef.current);
        pendingVoiceSendRef.current = null;
      }
      setVoiceTranscript("");
      stopListening(true);
    }
  }, [persistVoicePreferences, startListening, stopListening]);

  const toggleKaizenVoice = useCallback(() => {
    const next = !voiceEnabledRef.current;
    voiceEnabledRef.current = next;
    setVoiceEnabled(next);
    persistVoicePreferences({ kaizenVoiceEnabled: next });
    if (!next) {
      if ("speechSynthesis" in window) window.speechSynthesis.cancel();
      speakingRef.current = false;
      setSpeaking(false);
    }
  }, [persistVoicePreferences]);

  const toggleContinuousConversation = useCallback(() => {
    const next = !continuousRef.current;
    continuousRef.current = next;
    setContinuousConversation(next);
    persistVoicePreferences({ continuousConversation: next });
    if (next && micEnabledRef.current) startListening(false);
  }, [persistVoicePreferences, startListening]);

  const stopSpeaking = useCallback(() => {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    speakingRef.current = false;
    setSpeaking(false);
    setVoicePhase("Completed");
  }, [setVoicePhase]);

  const emergencyStop = useCallback(() => {
    micEnabledRef.current = false;
    voiceEnabledRef.current = false;
    continuousRef.current = false;
    setMicEnabled(false);
    setVoiceEnabled(false);
    setContinuousConversation(false);
    setListening(false);
    speakingRef.current = false;
    setSpeaking(false);
    persistVoicePreferences({
      micEnabled: false,
      kaizenVoiceEnabled: false,
      continuousConversation: false,
    });
    stopListening(true);
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    if (pendingVoiceSendRef.current) {
      window.clearTimeout(pendingVoiceSendRef.current);
      pendingVoiceSendRef.current = null;
    }
    setVoiceTranscript("");
  }, [persistVoicePreferences, stopListening]);

  useEffect(() => () => {
    const recognition = recognitionRef.current;
    if (recognition) {
      try {
        recognition.abort();
      } catch {
        // Recognition may already be stopped.
      }
    }
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }, []);

  return {
    micEnabled,
    voiceEnabled,
    continuousConversation,
    listening,
    speaking,
    micError,
    voiceTranscript,
    voicePhase,
    pendingVoiceSendRef,
    setVoicePhase,
    setVoiceTranscript,
    speakResponse,
    resetSpokenResponse,
    startListening,
    stopListening,
    toggleMic,
    toggleKaizenVoice,
    toggleContinuousConversation,
    stopSpeaking,
    emergencyStop,
  };
}
