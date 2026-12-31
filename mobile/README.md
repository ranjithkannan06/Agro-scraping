# HarvestHub mobile

Run `npm ci` then `npm start` from this directory. For development, the app uses the Expo Metro LAN host and port 8000. An Android emulator with a loopback Metro host uses 10.0.2.2. A physical phone needs network access to the API. The Compose backend listens on laptop loopback, so use the reachable reverse proxy or an HTTPS development endpoint instead.

For builds, set `EXPO_PUBLIC_API_URL=https://your-host.example/api` in the Expo environment. The app derives `wss://your-host.example/ws/prices` unless `EXPO_PUBLIC_WS_URL` overrides it. The main FastAPI server supports live updates. Use HTTPS and WSS in production. Restart Metro or rebuild after changing public variables. Never put credentials in public variables.

## Optional push notifications

Use a physical device with a native build and notification permission. Expo Go and emulators skip registration. Configure the EAS project and push credentials for the app identifiers. The app uses the EAS project ID from the build or `EXPO_PUBLIC_EAS_PROJECT_ID`. The backend routes Expo tokens through Expo Push Service. If Expo push access protection is enabled, configure `EXPO_ACCESS_TOKEN` only on the backend.

Without an EAS project ID, Android uses native Firebase Cloud Messaging. Configure matching Google Services and backend Firebase credentials. iOS needs the Expo project because APNs tokens cannot be sent to Firebase directly. Provider acceptance does not guarantee final device delivery.

## Verification

Run `node --test market.test.cjs` on Node 22+ to check pagination, fields, time zones, connection recovery and host selection. Run `npx expo export --platform android` and `npx expo export --platform ios` to validate the JavaScript bundles. Device delivery requires a separate end-to-end check.
