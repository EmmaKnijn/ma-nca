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

function sha256Fallback(data: Uint8Array): Uint8Array {
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);
  const H = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ]);
  const bitLen = data.length * 8;
  const paddedLen = Math.ceil((data.length + 9) / 64) * 64;
  const padded = new Uint8Array(paddedLen);
  padded.set(data);
  padded[data.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(paddedLen - 8, Math.floor(bitLen / 0x100000000), false);
  view.setUint32(paddedLen - 4, bitLen >>> 0, false);

  const W = new Uint32Array(64);
  const rotr = (x: number, n: number) => (x >>> n) | (x << (32 - n));
  for (let offset = 0; offset < paddedLen; offset += 64) {
    for (let i = 0; i < 16; i += 1) W[i] = view.getUint32(offset + i * 4, false);
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr(W[i - 15], 7) ^ rotr(W[i - 15], 18) ^ (W[i - 15] >>> 3);
      const s1 = rotr(W[i - 2], 17) ^ rotr(W[i - 2], 19) ^ (W[i - 2] >>> 10);
      W[i] = (W[i - 16] + s0 + W[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = H;
    for (let i = 0; i < 64; i += 1) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + S1 + ch + K[i] + W[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;
      h = g; g = f; f = e; e = (d + temp1) >>> 0;
      d = c; c = b; b = a; a = (temp1 + temp2) >>> 0;
    }
    H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0; H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0;
    H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0; H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
  }
  const out = new Uint8Array(32);
  const outView = new DataView(out.buffer);
  for (let i = 0; i < 8; i += 1) outView.setUint32(i * 4, H[i], false);
  return out;
}

async function sha256Challenge(verifier: string): Promise<string> {
  const data = new TextEncoder().encode(verifier);
  if (typeof crypto !== "undefined" && crypto.subtle) {
    const digest = await crypto.subtle.digest("SHA-256", data);
    return base64UrlEncode(new Uint8Array(digest));
  }
  return base64UrlEncode(sha256Fallback(data));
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
