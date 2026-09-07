import React from 'react';
import { Server, CheckCircle2, AlertCircle, RefreshCw } from 'lucide-react';

export function StatusCard({ health, loading, error, onRefetch }) {
  return (
    <div className="card" style={{ marginBottom: '2rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
          <Server size={22} color="var(--primary)" />
          <h2 style={{ fontSize: '1.1rem', fontWeight: 700 }}>New Backend Connection Status</h2>
        </div>
        <button
          onClick={onRefetch}
          className="button button-secondary"
          style={{ padding: '0.35rem 0.75rem', fontSize: '0.75rem' }}
          disabled={loading}
        >
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
          Re-check Port 8001
        </button>
      </div>

      <div style={{
        padding: '1.25rem',
        borderRadius: '0.75rem',
        background: error ? 'hsl(0, 100%, 98%)' : 'hsl(152, 68%, 97%)',
        border: error ? '1px solid hsl(0, 80%, 90%)' : '1px solid var(--primary-border)',
        display: 'flex',
        alignItems: 'flex-start',
        gap: '1rem'
      }}>
        {error ? (
          <AlertCircle size={24} color="var(--status-err)" style={{ flexShrink: 0, marginTop: '2px' }} />
        ) : (
          <CheckCircle2 size={24} color="var(--status-ok)" style={{ flexShrink: 0, marginTop: '2px' }} />
        )}

        <div style={{ flexGrow: 1 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.25rem' }}>
            <span style={{ fontWeight: 800, fontSize: '0.95rem' }}>
              {error ? 'Connection Pending / Offline' : 'Isolated FastAPI Backend Connected'}
            </span>
            <span className={`badge ${error ? 'badge-warn' : 'badge-success'}`}>
              {error ? 'Port 8001' : 'Status 200 OK'}
            </span>
          </div>

          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginBottom: '0.75rem' }}>
            {error ? (
              <span>Target: <code>http://127.0.0.1:8001/health</code>. Start the backend with <code>run_backend.bat</code>.</span>
            ) : (
              <span>Successfully communicating with the isolated Segment 1 backend. Zero interference with legacy backend (port 8000).</span>
            )}
          </p>

          {health && (
            <div style={{
              background: '#ffffff',
              padding: '0.65rem 0.85rem',
              borderRadius: '0.5rem',
              fontSize: '0.8rem',
              fontFamily: 'monospace',
              border: '1px solid var(--border-subtle)',
              color: 'var(--text-subtle)'
            }}>
              {JSON.stringify(health, null, 2)}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
