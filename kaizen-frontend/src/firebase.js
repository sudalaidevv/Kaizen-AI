import { initializeApp, getApps } from "firebase/app";
import {
  browserLocalPersistence,
  getAuth,
  GoogleAuthProvider,
  confirmPasswordReset,
  createUserWithEmailAndPassword,
  onAuthStateChanged,
  sendPasswordResetEmail,
  setPersistence,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut,
  updateProfile,
  updatePassword,
} from "firebase/auth";
import { getAnalytics, isSupported, logEvent } from "firebase/analytics";

const cleanEnv = (value) => String(value || "").replace(/\s+/g, "");

const firebaseConfig = {
  apiKey: cleanEnv(import.meta.env.VITE_FIREBASE_API_KEY),
  authDomain: cleanEnv(import.meta.env.VITE_FIREBASE_AUTH_DOMAIN),
  projectId: cleanEnv(import.meta.env.VITE_FIREBASE_PROJECT_ID),
  appId: cleanEnv(import.meta.env.VITE_FIREBASE_APP_ID),
  measurementId: cleanEnv(import.meta.env.VITE_FIREBASE_MEASUREMENT_ID),
  storageBucket: cleanEnv(import.meta.env.VITE_FIREBASE_STORAGE_BUCKET),
  messagingSenderId: cleanEnv(import.meta.env.VITE_FIREBASE_MESSAGING_SENDER_ID),
};

const placeholderValues = new Set(["", "PLACEHOLDER", "placeholder", "your-api-key", "your-project-id"]);
export const firebaseEnabled = [
  firebaseConfig.apiKey,
  firebaseConfig.authDomain,
  firebaseConfig.projectId,
  firebaseConfig.appId,
].every((value) => !placeholderValues.has(value));

const app = firebaseEnabled
  ? (getApps()[0] || initializeApp(firebaseConfig))
  : null;

export const firebaseAuth = app ? getAuth(app) : null;
if (firebaseAuth) {
  setPersistence(firebaseAuth, browserLocalPersistence).catch(() => null);
}

export const firebaseAnalytics = firebaseEnabled
  ? isSupported()
      .then((supported) => {
        if (!supported || !firebaseConfig.measurementId) return null;
        return getAnalytics(app);
      })
      .catch(() => null)
  : Promise.resolve(null);

export function trackFirebaseEvent(name, parameters = {}) {
  firebaseAnalytics.then((analytics) => {
    if (analytics) logEvent(analytics, name, parameters);
  }).catch(() => null);
}

export function observeFirebaseUser(callback) {
  if (!firebaseAuth) return () => {};
  return onAuthStateChanged(firebaseAuth, callback);
}

export async function firebaseRegister(name, email, password) {
  const credential = await createUserWithEmailAndPassword(firebaseAuth, email, password);
  if (name.trim()) await updateProfile(credential.user, { displayName: name.trim() });
  return credential.user;
}

export async function firebaseLogin(email, password) {
  const credential = await signInWithEmailAndPassword(firebaseAuth, email, password);
  return credential.user;
}

export async function firebaseGoogleLogin() {
  const credential = await signInWithPopup(firebaseAuth, new GoogleAuthProvider());
  return credential.user;
}

export async function firebaseResetPassword(email) {
  await sendPasswordResetEmail(firebaseAuth, email, {
    url: window.location.origin,
    handleCodeInApp: true,
  });
}

export async function firebaseConfirmPasswordReset(oobCode, password) {
  await confirmPasswordReset(firebaseAuth, oobCode, password);
}

export async function firebaseUpdatePassword(password) {
  if (!firebaseAuth?.currentUser) throw new Error("Please sign in again before changing your password.");
  await updatePassword(firebaseAuth.currentUser, password);
}

export async function firebaseLogout() {
  if (firebaseAuth) await signOut(firebaseAuth);
}

export function firebaseErrorMessage(error) {
  const code = error?.code || "";
  const messages = {
    "auth/invalid-email": "Enter a valid email address.",
    "auth/user-disabled": "This account has been disabled.",
    "auth/user-not-found": "No account exists with this email.",
    "auth/wrong-password": "The email or password is incorrect.",
    "auth/invalid-credential": "The email or password is incorrect.",
    "auth/email-already-in-use": "An account already exists with this email.",
    "auth/weak-password": "Use a stronger password with at least 6 characters.",
    "auth/popup-closed-by-user": "Google sign-in was cancelled.",
    "auth/popup-blocked": "Allow popups and try Google sign-in again.",
    "auth/cancelled-popup-request": "Only one sign-in popup can be open at a time.",
    "auth/operation-not-allowed": "This sign-in method is not enabled in Firebase Console.",
    "auth/too-many-requests": "Too many attempts. Wait a moment and try again.",
    "auth/network-request-failed": "Network error. Check your connection and try again.",
    "auth/expired-action-code": "This password reset link has expired.",
    "auth/invalid-action-code": "This password reset link is invalid or already used.",
  };
  return messages[code] || error?.message || "Authentication could not be completed.";
}
