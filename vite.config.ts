import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// the API runs on :8000; proxying keeps the browser same-origin in dev and in `vite preview`
const proxy = { '/api': 'http://localhost:8000' };

export default defineConfig({ plugins: [react()], server: { proxy }, preview: { proxy } });
