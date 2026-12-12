# web: builds the app and serves it, the landing page and HTTPS (Caddy) in one container
FROM node:22-slim AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY index.html tsconfig.json vite.config.ts ./
COPY public ./public
COPY src ./src
RUN npx vite build --base=/app/

FROM caddy:2
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY landing /srv/landing
COPY --from=build /src/dist /srv/app
