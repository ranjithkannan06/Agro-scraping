import React from 'react';
import { Sprout, Shield, Terminal, Activity } from 'lucide-react';

export function Navbar({ activeTab, onTabChange, backendOnline }) {
  return (
    <header style={{
      background: 'rgba(255, 255, 255, 0.9)',
      backdropFilter: 'blur(8px)',
      borderBottom: '1px solid var(--border-subtle)',
      position: 'sticky',
      top: 0,
      zIndex: 20
    }}>
      <div className="container" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0.85rem 1.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
          <div style={{
            width: '38px',
            height: '38px',
            borderRadius: '10px',
            background: 'linear-gradient(135deg, hsl(158, 72%, 36%), hsl(158, 64%, 52%))',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: '#fff'
          }}>
            <Sprout size={22} />
          </div>
          <div>
            <h1 style={{ fontSize: '1.15rem', fontWeight: 800, color: 'var(--text-main)', lineHeight: 1.1 }}>
              HarvestHub
            </h1>
            <span style={{ fontSize: '0.7rem', fontWeight: 600, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              New Dashboard • Segment 1
            </span>
          </div>
        </div>

        {/* Portal Selectors */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', background: 'hsl(210, 30%, 94%)', padding: '0.25rem', borderRadius: '0.65rem' }}>
          <button
            onClick={() => onTabChange('overview')}
            style={{
              padding: '0.45rem 0.9rem',
              borderRadius: '0.5rem',
              fontSize: '0.8rem',
              fontWeight: 700,
              cursor: 'pointer',
              border: 'none',
              background: activeTab === 'overview' ? '#ffffff' : 'transparent',
              color: activeTab === 'overview' ? 'var(--primary)' : 'var(--text-muted)',
              boxShadow: activeTab === 'overview' ? '0 1px 3px rgba(0,0,0,0.1)' : 'none',
              transition: 'all 0.15s ease'
            }}
          >
            System Foundation
          </button>
          <button
            onClick={() => onTabChange('customer')}
            style={{
              padding: '0.45rem 0.9rem',
              borderRadius: '0.5rem',
              fontSize: '0.8rem',
              fontWeight: 700,
              cursor: 'pointer',
              border: 'none',
              background: activeTab === 'customer' ? '#ffffff' : 'transparent',
              color: activeTab === 'customer' ? 'var(--primary)' : 'var(--text-muted)',
              boxShadow: activeTab === 'customer' ? '0 1px 3px rgba(0,0,0,0.1)' : 'none',
              transition: 'all 0.15s ease'
            }}
          >
            Customer / Farmer Portal
          </button>
          <button
            onClick={() => onTabChange('developer')}
            style={{
              padding: '0.45rem 0.9rem',
              borderRadius: '0.5rem',
              fontSize: '0.8rem',
              fontWeight: 700,
              cursor: 'pointer',
              border: 'none',
              background: activeTab === 'developer' ? '#ffffff' : 'transparent',
              color: activeTab === 'developer' ? 'var(--primary)' : 'var(--text-muted)',
              boxShadow: activeTab === 'developer' ? '0 1px 3px rgba(0,0,0,0.1)' : 'none',
              transition: 'all 0.15s ease'
            }}
          >
            Developer / Admin Portal
          </button>
        </div>

        {/* Backend Indicator */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <span className={`badge ${backendOnline ? 'badge-success' : 'badge-warn'}`}>
            <Activity size={12} />
            Backend Port 8001: {backendOnline ? 'Online' : 'Checking...'}
          </span>
        </div>
      </div>
    </header>
  );
}
