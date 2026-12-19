export function getVoiceCombinationBehavior(micEnabled, kaizenVoiceEnabled) {
  return {
    listens: Boolean(micEnabled),
    speaks: Boolean(kaizenVoiceEnabled),
    continuousConversationPossible: Boolean(micEnabled),
  };
}
