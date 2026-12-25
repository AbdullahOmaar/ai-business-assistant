import { Injectable } from '@angular/core';
import type { FirebaseApp } from '@firebase/app';
import type { Auth, User } from '@firebase/auth';
import { AuthStateBroadcaster, observeAuthState } from './auth-state-observer';
import { validateRuntimeConfig, type RuntimeConfig } from './runtime-config';
import { initializeSentryMonitoring } from './sentry-monitoring';
export type { RuntimeConfig } from './runtime-config';

export interface AuthUserSnapshot { uid: string; email: string | null; }

type FirebaseModules = {
  app: typeof import('@firebase/app');
  auth: typeof import('@firebase/auth');
};

@Injectable({ providedIn: 'root' })
export class AuthService {
  private configPromise?: Promise<RuntimeConfig>;
  private firebaseModulesPromise?: Promise<FirebaseModules>;
  private auth: Auth | null = null;
  private authReady?: Promise<void>;
  private authStateUnsubscribe?: () => void;
  private user: User | null = null;
  private demoIdToken = '';
  private demoRefreshToken = '';
  private demoTokenExpiresAt = 0;
  private authStateKnown = false;
  private readonly authState = new AuthStateBroadcaster<AuthUserSnapshot>();

  getRuntimeConfig(): Promise<RuntimeConfig> {
    if (!this.configPromise) {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 30_000);
      this.configPromise = fetch('/runtime-config.json', { cache: 'no-store', signal: controller.signal })
        .then(async response => {
          if (!response.ok) throw new Error('Runtime configuration could not be loaded.');
          let payload: unknown;
          try {
            payload = await response.json();
          } catch {
            throw new Error('Runtime configuration is invalid.');
          }
          const config = validateRuntimeConfig(payload);
          // 3A-327: error monitoring starts from the validated public
          // config; it is fire-and-forget so it can never block or break
          // configuration loading, and it stays off without a DSN.
          void initializeSentryMonitoring(config).catch(() => undefined);
          return config;
        })
        .catch(error => {
          this.configPromise = undefined;
          if ((error as { name?: string } | null)?.name === 'AbortError') {
            throw new Error('Runtime configuration request timed out. Check your connection and retry.');
          }
          throw error;
        })
        .finally(() => clearTimeout(timeoutId));
    }
    return this.configPromise;
  }

  async isConfigured(): Promise<boolean> {
    try {
      const config = await this.getRuntimeConfig();
      return Boolean(
        config.firebase?.apiKey &&
        config.firebase?.authDomain &&
        config.firebase?.projectId &&
        config.firebase?.appId
      );
    } catch {
      return false;
    }
  }

  async initialize(): Promise<void> {
    const config = await this.getRuntimeConfig();
    if (!config.firebase?.apiKey || !config.firebase?.authDomain ||
        !config.firebase?.projectId || !config.firebase?.appId) {
      throw new Error('Firebase web-app settings are missing in runtime-config.json.');
    }
    const { app: firebaseApp, auth: firebaseAuth } = await this.loadFirebaseModules();
    if (!this.auth) {
      const appName = 'aba-web';
      const app: FirebaseApp = firebaseApp.getApps().some(item => item.name === appName)
        ? firebaseApp.getApp(appName)
        : firebaseApp.initializeApp(config.firebase, appName);
      this.auth = firebaseAuth.getAuth(app);
    }
    // Keep the Firebase observer alive so cross-tab sign-in/sign-out changes
    // update the cached user after the initial session check.
    if (!this.authReady) {
      this.authReady = observeAuthState<User>(
        (onUser, onError) => firebaseAuth.onAuthStateChanged(this.auth!, onUser, onError),
        user => { this.updateUser(user ?? null); },
        _error => {
          this.updateUser(null);
          this.authStateUnsubscribe = undefined;
          this.authReady = undefined;
        },
        unsubscribe => { this.authStateUnsubscribe = unsubscribe; }
      );
    }
    try {
      await this.authReady;
    } catch (error) {
      this.updateUser(null);
      this.authReady = undefined;
      this.authStateUnsubscribe?.();
      this.authStateUnsubscribe = undefined;
      throw error;
    }
  }

  async currentUser(): Promise<User | null> {
    await this.initialize();
    return this.user;
  }

  async signIn(email: string, password: string): Promise<User> {
    await this.initialize();
    this.clearDemoTokens();
    const { auth } = await this.loadFirebaseModules();
    const credential = await auth.signInWithEmailAndPassword(this.auth!, email.trim(), password);
    this.updateUser(credential.user);
    return credential.user;
  }

  async signInWithIdToken(idToken: string, refreshToken: string, expiresIn: number, uid: string, email: string): Promise<User> {
    if (!idToken.trim() || !refreshToken.trim() || !uid.trim() || !email.trim() ||
        !Number.isFinite(expiresIn) || expiresIn <= 0) {
      throw new Error('Demo sign-in returned an invalid identity session.');
    }
    await this.initialize();
    this.demoIdToken = idToken;
    this.demoRefreshToken = refreshToken;
    this.demoTokenExpiresAt = Date.now() + expiresIn * 1000;
    const user = { uid, email, getIdToken: async () => this.getDemoIdToken() } as unknown as User;
    this.updateUser(user);
    return user;
  }

  private clearDemoTokens(): void {
    this.demoIdToken = '';
    this.demoRefreshToken = '';
    this.demoTokenExpiresAt = 0;
  }

  private async getDemoIdToken(): Promise<string> {
    if (!this.demoIdToken || !this.demoRefreshToken) throw new Error('Demo session has expired. Sign in again.');
    if (this.demoTokenExpiresAt > Date.now() + 60_000) return this.demoIdToken;
    const config = await this.getRuntimeConfig();
    const body = new URLSearchParams({ grant_type: 'refresh_token', refresh_token: this.demoRefreshToken });
    const response = await fetch(
      'https://securetoken.googleapis.com/v1/token?key=' + encodeURIComponent(config.firebase.apiKey),
      { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body, cache: 'no-store' },
    );
    if (!response.ok) {
      this.clearDemoTokens();
      this.updateUser(null);
      throw new Error('Demo session has expired. Sign in again.');
    }
    const payload = await response.json() as { id_token?: unknown; refresh_token?: unknown; expires_in?: unknown };
    if (typeof payload.id_token !== 'string' || typeof payload.refresh_token !== 'string' ||
        !Number.isFinite(Number(payload.expires_in)) || Number(payload.expires_in) <= 0) {
      this.clearDemoTokens();
      this.updateUser(null);
      throw new Error('Demo session refresh returned an invalid response.');
    }
    this.demoIdToken = payload.id_token;
    this.demoRefreshToken = payload.refresh_token;
    this.demoTokenExpiresAt = Date.now() + Number(payload.expires_in) * 1000;
    return this.demoIdToken;
  }

  async signInWithCustomToken(customToken: string): Promise<User> {
    if (!customToken.trim()) throw new Error('Demo sign-in token is missing.');
    await this.initialize();
    const { auth } = await this.loadFirebaseModules();
    const credential = await auth.signInWithCustomToken(this.auth!, customToken);
    this.updateUser(credential.user);
    return credential.user;
  }

  async signUp(email: string, password: string): Promise<User> {
    await this.initialize();
    const { auth } = await this.loadFirebaseModules();
    const credential = await auth.createUserWithEmailAndPassword(this.auth!, email.trim(), password);
    this.updateUser(credential.user);
    return credential.user;
  }

  async idToken(): Promise<string> {
    await this.initialize();
    if (this.demoIdToken) return this.getDemoIdToken();
    if (!this.user) throw new Error('Sign in before accessing business data.');
    return await this.user.getIdToken();
  }

  async signOut(): Promise<void> {
    await this.initialize();
    this.clearDemoTokens();
    const { auth } = await this.loadFirebaseModules();
    await auth.signOut(this.auth!);
    this.updateUser(null);
  }

  subscribeToAuthState(listener: (user: AuthUserSnapshot | null) => void): () => void {
    return this.authState.subscribe(listener);
  }

  private loadFirebaseModules(): Promise<FirebaseModules> {
    if (!this.firebaseModulesPromise) {
      this.firebaseModulesPromise = Promise.all([
        import('@firebase/app'),
        import('@firebase/auth'),
      ]).then(([app, auth]) => ({ app, auth })).catch(error => {
        this.firebaseModulesPromise = undefined;
        throw error;
      });
    }
    return this.firebaseModulesPromise;
  }

  private updateUser(user: User | null): void {
    const changed = !this.authStateKnown ||
      this.user?.uid !== user?.uid ||
      (this.user?.email ?? null) !== (user?.email ?? null);
    this.user = user;
    this.authStateKnown = true;
    if (changed) {
      this.authState.publish(user ? { uid: user.uid, email: user.email } : null);
    }
  }
}
