import 'i18next';

// i18next 27 makes t() options required for strings with {{variables}}
// (strictInterpolationChecks), so its TFunction no longer fits the plain
// `(key: string, options?) => string` props used across the app. Keep the
// v26 typing, as the i18next types document for this migration.
declare module 'i18next' {
  interface CustomTypeOptions {
    strictInterpolationChecks: false;
  }
}
