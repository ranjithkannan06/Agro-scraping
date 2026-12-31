import React, { useState, useEffect, useRef, useMemo } from 'react';
import { View, Text, FlatList, ActivityIndicator, RefreshControl, TouchableOpacity,
  Platform, TextInput, ScrollView, AppState } from 'react-native';
import { useIsFocused } from '@react-navigation/native';
import DateTimePicker from '@react-native-community/datetimepicker';
import { Feather } from '@expo/vector-icons';
import { api, apiUrl, wsUrl } from '../utils/api';
import { indiaDay, matches, priceKey, readPrices, watchPrices } from '../utils/market';

function PriceRow({ item }) {
  return (
    <View className="bg-white p-4 mb-3 rounded-2xl border border-gray-100 flex-row items-center">
      <View className="flex-1">
        <Text className="text-lg font-bold text-dark">{item.commodity_name}</Text>
        {!!item.variety && <Text className="text-gray-600">{item.variety}</Text>}
        <Text className="text-sm text-gray-600">{item.market_name} • {item.district}</Text>
        <Text className="text-xs text-gray-500 mt-1">{item.date_scraped}</Text>
      </View>
      <View className="items-end pl-2">
        <Text className="text-xl font-bold text-green-700">₹{item.price}</Text>
        <Text className="text-xs text-gray-600">per {item.unit || 'Kg'}</Text>
      </View>
    </View>
  );
}

export default function LivePricesScreen() {
  const [prices, setPrices] = useState([]);
  const [categories, setCategories] = useState([]);
  const [category, setCategory] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [date, setDate] = useState(() => indiaDay());
  const [showPicker, setShowPicker] = useState(false);
  const [search, setSearch] = useState('');
  const [active, setActive] = useState(true);
  const focused = useIsFocused();
  const refresh = useRef(() => {});

  useEffect(() => {
    const listener = AppState.addEventListener('change', state => setActive(state === 'active'));
    return () => listener.remove();
  }, []);

  useEffect(() => {
    if (!active || !focused) return;
    const controller = new AbortController();
    const { signal } = controller;
    let running = false;
    let queued = false;
    async function load() {
      if (signal.aborted) return;
      if (running) {
        queued = true;
        return;
      }
      running = true;
      setRefreshing(true);
      try {
        const rows = await readPrices(async page => {
          const params = { ...page, date, category: category || undefined };
          return (await api.get('/prices', { params, signal })).data;
        });
        if (!signal.aborted) {
          setPrices(rows);
          setError('');
        }
      } catch {
        if (!signal.aborted) {
          setError(apiUrl ? 'Could not refresh prices. Tap to retry.' : 'Set EXPO_PUBLIC_API_URL to connect.');
        }
      } finally {
        running = false;
        if (!signal.aborted) {
          setLoading(false);
          setRefreshing(false);
          if (queued) {
            queued = false;
            load();
          }
        }
      }
    }
    const loadCategories = async () => {
      try {
        const { data } = await api.get('/categories', { signal });
        if (!signal.aborted && data.status === 'success') setCategories(data.data);
      } catch {
        // Keep all prices searchable when only the category list is unavailable.
      }
    };
    refresh.current = () => { loadCategories(); load(); };
    setPrices([]);
    setLoading(true);
    setError('');
    refresh.current();
    return () => controller.abort();
  }, [active, focused, category, date]);

  useEffect(() => {
    if (active && focused && wsUrl) return watchPrices(wsUrl, () => refresh.current());
  }, [active, focused]);

  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase();
    return term ? prices.filter(row => matches(row, term)) : prices;
  }, [prices, search]);

  return (
    <View className="flex-1 bg-light">
      <View className="p-4 bg-white">
        <View className="flex-row justify-between items-center mb-3">
          <Text className="text-lg font-bold text-dark">Market prices</Text>
          <TouchableOpacity accessibilityRole="button" onPress={() => setShowPicker(!showPicker)}
              className="bg-green-50 px-3 py-3 rounded-full flex-row items-center">
            <Feather name="calendar" size={16} color="#15803d" />
            <Text className="text-green-700 font-bold ml-2">{date} IST</Text>
          </TouchableOpacity>
        </View>
        <TextInput placeholder="Search commodity, market or district" value={search}
          onChangeText={setSearch} clearButtonMode="while-editing"
          className="bg-gray-100 rounded-xl px-4 py-3 text-base text-dark" />
        <ScrollView horizontal showsHorizontalScrollIndicator={false} className="mt-3">
          {['', ...categories].map(name => (
            <TouchableOpacity key={name} accessibilityRole="button"
              accessibilityState={{ selected: name === category }} onPress={() => setCategory(name)}
              className={name === category ? 'bg-green-700 rounded-full px-4 py-3 mr-2' : 'bg-gray-100 rounded-full px-4 py-3 mr-2'}>
              <Text className={name === category ? 'text-white font-bold' : 'text-dark'}>{name || 'All'}</Text>
            </TouchableOpacity>
          ))}
        </ScrollView>
      </View>
      {showPicker && <DateTimePicker value={new Date(date + 'T12:00:00+05:30')}
        timeZoneName="Asia/Kolkata" mode="date" maximumDate={new Date(indiaDay() + 'T23:59:59+05:30')}
        display={Platform.OS === 'ios' ? 'inline' : 'default'}
        onChange={(event, value) => {
          setShowPicker(false);
          if (event.type === 'set' && value) setDate(indiaDay(value.getTime()));
        }} />}
      {!!error && <TouchableOpacity onPress={() => refresh.current()}>
        <Text className="p-4 text-red-700">{error}</Text>
      </TouchableOpacity>}
      {loading ? <ActivityIndicator className="mt-10" size="large" color="#16a34a" /> :
        <FlatList data={filtered} keyExtractor={priceKey} renderItem={PriceRow}
          contentContainerStyle={{ padding: 16 }}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => refresh.current()} />}
          ListEmptyComponent={error ? null :
            <Text className="text-gray-600 mt-8 text-center">
              {search ? 'No matching prices.' : 'No prices for this selection. Try another date or category.'}
            </Text>}
        />}
    </View>
  );
}
