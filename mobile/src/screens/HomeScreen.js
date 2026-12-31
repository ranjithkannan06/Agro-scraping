import React, { useState, useCallback } from 'react';
import { View, Text, TouchableOpacity, ScrollView, ActivityIndicator } from 'react-native';
import { useFocusEffect } from '@react-navigation/native';
import { api } from '../utils/api';
import { priceKey } from '../utils/market';

export default function HomeScreen({ navigation }) {
  const [recent, setRecent] = useState(null);
  const [error, setError] = useState(false);
  useFocusEffect(useCallback(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setError(false);
    api.get('/prices', { signal, params: { page: 1, page_size: 5 } })
      .then(({ data }) => {
        if (!signal.aborted && data.status === 'success') setRecent(data.data);
        else if (!signal.aborted) setError(true);
      })
      .catch(() => { if (!signal.aborted) setError(true); });
    return () => controller.abort();
  }, []));
  return (
    <ScrollView className="flex-1 bg-light p-5">
      <Text className="text-2xl font-bold text-dark">Recent market prices</Text>
      <Text className="mt-2 text-gray-600">Browse by date, crop or market across all districts.</Text>
      <TouchableOpacity onPress={() => navigation.navigate('Market')} accessibilityRole="button"
        className="bg-green-700 rounded-xl py-4 my-5">
        <Text className="text-center text-white font-bold">Explore all prices</Text>
      </TouchableOpacity>
      {error ? <Text>Could not load recent prices. Open the market to retry.</Text> :
        recent === null ? <ActivityIndicator color="#15803d" /> :
        !recent.length ? <Text>No prices available yet.</Text> :
        recent.map(item => (
          <View key={priceKey(item)} className="bg-white p-4 rounded-2xl mb-3 flex-row items-center">
            <View className="flex-1">
              <Text className="text-lg font-bold text-dark">{item.commodity_name} {item.variety}</Text>
              <Text className="text-gray-600">{item.market_name} • {item.district}</Text>
              <Text className="text-xs text-gray-500 mt-1">{item.date_scraped}</Text>
            </View>
            <Text className="text-lg text-green-700 font-bold">₹{item.price}/{item.unit || 'Kg'}</Text>
          </View>
        ))}
    </ScrollView>
  );
}
