/**
 * Standalone API client for HarvestHub New Dashboard.
 * Talks strictly to the new backend on port 8001.
 * Never connects to legacy backend (8000) or directly to MongoDB/Redis.
 */

const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8001';

export async function fetchHealth() {
  try {
    const response = await fetch(`${API_BASE}/health`, {
      method: 'GET',
      headers: {
        'Accept': 'application/json',
      },
      cache: 'no-cache',
    });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }

    return await response.json();
  } catch (err) {
    console.error('Failed to reach new dashboard backend:', err);
    throw err;
  }
}
