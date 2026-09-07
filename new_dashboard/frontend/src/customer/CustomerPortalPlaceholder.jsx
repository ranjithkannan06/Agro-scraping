import React from 'react';
import { User, Bell, TrendingUp, ShoppingBag } from 'lucide-react';

export function CustomerPortalPlaceholder() {
  return (
    <div className="card" style={{ padding: '2rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '1rem' }}>
        <User size={24} color="var(--primary)" />
        <h2 style={{ fontSize: '1.25rem', fontWeight: 800 }}>Customer / Farmer Portal Foundation</h2>
        <span className="badge badge-info">Prepared For Segment 2+</span>
      </div>

      <p style={{ fontSize: '0.9rem', color: 'var(--text-muted)', marginBottom: '1.5rem', lineHeight: 1.6 }}>
        This module structure is prepared for the customer-facing interface. In future segments, farmers and wholesale buyers will discover daily market commodity rates, set up custom push notifications for price drops, and manage transaction history.
      </p>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem' }}>
        <div style={{ padding: '1.25rem', borderRadius: '0.75rem', border: '1px solid var(--border-subtle)', background: 'var(--bg-app)' }}>
          <TrendingUp size={20} color="var(--primary)" style={{ marginBottom: '0.5rem' }} />
          <h3 style={{ fontSize: '0.95rem', fontWeight: 700, marginBottom: '0.25rem' }}>Commodity Discovery</h3>
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Wholesale district prices, modal rate trends, and Tamil/English bilingual search.</p>
        </div>

        <div style={{ padding: '1.25rem', borderRadius: '0.75rem', border: '1px solid var(--border-subtle)', background: 'var(--bg-app)' }}>
          <Bell size={20} color="var(--accent-amber)" style={{ marginBottom: '0.5rem' }} />
          <h3 style={{ fontSize: '0.95rem', fontWeight: 700, marginBottom: '0.25rem' }}>Personalized Alerts</h3>
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Target price threshold alerts via Firebase Cloud Messaging & WebSockets.</p>
        </div>

        <div style={{ padding: '1.25rem', borderRadius: '0.75rem', border: '1px solid var(--border-subtle)', background: 'var(--bg-app)' }}>
          <ShoppingBag size={20} color="var(--accent-blue)" style={{ marginBottom: '0.5rem' }} />
          <h3 style={{ fontSize: '0.95rem', fontWeight: 700, marginBottom: '0.25rem' }}>Farmer Sales & Orders</h3>
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Produce listings, volume inquiries, and transaction records.</p>
        </div>
      </div>
    </div>
  );
}
