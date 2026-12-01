/**
 * Feature flags read at build time (Vite). CBERS-4A imagery and NDVI are kept in the code but off for the HackBrasil
 * demo: set VITE_FEATURE_CBERS=true in .env.local to bring them back.
 */
export const FEATURES = {
  cbers: import.meta.env.VITE_FEATURE_CBERS === 'true',
};
