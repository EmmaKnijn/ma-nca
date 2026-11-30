import type { RuntimeConfig } from "./types";

const STORAGE_TOKEN_KEY = "hr_portal_tokens";
const STORAGE_PKCE_KEY = "hr_portal_pkce";

export interface StoredTokens {
  access_token: string;
  refresh_token?: string;
  id_token?: string;
  expires_at: number;
}

interface PkceState {
  verifier: string;
  state: string;
}

function base64UrlEncode(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function randomString(byteLength = 32): string {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  return base64UrlEncode(bytes);
}

async function sha256Challenge(verifier: string): Promise<string> {
  const data = new TextEncoder().encode(verifier);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return base64UrlEncode(new Uint8Array(digest));
}

export async function loadRuntimeConfig(): Promise<RuntimeConfig> {
  const resp = await fetch("/config.json", { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(`Failed to load /config.json (HTTP ${resp.status})`);
  }
  return (await resp.json()) as RuntimeConfig;
}

function realmBase(cfg: RuntimeConfig): string {
  return `${cfg.keycloakUrl.replace(/\/$/, "")}/realms/${encodeURIComponent(cfg.keycloakRealm)}/protocol/openid-connect`;
}

export function getStoredTokens(): StoredTokens | null {
  const raw = sessionStorage.getItem(STORAGE_TOKEN_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as StoredTokens;
  } catch {
    sessionStorage.removeItem(STORAGE_TOKEN_KEY);
    return null;
  }
}

export function clearStoredTokens(): void {
  sessionStorage.removeItem(STORAGE_TOKEN_KEY);
  sessionStorage.removeItem(STORAGE_PKCE_KEY);
}

export async function startLogin(cfg: RuntimeConfig): Promise<void> {
  const verifier = randomString(48);
  const state = randomString(24);
  const challenge = await sha256Challenge(verifier);

  const pkce: PkceState = { verifier, state };
  sessionStorage.setItem(STORAGE_PKCE_KEY, JSON.stringify(pkce));

  const redirectUri = `${window.location.origin}/`;
  const params = new URLSearchParams({
    client_id: cfg.keycloakClientId,
    redirect_uri: redirectUri,
    response_type: "code",
    scope: "openid profile email",
    code_challenge: challenge,
    code_challenge_method: "S256",
    state,
  });

  window.location.assign(`${realmBase(cfg)}/auth?${params.toString()}`);
}

export async function completeLoginIfCallback(cfg: RuntimeConfig): Promise<StoredTokens | null> {
  const url = new URL(window.location.href);
  const code = url.searchParams.get("code");
  const returnedState = url.searchParams.get("state");
  const authError = url.searchParams.get("error");

  if (authError) {
    const desc = url.searchParams.get("error_description") ?? authError;
    window.history.replaceState({}, document.title, "/");
    throw new Error(`OIDC authentication failed: ${desc}`);
  }

  if (!code) {
    return getStoredTokens();
  }

  const rawPkce = sessionStorage.getItem(STORAGE_PKCE_KEY);
  sessionStorage.removeItem(STORAGE_PKCE_KEY);
  window.history.replaceState({}, document.title, "/");

  if (!rawPkce) {
    throw new Error("Missing PKCE session state. Please sign in again.");
  }

  const pkce = JSON.parse(rawPkce) as PkceState;
  if (!returnedState || returnedState !== pkce.state) {
    throw new Error("OIDC state mismatch. Please sign in again.");
  }

  const redirectUri = `${window.location.origin}/`;
  const body = new URLSearchParams({
    grant_type: "authorization_code",
    client_id: cfg.keycloakClientId,
    code,
    redirect_uri: redirectUri,
    code_verifier: pkce.verifier,
  });

  const resp = await fetch(`${realmBase(cfg)}/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body,
  });

  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(`Token exchange failed (HTTP ${resp.status}): ${text.slice(0, 160)}`);
  }

  const data = (await resp.json()) as {
    access_token: string;
    refresh_token?: string;
    id_token?: string;
    expires_in: number;
  };

  const stored: StoredTokens = {
    access_token: data.access_token,
    refresh_token: data.refresh_token,
    id_token: data.id_token,
    expires_at: Date.now() + (data.expires_in - 15) * 1000,
  };
  sessionStorage.setItem(STORAGE_TOKEN_KEY, JSON.stringify(stored));
  return stored;
}

export async function getValidAccessToken(cfg: RuntimeConfig): Promise<string | null> {
  const tokens = getStoredTokens();
  if (!tokens) return null;
  if (Date.now() < tokens.expires_at) {
    return tokens.access_token;
  }
  if (!tokens.refresh_token) {
    clearStoredTokens();
    return null;
  }

  const body = new URLSearchParams({
    grant_type: "refresh_token",
    client_id: cfg.keycloakClientId,
    refresh_token: tokens.refresh_token,
  });

  const resp = await fetch(`${realmBase(cfg)}/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body,
  });

  if (!resp.ok) {
    clearStoredTokens();
    return null;
  }

  const data = (await resp.json()) as {
    access_token: string;
    refresh_token?: string;
    id_token?: string;
    expires_in: number;
  };
  const updated: StoredTokens = {
    access_token: data.access_token,
    refresh_token: data.refresh_token ?? tokens.refresh_token,
    id_token: data.id_token ?? tokens.id_token,
    expires_at: Date.now() + (data.expires_in - 15) * 1000,
  };
  sessionStorage.setItem(STORAGE_TOKEN_KEY, JSON.stringify(updated));
  return updated.access_token;
}

export function logout(cfg: RuntimeConfig): void {
  const tokens = getStoredTokens();
  clearStoredTokens();
  const params = new URLSearchParams({
    client_id: cfg.keycloakClientId,
    post_logout_redirect_uri: `${window.location.origin}/`,
  });
  if (tokens?.id_token) {
    params.set("id_token_hint", tokens.id_token);
  }
  window.location.assign(`${realmBase(cfg)}/logout?${params.toString()}`);
}
