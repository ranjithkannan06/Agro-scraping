import { StatusBar } from 'expo-status-bar';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import AppNavigator from './src/navigation/AppNavigator';
import { useEffect, useState } from 'react';
import { registerForPushNotificationsAsync } from './src/utils/notifications';
import SplashScreen from './src/components/SplashScreen';
import { View } from 'react-native';

export default function App() {
  const [showSplash, setShowSplash] = useState(true);
  useEffect(() => {
    if (!showSplash) {
      registerForPushNotificationsAsync().catch(() => {
        console.warn('Push registration unavailable. Market prices still work.');
      });
    }
  }, [showSplash]);
  return (
    <SafeAreaProvider>
      <View style={{ flex: 1 }}>
        <AppNavigator />
        {showSplash && <SplashScreen onFinish={() => setShowSplash(false)} />}
      </View>
      <StatusBar style="auto" />
    </SafeAreaProvider>
  );
}
