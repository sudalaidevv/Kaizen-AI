import { useEffect, useState } from "react";
import { ArrowRight, Eye, EyeOff, LockKeyhole, Mail, User } from "lucide-react";
import {
  firebaseEnabled,
  firebaseConfirmPasswordReset,
  firebaseErrorMessage,
  firebaseGoogleLogin,
  firebaseLogin,
  firebaseRegister,
  firebaseResetPassword,
  trackFirebaseEvent,
} from "../firebase";
import Orb from "./Orb";

function formatAuthError(error, apiBase) {
  const message = error?.message || "";
  if (
    error instanceof TypeError ||
    /failed to fetch|networkerror|load failed|network request failed/i.test(message)
  ) {
    return `Unable to reach the KAIZEN backend (${apiBase}). Please check your internet connection or wait a moment if the server is waking up.`;
  }
  if (firebaseEnabled) {
    return firebaseErrorMessage(error);
  }
  return message || "Authentication could not be completed.";
}

async function parseJsonSafe(response) {
  const text = await response.text();
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch {
    return { detail: `Server returned an unexpected response (${response.status}).` };
  }
}

function AuthScreen({ apiBase, onAuthenticated }) {
  const [mode, setMode] = useState("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [googleConfigured, setGoogleConfigured] = useState(false);
  const [authMode, setAuthMode] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get("mode") === "resetPassword" && params.get("oobCode") ? "reset-link" : "account";
  });
  const [resetToken, setResetToken] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get("mode") === "resetPassword" ? params.get("oobCode") || "" : "";
  });
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  useEffect(() => {
    fetch(`${apiBase}/auth/google/status`)
      .then((response) => response.ok ? response.json() : null)
      .then((data) => setGoogleConfigured(Boolean(data?.configured)))
      .catch(() => setGoogleConfigured(false));
  }, [apiBase]);

  const requestPasswordReset = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      if (firebaseEnabled) {
        await firebaseResetPassword(email);
        setAuthMode("forgot-sent");
        trackFirebaseEvent("password_reset_requested");
        return;
      }
      const response = await fetch(`${apiBase}/auth/forgot-password`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email }),
      });
      const data = await parseJsonSafe(response);
      if (!response.ok) throw new Error(data.detail || "Could not request password reset");
      if (data.reset_token) setResetToken(data.reset_token);
      setAuthMode(data.reset_token ? "reset" : "forgot-sent");
    } catch (authError) {
      setError(formatAuthError(authError, apiBase));
    } finally {
      setLoading(false);
    }
  };

  const completePasswordReset = async (event) => {
    event.preventDefault();
    setError("");
    if (newPassword !== confirmPassword) {
      setError("New passwords do not match.");
      return;
    }
    if (newPassword.length < 6) {
      setError("Use at least 6 characters.");
      return;
    }
    setLoading(true);
    try {
      if (firebaseEnabled) {
        await firebaseConfirmPasswordReset(resetToken, newPassword);
        setAuthMode("account");
        setMode("login");
        setNewPassword("");
        setConfirmPassword("");
        setResetToken("");
        setError("Password updated. Sign in with your new password.");
        window.history.replaceState({}, "", window.location.pathname);
        trackFirebaseEvent("password_reset_completed");
        return;
      }
      const response = await fetch(`${apiBase}/auth/reset-password`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: resetToken, password: newPassword }),
      });
      const data = await parseJsonSafe(response);
      if (!response.ok) throw new Error(data.detail || "Could not reset password");
      setPassword("");
      setNewPassword("");
      setResetToken("");
      setAuthMode("account");
      setMode("login");
      setError("");
      setResetToken("");
      setLoading(false);
      setError("Password updated. Sign in with your new password.");
      return;
    } catch (authError) {
      setError(formatAuthError(authError, apiBase));
    } finally {
      setLoading(false);
    }
  };

  const submit = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      if (firebaseEnabled) {
        const firebaseUser = mode === "login"
          ? await firebaseLogin(email, password)
          : await firebaseRegister(name, email, password);
        const idToken = await firebaseUser.getIdToken(true);
        const response = await fetch(`${apiBase}/auth/firebase/session`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({ id_token: idToken }),
        });
        const data = await parseJsonSafe(response);
        if (!response.ok) throw new Error(data.detail || "Could not verify Firebase session");
        onAuthenticated(data.session_token, data.user);
        trackFirebaseEvent(mode === "register" ? "sign_up" : "login");
        return;
      }
      const endpoint = mode === "login" ? "login" : "register";
      const body = mode === "login"
        ? { email, password }
        : { name, email, password };
      const response = await fetch(`${apiBase}/auth/${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify(body),
      });
      const data = await parseJsonSafe(response);
      if (!response.ok) throw new Error(data.detail || "Authentication failed");
      onAuthenticated(data.session_token, data.user);
    } catch (authError) {
      setError(formatAuthError(authError, apiBase));
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="auth-page">
      <div className="auth-visual">
        <div className="auth-visual-copy">
          <span>PRIVATE AI WORKSPACE</span>
          <h1>Your conversations.<br />Only yours.</h1>
          <p>Secure access with isolated chat history and personal memory.</p>
        </div>
      </div>
      <section className="auth-panel" aria-label={mode === "login" ? "Sign in" : "Create account"}>
        <div className="auth-card">
          <div className="auth-orb"><Orb /></div>
          <div className="auth-mobile-brand">
            <span className="auth-mobile-mark"><span /></span>
            <strong>KAIZEN AI</strong>
          </div>
          <p className="auth-kicker">{mode === "login" ? "Welcome back" : "Start securely"}</p>
          <h2>{mode === "login" ? "Sign in to KAIZEN" : "Create your account"}</h2>
          <p className="auth-subtitle">{mode === "login" ? "Continue to your private workspace." : "Set up a private account for your conversations."}</p>

          {error && <div className="auth-error" role="alert">{error}</div>}

          {authMode === "account" ? (
            <>
              <form onSubmit={submit} className="auth-form">
                {mode === "register" && (
                  <label>
                    <span>Name</span>
                    <div className="auth-input"><User size={16} /><input value={name} onChange={(event) => setName(event.target.value)} placeholder="Your name" autoComplete="name" required /></div>
                  </label>
                )}
                <label>
                  <span>Email</span>
                  <div className="auth-input"><Mail size={16} /><input type="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@example.com" autoComplete="email" required /></div>
                </label>
                <label>
                  <span>Password</span>
                  <div className="auth-input"><LockKeyhole size={16} /><input type={showPassword ? "text" : "password"} value={password} onChange={(event) => setPassword(event.target.value)} placeholder={mode === "login" ? "Enter your password" : "Minimum 8 characters"} autoComplete={mode === "login" ? "current-password" : "new-password"} required /><button type="button" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? "Hide password" : "Show password"}>{showPassword ? <EyeOff size={16} /> : <Eye size={16} />}</button></div>
                </label>
                {mode === "login" && (
                  <button className="forgot-password-link" type="button" onClick={() => { setAuthMode("forgot"); setError(""); }}>Forgot password?</button>
                )}
                <button className="auth-submit" type="submit" disabled={loading}>
                  <span>{loading ? "Please wait..." : mode === "login" ? "Sign in" : "Create account"}</span>
                  <ArrowRight size={17} />
                </button>
              </form>

              {mode === "login" && (firebaseEnabled || googleConfigured) && (
                <>
                  <div className="auth-divider"><span>or</span></div>
                  <button className="google-auth-button" type="button" onClick={async () => {
                    setError("");
                    setLoading(true);
                    try {
                      if (firebaseEnabled) {
                        const firebaseUser = await firebaseGoogleLogin();
                        const idToken = await firebaseUser.getIdToken(true);
                        const response = await fetch(`${apiBase}/auth/firebase/session`, {
                          method: "POST",
                          headers: { "Content-Type": "application/json" },
                          credentials: "include",
                          body: JSON.stringify({ id_token: idToken }),
                        });
                        const data = await parseJsonSafe(response);
                        if (!response.ok) throw new Error(data.detail || "Could not verify Firebase Google login");
                        onAuthenticated(data.session_token, data.user);
                        trackFirebaseEvent("google_login");
                      } else {
                        window.location.assign(`${apiBase}/auth/google/start`);
                      }
                    } catch (googleError) {
                      setError(formatAuthError(googleError, apiBase));
                    } finally {
                      setLoading(false);
                    }
                  }}>
                    <span className="google-g">G</span>
                    Continue with Google
                  </button>
                </>
              )}

              <button className="auth-switch" type="button" onClick={() => { setMode((value) => value === "login" ? "register" : "login"); setError(""); }}>
                {mode === "login" ? "New to KAIZEN? Create an account" : "Already have an account? Sign in"}
              </button>
            </>
          ) : authMode === "forgot" ? (
            <form onSubmit={requestPasswordReset} className="auth-form">
              <label>
                <span>Account email</span>
                <div className="auth-input"><Mail size={16} /><input type="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@example.com" autoComplete="email" required /></div>
              </label>
              <button className="auth-submit" type="submit" disabled={loading}>
                <span>{loading ? "Please wait..." : "Send reset instructions"}</span>
                <ArrowRight size={17} />
              </button>
              <button className="auth-switch" type="button" onClick={() => { setAuthMode("account"); setError(""); }}>Back to sign in</button>
            </form>
          ) : authMode === "reset" || authMode === "reset-link" ? (
            <form onSubmit={completePasswordReset} className="auth-form">
              {authMode === "reset" && (
                <label>
                  <span>Reset token</span>
                  <div className="auth-input"><LockKeyhole size={16} /><input value={resetToken} onChange={(event) => setResetToken(event.target.value)} placeholder="Paste reset token" required /></div>
                </label>
              )}
              <label>
                <span>New password</span>
                <div className="auth-input"><LockKeyhole size={16} /><input type="password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} placeholder="Minimum 8 characters" autoComplete="new-password" required /></div>
              </label>
              <label>
                <span>Confirm password</span>
                <div className="auth-input"><LockKeyhole size={16} /><input type="password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} placeholder="Re-enter password" autoComplete="new-password" required /></div>
              </label>
              <button className="auth-submit" type="submit" disabled={loading}>
                <span>{loading ? "Please wait..." : "Update password"}</span>
                <ArrowRight size={17} />
              </button>
              <button className="auth-switch" type="button" onClick={() => { setAuthMode("account"); setError(""); }}>Back to sign in</button>
            </form>
          ) : (
            <div className="auth-reset-sent">
              <p>If an account exists for this email, reset instructions have been requested.</p>
              <button className="auth-switch" type="button" onClick={() => { setAuthMode("reset"); setError(""); }}>Enter reset token</button>
              <button className="auth-switch" type="button" onClick={() => { setAuthMode("account"); setError(""); }}>Back to sign in</button>
            </div>
          )}
        </div>
      </section>
    </main>
  );
}

export default AuthScreen;
