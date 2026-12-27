import { BrowserRouter as Router, Routes, Route, useLocation, Link } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { Home } from './pages/Home';
import { Predict } from './pages/Predict';
import { Dashboard } from './pages/Dashboard';
import { About } from './pages/About';
import { PrivacyPolicy } from './pages/PrivacyPolicy';
import { TermsOfService } from './pages/TermsOfService';
import { License } from './pages/License';
import { Contact } from './pages/Contact';
import { Navbar } from './components/layout/Navbar';
import { Footer } from './components/layout/Footer';
import { AnimatedBackground } from './components/layout/AnimatedBackground';
import { GlassCard } from './components/ui/GlassCard';
import { ErrorBoundary } from './components/ui/ErrorBoundary';

import { ProtectedRoute } from './components/auth/ProtectedRoute';
import { AuthProvider } from './context/AuthContext';
import { Login } from './pages/Login';
import { Profile } from './pages/Profile';

function AnimatedRoutes() {
  const location = useLocation();

  return (
    <AnimatePresence mode="wait" initial={false}>
      <Routes location={location} key={location.pathname}>
        <Route 
          path="/" 
          element={
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
              <Home />
            </motion.div>
          } 
        />
        <Route 
          path="/login" 
          element={
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
              <Login />
            </motion.div>
          } 
        />
        <Route 
          path="/about" 
          element={
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
              <About />
            </motion.div>
          } 
        />
        <Route 
          path="/predict" 
          element={
            <ProtectedRoute>
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
                <Predict />
              </motion.div>
            </ProtectedRoute>
          } 
        />
        <Route 
          path="/dashboard" 
          element={
            <ProtectedRoute>
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
                <Dashboard />
              </motion.div>
            </ProtectedRoute>
          } 
        />
        <Route 
          path="/profile" 
          element={
            <ProtectedRoute>
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
                <Profile />
              </motion.div>
            </ProtectedRoute>
          } 
        />
        <Route 
          path="/privacy" 
          element={
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
              <PrivacyPolicy />
            </motion.div>
          } 
        />
        <Route 
          path="/terms" 
          element={
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
              <TermsOfService />
            </motion.div>
          } 
        />
        <Route 
          path="/license" 
          element={
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
              <License />
            </motion.div>
          } 
        />
        <Route 
          path="/contact" 
          element={
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
              <Contact />
            </motion.div>
          } 
        />
        <Route
          path="*"
          element={
            <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
              <div className="relative min-h-screen flex flex-col bg-[#05070d]">
                <AnimatedBackground />
                <Navbar />
                <main className="flex-1 relative z-10 flex items-center justify-center px-6 py-20">
                  <GlassCard className="max-w-md w-full p-8 text-center">
                    <div className="font-mono text-xs tracking-[0.16em] text-primary-bright uppercase mb-3">
                      Trajectory Not Found · 404
                    </div>
                    <h1 className="text-3xl font-bold text-[#eef3ff] mb-3">
                      Signal Lost in Deep Space
                    </h1>
                    <p className="text-sm text-text-secondary mb-7 leading-relaxed">
                      The telemetry route you requested does not exist or has drifted out of orbit.
                    </p>
                    <Link
                      to="/"
                      className="inline-flex items-center justify-center px-6 py-3 rounded-full bg-gradient-to-r from-[rgba(90,200,250,0.22)] to-[rgba(163,230,53,0.18)] border border-[rgba(150,190,255,0.35)] text-sm font-semibold text-[#eef3ff] hover:border-primary transition-colors"
                    >
                      Return to Mission Control
                    </Link>
                  </GlassCard>
                </main>
                <Footer />
              </div>
            </motion.div>
          }
        />
      </Routes>
    </AnimatePresence>
  );
}

import { Toaster } from 'sonner';

function App() {
  return (
    <ErrorBoundary>
      <AuthProvider>
        <Router>
          <Toaster 
            position="top-right" 
            duration={4000}
            closeButton
            toastOptions={{
              style: {
                background: 'rgba(238, 242, 246, 0.85)',
                backdropFilter: 'blur(12px)',
                border: '1px solid rgba(255, 255, 255, 0.5)',
                color: '#0f172a',
                boxShadow: '0 8px 32px rgba(0,0,0,0.2), inset 0 0 0 1px rgba(255,255,255,0.2)',
              },
              classNames: {
                toast: 'group !rounded-xl !p-4 !pr-10',
                title: '!text-[14px] !font-bold',
                description: '!text-[#475569] !text-[13px]',
                closeButton: '!absolute !left-auto !right-1.5 !top-1.5 !bg-transparent !border-none !text-[#64748b] hover:!bg-[rgba(0,0,0,0.06)] hover:!text-[#0f172a] !transition-all !w-7 !h-7 flex items-center justify-center !rounded-md',
              },
            }}
          />
          <AnimatedRoutes />
        </Router>
      </AuthProvider>
    </ErrorBoundary>
  );
}

export default App;
