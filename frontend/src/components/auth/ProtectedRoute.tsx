import React, { useEffect } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { savePostLoginRedirect, useAuth } from '@/context/AuthContext';
import { Loader2 } from 'lucide-react';

export const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user, loading } = useAuth();
  const location = useLocation();
  const intendedPath = `${location.pathname}${location.search}`;

  useEffect(() => {
    if (!loading && !user) {
      savePostLoginRedirect(intendedPath);
    }
  }, [loading, user, intendedPath]);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#05070d]">
        <Loader2 className="w-8 h-8 animate-spin text-slate-400" />
      </div>
    );
  }

  if (!user) {
    savePostLoginRedirect(intendedPath);
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return <>{children}</>;
};
