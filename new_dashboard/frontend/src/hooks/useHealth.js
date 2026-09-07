import { useState, useEffect } from 'react';
import { fetchHealth } from '../services/apiClient';

export function useHealth() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const checkHealth = async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await fetchHealth();
      setData(result);
    } catch (err) {
      setError(err.message || 'Unable to connect to new backend');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    checkHealth();
  }, []);

  return { data, loading, error, refetch: checkHealth };
}
