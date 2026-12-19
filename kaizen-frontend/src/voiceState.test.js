import test from "node:test";
import assert from "node:assert/strict";
import { getVoiceCombinationBehavior } from "./voiceState.js";

test("MIC ON and KAIZEN VOICE ON listens and speaks", () => {
  assert.deepEqual(getVoiceCombinationBehavior(true, true), {
    listens: true,
    speaks: true,
    continuousConversationPossible: true,
  });
});

test("MIC ON and KAIZEN VOICE OFF listens only", () => {
  assert.deepEqual(getVoiceCombinationBehavior(true, false), {
    listens: true,
    speaks: false,
    continuousConversationPossible: true,
  });
});

test("MIC OFF and KAIZEN VOICE ON speaks typed responses only", () => {
  assert.deepEqual(getVoiceCombinationBehavior(false, true), {
    listens: false,
    speaks: true,
    continuousConversationPossible: false,
  });
});

test("MIC OFF and KAIZEN VOICE OFF is text only", () => {
  assert.deepEqual(getVoiceCombinationBehavior(false, false), {
    listens: false,
    speaks: false,
    continuousConversationPossible: false,
  });
});
