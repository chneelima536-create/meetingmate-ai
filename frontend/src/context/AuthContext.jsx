import { useCallback, useEffect, useState } from 'react';
import { TOKEN_STORAGE_KEY } from '../services/api';
import {
  getSupportedLanguages,
  loginUser,
  logoutUser,
  registerUser,
} from '../services/authService';
import { getMyProfile } from '../services/userService';
import { FALLBACK_LANGUAGES } from '../utils/i18n';
import { AuthContext } from './contexts';

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [languages, setLanguages] = useState(FALLBACK_LANGUAGES);
  const [initializing, setInitializing] = useState(() => Boolean(localStorage.getItem(TOKEN_STORAGE_KEY)));

  useEffect(() => {
    let active = true;

    getSupportedLanguages()
      .then((list) => {
        if (active && Array.isArray(list) && list.length > 0) {
          setLanguages(list);
        }
      })
      .catch(() => {
        // Retain fallback language definitions if backend is temporarily unreachable
      });

    const token = localStorage.getItem(TOKEN_STORAGE_KEY);
    if (!token) {
      return () => {
        active = false;
      };
    }

    getMyProfile()
      .then((profile) => {
        if (active) {
          setUser(profile);
        }
      })
      .catch(() => {
        if (active) {
          localStorage.removeItem(TOKEN_STORAGE_KEY);
          setUser(null);
        }
      })
      .finally(() => {
        if (active) {
          setInitializing(false);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async (credentials) => {
    const data = await loginUser(credentials);
    localStorage.setItem(TOKEN_STORAGE_KEY, data.access_token);
    setUser(data.user);
    return data.user;
  }, []);

  const register = useCallback(async (payload) => {
    const data = await registerUser(payload);
    localStorage.setItem(TOKEN_STORAGE_KEY, data.access_token);
    setUser(data.user);
    return data.user;
  }, []);

  const logout = useCallback(async () => {
    try {
      if (localStorage.getItem(TOKEN_STORAGE_KEY)) {
        await logoutUser();
      }
    } catch {
      // Clear local session regardless of server revocation response
    } finally {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      setUser(null);
    }
  }, []);

  const refreshUser = useCallback(async () => {
    const profile = await getMyProfile();
    setUser(profile);
    return profile;
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        setUser,
        languages,
        initializing,
        isAuthenticated: Boolean(user),
        login,
        register,
        logout,
        refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}
