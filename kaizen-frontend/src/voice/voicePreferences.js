export function readVoicePreferences() {
  try {
    const saved = JSON.parse(localStorage.getItem("kaizen_voice_preferences") || "null");
    return {
      micEnabled: Boolean(saved?.micEnabled),
      kaizenVoiceEnabled:
        saved?.kaizenVoiceEnabled === undefined
          ? true
          : Boolean(saved.kaizenVoiceEnabled),
      continuousConversation: Boolean(saved?.continuousConversation),
    };
  } catch {
    localStorage.removeItem("kaizen_voice_preferences");
    return {
      micEnabled: false,
      kaizenVoiceEnabled: true,
      continuousConversation: false,
    };
  }
}
