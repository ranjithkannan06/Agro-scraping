import axios from 'axios';
import Constants from 'expo-constants';
import * as Device from 'expo-device';
import { Platform } from 'react-native';
import { endpoints } from './market';

export const { apiUrl, wsUrl } = endpoints({
  api: process.env.EXPO_PUBLIC_API_URL,
  ws: process.env.EXPO_PUBLIC_WS_URL,
  metro: __DEV__ ? Constants.expoConfig?.hostUri : undefined,
  androidEmulator: __DEV__ && Platform.OS === 'android' && !Device.isDevice,
});

export const api = axios.create({ baseURL: apiUrl, timeout: 15000 });
api.interceptors.request.use(config => {
  if (!apiUrl) throw new Error('Set EXPO_PUBLIC_API_URL before building HarvestHub.');
  return config;
});
