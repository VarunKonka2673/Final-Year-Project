import React, { createContext, useContext, useState, useEffect } from 'react';
import { API_BASE } from '../config';
import { 
  auth, 
  googleProvider, 
  signInWithPopup, 
  signInWithEmailAndPassword, 
  createUserWithEmailAndPassword, 
  signOut, 
  onAuthStateChanged,
  updateProfile 
} from '../firebase';

export const DEFAULT_ADMIN_EMAIL = 'varunkonka2673@gmail.com';
export const DEFAULT_ADMIN_PASSWORD = 'Admin@123';
export const ADMIN_EMAIL = DEFAULT_ADMIN_EMAIL;

const AuthContext = createContext({
  currentUser: null,
  isAdmin: false,
  role: 'guest',
  loading: true,
  adminsList: [],
  loginWithGoogle: async () => {},
  loginWithEmail: async () => {},
  registerWithEmail: async () => {},
  logout: async () => {},
  fetchAdmins: async () => {},
  addAdmin: async () => {},
  removeAdmin: async () => {},
  deleteUser: async () => {},
  verifyFirebaseAuthUser: async () => false
});

export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }) {
  const [currentUser, setCurrentUser] = useState(() => {
    try {
      const saved = localStorage.getItem('sg_auth_user');
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });

  const [adminsList, setAdminsList] = useState([]);
  const [loading, setLoading] = useState(true);

  // Check if current user has Admin role
  const isAdmin = Boolean(
    currentUser?.role === 'admin' ||
    (currentUser?.email && (
      currentUser.email.trim().toLowerCase() === DEFAULT_ADMIN_EMAIL.toLowerCase() ||
      adminsList.some(a => a.email?.toLowerCase() === currentUser.email.trim().toLowerCase())
    ))
  );

  const role = currentUser ? (isAdmin ? 'admin' : 'user') : 'guest';

  // Load admins list from backend
  const fetchAdmins = async () => {
    if (!currentUser?.email) return;
    try {
      const res = await fetch(`${API_BASE}/api/auth/admins?user_email=${encodeURIComponent(currentUser.email)}`);
      if (res.ok) {
        const data = await res.json();
        setAdminsList(data.admins || []);
      }
    } catch (err) {
      console.warn("Could not fetch admin roster:", err);
    }
  };

  useEffect(() => {
    if (isAdmin) {
      fetchAdmins();
    }
  }, [currentUser?.email, isAdmin]);

  // ---------------------------------------------------------------------------
  // Session Lifecycle & Refresh Guard:
  // Whenever the page reloads or refreshes, verify with Firebase Auth & Database!
  // If the user has been deleted from Firebase Auth or Database, revoke session!
  // ---------------------------------------------------------------------------
  useEffect(() => {
    setLoading(true);

    const unsubscribe = onAuthStateChanged(auth, async (fbUser) => {
      if (fbUser) {
        try {
          // 1. Force Firebase Auth server check to ensure account was NOT deleted
          await fbUser.reload();

          const cleanEmail = fbUser.email?.trim().toLowerCase();

          // 2. Check if account is still active in relational database
          let dbUser = null;
          try {
            const dbCheck = await fetch(`${API_BASE}/api/auth/verify-user?email=${encodeURIComponent(cleanEmail || '')}`);
            if (dbCheck.ok) {
              const dbData = await dbCheck.json();
              if (dbData.exists) {
                dbUser = dbData.user;
              } else {
                // User has been deleted from the database
                console.warn("User verified in Firebase Auth but deleted from database. Logging out.");
                await signOut(auth);
                setCurrentUser(null);
                localStorage.removeItem('sg_auth_user');
                setLoading(false);
                return;
              }
            }
          } catch (dbErr) {
            console.warn("Backend database verify network check warning:", dbErr);
          }

          const isMaster = cleanEmail === DEFAULT_ADMIN_EMAIL.toLowerCase();
          const finalRole = isMaster ? 'admin' : (dbUser?.role || 'user');

          const userData = {
            uid: fbUser.uid,
            email: fbUser.email,
            displayName: fbUser.displayName || dbUser?.display_name || cleanEmail?.split('@')[0],
            photoURL: fbUser.photoURL || null,
            role: finalRole
          };

          setCurrentUser(userData);
          localStorage.setItem('sg_auth_user', JSON.stringify(userData));
        } catch (err) {
          // fbUser.reload() failed: account was deleted in Firebase Auth Console
          console.warn("User account is not found in Firebase Auth or was deleted:", err);
          await signOut(auth);
          setCurrentUser(null);
          localStorage.removeItem('sg_auth_user');
        }
      } else {
        // No active Firebase Auth user session
        setCurrentUser(null);
        localStorage.removeItem('sg_auth_user');
      }
      setLoading(false);
    });

    return () => unsubscribe();
  }, []);

  // ---------------------------------------------------------------------------
  // On-Demand Service Request Guard:
  // Before requesting any service (scans, batch, retrain, feedback, history, etc.),
  // verifies whether the user is actively in Firebase Auth and Database!
  // ---------------------------------------------------------------------------
  const verifyFirebaseAuthUser = async () => {
    const fbUser = auth.currentUser;
    if (!fbUser) {
      console.warn("Service request blocked: No active Firebase Auth user.");
      await logout();
      alert("Session expired or user not found in Firebase Auth. Please log in again.");
      return false;
    }

    try {
      // 1. Force server round-trip to Firebase Auth
      await fbUser.reload();
    } catch (err) {
      console.warn("Service request blocked: Firebase Auth verification failed (account deleted):", err);
      await logout();
      alert("Access Denied: Your account no longer exists in Firebase Auth or has been removed.");
      return false;
    }

    // 2. Verify with database
    try {
      if (fbUser.email) {
        const cleanEmail = fbUser.email.trim().toLowerCase();
        const res = await fetch(`${API_BASE}/api/auth/verify-user?email=${encodeURIComponent(cleanEmail)}`);
        if (res.ok) {
          const data = await res.json();
          if (!data.exists) {
            console.warn("Service request blocked: User deleted from database.");
            await logout();
            alert("Access Denied: Your account has been deleted from the database.");
            return false;
          }
        }
      }
    } catch (dbErr) {
      console.warn("Database user check warning:", dbErr);
    }

    return true;
  };

  // ---------------------------------------------------------------------------
  // 1. Login with Email & Password
  // Checks Firebase Auth FIRST; if user is not in Firebase Auth or deleted, deny!
  // Also validates against database!
  // ---------------------------------------------------------------------------
  const loginWithEmail = async (email, password) => {
    const cleanEmail = email.trim().toLowerCase();
    const isMasterAdmin = cleanEmail === DEFAULT_ADMIN_EMAIL.toLowerCase() && password === DEFAULT_ADMIN_PASSWORD;

    // 1. Authenticate with Firebase Auth first
    let fbUser;
    try {
      const fbRes = await signInWithEmailAndPassword(auth, cleanEmail, password);
      fbUser = fbRes.user;
    } catch (fbErr) {
      if (isMasterAdmin) {
        // Auto-provision default master admin into Firebase Auth if missing
        try {
          const fbCreate = await createUserWithEmailAndPassword(auth, cleanEmail, password);
          fbUser = fbCreate.user;
          await updateProfile(fbUser, { displayName: 'Varun Konka (Admin)' });
        } catch {
          // If already registered or creation failed
        }
      } else {
        if (fbErr.code === 'auth/user-not-found' || fbErr.code === 'auth/invalid-credential') {
          throw new Error('This account does not exist in Firebase Authentication or has been deleted. Please register first.');
        }
        throw new Error(fbErr.message || 'Firebase Authentication failed.');
      }
    }

    // 2. Authenticate with backend relational database
    try {
      const res = await fetch(`${API_BASE}/api/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cleanEmail, password: password })
      });

      if (res.ok) {
        const data = await res.json();
        const userData = {
          uid: fbUser?.uid || data.user.uid,
          email: cleanEmail,
          displayName: data.user.displayName || fbUser?.displayName || cleanEmail.split('@')[0],
          role: data.user.role
        };
        setCurrentUser(userData);
        localStorage.setItem('sg_auth_user', JSON.stringify(userData));
        return { success: true, user: userData };
      } else {
        // Deleted from database
        await signOut(auth);
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || 'User account not found in database or has been deleted.');
      }
    } catch (apiErr) {
      await signOut(auth);
      throw apiErr;
    }
  };

  // ---------------------------------------------------------------------------
  // 2. Register Normal User with Email & Password
  // Creates account in Firebase Auth AND persists to database
  // ---------------------------------------------------------------------------
  const registerWithEmail = async (email, password, displayName = '') => {
    const cleanEmail = email.trim().toLowerCase();

    if (cleanEmail === DEFAULT_ADMIN_EMAIL.toLowerCase()) {
      throw new Error(`The default administrator account already exists. Please sign in with the Admin password.`);
    }

    // 1. Create in Firebase Auth
    let fbUser;
    try {
      const fbRes = await createUserWithEmailAndPassword(auth, cleanEmail, password);
      fbUser = fbRes.user;
      if (displayName) {
        await updateProfile(fbUser, { displayName });
      }
    } catch (fbErr) {
      if (fbErr.code === 'auth/email-already-in-use') {
        throw new Error('This email is already registered in Firebase Auth. Please sign in instead.');
      }
      throw new Error(fbErr.message || 'Firebase Auth registration failed.');
    }

    // 2. Persist in backend relational database
    try {
      const res = await fetch(`${API_BASE}/api/auth/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email: cleanEmail,
          password: password,
          display_name: displayName || cleanEmail.split('@')[0]
        })
      });

      if (!res.ok) {
        // Rollback Firebase user if database registration fails
        try { await fbUser.delete(); } catch {}
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || 'Registration failed in database.');
      }

      const data = await res.json();
      const userData = {
        uid: fbUser.uid,
        email: cleanEmail,
        displayName: displayName || cleanEmail.split('@')[0],
        role: data.user.role || 'user'
      };

      setCurrentUser(userData);
      localStorage.setItem('sg_auth_user', JSON.stringify(userData));
      return { success: true, user: userData };
    } catch (err) {
      throw err;
    }
  };

  // ---------------------------------------------------------------------------
  // 3. Login with Google
  // Authenticates with Firebase Auth & syncs with database
  // ---------------------------------------------------------------------------
  const loginWithGoogle = async () => {
    try {
      const result = await signInWithPopup(auth, googleProvider);
      const user = result.user;
      const cleanEmail = user.email.trim().toLowerCase();

      let finalRole = (cleanEmail === DEFAULT_ADMIN_EMAIL.toLowerCase()) ? 'admin' : 'user';

      try {
        const res = await fetch(`${API_BASE}/api/auth/google`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            email: cleanEmail,
            displayName: user.displayName || cleanEmail.split('@')[0],
            uid: user.uid,
            photoURL: user.photoURL || null
          })
        });
        if (res.ok) {
          const data = await res.json();
          finalRole = data.user.role;
        } else {
          await signOut(auth);
          throw new Error('Database authentication rejected Google account.');
        }
      } catch (err) {
        console.warn("Backend Google auth sync fallback:", err);
      }

      const userData = {
        uid: user.uid,
        email: user.email,
        displayName: user.displayName || user.email.split('@')[0],
        photoURL: user.photoURL || null,
        role: finalRole
      };

      setCurrentUser(userData);
      localStorage.setItem('sg_auth_user', JSON.stringify(userData));
      return { success: true, user: userData };
    } catch (error) {
      console.error('Google Sign-In error:', error);
      throw error;
    }
  };

  // ---------------------------------------------------------------------------
  // 4. Admin Action: Add Another Admin
  // ---------------------------------------------------------------------------
  const addAdmin = async (newAdminEmail) => {
    if (!isAdmin) {
      throw new Error("Only an existing Administrator can appoint other Admins.");
    }
    const cleanEmail = newAdminEmail.trim().toLowerCase();
    const res = await fetch(`${API_BASE}/api/auth/admins/add`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        admin_email: cleanEmail,
        requestor_email: currentUser.email
      })
    });

    if (!res.ok) {
      const errJson = await res.json().catch(() => ({}));
      throw new Error(errJson.detail || 'Failed to grant admin privileges.');
    }

    const data = await res.json();
    setAdminsList(data.admins || []);
    return data;
  };

  // ---------------------------------------------------------------------------
  // 5. Admin Action: Remove An Appointed Admin
  // ---------------------------------------------------------------------------
  const removeAdmin = async (adminEmailToRemove) => {
    if (!isAdmin) {
      throw new Error("Only an existing Administrator can revoke Admin rights.");
    }
    const cleanEmail = adminEmailToRemove.trim().toLowerCase();
    if (cleanEmail === DEFAULT_ADMIN_EMAIL.toLowerCase()) {
      throw new Error("The default master admin cannot be removed.");
    }

    const res = await fetch(
      `${API_BASE}/api/auth/admins/remove?admin_email=${encodeURIComponent(cleanEmail)}&requestor_email=${encodeURIComponent(currentUser.email)}`, 
      { method: 'DELETE' }
    );

    if (!res.ok) {
      const errJson = await res.json().catch(() => ({}));
      throw new Error(errJson.detail || 'Failed to revoke admin privileges.');
    }

    const data = await res.json();
    setAdminsList(data.admins || []);
    return data;
  };

  // ---------------------------------------------------------------------------
  // 6. Admin Action: Delete a User from Database
  // ---------------------------------------------------------------------------
  const deleteUser = async (userEmailToDelete) => {
    if (!isAdmin) {
      throw new Error("Only an administrator can delete user accounts.");
    }
    const cleanEmail = userEmailToDelete.trim().toLowerCase();
    if (cleanEmail === DEFAULT_ADMIN_EMAIL.toLowerCase()) {
      throw new Error("The default master admin cannot be deleted.");
    }

    const res = await fetch(
      `${API_BASE}/api/auth/users/delete?user_email=${encodeURIComponent(cleanEmail)}&requestor_email=${encodeURIComponent(currentUser.email)}`,
      { method: 'DELETE' }
    );

    if (!res.ok) {
      const errJson = await res.json().catch(() => ({}));
      throw new Error(errJson.detail || 'Failed to delete user from database.');
    }

    return await res.json();
  };

  // ---------------------------------------------------------------------------
  // 7. Sign Out
  // ---------------------------------------------------------------------------
  const logout = async () => {
    try {
      await signOut(auth);
    } catch (err) {
      console.warn('Sign out warning:', err);
    }
    setCurrentUser(null);
    localStorage.removeItem('sg_auth_user');
  };

  const value = {
    currentUser,
    isAdmin,
    role,
    loading,
    adminsList,
    loginWithGoogle,
    loginWithEmail,
    registerWithEmail,
    logout,
    fetchAdmins,
    addAdmin,
    removeAdmin,
    deleteUser,
    verifyFirebaseAuthUser
  };

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}
