import React, { useState } from 'react';
import { Navbar } from './components/Navbar';
import { StatusCard } from './components/StatusCard';
import { CustomerPortalPlaceholder } from './customer/CustomerPortalPlaceholder';
import { DeveloperPortalPlaceholder } from './developer/DeveloperPortalPlaceholder';
import { useHealth } from './hooks/useHealth';
import { Layers, ShieldCheck, Database, Zap, Lock } from 'lucide-react';

export default function App() {
  const [activeTab, setActiveTab] = useState('overview');
  const { data: health, loading, error, refetch } = useHealth();

  return (
    <div style={{ minHeight: '100vh', display: 'flex', flexDirection: 'column' }}>
      <Navbar
        activeTab={activeTab}
        onTabChange={setActiveTab}
        backendOnline={!error && health?.status === 'ok'}
      />

      <main className="container" style={{ flexGrow: 1 }}>
        {/* Connection Status Card */}
        <StatusCard
          health={health}
          loading={loading}
          error={error}
          onRefetch={refetch}
        />

        {/* Tab Content */}
        {activeTab === 'overview' && (
          <div>
            <div style={{ marginBottom: '2rem' }}>
              <h2 style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--text-main)', marginBottom: '0.5rem' }}>
                HarvestHub New Dashboard — Development Foundation
              </h2>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.95rem' }}>
                Segment 1 established an isolated frontend and FastAPI backend structure. Legacy operations on port 8000 continue undisturbed.
              </p>
            </div>

            {/* Architecture Grid */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: '1.25rem', marginBottom: '2rem' }}>
              {/* Dual-Sided Structure */}
              <div className="card">
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.75rem' }}>
                  <Layers size={20} color="var(--primary)" />
                  <h3 style={{ fontSize: '1rem', fontWeight: 700 }}>Dual-Sided Architecture</h3>
                </div>
                <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', lineHeight: 1.5 }}>
                  Separated into <code>src/customer/</code> (farmer wholesale rates, alerts) and <code>src/developer/</code> (telemetry, security audits, RBAC).
                </p>
              </div>

              {/* Security Boundary */}
              <div className="card">
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.75rem' }}>
                  <Lock size={20} color="var(--accent-blue)" />
                  <h3 style={{ fontSize: '1rem', fontWeight: 700 }}>Zero Credentials in Client</h3>
                </div>
                <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', lineHeight: 1.5 }}>
                  The frontend has zero direct connection to MongoDB or Redis. Firebase Admin credentials remain strictly server-side.
                </p>
              </div>

              {/* Non-Conflicting Ports */}
              <div className="card">
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.75rem' }}>
                  <Zap size={20} color="var(--accent-amber)" />
                  <h3 style={{ fontSize: '1rem', fontWeight: 700 }}>Isolated Port Matrix</h3>
                </div>
                <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', lineHeight: 1.5 }}>
                  Legacy Server: <strong>Port 8000</strong><br />
                  New Backend: <strong>Port 8001</strong><br />
                  New Frontend: <strong>Port 5173</strong>
                </p>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'customer' && <CustomerPortalPlaceholder />}
        {activeTab === 'developer' && <DeveloperPortalPlaceholder />}
      </main>

      <footer style={{
        borderTop: '1px solid var(--border-subtle)',
        background: '#ffffff',
        padding: '1.5rem',
        textAlign: 'center',
        fontSize: '0.8rem',
        color: 'var(--text-muted)'
      }}>
        © 2026 HarvestHub New Dashboard. Segment 1 Foundation Complete. Completely isolated from production scraper & database.
      </footer>
    </div>
  );
}
