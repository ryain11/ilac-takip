const { AndroidConfig, withAndroidManifest } = require('expo/config-plugins');

// Android release builds block plain HTTP, which the local MedAssist server uses.
module.exports = function withLocalHttp(config) {
  return withAndroidManifest(config, (mod) => {
    if (!process.env.EXPO_PUBLIC_API_URL?.startsWith('https:')) {
      const application = AndroidConfig.Manifest.getMainApplicationOrThrow(mod.modResults);
      application.$['android:usesCleartextTraffic'] = 'true';
    }
    return mod;
  });
};
