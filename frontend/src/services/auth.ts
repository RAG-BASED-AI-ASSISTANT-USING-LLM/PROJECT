/**
 * Dedicated authentication session and token storage manager.
 * Isolates client-side credential persistence so it can later be seamlessly
 * migrated to HttpOnly cookies or secure storage without touching components.
 */

import type { User } from '../types';

const AUTH_TOKEN_KEY = 'ktu_ai_auth_token';
const AUTH_USER_KEY = 'ktu_ai_user_data';

export const authStorage = {
  getToken(): string | null {
    try {
      return localStorage.getItem(AUTH_TOKEN_KEY);
    } catch {
      return null;
    }
  },

  setToken(token: string): void {
    try {
      localStorage.setItem(AUTH_TOKEN_KEY, token);
    } catch (e) {
      console.warn('Unable to persist auth token', e);
    }
  },

  getUser(): User | null {
    try {
      const data = localStorage.getItem(AUTH_USER_KEY);
      return data ? JSON.parse(data) : null;
    } catch {
      return null;
    }
  },

  setUser(user: User): void {
    try {
      // Store only safe public profile attributes (never passwords or sensitive keys)
      const safeUser: User = {
        id: user.id,
        username: user.username,
        email: user.email,
        role: user.role,
        is_active: user.is_active,
        branch: user.branch,
        active_semester: user.active_semester,
        created_at: user.created_at,
      };
      localStorage.setItem(AUTH_USER_KEY, JSON.stringify(safeUser));
    } catch (e) {
      console.warn('Unable to persist auth user', e);
    }
  },

  clearUser(): void {
    try {
      localStorage.removeItem(AUTH_USER_KEY);
    } catch (e) {
      console.warn('Unable to clear auth user', e);
    }
  },

  clearToken(): void {
    try {
      localStorage.removeItem(AUTH_TOKEN_KEY);
      localStorage.removeItem(AUTH_USER_KEY);
    } catch (e) {
      console.warn('Unable to clear auth token', e);
    }
  },

  isAuthenticated(): boolean {
    return Boolean(this.getToken());
  },
};
