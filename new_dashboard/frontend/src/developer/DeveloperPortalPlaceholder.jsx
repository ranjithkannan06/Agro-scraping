import React from 'react';
import { Terminal, ShieldAlert, Cpu, Key } from 'lucide-react';

export function DeveloperPortalPlaceholder() {
  return (
    <div className="card" style={{ padding: '2rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '1rem' }}>
        <Terminal size={24} color="var(--accent-blue)" />
        <h2 style={{ fontSize: '1.25rem', fontWeight: 800 }}>Developer / Admin Portal Foundation</h2>
        <span className="badge badge-info">Prepared For Segment 2+</span>
      </div>

      <p style={{ fontSize: '0.9rem', color: 'var(--text-muted)', marginBottom: '1.5rem', lineHeight: 1.6 }}>
        This module structure is prepared for system administration, service telemetry, rate verification, and user access control. In future segments, operators can review live scrapers, inspect Redis session health, and audit rate calculations.
      </p>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem' }}>
        <div style={{ padding: '1.25rem', borderRadius: '0.75rem', border: '1px solid var(--border-subtle)', background: 'var(--bg-app)' }}>
          <Cpu size={20} color="var(--accent-blue)" style={{ marginBottom: '0.5rem' }} />
          <h3 style={{ fontSize: '0.95rem', fontWeight: 700, marginBottom: '0.25rem' }}>Service Telemetry</h3>
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Real-time endpoint latency, error rates, and connection pool analytics.</p>
        </div>

        <div style={{ padding: '1.25rem', borderRadius: '0.75rem', border: '1px solid var(--border-subtle)', background: 'var(--bg-app)' }}>
          <ShieldAlert size={20} color="var(--status-err)" style={{ marginBottom: '0.5rem' }} />
          <h3 style={{ fontSize: '0.95rem', fontWeight: 700, marginBottom: '0.25rem' }}>Security & Audit Log</h3>
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Session revocation, rate-limit bans, and Firebase token audits.</p>
        </div>

        <div style={{ padding: '1.25rem', borderRadius: '0.75rem', border: '1px solid var(--border-subtle)', background: 'var(--bg-app)' }}>
          <Key size={20} color="var(--accent-amber)" style={{ marginBottom: '0.5rem' }} />
          <h3 style={{ fontSize: '0.95rem', fontWeight: 700, marginBottom: '0.25rem' }}>Access Control (RBAC)</h3>
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Role-based permissions (Farmer, Trader, Developer, SuperAdmin).</p>
        </div>
      </div>
    </div>
  );
}
