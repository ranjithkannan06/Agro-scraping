import React, { createContext, useContext, useState } from 'react';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  // Placeholder state for future Firebase Auth + Redis Session integration
  const [user, setUser] = useState(null);
  const [role, setRole] = useState('guest'); // 'customer', 'farmer', 'developer', 'admin'

  return (
    <AuthContext.Provider value={{ user, role, setUser, setRole }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
