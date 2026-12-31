import * as Device from 'expo-device';
import { Platform } from 'react-native';
import Constants from 'expo-constants';
import { api, apiUrl } from './api';

export async function registerForPushNotificationsAsync() {
  if (!apiUrl || !Device.isDevice || Platform.OS === 'web' ||
      Constants.executionEnvironment === 'storeClient' || Constants.appOwnership === 'expo') return;
  const projectId = process.env.EXPO_PUBLIC_EAS_PROJECT_ID ||
    Constants.easConfig?.projectId || Constants.expoConfig?.extra?.eas?.projectId;
  // Android can also register a native FCM token. Native iOS tokens are APNs,
  // so iOS must use Expo when targeting this server.
  if (!projectId && Platform.OS !== 'android') return;
  const Notifications = require('expo-notifications');
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldShowBanner: true, shouldShowList: true,
      shouldPlaySound: true, shouldSetBadge: false,
    }),
  });
  if (Platform.OS === 'android') {
    await Notifications.setNotificationChannelAsync('default', {
      name: 'Market prices', importance: Notifications.AndroidImportance.HIGH,
    });
  }
  let permission = await Notifications.getPermissionsAsync();
  if (permission.status !== 'granted' && permission.canAskAgain) {
    permission = await Notifications.requestPermissionsAsync();
  }
  if (permission.status !== 'granted') return;
  const { data: token } = projectId
    ? await Notifications.getExpoPushTokenAsync({ projectId })
    : await Notifications.getDevicePushTokenAsync();
  if (token) await api.post('/notifications/token', { token });
}
